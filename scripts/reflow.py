"""Portrait bilingual PDFs from explicitly paired text and original vector crops."""

from dataclasses import dataclass, field
from itertools import groupby
from pathlib import Path
import io

import pymupdf as fitz
from reportlab.lib.colors import HexColor
from reportlab.pdfgen import canvas

if __package__:
    from .flow_content import Group, VISUALS, groups
    from .paper_layout import lines, parse, synthetic_bold
else:
    from flow_content import Group, VISUALS, groups
    from paper_layout import lines, parse, synthetic_bold


@dataclass
class Row:
    part: str
    width: float
    height: float
    gap: float = 0
    size: float = 0
    glyphs: list = field(default_factory=list)
    crop: dict | None = None
    indent: float = 0

    @property
    def text(self):
        return "".join(g[0] for g in self.glyphs)


@dataclass
class Sheet:
    width: float
    height: float
    pages: set = field(default_factory=set)
    items: list = field(default_factory=list)
    original: bool = False

    @property
    def margin(self):
        return min(self.width * 0.105, 75)

    @property
    def top(self):
        return min(self.height * 0.067, 60)

    @property
    def bottom(self):
        return self.height - max(30, self.top * 1.12)

    def add(self, group, row, y):
        x = (self.width - row.width) / 2 if row.crop or self.original else self.margin + row.indent
        rect = [x, y, x + row.width, y + row.height]
        if x < 0 or rect[2] > self.width + 0.01 or rect[3] > self.height + 0.01:
            raise ValueError(f"{group.id}: row outside paper")
        pages = [row.crop["page"]] if row.crop else group.pages
        self.pages.update(pages)
        item = dict(id=group.id, block=group.block, type=group.kind, part=row.part,
                    pages=pages, rect=[round(n, 4) for n in rect])
        if row.crop:
            item["source"] = row.crop
        if row.size:
            item["size"] = row.size
        self.items.append((item, row))

    def record(self):
        return dict(size=[self.width, self.height], pages=sorted(self.pages),
                    items=[item for item, _ in self.items])


def _text_rows(kind, part, text, level, width):
    zh = part == "zh"
    bold = kind in ("title", "heading")
    color = "#123f42" if zh else "#172433"
    size = 10.7 if zh else 11.5
    indent = 0
    if kind == "title":
        size = 15 if zh else 18
    elif kind == "heading":
        size = (14 if level == 1 else 12.5) - (1 if zh else 0)
    elif kind == "paragraph":
        indent = 11 if zh else 0
    elif kind == "footer":
        size, color = 8.5, "#526977"
    elif part == "notes":
        size, color, indent = 9.4, "#375968", 10
    elif kind in VISUALS or kind in ("footnote", "reference", "byline", "affiliation"):
        size = 9.6 if zh else 10
    leading = size * (1.57 if zh or part == "notes" else 1.35)
    parsed = [parse(t.strip(), bold, kind == "footer", color) for t in text.splitlines() if t.strip()]
    wrapped = lines(parsed, (width - indent) / size - 0.001, 0)
    # Wrapping may drop whitespace at a break, never a printed glyph.
    before = "".join(g[0] for p in parsed for token, _ in p for g in token if g[0] != " ")
    after = "".join(g[0] for row, _, _ in wrapped for g in row if g[0] != " ")
    if before != after:
        raise ValueError("Text changed during line breaking")
    for glyphs, _, _ in wrapped:
        if not glyphs:
            continue
        extent = sum(g[2] for g in glyphs) * size
        if extent > width - indent + 0.01:
            raise ValueError("Line too wide for this paper")
        yield Row(part, extent, leading, size=size, glyphs=glyphs, indent=indent)


