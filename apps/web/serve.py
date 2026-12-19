#!/usr/bin/env python3
"""bazi-web 一体化服务：同一端口同时提供 REST API 与前端静态资源。

设计要点
--------
后端 `bazi_paipan.interfaces.api.router` 是一个**框架无关的路由内核**
（`handle(method, path, query, body) -> Response`），FastAPI 适配器与
标准库 HTTP 服务器都只是给它套壳。本文件复用同一个内核，额外挂上
前端产物的静态托管，于是「一个端口跑完整个应用」：

    GET  /                -> dist/index.html（前端）
    GET  /assets/*.js     -> 前端静态资源
    GET  /health          -> API 健康检查
    POST /v1/charts       -> API 排盘

前端统一以 `/api` 为前缀发起请求（与开发期 Vite 代理保持一致），
本服务在转发给路由内核前会把该前缀剥掉，因此开发与生产的前端代码
**完全一致**，不需要任何环境判断。

后端从哪来
----------
本目录**不含**后端源码。排盘引擎的唯一源是同级目录 `services/paipan`，由根目录的
`bootstrap.sh` 以可编辑模式装进根级虚拟环境（`../.venv`），于是 `import bazi_paipan`
读到的就是 `services/paipan/src` 里的同一份文件——没有副本，也就不会有漂移。

因此请用根级虚拟环境启动：

    ../.venv/bin/python serve.py            # 默认 127.0.0.1:8000
    ../.venv/bin/python serve.py --port 9000
    ../.venv/bin/python serve.py --no-static   # 只提供 API

或直接 `./start.sh` / `./dev.sh`（脚本会自动初始化该环境）。
"""

from __future__ import annotations

import argparse
import json
import mimetypes
import os
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any
from urllib.parse import parse_qs, unquote, urlparse

ROOT = os.path.dirname(os.path.abspath(__file__))
WORKSPACE = os.path.dirname(os.path.dirname(ROOT))
DEFAULT_STATIC_DIR = os.path.join(ROOT, "dist")

# 后端不在本目录内：唯一源是仓库的 services/paipan，通过根级虚拟环境里的可编辑安装
# 成为 `bazi_paipan` 包（同机同文件，改后端代码无需重装、无需拷贝、无需 sys.path 操作）。
try:
    from bazi_paipan import __version__
    from bazi_paipan.interfaces.api.router import Response, build_router
except ModuleNotFoundError as exc:
    if (exc.name or "").split(".")[0] != "bazi_paipan":
        raise
    raise SystemExit(
        "未找到 bazi_paipan 包。bazi-web 不再内嵌后端源码，后端唯一源是仓库的 services/paipan。\n"
        "请先初始化共享环境（只需执行一次）：\n"
        f"    bash {os.path.join(WORKSPACE, 'bootstrap.sh')}\n"
        "或用根级虚拟环境解释器启动：\n"
        f"    {os.path.join(WORKSPACE, '.venv', 'bin', 'python')} serve.py"
    ) from exc

# 前端调用的统一前缀，与 web/vite.config.ts 的代理规则保持一致
API_PREFIX = "/api"
MAX_BODY_BYTES = 1 << 20  # 1 MiB


def _restore_utf8(value: str) -> str:
    """把 iso-8859-1 解码出的请求行还原为 UTF-8 文本。

    非 UTF-8 字节序列（例如非法路径）保持原样，交由后续逻辑返回 404。
    """
    try:
        return value.encode("latin-1").decode("utf-8")
    except (UnicodeDecodeError, UnicodeEncodeError):
        return value


