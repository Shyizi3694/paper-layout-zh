"""Re-typeset chosen PDF regions. Coordinates are unrotated, top-left PDF points."""

import io
import json
import math
import re
import tempfile
import unicodedata
from pathlib import Path
import pymupdf as fitz
from reportlab.pdfgen import canvas
from reportlab.lib.colors import HexColor

if __package__:
    from .fonts import glyph, register_fonts as _register_fonts, synthetic_bold
    from .inspect_pages import file_digest
else:
    from fonts import glyph, register_fonts as _register_fonts, synthetic_bold
    from inspect_pages import file_digest


badstart = "。！？：，；、…’”」』】）》〉〕）.,!?：:+%)]}⟩·"
badend = "（“‘《「【『〈〔([{⟨"
tok = re.compile(
    r"https?://[a-zA-Z0-9./?&_:=%+#~-]+|\[[0-9 ,–\-]+\]|[A-Za-z0-9_]+(?:[-./][A-Za-z0-9_]+)*%?|.\u0302|.\u0304|."
)
# Preserve variable subscripts without changing identifiers of tools, URLs or files.
MATH = re.compile(
    r"(?<![A-Za-z0-9_])([a-zA-ZŷŶṼρ][̂ᵏ]?)_([A-Za-z]+|\[[0-9,t]+\]|\((?:\([^()]+\)|[^()])+\))(?![A-Za-z0-9_])"
)


def parse(t, b, small, cc):
    t = (
        t.replace("\t", "  ")
        .replace("\u00ad", "")
        .replace("\u200b", "")
        .replace("\xa0", " ")
    )
    parts = []
    for i, seg in enumerate(t.split("**")):
        bold = b or bool(i % 2)
        seq = []
        pos = 0
        for m in MATH.finditer(seg):
            seq.extend(tok.findall(seg[pos : m.start()]))
            seq.append(m.group(0))
            pos = m.end()
        seq.extend(tok.findall(seg[pos:]))
        for text in seq:
            color = (
                "#1658a1"
                if (re.fullmatch(r"\[[0-9 ,–\-]+\]", text) and cc == "#111111")
                or text.startswith("http")
                else cc
            )
            m = MATH.fullmatch(text)
            if m:
                letters = [(c, *glyph(c, bold, small), color) for c in m[1]]
                for c in m[2]:
                    f, adv = glyph(c, bold, small)
                    letters.append((c, "sub:" + f, adv * 0.704, color))
            else:
                letters = [(c, *glyph(c, bold, small), color) for c in text]
            if parts and (
                text[0] in badstart
                or parts[-1][-1][0] in badend
                or unicodedata.combining(text[0])
            ):
                parts[-1].extend(letters)
            else:
                parts.append(letters)
    return [(p, sum(j[2] for j in p)) for p in parts]


def _split_long_token(token, width):
    # Wide citation groups depend on the chosen Latin face. Break at commas
    # before resorting to glyph wrapping, so [12, 345] never becomes 3\n45.
    text = "".join(g[0] for g in token)
    if re.search(r"\[[0-9 ,–\-]+\]", text):
        start = 0
        for sep in re.finditer(r", *", text):
            end = sep.end()
            chunk = token[start:end]
            if sum(g[2] for g in chunk) <= width:
                yield chunk
            else:
                yield from ([g] for g in chunk)
            start = end
        token = token[start:]
        if token and sum(g[2] for g in token) <= width:
            yield token
            return
    yield from ([g] for g in token)


def lines(ps, m, indent):
    rows = []
    for k, para in enumerate(ps):
        r = []
        off = indent if (indent > 0 or k != 0) else 0
        off = abs(off)
        w = off

        def emit(end):
            while r and r[-1][0] == " ":
                r.pop()
            rows.append((r, off, end))

        for token, sz in para:
            if r and w + sz > m + 0.0001:
                emit(False)
                r = []
                w = off = 0
            if not r and token[0][0] == " " and rows:
                continue
            if sz > m - off + 0.001:
                for chunk in _split_long_token(token, m):
                    advance = sum(gl[2] for gl in chunk)
                    if w + advance > m + 0.0001:
                        if r:
                            emit(False)
                            r = []
                        w = off = 0
                    r.extend(chunk)
                    w += advance
            else:
                r.extend(token)
                w += sz
        emit(True)
    return rows