def _rows(src, group, sheet):
    width = sheet.width - 2 * sheet.margin
    height = sheet.bottom - sheet.top
    clips, text = [], []
    for part, value in group.parts:
        if part == "clip":
            clips.append(value)
            continue
        rows = list(_text_rows(group.kind, part, value, group.level, width))
        if not rows:
            raise ValueError(f"{group.id}: empty {part} after formatting")
        if text or clips:
            rows[0].gap = 5 if part != "zh" else 2
        text.extend(rows)
    # Reserve room for the caption on the last panel. Long notes can continue.
    caption = sum(r.height + r.gap for r in text if r.part != "notes")
    rows = []
    for i, region in enumerate(clips):
        area = fitz.Rect(region["rect"])
        w, h = area.width, area.height
        if src[region["page"] - 1].rotation % 180:
            w, h = h, w
        reserved = min(caption, height * 0.3) if i == len(clips) - 1 else 0
        scale = min(1 if group.kind == "formula" else 1.45, width / w, (height - reserved) / h)
        rows.append(Row("clip", w * scale, h * scale, 6 if i else 0, crop=region))
    return rows + text


def _range(numbers):
    runs = []
    for _, pairs in groupby(enumerate(sorted(numbers)), lambda p: p[1] - p[0]):
        nums = [n for _, n in pairs]
        runs.append(str(nums[0]) if len(nums) == 1 else f"{nums[0]}–{nums[-1]}")
    return ", ".join(runs)


def _paginate(src, content, mode):
    sheets, toc = [], []
    sheet = None
    for group in groups(src, content, mode):
        area = src[group.pages[0] - 1].rect
        if group.kind == "original":
            sheet = Sheet(area.width, area.height, original=True)
            sheet.add(group, Row("original", area.width, area.height), 0)
            sheets.append(sheet)
            sheet = None
            continue
        width, height = sorted((area.width, area.height))
        if min(width, height) < 90:
            raise ValueError(f"{group.id}: paper too small for bilingual text")
        if sheet is None or (width, height) != (sheet.width, sheet.height):
            sheet = Sheet(width, height)
            sheets.append(sheet)
            y = sheet.top
        try:
            rows = _rows(src, group, sheet)
        except ValueError as exc:
            raise ValueError(f"{group.id} source pages {group.pages}: {exc}") from exc
        total = sum(row.height + row.gap for row in rows)
        available = sheet.bottom - sheet.top
        before = 7 if group.continued else 12
        if group.kind == "heading":
            before = 17
        # Short pairs stay intact. Avoid isolated headings or a single orphan line.
        reserve = 38 if group.kind in ("heading", "title") else 0
        needed = min(total + reserve, available) if total <= available else sum(
            r.gap + r.height for r in rows[:2]
        )
        if sheet.items and y + before + needed > sheet.bottom + 0.001:
            sheet = Sheet(width, height)
            sheets.append(sheet)
            y = sheet.top
        if sheet.items:
            y += before
        if group.level:
            toc.append([group.level, group.parts[1][1].replace("**", "").replace("\n", " "), len(sheets)])
        for j, row in enumerate(rows):
            if row.height > available + 0.001:
                raise ValueError(f"{group.id}: row taller than usable page")
            remaining = row.height
            if row.crop and (j + 1 == len(rows) or not rows[j + 1].crop):
                caption = sum(r.gap + r.height for r in rows[j + 1:] if r.part != "notes")
                if remaining + caption <= available:
                    remaining += caption
            if sheet.items and y + row.gap + remaining > sheet.bottom + 0.001:
                sheet = Sheet(width, height)
                sheets.append(sheet)
                y = sheet.top
            if sheet.items:
                y += row.gap
            sheet.add(group, row, y)
            y += row.height
    offset = content.get("page_offset", 0)
    if type(offset) is not int or offset < 0:
        raise ValueError("page_offset must be a nonnegative integer")
    label = "逐句对照" if mode == "sentence" else "逐段对照"
    for number, sheet in enumerate(sheets, 1):
        if sheet.original:
            continue
        source_range = _range(n + offset for n in sheet.pages)
        footer = f"原文第 {source_range} 页    /    {label}"
        width = sheet.width - sheet.margin * 2
        page_number, = _text_rows("footer", "number", str(number), 0, width)
        page_number.indent = width - page_number.width
        labels = list(_text_rows("footer", "footer", footer, 0, page_number.indent - 6))
        if len(labels) != 1:
            labels = list(_text_rows("footer", "footer", f"原文 {source_range}", 0, page_number.indent - 6))
        if len(labels) != 1:
            raise ValueError(f"Source page range too long for footer on output page {number}")
        y = sheet.bottom + (sheet.height - sheet.bottom) * 0.36
        for row in [*labels, page_number]:
            sheet.add(Group("", "", "footer", sorted(sheet.pages), []), row, y)
    return sheets, toc


