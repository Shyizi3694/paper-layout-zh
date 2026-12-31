"""Locate PDF text and image regions, match a numbered draft, and render unrotated pages."""
import argparse
import hashlib
import json
import math
import re
import sys
from pathlib import Path

import pymupdf as fitz


def file_digest(path):
    digest = hashlib.sha256()
    with Path(path).open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def page_numbers(spec, count):
    if spec is None:
        return list(range(1, count + 1))
    result = {}
    for part in spec.split(","):
        m = re.fullmatch(r"\s*(\d+)(?:\s*-\s*(\d+))?\s*", part)
        if not m:
            raise ValueError(f"Invalid page selection {part!r}. Example: --pages 1,3-5")
        first, last = int(m[1]), int(m[2] or m[1])
        if not 1 <= first <= last <= count:
            raise ValueError(f"Invalid page range {part!r} for a {count}-page PDF")
        result.update(dict.fromkeys(range(first, last + 1)))
    return list(result)


def draft_pages(path):
    pages = {}
    current = None
    for line in path.read_text(encoding="utf-8-sig").splitlines():
        line = line.strip()
        m = re.fullmatch(r"##[ \t]+(\d+)", line)
        if m:
            current = int(m[1])
            if current < 1 or current in pages:
                raise ValueError(f"Invalid or duplicate draft page {current}")
            pages[current] = []
        elif current is not None and line:
            pages[current].append(re.sub(r"^(?:### |>\s*)", "", line))
    if not pages:
        raise ValueError("No ## N page headers found in the UTF-8 draft")
    return pages


def preview(text):
    text = " ".join(text.split())
    return text if len(text) <= 74 else text[:53] + " … " + text[-16:]


def inspect_page(page, number, rotation, draft, quiet, export):
    width, height = page.rect.width, page.rect.height
    info = dict(page=number, width=width, height=height, rotation=rotation)
    if not quiet:
        print(f"\nPAGE {number}   {width:g} x {height:g} pt   source rotation {rotation}°"
              "   [unrotated, top left]")
    if draft is not None:
        items = draft.get(number, [])
        info["draft"] = [{"index": i, "text": t} for i, t in enumerate(items, 1)]
        if not quiet:
            print("DRAFT" if items else "DRAFT  (no lines for this page)")
            for i, t in enumerate(items, 1):
                print(f"{i:3}  {len(t):4}  {preview(t)}")
    if not quiet:
        print("BLOCK      x0      y0      x1      y1   TEXT")
    # Omit raw raster data. Keep original PDF content order, not a y-sorted mix of columns.
    blocks = page.get_text("dict", flags=fitz.TEXTFLAGS_TEXT)["blocks"]
    for i, block in enumerate(blocks, 1):
        block["index"] = i
        block["text"] = "\n".join("".join(s["text"] for s in line["spans"])
                                  for line in block["lines"])
        if not quiet:
            coords = " ".join(f"{v:7.2f}" for v in block["bbox"])
            print(f"{i:4}  {coords}   {preview(block['text'])}")
    if not quiet and not blocks:
        print("(no selectable text on this page)")
    if export:
        info["blocks"] = blocks
        info["images"] = page.get_image_info()
    return info


def add_grid(page, step):
    """Draw only in memory, after both extraction and the clean PNG export."""
    w, h = page.rect.width, page.rect.height
    grid = page.new_shape()
    blue, white = (0.01, 0.30, 0.72), (1, 1, 1)
    for x in range(0, math.ceil(w), step):
        grid.draw_line((x, 0), (x, h))
    for y in range(0, math.ceil(h), step):
        grid.draw_line((0, y), (w, y))
    grid.finish(color=blue, width=0.45, stroke_opacity=0.42, closePath=False)
    stride = step * math.ceil(22 / step)

    def label(x, y, value):
        text = str(value)
        if x + fitz.get_text_length(text, fontsize=7) > w or y > h - 1:
            return
        grid.insert_text((x, y), text, fontsize=7, color=white, render_mode=1, border_width=0.18)
        grid.insert_text((x, y), text, fontsize=7, color=blue)

    for x in range(0, math.ceil(w), stride):
        label(x + 1, 8, x)
        label(x + 1, h - 2, x)
    for y in range(stride, math.ceil(h - 9), stride):
        label(1, y - 1, y)
        label(max(1, w - 18), y - 1, y)
    grid.commit()


