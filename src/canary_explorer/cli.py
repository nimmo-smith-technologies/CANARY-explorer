# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 Nimmo Smith Technologies Limited
"""The `canary-explorer <folder>` command. The viewer is not built yet: the command checks its argument and says so."""
import argparse
import os
import sys

from . import __version__


def main(argv=None):
    ap = argparse.ArgumentParser(prog="canary-explorer", description="Explore holographic data from the CANARY instrument.")
    ap.add_argument("folder", help="a folder of recorded runs, or one run")
    ap.add_argument("--version", action="version", version="canary-explorer " + __version__)
    args = ap.parse_args(argv)
    if not os.path.isdir(args.folder):
        print("canary-explorer: {} is not a folder".format(args.folder), file=sys.stderr)
        return 2
    print("canary-explorer: the viewer is not built yet", file=sys.stderr)
    return 1


if __name__ == "__main__":
    sys.exit(main())
