"""Standalone checks of the spreads against synthetic, independently rendered pages."""
from pathlib import Path
import sys
import tempfile
import unittest

import pymupdf as fitz

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import parallel
sys.path.pop(0)


def make_paper(path, chinese=False):
    with fitz.open() as doc:
        for i in range(5):
            page = doc.new_page(width=612, height=792)
            if i >= 2:
                page.set_mediabox(fitz.Rect(12, -4, 624, 788))
                page.set_cropbox(fitz.Rect(30, 25, 330, 225))
            w, h = page.rect.width, page.rect.height
            page.insert_text((22, 50), f"Page {i + 1}")
            if chinese:
                page.insert_text((22, 75), "实验", fontname="china-s")
            else:
                page.insert_text((22, 75), "Experiment")
            page.draw_rect((2, 2, 12, 12), fill=(1, 0, 0), color=None)
            page.draw_line((1, h - 2), (w - 1, h - 2), color=(0, 0, 1))
        doc.new_page(width=222, height=700)  # intentionally blank, height-limited on A4
        doc[0].insert_link({"kind": fitz.LINK_GOTO, "from": fitz.Rect(22, 38, 70, 52),
                            "page": 2, "to": fitz.Point(10, 30)})
        doc[2].insert_link({"kind": fitz.LINK_URI, "from": fitz.Rect(12, 34, 56, 78),
                            "uri": "https://example.org/test(1)"})
        for i, rotation in enumerate((90, 180, 270), 2):
            doc[i].set_rotation(rotation)
        doc.save(path)


class ParallelTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix="对照 PDF ")
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.en = self.root / "原文.pdf"
        self.zh = self.root / "中文.pdf"
        self.out = self.root / "左右.pdf"
        make_paper(self.en)
        make_paper(self.zh, True)
        for path in (self.en, self.zh):
            original = path.read_bytes()
            self.addCleanup(lambda p=path, data=original: self.assertEqual(p.read_bytes(), data))

    def test_all_sizes_and_links(self):
        for mode in ("double", "a4", "letter", "source"):
            with self.subTest(mode=mode):
                out = self.root / f"{mode}.pdf"
                parallel.build(self.en, self.zh, out, mode)
                report = parallel.verify(self.en, self.zh, out, mode)
                self.assertEqual(report["status"], "passed", report)
                with fitz.open(out) as doc, fitz.open(self.en) as en, fitz.open(self.zh) as zh:
                    self.assertEqual(len(doc), len(en))
                    for i, page in enumerate(doc):
                        w, h = en[i].rect.width, en[i].rect.height
                        width, height = {"double": (2 * w, h), "letter": (792, 612),
                                         "source": (max(w, h), min(w, h)), "a4": (842, 595)}[mode]
                        self.assertEqual(page.rect, fitz.Rect(0, 0, width, height))
                        scale = min(width / (2 * w), height / h)
                        self.assertAlmostEqual(report["pages"][i]["scale"], scale)
                        self.assertEqual(len(page.get_images()), 0)
                        if i < 5:
                            for text, side in (("Experiment", 0), ("实验", 1)):
                                hits = page.search_for(text)
                                self.assertEqual(len(hits), 1)
                                self.assertEqual(hits[0].x0 >= width / 2, bool(side))
                        for side, src in enumerate((en[i], zh[i])):
                            if mode == "double":
                                clip = fitz.Rect(side * w, 0, (side + 1) * w, h)
                                self.assertEqual(page.get_pixmap(clip=clip).digest,
                                                 src.get_pixmap().digest, (i, side))
                            elif i < 5:
                                # Check a known red landmark in displayed source coordinates.
                                marker = fitz.Point(7, 7) * src.rotation_matrix
                                x = width / 2 + (side - 1) * w * scale + marker.x * scale
                                y = (height - h * scale) / 2 + marker.y * scale
                                self.assertEqual(page.get_pixmap().pixel(int(x), int(y)), (255, 0, 0))

                    jumps, urls = doc[0].get_links(), doc[2].get_links()
                    self.assertEqual((len(jumps), len(urls)), (2, 2))
                    for side, (jump, url) in enumerate(zip(jumps, urls)):
                        self.assertEqual(jump["page"], 2)
                        self.assertEqual(url["uri"], "https://example.org/test(1)")
                        self.assertEqual(url["from"].x0 >= doc[2].rect.width / 2, bool(side))
                        self.assertEqual(jump["to"].x >= doc[2].rect.width / 2, bool(side))
                        if mode == "double":
                            self.assertEqual(jump["to"], fitz.Point(170 + 200 * side, 10))
                            self.assertEqual(url["from"].x0, 122 + 200 * side)

    def test_reject_mismatched_sources_and_existing_outputs(self):
        for case in ("count", "rotation", "cropbox"):
            with self.subTest(case=case), fitz.open(self.zh) as doc:
                bad = self.root / f"{case}.pdf"
                if case == "count":
                    doc.delete_page(1)
                elif case == "rotation":
                    doc[2].set_rotation(270)
                else:
                    doc[2].set_cropbox(fitz.Rect(31, 25, 331, 225))
                doc.save(bad)
                with self.assertRaisesRegex(ValueError, "counts" if case == "count" else "Page 3"):
                    parallel.build(self.en, bad, self.out, "double")
                self.assertFalse(self.out.exists())
        with self.assertRaises(FileExistsError):
            parallel.build(self.en, self.zh, self.en, "double")
        with self.assertRaises(ValueError):
            parallel.build(self.en, self.zh, self.out, "unknown")

    def test_wrong_page_shift_clip_mask_and_missing_half(self):
        parallel.build(self.en, self.zh, self.out)
        for case in ("wrong", "shift", "clip", "mask", "missing", "fewer"):
            with self.subTest(case=case), fitz.open(self.out) as doc:
                page = doc[0]
                right = next(x for x, _, parent, box in page.get_xobjects()
                             if not parent and box[0] >= 612)
                if case == "wrong":
                    with fitz.open(self.zh) as zh:
                        inner = next(x for x, _, parent, _ in page.get_xobjects() if parent == right)
                        doc.update_stream(inner, zh[1].read_contents())
                elif case == "shift":
                    doc.xref_set_key(right, "Matrix", "[1 0 0 1 620 0]")
                elif case == "clip":
                    doc.xref_set_key(right, "BBox", "[0 5 612 792]")
                elif case == "mask":
                    page.draw_rect((620, 20, 710, 90), color=None, fill=(1, 1, 1))
                elif case == "missing":
                    doc.update_stream(right, b"")
                else:
                    doc.delete_page(5)
                bad = self.root / f"{case}.pdf"
                doc.save(bad)
                report = parallel.verify(self.en, self.zh, bad)
                codes = [item["code"] for item in report["errors"]]
                if case == "fewer":
                    self.assertIn("page_count", codes)
                else:
                    self.assertIn("rendered_content", codes)
                    self.assertTrue(report["pages"][0]["left_match"])
                    self.assertFalse(report["pages"][0]["right_match"])
                    if case in ("shift", "clip"):
                        self.assertIn("placement", codes)
                    if case == "wrong":
                        self.assertIn("page_content", codes)

    def test_warn_on_unmigrated_annotations(self):
        annotated = self.root / "注释.pdf"
        with fitz.open(self.en) as doc:
            doc[1].add_text_annot((30, 100), "Review")
            doc[1].insert_link({"kind": fitz.LINK_URI, "from": fitz.Rect(15, 35, 40, 50),
                                "uri": "ftp://example.org/test"})
            doc.save(annotated)
        report = parallel.build(annotated, self.zh, self.out)
        self.assertEqual(report["warnings"], [
            {"code": code, "page": 2, "side": "left", "count": 1}
            for code in ("annotations_not_copied", "links_not_copied")
        ])
        self.assertEqual(parallel.verify(annotated, self.zh, self.out)["status"], "review")

    def test_named_destinations_and_missing_links(self):
        named = self.root / "命名目标.pdf"
        with fitz.open(self.zh) as doc:
            # Destination is in PDF coordinates on an offset, cropped, rotated page.
            doc.xref_set_key(doc.pdf_catalog(), "Names",
                             f"<</Dests<</Names[(ref)[{doc[2].xref} 0 R /XYZ 40 733 null]]>>>>")
            doc[1].insert_link({"kind": fitz.LINK_GOTO, "page": -1, "to": "ref",
                                "from": fitz.Rect(10, 20, 40, 34)})
            doc.save(named)
        parallel.build(self.en, named, self.out)
        edited = self.root / "缺少链接.pdf"
        with fitz.open(self.out) as doc:
            page = doc[1]
            jump, = page.get_links()
            self.assertEqual(jump["page"], 2)
            self.assertEqual(jump["to"], fitz.Point(370, 10))
            page.delete_link(jump)
            doc.save(edited)
        report = parallel.verify(self.en, named, edited)
        self.assertEqual(report["warnings"], [{"page": 2, "code": "links_changed"}])

    def test_invalid_output_and_wrong_print_size(self):
        self.out.write_bytes(b"not a PDF")
        report = parallel.verify(self.en, self.zh, self.out)
        self.assertEqual(report["errors"][0]["code"], "invalid_output")
        printed = self.root / "打印.pdf"
        parallel.build(self.en, self.zh, printed, "letter")
        report = parallel.verify(self.en, self.zh, printed, "a4")
        self.assertEqual({e["code"] for e in report["errors"]}, {"page_geometry"})
