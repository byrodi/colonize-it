"""Pure-stdlib ThreadingHTTPServer serving the Colonize REST API, SSE stream, and UI assets."""

from __future__ import annotations

from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import queue
import sys
import threading
import time
from typing import Any
from urllib.parse import parse_qs, unquote, urlparse

from .engine import ColonizeEngine
from .models import ColonizeError, ColonizeNotFoundError, ColonizePermissionError, now_iso

UI_ROOT = Path(__file__).resolve().parent.parent.parent / "ui"
MIME_TYPES: dict[str, str] = {
    ".html": "text/html; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".js": "text/javascript; charset=utf-8",
    ".mjs": "text/javascript; charset=utf-8",
    ".json": "application/json; charset=utf-8",
    ".svg": "image/svg+xml",
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".webp": "image/webp",
    ".gif": "image/gif",
    ".ico": "image/x-icon",
    ".woff2": "font/woff2",
    ".txt": "text/plain; charset=utf-8",
}

FALLBACK_INDEX_HTML = """<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8" />
  <title>Colonize It!</title>
  <style>
    body { background: #0d1117; color: #e6edf3; font-family: system-ui, sans-serif; padding: 2rem; }
    code { background: #161b22; padding: 0.2rem 0.4rem; border-radius: 4px; }
  </style>
</head>
<body>
  <h1>Colonize It! Server Active</h1>
  <p>REST API available at <code>/api/state</code> and SSE stream at <code>/api/events</code>.</p>
</body>
</html>
"""


class ColonizeHTTPServer(ThreadingHTTPServer):
    """Multi-threaded HTTP + SSE server holding a single ColonizeEngine instance."""

    daemon_threads = True
    allow_reuse_address = True

    def __init__(
        self,
        server_address: tuple[str, int],
        engine: ColonizeEngine,
        ui_dir: Path | None = None,
        owns_engine: bool = False,
    ) -> None:
        super().__init__(server_address, ColonizeRequestHandler)
        self._engine = engine
        self._owns_engine = owns_engine
        self.ui_dir = (ui_dir or UI_ROOT).resolve()
        self.stop_event = threading.Event()

    def handle_error(self, request: Any, client_address: Any) -> None:
        exc = sys.exc_info()[1]
        if isinstance(exc, (BrokenPipeError, ConnectionResetError, ConnectionAbortedError)):
            return
        super().handle_error(request, client_address)

    def shutdown(self) -> None:
        self.stop_event.set()
        eng = self._engine
        eng.notify_state_change()
        super().shutdown()
        if self._owns_engine:
            eng.close(wait_dispatcher=False)


