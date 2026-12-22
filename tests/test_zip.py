# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 Nimmo Smith Technologies Limited
"""Zip files of runs: read where they are, one frame unpacked at a time (service.ZipRuns and the folder calls that use it)."""
import os
import shutil
import tempfile
import unittest
import zipfile

import helpers

from canary_explorer.web import service as svc_mod
from canary_explorer.web.service import Service, ZipRuns, list_folders

W, H = 64, 48


def zip_run(zpath, run_folder, frames, compress=True, prefix=0, seed=1, extra=()):
    """Add a run of `frames` frames to the zip, as the instrument's output is zipped (a folder of frame_*.tiff files, and events.log)."""
    import random
    rng = random.Random(seed)
    mode = zipfile.ZIP_DEFLATED if compress else zipfile.ZIP_STORED
    with zipfile.ZipFile(zpath, "a", mode) as z:
        for i in range(frames):
            pixels = bytes(rng.randrange(60, 200) for _ in range(W * H))
            name = "frame_20260101T0000{:02d}_000ms_{:06d}.tiff".format(i + prefix, i + prefix)
            z.writestr((run_folder + "/" if run_folder else "") + name, helpers.tiff_bytes(pixels, W, H, "refractive_index=1.34;station_id=S;note=n"))
        z.writestr((run_folder + "/" if run_folder else "") + "events.log", "log\n")
        for name, data in extra:
            z.writestr(name, data)


class ZipTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = os.path.realpath(self.tmp.name)
        self.zip = os.path.join(self.root, "20260101T000000.zip")
        zip_run(self.zip, "20260101T000000", 3)

    def service(self, path=None):
        s = Service(width=W, height=H, fft_workers=1)
        self.addCleanup(lambda: s.zips and s.zips.close())
        s.set_folder(path or self.zip)
        return s

    def test_a_zip_file_is_a_run_with_its_frames_and_aux(self):
        s = self.service()
        runs = s.runs()["runs"]
        self.assertEqual([(r["name"], r["frames"]) for r in runs], [("20260101T000000", 3)])
        self.assertEqual(runs[0]["aux"]["station_id"], "S")
        self.assertEqual(s.folder(), {"folder": self.zip, "only": None, "zips": 1})

    def test_a_plane_is_made_from_a_frame_in_a_zip_stored_or_deflated(self):
        for compress in (True, False):
            z = os.path.join(self.root, "c{}.zip".format(compress))
            zip_run(z, "r1", 2, compress=compress)
            s = self.service(z)
            body, d = s.render({"src": "run", "run": "r1", "index": "1", "z": "5", "cid": "a", "seq": "1"})
            self.assertTrue(body.startswith(b"\x89PNG"))
            self.assertEqual(d["source"], "frame_20260101T000001_000ms_000001")

    def test_a_background_and_the_metadata_come_from_frames_in_the_zip(self):
        s = self.service()
        body, d = s.render({"src": "run", "run": "20260101T000000", "index": "1", "bg": "1", "bgmode": "fixed", "bgn": "3", "cid": "b", "seq": "1"})
        self.assertIn("frames", d["background"]["text"])

    def test_a_folder_reads_its_zip_files_beside_its_runs(self):
        helpers.make_run(self.root, "folder-run", 2)
        s = self.service(self.root)
        self.assertEqual(sorted(r["name"] for r in s.runs()["runs"]), ["20260101T000000", "folder-run"])
        self.assertEqual(s.folder()["zips"], 1)
        self.assertEqual(s.frame_info("20260101T000000", 2)["name"], "frame_20260101T000002_000ms_000002.tiff")

    def test_choosing_one_zip_leaves_the_folders_own_runs_out(self):
        helpers.make_run(self.root, "folder-run", 2)
        s = self.service(self.zip)
        self.assertEqual([r["name"] for r in s.runs()["runs"]], ["20260101T000000"])
        with self.assertRaises(FileNotFoundError):
            s.frame_info("folder-run")

    def test_a_run_split_over_zips_is_one_run_and_a_name_taken_by_a_folder_gets_a_number(self):
        a, b = os.path.join(self.root, "a.zip"), os.path.join(self.root, "b.zip")
        zip_run(a, "same", 2)
        zip_run(b, "same", 2, prefix=2)
        helpers.make_run(self.root, "taken", 1)
        zip_run(os.path.join(self.root, "c.zip"), "taken", 1)
        s = self.service(self.root)
        runs = {r["name"]: r["frames"] for r in s.runs()["runs"]}
        self.assertEqual(runs["same"], 4)
        self.assertEqual(runs["taken"], 1)
        self.assertEqual(runs["taken-2"], 1)

    def test_two_folders_of_one_zip_with_the_same_name_are_two_runs(self):
        z = os.path.join(self.root, "x.zip")
        zip_run(z, "a/run", 1)
        zip_run(z, "b/run", 2)
        s = self.service(z)
        self.assertEqual(sorted((r["name"], r["frames"]) for r in s.runs()["runs"]), [("run", 1), ("run-2", 2)])

    def test_frames_at_the_top_of_a_zip_take_the_zips_name(self):
        z = os.path.join(self.root, "top.zip")
        zip_run(z, "", 2)
        self.assertEqual([(r["name"], r["frames"]) for r in self.service(z).runs()["runs"]], [("top", 2)])

    def test_a_zip_with_no_frames_or_not_a_zip_is_refused_with_a_reason(self):
        empty = os.path.join(self.root, "empty.zip")
        with zipfile.ZipFile(empty, "w") as z:
            z.writestr("notes.txt", "x")
        broken = os.path.join(self.root, "broken.zip")
        with open(broken, "wb") as f:
            f.write(b"not a zip")
        s = Service(width=W, height=H, fft_workers=1)
        for p in (empty, broken):
            with self.assertRaises(ValueError):
                s.set_folder(p)
        with self.assertRaises(ValueError):
            s.set_folder(os.path.join(self.root, "nothing.txt"))
        open(os.path.join(self.root, "nothing.txt"), "w").close()
        with self.assertRaises(ValueError):
            s.set_folder(os.path.join(self.root, "nothing.txt"))

    def test_a_damaged_zip_in_a_folder_is_skipped_and_the_others_are_read(self):
        with open(os.path.join(self.root, "broken.zip"), "wb") as f:
            f.write(b"not a zip")
        self.assertEqual([r["name"] for r in self.service(self.root).runs()["runs"]], ["20260101T000000"])

    def test_a_damaged_frame_is_an_error_for_that_frame_only(self):
        z = os.path.join(self.root, "bad.zip")
        zip_run(z, "r", 2)
        with open(z, "rb") as f:
            data = bytearray(f.read())
        i = data.index(b"frame_20260101T000000")
        data[i + 200] ^= 0xFF                                      # a byte inside the first frame's data
        with open(z, "wb") as f:
            f.write(bytes(data))
        s = self.service(z)
        with self.assertRaises((OSError, ValueError)):
            s.render({"src": "run", "run": "r", "index": "0", "z": "5", "cid": "a", "seq": "1"})
        s.render({"src": "run", "run": "r", "index": "1", "z": "5", "cid": "a", "seq": "2"})

    def test_entries_that_are_not_frames_or_are_too_large_are_skipped(self):
        z = os.path.join(self.root, "mixed.zip")
        zip_run(z, "r", 1, extra=[("r/readme.txt", "x"), ("r/frame_20260101T000009_000ms_000009.tiff.bak", "x")])
        zr = ZipRuns([z])
        self.addCleanup(zr.close)
        self.assertEqual(zr.names("r"), ["frame_20260101T000000_000ms_000000.tiff"])
        self.assertEqual(zr.skipped, 2)

    def test_unpacked_frames_are_kept_few_and_removed_at_the_end(self):
        z = os.path.join(self.root, "many.zip")
        zip_run(z, "r", svc_mod.ZIP_CACHE + 5)
        zr = ZipRuns([z])
        for name in zr.names("r"):
            zr.path("r", name)
        tmp = zr._tmp
        self.assertEqual(len(zr._files), svc_mod.ZIP_CACHE)
        self.assertEqual(sum(len(f) for _, _, f in os.walk(tmp)), svc_mod.ZIP_CACHE)
        zr.close()
        self.assertFalse(os.path.exists(tmp))

    def test_changing_the_folder_closes_the_old_zips(self):
        s = self.service()
        tmp_zip = s.zips
        s.runs()
        other = os.path.join(self.root, "plain")
        helpers.make_run(other, "p", 1)
        s.set_folder(other)
        self.assertIsNone(s.zips)
        self.assertEqual(tmp_zip._handles, {})

    def test_a_frame_is_handed_over_as_the_instrument_wrote_it_from_a_zip_or_a_folder(self):
        from canary_explorer.web import api
        s = self.service()
        name, data = s.frame_file("20260101T000000", 1)
        self.assertEqual(name, "frame_20260101T000001_000ms_000001.tiff")
        self.assertEqual(data[:4], b"II*\x00")
        code, body, ctype, headers = api.get(s, "/api/preview/frame.tiff", {"run": "20260101T000000", "index": "1"})
        self.assertEqual((code, body, ctype, headers), (200, data, "image/tiff", [("X-Frame-Name", name)]))
        self.assertEqual(api.get(s, "/api/preview/frame.tiff", {"run": "20260101T000000", "index": "9"})[0], 400)
        helpers.make_run(self.root, "loose", 2)
        s.set_folder(os.path.join(self.root, "loose"))
        self.assertEqual(s.frame_file("loose", 0)[1][:4], b"II*\x00")

    def test_the_dialog_started_from_a_zip_file_lists_its_folder(self):
        self.assertEqual(list_folders(self.zip)["path"], self.root)

    def test_the_folder_dialog_lists_zip_files(self):
        out = list_folders(self.root)
        self.assertEqual([z["name"] for z in out["zips"]], ["20260101T000000.zip"])
        self.assertEqual(out["zips"][0]["path"], self.zip)


if __name__ == "__main__":
    unittest.main()
