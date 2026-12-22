# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 Nimmo Smith Technologies Limited
"""The parts of tools/build_release.py that need no download: the pinned inputs, the hash check, the unpacking and the zip."""
import importlib.util
import io
import os
import re
import stat
import sys
import tarfile
import tempfile
import unittest
from unittest import mock
import zipfile
from pathlib import Path

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
spec = importlib.util.spec_from_file_location("build_release", os.path.join(ROOT, "tools", "build_release.py"))
br = importlib.util.module_from_spec(spec)
spec.loader.exec_module(br)


def make_tar(path, members):
    """members: {name: bytes | ("link", target)}"""
    with tarfile.open(path, "w:gz") as tar:
        for name, content in members.items():
            info = tarfile.TarInfo(name)
            if isinstance(content, tuple):
                info.type, info.linkname = tarfile.SYMTYPE, content[1]
                tar.addfile(info)
            else:
                info.size, info.mode = len(content), 0o755
                tar.addfile(info, io.BytesIO(content))


class InputsTests(unittest.TestCase):
    def test_every_target_pins_python_and_two_wheels_with_sha256(self):
        inputs = br.load_inputs()
        self.assertEqual(set(inputs["targets"]), {"linux-x86_64", "windows-x86_64", "macos-arm64"})
        for key, t in inputs["targets"].items():
            entries = [t["python"]] + t["wheels"]
            self.assertEqual([w["name"].split("-")[0] for w in t["wheels"]], ["numpy", "scipy"], key)
            for e in entries:
                self.assertRegex(e["sha256"], r"^[0-9a-f]{64}$", key)
                self.assertTrue(e["url"].startswith("https://"), key)
            for w in t["wheels"]:
                self.assertIn("cp313", w["name"])
            self.assertIn(inputs["python"]["version"], t["python"]["url"])

    def test_the_host_target_is_one_of_the_forms_of_the_inputs(self):
        self.assertRegex(br.host_target(), r"^(linux|windows|macos)-[a-z0-9_]+$")


class FetchTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.src = Path(self.tmp.name) / "input.bin"
        self.src.write_bytes(b"pinned input")
        self.cache = Path(self.tmp.name) / "cache"

    def entry(self, sha=None):
        return {"url": self.src.as_uri(), "sha256": sha or br.sha256_of(self.src)}

    def test_a_matching_file_is_kept_and_used_again_without_the_source(self):
        e = self.entry()
        got = br.fetch(e, self.cache)
        self.assertEqual(got.read_bytes(), b"pinned input")
        self.src.unlink()
        self.assertEqual(br.fetch(e, self.cache), got)

    def test_a_file_with_another_hash_is_refused_and_not_kept(self):
        with self.assertRaises(SystemExit):
            br.fetch(self.entry("0" * 64), self.cache)
        self.assertEqual(list(self.cache.iterdir()), [])

    def test_a_damaged_cached_file_is_fetched_again(self):
        e = self.entry()
        got = br.fetch(e, self.cache)
        got.write_bytes(b"damaged")
        self.assertEqual(br.fetch(e, self.cache).read_bytes(), b"pinned input")


class UnpackTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.dir = Path(self.tmp.name)

    def test_python_is_unpacked_with_modes_and_links(self):
        make_tar(self.dir / "py.tar.gz", {"python/bin/python3.13": b"exe", "python/bin/python3": ("link", "python3.13"),
                                          "python/lib/python3.13/site-packages/x.py": b""})
        top = br.extract_python(self.dir / "py.tar.gz", self.dir / "out")
        self.assertTrue(os.access(top / "bin" / "python3.13", os.X_OK))
        self.assertTrue((top / "bin" / "python3").is_symlink())
        self.assertEqual(br.site_packages(top), top / "lib" / "python3.13" / "site-packages")

    def test_members_outside_python_or_leaving_the_folder_are_refused(self):
        make_tar(self.dir / "a.tar.gz", {"other/x": b""})
        with self.assertRaises(SystemExit):
            br.extract_python(self.dir / "a.tar.gz", self.dir / "o1")
        make_tar(self.dir / "b.tar.gz", {"python/bin/x": ("link", "../../../../etc/passwd")})
        with self.assertRaises(Exception):
            br.extract_python(self.dir / "b.tar.gz", self.dir / "o2")

    def test_a_wheel_is_unpacked_and_cannot_leave_site_packages(self):
        site = self.dir / "site"
        site.mkdir()
        with zipfile.ZipFile(self.dir / "ok.whl", "w") as z:
            z.writestr("pkg/__init__.py", "x = 1\n")
        br.extract_wheel(self.dir / "ok.whl", site)
        self.assertEqual((site / "pkg" / "__init__.py").read_text(), "x = 1\n")
        with zipfile.ZipFile(self.dir / "bad.whl", "w") as z:
            z.writestr("../evil.py", "")
        with self.assertRaises(SystemExit):
            br.extract_wheel(self.dir / "bad.whl", site)
        self.assertFalse((self.dir / "evil.py").exists())

    def test_prune_removes_caches_pip_unused_parts_and_the_tests_of_numpy_and_scipy_only(self):
        runtime = self.dir / "runtime"
        site = runtime / "lib" / "python3.13" / "site-packages"
        for rel in ("../idlelib/a.py", "../tkinter/a.py", "../json/keep.py", "pip/a.py", "pip-25.dist-info/a", "../../../share/a", "../../../include/a",
                    "numpy/tests/t.py", "scipy/fft/tests/t.py", "numpy/__pycache__/a.pyc", "numpy/core.py", "other/tests/keep.py"):
            (site / rel).parent.mkdir(parents=True, exist_ok=True)
            (site / rel).write_bytes(b"")
        br.prune(runtime)
        for gone in ("../idlelib", "../tkinter", "pip", "pip-25.dist-info", "../../../share", "../../../include"):
            self.assertFalse((site / gone).exists(), gone)
        self.assertTrue((site / ".." / "json" / "keep.py").exists())
        self.assertFalse((site / "numpy" / "tests").exists())
        self.assertFalse((site / "scipy" / "fft" / "tests").exists())
        self.assertFalse((site / "numpy" / "__pycache__").exists())
        self.assertTrue((site / "numpy" / "core.py").exists())
        self.assertTrue((site / "other" / "tests" / "keep.py").exists())


