# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 Nimmo Smith Technologies Limited
"""The desktop edition and the web edition stay in step: one set of page parts, scripts and styles, with the differences listed here and nothing else.

A page part, script or style that one edition has and the other has not is a difference to be decided: adding it to a list below says so, and a new
shared one belongs in the fragments (web/fragments.py), the files of build_web.py's STATIC list or both pages."""
import re
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
sys.path.insert(0, str(ROOT / "src"))
import build_web  # noqa: E402
from canary_explorer.web import fragments  # noqa: E402

DESKTOP_PAGE = ROOT / "src" / "canary_explorer" / "web" / "static" / "shell.html"
WEB_PAGE = ROOT / "webapp" / "index.template.html"
DESKTOP_ONLY = {"folder.js"}                               # choosing a folder on the computer
WEB_ONLY = {"webshim.js", "data.js", "offline.js", "webapp.css"}   # answering /api from the worker, the data held in the browser, the saved copy


def referenced(path, pattern):
    return {Path(n).name for n in re.findall(pattern, path.read_text(encoding="utf-8"))}


class Parity(unittest.TestCase):
    def test_both_pages_load_the_same_scripts_and_styles_except_the_listed_ones(self):
        for pattern in (r'<script src="([^"]+)"', r'<link rel="stylesheet" href="([^"]+)"'):
            desktop, web = referenced(DESKTOP_PAGE, pattern), referenced(WEB_PAGE, pattern)
            self.assertEqual(desktop - DESKTOP_ONLY, web - WEB_ONLY, "the pages load different files")
            self.assertEqual(desktop & WEB_ONLY, set())
            self.assertEqual(web & DESKTOP_ONLY, set())

    def test_every_shared_file_is_in_the_web_edition(self):
        shared = (referenced(DESKTOP_PAGE, r'<script src="([^"]+)"') | referenced(DESKTOP_PAGE, r'<link rel="stylesheet" href="([^"]+)"')) - DESKTOP_ONLY
        self.assertEqual(shared - set(build_web.STATIC), set(), "the web edition does not carry a file the desktop page uses")

    def test_both_pages_take_the_same_fragments(self):
        for _name, pattern in fragments.MARKERS:
            self.assertEqual(bool(re.search(pattern, DESKTOP_PAGE.read_text(encoding="utf-8"))),
                             bool(re.search(pattern, WEB_PAGE.read_text(encoding="utf-8"))), pattern)

    def test_the_shared_parts_of_both_pages_have_the_same_elements(self):
        ids = lambda p: set(re.findall(r'id="([^"]+)"', fragments.fill(p.read_text(encoding="utf-8"), "x")))
        shared = {"tab-explore", "tab-process", "process", "process-frame", "process-run", "process-run-use", "process-run-status", "process-missing", "explore"}
        self.assertEqual(shared - ids(DESKTOP_PAGE), set())
        self.assertEqual(shared - ids(WEB_PAGE), set())


if __name__ == "__main__":
    unittest.main()
