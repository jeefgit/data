#!/usr/bin/env python3
"""Tesla 数据大盘 - HTTP 服务。

只使用 Python 标准库的 http.server，同时提供 /api/* 接口与 public/ 静态资源，
行为与原来的 Node 版本保持一致：20 秒 TTL 内存缓存、只读 API、GET only。
"""

import sys
import threading
import time
import os
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from socketserver import ThreadingMixIn
from urllib.parse import parse_qs, unquote, urlsplit

from src import api, config, db
from src.jsonutil import dumps

ROOT = Path(__file__).resolve().parent
PUBLIC_DIR = (ROOT / "public").resolve()

MIME = {
    ".html": "text/html; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".js": "application/javascript; charset=utf-8",
    ".json": "application/json; charset=utf-8",
    ".svg": "image/svg+xml",
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".gif": "image/gif",
    ".ico": "image/x-icon",
    ".woff2": "font/woff2",
    ".woff": "font/woff",
    ".map": "application/json; charset=utf-8",
}


class TtlCache:
    """简易 TTL 缓存，避免前端频繁刷新压垮数据库。"""

    def __init__(self) -> None:
        self._items = {}
        self._lock = threading.Lock()

    def get(self, key: str):
        now = time.monotonic()
        with self._lock:
            hit = self._items.get(key)
            if not hit:
                return None
            body, expires = hit
            if expires < now:
                del self._items[key]
                return None
            return body

    def set(self, key: str, body) -> None:
        ttl = config.app.cache_ttl
        if ttl <= 0:
            return
        now = time.monotonic()
        with self._lock:
            if len(self._items) > 200:
                self._items.clear()
            self._items[key] = (body, now + ttl)


CACHE = TtlCache()


class Handler(BaseHTTPRequestHandler):
    server_version = "TeslaDashboard/1.0"
    protocol_version = "HTTP/1.1"

    # 原有 Node 版本不打印访问日志，这里保持安静
    def log_message(self, format, *args):  # noqa: A002 - 保持标准库签名
        pass

    # -- 响应工具 ---------------------------------------------------------
    def _common_headers(self) -> None:
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")

    def _send_json(self, status: int, payload) -> None:
        body = dumps(payload).encode("utf-8")
        self.send_response(status)
        self._common_headers()
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _send_text(self, status: int, text: str, cache_control: str = "no-store") -> None:
        body = text.encode("utf-8")
        self.send_response(status)
        self._common_headers()
        self.send_header("Content-Type", "text/plain; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", cache_control)
        self.end_headers()
        self.wfile.write(body)

    # -- 请求入口 ---------------------------------------------------------
    def do_GET(self):  # noqa: N802 - 标准库要求的方法名
        try:
            self._handle_get()
        except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
            pass

    def do_HEAD(self):  # noqa: N802
        self._method_not_allowed()

    def do_POST(self):  # noqa: N802
        self._method_not_allowed()

    def do_PUT(self):  # noqa: N802
        self._method_not_allowed()

    def do_DELETE(self):  # noqa: N802
        self._method_not_allowed()

    def do_PATCH(self):  # noqa: N802
        self._method_not_allowed()

    def _method_not_allowed(self) -> None:
        try:
            self._send_json(405, {"error": "只支持 GET"})
        except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
            pass

    def _handle_get(self) -> None:
        parsed = urlsplit(self.path)
        pathname = unquote(parsed.path or "/")

        if pathname.startswith("/api/"):
            self._handle_api(pathname, parsed.query)
            return

        self._serve_static(pathname)

    # -- API --------------------------------------------------------------
    def _handle_api(self, pathname: str, query_string: str) -> None:
        cache_key = pathname + (("?" + query_string) if query_string else "")
        cached = CACHE.get(cache_key)
        if cached is not None:
            self._send_json(200, cached)
            return

        segments = [segment for segment in pathname.split("/") if segment]
        raw_query = parse_qs(query_string, keep_blank_values=True)
        query = {key: values[0] for key, values in raw_query.items() if values}

        try:
            data = api.handle_api(segments, query)
        except Exception as exc:  # noqa: BLE001 - API 错误统一返回 500
            print("[api] {}?{} -> {}".format(pathname, query_string, exc), file=sys.stderr, flush=True)
            self._send_json(500, {"error": str(exc)})
            return

        CACHE.set(cache_key, data)
        self._send_json(200, data)

    # -- 静态资源 ---------------------------------------------------------
    def _serve_static(self, pathname: str) -> None:
        relative = pathname
        if relative in ("", "/"):
            relative = "/index.html"

        try:
            file_path = (PUBLIC_DIR / relative.lstrip("/")).resolve()
        except (OSError, ValueError):
            self._send_text(404, "404 Not Found")
            return

        try:
            within_public = os.path.commonpath((str(PUBLIC_DIR), str(file_path))) == str(PUBLIC_DIR)
        except (OSError, ValueError):
            within_public = False
        if not within_public:
            self._send_text(403, "Forbidden")
            return

        try:
            stat = file_path.stat()
        except OSError:
            self._send_text(404, "404 Not Found")
            return

        if not file_path.is_file():
            self._send_text(404, "404 Not Found")
            return

        extension = file_path.suffix.lower()
        is_vendor = relative.startswith("/vendor/")

        try:
            handle = file_path.open("rb")
        except OSError:
            self._send_text(404, "404 Not Found")
            return

        with handle:
            self.send_response(200)
            self._common_headers()
            self.send_header("Content-Type", MIME.get(extension, "application/octet-stream"))
            self.send_header("Content-Length", str(stat.st_size))
            self.send_header(
                "Cache-Control", "public, max-age=86400" if is_vendor else "no-cache"
            )
            self.end_headers()
            while True:
                chunk = handle.read(64 * 1024)
                if not chunk:
                    break
                self.wfile.write(chunk)


class DashboardServer(ThreadingMixIn, HTTPServer):
    daemon_threads = True

    def handle_error(self, request, client_address) -> None:
        """客户端提前断开连接属于常见情况，不打印完整 traceback。"""
        exc = sys.exc_info()[1]
        if isinstance(exc, (ConnectionResetError, ConnectionAbortedError, BrokenPipeError)):
            return
        super().handle_error(request, client_address)


def _ping_and_report() -> None:
    try:
        result = db.ping()
        version = " ".join(str(result.get("version") or "").split(" ")[:2])
        print("  数据库连接正常: {}".format(version), flush=True)
    except Exception as exc:  # noqa: BLE001 - 启动阶段只提示，不阻断服务
        print("  [警告] 数据库连接失败: {}".format(exc), flush=True)


def main() -> int:
    try:
        server = DashboardServer((config.app.host, config.app.port), Handler)
    except OSError as exc:
        print("[错误] 无法监听 {}:{}: {}".format(config.app.host, config.app.port, exc))
        print("       请检查端口是否被占用，或在 .env 中修改 APP_PORT。")
        return 1

    print("Tesla 数据大盘已启动", flush=True)
    print("  地址: http://localhost:{}".format(config.app.port), flush=True)
    print("  数据库: {}".format(config.db.label), flush=True)
    print("  时区: {}  缓存: {}s".format(config.app.tz, config.app.cache_ttl), flush=True)

    threading.Thread(target=_ping_and_report, daemon=True).start()

    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\n正在退出...", flush=True)
    finally:
        server.server_close()
        db.close_pool()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
