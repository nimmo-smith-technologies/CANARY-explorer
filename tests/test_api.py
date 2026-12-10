# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 Nimmo Smith Technologies Limited
import json
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "src"))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import helpers  # noqa: E402
from canary_explorer.web import api  # noqa: E402
from canary_explorer.web.service import Service  # noqa: E402


class ApiTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        helpers.make_run(self.tmp.name, "20260101T000000", 2, width=64, height=48)
        self.svc = Service(self.tmp.name, width=64, height=48, fft_workers=1)

    def test_the_routes_of_the_viewer(self):
        code, body, ctype, headers = api.get(self.svc, "/api/runs", {})
        self.assertEqual((code, ctype), (200, api.JSON))
        self.assertEqual(json.loads(body)["runs"][0]["frames"], 2)
        code, body, _, _ = api.get(self.svc, "/api/preview/frame", {"run": "20260101T000000", "index": "1"})
        self.assertEqual((code, json.loads(body)["index"]), (200, 1))
        code, body, ctype, headers = api.get(self.svc, "/api/preview/plane.png", {"src": "run", "run": "20260101T000000", "z": "5"})
        self.assertEqual((code, ctype, body[:4]), (200, "image/png", b"\x89PNG"))
        self.assertIn("X-Lo", dict(headers))
        self.assertEqual(api.get(self.svc, "/api/preview/info", {})[0], 200)

    def test_errors_become_statuses(self):
        self.assertEqual(api.get(self.svc, "/api/nothing", {})[0], 404)
        self.assertEqual(api.get(self.svc, "/api/preview/frame", {"run": "nope"})[0], 404)
        self.assertEqual(api.get(self.svc, "/api/preview/plane.png", {"src": "run", "run": "20260101T000000", "z": "abc"})[0], 400)

    def test_a_host_can_add_routes(self):
        code, body, _, _ = api.get(self.svc, "/api/extra", {"a": "1"}, {"/api/extra": lambda q: {"got": q["a"]}})
        self.assertEqual((code, json.loads(body)), (200, {"got": "1"}))


if __name__ == "__main__":
    unittest.main()