def _draw_text(c, height, item, row):
    x, y, _, bottom = item["rect"]
    size = row.size
    if (row.part == "zh" and item["type"] == "paragraph") or row.part == "notes":
        c.setStrokeColor(HexColor("#a3c4c0" if row.part == "zh" else "#7293a1"))
        c.setLineWidth(1.25)
        c.line(x - 9, height - y, x - 9, height - bottom)
    baseline = height - y - (row.height / 2 + 0.32 * size)
    for (role, color), chars in groupby(row.glyphs, lambda g: (g[1], g[3])):
        chain = list(chars)
        sub = role.startswith("sub:")
        font = role.removeprefix("sub:")
        font_size = size * (0.704 if sub else 1)
        ink = HexColor(color)
        c.setFont(font, font_size)
        c.setFillColor(ink)
        bold = synthetic_bold(font)
        if bold:
            c.setStrokeColor(ink)
            c.setLineWidth(font_size * 0.025)
        c.drawString(x, baseline - (0.144 * size if sub else 0),
                     "".join(g[0] for g in chain), mode=2 if bold else 0)
        x += sum(g[2] for g in chain) * size


def _assemble(src, sheets, toc):
    buffer = io.BytesIO()
    c = canvas.Canvas(buffer, pageCompression=1)
    for sheet in sheets:
        c.setPageSize((sheet.width, sheet.height))
        for item, row in sheet.items:
            if row.glyphs:
                _draw_text(c, sheet.height, item, row)
        if not sheet.original:
            y = (sheet.height - sheet.bottom) * 0.78
            c.setStrokeColor(HexColor("#bfcdcf"))
            c.setLineWidth(0.5)
            c.line(sheet.margin, y, sheet.width - sheet.margin, y)
        c.showPage()
    c.save()
    with fitz.open(stream=buffer.getvalue(), filetype="pdf") as doc:
        for i, sheet in enumerate(sheets):
            if sheet.original:
                n = next(iter(sheet.pages)) - 1
                doc.delete_page(i)
                doc.insert_pdf(src, from_page=n, to_page=n, start_at=i, links=False)
                continue
            for item, row in sheet.items:
                if not row.crop:
                    continue
                n = row.crop["page"] - 1
                page = src[n]
                rotation = page.rotation
                # Inspect coordinates are unrotated. Restore the displayed orientation
                # on the target, including a rotated page with a nonzero crop origin.
                if rotation:
                    page.set_rotation(0)
                try:
                    doc[i].show_pdf_page(fitz.Rect(item["rect"]), src, n, rotate=-rotation,
                                         clip=fitz.Rect(row.crop["rect"]))
                finally:
                    if rotation:
                        page.set_rotation(rotation)
        doc.set_toc(toc)
        doc.set_metadata({"title": src.metadata.get("title") or ""})
        return doc.tobytes(garbage=3, deflate=True, use_objstms=1)


def _record(content, mode, sheets, toc):
    return dict(version=1, source_sha256=content["source_sha256"], mode=mode,
                pages=[sheet.record() for sheet in sheets], toc=toc,
                page_offset=content.get("page_offset", 0))


def build(source: Path, content: dict, output: Path, mode: str) -> dict:
    """Write a fresh candidate only. The caller validates the source fingerprint and publishes."""
    output = Path(output)
    if output.exists() or output.is_symlink():
        raise FileExistsError(f"Choose a new output path: {output}")
    with fitz.open(source) as src:
        if not src.is_pdf or src.needs_pass:
            raise ValueError("Supply a readable, unlocked PDF")
        sheets, toc = _paginate(src, content, mode)
        placements = _record(content, mode, sheets, toc)
        data = _assemble(src, sheets, toc)
    with output.open("xb") as target:
        target.write(data)
    return placements