class ColonizeRequestHandler(BaseHTTPRequestHandler):
    """HTTP handler implementing /api/* endpoints, SSE streaming, and static UI serving."""

    protocol_version = "HTTP/1.1"

    @property
    def colonize_server(self) -> ColonizeHTTPServer:
        return self.server  # type: ignore[return-value]

    def log_message(self, format: str, *args: Any) -> None:
        # Quiet default stderr request logging so CLI/tests stay clean
        return

    def _send_cors_headers(self) -> None:
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Cross-Origin-Resource-Policy", "same-origin")
        self.send_header("Access-Control-Allow-Methods", "GET, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type, Accept, Authorization")

    def _send_json(self, status_code: int, payload: Any) -> None:
        raw = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status_code)
        self._send_cors_headers()
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def _send_bytes(self, status_code: int, content_type: str, data: bytes, cache_control: str = "no-cache") -> None:
        self.send_response(status_code)
        self._send_cors_headers()
        if content_type == "image/svg+xml":
            self.send_header("Content-Security-Policy", "sandbox")
        self.send_header("Content-Type", content_type)
        self.send_header("Cache-Control", cache_control)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def _handle_exception(self, exc: Exception) -> None:
        if isinstance(exc, ColonizeError):
            self._send_json(exc.status_code, {"ok": False, "error": str(exc)})
        elif isinstance(exc, PermissionError):
            self._send_json(HTTPStatus.FORBIDDEN, {"ok": False, "error": str(exc)})
        elif isinstance(exc, (ValueError, TypeError)):
            self._send_json(HTTPStatus.BAD_REQUEST, {"ok": False, "error": str(exc)})
        else:
            self._send_json(
                HTTPStatus.INTERNAL_SERVER_ERROR,
                {"ok": False, "error": f"{type(exc).__name__}: {exc}"},
            )

    def do_OPTIONS(self) -> None:
        self.send_response(HTTPStatus.NO_CONTENT)
        self._send_cors_headers()
        self.send_header("Content-Length", "0")
        self.end_headers()

    def do_GET(self) -> None:
        parsed = urlparse(self.path)
        route = parsed.path
        query = parse_qs(parsed.query)

        try:
            if route == "/api/state":
                self._handle_get_state()
                return

            if route == "/api/events":
                self._handle_sse_events()
                return

            if route.startswith("/api/members/") and route.endswith("/transcript"):
                middle = route[len("/api/members/") : -len("/transcript")].strip("/")
                member_name = unquote(middle)
                if not member_name or not member_name.replace("-", "").replace("_", "").isalnum():
                    raise ColonizeNotFoundError("Invalid member transcript path.")
                full_param = (query.get("full") or ["0"])[0]
                is_full = str(full_param).strip().lower() in ("1", "true", "yes")
                eng = self.colonize_server._engine
                entries = eng.get_transcript(member_name, full=is_full)
                self._send_json(
                    HTTPStatus.OK,
                    {"ok": True, "member": member_name, "full": is_full, "entries": entries},
                )
                return

            if route.startswith("/api/"):
                raise ColonizeNotFoundError(f"Unknown API endpoint: GET {route}")

            self._handle_static_ui(route)
        except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
            return
        except Exception as exc:
            self._handle_exception(exc)

    def do_POST(self):
        self.send_error(405)


    def _handle_get_state(self) -> None:
        eng = self.colonize_server._engine
        payload = {
            "status": eng.colonize("status"),
            "plan": eng.get_plan(),
            "posts": eng.read_comms(
                since=0,
                sector="*",
                viewer="general",
                advance_cursor=False,
            )["posts"],
            "models": eng.colonize("models", all=True)["models"],
        }
        payload["model_tiers"] = {tier: sum(m["available"] and m["tier"] == tier for m in payload["models"])
                                  for tier in ("low", "medium", "high")}
        self._send_json(HTTPStatus.OK, payload)

    def _handle_sse_events(self) -> None:
        self.send_response(HTTPStatus.OK)
        self._send_cors_headers()
        self.send_header("Content-Type", "text/event-stream; charset=utf-8")
        self.send_header("Cache-Control", "no-cache")
        self.send_header("Connection", "keep-alive")
        self.send_header("X-Accel-Buffering", "no")
        self.end_headers()

        srv = self.colonize_server
        eng = srv._engine
        q = eng.subscribe_events()
        last_ping = time.monotonic()

        try:
            initial_data = json.dumps({"seq": eng.store.head_seq(), "ts": now_iso()}, ensure_ascii=False)
            self.wfile.write(f"event: update\ndata: {initial_data}\n\n".encode("utf-8"))
            self.wfile.flush()

            while not srv.stop_event.is_set():
                try:
                    ev = q.get(timeout=0.2)
                    data_str = json.dumps({"seq": ev.get("seq", 0), "ts": ev.get("ts", now_iso())}, ensure_ascii=False)
                    self.wfile.write(f"event: update\ndata: {data_str}\n\n".encode("utf-8"))
                    self.wfile.flush()
                    last_ping = time.monotonic()
                except queue.Empty:
                    if (time.monotonic() - last_ping) >= 10.0:
                        self.wfile.write(b": ping\n\n")
                        self.wfile.flush()
                        last_ping = time.monotonic()
        except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError, OSError):
            return
        finally:
            eng.unsubscribe_events(q)

    def _handle_static_ui(self, route: str) -> None:
        ui_root = self.colonize_server.ui_dir
        rel = "index.html" if route in ("", "/", "/index.html") else route.lstrip("/")
        target = (ui_root / rel).resolve()

        if not target.is_relative_to(ui_root):
            raise ColonizePermissionError("Path traversal outside UI root is forbidden.")

        if target.is_file():
            mime = MIME_TYPES.get(target.suffix.lower(), "application/octet-stream")
            self._send_bytes(HTTPStatus.OK, mime, target.read_bytes())
            return

        if rel == "index.html":
            self._send_bytes(HTTPStatus.OK, "text/html; charset=utf-8", FALLBACK_INDEX_HTML.encode("utf-8"))
            return

        raise ColonizeNotFoundError(f"Static UI file not found: {route}")


def create_server(
    engine: ColonizeEngine,
    host: str = "127.0.0.1",
    port: int = 8765,
    ui_dir: Path | None = None,
    owns_engine: bool = False,
) -> ColonizeHTTPServer:
    """Create a bound ColonizeHTTPServer ready for serve_forever()."""
    srv = ColonizeHTTPServer((host, int(port)), engine=engine, ui_dir=ui_dir, owns_engine=owns_engine)
    actual_port = int(srv.server_address[1])
    engine.port = actual_port
    return srv


def run_server(
    workspace_dir: str | Path,
    host: str = "127.0.0.1",
    port: int = 8765,
    auto_dispatch: bool = True,
    stall_interval: float = 0.0,
    state_dir: str | Path | None = None,
    codex_full_access_for: tuple[str, ...] = (),
) -> None:
    """Run the Colonize HTTP + SSE dashboard server until interrupted."""
    engine = ColonizeEngine(
        workspace_dir=workspace_dir,
        state_dir=state_dir,
        port=port,
        auto_dispatch=auto_dispatch,
        codex_full_access_for=codex_full_access_for,
    )
    if stall_interval and stall_interval > 0:
        engine.start_stall_radar(interval_sec=stall_interval)
    server = create_server(engine=engine, host=host, port=port, owns_engine=True)
    if auto_dispatch:
        engine.dispatcher.scan_and_dispatch_all()
    bound_host, bound_port = server.server_address[0], server.server_address[1]
    print(f"Colonize It! UI & API listening on http://{bound_host}:{bound_port} (workspace: {engine.workspace_dir})", flush=True)
    try:
        server.serve_forever(poll_interval=0.2)
    except KeyboardInterrupt:
        pass
    finally:
        server.shutdown()
        server.server_close()
