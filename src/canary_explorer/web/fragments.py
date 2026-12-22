# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 Nimmo Smith Technologies Limited
"""The pieces of text that the desktop page and the web edition's page share (static/logo.html, static/notice.html, static/sampledata.html, static/tabs.html, static/process.html), inserted into each."""
import re
from pathlib import Path

STATIC = Path(__file__).resolve().parent / "static"
MARKERS = (("logo.html", r"<!-- logo:[^>]*-->"), ("notice.html", r"<!-- notice:[^>]*-->"), ("sampledata.html", r"<!-- sampledata:[^>]*-->"),
           ("tabs.html", r"<!-- tabs:[^>]*-->"), ("process.html", r"<!-- process:[^>]*-->"))


def fill(html, version, folder=STATIC):
    """`html` with each shared fragment put where its marker comment is, and `version` where the text has __BUILD__."""
    for name, pattern in MARKERS:
        text = re.sub(r"<!--.*?-->\n", "", (Path(folder) / name).read_text(encoding="utf-8"), flags=re.S).strip()
        html = re.sub(pattern, lambda m: text, html)
    return html.replace("__BUILD__", version)
