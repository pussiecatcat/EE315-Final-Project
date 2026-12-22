"""
应用层（Level 3 扩展）：MFTP/1.0 —— Mini File Transfer Protocol

一个 HTTP 风格的文本协议，运行在自研的可靠传输层 (RTP) 之上，用来在主机之间管理/传输文件。

请求：
    <METHOD> <PATH> MFTP/1.0\r\n
    Header: value\r\n
    ...
    \r\n
    <body>

响应：
    MFTP/1.0 <CODE> <REASON>\r\n
    Header: value\r\n
    \r\n
    <body>

方法：
    LIST   /            列出服务器上的文件（名字、大小、SHA-256 前 8 位）
    GET    /<name>      下载文件
    HEAD   /<name>      只取文件元信息
    PUT    /<name>      上传文件（body 为文件内容）
    DELETE /<name>      删除文件
    ECHO   /            回显（连通性测试）

关键头部：
    Content-Length   body 长度（接收端据此检查完整性）
    Content-SHA256   body 的 SHA-256，端到端校验
    Connection       keep-alive（默认，一个连接上可串行多个请求）/ close

状态码：200 OK, 201 Created, 204 No Content, 400 Bad Request, 404 Not Found,
       405 Method Not Allowed, 413 Payload Too Large, 500 Internal Error
"""
from __future__ import annotations

import hashlib
import os
import threading
import time
from dataclasses import dataclass, field

from .transport import ConnectionError_, TransportLayer
from .utils import Log

VERSION = "MFTP/1.0"
DEFAULT_PORT = 21
MAX_BODY = 256 * 1024
REASONS = {200: "OK", 201: "Created", 204: "No Content", 400: "Bad Request", 404: "Not Found",
           405: "Method Not Allowed", 413: "Payload Too Large", 500: "Internal Error"}
METHODS = ("LIST", "GET", "HEAD", "PUT", "DELETE", "ECHO")


