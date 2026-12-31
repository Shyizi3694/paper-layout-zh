"""Verify a Chinese in-place paper translation. Dependencies: PyMuPDF and Python 3.10+.

Exit 0: no hard failures (inspect warnings). Exit 1: structural or protected-area
failure. Exit 2: invalid invocation, file, or protection manifest. This does not
assess translation fidelity or replace inspecting the rendered pages.
"""
import argparse
import json
import math
import re
import sys
import unicodedata
from collections import Counter, defaultdict
from pathlib import Path

import pymupdf as fitz

if __package__:
    from .inspect_pages import file_digest
else:
    from inspect_pages import file_digest

HAN = re.compile(r"[\u3400-\u9fff\uf900-\ufaff\U00020000-\U000323af]")
WORD = re.compile(r"\b[A-Za-z]{2,}\b")
DECIMAL = re.compile(r"(?<![\d.])[+\-−]?(?:\d+\.\d+|\.\d+)")
CITE = re.compile(r"\[\s*(\d+(?:\s*[,;–—−-]\s*\d+)*)\s*\]")
REF = re.compile(r"(?im)^[ \t]*(?:\d+\.?[ \t]+)?(?:references|bibliography|works cited|参考文献):?(?=[ \t]*$|[ \t]{4,}\S)")
APPENDIX = re.compile(r"(?im)^\s*(?:appendix\b|appendices\b|supplementary (?:material|information)|附录)")
# Break at Han characters, code delimiters and numeric tables.
PROSE = re.compile(r"[A-Za-z][A-Za-z'’\s,.:;?!()“”‘’\[\]\d\-]{55,}")


def english_run(text):
    for run in PROSE.findall(text):
        words = WORD.findall(run)
        if len(words) >= 24 and len(re.findall(r"\d+", run)) <= len(words) // 2:
            yield run


def counts(text):
    s = unicodedata.normalize("NFKC", text).replace("−", "-")
    cites = Counter()
    for match in CITE.finditer(s):
        for group in re.split("[,;]", match[1]):
            pair = re.split(r"\s*[–—-]\s*", group.strip())
            if len(pair) == 2 and max(map(len, pair)) <= 6 and 0 <= int(pair[1]) - int(pair[0]) <= 500:
                cites.update(map(str, range(int(pair[0]), int(pair[1]) + 1)))
            else:
                cites[re.sub(r"\s+", "", group)] += 1
    return Counter(DECIMAL.findall(s)), cites


def near(a, b, tolerance):
    return len(a) == len(b) and all(abs(x - y) <= tolerance for x, y in zip(a, b))


def image_audit(a, b, report):
    """Match by displayed image occurrence, not xref, PDF stream order or filename."""
    src, dst = (page.get_image_info(hashes=True) for page in (a, b))
    left, right = set(range(len(src))), set(range(len(dst)))

    def describe(im):
        return {"digest": im["digest"].hex(), "transform": [round(x, 3) for x in im["transform"]]}

    # First match identical occurrences, then explain moves and replacements.
    for same, placed, issue in [(True, True, None), (True, False, "image_moved"),
                                (False, True, "image_replaced")]:
        for i in sorted(left):
            s = src[i]
            for j in sorted(right):
                t = dst[j]
                if same and s["digest"] != t["digest"]:
                    continue
                if placed and not near(s["transform"], t["transform"], .15):
                    continue
                left.remove(i)
                right.remove(j)
                if issue:
                    report(issue, original=describe(s), translated=describe(t))
                break
    for i in sorted(left):
        report("image_missing", error=True, original=describe(src[i]))
    for j in sorted(right):
        report("image_added", translated=describe(dst[j]))
    return [len(src), len(dst)]


def load_zones(path, original):
    by_page = defaultdict(list)
    if not path:
        return by_page
    rows = json.loads(path.read_text("utf-8-sig"))
    if not isinstance(rows, list):
        raise ValueError("--protect must contain a JSON array")
    for i, obj in enumerate(rows, 1):
        if not isinstance(obj, dict):
            raise ValueError(f"Invalid protection entry #{i}")
        n, coords, name = obj.get("page"), obj.get("rect"), obj.get("name", f"region-{i}")
        if type(n) is not int or not 1 <= n <= len(original) or not isinstance(name, str):
            raise ValueError(f"Invalid page or name in protection entry #{i}")
        if not isinstance(coords, list) or len(coords) != 4 or not all(
                type(x) in (int, float) and math.isfinite(x) for x in coords):
            raise ValueError(f"Invalid rect in protection entry #{i}")
        page = original[n - 1]
        rect = fitz.Rect(coords)
        if rect.is_empty or not (page.rect * page.derotation_matrix).contains(rect):
            raise ValueError(f"{name}: empty or out-of-bounds rect on page {n}")
        by_page[n].append((name, rect))
    return by_page


def region(page, rect):
    # Coordinates are unrotated page points, just like Page.get_text().
    return page.get_pixmap(matrix=fitz.Matrix(2, 2), clip=rect * page.rotation_matrix,
                           colorspace=fitz.csRGB, alpha=False, annots=True)


def geometry(page):
    return {"rotation": page.rotation, "mediabox": list(page.mediabox),
            "cropbox": list(page.cropbox), "rect": list(page.rect)}


