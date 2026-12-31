"""Portable, local font selection for ReportLab. No font downloads or OS installs."""

import copy
import io
import json
import os
import struct
import sys
from functools import lru_cache
from pathlib import Path

import pymupdf as fitz
import reportlab
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont, TTFontFile

# File names only guide discovery. Check the actual outlines, collection face,
# embedding flags and character map before passing a face to the PDF renderer.
_CJK = ("zh", "zhb", "sans", "sansb")
_SANS = (
    "PingFang.ttc",
    "STHeiti Medium.ttc",
    "STHeiti Light.ttc",
    "NotoSansSC-Regular.ttf",
    "NotoSansCJK-Regular.ttc",
    "wqy-zenhei.ttc",
    "wqy-microhei.ttc",
    "DroidSansFallbackFull.ttf",
    "Arial Unicode.ttf",
)
_NAMES = {
    "zh": (
        "simsun.ttc",
        "Songti.ttc",
        "STSong.ttf",
        "NotoSerifSC-Regular.ttf",
        "NotoSerifCJK-Regular.ttc",
        "msyh.ttc",
        *_SANS,
    ),
    "zhb": (
        "simhei.ttf",
        "msyhbd.ttc",
        "NotoSansSC-Bold.ttf",
        "NotoSansCJK-Bold.ttc",
        "PingFang.ttc",
        "STHeiti Medium.ttc",
        "Songti.ttc",
    ),
    "latin": (
        "times.ttf",
        "Times New Roman.ttf",
        "Times.ttc",
        "LiberationSerif-Regular.ttf",
        "DejaVuSerif.ttf",
    ),
    "latinb": (
        "timesbd.ttf",
        "Times New Roman Bold.ttf",
        "Times.ttc",
        "LiberationSerif-Bold.ttf",
        "DejaVuSerif-Bold.ttf",
    ),
    "sans": ("msyh.ttc", *_SANS),
    "sansb": (
        "msyhbd.ttc",
        "NotoSansSC-Bold.ttf",
        "NotoSansCJK-Bold.ttc",
        "PingFang.ttc",
        "STHeiti Medium.ttc",
    ),
    "cal": ("calibri.ttf", "Arial.ttf", "LiberationSans-Regular.ttf"),
    "math": (
        "cambria.ttc",
        "Cambria Math.ttf",
        "STIXTwoMath-Regular.ttf",
        "NotoSansMath-Regular.ttf",
        "DejaVuMathTeXGyre.ttf",
    ),
    "sym": ("seguisym.ttf", "Apple Symbols.ttf", "DejaVuSans.ttf", "Arial Unicode.ttf"),
}
_PROBE = {
    "latin": "AZaz09",
    "latinb": "AZaz09",
    "cal": "AZaz09",
    "math": "∑≤α",
    "sym": "→±",
    "extended": "ℝ⟨⟩ᵀₜ−ϕ",
}
_FALLBACKS = ("zh", "latin", "sans", "cal", "math", "sym", "cjk", "vera", "extended")
_FACES = {}


def font_dirs():
    home = Path.home()
    if sys.platform == "win32":
        yield Path(os.environ.get("WINDIR", "C:/Windows")) / "Fonts"
        yield (
            Path(os.environ.get("LOCALAPPDATA", home / "AppData/Local"))
            / "Microsoft/Windows/Fonts"
        )
    elif sys.platform == "darwin":
        yield home / "Library/Fonts"
        yield Path("/Library/Fonts")
        yield Path("/System/Library/Fonts")
    else:
        yield Path(os.environ.get("XDG_DATA_HOME", home / ".local/share")) / "fonts"
        yield home / ".fonts"
        for path in os.environ.get(
            "XDG_DATA_DIRS", "/usr/local/share:/usr/share"
        ).split(":"):
            if path and Path(path).is_absolute():
                yield Path(path) / "fonts"