def sha256(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()


@dataclass
class Message:
    start: str                         # 请求行或状态行
    headers: dict = field(default_factory=dict)
    body: bytes = b""

    def encode(self) -> bytes:
        h = dict(self.headers)
        h["Content-Length"] = str(len(self.body))
        if self.body:
            h["Content-SHA256"] = sha256(self.body)
        head = self.start + "\r\n" + "".join(f"{k}: {v}\r\n" for k, v in h.items()) + "\r\n"
        return head.encode("utf-8") + self.body

    @staticmethod
    def decode(raw: bytes) -> "Message":
        sep = raw.find(b"\r\n\r\n")
        if sep < 0:
            raise ValueError("missing header terminator")
        lines = raw[:sep].decode("utf-8").split("\r\n")
        headers = {}
        for ln in lines[1:]:
            k, _, v = ln.partition(":")
            if not _:
                raise ValueError(f"bad header line: {ln!r}")
            headers[k.strip()] = v.strip()
        body = raw[sep + 4:]
        if int(headers.get("Content-Length", len(body))) != len(body):
            raise ValueError("Content-Length mismatch")
        if "Content-SHA256" in headers and headers["Content-SHA256"] != sha256(body):
            raise ValueError("SHA-256 mismatch")
        return Message(lines[0], headers, body)


@dataclass
class Response:
    code: int
    reason: str
    headers: dict
    body: bytes

    @property
    def ok(self):
        return 200 <= self.code < 300

    def text(self):
        return self.body.decode("utf-8", errors="replace")


# ---------------------------------------------------------------------------
# 服务器
# ---------------------------------------------------------------------------
class MFTPServer:
    def __init__(self, tl: TransportLayer, root: str, port: int = DEFAULT_PORT, name: str = "mftpd",
                 concurrent: bool = True):
        self.tl, self.root, self.port, self.name = tl, os.path.abspath(root), port, name
        self.concurrent = concurrent
        os.makedirs(self.root, exist_ok=True)
        self.listener = tl.listen(port)
        self.active = 0
        self.served = 0
        self._lock = threading.Lock()
        self._fs_lock = threading.Lock()
        self._running = True
        threading.Thread(target=self._accept_loop, name=f"{tl.host.name}-mftp", daemon=True).start()
        Log.log("APP", tl.host.name, f"MFTP 服务器启动，端口 {port}，根目录 {os.path.basename(self.root)}")

    def stop(self):
        self._running = False
        self.listener.close()

    def _accept_loop(self):
        while self._running and not self.tl.stopped.is_set():
            conn = self.listener.accept(timeout=0.2)
            if conn is None:
                continue
            if self.concurrent:
                # 每个客户端连接一个独立线程（并发服务）
                threading.Thread(target=self._serve, args=(conn,), daemon=True).start()
            else:
                self._serve(conn)          # 串行服务：一个客户端结束后才处理下一个

    def _serve(self, conn):
        with self._lock:
            self.active += 1
        who = f"0x{conn.raddr:02X}:{conn.rport}"
        Log.log("APP", self.tl.host.name, f"新客户端 {who}（当前并发连接 {self.active}）")
        try:
            while True:
                raw = conn.recv(timeout=120)
                if raw is None:
                    break
                try:
                    req = Message.decode(raw)
                    resp = self._handle(req)
                except Exception as e:   # 协议解析失败
                    resp = self._resp(400, body=str(e).encode())
                    req = None
                conn.send(resp.encode())
                with self._lock:
                    self.served += 1
                line = req.start if req else "<malformed>"
                Log.log("APP", self.tl.host.name, f"{who} \"{line}\" -> {resp.start.split(' ', 1)[1]} ({len(resp.body)}B)")
                if req and req.headers.get("Connection", "").lower() == "close":
                    break
        except Exception as e:
            Log.log("ERR", self.tl.host.name, f"{who} 会话异常: {e}")
        finally:
            try:
                conn.close(timeout=3)
            except ConnectionError_ as exc:
                # 服务端工作线程退出后没有调用方继续等待。明确复位，避免悬挂会话。
                if not self.tl.stopped.is_set():
                    Log.log("ERR", self.tl.host.name, f"{who} 关闭失败: {exc}")
                conn.abort()
            finally:
                with self._lock:
                    self.active -= 1

    def _resp(self, code, headers=None, body=b""):
        h = {"Server": self.name, "Date": time.strftime("%Y-%m-%d %H:%M:%S")}
        h.update(headers or {})
        return Message(f"{VERSION} {code} {REASONS[code]}", h, body)

    def _path(self, p: str):
        name = p.lstrip("/")
        if not name or "/" in name or name.startswith(".") or "\\" in name:
            return None
        return os.path.join(self.root, name)

    def _handle(self, req: Message) -> Message:
        method, sep, rest = req.start.partition(" ")
        path, delim, version = rest.rpartition(" ")
        if not sep or not delim or not path or version != VERSION:
            return self._resp(400, body=b"bad request line")
        if method not in METHODS:
            return self._resp(405, {"Allow": ", ".join(METHODS)})
        if method == "ECHO":
            return self._resp(200, {"Content-Type": "application/octet-stream"}, req.body)
        if method == "LIST":
            with self._fs_lock:
                rows = []
                for n in sorted(os.listdir(self.root)):
                    fp = os.path.join(self.root, n)
                    if os.path.isfile(fp) and not n.startswith("."):
                        with open(fp, "rb") as f:
                            rows.append(f"{n}\t{os.path.getsize(fp)}\t{sha256(f.read())[:8]}")
            return self._resp(200, {"Content-Type": "text/plain"}, "\n".join(rows).encode())
        fp = self._path(path)
        if fp is None:
            return self._resp(400, body=b"invalid file name")
        with self._fs_lock:
            if method in ("GET", "HEAD"):
                if not os.path.isfile(fp):
                    return self._resp(404, body=f"{path} not found".encode())
                with open(fp, "rb") as f:
                    data = f.read()
                h = {"Content-Type": "application/octet-stream", "X-File-Size": str(len(data)),
                     "X-File-SHA256": sha256(data)}
                return self._resp(200, h, data if method == "GET" else b"")
            if method == "PUT":
                if len(req.body) > MAX_BODY:
                    return self._resp(413)
                existed = os.path.exists(fp)
                with open(fp, "wb") as f:
                    f.write(req.body)
                return self._resp(200 if existed else 201, {"Location": path})
            if method == "DELETE":
                if not os.path.isfile(fp):
                    return self._resp(404)
                os.remove(fp)
                return self._resp(204)
        return self._resp(500)


# ---------------------------------------------------------------------------
# 客户端
# ---------------------------------------------------------------------------
class MFTPClient:
    def __init__(self, tl: TransportLayer, server_addr: int, port: int = DEFAULT_PORT, agent: str = "mftp-cli"):
        self.tl, self.server, self.port, self.agent = tl, server_addr, port, agent
        self.conn = tl.connect(server_addr, port)
        self.who = tl.host.name

    def request(self, method: str, path: str = "/", body: bytes = b"", headers=None, timeout=120) -> Response:
        h = {"User-Agent": self.agent, "Connection": "keep-alive"}
        h.update(headers or {})
        req = Message(f"{method} {path} {VERSION}", h, body)
        t0 = time.time()
        self.conn.send(req.encode())
        raw = self.conn.recv(timeout=timeout)
        if raw is None:
            raise ConnectionError("server closed connection")
        m = Message.decode(raw)
        _, code, reason = m.start.split(" ", 2)
        dt = time.time() - t0
        Log.log("APP", self.who, f"{method} {path} -> {code} {reason} ({len(m.body)}B, {dt * 1000:.0f}ms)")
        return Response(int(code), reason, m.headers, m.body)

    def list(self):
        r = self.request("LIST")
        return [ln.split("\t") for ln in r.text().splitlines()] if r.ok else []

    def get(self, name: str, save_to: str | None = None) -> Response:
        r = self.request("GET", "/" + name)
        if r.ok and save_to:
            with open(save_to, "wb") as f:
                f.write(r.body)
        return r

    def head(self, name):
        return self.request("HEAD", "/" + name)

    def put(self, name: str, data: bytes) -> Response:
        return self.request("PUT", "/" + name, data, {"Content-Type": "application/octet-stream"})

    def delete(self, name: str) -> Response:
        return self.request("DELETE", "/" + name)

    def echo(self, data: bytes) -> Response:
        return self.request("ECHO", "/", data)

    def close(self):
        self.conn.close()
