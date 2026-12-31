"""Place a reviewed, same-layout translation alongside its source, one spread per page."""
from __future__ import annotations

from dataclasses import dataclass
import math
from pathlib import Path

import pymupdf as fitz


@dataclass(frozen=True)
class Spread:
    width: float
    height: float
    scale: float
    halves: tuple[fitz.Rect, fitz.Rect]

    def transform(self, side):
        r = self.halves[side]
        return fitz.Matrix(self.scale, 0, 0, self.scale, r.x0, r.y0)

    def record(self, number):
        left, right = self.halves
        return {"page": number, "size": [self.width, self.height], "scale": self.scale,
                "left": list(left), "right": list(right)}


def _spread(rect, paper):
    w, h = rect.width, rect.height
    if paper == "double":
        width, height = 2 * w, h
    elif paper == "source":
        width, height = max(w, h), min(w, h)
    elif paper in ("a4", "letter"):
        sheet = fitz.paper_rect(paper + "-l")
        width, height = sheet.width, sheet.height
    else:
        raise ValueError(f"Unknown parallel paper size: {paper}")
    scale = min(width / (2 * w), height / h)
    mid = width / 2
    top = (height - scale * h) / 2
    return Spread(width, height, scale, (
        fitz.Rect(mid - scale * w, top, mid, height - top),
        fitz.Rect(mid, top, mid + scale * w, height - top),
    ))


def _near(a, b, tolerance=.01):
    return all(abs(x - y) <= tolerance for x, y in zip(a, b))


def _plan(original, translated, paper):
    for doc in (original, translated):
        if not doc.is_pdf or doc.needs_pass or not len(doc):
            raise ValueError("Both sources must be non-empty, unlocked PDFs")
    if len(original) != len(translated):
        raise ValueError(f"Different source and layout page counts: {len(original)}, {len(translated)}")
    spreads = []
    for n, (a, b) in enumerate(zip(original, translated), 1):
        if a.rotation != b.rotation:
            raise ValueError(f"Page {n}: source and layout rotations differ")
        for key in ("rect", "cropbox", "mediabox"):
            x, y = getattr(a, key), getattr(b, key)
            if x.is_empty or y.is_empty or x.is_infinite or y.is_infinite or not _near(x, y):
                raise ValueError(f"Page {n}: incompatible {key}: {x}, {y}")
        spreads.append(_spread(a.rect, paper))
    return spreads


def _place(target, page, rect):
    # show_pdf_page consumes unrotated PDF coordinates. Keep the visible crop
    # and apply /Rotate only once with the opposite (mathematical) angle.
    angle = page.rotation
    if angle:
        page.set_rotation(0)
    try:
        target.show_pdf_page(rect, page.parent, page.number, rotate=-angle)
    finally:
        if angle:
            page.set_rotation(angle)


def _links(page, side, spreads, warnings):
    """Map visible link hotspots and their destinations in displayed coordinates."""
    n = page.number
    context = {"page": n + 1, "side": ("left", "right")[side]}
    # A text note often has an auxiliary popup. Count the note just once.
    annotations = [a for a in page.annot_xrefs() if a[1] != fitz.PDF_ANNOT_POPUP]
    count = sum(kind == fitz.PDF_ANNOT_LINK for _, kind, _ in annotations)
    if count != len(annotations):
        warnings.append({**context, "code": "annotations_not_copied",
                         "count": len(annotations) - count})
    links = []
    transform = spreads[n].transform(side)
    link = page.first_link
    while link:
        box = (link.rect & page.rect) * transform
        uri = link.uri or ""
        if not box.is_empty:
            if link.is_external:
                if uri.isascii() and uri.lower().startswith(("https://", "http://", "mailto:")):
                    # insert_link interpolates this field inside a PDF literal string.
                    links.append({"kind": fitz.LINK_URI, "from": box,
                                  "uri": fitz.get_pdf_str(uri)[1:-1]})
            elif uri.startswith("#"):
                # Resolve named destinations before combining the two documents.
                dest, x, y = page.parent.resolve_link(uri)
                if 0 <= dest < len(spreads):
                    point = fitz.Point(x if math.isfinite(x) else 0, y if math.isfinite(y) else 0)
                    point *= spreads[dest].transform(side)
                    # A destination outside a source crop could land in the other language.
                    if point in spreads[dest].halves[side]:
                        links.append({"kind": fitz.LINK_GOTO, "from": box,
                                      "page": dest, "to": point})
        link = link.next
    if count > len(links):
        warnings.append({**context, "code": "links_not_copied", "count": count - len(links)})
    return links


