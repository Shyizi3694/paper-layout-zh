"""Exercise the public CLI in an isolated directory, without a real paper or network."""

import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

import pymupdf as fitz

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
SOURCE = "原始 论文.pdf"
DRAFT = """## 1
### 视频采样
准确率为 0.75 [1, 2]。
推导 ∑ ≤ α ± → 见下式。
> 图 1　样本
## 2
旋转后的实验结果
"""
LAYOUT = f"""from paper_layout import Paper

paper = Paper({SOURCE!r}, "translated.pdf", draft="draft.txt", stats="regions.json")
try:
    p = paper[1]
    p.head(16, 12, 384, 42, 1, 15, align="center")
    p.mark(1)
    p.box(16, 48, 193, 80, 2)
    p.box(210, 48, 384, 80, 3)
    p.label(290, 102, 373, 128, "得分", fill=None)
    p.cap(16, 220, 193, 240, 4)
    paper[2].head(16, 20, 280, 55, 1)
    paper.save()
finally:
    paper.close()
"""
ZONES = [
    {"name": "equation", "page": 1, "rect": [15, 90, 194, 140]},
    {"name": "score", "page": 1, "rect": [205, 103, 278, 127]},
    {"name": "top rule", "page": 1, "rect": [205, 98, 390, 102]},
    {"name": "bottom rule", "page": 1, "rect": [205, 128, 390, 132]},
    {"name": "figure", "page": 1, "rect": [15, 148, 190, 218]},
    {"name": "rotated value", "page": 2, "rect": [212, 72, 287, 105]},
]


def make_paper(path):
    with fitz.open() as doc:
        p = doc.new_page(width=400, height=300)
        p.insert_text((20, 32), "Video sampling", fontsize=15)
        p.insert_text((20, 65), "Accuracy 0.75 [1, 2]")
        p.insert_text((215, 65), "See derivation below.")
        p.insert_text((20, 118), "E = mc^2                  (1)")
        for y in (100, 130):
            p.draw_line((212, y), (378, y))
        p.insert_text((222, 119), "92.37")
        p.insert_text((300, 119), "Score")
        pixels = fitz.Pixmap(fitz.csRGB, fitz.IRect(0, 0, 24, 12), False)
        pixels.clear_with(95)
        p.insert_image(fitz.Rect(20, 150, 148, 214), pixmap=pixels)
        p.insert_text((20, 233), "Figure 1. Sample")

        p = doc.new_page(width=330, height=240)
        p.set_cropbox(fitz.Rect(10, 15, 310, 215))
        p.insert_text((20, 42), "Rotated results")
        p.insert_text((220, 90), "42.98")
        p.set_rotation(90)

        p = doc.new_page(width=400, height=300)
        p.insert_text((20, 35), "References\n[1] Example A\n[2] Example B")
        doc.save(path)


class LayoutTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix="论文 排版 ")
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.source = self.root / SOURCE
        make_paper(self.source)
        self.original = self.source.read_bytes()
        self.addCleanup(lambda: self.assertEqual(self.source.read_bytes(), self.original))
        for name, data in [
            ("layout.py", LAYOUT),
            ("draft.txt", DRAFT),
            ("protect.json", json.dumps(ZONES)),
        ]:
            (self.root / name).write_text(data, encoding="utf-8")

    def cli(self, *args, expected=0):
        env = dict(os.environ, PYTHONUTF8="1", PYTHONDONTWRITEBYTECODE="1")
        env.setdefault("PAPER_ZH_VENV", sys.prefix)
        result = subprocess.run(
            [sys.executable, SCRIPTS / "run.py", *args],
            cwd=self.root,
            env=env,
            capture_output=True,
            encoding="utf-8",
            errors="replace",
            timeout=120,
        )
        self.assertEqual(result.returncode, expected, f"{args}\n{result.stdout}\n{result.stderr}")

    def read_json(self, name):
        return json.loads((self.root / name).read_text(encoding="utf-8"))

    def test_inspect(self):
        self.cli(
            "inspect",
            SOURCE,
            "--pages",
            "1-2",
            "--draft",
            "draft.txt",
            "--quiet",
            "--render",
            "预览 图",
            "--dpi",
            "72",
            "--grid",
            "25",
            "--json",
            "info.json",
        )
        info = self.read_json("info.json")
        self.assertEqual(info["page_count"], 3)
        first, second = info["pages"]
        self.assertEqual(first["draft"][0], {"index": 1, "text": "视频采样"})
        self.assertEqual(len(first["images"]), 1)
        self.assertIn("Accuracy", " ".join(b["text"] for b in first["blocks"]))
        self.assertEqual((second["width"], second["height"], second["rotation"]), (300, 200, 90))
        images = self.root / "预览 图"
        clean = fitz.Pixmap(str(images / "page-002.png"))
        grid = fitz.Pixmap(str(images / "page-002.grid.png"))
        self.assertEqual((clean.width, clean.height), (300, 200))
        self.assertNotEqual(clean.samples, grid.samples)

    def test_render_and_verify(self):
        self.cli("render", self.root / "layout.py")
        stats = self.read_json("regions.json")
        self.assertEqual([s["page"] for s in stats], [1, 1, 1, 1, 1, 2])
        self.assertFalse(any("overflow" in s["flags"] for s in stats))
        with fitz.open(self.source) as original, fitz.open(self.root / "translated.pdf") as doc:
            self.assertEqual(doc.get_toc(), [[1, "视频采样", 1]])
            for page, term, box in [
                (0, "准确率", (16, 48, 193, 80)),
                (0, "推导", (210, 48, 384, 80)),
                (0, "得分", (290, 102, 373, 128)),
                (1, "旋转", (16, 20, 280, 55)),
            ]:
                hits = doc[page].search_for(term)
                self.assertEqual(len(hits), 1, term)
                # The font's ascent/descent can extend past the ink on some systems.
                center = (hits[0].tl + hits[0].br) / 2
                self.assertIn(center, fitz.Rect(box), term)
            self.assertNotIn("Rotated results", doc[1].get_text())
            text = "".join(doc[0].get_text().split())
            self.assertNotIn("Accuracy", text)
            self.assertNotIn("Score", text)
            for token in ("0.75[1,2]", "∑≤α±→", "E=mc^2", "92.37", "图1样本"):
                self.assertIn(token, text)
            for src, dst in zip(original, doc):
                for key in ("rect", "mediabox", "cropbox", "rotation"):
                    self.assertEqual(getattr(src, key), getattr(dst, key))
            self.assertEqual(doc[2].get_text(), original[2].get_text())
            self.assertEqual(doc[2].get_pixmap().digest, original[2].get_pixmap().digest)

            doc[0].draw_rect(ZONES[0]["rect"], fill=(0, 0, 0))
            doc[0].insert_text((20, 270), "Wrong [99] 7.42")
            doc.delete_page(2)
            doc.save(self.root / "broken.pdf")

        self.cli(
            "verify", SOURCE, "translated.pdf", "--protect", "protect.json", "--json", "ok.json"
        )
        ok = self.read_json("ok.json")
        self.assertEqual(ok["status"], "passed", ok)
        self.assertTrue(ok["source_bound"])
        # Different bytes can still have identical dimensions, images and page counts.
        other = self.root / "other.pdf"
        other.write_bytes(self.original + b"\n")
        self.cli("verify", other, "translated.pdf", "--json", "wrong.json", expected=1)
        self.assertIn("wrong_source", {e["code"] for e in self.read_json("wrong.json")["errors"]})
        self.assertEqual(ok["pages"][0]["images"], [1, 1])
        self.assertTrue(ok["pages"][2]["reference_page"])
        self.assertEqual([z["match"] for z in ok["protected"]], [True] * len(ZONES))

        self.cli(
            "verify",
            SOURCE,
            "broken.pdf",
            "--protect",
            "protect.json",
            "--json",
            "bad.json",
            expected=1,
        )
        bad = self.read_json("bad.json")
        self.assertEqual({"protected_pixels", "page_count"}, {e["code"] for e in bad["errors"]})
        self.assertEqual({"numeric_citations", "decimals"}, {w["code"] for w in bad["warnings"]})
        self.assertEqual([z["name"] for z in bad["protected"] if not z["match"]], ["equation"])

    def test_refuse_input_as_output(self):
        sys.path.insert(0, str(SCRIPTS))
        self.addCleanup(sys.path.pop, 0)
        from paper_layout import Paper

        with self.assertRaises(ValueError):
            Paper(self.source, self.source, overwrite=True)
        self.cli("inspect", SOURCE, "--json", SOURCE, expected=2)
        self.cli("verify", SOURCE, SOURCE, "--json", SOURCE, expected=2)
