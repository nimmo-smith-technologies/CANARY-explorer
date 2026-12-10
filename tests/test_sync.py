# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 Nimmo Smith Technologies Limited
import importlib.util
import os
import re
import unittest
from unittest import mock

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
WEB = os.path.join(ROOT, "src", "canary_explorer", "web")
spec = importlib.util.spec_from_file_location("sync", os.path.join(ROOT, "tools", "sync.py"))
sync = importlib.util.module_from_spec(spec)
spec.loader.exec_module(sync)

PAGE = """<!doctype html>
<dialog id="d" data-instrument-only><p>laser</p><div><input id="x"><div>inner</div></div></dialog>
<main>
  <!-- viewer:begin: the viewer's markup. -->
  <p id="keep">kept; standardised processing is done with PyOPIA after download.</p>
  <div id="livebox" class="card" data-instrument-only hidden>
    <div class="row"><button>a</button><input type="number"></div>
  </div>
  <div id="also">kept too</div>
  <!-- viewer:end -->
</main>
"""


def read(*parts):
    with open(os.path.join(WEB, *parts), encoding="utf-8") as f:
        return f.read()


class SyncTests(unittest.TestCase):
    def test_the_viewer_region_drops_instrument_only_elements(self):
        out = sync.viewer_region(PAGE)
        self.assertIn('id="keep"', out)
        self.assertIn('id="also"', out)
        self.assertNotIn("livebox", out)
        self.assertNotIn("laser", out)
        self.assertNotIn("viewer:", out)

    def test_the_replaced_wording_must_be_found_once(self):
        old, new = "standardised processing is done with PyOPIA after download.", "standardised processing is done with PyOPIA, elsewhere."
        with mock.patch.object(sync, "REPLACEMENTS", [(old, new)]):      # none is kept at present; the mechanism stays
            out = sync.viewer_region(PAGE)
            self.assertIn(new, out)
            self.assertNotIn(old, out)
            with self.assertRaises(ValueError):
                sync.viewer_region(PAGE.replace(old, "changed"))

    def test_the_region_markers_are_required(self):
        with self.assertRaises(ValueError):
            sync.viewer_region("<main></main>")

    def test_the_licence_line_is_changed_once(self):
        self.assertIn("AGPL-3.0-or-later", sync.relicense("// SPDX-License-Identifier: GPL-3.0-or-later\n"))
        with self.assertRaises(ValueError):
            sync.relicense("no header\n")

    def test_the_synced_files_are_present_and_headed_agpl(self):
        for _, dest in sync.FILES + [sync.VIEWER]:
            text = read(*dest.split("/"))
            self.assertIn("SPDX-License-Identifier: AGPL-3.0-or-later", text[:300], dest)
            self.assertNotIn("GPL-3.0-or-later\n", text.replace("AGPL-3.0-or-later", ""), dest)


class ShimTests(unittest.TestCase):
    """preview.js takes $, brand and auxText from the instrument's common.js; here shim.js defines them."""

    def test_every_global_the_viewer_takes_from_common_js_is_defined(self):
        shim = read("static", "shim.js")
        for name in ("$", "brand", "auxText"):
            self.assertTrue(re.search(r"^(const|function|async function) " + re.escape(name) + r"(?!\w)", shim, re.M), name)
        viewer = read("static", "preview.js")
        # nothing else of common.js is used: the other helpers it defines are not called by the viewer
        for other in ("fmtDuration", "utcText", "fmtBytes"):
            self.assertNotIn(other + "(", viewer, other)

    def test_the_shim_loads_before_the_viewer(self):
        shell = read("static", "shell.html")
        self.assertLess(shell.index("/shim.js"), shell.index("/preview.js"))


if __name__ == "__main__":
    unittest.main()