def render(
    c,
    height_pt,
    x0,
    y0,
    x1,
    y1,
    t,
    size,
    bold,
    align,
    indent,
    lead,
    color,
    valign,
    pad,
    kind,
):
    x0 += pad
    x1 -= pad
    y0 += pad
    y1 -= pad
    w = x1 - x0
    h = y1 - y0
    if w <= 0 or h <= 0:
        raise ValueError((t, x0, y0, x1, y1))
    small = kind == "label"
    ps = [parse(par, bold, small, color) for par in t.split("\n")]

    def place(size):
        if small or kind == "head":
            maxline = max(sum(a[1] for a in p) for p in ps)
            if maxline * size <= w * 1.22 and h < 1.85 * size * len(ps):
                size = min(size, w / max(0.001, maxline) * 0.999)
        rows = lines(ps, w / size - 0.00001, indent)
        return size, rows, (0.985 + (len(rows) - 1) * lead) * size

    s, rows, height = place(size)
    if height > h + 0.02:
        if place(0.75)[2] > h:
            raise ValueError(f"Region too small: {t[:20]}")
        lo = 0.75
        hi = size
        for i in range(14):
            v = (lo + hi) / 2
            if place(v)[2] <= h:
                lo = v
            else:
                hi = v
        s, rows, height = place(lo)
    # Guarantee minimum margins at the edges even for tightly set single lines.
    dy = s * lead
    if valign == "fit" and len(rows) > 1:
        dy = min((h - s * 1.0) / (len(rows) - 1), s * max(lead, 1.55))
    top = y0
    if valign == "center" or (valign == "fit" and len(rows) == 1):
        top += (h - height) / 2
    if valign == "bottom":
        top += h - height
    for j, (r, off, end) in enumerate(rows):
        span = sum(g[2] for g in r) * s
        x = x0 + off * s
        length = x1 - x
        if align == "center":
            x += (length - span) / 2
        if align == "right":
            x += length - span
        yy = top + dy * j + 0.839 * s
        if x < x0 - 0.1 or x + span > x1 + 0.1 or yy + 0.13 * s > y1 + 0.15:
            raise ValueError(f"Text outside region {(x0, y0, x1, y1)}: {t[:20]}")
        gap = 0

        def stretch(a, b):
            return (
                ord(a[0]) >= 0x2E80 or ord(b[0]) >= 0x2E80 or a[0] == " "
            ) and not unicodedata.combining(b[0])

        if not end and align == "justify" and len(r) > 1:
            div = sum(stretch(a, b) for a, b in zip(r, r[1:]))
            if div:
                gap = max(0, min(0.21 * s, (length - span) / div))
        prev = None
        chain = []
        start = x

        def finish():
            if chain:
                f = chain[0][1]
                sub = f.startswith("sub:")
                font_name = f.removeprefix("sub:")
                font_size = s * (0.704 if sub else 1.0)
                ink = HexColor(chain[0][3])
                c.setFillColor(ink)
                c.setFont(font_name, font_size)
                baseline = height_pt - yy - (s * 0.144 if sub else 0)
                text = "".join(g[0] for g in chain)
                if synthetic_bold(font_name):
                    c.saveState()
                    c.setStrokeColor(ink)
                    c.setLineWidth(font_size * 0.025)
                    c.drawString(start, baseline, text, mode=2)
                    c.restoreState()
                else:
                    c.drawString(start, baseline, text)

        for g in r:
            shift = gap if prev and stretch(prev, g) else 0
            if prev and (shift > 0.0001 or g[1] != prev[1] or g[3] != prev[3]):
                finish()
                x += shift
                start = x
                chain = []
            chain.append(g)
            x += g[2] * s
            prev = g
        finish()
    return s, len(rows), h - (dy * (len(rows) - 1) + s)