def _settings():
    mode = os.environ.get("PAPER_ZH_FONT_MODE", "auto")
    if mode not in {"auto", "bundled"}:
        raise ValueError("PAPER_ZH_FONT_MODE must be auto or bundled")
    if mode == "bundled":
        return {}, []
    root = os.environ.get("PAPER_ZH_FONTS")
    roots = [Path(root).expanduser()] if root else list(font_dirs())
    overrides = {}
    mapping = os.environ.get("PAPER_ZH_FONT_MAP")
    if mapping:
        path = Path(mapping).expanduser()
        settings = json.loads(path.read_text("utf-8-sig"))
        if not isinstance(settings, dict):
            raise ValueError("PAPER_ZH_FONT_MAP must point to a JSON object")
        for role, pair in settings.items():
            if (
                role not in _NAMES
                or not isinstance(pair, list)
                or len(pair) != 2
                or not isinstance(pair[0], str)
                or type(pair[1]) is not int
                or pair[1] < 0
            ):
                raise ValueError(
                    f"Invalid font map entry {role!r}, expected [filename, nonnegative TTC index]"
                )
            file = Path(pair[0]).expanduser()
            if not file.is_absolute():
                options = [
                    p / file
                    for p in [*([roots[0]] if root else []), path.parent, *roots]
                ]
                file = next((p for p in options if p.is_file()), options[0])
            overrides[role] = (file, pair[1])
    return overrides, roots


def _faces_in_file(data):
    """Return available TrueType indices; CFF and invalid collection entries are skipped."""
    if data[:4] == b"ttcf":
        count = int.from_bytes(data[8:12], "big")
        if not 0 < count <= 256 or len(data) < 12 + 4 * count:
            return
        offsets = struct.unpack_from(f">{count}I", data, 12)
    else:
        offsets = (0,)
    for i, offset in enumerate(offsets):
        if data[offset : offset + 4] in (b"\x00\x01\x00\x00", b"true"):
            yield i


def _ranked_indices(data, role):
    faces = []
    for i in _faces_in_file(data):
        try:
            info = TTFontFile(io.BytesIO(data), charInfo=False, subfontIndex=i)
            family = bytes(info.name).lower()
            style = bytes(info.styleName or b"").lower()
        except Exception:
            # Collections may mix supported and unsupported faces.
            continue
        if b"italic" in style or b"oblique" in style:
            continue
        bold = any(x in style + family for x in (b"bold", b"heavy", b"medium", b"demi"))
        region = role in _CJK and any(
            x in family for x in (b"tc-", b"hk-", b"jp-", b"kr-")
        )
        order = (
            region,
            bold != role.endswith("b"),
            role == "math" and b"math" not in family,
            role in _CJK and b"sc-" not in family,
            b"regular" not in style,
            i,
        )
        faces.append(order)
    return [rank[-1] for rank in sorted(faces)]


def _load(role, source, index=0):
    font = TTFont(role, io.BytesIO(source), subfontIndex=index)
    face = font.face
    if "glyf" not in face.table or "fvar" in face.table:
        raise ValueError("a static TrueType font is required")
    if "OS/2" in face.table:
        flags = int.from_bytes(face.get_table("OS/2")[8:10], "big")
        if flags & 0x302:
            raise ValueError("font restricts embedding or subsetting")
    probe = (
        _PROBE.get(role, "中文论文，。") if role not in ("vera", "verab") else "AZaz09"
    )
    if not all(face.charToGlyph.get(ord(c)) for c in probe):
        raise ValueError(f"missing required glyphs for {role}: {probe}")
    face.makeSubset([ord(c) for c in probe])
    return font


def _register(role, font):
    pdfmetrics.registerFont(font)
    _FACES[role] = pdfmetrics.getFont(role).face


