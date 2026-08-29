from __future__ import annotations

import json
import logging
import time
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit

from .config import ConfigError, ConfigStore
from .monitor import MonitorEngine


LOGGER = logging.getLogger(__name__)
STATIC_DIRECTORY = Path(__file__).parent / "static"


class DashboardServer(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True

    def __init__(
        self,
        address: tuple[str, int],
        handler: type[BaseHTTPRequestHandler],
        monitor: MonitorEngine,
        config_store: ConfigStore,
    ) -> None:
        super().__init__(address, handler)
        self.monitor = monitor
        self.config_store = config_store


class DashboardHandler(BaseHTTPRequestHandler):
    server: DashboardServer
    protocol_version = "HTTP/1.1"

    def log_message(self, format_string: str, *args: object) -> None:
        LOGGER.debug("%s - %s", self.client_address[0], format_string % args)

    def _headers(self, content_type: str, length: int | None = None, cache: bool = False) -> None:
        self.send_header("Content-Type", content_type)
        if length is not None:
            self.send_header("Content-Length", str(length))
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Cache-Control", "public, max-age=3600" if cache else "no-store")

    def _json(self, status: int, payload: object) -> None:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self._headers("application/json; charset=utf-8", len(body))
        self.end_headers()
        self.wfile.write(body)

    def _static(self, filename: str, content_type: str) -> None:
        try:
            body = (STATIC_DIRECTORY / filename).read_bytes()
        except OSError:
            self.send_error(HTTPStatus.NOT_FOUND)
            return
        self.send_response(HTTPStatus.OK)
        self._headers(content_type, len(body), cache=True)
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self) -> None:  # noqa: N802
        path = urlsplit(self.path).path
        if path == "/":
            self._static("index.html", "text/html; charset=utf-8")
        elif path == "/app.js":
            self._static("app.js", "text/javascript; charset=utf-8")
        elif path == "/styles.css":
            self._static("styles.css", "text/css; charset=utf-8")
        elif path == "/favicon.ico":
            self.send_response(HTTPStatus.NO_CONTENT)
            self._headers("image/x-icon", 0, cache=True)
            self.end_headers()
        elif path == "/api/status":
            self._json(HTTPStatus.OK, self.server.monitor.snapshot())
        elif path == "/api/config":
            config, _ = self.server.config_store.snapshot()
            self._json(HTTPStatus.OK, config.to_dict())
        elif path == "/api/events":
            self._events()
        elif path == "/health":
            snapshot = self.server.monitor.snapshot()
            self._json(
                HTTPStatus.OK,
                {"status": "ok", "monitor_error": snapshot.get("last_error")},
            )
        else:
            self._json(HTTPStatus.NOT_FOUND, {"error": "接口或页面不存在"})

    def _events(self) -> None:
        self.send_response(HTTPStatus.OK)
        self._headers("text/event-stream; charset=utf-8")
        self.send_header("Connection", "keep-alive")
        self.send_header("X-Accel-Buffering", "no")
        self.end_headers()
        try:
            while True:
                payload = json.dumps(self.server.monitor.snapshot(), ensure_ascii=False)
                self.wfile.write(f"data: {payload}\n\n".encode("utf-8"))
                self.wfile.flush()
                time.sleep(1)
        except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError, OSError):
            return

    def do_PUT(self) -> None:  # noqa: N802
        if urlsplit(self.path).path != "/api/config":
            self._json(HTTPStatus.NOT_FOUND, {"error": "接口不存在"})
            return
        try:
            content_length = int(self.headers.get("Content-Length", "0"))
        except ValueError:
            self._json(HTTPStatus.BAD_REQUEST, {"error": "Content-Length 不正确"})
            return
        if content_length <= 0 or content_length > 65536:
            self._json(HTTPStatus.BAD_REQUEST, {"error": "设置内容为空或过大"})
            return
        try:
            values = json.loads(self.rfile.read(content_length).decode("utf-8"))
            config = self.server.config_store.update(values)
        except (UnicodeDecodeError, json.JSONDecodeError):
            self._json(HTTPStatus.BAD_REQUEST, {"error": "JSON 格式不正确"})
            return
        except (ConfigError, OSError) as exc:
            self._json(HTTPStatus.BAD_REQUEST, {"error": str(exc)})
            return
        self.server.monitor.wake()
        self._json(HTTPStatus.OK, {"ok": True, "config": config.to_dict()})

    def do_POST(self) -> None:  # noqa: N802
        self._json(HTTPStatus.METHOD_NOT_ALLOWED, {"error": "不支持此请求方法"})