class Pg:
    def __init__(self, d, n):
        self.d = d
        self.n = n
        self.src = d.src[n - 1]
        self.t = d.pages.get(n, [""])
        self.items = []

    def text(self, t):
        if isinstance(t, int):
            if not 0 < t < len(self.t):
                raise IndexError(f"Page {self.n} has no draft line {t}")
            return self.t[t]
        if isinstance(t, (list, tuple, range)):
            return "\n".join(self.text(x) for x in t)
        return str(t)

    def mark(self, t):
        self.d.toc.append([1, self.text(t).replace("**", ""), self.n])

    def blank(self, x0, y0, x1, y1, fill="#ffffff"):
        self.items.append(("blank", (x0, y0, x1, y1), fill))

    def line(self, x0, y0, x1, y1, width=0.5, color="#111111"):
        self.items.append(("line", (x0, y0, x1, y1), width, color))

    def box(
        self,
        x0,
        y0,
        x1,
        y1,
        t,
        size=10,
        *,
        bold=False,
        align="justify",
        indent=0,
        lead=1.23,
        fill="#ffffff",
        color="#111111",
        valign="fit",
        pad=0,
        kind="body",
        erase=True,
    ):
        if (
            align not in ("justify", "center", "left", "right")
            or valign not in ("top", "fit", "center", "bottom")
            or not all(math.isfinite(v) for v in (size, lead, indent, pad))
            or min(lead, size) <= 0
        ):
            raise ValueError(f"Page {self.n} invalid text settings")
        t = self.text(t)
        if re.search(r"\[\[(?:eq:|refs\]\])", t):
            raise ValueError(
                f"Page {self.n} contains a region placeholder. Keep the source fragment untouched."
            )
        if not t.strip():
            raise ValueError("Use blank() explicitly to remove text.")
        if erase:
            self.blank(x0, y0, x1, y1, fill)
        self.items.append(
            (
                "text",
                (x0, y0, x1, y1),
                t,
                size,
                bold,
                align,
                indent,
                lead,
                color,
                valign,
                pad,
                kind,
            )
        )

    def head(self, *args, **kw):
        if len(args) < 6:
            kw.setdefault("size", 11)
        kw.setdefault("bold", True)
        kw.setdefault("align", "left")
        kw.setdefault("kind", "head")
        kw.setdefault("valign", "center")
        self.box(*args, **kw)

    def cap(self, *args, **kw):
        if len(args) < 6:
            kw.setdefault("size", 9)
        kw.setdefault("kind", "cap")
        self.box(*args, **kw)

    def label(self, *args, **kw):
        if len(args) < 6:
            kw.setdefault("size", 8)
        kw.setdefault("kind", "label")
        kw.setdefault("align", "center")
        kw.setdefault("valign", "center")
        self.box(*args, **kw)


def read_draft(path):
    """Optional page-delimited scratch text. Never render the file as a document."""
    rows = {}
    page = None
    for line in Path(path).read_text("utf-8-sig").splitlines():
        line = line.strip()
        if not line:
            continue
        match = re.fullmatch(r"##\s+([1-9]\d*)", line)
        if match:
            page = int(match[1])
            if page in rows:
                raise ValueError(f"Duplicate draft page {page}")
            rows[page] = [""]
        elif page is not None:
            rows[page].append(re.sub(r"^(?:### |>\s*)", "", line))
    if not rows:
        raise ValueError("No page headings in draft. Use ## 1 on its own line.")
    return rows


def _citation_links(source, output):
    """Re-anchor unambiguous numbered internal citations to the new text positions."""
    original = {x for x, t, _ in source.annot_xrefs() if t == fitz.PDF_ANNOT_LINK}
    retained = {x for x, t, _ in output.annot_xrefs() if t == fitz.PDF_ANNOT_LINK}
    lost = original - retained
    if not lost:
        return
    restored = 0
    try:
        by_number = {}
        # Only recognize named TeX citation destinations with explicit page and point.
        for link in source.get_links() if not source.rotation else ():
            if link.get("xref") not in lost or not str(
                link.get("nameddest", "")
            ).startswith("cite."):
                continue
            page, point = link.get("page", -1), link.get("to")
            match = re.fullmatch(
                r"[\s\[,–—-]*(\d{1,6})[\s,\]–—-]*", source.get_textbox(link["from"])
            )
            if (
                match
                and isinstance(point, fitz.Point)
                and 0 <= page < len(source.parent)
                and not source.parent[page].rotation
            ):
                by_number.setdefault(match[1], []).append((page, point.x, point.y))
        if by_number:
            locations = {}
            for block in output.get_text("rawdict", flags=fitz.TEXTFLAGS_TEXT)[
                "blocks"
            ]:
                for line in block["lines"]:
                    chars = [c for s in line["spans"] for c in s["chars"]]
                    text = "".join(c["c"] for c in chars)
                    if len(text) != len(chars):
                        continue
                    for group in re.finditer(
                        r"\[\s*\d+(?:\s*[,–—-]\s*\d+)*\s*\]", text
                    ):
                        for m in re.finditer(r"\d+", group[0]):
                            i, j = (
                                group.start() + m.start(),
                                group.start() + m.end() - 1,
                            )
                            area = fitz.Rect(chars[i]["bbox"]) | fitz.Rect(
                                chars[j]["bbox"]
                            )
                            locations.setdefault(m[0], []).append(area)
            for key, targets in by_number.items():
                areas = locations.get(key, [])
                if len(set(targets)) != 1 or len(areas) != len(targets):
                    continue
                page, x, y = targets[0]
                for rect in areas:
                    output.insert_link(
                        {
                            "kind": fitz.LINK_GOTO,
                            "from": rect,
                            "page": page,
                            "to": fitz.Point(x, y),
                        }
                    )
                    restored += 1
    except (IndexError, KeyError, TypeError, RuntimeError, ValueError) as exc:
        print("CHECK page", source.number + 1, "citation links:", exc)
    if restored != len(lost):
        print(
            "CHECK page",
            source.number + 1,
            "lost links",
            len(lost) - restored,
            "restored citations",
            restored,
        )


