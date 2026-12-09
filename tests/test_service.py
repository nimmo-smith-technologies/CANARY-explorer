# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 Nimmo Smith Technologies Limited
import json
import os
import tempfile
import threading
import unittest
import urllib.error
import urllib.request

import helpers

from canary_explorer.web import server as srv
from canary_explorer.web import reconstruct
from canary_explorer.web.service import Service, Superseded, frame_fields, frame_sensors, run_folder, valid_run

W, H = 64, 48


BOTH = "temperature_c=4.25;pressure_dbar=12.345;station_id=S"
ONE_NA = "temperature_c=NA;pressure_dbar=7;station_id=S"
NONE = "refractive_index=1.34;station_id=S"


class ServiceTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        helpers.make_run(self.tmp.name, "20260101T000000", 3)
        helpers.make_run(self.tmp.name, "20260102T000000", 2, description="")
        helpers.make_run(self.tmp.name, "empty", 0)
        os.makedirs(os.path.join(self.tmp.name, "not a run"))
        self.svc = Service(self.tmp.name, width=W, height=H, fft_workers=1)

    def test_runs_are_listed_newest_first_with_frames_and_aux(self):
        runs = self.svc.runs()["runs"]
        self.assertEqual([r["name"] for r in runs], ["empty", "20260102T000000", "20260101T000000"])
        self.assertEqual([r["frames"] for r in runs], [0, 2, 3])
        self.assertEqual(runs[2]["aux"], {"station_id": "S", "note": "n", "refractive_index": 1.34,
                                             "path_length_mm": None, "offset_mm": None})
        self.assertEqual(runs[1]["aux"], {"station_id": "", "note": "", "refractive_index": None, "path_length_mm": None, "offset_mm": None})

    def test_path_length_and_offset_are_numbers_or_none(self):
        for text, path_length, offset in (
                ("refractive_index=1.34;path_length_mm=13.05;offset_mm=12.4;", 13.05, 12.4),
                ("path_length_mm=50;station_id=S", 50.0, None),            # older frames, or no offset saved: left out
                ("path_length_mm=NA;offset_mm=abc", None, None),           # a value that is not a number is not carried
                ("", None, None)):
            with self.subTest(text=text):
                tmp = tempfile.TemporaryDirectory()
                self.addCleanup(tmp.cleanup)
                helpers.make_run(tmp.name, "20260103T000000", 1, description=text)
                run = Service(tmp.name, width=W, height=H, fft_workers=1).runs()["runs"][0]
                self.assertEqual((run["aux"]["path_length_mm"], run["aux"]["offset_mm"]), (path_length, offset))

    def test_frame_info(self):
        self.assertEqual(self.svc.frame_info("20260101T000000"), {"run": "20260101T000000", "count": 3})
        self.assertEqual(self.svc.frame_info("20260101T000000", "1")["index"], 1)
        with self.assertRaises(ValueError):
            self.svc.frame_info("20260101T000000", "3")

    def test_run_names_cannot_leave_the_folder(self):
        for bad in ("..", ".", "../x", "a/b", "/etc", "", "not a run"):
            with self.assertRaises(FileNotFoundError, msg=bad):
                self.svc.frame_info(bad)
        self.assertFalse(valid_run("a/b"))

    def test_a_linked_run_is_not_followed(self):
        outside = tempfile.TemporaryDirectory()
        self.addCleanup(outside.cleanup)
        helpers.make_run(outside.name, "real", 1)
        os.symlink(os.path.join(outside.name, "real"), os.path.join(self.tmp.name, "link"))
        with self.assertRaises(FileNotFoundError):
            self.svc.frame_info("link")
        self.assertNotIn("link", [r["name"] for r in self.svc.runs()["runs"]])

    def test_a_single_run_is_served_alone(self):
        root, only = run_folder(os.path.join(self.tmp.name, "20260101T000000"))
        svc = Service(root, only, width=W, height=H)
        self.assertEqual([r["name"] for r in svc.runs()["runs"]], ["20260101T000000"])
        with self.assertRaises(FileNotFoundError):
            svc.frame_info("20260102T000000")

    def test_a_plane_is_a_png_of_the_requested_size(self):
        body, d = self.svc.render({"src": "run", "run": "20260101T000000", "index": "0", "z": "10", "wavelength_nm": "660"})
        self.assertEqual(body[:8], b"\x89PNG\r\n\x1a\n")
        self.assertEqual(int.from_bytes(body[16:20], "big"), W)
        self.assertEqual(int.from_bytes(body[20:24], "big"), H)
        self.assertEqual(d["cache"], "miss")
        _, d = self.svc.render({"src": "run", "run": "20260101T000000", "index": "0", "z": "10", "gamma": "0.8"})
        self.assertEqual(d["cache"], "hit")

    def test_the_zero_order_notch_is_off_by_default_and_checked(self):
        q = {"src": "run", "run": "20260101T000000", "index": "0", "z": "10"}
        plain, _ = self.svc.render(q)
        same, _ = self.svc.render(dict(q, zero_width="0", zero_keep="0.5"))     # width 0: the first row and column only, whatever the keep
        self.assertEqual(same, plain)
        notched, _ = self.svc.render(dict(q, zero_width="6", zero_keep="0"))
        self.assertNotEqual(notched, plain)
        for bad in ({"zero_width": "201"}, {"zero_width": "-1"}, {"zero_keep": "1.5"}, {"zero_width": "x"}):
            with self.assertRaises(ValueError, msg=str(bad)):
                self.svc.render(dict(q, **bad))

    def test_sensors_come_from_the_frame_metadata(self):
        for desc, expected in ((BOTH, {"temperature_c": 4.25, "pressure_dbar": 12.345}), (ONE_NA, {"pressure_dbar": 7.0}), (NONE, {})):
            run = helpers.make_run(self.tmp.name, "s{}".format(len(desc)), 1, description=desc)
            path = os.path.join(run, os.listdir(run)[0])
            self.assertEqual(frame_sensors(path), expected)
            _, d = self.svc.render({"src": "run", "run": os.path.basename(run)})
            self.assertEqual(d["sensors"], expected)
        self.assertEqual(frame_sensors(os.path.join(self.tmp.name, "missing.tiff")), {})

    def test_bad_requests(self):
        with self.assertRaises(ValueError):
            self.svc.render({"src": "live"})
        with self.assertRaises(ValueError):
            self.svc.render({"src": "run", "run": "20260101T000000", "z": "nan"})
        with self.assertRaises(FileNotFoundError):
            self.svc.render({"src": "run", "run": "empty"})

    def test_an_older_request_is_superseded(self):
        q = {"src": "run", "run": "20260101T000000", "cid": "c", "seq": "5"}
        self.svc.render(q)
        with self.assertRaises(Superseded):
            self.svc.render(dict(q, seq="4"))