def register_fonts():
    if _FACES:
        return _FACES
    overrides, roots = _settings()
    candidates = {}
    wanted = {name.lower() for names in _NAMES.values() for name in names}
    for root in roots:
        for parent, dirs, files in os.walk(root):
            dirs.sort()
            for name in sorted(files):
                if name.lower() in wanted:
                    candidates.setdefault(name.lower(), []).append(Path(parent) / name)

    # Use the TrueType programs shipped with the two pinned dependencies. Subset
    # them just like local fonts so that readers don't need fonts installed.
    vera = Path(reportlab.__file__).parent / "fonts"
    resolved = {
        "extended": _load(
            "extended",
            (
                Path(__file__).resolve().parents[1] / "assets" / "DejaVuSans.ttf"
            ).read_bytes(),
        ),
        "cjk": _load("cjk", fitz.Font("cjk").buffer),
        "vera": _load("vera", (vera / "Vera.ttf").read_bytes()),
        "verab": _load("verab", (vera / "VeraBd.ttf").read_bytes()),
    }
    loaded = {}
    for role, names in _NAMES.items():
        if role in overrides:
            path, index = overrides[role]
            try:
                data = path.read_bytes()
                if index not in _faces_in_file(data):
                    raise ValueError("not a TrueType face at this index")
                resolved[role] = _load(role, data, index)
            except Exception as exc:
                raise ValueError(
                    f"PAPER_ZH_FONT_MAP: {role}={path} face {index}: {exc}"
                ) from exc
            continue
        for path in (p for name in names for p in candidates.get(name.lower(), ())):
            try:
                data = path.read_bytes()
                for idx in _ranked_indices(data, role):
                    try:
                        key = (path, idx)
                        cached = loaded.get(key)
                        if cached and all(
                            cached.face.charToGlyph.get(ord(c))
                            for c in _PROBE.get(role, "中文论文，。")
                        ):
                            resolved[role] = cached
                        else:
                            resolved[role] = loaded[key] = _load(role, data, idx)
                        break
                    except Exception:
                        continue
                if role in resolved:
                    break
            except (OSError, ValueError, struct.error):
                continue

    for role, base in (
        ("zh", "cjk"),
        ("zhb", "zh"),
        ("sans", "zh"),
        ("sansb", "zhb"),
        ("latin", "vera"),
        ("latinb", "verab"),
    ):
        resolved.setdefault(role, resolved[base])
    for role, font in resolved.items():
        if role != font.fontName:
            # Each alias needs its own ReportLab name, even when the font
            # program or a TTC face is already registered under another role.
            font = copy.copy(font)
            font.fontName = role
        _register(role, font)
    return _FACES


@lru_cache(None)
def glyph(c, bold=False, small=False):
    if not _FACES:
        register_fonts()
    n = ord(c)
    if n < 0x2000 or n in (0x2013, 0x2014):
        preferred = "latinb" if bold else "latin"
    else:
        preferred = (
            ("sansb" if bold else "sans") if small else ("zhb" if bold else "zh")
        )
    for key in (preferred, *_FALLBACKS):
        face = _FACES.get(key)
        if face and face.charToGlyph.get(n) and n in face.charWidths:
            return key, face.charWidths[n] / 1000
    raise ValueError(
        f"Missing glyph {c!r} U+{n:04X}. Keep original math or set PAPER_ZH_FONT_MAP."
    )


def synthetic_bold(role):
    """Stroke regular CJK outlines lightly when no separate bold face is available."""
    normal = {"zhb": "zh", "sansb": "sans"}.get(role)
    return normal and (_FACES[role] is _FACES[normal] or _FACES[role] is _FACES["cjk"])


def doctor():
    faces = register_fonts()
    for role, face in faces.items():
        print(f"{role}: {face.name.decode('utf-8', 'replace')}")
    sample = "中文论文排版，公式 α + π ≤ ∑ ± → ℝ ⟨xₜ⟩"
    for c in sample:
        glyph(c)
    print("Font check passed:", sample)


if __name__ == "__main__":
    doctor()