class Paper:
    """Collect edits against a read-only PDF and generate a fresh PDF in save()."""

    def __init__(
        self, source, output, draft=None, *, title=None, stats=None, overwrite=False
    ):
        self.path = Path(source).expanduser().resolve(strict=True)
        self.output = Path(output).expanduser().absolute()
        self.stats = Path(stats).expanduser().absolute() if stats else None
        self.draft = Path(draft).expanduser().resolve(strict=True) if draft else None
        self.overwrite = overwrite
        self.title = title
        self._check_targets()
        self.source_digest = file_digest(self.path)
        self.pages = read_draft(self.draft) if draft else {}
        self.src = fitz.open(self.path)
        if not self.src.is_pdf or self.src.needs_pass:
            self.src.close()
            raise ValueError("Supply a readable, unlocked PDF.")
        self.toc = []
        self.pg = {}

    def _check_targets(self):
        if self.output.suffix.lower() != ".pdf" or (
            self.stats and self.stats.suffix.lower() != ".json"
        ):
            raise ValueError("Choose .pdf for output and .json for optional stats.")
        for path in filter(None, (self.output, self.stats)):
            for original in filter(None, (self.path, self.draft)):
                if path.resolve() == original or (
                    path.exists() and path.samefile(original)
                ):
                    raise ValueError(f"Refusing to replace input: {path}")
            if path.is_symlink() or (path.exists() and not self.overwrite):
                raise FileExistsError(f"Choose a new output path: {path}")

    def __getitem__(self, n):
        if type(n) is not int or not 1 <= n <= len(self.src):
            raise IndexError(f"Use a 1-based page number in 1..{len(self.src)}: {n}")
        if n not in self.pg:
            self.pg[n] = Pg(self, n)
        return self.pg[n]

    def _layer(self, doc, pages, stats):
        buffer = io.BytesIO()
        c = canvas.Canvas(
            buffer, pagesize=tuple(doc[pages[0] - 1].rect)[2:], pageCompression=1
        )
        for n in pages:
            p = doc[n - 1]
            items = self.pg[n].items
            # Work in the same space used by get_text, even for rotated crops.
            rotation = p.rotation
            if rotation:
                p.set_rotation(0)
            w, h = p.rect.width, p.rect.height
            c.setPageSize((w, h))
            if any(p.annots(types=[fitz.PDF_ANNOT_REDACT])):
                raise ValueError(
                    f"Page {n} contains pending redactions. Use a clean source."
                )
            for kind, (a, b, e, f), *_ in items:
                if (
                    not all(math.isfinite(v) for v in (a, b, e, f))
                    or min(a, e) < -0.01
                    or min(b, f) < -0.01
                    or max(a, e) > w + 0.01
                    or max(b, f) > h + 0.01
                    or (kind != "line" and (a >= e or b >= f))
                ):
                    raise ValueError(
                        f"Page {n}: invalid {kind} region {(a, b, e, f)}, page {w} x {h}"
                    )
            erase = [item for item in items if item[0] == "blank"]
            if erase:
                for _, rect, _ in erase:
                    r = fitz.Rect(rect)
                    dx = min(1.05, 0.09 * r.width)
                    dy = min(1.25, 0.18 * r.height)
                    p.add_redact_annot(
                        r + (dx, dy, -dx, -dy), fill=False, cross_out=False
                    )
                # Keep vector art and raster pixels. Paint only requested masks below.
                p.apply_redactions(
                    images=fitz.PDF_REDACT_IMAGE_NONE,
                    graphics=fitz.PDF_REDACT_LINE_ART_NONE,
                    text=fitz.PDF_REDACT_TEXT_REMOVE,
                )
            for _, (a, b, e, f), fill in erase:
                if fill:
                    c.setFillColor(HexColor(fill))
                    c.rect(a, h - f, e - a, f - b, fill=1, stroke=0)
            for el in items:
                if el[0] == "line":
                    a, b, e, f = el[1]
                    c.setStrokeColor(HexColor(el[3]))
                    c.setLineWidth(el[2])
                    c.line(a, h - b, e, h - f)
                elif el[0] == "text":
                    s, count, free = render(c, h, *el[1], *el[2:])
                    flags = []
                    if s < el[3] * 0.78 or s < (7.5 if el[-1] == "body" else 4.5):
                        flags.append("small")
                    if free > max(24, 2.8 * s) and el[-1] in ("body", "cap"):
                        flags.append("space")
                    if free < -0.4:
                        flags.append("overflow")
                    stats.append(
                        dict(
                            page=n,
                            rect=el[1],
                            size=round(s, 2),
                            requested=el[3],
                            lines=count,
                            free=round(free, 1),
                            kind=el[-1],
                            flags=flags,
                            text=el[2],
                        )
                    )
                    if flags:
                        print(
                            "CHECK",
                            n,
                            ",".join(flags),
                            el[1],
                            round(s, 2),
                            "lines",
                            count,
                            "free",
                            round(free, 1),
                            el[2][:22],
                        )
            c.showPage()
            if rotation:
                p.set_rotation(rotation)
        c.save()
        return fitz.open(stream=buffer.getvalue(), filetype="pdf")

    def save(self):
        self._check_targets()
        if file_digest(self.path) != self.source_digest:
            raise ValueError("Source PDF changed while preparing the layout")
        pages = sorted(n for n, p in self.pg.items() if p.items)
        if not pages:
            raise ValueError("No edits scheduled. Add regions with paper[n].box(...).")
        _register_fonts()
        stats = []
        old = fitz.TOOLS.set_small_glyph_heights()
        fitz.TOOLS.set_small_glyph_heights(True)
        try:
            with fitz.open(self.path) as doc:
                with self._layer(doc, pages, stats) as layer:
                    for i, n in enumerate(pages):
                        p = doc[n - 1]
                        rotation = p.rotation
                        if rotation:
                            p.set_rotation(0)
                        p.show_pdf_page(p.rect, layer, i)
                        _citation_links(self.src[n - 1], p)
                        if rotation:
                            p.set_rotation(rotation)
                if self.toc:
                    doc.set_toc(sorted(self.toc, key=lambda a: a[2]))
                if self.title:
                    doc.set_metadata({**doc.metadata, "title": self.title})
                # Bind reusable layouts to this source without exposing its local path.
                doc.xref_set_key(doc.pdf_catalog(), "PaperLayoutSourceSHA256",
                                 fitz.get_pdf_str(self.source_digest))
                self.output.parent.mkdir(parents=True, exist_ok=True)
                with tempfile.TemporaryDirectory(dir=self.output.parent) as temp:
                    pdf = Path(temp) / "assembled.pdf"
                    doc.save(pdf, garbage=3, deflate=True, use_objstms=1)
                    with fitz.open(pdf) as check:
                        if len(check) != len(self.src):
                            raise ValueError("Unexpected page count")
                        for i in range(len(check)):
                            if (
                                check[i].rect != self.src[i].rect
                                or check[i].rotation != self.src[i].rotation
                            ):
                                raise ValueError(f"Page {i + 1} geometry changed")
                    self._check_targets()
                    pdf.replace(self.output)
                if self.stats:
                    self.stats.parent.mkdir(parents=True, exist_ok=True)
                    self.stats.write_text(
                        json.dumps(stats, ensure_ascii=False, indent=1), "utf-8"
                    )
        finally:
            fitz.TOOLS.set_small_glyph_heights(bool(old))
        print("WROTE", self.output, "edited pages", len(pages), "of", len(self.src))
        return self.output

    def close(self):
        self.src.close()