def png_pixels(body):
    """The pixels of a PNG made by png.encode_raw (8-bit grey, one IDAT run): a list of the bytes without the filter bytes."""
    import struct
    import zlib
    width = int.from_bytes(body[16:20], "big")
    pos, data = 8, b""
    while pos < len(body):
        n, kind = struct.unpack(">I4s", body[pos:pos + 8])
        if kind == b"IDAT":
            data += body[pos + 8:pos + 8 + n]
        pos += 12 + n
    raw = zlib.decompress(data)
    return [b for r in range(len(raw) // (width + 1)) for b in raw[r * (width + 1) + 1:(r + 1) * (width + 1)]]


class BackgroundTests(unittest.TestCase):
    """A stored frame corrected by a background made from frames of its own run (bgmode, bgn, bgstat)."""

    def setUp(self):
        import random
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        rng = random.Random(3)

        def noisy(level):
            return bytes(min(254, max(1, int(rng.gauss(level, 4)))) for _ in range(W * H))
        frames = [bytes([(x * 7 + y * 3) % 200 + 20 for y in range(H) for x in range(W)])] + [noisy(120) for _ in range(5)]
        descs = ["seq=%d;exposure_us=100;laser_duty_pct=60;gain=0" % i for i in range(6)]
        descs[1] = "seq=1;exposure_us=5000;laser_duty_pct=60;gain=0"
        helpers.make_run_frames(self.tmp.name, "run1", frames, descs, W, H)
        helpers.make_run_frames(self.tmp.name, "single", frames[:1], descs[:1], W, H)
        self.svc = Service(self.tmp.name, width=W, height=H, fft_workers=1)

    def q(self, **kw):
        base = {"src": "run", "run": "run1", "index": "0", "z": "10", "x": "0", "y": "0", "w": str(W), "h": str(H), "ds": "1", "cid": "a"}
        base.update({k: str(v) for k, v in kw.items()})
        return base

    def test_nothing_asked_for_is_as_before(self):
        _, d = self.svc.render(self.q(seq=1))
        self.assertIsNone(d["background"])

    def test_a_fixed_background_changes_the_picture_and_says_what_it_used(self):
        plain, _ = self.svc.render(self.q(seq=1))
        fixed, d = self.svc.render(self.q(seq=2, bgmode="fixed"))
        self.assertIn("fixed, 6 frames spread over the run, median", d["background"]["text"])
        self.assertIn("exposure_us differs between the background's frames (100, 5000)", d["background"]["warn"][0])
        self.assertNotEqual(plain, fixed)

    def test_a_local_background_uses_the_nearest_frames_and_leaves_the_frame_out(self):
        _, d = self.svc.render(self.q(index=3, seq=3, bgmode="local", bgn=4, bgstat="mean"))
        self.assertIn("local, 4 nearest frames, mean", d["background"]["text"])
        self.assertIn("exposure_us differs between the background's frames (100, 5000)", d["background"]["warn"][0])   # frames 1, 2, 4 and 5

    def test_a_frame_recorded_with_other_settings_than_the_background_is_flagged(self):
        _, d = self.svc.render(self.q(index=1, seq=4, bgmode="local", bgn=2))      # the background is frames 0 and 2, both at 100 us
        self.assertEqual(d["background"]["warn"], ["exposure_us is 100 in the background and 5000 in this frame"])

    def test_one_readable_frame_gives_no_background_and_the_frame_as_it_is(self):
        plain, _ = self.svc.render(self.q(run="single", seq=5))
        body, d = self.svc.render(self.q(run="single", seq=6, bgmode="fixed"))
        self.assertIn("no background", d["background"]["text"])
        self.assertEqual(body, plain)

    def test_the_raw_view_is_corrected_in_the_same_grey_range(self):
        raw0, d0 = self.svc.render(self.q(index=3, seq=7, view="raw"))
        raw1, d1 = self.svc.render(self.q(index=3, seq=8, view="raw", bgmode="local"))
        self.assertIsNone(d0["background"])
        self.assertIn("local, 5 nearest frames", d1["background"]["text"])
        self.assertNotEqual(raw0, raw1)
        a, b = png_pixels(raw0), png_pixels(raw1)
        self.assertLess(abs(sum(a) / len(a) - sum(b) / len(b)), 3.0)

    def test_different_backgrounds_do_not_share_a_cached_plane(self):
        _, d1 = self.svc.render(self.q(seq=9, bgmode="fixed", bgn=3))
        _, d2 = self.svc.render(self.q(seq=10, bgmode="fixed", bgn=6))
        _, d3 = self.svc.render(self.q(seq=11, bgmode="fixed", bgn=6, gamma="0.8"))
        self.assertEqual((d1["cache"], d2["cache"], d3["cache"]), ("miss", "miss", "hit"))

    def test_bad_settings_are_refused(self):
        for bad in ({"bgn": 99}, {"bgn": 1}, {"bgmode": "run1"}, {"bgstat": "mode"}):
            with self.assertRaises(ValueError):
                self.svc.render(self.q(seq=12, **bad))

    def test_changing_the_folder_drops_the_backgrounds(self):
        self.svc.render(self.q(seq=13, bgmode="fixed"))
        self.assertTrue(self.svc._bgs and self.svc._bgframes)
        self.svc.set_folder(self.tmp.name)
        self.assertFalse(self.svc._bgs or self.svc._bgframes)

    def test_all_the_pairs_of_a_frames_metadata_are_read(self):
        run = os.path.join(self.tmp.name, "run1")
        fields = frame_fields(os.path.join(run, sorted(os.listdir(run))[1]))
        self.assertEqual((fields["seq"], fields["exposure_us"]), ("1", "5000"))
        self.assertEqual(frame_fields(os.path.join(run, "missing.tiff")), {})


class BackgroundFromFramesTests(unittest.TestCase):
    """The synced functions (CANARY's own tests for them are ported here, so that a sync that breaks them is noticed)."""

    def test_frames_are_spread_evenly_over_the_run(self):
        self.assertEqual(reconstruct.spread_indices(5, 10), [0, 1, 2, 3, 4])
        self.assertEqual(reconstruct.spread_indices(100, 10), [0, 11, 22, 33, 44, 55, 66, 77, 88, 99])
        self.assertEqual(reconstruct.spread_indices(3, 2), [0, 2])

    def test_the_nearest_frames_are_as_many_before_as_after_and_never_the_frame_itself(self):
        self.assertEqual(reconstruct.nearest_indices(100, 50, 10), [45, 46, 47, 48, 49, 51, 52, 53, 54, 55])
        self.assertEqual(reconstruct.nearest_indices(100, 2, 10), [0, 1, 3, 4, 5, 6, 7, 8, 9, 10, 11][:10])
        self.assertEqual(reconstruct.nearest_indices(100, 99, 4), [95, 96, 97, 98])
        self.assertEqual(reconstruct.nearest_indices(4, 1, 10), [0, 2, 3])

    def test_the_middle_value_ignores_a_particle_in_one_frame_and_the_mean_does_not(self):
        import numpy as np
        frames = [np.full((H, W), 100, np.uint8) for _ in range(5)]
        frames[2][10:20, 10:20] = 20
        med, d = reconstruct.background_from_frames(np, frames, "median")
        mean, _ = reconstruct.background_from_frames(np, frames, "mean")
        self.assertEqual(med.dtype, np.float32)
        self.assertEqual(float(med[15, 15]), 100.0)
        self.assertAlmostEqual(float(mean[15, 15]), 84.0, places=3)
        self.assertEqual((d["frames"], d["stat"]), (5, "median"))
        self.assertAlmostEqual(d["level"], 100.0, places=2)
        self.assertEqual((d["level_min"] < d["level_max"], d["saturated_pct"]), (True, 0.0))

    def test_two_frames_are_needed(self):
        import numpy as np
        with self.assertRaises(ValueError):
            reconstruct.background_from_frames(np, [np.zeros((H, W), np.uint8)], "mean")

    def test_the_request_settings_for_a_background_are_checked(self):
        p = reconstruct.parse({"bgmode": "local", "bgn": "12", "bgstat": "mean"}, W, H)
        self.assertEqual((p["bgmode"], p["bgn"], p["bgstat"]), ("local", 12, "mean"))
        p = reconstruct.parse({}, W, H)
        self.assertEqual((p["bgmode"], p["bgn"], p["bgstat"]), ("none", 10, "median"))
        for bad in ({"bgn": "1"}, {"bgn": "31"}, {"bgstat": "mode"}, {"bgmode": "run1"}):
            with self.assertRaises(ValueError):
                reconstruct.parse(bad, W, H)


class ServerTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        helpers.make_run(cls.tmp.name, "20260101T000000", 1)
        helpers.make_run(cls.tmp.name, "both", 1, description=BOTH)
        helpers.make_run(cls.tmp.name, "one", 1, description=ONE_NA)
        cls.server = srv.make_server(Service(cls.tmp.name, width=W, height=H, fft_workers=1))
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()
        cls.base = "http://127.0.0.1:{}".format(cls.server.server_address[1])

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()
        cls.tmp.cleanup()

    def get(self, path, headers=None):
        req = urllib.request.Request(self.base + path, headers=headers or {})
        try:
            with urllib.request.urlopen(req) as r:
                return r.status, r.headers, r.read()
        except urllib.error.HTTPError as e:
            return e.code, e.headers, e.read()

    def test_content_types(self):
        for path, ctype in (("/", "text/html"), ("/preview.js", "text/javascript"), ("/shim.js", "text/javascript"),
                            ("/style.css", "text/css"), ("/shell.css", "text/css"), ("/preview.css", "text/css"), ("/api/runs", "application/json"),
                            ("/api/preview/info", "application/json"),
                            ("/api/preview/plane.png?src=run&run=20260101T000000&z=5", "image/png")):
            status, headers, _ = self.get(path)
            self.assertEqual(status, 200, path)
            self.assertTrue(headers["Content-Type"].startswith(ctype), path)

    def test_sensor_headers_are_sent_only_for_values_the_frame_has(self):
        for run, temp, pres in (("both", "4.25", "12.345"), ("one", None, "7"), ("20260101T000000", None, None)):
            status, headers, _ = self.get("/api/preview/plane.png?src=run&run={}&z=5".format(run))
            self.assertEqual(status, 200, run)
            self.assertEqual(headers["X-Temperature-C"], temp, run)
            self.assertEqual(headers["X-Pressure-Dbar"], pres, run)

    def test_background_headers_are_sent_only_for_a_corrected_frame(self):
        status, headers, _ = self.get("/api/preview/plane.png?src=run&run=20260101T000000&z=5")
        self.assertEqual((status, headers["X-Background"]), (200, None))
        status, headers, _ = self.get("/api/preview/plane.png?src=run&run=20260101T000000&z=5&bgmode=fixed")
        self.assertEqual(status, 200)
        self.assertIn("no background", headers["X-Background"])         # a run of one frame
        self.assertIsNone(headers["X-Background-Warn"])
        self.assertEqual(self.get("/api/preview/plane.png?src=run&run=20260101T000000&z=5&bgn=99")[0], 400)

    def test_the_page_holds_the_viewer_and_no_instrument_parts(self):
        _, _, body = self.get("/")
        html = body.decode()
        for needed in ('id="cv"', 'id="src"', 'id="z"', '/shim.js', '/preview.js'):
            self.assertIn(needed, html)
        for absent in ("data-instrument-only", "livebox", "laserdlg", "preview-live", "common.js"):
            self.assertNotIn(absent, html)

    def test_branding_is_absent(self):
        self.assertEqual(self.get("/api/branding")[0], 404)

    def test_other_hosts_and_methods_are_refused(self):
        self.assertEqual(self.get("/api/runs", {"Host": "example.com"})[0], 403)
        req = urllib.request.Request(self.base + "/api/runs", data=b"{}", method="POST")
        with self.assertRaises(urllib.error.HTTPError) as cm:
            urllib.request.urlopen(req)
        self.assertEqual(cm.exception.code, 405)

    def test_errors_are_json(self):
        status, headers, body = self.get("/api/preview/frame?run=..")
        self.assertEqual(status, 404)
        self.assertFalse(json.loads(body)["ok"])
        self.assertEqual(self.get("/api/preview/plane.png?src=run&run=20260101T000000&z=abc")[0], 400)


if __name__ == "__main__":
    unittest.main()
