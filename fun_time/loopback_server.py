# Chrome refuses to update a userscript from a file:// path, so it asks this server.
from __future__ import annotations

import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from app_support import ports
from app_support.site_pages import FILL_SCRIPT
from shared_ui.pages import with_family_look

LOOPBACK_PORT = ports.USERSCRIPT_HTTP
USERSCRIPT_NAME = FILL_SCRIPT.name
EXAMPLE_USERSCRIPT_NAME = "regen_autofill.example.user.js"

WHAT_TAMPERMONKEY_EXPECTS_AT_A_USER_JS_URL = "text/javascript; charset=utf-8"


def userscript_path() -> Path:
    static = Path(__file__).resolve().parent / "static"
    real = static / USERSCRIPT_NAME
    return real if real.exists() else static / EXAMPLE_USERSCRIPT_NAME


def _make_handler(script_path: Path):
    request_path = "/" + USERSCRIPT_NAME

    class _Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            if self.path.partition("?")[0] != request_path:
                self.send_error(404)
                return
            try:
                body = with_family_look(script_path.read_text(encoding="utf-8")).encode("utf-8")
            except OSError:
                self.send_error(404)
                return
            self._respond(body, WHAT_TAMPERMONKEY_EXPECTS_AT_A_USER_JS_URL)

        def _respond(self, body: bytes, content_type: str) -> None:
            self.send_response(200)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *args):
            pass

    return _Handler


class _LoopbackServer(ThreadingHTTPServer):
    def handle_error(self, request, client_address) -> None:
        if not isinstance(sys.exception(), ConnectionError):
            super().handle_error(request, client_address)


def make_server(port: int = LOOPBACK_PORT, script_path: Path | None = None) -> ThreadingHTTPServer:
    return _LoopbackServer(("127.0.0.1", port), _make_handler(script_path or userscript_path()))


def serve_loopback(port: int = LOOPBACK_PORT) -> ThreadingHTTPServer:
    server = make_server(port)
    threading.Thread(target=server.serve_forever, daemon=True, name="loopback-server").start()
    return server
