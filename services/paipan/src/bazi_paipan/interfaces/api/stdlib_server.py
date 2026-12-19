"""零依赖 HTTP 服务器（基于标准库 `http.server`）。

用途：
    - 开箱即用：不需要安装 FastAPI / uvicorn 即可对外提供 REST 服务
    - 便于嵌入式场景：单文件即可跑在容器、边缘节点、内网机器上

生产环境如需更高并发与 OpenAPI 文档，请使用 `fastapi_app`。
两者共用同一个 `Router`，接口行为完全一致。
"""

from __future__ import annotations

import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any
from urllib.parse import parse_qs, urlparse

from .router import Response, Router, build_router

__all__ = ["serve", "create_server"]

_MAX_BODY_BYTES = 1 << 20  # 1 MiB，防止超大请求体


def _restore_utf8(value: str) -> str:
    """把 iso-8859-1 解码出的请求行还原为 UTF-8 文本。

    `BaseHTTPRequestHandler` 按 iso-8859-1 解析请求行，直接使用 `self.path`
    会把「/v1/cities?q=杭」里的原始 UTF-8 字节变成乱码（「æ...」），
    使中文查询参数失效。浏览器发出的查询参数是百分号编码（纯 ASCII），
    经 latin-1 往返无损，因此两种写法都能被正确处理。

    非 UTF-8 字节序列保持原样，交由后续逻辑按 404 处理。
    """
    try:
        return value.encode("latin-1").decode("utf-8")
    except (UnicodeDecodeError, UnicodeEncodeError):
        return value


class _Handler(BaseHTTPRequestHandler):
    router: Router = None  # type: ignore[assignment]
    server_version = "bazi-paipan"

    # ------------------------------------------------------------ 请求处理 --
    def do_GET(self) -> None:  # noqa: N802 - BaseHTTPRequestHandler 约定
        self._dispatch("GET")

    def do_POST(self) -> None:  # noqa: N802
        self._dispatch("POST")

    def do_OPTIONS(self) -> None:  # noqa: N802
        self.send_response(204)
        self._cors_headers()
        self.end_headers()

    def _dispatch(self, method: str) -> None:
        parsed = urlparse(_restore_utf8(self.path))
        query = parse_qs(parsed.query)
        body: dict[str, Any] = {}
        if method == "POST":
            try:
                body = self._read_json()
            except ValueError as exc:
                self._respond(
                    Response(400, {"error": {"code": "INVALID_JSON", "message": str(exc)}})
                )
                return

        response = self.router.handle(method, parsed.path, query, body)
        self._respond(response)

    def _read_json(self) -> dict[str, Any]:
        length = int(self.headers.get("content-length") or 0)
        if length <= 0:
            return {}
        if length > _MAX_BODY_BYTES:
            raise ValueError("请求体过大")
        raw = self.rfile.read(length)
        if not raw:
            return {}
        text = raw.decode("utf-8", errors="replace")
        try:
            data = json.loads(text)
        except json.JSONDecodeError as exc:
            raise ValueError(f"JSON 解析失败: {exc}") from exc
        if not isinstance(data, dict):
            raise ValueError("请求体必须是 JSON 对象")
        return data

    def _respond(self, response: Response) -> None:
        payload = json.dumps(response.body, ensure_ascii=False, default=str).encode("utf-8")
        self.send_response(response.status)
        for key, value in response.headers.items():
            self.send_header(key, value)
        self.send_header("content-length", str(len(payload)))
        self._cors_headers()
        self.end_headers()
        self.wfile.write(payload)

    def _cors_headers(self) -> None:
        self.send_header("access-control-allow-origin", "*")
        self.send_header("access-control-allow-methods", "GET, POST, OPTIONS")
        self.send_header("access-control-allow-headers", "content-type")

    def log_message(self, fmt: str, *args: Any) -> None:  # noqa: A003
        # 默认实现会把日志打到 stderr，这里保持简洁格式
        print(f"[bazi-paipan] {self.address_string()} {fmt % args}")


def create_server(host: str, port: int, router: Router | None = None) -> ThreadingHTTPServer:
    """创建 HTTP 服务器（不阻塞）。"""
    handler_cls = type("_BoundHandler", (_Handler,), {"router": router or build_router()})
    return ThreadingHTTPServer((host, port), handler_cls)


def serve(host: str = "127.0.0.1", port: int = 8000, router: Router | None = None) -> None:
    """启动服务器并阻塞当前线程。"""
    server = create_server(host, port, router)
    print(f"bazi-paipan 已启动: http://{host}:{port}")
    print("按 Ctrl+C 停止")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\n正在关闭……")
    finally:
        server.shutdown()
        server.server_close()


def serve_in_thread(host: str = "127.0.0.1", port: int = 0) -> tuple[ThreadingHTTPServer, str]:
    """在后台线程启动服务，返回 (server, base_url)。主要供测试与预览使用。"""
    server = create_server(host, port)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    return server, f"http://{host}:{server.server_address[1]}"
