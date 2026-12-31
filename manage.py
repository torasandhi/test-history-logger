"""Local editor for the test archive. Serve only the dashboard and its two exports."""

import json
import sqlite3
import time
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from history import HERE, save


class Dashboard(BaseHTTPRequestHandler):
    timeout = 10

    def reply(self, status, content, mime="text/plain"):
        self.send_response(status)
        self.send_header("Content-Type", mime + "; charset=utf-8")
        self.send_header("Content-Length", str(len(content)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()
        self.wfile.write(content)

    def allowed(self):
        return self.headers.get("Host") == self.server.address

    def do_GET(self):
        if not self.allowed():
            return self.reply(403, b"Use the local dashboard address.")
        files = {
            "/": ("Open Report.html", "text/html"),
            "/Summary.csv": ("Summary.csv", "text/csv"),
            "/History.json": ("History.json", "application/json"),
        }
        if self.path not in files:
            return self.reply(404, b"Unknown report.")
        file, mime = files[self.path]
        content = (self.server.directory / file).read_bytes()
        if self.path == "/":
            content = content.replace(b'data-editor="off"', b'data-editor="on"', 1)
        self.reply(200, content, mime)

    def do_POST(self):
        if (
            not self.allowed()
            or self.headers.get("Origin") != "http://" + self.server.address
            or self.path not in ("/groups", "/delete")
            or self.headers.get_content_type() != "application/json"
        ):
            return self.reply(403, b"Use the local dashboard to edit history.")
        try:
            size = int(self.headers.get("Content-Length", "0"))
            if not 0 < size <= 4_000_000:
                return self.reply(400, b"Invalid selection size.")
            body = json.loads(self.rfile.read(size))
            if (
                not isinstance(body, dict)
                or not isinstance(body.get("runs"), dict)
                or not body["runs"]
            ):
                return self.reply(400, b"Select at least one run.")
            if self.path == "/delete":
                data = save(self.server.directory, [], deletions=body["runs"])
                return self.reply(
                    200,
                    json.dumps(data, ensure_ascii=False, separators=(",", ":")).encode(),
                    "application/json",
                )
            if not isinstance(body.get("name"), str):
                return self.reply(400, b"Invalid group name.")
            changes = [(key, old, body["name"]) for key, old in body["runs"].items()]
            save(self.server.directory, [], changes=changes)
        except (ValueError, OverflowError) as error:
            return self.reply(400, str(error).encode())
        except (OSError, sqlite3.Error):
            return self.reply(
                500,
                b"Check that the reports are writable. Close any open CSV and refresh the dashboard before retrying.",
            )
        self.reply(200, b"Saved")


def editor(directory):
    server = ThreadingHTTPServer(("127.0.0.1", 0), Dashboard)
    server.daemon_threads = False
    server.directory = directory
    server.address = "127.0.0.1:" + str(server.server_port)
    return server


def main():
    import argparse
    from pathlib import Path

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=HERE / "Reports")
    parser.add_argument("--no-browser", action="store_true")
    args = parser.parse_args()
    directory = args.out
    save(directory, [])
    with editor(directory) as server:
        url = "http://" + server.address + "/"
        print("Test history", url, flush=True)
        print("Keep this window open while editing. Close it when done. Idle timeout is two hours.")
        if not args.no_browser:
            webbrowser.open(url)
        server.timeout = 7200
        while True:
            start = time.monotonic()
            server.handle_request()
            if time.monotonic() - start >= server.timeout:
                break


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        pass
