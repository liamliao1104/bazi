"""零依赖 HTTP 服务器。

存在的意义有两点，且都不是"省一个依赖"这么简单：

1. **可嵌入**。Skill 运行时、云函数、只有标准库的客户环境都能直接跑起来。
   `pip install` 不了东西的场景比想象中多。
2. **可对照**。FastAPI 适配器若在某处行为不一致，用这个服务器跑同一组
   请求就能定位是"内核错了"还是"适配器错了"。两套适配器共用
   `router.handle`，所以差异只可能出在协议解析与写出这两段薄代码里。

## 为什么不用 `http.server` 的默认行为

默认的 `HTTPServer` 是**单线程**的：一个 SSE 长连接会把整个服务堵死。
这里用 `ThreadingHTTPServer`，并显式设置 `daemon_threads`，
使进程退出时不被残留连接拖住。

## 这个服务器"不适合"做什么

它是为可嵌入与本地开发设计的，**没有**：TLS 终止、请求体速率限制、
慢速攻击防护、多进程负载均衡。生产环境请把它放在反向代理之后，
或直接用 `fastapi_app` 配 uvicorn。
"""

from __future__ import annotations

import contextlib
import json
import logging
import signal
import sys
import threading
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any, Final
from urllib.parse import parse_qs, urlsplit

from ...application.service import ReadingService, create_default_service
from .router import Response, handle

__all__ = ["serve", "build_server"]

logger = logging.getLogger("bazi_jiedu.server")

DEFAULT_HOST: Final[str] = "127.0.0.1"
DEFAULT_PORT: Final[int] = 8001

# 请求体上限。命盘 JSON 通常 3—8 KB，给到 2 MiB 已经很宽松；
# 没有上限意味着任何人都能让服务把内存吃满。
MAX_BODY_BYTES: Final[int] = 2 * 1024 * 1024

# 排空被拒请求体时每次读多少字节。小块读、不缓存 —— 排空过程的内存占用
# 恒定，不随攻击者声明的 Content-Length 增长。
_DRAIN_CHUNK_BYTES: Final[int] = 64 * 1024