def check_target(path, sources):
    if path.resolve() in sources or (path.exists() and any(path.samefile(s) for s in sources)):
        raise ValueError(f"Refusing to overwrite an input file: {path}")


def run(args):
    draft = draft_pages(args.draft) if args.draft else None
    protected = {args.input.resolve(), Path(__file__).resolve()}
    if args.draft:
        protected.add(args.draft.resolve())
    if args.json:
        check_target(args.json, protected)
    with fitz.open(args.input) as doc:
        if not doc.is_pdf or doc.needs_pass:
            raise ValueError("Supply an unlocked PDF document")
        numbers = page_numbers(args.pages, len(doc))
        outputs = {}
        if args.render:
            args.render.mkdir(parents=True, exist_ok=True)
            for n in numbers:
                clean = args.render / f"page-{n:03}.png"
                paths = [clean]
                if args.grid:
                    paths.append(clean.with_suffix(".grid.png"))
                for path in paths:
                    check_target(path, protected)
                    if args.json and path.resolve() == args.json.resolve():
                        raise ValueError(f"JSON and PNG paths must differ: {path}")
                outputs[n] = paths
        report = {"source": args.input.name, "page_count": len(doc),
                  "coordinates": "Unrotated page, pt, top left origin, x right, y down. "
                                 "bbox = [x0,y0,x1,y1]. rotation = original clockwise degrees.",
                  "pages": []}
        for n in numbers:
            page = doc[n - 1]
            rotation = page.rotation
            if rotation:
                page.set_rotation(0)  # This document is never saved.
            if not args.quiet or args.json:
                info = inspect_page(page, n, rotation, draft, args.quiet, bool(args.json))
                if args.json:
                    report["pages"].append(info)
            if args.render:
                paths = outputs[n]
                page.get_pixmap(dpi=args.dpi).save(str(paths[0]))
                if args.grid:
                    add_grid(page, args.grid)
                    page.get_pixmap(dpi=args.dpi).save(str(paths[1]))
        if args.json:
            report["source_sha256"] = file_digest(args.input)
            args.json.parent.mkdir(parents=True, exist_ok=True)
            with args.json.open("w", encoding="utf-8") as out:
                json.dump(report, out, ensure_ascii=False, indent=2, allow_nan=False)


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("input", type=Path, help="unlocked source PDF")
    cli.add_argument("--pages", help="1-based pages or inclusive ranges, e.g. 1,3-5 (default: all)")
    cli.add_argument("--draft", type=Path, help="UTF-8 draft with ## N page headers")
    cli.add_argument("--json", type=Path, help="write block, line, span and image details")
    cli.add_argument("--render", type=Path, help="save unrotated page-NNN.png files in this directory")
    cli.add_argument("--dpi", type=int, default=130, help="PNG resolution (default: 130)")
    cli.add_argument("--grid", type=int, help="also save page-NNN.grid.png with this grid spacing in pt")
    cli.add_argument("--quiet", action="store_true", help="suppress terminal previews")
    args = cli.parse_args()
    if args.dpi <= 0 or (args.grid is not None and args.grid <= 0):
        cli.error("--dpi and --grid must be positive integers")
    if args.grid and not args.render:
        cli.error("--grid requires --render DIR")
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    try:
        run(args)
    except (ValueError, OSError, RuntimeError, fitz.FileDataError) as exc:
        cli.error(str(exc))


if __name__ == "__main__":
    main()
