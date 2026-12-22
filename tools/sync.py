#!/usr/bin/env python3
# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 Nimmo Smith Technologies Limited
"""Copy the shared viewer files from a CANARY checkout into src/canary_explorer/web/ (see SYNC.md).

    python tools/sync.py PATH_TO_CANARY_REPOSITORY

The differences from the source are the ones listed in SYNC.md: the SPDX licence line is AGPL-3.0-or-later, and viewer.html is the
region of static/preview.html between the viewer:begin and viewer:end comments without the elements marked data-instrument-only.
The source commit is printed for the table in SYNC.md; a source with uncommitted changes in the synced files is refused.
"""
import re
import subprocess
import sys
from html.parser import HTMLParser
from pathlib import Path

SRC = "src/canary/web"
HERE = Path(__file__).resolve().parent.parent / "src" / "canary_explorer" / "web"

# (path under src/canary/web/ in CANARY, path under src/canary_explorer/web/ here)
FILES = [
    ("reconstruct.py", "reconstruct.py"),
    ("png.py", "png.py"),
    ("static/preview.js", "static/preview.js"),
    ("static/preview.css", "static/preview.css"),
    ("static/style.css", "static/style.css"),
]
VIEWER = ("static/preview.html", "static/viewer.html")
VOID = {"area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta", "source", "track", "wbr"}
# Wording of the instrument's page that differs here: (source text, text here). Each must be found exactly once, so a change in CANARY is noticed.
REPLACEMENTS = [(
    "standardised processing is done with PyOPIA after download.",
    "standardised processing is done with PyOPIA, on the Process tab.",
)]
LICENCE_LINE = re.compile(r"(SPDX-License-Identifier: )GPL-3\.0-or-later")


def relicense(text):
    """The SPDX licence line changed to AGPL-3.0-or-later; exactly one such line is expected."""
    out, n = LICENCE_LINE.subn(r"\1AGPL-3.0-or-later", text)
    if n != 1:
        raise ValueError("expected one GPL-3.0-or-later SPDX line, found {}".format(n))
    return out


class _Spans(HTMLParser):
    """Character ranges of the elements that carry the data-instrument-only attribute."""

    def __init__(self, text):
        super().__init__(convert_charrefs=False)
        self.text, self.spans, self.depth, self.start = text, [], 0, None
        self.lines = [0]
        for line in text.splitlines(keepends=True):
            self.lines.append(self.lines[-1] + len(line))

    def _pos(self):
        line, col = self.getpos()
        return self.lines[line - 1] + col

    def handle_starttag(self, tag, attrs):
        if tag in VOID:
            return
        if self.start is None and any(k == "data-instrument-only" for k, _ in attrs):
            self.start, self.depth = self._pos(), 0
        if self.start is not None:
            self.depth += 1

    def handle_endtag(self, tag):
        if tag in VOID or self.start is None:
            return
        self.depth -= 1
        if self.depth == 0:
            end = self.text.index(">", self._pos()) + 1
            self.spans.append((self.start, end))
            self.start = None


def viewer_region(html):
    """The markup between viewer:begin and viewer:end, without the elements marked data-instrument-only."""
    m = re.search(r"<!-- viewer:begin\b.*?-->\n?(.*?)<!-- viewer:end -->", html, re.S)
    if not m:
        raise ValueError("the viewer:begin and viewer:end comments were not found")
    region = m.group(1)
    parser = _Spans(region)
    parser.feed(region)
    parser.close()
    if parser.start is not None:
        raise ValueError("an element marked data-instrument-only is not closed")
    for a, b in reversed(parser.spans):
        end = b
        while region[end:end + 1] in (" ", "\n") and region[a - 1:a] in (" ", "\n"):   # the blank space the element leaves
            end += 1
            if region[end - 1] == "\n":
                break
        region = region[:a] + region[end:]
    for old, new in REPLACEMENTS:
        if region.count(old) != 1:
            raise ValueError("the text to replace was not found once in the viewer region: " + old)
        region = region.replace(old, new)
    return region.rstrip() + "\n"


def sync(canary):
    canary = Path(canary)
    src = canary / SRC
    paths = [p for p, _ in FILES] + [VIEWER[0]]
    status = subprocess.run(["git", "-C", str(canary), "status", "--porcelain", "--"] + [SRC + "/" + p for p in paths],
                            capture_output=True, text=True, check=True).stdout
    if status.strip():
        raise SystemExit("tools/sync.py: the synced files in {} have uncommitted changes:\n{}".format(canary, status))
    commit = subprocess.run(["git", "-C", str(canary), "rev-parse", "--short=7", "HEAD"], capture_output=True, text=True,
                            check=True).stdout.strip()
    for name, dest in FILES:
        write(HERE / dest, relicense((src / name).read_text(encoding="utf-8")))
    html = (src / VIEWER[0]).read_text(encoding="utf-8")
    write(HERE / VIEWER[1], relicense_html(html))
    return commit


def relicense_html(html):
    """viewer.html: the region of the page, headed with the SPDX lines in AGPL-3.0-or-later."""
    return ("<!-- SPDX-License-Identifier: AGPL-3.0-or-later -->\n"
            "<!-- SPDX-FileCopyrightText: 2026 Nimmo Smith Technologies Limited -->\n" + viewer_region(html))


def write(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8", newline="\n")


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    if len(argv) != 1:
        print(__doc__, file=sys.stderr)
        return 2
    print("synced from CANARY commit", sync(argv[0]))
    return 0


if __name__ == "__main__":
    sys.exit(main())