class _Handler(BaseHTTPRequestHandler):
    """把 HTTP 报文翻译成 `router.Request`，再把 `router.Response` 写回去。"""

    server_version = "bazi-jiedu"
    protocol_version = "HTTP/1.1"

    # 由 build_server 注入
    service: ReadingService
    cors_origin: str = "*"

    # ------------------------------------------------------------- 方法 --
    def do_GET(self) -> None:  # noqa: N802 - BaseHTTPRequestHandler 的约定命名
        self._dispatch("GET")

    def do_POST(self) -> None:  # noqa: N802
        self._dispatch("POST")

    def do_DELETE(self) -> None:  # noqa: N802
        self._dispatch("DELETE")

    def do_OPTIONS(self) -> None:  # noqa: N802
        self.send_response(HTTPStatus.NO_CONTENT)
        self._send_cors()
        self.send_header("Access-Control-Allow-Methods", "GET, POST, DELETE, OPTIONS")
        self.send_header(
            "Access-Control-Allow-Headers",
            "Content-Type, Accept, Authorization, X-Api-Token, X-WX-OPENID",
        )
        self.send_header("Access-Control-Max-Age", "600")
        self.send_header("Content-Length", "0")
        self.end_headers()

    # ------------------------------------------------------------- 内核 --
    def _dispatch(self, method: str) -> None:
        try:
            path, query = self._split_target()
            body, body_error = self._read_body()
            if body_error is not None:
                self._write_json(body_error)
                return

            response = handle(
                method,
                path,
                query,
                body,
                service=self.service,
                headers={key.lower(): value for key, value in self.headers.items()},
            )
            if response.is_stream:
                self._write_stream(response)
            else:
                self._write_json(response)
        except (BrokenPipeError, ConnectionResetError):
            # 客户端提前断开是常态（用户关页面、SSE 被取消），
            # 不是错误，不该刷日志。
            logger.debug("客户端提前断开连接：%s %s", method, self.path)
        except Exception:  # noqa: BLE001 - 兜底，避免单请求异常拖垮服务器线程
            logger.exception("处理请求失败：%s %s", method, self.path)
            # 连兜底响应都写不出去（连接已断），再抛也没有意义
            with contextlib.suppress(Exception):
                self._write_json(
                    Response(
                        500,
                        {
                            "error": {
                                "code": "INTERNAL_ERROR",
                                "message": "服务内部错误",
                            }
                        },
                    )
                )

    def _split_target(self) -> tuple[str, dict[str, str]]:
        split = urlsplit(self.path)
        query = {
            key: values[-1]
            for key, values in parse_qs(split.query, keep_blank_values=True).items()
            if values
        }
        return split.path, query

    def _read_body(self) -> tuple[Any, Response | None]:
        """读取并解析请求体。出错时直接给出一个现成的错误响应。

        返回 `Response` 而不是"错误码 + 状态"两件东西，是因为
        **有些处理只有在这一层才知道该怎么做** —— 尤其是
        `close_connection`：判断"有没有把这具请求体读完"需要看到
        读取过程本身，回到调用方那里就只能靠猜。
        """
        raw_length = self.headers.get("Content-Length")
        if not raw_length:
            return None, None
        try:
            length = int(raw_length)
        except ValueError:
            self._must_close()
            return None, Response(
                400, {"error": {"code": "INVALID_REQUEST", "message": "Content-Length 不是整数"}}
            )

        if length <= 0:
            return None, None
        if length > MAX_BODY_BYTES:
            # 先有界地排空，再关连接。顺序很重要，理由见 `_drain_upto`。
            self._drain_upto(length)
            self._must_close()
            # 413 而不是 400：错误码已经写着 PAYLOAD_TOO_LARGE，
            # 状态码再报"请求格式错误"就自相矛盾了，而调用方据此
            # 判断"该改参数还是该减小体积"。
            return None, Response(
                413,
                {
                    "error": {
                        "code": "PAYLOAD_TOO_LARGE",
                        "message": f"请求体超过上限 {MAX_BODY_BYTES} 字节",
                        "detail": {"contentLength": length, "maxBytes": MAX_BODY_BYTES},
                    }
                },
            )

        raw = self.rfile.read(length)
        text = raw.decode("utf-8", errors="replace").strip()
        if not text:
            return None, None
        try:
            return json.loads(text), None
        except json.JSONDecodeError as exc:
            # 这具请求体已经读完了，可以继续复用连接 —— 不必关。
            return None, Response(
                400,
                {
                    "error": {
                        "code": "INVALID_JSON",
                        "message": f"请求体不是合法 JSON：{exc.msg}（第 {exc.lineno} 行）",
                    }
                },
            )

    def _must_close(self) -> None:
        """标记"这具请求体没读完"，要求关闭连接。

        HTTP/1.1 默认 keep-alive：`Content-Length` 声称有 N 字节，而服务端
        决定不读它 —— 那这 N 字节就留在缓冲区里，会被当成**下一个请求的
        请求行**。后果有两层：服务端报出一串与任何真实请求都无关的
        400 / 414（日志里查无此人，非常费时），而客户端那条本来合法的
        后续请求会莫名其妙地失败。

        所以规矩只有一条：**不读完，就必须关连接。**
        """
        self.close_connection = True

    def _drain_upto(self, length: int) -> None:
        """有上限地把"不打算处理"的请求体读掉，然后才能关连接。

        **为什么不能直接关**：连接上还有未读数据时，`close()` 发出的是
        RST 而不是 FIN，而 RST 会丢弃客户端还没读取的响应 —— 于是调用方
        看到的是 `Broken pipe`，而不是我们精心写好的那句"请求体超过上限
        2 MiB"。它会去查网络、查反向代理、查超时，真正的原因（文件太大）
        反而永远不会浮出来。这个坑很难靠读代码发现，只有真发一次大请求
        才会撞上。

        **为什么不无限读**：那样就成了"你说多大我就读多大"，上限形同虚设。
        按小块读到 `MAX_BODY_BYTES` 为止（不缓存内容，内存恒定）——
        足够让正常客户端的请求体排空、读到我们的错误响应；
        再大的流量仍然会被切断。
        """
        remaining = min(length, MAX_BODY_BYTES)
        while remaining > 0:
            chunk = self.rfile.read(min(_DRAIN_CHUNK_BYTES, remaining))
            if not chunk:
                return
            remaining -= len(chunk)

    # ------------------------------------------------------------- 写出 --
    def _write_json(self, response: Response) -> None:
        body = response.body
        if isinstance(body, str):
            payload = body.encode("utf-8")
        else:
            payload = json.dumps(body, ensure_ascii=False, default=str).encode("utf-8")

        self.send_response(response.status)
        self.send_header("Content-Type", response.content_type)
        self.send_header("Content-Length", str(len(payload)))
        self._send_cors()
        # `close_connection` 是 stdlib 内部状态，它**不会自己出现在响应头里** ——
        # 只有 `send_error` 那条路径才会顺手补上。我们既然是自己拼响应
        # （见 `_must_close`），就得自己把话说明白：不告诉客户端要关连接，
        # 它（以及中间的反向代理）仍会按 keep-alive 复用这条连接。
        if self.close_connection:
            self.send_header("Connection", "close")
        for key, value in response.headers.items():
            self.send_header(key, value)
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(payload)

    def _write_stream(self, response: Response) -> None:
        stream = response.stream
        if stream is None:  # pragma: no cover - 由 is_stream 保证
            return

        # 用 chunked 而不是 Content-Length：SSE 的长度事先不可知，
        # 而 HTTP/1.1 下不写长度又不 chunked，客户端只能靠断开连接判断结束。
        self.send_response(response.status)
        self.send_header("Content-Type", response.content_type)
        self.send_header("Transfer-Encoding", "chunked")
        self._send_cors()
        for key, value in response.headers.items():
            self.send_header(key, value)
        self.end_headers()

        try:
            self.wfile.flush()
            for chunk in stream:
                data = chunk.encode("utf-8")
                if not data:
                    continue
                self.wfile.write(f"{len(data):X}\r\n".encode("ascii") + data + b"\r\n")
                self.wfile.flush()
            self.wfile.write(b"0\r\n\r\n")
            self.wfile.flush()
        except (BrokenPipeError, ConnectionResetError):
            logger.debug("SSE 客户端断开")
            close = getattr(stream, "close", None)
            if callable(close):
                close()

    def _send_cors(self) -> None:
        self.send_header("Access-Control-Allow-Origin", self.cors_origin)
        self.send_header("Vary", "Origin")

    # ------------------------------------------------------------- 日志 --
    def log_message(self, format: str, *args: Any) -> None:
        # 默认实现会往 stderr 打一行原始文本，绕过 logging 配置与脱敏过滤器。
        # 这里改走 logger：既能统一格式，也能吃到 PII 擦除。
        logger.info("%s - %s", self.address_string(), format % args)

    def log_error(self, format: str, *args: Any) -> None:
        logger.warning("%s - %s", self.address_string(), format % args)


