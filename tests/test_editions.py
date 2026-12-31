"""Public workflow checks. All papers and preference directories are disposable."""

from argparse import Namespace
from contextlib import redirect_stdout, redirect_stderr
from io import StringIO
from itertools import combinations
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

import pymupdf as fitz

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
sys.path.insert(0, str(SCRIPTS))
import preferences as prefs  # noqa: E402
import editions  # noqa: E402


class Sandbox(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix="阅读 模式 ")
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        patch = mock.patch.dict(
            os.environ,
            {"CODEX_HOME": str(self.root / "用户"), "PAPER_ZH_VENV": sys.prefix},
        )
        patch.start()
        self.addCleanup(patch.stop)

    def cli(self, *args, expected=0):
        completed = subprocess.run(
            [sys.executable, "-B", "-X", "utf8", SCRIPTS / "run.py", *args],
            cwd=self.root,
            capture_output=True,
            encoding="utf-8",
            timeout=120,
        )
        self.assertEqual(
            completed.returncode, expected, completed.stdout + completed.stderr
        )
        return json.loads(completed.stdout)


class PreferencesTest(Sandbox):
    def test_all_nonempty_mode_combinations(self):
        args = Namespace(
            name="example",
            output_dir=self.root,
            audit_dir=None,
            excerpt=False,
            check=None,
        )
        for size in range(1, len(prefs.MODES) + 1):
            for group in combinations(prefs.MODES, size):
                with self.subTest(group=group):
                    prefs.save_defaults(group)
                    self.assertEqual(prefs.resolve()["modes"], list(group))
                    self.assertEqual(
                        prefs.resolve(bilingual=True)["modes"],
                        [m for m in group if m != "original"],
                    )
                    self.assertEqual(prefs.resolve(group + group)["modes"], list(group))
                    names = [editions.paths(args, m)[0] for m in group]
                    self.assertEqual(len(set(names)), size)
                    self.assertEqual(prefs.read_defaults(), (list(group), None))

    def test_default_lifecycle_in_fresh_processes(self):
        os.environ["PAPER_ZH_VENV"] = str(self.root / "should not install")
        self.assertEqual(self.cli("prefs", "resolve")["reason"], "ask")
        self.assertFalse(prefs.location().exists())
        self.assertEqual(
            self.cli("prefs", "set", "①，④", "逐段对照")["modes"],
            ["original", "paragraph"],
        )
        self.assertEqual(
            self.cli("prefs", "resolve", "--bilingual")["modes"], ["paragraph"]
        )
        self.assertEqual(
            self.cli("prefs", "resolve", "--modes", "2")["modes"], ["parallel"]
        )
        self.assertEqual(
            self.cli("prefs", "resolve", "--add", "逐句对照")["modes"],
            ["original", "paragraph", "sentence"],
        )
        self.assertEqual(self.cli("prefs", "show")["modes"], ["original", "paragraph"])
        self.assertEqual(
            self.cli("prefs", "remove", "paragraph")["modes"], ["original"]
        )
        self.assertEqual(
            self.cli("prefs", "resolve", "--bilingual")["choices"],
            list(prefs.MODES[1:]),
        )
        self.assertEqual(
            self.cli("prefs", "add", "2,3")["modes"],
            ["original", "parallel", "sentence"],
        )
        self.cli("prefs", "reset")
        self.assertEqual(self.cli("prefs", "show")["modes"], [])
        self.assertFalse(Path(os.environ["PAPER_ZH_VENV"]).exists())

    def test_invalid_settings_and_write_failure(self):
        prefs.location().parent.mkdir(parents=True)
        prefs.location().write_bytes(b"broken")
        self.assertTrue(prefs.resolve()["warning"])
        self.assertEqual(prefs.resolve(["sentence"])["modes"], ["sentence"])
        with redirect_stderr(StringIO()), redirect_stdout(StringIO()):
            self.assertEqual(prefs.cli(["set", "2"]), 2)
            self.assertEqual(prefs.location().read_bytes(), b"broken")
            self.assertEqual(prefs.cli(["reset"]), 0)
            self.assertEqual(prefs.cli(["set", "3"]), 0)
            with mock.patch.object(Path, "replace", side_effect=PermissionError):
                self.assertEqual(prefs.cli(["set", "4"]), 2)
            self.assertEqual(prefs.cli(["set", "unknown"]), 2)
        self.assertEqual(prefs.resolve()["modes"], ["sentence"])