def _compose(en, zh, spreads, warnings):
    with fitz.open() as doc:
        # Create all destinations first so forward links can be inserted.
        for sheet in spreads:
            doc.new_page(width=sheet.width, height=sheet.height)
        for i, sheet in enumerate(spreads):
            target = doc[i]
            for side, page in enumerate((en[i], zh[i])):
                for link in _links(page, side, spreads, warnings):
                    target.insert_link(link)
                _place(target, page, sheet.halves[side])
        return doc.tobytes(garbage=3, deflate=True)


def build(source: Path, layout: Path, output: Path, paper: str = "double") -> dict:
    """Write a new candidate. The caller verifies it before moving it to its final path."""
    warnings = []
    with fitz.open(source) as en, fitz.open(layout) as zh:
        spreads = _plan(en, zh, paper)
        pdf = _compose(en, zh, spreads, warnings)
        with Path(output).open("xb") as stream:
            stream.write(pdf)
    return {"paper": paper, "pages": [s.record(i) for i, s in enumerate(spreads, 1)],
            "warnings": warnings, "errors": []}


def _check_page(target, expected, sources, sheet, report):
    n = target.number
    row = sheet.record(n + 1)
    report["pages"].append(row)
    page_rect = fitz.Rect(0, 0, sheet.width, sheet.height)
    if target.rotation or not all(_near(page_rect, r) for r in
                                  (target.rect, target.cropbox, target.mediabox)):
        report["errors"].append({"page": n + 1, "code": "page_geometry",
                                 "expected": list(page_rect), "actual": list(target.rect),
                                 "rotation": target.rotation})
        return

    forms = target.get_xobjects()
    outer = [(xref, fitz.Rect(box) * target.transformation_matrix)
             for xref, _, parent, box in forms if not parent]
    inner = {parent: xref for xref, name, parent, _ in forms if parent and name == "fullpage"}
    if len(outer) != 2:
        report["errors"].append({"page": n + 1, "code": "page_forms", "actual": len(outer)})
    # Render a fresh reference spread from the two trusted inputs. This keeps
    # subpixel glyph positions identical even on scaled, fractional page sizes.
    zoom = min(2.0, 3200 / max(sheet.width, sheet.height))
    matrix = fitz.Matrix(zoom, zoom)
    for side, page in enumerate(sources):
        label = ("left", "right")[side]
        context = {"page": n + 1, "side": label}
        box = sheet.halves[side]
        # Reject shifted/clipped forms even if the missing strip is blank.
        matching = [xref for xref, bounds in outer if _near(bounds, box, .05)]
        if len(matching) != 1:
            report["errors"].append({**context, "code": "placement", "expected": list(box)})
        elif (matching[0] not in inner
              or target.parent.xref_stream(inner[matching[0]]) != page.read_contents()):
            report["errors"].append({**context, "code": "page_content"})

        # Include the surrounding margins to detect overlays or stray marks.
        half = sheet.width / 2
        clip = fitz.Rect(side * half, 0, (side + 1) * half, sheet.height)
        a = expected.get_pixmap(matrix=matrix, clip=clip)
        b = target.get_pixmap(matrix=matrix, clip=clip)
        match = a.irect == b.irect and a.digest == b.digest
        row[label + "_match"] = match
        if not match:
            report["errors"].append({**context, "code": "rendered_content"})

    def signatures(page):
        # Object numbers and annotation IDs may change after PDF optimization.
        return [{k: v for k, v in link.items() if k not in ("xref", "id")}
                for link in page.get_links()]

    if signatures(target) != signatures(expected):
        report["warnings"].append({"page": n + 1, "code": "links_changed"})


def verify(source: Path, layout: Path, output: Path, paper: str = "double") -> dict:
    """Check the saved PDF against both inputs. Semantic review is still required."""
    result = {"paper": paper, "pages": [], "errors": [], "warnings": []}
    with fitz.open(source) as en, fitz.open(layout) as zh:
        spreads = _plan(en, zh, paper)
        try:
            with fitz.open(output) as doc:
                if not doc.is_pdf or doc.needs_pass or not len(doc):
                    raise ValueError("Expected a non-empty, unlocked output PDF")
                result["page_counts"] = [len(en), len(zh), len(doc)]
                if len(doc) != len(spreads):
                    result["errors"].append({"code": "page_count", "expected": len(spreads),
                                             "actual": len(doc)})
                # Re-open a full reference so transparency and shared images
                # are rendered from serialized resources in the same page order.
                reference = _compose(en, zh, spreads, result["warnings"])
                with fitz.open(stream=reference, filetype="pdf") as proof:
                    for i in range(min(len(doc), len(spreads))):
                        _check_page(doc[i], proof[i], (en[i], zh[i]), spreads[i], result)
        except (OSError, ValueError, RuntimeError) as exc:
            result["errors"].append({"code": "invalid_output", "reason": str(exc)})
    result["status"] = ("failed" if result["errors"] else
                        "review" if result["warnings"] else "passed")
    return result
