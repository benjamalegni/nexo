"""Loopback-only host controls, on a separate port from the MCP server."""
import json
import secrets
import sqlite3
import sys
import threading
import webbrowser
from contextlib import closing
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from . import app
from .tunnel import quick_tunnel, check_route


class Workspace:
    def __init__(self, server):
        self.local_url = f"http://127.0.0.1:{server.server_port}"
        self.base = self.local_url
        self.status = "Local session"
        self.lock = threading.Lock()
        self.stop = threading.Event()
        self.worker = None

    def share(self):
        with self.lock:
            if self.worker and self.worker.is_alive():
                return
            self.status = "Connecting…"
            self.worker = threading.Thread(target=self._share, daemon=True)
            self.worker.start()

    def _share(self):
        try:
            with quick_tunnel(int(self.local_url.rsplit(":", 1)[1])) as address:
                while not self.stop.is_set():
                    status = check_route(address, app.INSTANCE)
                    with self.lock:
                        self.status = status
                        self.base = address if status == "Public route verified" else self.local_url
                    if self.stop.wait(15):
                        break
        except (OSError, ValueError) as error:
            with self.lock:
                self.base = self.local_url
                self.status = "Install cloudflared to share online." if isinstance(error, FileNotFoundError) else str(error)

    def state(self):
        with closing(app.connect()) as db:
            tasks = app.run(db, "", "context", {"project": "team"}, monitor_read=True)["tasks"]
            events = app.logs.search(db, "team", "*")["events"][:10]
        with self.lock:
            return {"logs": events, "tasks": tasks, "status": self.status, "remote": self.base != self.local_url}


class Control(BaseHTTPRequestHandler):
    def log_request(self, *args):
        pass

    def send(self, status, data, kind="application/json"):
        body = data if isinstance(data, bytes) else json.dumps(data).encode()
        self.send_response(status)
        self.send_header("Content-Type", kind)
        self.send_header("Cache-Control", "no-store")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        if self.path != "/" or self.headers.get("Host") != self.server.address:
            return self.send(404, {})
        self.send(200, Path(__file__).with_name("desktop.html").read_bytes(), "text/html; charset=utf-8")

    def do_POST(self):
        if self.headers.get("Host") != self.server.address or self.headers.get("Authorization") != "Bearer " + self.server.key:
            return self.send(403, {})
        ws = self.server.workspace
        try:
            if self.path == "/state":
                return self.send(200, ws.state())
            if self.path == "/share":
                ws.share()
                return self.send(202, {})
            if self.path == "/invite":
                size = int(self.headers.get("Content-Length", 0))
                if not 0 < size < 1024:
                    raise ValueError("Enter a name of up to 80 characters.")
                name = json.loads(self.rfile.read(size))["name"]
                if not isinstance(name, str) or not 0 < len(name.strip()) <= 80:
                    raise ValueError("Enter a name of up to 80 characters.")
                with ws.lock:
                    url = app.new_link("team", name, ws.base)
                return self.send(201, {"url": url})
            if self.path == "/quit":
                self.send(200, {})
                threading.Thread(target=self.server.shutdown, daemon=True).start()
                return
        except (ValueError, KeyError, TypeError, sqlite3.Error) as error:
            return self.send(400, {"error": str(error)})
        self.send(404, {})


def main():
    app.init()
    with ThreadingHTTPServer(("127.0.0.1", 0), app.Handler) as mcp, ThreadingHTTPServer(("127.0.0.1", 0), Control) as ui:
        ui.key = secrets.token_urlsafe(32)
        ui.address = f"127.0.0.1:{ui.server_port}"
        ui.workspace = Workspace(mcp)
        threading.Thread(target=mcp.serve_forever, daemon=True).start()
        url = f"http://{ui.address}/#{ui.key}"
        try:
            if "--smoke-test" in sys.argv:
                from urllib.request import urlopen
                with urlopen(ui.workspace.local_url + "/health") as response:
                    assert json.load(response)["instance"] == app.INSTANCE
                assert Path(__file__).with_name("desktop.html").is_file()
                return
            if sys.stdout:
                print("Open Nexo:", url, flush=True)
            webbrowser.open(url)
            ui.serve_forever()
        finally:
            ui.workspace.stop.set()
            if ui.workspace.worker:
                ui.workspace.worker.join(timeout=52)
            mcp.shutdown()
