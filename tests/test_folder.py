# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 Nimmo Smith Technologies Limited
"""Starting without a folder, choosing the folder from the page's calls, and quitting."""
import json
import os
import tempfile
import threading
import unittest
import urllib.error
import urllib.request

import helpers

from canary_explorer.web import server as srv
from canary_explorer.web.service import Service, list_folders

W, H = 64, 48


class ListFoldersTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = os.path.realpath(self.tmp.name)
        helpers.make_run(self.root, "20260101T000000", 1)
        os.makedirs(os.path.join(self.root, "Plain"))
        os.makedirs(os.path.join(self.root, ".hidden"))
        open(os.path.join(self.root, "a file"), "w").close()

    def test_only_visible_folders_are_listed_and_runs_are_marked(self):
        d = list_folders(self.root)
        self.assertEqual(d["path"], self.root)
        self.assertEqual([(e["name"], e["is_run"]) for e in d["entries"]], [("20260101T000000", True), ("Plain", False)])
        self.assertFalse(d["is_run"])
        self.assertEqual(d["parent"], os.path.dirname(self.root))

    def test_a_run_is_marked_and_a_link_is_not_listed(self):
        link = os.path.join(self.root, "link")
        try:
            os.symlink(os.path.join(self.root, "Plain"), link)
        except (OSError, NotImplementedError):
            self.skipTest("no symbolic links here")
        names = [e["name"] for e in list_folders(self.root)["entries"]]
        self.assertNotIn("link", names)
        self.assertTrue(list_folders(os.path.join(self.root, "20260101T000000"))["is_run"])

    def test_bad_paths(self):
        for bad in ("relative/path", os.path.join(self.root, "a file"), os.path.join(self.root, "missing")):
            with self.assertRaises(ValueError):
                list_folders(bad)

    def test_the_home_folder_is_the_default(self):
        self.assertEqual(list_folders()["path"], os.path.realpath(os.path.expanduser("~")))


class ChooseFolderTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = os.path.realpath(self.tmp.name)
        helpers.make_run(self.root, "20260101T000000", 2, description="temperature_c=5")
        helpers.make_run(self.root, "20260102T000000", 1)
        self.server = srv.make_server(Service(None, width=W, height=H, fft_workers=1))
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.addCleanup(self.stop)
        self.base = "http://127.0.0.1:{}".format(self.server.server_address[1])

    def stop(self):
        self.server.shutdown()
        self.server.server_close()

    def request(self, path, body=None, headers=None, method=None):
        data = None if body is None else (body if isinstance(body, bytes) else json.dumps(body).encode())
        hdrs = dict(headers or {})
        if data is not None:
            hdrs.setdefault("Content-Type", "application/json")
        req = urllib.request.Request(self.base + path, data=data, headers=hdrs, method=method)
        try:
            with urllib.request.urlopen(req) as r:
                return r.status, self.decode(r.read())
        except urllib.error.HTTPError as e:
            return e.code, self.decode(e.read())

    @staticmethod
    def decode(raw):
        """The JSON of a reply, or the bytes when it is not JSON (an image)."""
        try:
            return json.loads(raw or b"{}")
        except ValueError:
            return raw

    def test_without_a_folder_there_are_no_runs(self):
        self.assertEqual(self.request("/api/folder"), (200, {"folder": None, "only": None, "zips": 0}))
        self.assertEqual(self.request("/api/runs"), (200, {"runs": []}))
        self.assertEqual(self.request("/api/preview/plane.png?src=run&run=20260101T000000")[0], 404)

    def test_choosing_a_folder_of_runs(self):
        status, body = self.request("/api/folder", {"path": self.root})
        self.assertEqual((status, body), (200, {"folder": self.root, "only": None, "zips": 0}))
        runs = self.request("/api/runs")[1]["runs"]
        self.assertEqual([r["name"] for r in runs], ["20260102T000000", "20260101T000000"])

    def test_choosing_one_run_serves_only_that_run(self):
        run = os.path.join(self.root, "20260101T000000")
        status, body = self.request("/api/folder", {"path": run})
        self.assertEqual((status, body["only"]), (200, "20260101T000000"))
        self.assertEqual([r["name"] for r in self.request("/api/runs")[1]["runs"]], ["20260101T000000"])

    def test_changing_the_folder_drops_what_was_remembered(self):
        self.request("/api/folder", {"path": self.root})
        self.assertEqual(self.request("/api/preview/plane.png?src=run&run=20260101T000000&z=5")[0], 200)
        other = tempfile.TemporaryDirectory()
        self.addCleanup(other.cleanup)
        self.request("/api/folder", {"path": os.path.realpath(other.name)})
        self.assertEqual(self.request("/api/preview/plane.png?src=run&run=20260101T000000&z=5")[0], 404)

    def test_bad_folders_are_refused_and_the_folder_stays(self):
        self.request("/api/folder", {"path": self.root})
        for bad in ({"path": "relative"}, {"path": os.path.join(self.root, "missing")}, {"path": 5}, {}):
            self.assertEqual(self.request("/api/folder", bad)[0], 400, bad)
        self.assertEqual(self.request("/api/folder")[1]["folder"], self.root)

    def test_the_folder_listing_call(self):
        status, body = self.request("/api/folders?path=" + urllib.request.quote(self.root))
        self.assertEqual(status, 200)
        self.assertEqual([e["name"] for e in body["entries"]], ["20260101T000000", "20260102T000000"])
        self.assertEqual(self.request("/api/folders?path=relative")[0], 400)

    def test_posts_from_other_pages_or_without_json_are_refused(self):
        body = {"path": self.root}
        self.assertEqual(self.request("/api/folder", body, {"Origin": "http://example.com"})[0], 403)
        self.assertEqual(self.request("/api/folder", body, {"Origin": "http://127.0.0.1:1"})[0], 403)
        self.assertEqual(self.request("/api/folder", body, {"Origin": self.base})[0], 200)
        self.assertEqual(self.request("/api/folder", body, {"Content-Type": "text/plain"})[0], 415)
        self.assertEqual(self.request("/api/folder", body, {"Host": "example.com"})[0], 403)
        self.assertEqual(self.request("/api/folder", b"[]")[0], 400)
        self.assertEqual(self.request("/api/folder", b"x" * 5000)[0], 413)
        self.assertEqual(self.request("/api/runs", {})[0], 405)
        self.assertEqual(self.request("/api/folder", body, method="PUT")[0], 405)

    def test_quit_stops_the_server(self):
        self.assertEqual(self.request("/api/quit", {"x": 1}, {"Origin": "http://example.com"})[0], 403)
        self.assertEqual(self.request("/api/quit", {})[0], 200)
        self.thread.join(5)
        self.assertFalse(self.thread.is_alive())


if __name__ == "__main__":
    unittest.main()
