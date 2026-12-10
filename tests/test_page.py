# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 Nimmo Smith Technologies Limited
"""The desktop page and the web edition's page share their notice and sample-data text (static/notice.html, static/sampledata.html)."""
import unittest

from canary_explorer import __version__
from canary_explorer.web import fragments, server


class SharedText(unittest.TestCase):
    def test_desktop_page_has_the_shared_text(self):
        html = server.page().decode("utf-8")
        self.assertIn("Instructions", html)
        self.assertIn("CANARY sample data</a>", html)
        self.assertIn("is free software (AGPL-3.0-or-later)", html)
        self.assertIn("CANARY-explorer " + __version__, html)
        for left in ("__BUILD__", "<!-- notice", "<!-- sampledata"):
            self.assertNotIn(left, html)

    def test_fill_puts_each_fragment_at_its_marker(self):
        out = fragments.fill("<a><!-- notice: x --></a><b><!-- sampledata: y --></b>", "9.9")
        self.assertIn("9.9", out)
        self.assertIn("registered trademark", out)
        self.assertIn("Sample data", out)


if __name__ == "__main__":
    unittest.main()
