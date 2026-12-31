"""Synthetic papers only. Check the delivered PDF, including invisible text under paint."""

from copy import deepcopy
import hashlib
import json
from pathlib import Path
import tempfile
import unittest

import pymupdf as fitz

from scripts import reflow


def paper(path):
    with fitz.open() as doc:
        p = doc.new_page(width=400, height=520)
        p.insert_text((25, 32), "1. Context")
        p.insert_text((25, 68), "First observation.")
        p.insert_text((215, 415), "Smith et al. observe that")
        p.insert_text((25, 486), "1. A separate footnote.")
        p.draw_line((25, 447), (175, 447))
        p.insert_link(dict(kind=fitz.LINK_URI, uri="https://example.org/",
                           **{"from": fitz.Rect(20, 20, 92, 36)}))
        p = doc.new_page(width=400, height=520)
        p.draw_rect((50, 28, 350, 95), fill=(0.7, 0.8, 0.9))
        p.insert_text((65, 72), "Upper panel: Input")
        p.insert_text((50, 122), "Fig. 2. Input")
        p.insert_text((25, 158), "precision is 92.7% [2].")
        p.insert_text((80, 215), "x = 2")
        p.insert_text((320, 215), "(17)")
        p.insert_text((60, 290), "Score: 92.7%")
        p.insert_text((110, 375), "if x < 2: return")
        p = doc.new_page(width=430, height=310)
        p.set_cropbox((8, 10, 408, 290))
        p.insert_text((20, 80), "Lower panel")
        p.set_rotation(90)
        p = doc.new_page(width=400, height=520)
        p.insert_text((20, 60), "[2] Smith. Example citation.")
        doc.save(path)


def sections():
    return [
        dict(id="intro", type="heading", pages=[1], level=1, en="1. Context", zh="1. 背景"),
        dict(id="p1", type="paragraph", pages=[1, 2], sentences=[
            dict(id="start", pages=[1], en="First observation.", zh="第一项观察。"),
            dict(id="next", pages=[1, 2], en="Smith et al. observe that precision is 92.7% [2].",
                 zh="Smith 等人观察到了这一点。精确率为 92.7% [2]。",
                 regions=[dict(page=1, rect=[212, 400, 390, 419]),
                          dict(page=2, rect=[20, 140, 190, 165])]),
        ]),
        dict(id="n1", type="footnote", pages=[1], en="1. A separate footnote.", zh="1. 单独的脚注。"),
        dict(id="f2", type="figure", pages=[2], rect=[42, 22, 358, 101],
             en="Fig. 2. Input", zh="图 2. 输入", notes="上区为输入。"),
        dict(id="eq17", type="formula", pages=[2], rect=[50, 188, 355, 225], required_text=["(17)"]),
        dict(id="t1", type="table", pages=[2], rect=[45, 275, 200, 300],
             en="Table 1", zh="表 1", notes="Score 为得分，单位为百分比。"),
        dict(id="a1", type="algorithm", pages=[2], rect=[75, 355, 222, 382],
             notes="若 x 小于 2，立即返回。"),
        dict(id="appendix", type="original", pages=[3]),
        dict(id="bib", type="reference", pages=[4], en="[2] Smith. Example citation."),
    ]


class ReflowTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix="双语 排版 ")
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.source = self.root / "合成 原文.pdf"
        paper(self.source)
        original = self.source.read_bytes()
        self.addCleanup(lambda: self.assertEqual(original, self.source.read_bytes()))
        self.content = dict(version=1, source_sha256=hashlib.sha256(original).hexdigest(),
                            blocks=sections())

    def edition(self, mode="sentence"):
        output = self.root / f"{mode}.pdf"
        placements = reflow.build(self.source, self.content, output, mode)
        placements = json.loads(json.dumps(placements))
        result = reflow.verify(self.source, self.content, output, mode, placements)
        self.assertEqual(result["errors"], [])
        return output, placements, result

    def test_authors_and_affiliations(self):
        self.content["blocks"] = [
            dict(type="byline", id="a", pages=[1], en="A. Chen"),
            dict(type="affiliation", id="b", pages=[1], en="Research Group", zh="研究组"),
        ]
        output, _, _ = self.edition()
        with fitz.open(output) as doc:
            text = "".join(doc[0].get_text().split())
            self.assertEqual(text.count("A.Chen"), 1)
            self.assertIn("ResearchGroup研究组", text)

    def test_order_and_source_material(self):
        for mode in ("sentence", "paragraph"):
            output, placements, result = self.edition(mode)
            self.assertIn("annotations", {w["code"] for w in result["warnings"]})
            with fitz.open(output) as doc, fitz.open(self.source) as src:
                self.assertEqual(doc.get_toc(), [[1, "1. 背景", 1]])
                words = "".join("".join(page.get_text().split()) for page in doc)
                sequence = ["Firstobservation.", "第一项观察。", "Smithetal.observe",
                            "Smith等人观察到了这一点。精确率为92.7%[2]。", "单独的脚注。"]
                if mode == "paragraph":
                    sequence[1], sequence[2] = sequence[2], sequence[1]
                indexes = [words.index(t) for t in sequence]
                self.assertEqual(indexes, sorted(indexes))
                for token in ["(17)", "Upperpanel:Input", "图内译文上区为输入。",
                              "Score:92.7%", "ifx<2:return", "[2]Smith.Examplecitation."]:
                    self.assertEqual(words.count(token), 1, token)
                self.assertIn("原文第1–2页", words)
                self.assertTrue(any(p.get_xobjects() for p in doc))
                self.assertEqual(doc[-2].get_pixmap().digest, src[2].get_pixmap().digest)
                self.assertEqual(doc[-2].rotation, 90)
                self.assertEqual(len(placements["pages"]), len(doc))

    def test_long_paragraph_and_short_pairs(self):
        self.content["blocks"] = [
            dict(type="paragraph", id=f"a{i}", pages=[1],
                 en="This pair must stay together.", zh="这是一组短句和译文。")
            for i in range(14)
        ] + [
            dict(type="paragraph", id="long", pages=[1],
                 en="The result is not significant. " * 90 + "END.",
                 zh="这里是中文译文。" * 120 + "结束。"),
            dict(type="paragraph", id="symbols", pages=[2],
                 en="x_t ± ℝ ⟨xₜ⟩, **π²** ≤ ∑. https://example.org/" + "abcdef_2/" * 25,
                 zh="变量 x_t 和 **π²**。[" + ", ".join(str(i) for i in range(74)) + "]"),
        ]
        output, placements, _ = self.edition("paragraph")
        pages = placements["pages"]
        self.assertGreater(len(pages), 4)
        for i in range(14):
            self.assertEqual(sum(any(r["id"] == f"a{i}" for r in p["items"]) for p in pages), 1)
        with fitz.open(output) as doc:
            text = "".join("".join(page.get_text().split("原文第")[0].split()) for page in doc)
            self.assertEqual(text.count("Theresultisnotsignificant."), 90)
            self.assertEqual(text.count("这里是中文译文。"), 120)
            self.assertLess(text.index("END."), text.index("这里是"))
            self.assertEqual(text.count("abcdef_2/"), 25)
            self.assertIn("72,73]", text)

    def test_actual_pdf_corruption(self):
        output, placements, _ = self.edition()
        for target in ("eq17", "f2"):
            changed = self.root / f"{target}.pdf"
            with fitz.open(output) as doc:
                for i, p in enumerate(placements["pages"]):
                    for item in p["items"]:
                        if item["id"] == target and item["part"] == "clip":
                            rect = fitz.Rect(item["rect"])
                            if target == "eq17":
                                rect.x0 = rect.x1 - 45
                            doc[i].draw_rect(rect, color=None, fill=(1, 1, 1))
                doc.save(changed)
            check = reflow.verify(self.source, self.content, changed, "sentence", placements)
            self.assertIn(target, [e["id"] for e in check["errors"] if e["code"] == "visual"])
        for fault in ("swapped", "repeated"):
            broken = deepcopy(self.content)
            a, b = broken["blocks"][1]["sentences"]
            if fault == "swapped":
                a["zh"], b["zh"] = b["zh"], a["zh"]
            else:
                b.update(en=a["en"], zh=a["zh"])
            changed = self.root / f"{fault}.pdf"
            fake = reflow.build(self.source, broken, changed, "sentence")
            check = reflow.verify(self.source, self.content, changed, "sentence", fake)
            self.assertTrue({"text", "placements"} <= {e["code"] for e in check["errors"]})

    def test_multi_part_crops_and_rotated_source(self):
        self.content["page_offset"] = 3
        self.content["blocks"] = [dict(
            type="figure", id="panels", pages=[2, 3],
            regions=[dict(page=2, rect=[42, 22, 358, 101]), dict(page=3, rect=[10, 50, 140, 95])],
            en="Two panels", zh="两幅子图", notes="上区为输入，下区为输出。",
        )]
        output, _, _ = self.edition()
        with fitz.open(output) as doc:
            text = "".join(p.get_text() for p in doc)
            self.assertIn("Upper panel", text)
            self.assertIn("Lower panel", text)
            self.assertIn("原文第5–6页", "".join(text.split()))
            self.assertNotIn("Score:", text)
            self.assertTrue(all(page.rect.width < page.rect.height for page in doc))

    def test_source_crop_misses_equation_number(self):
        self.content["blocks"][4]["rect"][2] = 310
        out = self.root / "bad-crop.pdf"
        placements = reflow.build(self.source, self.content, out, "paragraph")
        result = reflow.verify(self.source, self.content, out, "paragraph", placements)
        error, = result["errors"]
        self.assertEqual(error["code"], "visual_text")
        self.assertEqual(error["missing"], ["(17)"])

    def test_validation_precedes_writes(self):
        out = self.root / "new.pdf"
        for index, changed in [
            (0, {"level": 3}), (1, {"sentences": []}), (1, {"sentences": [{"en": "Only."}]}),
            (1, {"pages": [1, 5]}), (2, {"id": "intro"}), (3, {"zh": ""}),
            (4, {"rect": [10, 10, 900, 20]}), (4, {"rect": [10, 5, float("nan"), 20]}),
        ]:
            with self.subTest(changed=changed), self.assertRaises(ValueError):
                broken = deepcopy(self.content)
                broken["blocks"][index].update(changed)
                reflow.build(self.source, broken, out, "sentence")
            self.assertFalse(out.exists())
        with self.assertRaises(FileExistsError):
            reflow.build(self.source, self.content, self.source, "paragraph")
        self.content["blocks"] = [dict(id="p", type="paragraph", pages=[1], en="Whole", zh="整段")]
        with self.assertRaisesRegex(ValueError, "reviewed sentences"):
            reflow.build(self.source, self.content, out, "sentence")
        self.edition("paragraph")
