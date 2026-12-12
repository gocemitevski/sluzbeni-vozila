#!/usr/bin/env python3
"""Serve the static app locally the way GitHub Pages serves it.

- ``/vehicles`` resolves to ``vehicles.html`` (HTTP 200, no redirect),
- other extensionless app routes fall back to ``index.html`` for SPA routing,
- assets and unknown file paths keep their normal behaviour.

Usage: ``python3 serve.py [port]`` (default 8000).
"""

from __future__ import annotations

import os
import sys
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parent


class Handler(SimpleHTTPRequestHandler):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, directory=str(ROOT), **kwargs)

    @staticmethod
    def safe_is_file(path: Path) -> bool:
        try:
            return path.is_file()
        except OSError:
            return False

    def translate(self) -> None:
        """Map GitHub Pages-style request paths onto files on disk."""
        path = urlsplit(self.path).path
        candidate = ROOT / path.lstrip("/")

        if path == "/" or self.safe_is_file(candidate):
            return

        # Directories such as ``institution/`` hold generated pages but have no
        # index.html; never expose a directory listing. Treat extensionless
        # paths as client routes and let index.html handle them.
        html_file = ROOT / (path.lstrip("/") + ".html")
        if self.safe_is_file(html_file):
            self.path = "/" + html_file.relative_to(ROOT).as_posix()
        elif not os.path.splitext(path)[1]:
            self.path = "/index.html"

    def do_GET(self):
        self.translate()
        super().do_GET()

    def do_HEAD(self):
        self.translate()
        super().do_HEAD()


def main() -> None:
    port = int(sys.argv[1]) if len(sys.argv) > 1 else 8000
    server = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    print(f"Serving http://127.0.0.1:{port}/ (GitHub Pages-style routing)")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