class ZipTests(unittest.TestCase):
    def test_modes_links_and_order_are_kept(self):
        with tempfile.TemporaryDirectory() as d:
            top = Path(d) / "CANARY-explorer"
            (top / "bin").mkdir(parents=True)
            (top / "bin" / "python3.13").write_bytes(b"exe")
            (top / "bin" / "python3.13").chmod(0o755)
            (top / "bin" / "python3").symlink_to("python3.13")
            (top / "README.txt").write_text("hello")
            br.write_zip(top, Path(d) / "r.zip")
            with zipfile.ZipFile(Path(d) / "r.zip") as z:
                names = z.namelist()
                self.assertEqual(names, sorted(names))
                self.assertTrue(all(n.startswith("CANARY-explorer/") for n in names))
                exe = z.getinfo("CANARY-explorer/bin/python3.13")
                if os.name != "nt":                  # Windows files have no execute bit; the Windows release is built on Windows
                    self.assertTrue(stat.S_IMODE(exe.external_attr >> 16) & stat.S_IXUSR)
                link = z.getinfo("CANARY-explorer/bin/python3")
                self.assertTrue(stat.S_ISLNK(link.external_attr >> 16))
                self.assertEqual(z.read(link), b"python3.13")
                self.assertEqual(z.read("CANARY-explorer/README.txt"), b"hello")
                self.assertTrue(z.getinfo("CANARY-explorer/bin/").is_dir())

    def test_sums_name_the_zip(self):
        with tempfile.TemporaryDirectory() as d:
            (Path(d) / "r.zip").write_bytes(b"zip")
            line = br.write_sums(Path(d) / "r.zip")
            self.assertEqual((Path(d) / "SHA256SUMS").read_text(), line)
            self.assertTrue(re.match(r"^[0-9a-f]{64}  r\.zip\n$", line))


class SourceTextTests(unittest.TestCase):
    def test_the_source_text_names_the_pyopia_web_release_only_when_there_is_one(self):
        self.assertEqual(br.process_source(None), "")
        text = br.process_source({"pyopia_web": "0.1.0"})
        self.assertIn("pyopia-web 0.1.0", text)
        self.assertIn("tag v0.1.0 of https://github.com/nimmo-smith-technologies/pyopia-web", text)
        self.assertIn("process/THIRD_PARTY_LICENSES.md", text)
        self.assertNotIn("tag v", br.process_source({"pyopia_web": "6928a12-dirty"}))     # a trial build has no tag to name


class AddProcessTests(unittest.TestCase):
    def test_the_pinned_release_is_the_default_and_false_leaves_the_tab_out(self):
        sys.path.insert(0, os.path.join(ROOT, "tools"))
        import prepare_process
        calls = []
        pin = {"url": "https://example.invalid/p.zip", "sha256": "0" * 64}
        with mock.patch.object(br, "fetch", side_effect=lambda entry, cache: calls.append(entry) or "p.zip"), \
                mock.patch.object(prepare_process, "prepare", side_effect=lambda src, dest: {"src": src, "dest": str(dest)}):
            self.assertIsNone(br.add_process(Path("t"), False, {"process": pin}, "c"))
            self.assertEqual(calls, [])
            self.assertEqual(br.add_process(Path("t"), None, {"process": pin}, "c"), {"src": "p.zip", "dest": str(Path("t") / "process")})
            self.assertEqual(calls, [pin])
            self.assertEqual(br.add_process(Path("t"), "mine.zip", {"process": pin}, "c")["src"], "mine.zip")
            self.assertEqual(len(calls), 1)
            self.assertIsNone(br.add_process(Path("t"), None, {}, "c"))          # nothing pinned, nothing to include


class PinnedInputTests(unittest.TestCase):
    def test_the_pinned_pyopia_web_release_has_a_url_and_a_sha256(self):
        pin = br.load_inputs()["process"]
        self.assertIsNotNone(pin)
        self.assertTrue(pin["url"].startswith("https://github.com/nimmo-smith-technologies/pyopia-web/releases/download/v"))
        self.assertRegex(pin["sha256"], r"^[0-9a-f]{64}$")


class LauncherTests(unittest.TestCase):
    def test_launchers_start_the_bundled_python_with_the_app(self):
        for system, (name, text) in br.LAUNCHERS.items():
            self.assertIn("canary_explorer.cli", text, system)
            self.assertIn("-s -B", text, system)
        self.assertTrue(br.LAUNCHERS["linux"][1].startswith("#!/bin/sh\n"))
        self.assertTrue(br.LAUNCHERS["macos"][1].startswith("#!/bin/sh\n"))
        self.assertIn("\r\n", br.LAUNCHERS["windows"][1])
        self.assertIn("runtime\\python.exe", br.LAUNCHERS["windows"][1])


if __name__ == "__main__":
    unittest.main()
