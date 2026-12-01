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

    def test_a_folder_is_accepted_but_the_viewer_is_not_built_yet(self):
        with tempfile.TemporaryDirectory() as d:
            self.assertEqual(cli.main([d]), 1)


if __name__ == "__main__":
    unittest.main()