class BaziWebHandler(BaseHTTPRequestHandler):
    """API 路由 + 静态资源托管的统一请求处理器。"""

    router: Any = None
    static_dir: str | None = None
    server_version = "bazi-web"

    # ------------------------------------------------------------ 请求入口 --
    def do_GET(self) -> None:  # noqa: N802 - BaseHTTPRequestHandler 约定
        self._dispatch("GET")

    def do_POST(self) -> None:  # noqa: N802
        self._dispatch("POST")

    def do_OPTIONS(self) -> None:  # noqa: N802
        self.send_response(204)
        self._cors_headers()
        self.send_header("content-length", "0")
        self.end_headers()

    # -------------------------------------------------------------- 分发 --
    def _dispatch(self, method: str) -> None:
        # BaseHTTPRequestHandler 按 iso-8859-1 解析请求行，直接使用 self.path
        # 会把「/v1/cities?q=杭」里的原始 UTF-8 字节变成乱码（「æå」），
        # 导致中文查询参数失效。这里还原成 UTF-8；百分号编码的请求（浏览器
        # 的默认行为）经过 latin-1 往返是无损的，因此两种写法都能正确处理。
        parsed = urlparse(_restore_utf8(self.path))
        path = parsed.path

        is_api, api_path = self._resolve_api_path(method, path)
        if is_api:
            body: dict[str, Any] = {}
            if method == "POST":
                try:
                    body = self._read_json()
                except ValueError as exc:
                    self._respond_json(
                        400, {"error": {"code": "INVALID_JSON", "message": str(exc)}}
                    )
                    return
            response = self.router.handle(method, api_path, parse_qs(parsed.query), body)
            self._respond(response)
            return

        if method != "GET":
            self._respond_json(
                405, {"error": {"code": "METHOD_NOT_ALLOWED", "message": f"{method} 不支持该路径"}}
            )
            return

        self._serve_static(path)

    def _resolve_api_path(self, method: str, path: str) -> tuple[bool, str]:
        """判定请求该走 API 还是静态资源，并给出路由内核使用的路径。

        需要同时兼容两种来路，这是本服务唯一容易踩坑的地方：

        1. **生产**：浏览器直接访问本服务，前端以 `/api/v1/charts` 调用，
           这里需要把 `/api` 前缀剥掉再交给路由内核。
        2. **开发**：浏览器访问 Vite（5173），Vite 按配置**先把 `/api` 剥掉**
           再转发过来，于是本服务收到的是裸路径 `/v1/charts`。

        因此除了 `/api` 前缀，还要把与路由表精确匹配的裸路径也视为 API 请求。
        根路径 `/` 例外：它要留给前端页面，API 首页请走 `/api/`。
        """
        if path == API_PREFIX or path.startswith(API_PREFIX + "/"):
            return True, path[len(API_PREFIX):] or "/"

        normalized = path.rstrip("/") or "/"
        if normalized != "/" and (method.upper(), normalized) in self.router.routes:
            return True, normalized

        return False, path

    def _read_json(self) -> dict[str, Any]:
        length = int(self.headers.get("content-length") or 0)
        if length <= 0:
            return {}
        if length > MAX_BODY_BYTES:
            raise ValueError("请求体过大")
        raw = self.rfile.read(length)
        if not raw:
            return {}
        try:
            data = json.loads(raw.decode("utf-8", errors="replace"))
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

    def _respond_json(self, status: int, body: dict[str, Any]) -> None:
        self._respond(Response(status, body))

    def _cors_headers(self) -> None:
        self.send_header("access-control-allow-origin", "*")
        self.send_header("access-control-allow-methods", "GET, POST, OPTIONS")
        self.send_header("access-control-allow-headers", "content-type")

    # -------------------------------------------------------------- 静态资源 --
    def _serve_static(self, path: str) -> None:
        static_dir = self.static_dir
        if not static_dir:
            self._respond_json(
                404,
                {
                    "error": {
                        "code": "STATIC_DISABLED",
                        "message": "当前以 --no-static 启动，仅提供 API。",
                    }
                },
            )
            return

        if not os.path.isdir(static_dir):
            self._respond_json(
                503,
                {
                    "error": {
                        "code": "STATIC_MISSING",
                        "message": (
                            f"未找到前端构建产物：{static_dir}。"
                            "请先在 web/ 目录执行 npm install && npm run build，"
                            "或改用开发模式（web: npm run dev）。"
                        ),
                    }
                },
            )
            return

        root = os.path.abspath(static_dir)
        relative = unquote(path).lstrip("/")
        candidate = os.path.normpath(os.path.join(root, relative))

        # 目录穿越防护：规范化后必须仍位于静态目录内
        if candidate != root and not candidate.startswith(root + os.sep):
            self._respond_json(403, {"error": {"code": "FORBIDDEN", "message": "路径非法"}})
            return

        # 前端使用 HashRouter，路由都在 #/ 之后，因此未命中的路径一律回退到 index.html
        if not os.path.isfile(candidate):
            candidate = os.path.join(root, "index.html")
            if not os.path.isfile(candidate):
                self._respond_json(404, {"error": {"code": "NOT_FOUND", "message": "页面不存在"}})
                return

        self._send_file(candidate, root)

    def _send_file(self, file_path: str, root: str) -> None:
        content_type, _ = mimetypes.guess_type(file_path)
        if content_type is None:
            content_type = "application/octet-stream"
        if content_type.startswith("text/") or content_type in (
            "application/javascript",
            "application/json",
            "image/svg+xml",
        ):
            content_type += "; charset=utf-8"

        try:
            with open(file_path, "rb") as handle:
                payload = handle.read()
        except OSError:
            self._respond_json(404, {"error": {"code": "NOT_FOUND", "message": "文件不可读"}})
            return

        self.send_response(200)
        self.send_header("content-type", content_type)
        self.send_header("content-length", str(len(payload)))
        # 带哈希的构建产物可长期缓存；入口 HTML 必须每次校验，避免发版后拿到旧页面
        is_entry = os.path.basename(file_path) == "index.html"
        self.send_header(
            "cache-control",
            "no-cache" if is_entry else "public, max-age=31536000, immutable",
        )
        self._cors_headers()
        self.end_headers()
        self.wfile.write(payload)

    # ---------------------------------------------------------------- 日志 --
    def log_message(self, fmt: str, *args: Any) -> None:  # noqa: A003
        print(f"[bazi-web] {self.address_string()} {fmt % args}")


def create_server(
    host: str, port: int, static_dir: str | None = DEFAULT_STATIC_DIR
) -> ThreadingHTTPServer:
    handler = type(
        "_BoundHandler",
        (BaziWebHandler,),
        {"router": build_router(), "static_dir": static_dir},
    )
    return ThreadingHTTPServer((host, port), handler)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="serve.py", description="bazi-web 一体化服务（API + 前端静态资源）"
    )
    parser.add_argument("--host", default="127.0.0.1", help="监听地址（默认 127.0.0.1）")
    parser.add_argument("--port", type=int, default=8000, help="监听端口（默认 8000）")
    parser.add_argument("--no-static", action="store_true", help="只提供 API，不托管前端")
    args = parser.parse_args(argv)

    static_dir = None if args.no_static else DEFAULT_STATIC_DIR
    server = create_server(args.host, args.port, static_dir)

    print(f"bazi-web v{__version__} 已启动")
    print(f"  应用入口  http://{args.host}:{args.port}/")
    print(f"  排盘接口  http://{args.host}:{args.port}{API_PREFIX}/v1/charts")
    if static_dir and not os.path.isdir(static_dir):
        print(f"  [提示] 前端产物尚未构建，请先执行：cd web && npm install && npm run build")
    print("按 Ctrl+C 停止")

    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\n正在关闭……")
    finally:
        server.shutdown()
        server.server_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
