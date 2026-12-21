# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 Nimmo Smith Technologies Limited
"""The `canary-explorer <folder>` command: serve the viewer for a folder of runs (or one run, or a zip file of runs) on 127.0.0.1 and open it in the browser."""
import argparse
import os
import sys
import webbrowser

from . import __version__


def main(argv=None):
    ap = argparse.ArgumentParser(prog="canary-explorer", description="Explore holographic data from the CANARY instrument.")
    ap.add_argument("folder", nargs="?", help="a folder of recorded runs (zip files of runs in it are read too), one run, or one zip file of runs (when left out, the page asks for one)")
    ap.add_argument("--port", type=int, default=0, help="port on 127.0.0.1 (default: any free port)")
    ap.add_argument("--process-dir", help="the pyopia-web build for the Process tab (default: the process folder beside the program)")
    ap.add_argument("--no-browser", action="store_true", help="do not open the browser")
    ap.add_argument("--version", action="version", version="canary-explorer " + __version__)
    args = ap.parse_args(argv)
    from .web.server import make_server
    from .web.service import Service
    service = Service()
    if args.folder is not None:
        if not os.path.exists(args.folder):
            print("canary-explorer: {} is not a folder or a zip file".format(args.folder), file=sys.stderr)
            return 2
        try:
            service.set_folder(os.path.abspath(args.folder))
        except (ValueError, OSError) as exc:
            print("canary-explorer: {}".format(exc), file=sys.stderr)
            return 2
    server = make_server(service, args.port, *([args.process_dir] if args.process_dir else []))
    url = "http://127.0.0.1:{}/".format(server.server_address[1])
    print("canary-explorer: {} at {} (Ctrl-C to stop)".format(args.folder or "no folder yet", url))
    if not args.no_browser:
        webbrowser.open(url)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
