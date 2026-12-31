"""Check system-independent defaults, custom fonts and wide citations."""

import json
import os
import struct
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import pymupdf as fitz

from scripts import fonts
from scripts.paper_layout import Paper, lines, parse
from scripts.verify_layout import counts


class FontTest(unittest.TestCase):
    def test_portable_symbols_and_embedded_text(self):
        with tempfile.TemporaryDirectory() as tmp:
            source = Path(tmp) / "a.pdf"
            output = Path(tmp) / "b.pdf"
            with fitz.open() as doc:
                doc.new_page().insert_text((40, 64), "Old title")
                doc.save(source)
            d = Paper(source, output)
            try:
                d[1].head(36, 44, 500, 74, "跨平台排版", 14)
                d[1].box(36, 90, 500, 122, "中文标注 ℝ ⟨xₜ⟩ ϕ ∥ ± ≤ ∑ π", 11, erase=False)
                d.save()
            finally:
                d.close()
            with fitz.open(output) as doc:
                text = "".join(doc[0].get_text().split())
                self.assertIn("跨平台排版", text)
                self.assertIn("中文标注ℝ⟨xₜ⟩ϕ∥±≤∑π", text)
                self.assertNotIn("\ufffd", text)
                fonts_on_page = doc[0].get_fonts()
                self.assertTrue(any(doc.extract_font(f[0])[3] for f in fonts_on_page))
                if os.environ.get("PAPER_ZH_FONT_MODE") == "bundled":
                    self.assertIn("Droid-Sans-Fallback", str(fonts_on_page))
                    self.assertIn("DejaVuSans", str(fonts_on_page))
        with self.assertRaisesRegex(ValueError, "U\\+"):
            fonts.glyph("\U0010ffff")

    def test_break_long_citation_groups_only_between_references(self):
        group = "[6–9, 18, 21, 33, 36, 42, 43, 55, 57–59, 61, 64, 66, 68]"
        paragraph = parse(group, False, False, "#111111")
        for width in (6, 9, 12, 18, 21):
            result = lines([paragraph], width, 0)
            chunks = ["".join(c[0] for c in glyphs) for glyphs, _, _ in result]
            self.assertEqual(counts(group), counts("\n".join(chunks)))
            self.assertTrue(all(c.endswith(",") for c in chunks[:-1]), chunks)

    def test_font_map_and_ttc_index(self):
        # Construct a collection with a single TrueType face and absolute table offsets.
        data = bytearray(fitz.Font("cjk").buffer)
        for i in range(int.from_bytes(data[4:6], "big")):
            offset = 20 + i * 16
            struct.pack_into(">I", data, offset, 16 + struct.unpack_from(">I", data, offset)[0])
        collection = struct.pack(">4sIII", b"ttcf", 0x10000, 1, 16) + data
        self.assertEqual(fonts._ranked_indices(collection, "zh"), [0])
        self.assertIn(ord("译"), fonts._load("zh", collection, 0).face.charToGlyph)
        self.assertEqual(fonts._ranked_indices(b"OTTO" + bytes(32), "zh"), [])
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            file = root / "字库.ttc"
            file.write_bytes(collection)
            mapping = root / "fonts.json"
            env = {
                "PAPER_ZH_FONT_MODE": "auto",
                "PAPER_ZH_FONT_MAP": str(mapping),
                "PAPER_ZH_FONTS": str(root),
            }
            with patch.dict(os.environ, env), patch.object(fonts, "_FACES", {}):
                mapping.write_text(json.dumps({"zh": [file.name, 0]}), encoding="utf8")
                self.assertEqual(fonts._settings()[0]["zh"], (file, 0))
                mapping.write_text(json.dumps({"zh": [file.name, 2]}), encoding="utf8")
                with self.assertRaisesRegex(ValueError, "face 2"):
                    fonts.register_fonts()

    def test_native_directories(self):
        dirs = list(fonts.font_dirs())
        if sys.platform == "darwin":
            self.assertIn(Path("/System/Library/Fonts"), dirs)
        elif sys.platform == "win32":
            self.assertIn(Path(os.environ["WINDIR"]) / "Fonts", dirs)
        else:
            self.assertIn(Path.home() / ".fonts", dirs)
        self.assertTrue(all(path.is_absolute() for path in dirs), dirs)
