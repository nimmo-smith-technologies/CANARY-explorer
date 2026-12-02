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
from canary_explorer.web.service import Service, Superseded, frame_sensors, run_folder, valid_run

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
        self.assertEqual(runs[2]["aux"], {"station_id": "S", "note": "n", "refractive_index": 1.34})
        self.assertEqual(runs[1]["aux"], {"station_id": "", "note": "", "refractive_index": None})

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
