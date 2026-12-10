# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 Nimmo Smith Technologies Limited
"""The web edition's site is assembled complete: its files, the viewer inside the page, a service worker listing every file."""
import json
import re
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
import build_web  # noqa: E402


def fake_runtime(folder):
    """A pyopia-web build folder with the runtime files, numpy and scipy, and a package that the web edition does not need."""
    folder = Path(folder)
    (folder / "pyodide").mkdir(parents=True)
    (folder / "index.html").write_text("<html></html>", encoding="utf-8")
    (folder / "THIRD_PARTY_LICENSES.md").write_text("licences", encoding="utf-8")
    lock = {"numpy": {"file_name": "numpy.whl", "depends": []}, "scipy": {"file_name": "scipy.whl", "depends": ["numpy"]},
            "pandas": {"file_name": "pandas.whl", "depends": ["numpy"]}}
    (folder / "pyodide" / "pyodide-lock.json").write_text(json.dumps({"packages": lock}), encoding="utf-8")
    for name in ("pyodide.mjs", "pyodide.asm.mjs", "pyodide.asm.wasm", "python_stdlib.zip", "numpy.whl", "scipy.whl", "pandas.whl"):
        (folder / "pyodide" / name).write_bytes(b"x")
    return folder


class BuildWeb(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.out = Path(self.tmp.name) / "web"
        self.version, self.files = build_web.assemble(self.out, fake_runtime(Path(self.tmp.name) / "src"))

    def test_files(self):
        for f in ("index.html", "worker.js", "sw.js", "manifest.webmanifest", "py/canary_explorer/web/api.py", "pyodide/pyodide.mjs", "pyodide/scipy.whl", "pyodide/numpy.whl", "pyodide/THIRD_PARTY_LICENSES.md", "preview.js"):
            self.assertTrue((self.out / f).is_file(), f)
        self.assertNotIn("sw.js", self.files)
        self.assertFalse((self.out / "pyodide" / "pandas.whl").exists())     # only what the viewer needs
        self.assertFalse((self.out / "process").exists())                    # no Process page for now

    def test_page(self):
        page = (self.out / "index.html").read_text(encoding="utf-8")
        self.assertNotIn("__BUILD__", page)
        self.assertNotIn("<!-- notice", page)
        self.assertNotIn("<!-- sampledata", page)
        self.assertIn("CANARY sample data", page)
        self.assertNotIn("inserted by the build", page)
        self.assertIn('id="cv"', page)

    def test_service_worker_lists_every_file(self):
        sw = (self.out / "sw.js").read_text(encoding="utf-8")
        self.assertIn(self.version, sw)
        listed = json.loads(re.search(r"const FILES = (\[.*?\]);", sw, re.S).group(1))
        self.assertEqual(sorted(listed), sorted(self.files))
        self.assertNotIn("__FILES__", sw)

    def test_refuses_foreign_folder(self):
        other = Path(self.tmp.name) / "other"
        other.mkdir()
        (other / "x").write_text("x")
        with self.assertRaises(SystemExit):
            build_web.assemble(other, fake_runtime(Path(self.tmp.name) / "src2"))


if __name__ == "__main__":
    unittest.main()