def build_server(
    *,
    service: ReadingService | None = None,
    host: str = DEFAULT_HOST,
    port: int = DEFAULT_PORT,
    cors_origin: str = "*",
) -> ThreadingHTTPServer:
    """构造服务器但不启动，便于测试与嵌入。

    未传入 `service` 时按**宽松模式**装配：缺 API Key 也能起来。
    这样 `/health` 与 `/v1/meta` 在凭据配好之前就可访问 ——
    进程启动即崩，等于把自检能力一起关掉了。真正需要 Key 的生成
    请求会在提交时收到 503 `CONFIGURATION_ERROR`，依然响亮，
    但不再把整个可用性拖下水。
    """
    resolved = service or create_default_service(require_api_key=False)
    server = ThreadingHTTPServer((host, port), _handler_class(resolved, cors_origin))
    server.daemon_threads = True
    return server


def _handler_class(
    service: ReadingService, cors_origin: str
) -> type[BaseHTTPRequestHandler]:
    """绑定服务实例的处理器类。

    用子类而不是往 `_Handler` 上塞类属性：同一个进程里可能同时跑
    多个服务器实例（测试里很常见），共用一个类属性会互相覆盖。
    """

    class BoundHandler(_Handler):
        pass

    BoundHandler.service = service
    BoundHandler.cors_origin = cors_origin
    return BoundHandler


def serve(
    *,
    service: ReadingService | None = None,
    host: str = DEFAULT_HOST,
    port: int = DEFAULT_PORT,
    cors_origin: str = "*",
    install_signal_handlers: bool = True,
) -> None:
    """启动服务器并阻塞，直到收到 SIGINT / SIGTERM。"""
    server = build_server(service=service, host=host, port=port, cors_origin=cors_origin)
    stop = threading.Event()

    def shutdown(signum: int, _frame: Any) -> None:
        logger.info("收到信号 %s，正在关闭…", signum)
        # shutdown 必须在新线程里调用：在信号处理函数中直接调用会与
        # serve_forever 的自旋等待互锁，表现为"Ctrl-C 没反应"。
        threading.Thread(target=server.shutdown, daemon=True).start()
        stop.set()

    if install_signal_handlers:
        for name in ("SIGINT", "SIGTERM"):
            sig = getattr(signal, name, None)
            if sig is not None:
                # 非主线程里设不了信号处理器，忽略即可 ——
                # 嵌入场景下调用方自己会管生命周期。
                with contextlib.suppress(ValueError):
                    signal.signal(sig, shutdown)

    banner = _banner(server, service)
    print(banner, file=sys.stdout, flush=True)

    try:
        server.serve_forever(poll_interval=0.5)
    finally:
        server.server_close()
        logger.info("服务器已停止")


def _banner(server: ThreadingHTTPServer, service: ReadingService | None) -> str:
    address = server.server_address
    raw_host = address[0]
    # 兼容 bytes 形态的地址（部分平台/Unix 套接字回传 bytes）
    host = raw_host.decode() if isinstance(raw_host, bytes) else str(raw_host)
    port = int(address[1])
    lines = [
        "",
        f"  bazi-jiedu 已启动 → http://{host}:{port}",
        f"  能力说明  GET  http://{host}:{port}/v1/meta",
        f"  提交解读  POST http://{host}:{port}/v1/readings",
    ]
    if service is not None:
        deps = service.deps
        offline = "Mock" in type(deps.llm).__name__
        if offline:
            lines.append("  注意：当前使用的是离线假模型，产出内容不可信。")
        lines.append(f"  模型档位：{deps.flagship_model} / {deps.fallback_model}")
    lines.append("  按 Ctrl-C 停止。")
    return "\n".join(lines)