class EditionsTest(Sandbox):
    def setUp(self):
        super().setUp()
        self.source = self.root / "sample-Original.pdf"
        self.layout = self.root / "原位.pdf"
        self.content = self.root / "units.json"
        for filename, lang in ((self.source, "en"), (self.layout, "zh")):
            with fitz.open() as pdf:
                page = pdf.new_page()
                if lang == "zh":
                    page.insert_text(
                        (70, 80), "一种算法。它很有效。", fontname="china-s"
                    )
                else:
                    page.insert_text((70, 80), "An algorithm. It works.")
                pdf.save(filename)
        self.data = {
            "version": 1,
            "source_sha256": hashlib.sha256(self.source.read_bytes()).hexdigest(),
            "blocks": [
                {
                    "type": "paragraph",
                    "id": "p1",
                    "pages": [1],
                    "sentences": [
                        {"en": "An algorithm.", "zh": "一种算法。"},
                        {"en": "It works.", "zh": "它很有效。"},
                    ],
                }
            ],
        }
        self.content.write_text(json.dumps(self.data), encoding="utf-8")
        self.cmd = [
            "editions",
            self.source,
            "--layout",
            self.layout,
            "--content",
            self.content,
            "--output-dir",
            self.root / "双语 output",
        ]

    def test_build_all_and_recheck(self):
        prefs.save_defaults(prefs.MODES)
        records = self.cli(*self.cmd, "--paper", "a4")["results"]
        self.assertEqual([r["mode"] for r in records], list(prefs.MODES))
        for r in records:
            self.assertTrue(Path(r["path"]).is_file())
            self.assertTrue(Path(r["audit"]).is_file())
            self.assertIn(r["status"], ["passed", "review"])
        self.assertEqual(
            Path(records[0]["path"]).read_bytes(), self.layout.read_bytes()
        )
        with fitz.open(records[1]["path"]) as pdf:
            self.assertAlmostEqual(pdf[0].rect.width, 842, delta=1)
        paper = Path(records[2]["path"])
        self.cli(*self.cmd, "--check", paper)
        paper.write_bytes(self.layout.read_bytes())
        self.assertEqual(
            self.cli(*self.cmd, "--check", paper, expected=1)["results"][0]["status"],
            "failed",
        )
        again = self.cli(*self.cmd, "--modes", "sentence")["results"][0]
        self.assertNotEqual(again["path"], str(paper))
        self.assertEqual(paper.read_bytes(), self.layout.read_bytes())
        self.assertEqual(
            hashlib.sha256(self.source.read_bytes()).hexdigest(),
            self.data["source_sha256"],
        )

    def test_isolate_failures_and_refuse_wrong_provenance(self):
        self.assertEqual(self.cli(*self.cmd, expected=2)["reason"], "ask")
        self.data["source_sha256"] = "0" * 64
        self.content.write_text(json.dumps(self.data), encoding="utf-8")
        records = self.cli(*self.cmd, "--modes", "paragraph", "original", expected=1)[
            "results"
        ]
        self.assertIn("mismatch", records[0]["error"])
        self.assertTrue(Path(records[1]["path"]).exists())
        wrong = self.root / "wrong.json"
        wrong.write_text(
            '{"status":"passed","source_sha256":"wrong"}', encoding="utf-8"
        )
        mismatch = self.cli(
            *self.cmd, "--modes", "parallel", "--layout-audit", wrong, expected=1
        )
        self.assertIn("does not match", mismatch["results"][0]["error"])
        self.assertFalse(list(self.root.rglob("*-zh-parallel.pdf")))
        args = Namespace(content=self.content, excerpt=False)
        with self.assertRaisesRegex(ValueError, "Missing pages"):
            editions.prepare_content(args, "0" * 64, 2)
        args.excerpt = True
        self.assertEqual(editions.prepare_content(args, "0" * 64, 2), self.data)


if __name__ == "__main__":
    unittest.main()
