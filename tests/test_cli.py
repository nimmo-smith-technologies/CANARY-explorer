# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 Nimmo Smith Technologies Limited
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "src"))

from canary_explorer import cli  # noqa: E402


class CliTests(unittest.TestCase):
    def test_a_missing_folder_is_refused(self):
        self.assertEqual(cli.main(["/no/such/folder"]), 2)

    def test_a_run_with_an_unusable_folder_name_is_refused(self):
        with tempfile.TemporaryDirectory() as d:
            run = os.path.join(d, "bad name")
            os.mkdir(run)
            open(os.path.join(run, "frame_20260101T000000_000ms_000000.tiff"), "wb").close()
            self.assertEqual(cli.main([run, "--no-browser"]), 2)


if __name__ == "__main__":
    unittest.main()
