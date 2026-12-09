# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 Nimmo Smith Technologies Limited
"""The Process tab: serving the pyopia-web build, and tools/prepare_process.py that puts a build in place."""
import importlib.util
import json
import os
import re
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
import zipfile
from pathlib import Path

import helpers  # noqa: F401  (puts src on the path)

from canary_explorer.web import server as srv
from canary_explorer.web.service import Service

ROOT = Path(os.path.dirname(os.path.abspath(__file__))).parent
spec = importlib.util.spec_from_file_location("prepare_process", ROOT / "tools" / "prepare_process.py")
pp = importlib.util.module_from_spec(spec)
spec.loader.exec_module(pp)


def make_build(path, extra=None):
    """A small stand-in for a pyopia-web build."""
    path = Path(path)
    (path / "pyodide").mkdir(parents=True)
    (path / "profiles").mkdir()
    (path / "index.html").write_text("<!doctype html><title>pyopia-web</title>", encoding="utf-8")
    (path / "analysis.js").write_text("// js", encoding="utf-8")
    (path / "pyodide" / "pyodide.asm.wasm").write_bytes(b"\0asm")
    (path / "profiles" / "silcam.json").write_text("{}", encoding="utf-8")
    (path / "profiles" / "index.json").write_text('{"instruments": ["silcam.json"]}', encoding="utf-8")
    (path / "version.json").write_text(json.dumps({"pyopia_web": "9.9.9", "pyopia": "2.20.0.2"}), encoding="utf-8")
    for name, text in (extra or {}).items():
        (path / name).write_text(text, encoding="utf-8")
    return path


class ServeProcessTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.dir = Path(self.tmp.name).resolve()
        self.build = make_build(self.dir / "process")
        (self.dir / "secret.txt").write_text("secret")
        self.servers = []

    def serve(self, process_dir):
        server = srv.make_server(Service(None), 0, process_dir)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(lambda: (server.shutdown(), server.server_close()))
        return "http://127.0.0.1:{}".format(server.server_address[1])

    @staticmethod
    def get(url):
        try:
            with urllib.request.urlopen(url) as r:
                return r.status, r.headers, r.read()
        except urllib.error.HTTPError as e:
            return e.code, e.headers, e.read()

    def test_the_files_are_served_with_their_types(self):
        base = self.serve(self.build)
        for path, ctype in (("/process/", "text/html"), ("/process/index.html", "text/html"), ("/process/analysis.js", "text/javascript"),
                            ("/process/pyodide/pyodide.asm.wasm", "application/wasm"), ("/process/version.json", "application/json")):
            status, headers, _ = self.get(base + path)
            self.assertEqual(status, 200, path)
            self.assertTrue(headers["Content-Type"].startswith(ctype), path)

    def test_the_address_without_a_slash_is_sent_to_the_one_with(self):
        base = self.serve(self.build)

        class NoFollow(urllib.request.HTTPRedirectHandler):
            def redirect_request(self, *a, **k):
                return None
        opener = urllib.request.build_opener(NoFollow)
        with self.assertRaises(urllib.error.HTTPError) as cm:
            opener.open(base + "/process")
        self.assertEqual((cm.exception.code, cm.exception.headers["Location"]), (301, "/process/"))

    def test_nothing_outside_the_folder_or_by_a_link_is_served(self):
        try:
            os.symlink(self.dir / "secret.txt", self.build / "link.txt")
            os.symlink(self.dir, self.build / "linkdir")
        except (OSError, NotImplementedError):
            self.skipTest("no symbolic links here")
        base = self.serve(self.build)
        for path in ("/process/../secret.txt", "/process/%2e%2e/secret.txt", "/process/pyodide/../../secret.txt", "/process/link.txt",
                     "/process/linkdir/secret.txt", "/process/pyodide", "/process/nothing.js", "/process/..%5csecret.txt", "/process/C:/x"):
            self.assertEqual(self.get(base + path)[0], 404, path)

    def test_the_call_says_whether_the_build_is_there(self):
        base = self.serve(self.build)
        info = json.loads(self.get(base + "/api/process")[2])
        self.assertEqual((info["available"], info["version"]["pyopia_web"]), (True, "9.9.9"))
        base = self.serve(self.dir / "absent")
        self.assertEqual(json.loads(self.get(base + "/api/process")[2]), {"available": False, "version": None})
        self.assertEqual(self.get(base + "/process/")[0], 404)

    def test_the_page_has_the_frame_and_the_script(self):
        _, _, body = self.get(self.serve(self.build) + "/")
        html = body.decode()
        for needed in ('id="process-frame"', 'id="process-missing"', "/process.js"):
            self.assertIn(needed, html)
        self.assertEqual(self.get(self.serve(self.build) + "/process.js")[0], 200)


class PrepareTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.dir = Path(self.tmp.name)

    def test_the_shipped_profiles_lock_to_holograms_and_match_the_instruments_file_names(self):
        index = json.loads((pp.PROFILES / "index.json").read_text())
        self.assertEqual(index["kinds"], ["holo"])
        self.assertEqual(index["instruments"], ["canary.json"])
        profile = json.loads((pp.PROFILES / "canary.json").read_text())
        self.assertEqual((profile["kind"], profile["settings"]["instrument.kind"]), ("instrument", "holo"))
        self.assertTrue(isinstance(profile["button"], str) and 1 <= len(profile["button"]) <= 40)    # outside that, pyopia-web rejects the whole profile
        entry = profile["filenames"][0]
        rx = re.compile(entry["pattern"].replace("(?<", "(?P<"), re.I)
        m = rx.match("frame_20260101T000102_345ms_000007.tiff")
        self.assertEqual((m["date"], m["time"], m["ms"], entry["time"]), ("20260101", "000102", "345", "date+time+ms"))
        self.assertIsNone(rx.match("D20260101T000102.tiff"))

    def test_a_build_folder_is_copied_with_the_hologram_profiles(self):
        build = make_build(self.dir / "build")
        version = pp.prepare(build, self.dir / "process")
        self.assertEqual(version["pyopia_web"], "9.9.9")
        out = self.dir / "process"
        self.assertEqual(sorted(p.name for p in (out / "profiles").iterdir()), ["canary.json", "index.json"])
        self.assertEqual(json.loads((out / "profiles" / "index.json").read_text())["kinds"], ["holo"])
        self.assertTrue((out / "pyodide" / "pyodide.asm.wasm").is_file())
        self.assertTrue((out / pp.MARKER).is_file())
        self.assertTrue((build / "profiles" / "silcam.json").is_file())          # the source is left as it was

    def test_a_release_zip_is_unpacked_from_its_root_or_one_folder_down(self):
        build = make_build(self.dir / "build")
        for name, prefix in (("root.zip", ""), ("inner.zip", "pyopia-web-1.0/")):
            with zipfile.ZipFile(self.dir / name, "w") as z:
                for p in sorted(build.rglob("*")):
                    if p.is_file():
                        z.write(p, prefix + p.relative_to(build).as_posix())
            pp.prepare(self.dir / name, self.dir / ("out-" + name))
            self.assertTrue((self.dir / ("out-" + name) / "index.html").is_file(), name)

    def test_an_existing_folder_is_replaced_only_when_this_script_made_it(self):
        build = make_build(self.dir / "build")
        pp.prepare(build, self.dir / "process")
        (self.dir / "process" / "stale.txt").write_text("old")
        pp.prepare(build, self.dir / "process")
        self.assertFalse((self.dir / "process" / "stale.txt").exists())
        (self.dir / "mine").mkdir()
        (self.dir / "mine" / "keep.txt").write_text("mine")
        with self.assertRaises(SystemExit):
            pp.prepare(build, self.dir / "mine")
        self.assertTrue((self.dir / "mine" / "keep.txt").exists())

    def test_a_source_without_a_page_or_a_zip_that_leaves_its_folder_is_refused(self):
        (self.dir / "empty").mkdir()
        with self.assertRaises(SystemExit):
            pp.prepare(self.dir / "empty", self.dir / "o1")
        with zipfile.ZipFile(self.dir / "bad.zip", "w") as z:
            z.writestr("../evil.txt", "x")
        with self.assertRaises(SystemExit):
            pp.prepare(self.dir / "bad.zip", self.dir / "o2")
        self.assertFalse((self.dir / "evil.txt").exists())


if __name__ == "__main__":
    unittest.main()
