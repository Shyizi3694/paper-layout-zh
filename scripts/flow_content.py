"""Validate the editor's reading order. Never guess sentence boundaries or translations."""

from dataclasses import dataclass
import math


VISUALS = {"figure": "图内译文", "table": "表内译文", "formula": "公式说明", "algorithm": "算法注释"}


@dataclass
class Group:
    block: str
    id: str
    kind: str
    pages: list
    parts: list
    level: int = 0
    continued: bool = False


def _text(record, key, name):
    text = record.get(key)
    if not isinstance(text, str) or not text.strip():
        raise ValueError(f"{name}: missing {key}")
    if any(ord(c) < 32 and c not in "\t\r\n" or c == "\ufffd" for c in text):
        raise ValueError(f"{name}: invalid character in {key}")
    if "[[eq:" in text or "[[refs]]" in text:
        raise ValueError(f"{name}: replace region placeholder with a separate block")
    return text.strip().replace("\r\n", "\n").replace("\r", "\n")


def _pair(record, name):
    return [(lang, _text(record, lang, name)) for lang in ("en", "zh")]


def _pages(record, name, allowed):
    pages = record.get("pages")
    if (not isinstance(pages, list) or not pages
            or any(type(n) is not int or n not in allowed for n in pages)
            or pages != sorted(set(pages))):
        raise ValueError(f"{name}: pages must be increasing 1-based source pages")
    return pages


def _regions(record, name, pages, src):
    regions = record.get("regions")
    if "rect" in record:
        if len(pages) != 1 or regions is not None:
            raise ValueError(f"{name}: use regions with page and rect for multiple crops")
        regions = [{"page": pages[0], "rect": record["rect"]}]
    if not isinstance(regions, list) or not regions:
        raise ValueError(f"{name}: missing source rect or regions")
    for region in regions:
        if not isinstance(region, dict):
            raise ValueError(f"{name}: invalid source region")
        n, rect = region.get("page"), region.get("rect")
        if type(n) is not int or n not in pages:
            raise ValueError(f"{name}: region page {n} outside pages {pages}")
        if (not isinstance(rect, list) or len(rect) != 4
                or any(type(x) not in (int, float) or not math.isfinite(x) for x in rect)):
            raise ValueError(f"{name}: invalid rect on source page {n}")
        page = src[n - 1]
        area = page.rect * page.derotation_matrix
        if not (0 <= rect[0] < rect[2] <= area.width + 0.001
                and 0 <= rect[1] < rect[3] <= area.height + 0.001):
            raise ValueError(f"{name}: rect outside unrotated source page {n}")
    if {r["page"] for r in regions} != set(pages):
        raise ValueError(f"{name}: regions do not cover pages {pages}")
    return regions


def groups(src, content, mode):
    if mode not in ("sentence", "paragraph"):
        raise ValueError(f"Unknown reading mode: {mode}")
    if (not isinstance(content, dict) or type(content.get("version")) is not int
            or content["version"] != 1 or not isinstance(content.get("blocks"), list)
            or not content["blocks"]):
        raise ValueError("Expected version 1 with a nonempty blocks array")
    ids, originals, selected = set(), set(), set()
    level = 0

    def unique(name):
        if not isinstance(name, str) or not name.strip() or name in ids:
            raise ValueError(f"Missing or duplicate content id: {name!r}")
        ids.add(name)
        return name

    for block in content["blocks"]:
        if not isinstance(block, dict):
            raise ValueError("Expected a content block object")
        name = unique(block.get("id"))
        kind = _text(block, "type", name)
        pages = _pages(block, name, range(1, len(src) + 1))
        if kind == "original" and originals.intersection(pages):
            raise ValueError(f"{name}: original source page repeated")
        if kind == "original":
            originals.update(pages)
        else:
            selected.update(pages)
        if originals & selected:
            raise ValueError(f"{name}: original and reflow overlap on {sorted(originals & selected)}")
        if kind != "paragraph" and "sentences" in block:
            raise ValueError(f"{name}: sentences require a paragraph")
        if kind not in VISUALS and "notes" in block:
            raise ValueError(f"{name}: use a separate footnote block")
        if "required_text" in block:
            anchors = block["required_text"]
            if (kind not in VISUALS or not isinstance(anchors, list) or not anchors
                    or any(not isinstance(t, str) or not t.strip() for t in anchors)):
                raise ValueError(f"{name}: required_text needs nonempty strings on a visual")
        if kind in VISUALS:
            regions = _regions(block, name, pages, src)
            parts = [("clip", region) for region in regions]
            if "en" in block or "zh" in block:
                parts.extend(_pair(block, name))
            if "notes" in block:
                parts.append(("notes", VISUALS[kind] + "  " + _text(block, "notes", name)))
            yield Group(name, name, kind, pages, parts)
            continue
        if "regions" in block or "rect" in block:
            _regions(block, name, pages, src)
        if kind == "original":
            if len(pages) != 1 or any(k in block for k in ("en", "zh", "rect", "regions")):
                raise ValueError(f"{name}: original takes one complete page")
            yield Group(name, name, kind, pages, [])
        elif kind in ("reference", "byline"):
            if "zh" in block:
                raise ValueError(f"{name}: keep one original {kind}")
            yield Group(name, name, kind, pages, [("en", _text(block, "en", name))])
        elif kind in ("title", "heading", "footnote", "affiliation"):
            if kind == "heading":
                current = block.get("level", 1)
                if type(current) is not int or not 1 <= current <= min(6, level + 1):
                    raise ValueError(f"{name}: invalid heading level or skipped parent")
                level = current
            yield Group(name, name, kind, pages, _pair(block, name), level if kind == "heading" else 0)
        elif kind == "paragraph":
            if "sentences" not in block:
                if mode == "sentence":
                    raise ValueError(f"{name}: sentence mode needs reviewed sentences")
                yield Group(name, name, kind, pages, _pair(block, name))
                continue
            sentences = block["sentences"]
            if not isinstance(sentences, list) or not sentences:
                raise ValueError(f"{name}: expected nonempty sentences")
            pairs = []
            for i, sentence in enumerate(sentences, 1):
                if not isinstance(sentence, dict):
                    raise ValueError(f"{name}: invalid sentence {i}")
                key = unique(sentence.get("id", f"{name}.{i}"))
                refs = _pages(sentence, key, pages) if "pages" in sentence else pages
                if "regions" in sentence or "rect" in sentence:
                    _regions(sentence, key, refs, src)
                pairs.append(Group(name, key, kind, refs, _pair(sentence, key), continued=i > 1))
            if {p for pair in pairs for p in pair.pages} != set(pages):
                raise ValueError(f"{name}: sentence pages do not cover paragraph")
            if mode == "sentence":
                yield from pairs
            else:
                en = " ".join(pair.parts[0][1] for pair in pairs)
                zh = "".join(pair.parts[1][1] for pair in pairs)
                if "en" in block and _text(block, "en", name).split() != en.split():
                    raise ValueError(f"{name}: paragraph English disagrees with sentences")
                if "zh" in block:
                    zh = _text(block, "zh", name)
                yield Group(name, name, kind, pages, [("en", en), ("zh", zh)])
        else:
            raise ValueError(f"{name}: unknown block type {kind!r}")