def verify(src, dst, manifest=None):
    result = {"original": str(src), "translated": str(dst), "errors": [], "warnings": [],
              "source_sha256": file_digest(src), "layout_sha256": file_digest(dst),
              "pages": [], "protected": []}
    with fitz.open(src) as d, fitz.open(dst) as z:
        if not all(doc.is_pdf and not doc.needs_pass and len(doc) for doc in (d, z)):
            raise ValueError("Both inputs must be readable, non-empty, unlocked PDFs")
        kind, fingerprint = z.xref_get_key(z.pdf_catalog(), "PaperLayoutSourceSHA256")
        result["source_bound"] = kind == "string" and fingerprint == result["source_sha256"]
        if kind != "null" and not result["source_bound"]:
            result["errors"].append({"code": "wrong_source"})
        zones = load_zones(manifest, d)
        result["page_counts"] = [len(d), len(z)]
        if len(d) != len(z):
            result["errors"].append({"code": "page_count", "original": len(d), "translated": len(z)})
        for n in range(len(z) + 1, len(d) + 1):
            for name, rect in zones[n]:
                result["protected"].append({"name": name, "page": n, "rect": list(rect),
                                            "match": False, "reason": "missing_page"})
        bibliography = False
        for n, (a, b) in enumerate(zip(d, z), 1):
            def report(code, error=False, **data):
                result["errors" if error else "warnings"].append({"page": n, "code": code, **data})

            g, h = geometry(a), geometry(b)
            if any(g[k] != h[k] if k == "rotation" else not near(g[k], h[k], .01) for k in g):
                report("page_geometry", error=True, original=g, translated=h)
            images = image_audit(a, b, report)
            for name, rect in zones[n]:
                p, q = region(a, rect), region(b, rect)
                if not p.width or not p.height:
                    raise ValueError(f"{name}: empty pixel region on page {n}")
                match = p.irect == q.irect and p.samples == q.samples
                entry = {"name": name, "rect": list(rect), "page": n, "match": match}
                result["protected"].append(entry)
                if not match:
                    report("protected_pixels", error=True, name=name, rect=list(rect))
            x, y = a.get_text(), b.get_text()
            for label, orig, trans in zip(("decimals", "numeric_citations"), counts(x), counts(y)):
                if orig != trans:
                    report(label, missing=dict(orig - trans), added=dict(trans - orig))
            if y.count("\ufffd") > x.count("\ufffd"):
                report("replacement_characters", count=y.count("\ufffd"))
            if x.strip() and not y.strip():
                pix = b.get_pixmap(matrix=fitz.Matrix(.5, .5), colorspace=fitz.csGRAY)
                if min(pix.samples, default=255) > 250:
                    report("blank_page", error=True)
                else:
                    report("no_selectable_text")
            # In the output, translated text often follows all original content
            # in stream order. Reconstruct visual order on mixed reference pages.
            source, target = x, y
            if APPENDIX.search(source):
                bibliography = False
            heading = REF.search(source)
            refs_only = bibliography or (heading and len(WORD.findall(source[:heading.start()])) < 5)
            if heading:
                bibliography = True
                source = source[:heading.start()]
                target = REF.split(b.get_text(sort=True), maxsplit=1)[0]
            han = len(HAN.findall(target))
            words = len(WORD.findall(source))
            result["pages"].append({"page": n, "images": images, "han": han,
                                    "reference_page": bool(refs_only)})
            if refs_only:
                continue
            if not x.strip():
                report("no_source_text")
            elif not han and (words >= 10 or (words and source.strip() == target.strip())):
                report("possibly_untranslated", unchanged=x.strip() == y.strip())
            elif words >= 80 and han < words * .18:
                report("low_chinese_coverage", han=han, source_words=words)
            else:
                prose = max(english_run(target), key=len, default="")
                if prose:
                    report("english_passage", excerpt=" ".join(prose.split())[:180])
    result["status"] = "failed" if result["errors"] else ("review" if result["warnings"] else "passed")
    return result


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("original", type=Path)
    ap.add_argument("translated", type=Path)
    ap.add_argument("--json", type=Path, help="Write the full UTF-8 report to this file")
    ap.add_argument("--protect", type=Path, help="JSON array of {page,rect,name}. Use 1-based pages "
                    "and unrotated [x0,y0,x1,y1] points from the top left. Exact RGB match at 144 dpi.")
    args = ap.parse_args()
    try:
        if args.json and args.json.exists() and any(p and p.exists() and args.json.samefile(p)
                for p in (args.original, args.translated, args.protect)):
            raise ValueError("--json must not overwrite an input")
        result = verify(args.original, args.translated, args.protect)
        if args.json:
            args.json.parent.mkdir(exist_ok=True, parents=True)
            args.json.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", "utf-8")
    except (OSError, ValueError, RuntimeError, OverflowError) as exc:
        ap.error(str(exc))
    for kind in ("errors", "warnings"):
        for item in result[kind]:
            print(kind[:-1].upper(), json.dumps(item, ensure_ascii=True))
    print(f"{result['status'].upper()}: {len(result['pages'])} page pairs, "
          f"{len(result['protected'])} regions, {len(result['errors'])} errors, "
          f"{len(result['warnings'])} warnings. Review warnings and rendered pages manually.")
    return int(bool(result["errors"]))


if __name__ == "__main__":
    sys.exit(main())