def _read_rows(page, sheet):
    """Read glyphs by baseline. Tall font ascenders must not pull text from adjacent rows."""
    flags = fitz.TEXTFLAGS_TEXT | fitz.TEXT_INHIBIT_SPACES
    chars = [char for block in page.get_text("rawdict", flags=flags)["blocks"]
             for line in block["lines"] for span in line["spans"] for char in span["chars"]]
    for item, row in sheet.items:
        if not row.glyphs:
            continue
        x, y, right, bottom = item["rect"]
        actual = "".join(c["c"] for c in chars
                         if y <= c["origin"][1] < bottom and x - 0.2 <= c["origin"][0] < right + 0.2)
        if actual != row.text:
            yield dict(code="text", id=item["id"], part=row.part, pages=item["pages"],
                       page=page.number + 1, rect=item["rect"], expected=row.text, actual=actual)


def _visual_text(doc, sheets, content):
    """Optional selectable labels catch a bad crop even when the PDF matches the plan."""
    required = {b["id"]: b["required_text"] for b in content["blocks"] if "required_text" in b}
    if not required:
        return
    observed = {key: [] for key in required}
    for i, sheet in enumerate(sheets[:len(doc)]):
        for item, row in sheet.items:
            key = item["id"]
            if row.crop and key in required:
                text = doc[i].get_text(clip=fitz.Rect(item["rect"]))
                observed[key].append((i + 1, row.crop["page"], "".join(text.split())))
    for key, labels in required.items():
        crops = observed[key]
        missing = [s for s in labels if not any("".join(s.split()) in t for _, _, t in crops)]
        if missing:
            yield dict(code="visual_text", id=key, missing=missing,
                       output_pages=[p for p, _, _ in crops], pages=[p for _, p, _ in crops])


def verify(source: Path, content: dict, output: Path, mode: str, placements: dict) -> dict:
    """Replay the approved content independently of the stored placements and candidate PDF."""
    errors, warnings = [], []
    with fitz.open(source) as src, fitz.open(output) as doc:
        sheets, toc = _paginate(src, content, mode)
        if placements != _record(content, mode, sheets, toc):
            errors.append(dict(code="placements", message="Reading order, geometry or source changed"))
        if len(doc) != len(sheets):
            errors.append(dict(code="page_count", expected=len(sheets), actual=len(doc)))
        if doc.get_toc() != toc:
            errors.append(dict(code="bookmarks", expected=toc, actual=doc.get_toc()))
        errors.extend(_visual_text(doc, sheets, content))
        for n in sorted(set().union(*(s.pages for s in sheets))):
            page = src[n - 1]
            if page.annot_xrefs():
                warnings.append(dict(code="annotations", source_page=n,
                                     message="Source links or annotations may not be transferred"))
        with fitz.open(stream=_assemble(src, sheets, toc), filetype="pdf") as replay:
            for i, sheet in enumerate(sheets[:len(doc)]):
                page, expected = doc[i], replay[i]
                info = dict(page=i + 1, pages=sorted(sheet.pages))
                if (page.rotation != expected.rotation or page.rect != expected.rect
                        or page.cropbox != expected.cropbox or page.mediabox != expected.mediabox):
                    errors.append(dict(code="geometry", **info))
                    continue
                if not sheet.original:
                    errors.extend(_read_rows(page, sheet))
                # A white overlay can leave every extracted character unchanged.
                if page.get_pixmap(dpi=144).digest != expected.get_pixmap(dpi=144).digest:
                    errors.append(dict(code="render", **info))
                    for item, row in sheet.items:
                        if row.crop:
                            rect = fitz.Rect(item["rect"])
                            if (page.get_pixmap(dpi=144, clip=rect).digest
                                    != expected.get_pixmap(dpi=144, clip=rect).digest):
                                errors.append(dict(code="visual", id=item["id"], rect=item["rect"],
                                                   page=i + 1, pages=item["pages"]))
        return dict(status="failed" if errors else "passed", mode=mode, page_count=len(doc),
                    errors=errors, warnings=warnings)
