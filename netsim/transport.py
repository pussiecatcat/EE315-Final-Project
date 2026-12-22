"""
传输层（Level 3 扩展）：面向连接的可靠传输协议 RTP (Reliable Transport Protocol)

功能：
- 端口复用：(本地端口, 对端地址, 对端端口) 唯一标识一条连接
- 连接管理：SYN / SYN-ACK 建立，FIN / FIN-ACK 关闭；连接未监听的端口时对端回 RST，立即失败
- 序列号：按段编号（32 bit）
- 选择重传（Selective Repeat）滑动窗口：发送窗口内多段并行在途
- ACK：每段独立确认（选择确认 seq）+ 累积确认 ack
- NAK：接收端发现缺口（收到 seq > 期望值）立即发 NAK，发送端快速重传
- 超时重传：Jacobson/Karels 算法估计 RTT，RTO 指数退避
- 流量控制：接收端通告剩余缓冲 rwnd，发送窗口 = min(配置的发送窗口 window, rwnd)；
           rwnd=0 时发送端停止发送，并周期性发送不带数据的 PROBE 段，接收端回复当前窗口
- 消息边界：EOM 标志标记一条应用消息的最后一段，接收端按消息交付

段格式（13 字节头）：
  +-------+-------+-------+---------------+---------------+-------+---------
  | SPORT | DPORT | FLAGS |   SEQ (32)    |   ACK (32)    | RWND  | DATA ...
  +-------+-------+-------+---------------+---------------+-------+---------
"""
from __future__ import annotations

import collections
import itertools
import queue
import struct
import threading
import time
from dataclasses import dataclass
from functools import partial

from .mac import PROTO_TP
from .utils import Log

SYN, ACK, FIN, NAK, EOM, DATA, PROBE, RST = 0x01, 0x02, 0x04, 0x08, 0x10, 0x20, 0x40, 0x80
SEG_FMT = ">BBBIIH"
SEG_HDR = struct.calcsize(SEG_FMT)  # 1 + 1 + 1 + 4 + 4 + 2 = 13 字节
NO_SEQ = 0xFFFFFFFF


def flag_str(f):
    return "|".join(n for b, n in [(SYN, "SYN"), (ACK, "ACK"), (FIN, "FIN"), (NAK, "NAK"),
                                    (DATA, "DATA"), (EOM, "EOM"), (PROBE, "PROBE"), (RST, "RST")] if f & b) or "-"


@dataclass
class Segment:
    sport: int
    dport: int
    flags: int
    seq: int = 0
    ack: int = 0
    rwnd: int = 0
    data: bytes = b""

    def to_bytes(self):
        return struct.pack(SEG_FMT, self.sport, self.dport, self.flags, self.seq, self.ack, self.rwnd) + self.data

    @staticmethod
    def from_bytes(raw: bytes):
        if len(raw) < SEG_HDR:
            return None
        return Segment(*struct.unpack(SEG_FMT, raw[:SEG_HDR]), data=raw[SEG_HDR:])


class ConnectionError_(Exception):
    pass


@dataclass
class _Batch:
    remaining: int


@dataclass
class _Flight:
    segment: Segment
    sent_at: float | None = None  # None 表示等待本机发送线程，不参与超时判断
    attempts: int = 0


class Connection:
    def __init__(self, tl: "TransportLayer", lport: int, raddr: int, rport: int, window: int, rcv_buf: int):
        self.tl, self.lport, self.raddr, self.rport = tl, lport, raddr, rport
        self.name = f"{tl.host.name}:{lport}<->0x{raddr:02X}:{rport}"
        self.state = "CLOSED"
        self.cv = threading.Condition()
        self.stats = collections.Counter()
        # ---- 发送端 ----
        self.window = window
        self.peer_rwnd = rcv_buf
        self.snd_base = 0
        self.snd_next = 0
        self.unacked: dict[int, _Flight] = {}
        self.send_buf = collections.deque()
        self.srtt = None
        self.rttvar = 0.0
        self.rto = tl.init_rto
        self.last_probe = 0.0
        self.ctrl_pending = None          # 待确认的控制段 (SYN/FIN)
        self.ctrl_t = None
        self.ctrl_tries = 0
        # ---- 接收端 ----
        self.rcv_cap = rcv_buf
        self.rcv_base = 0
        self.ooo: dict = {}               # seq -> (data, eom)
        self.partial = bytearray()
        self.partial_segs = 0
        self.msgs = collections.deque()   # (bytes, nseg)
        self.unread_segs = 0
        self.nak_for = -1
        self.peer_closed = False
        self.closed_ev = threading.Event()
        self._closing = False        # 等待已接纳的数据发完，禁止新的应用写入
        self._fin_acked = False      # stop / RST 也会唤醒等待者，不能据此判为正常关闭

    # ------------------------------------------------------------------ util
    def _rwnd(self):
        # 正在拼装的消息片段视为已交付给应用的重组缓冲，不占接收窗口
        return max(0, self.rcv_cap - len(self.ooo) - self.unread_segs)

    def _out(self, flags, seq=0, ack=0, data=b""):
        seg = Segment(self.lport, self.rport, flags, seq, ack, self._rwnd(), data)
        timed = flags in (SYN, FIN) or flags & DATA
        if flags in (SYN, FIN):
            self.ctrl_t = None
        if flags & DATA:
            self.unacked[seq] = _Flight(seg)
        self.tl._enqueue(self.raddr, seg, partial(self._begin_tx, seg) if timed else None)
        return seg

    def _begin_tx(self, seg, why=None):
        """由主机的唯一发送线程在调用 MAC 前执行。队列等待不计入链路 RTT。"""
        with self.cv:
            if seg.flags in (SYN, FIN):
                if self.ctrl_pending != seg.flags or self.state not in ("SYN_SENT", "FIN_WAIT"):
                    return False
                self.ctrl_t = time.monotonic()
                if self.ctrl_tries:
                    self.stats["ctrl_retx"] += 1
                return True
            entry = self.unacked.get(seg.seq)
            if self.state != "ESTABLISHED" or entry is None:
                return False  # 排队期间已经确认，或连接已经复位
            entry.sent_at = time.monotonic()
            entry.attempts += 1
            if why is None:
                self.stats["data_tx"] += 1
            else:
                self.stats["retx"] += 1
                self.stats[f"retx_{why}"] += 1
                Log.log("TP", self.tl.host.name, f"{self.name} 重传 seq={seg.seq} "
                        f"({why}, 第{entry.attempts - 1}次重传, RTO={self.rto * 1000:.0f}ms)")
            return True

    # --------------------------------------------------------------- sending
    def send(self, data: bytes, timeout: float = 60.0):
        """等待本条消息的所有段进入发送窗口。超时则撤回未开始的消息；
        若只发出部分段，就复位连接，防止半条消息与下条消息拼接。
        """
        if isinstance(data, str):
            data = data.encode()
        mss = self.tl.mss
        chunks = [data[i:i + mss] for i in range(0, len(data), mss)] or [b""]
        batch = _Batch(len(chunks))
        deadline = time.monotonic() + timeout
        with self.cv:
            if self._closing:
                raise ConnectionError_("connection closing")
            if self.state != "ESTABLISHED":
                raise ConnectionError_(f"connection not established ({self.state})")
            for i, c in enumerate(chunks):
                self.send_buf.append((c, i == len(chunks) - 1, batch))
            self._pump()
            while batch.remaining:
                if self.state != "ESTABLISHED":
                    raise ConnectionError_(f"connection {self.state.lower()} before all data was sent")
                left = deadline - time.monotonic()
                if left <= 0:
                    if batch.remaining == len(chunks):
                        self.send_buf = collections.deque(item for item in self.send_buf if item[2] is not batch)
                    else:
                        self.state = "BROKEN"
                        self.send_buf.clear()
                        self._out(RST)
                        self.closed_ev.set()
                    self.cv.notify_all()
                    raise ConnectionError_("send timeout")
                self.cv.wait(left)

    def flush(self, timeout: float = 60.0) -> bool:
        """等待所有已发送数据被确认"""
        with self.cv:
            self.cv.wait_for(lambda: not (self.send_buf or self.unacked) or self.state != "ESTABLISHED",
                             timeout=max(0.0, timeout))
            return not (self.send_buf or self.unacked)

    def confirmed_stats(self, timeout: float = 60.0) -> dict:
        """在同一把连接锁内等待确认并复制统计，不能把接收完成当作 ACK 到齐。"""
        with self.cv:
            if not self.flush(timeout) or self.stats["acked"] != self.stats["data_tx"]:
                raise ConnectionError_("unacknowledged data: no final statistics")
            return dict(self.stats)

    def _eff_window(self):
        return min(self.window, self.peer_rwnd)

    def _pump(self):
        """在窗口允许的范围内把 send_buf 中的段发出去（调用者持有 cv）"""
        while self.send_buf and self.snd_next - self.snd_base < self._eff_window():
            data, eom, batch = self.send_buf.popleft()
            batch.remaining -= 1
            seq = self.snd_next
            self.snd_next += 1
            self._out(DATA | (EOM if eom else 0), seq, self.rcv_base, data)
            Log.log("TPV", self.tl.host.name, f"{self.name} 入队 seq={seq} {len(data)}B "
                    f"窗口[{self.snd_base},{self.snd_base + self._eff_window()}) rwnd={self.peer_rwnd}")
        if self.send_buf and self.snd_next - self.snd_base >= self._eff_window():
            self.stats["window_full"] += 1
        self.cv.notify_all()

    def _retransmit(self, seq, why):
        entry = self.unacked.get(seq)
        if self.state != "ESTABLISHED" or not entry or entry.sent_at is None:
            return
        if entry.attempts > self.tl.max_retries:
            self.state = "BROKEN"
            Log.log("ERR", self.tl.host.name, f"{self.name} 重传次数过多，连接断开")
            self.closed_ev.set()
            self.cv.notify_all()
            return
        seg = entry.segment
        seg.ack, seg.rwnd = self.rcv_base, self._rwnd()
        entry.sent_at = None  # 已排队的重传不再重复排队，实际发出才计数
        self.tl._enqueue(self.raddr, seg, partial(self._begin_tx, seg, why))

    def _rtt_sample(self, r):
        if self.srtt is None:
            self.srtt, self.rttvar = r, r / 2
        else:
            self.rttvar = 0.75 * self.rttvar + 0.25 * abs(self.srtt - r)
            self.srtt = 0.875 * self.srtt + 0.125 * r
        self.rto = min(self.tl.max_rto, max(self.tl.min_rto, self.srtt + 4 * self.rttvar))

    # ------------------------------------------------------------- receiving
    def recv(self, timeout: float | None = None):
        """返回一条完整的应用消息；对端关闭返回 None；超时抛 TimeoutError"""
        deadline = None if timeout is None else time.monotonic() + timeout
        with self.cv:
            while not self.msgs:
                if self.peer_closed or self.state in ("CLOSED", "BROKEN"):
                    return None
                rem = None if deadline is None else deadline - time.monotonic()
                if rem is not None and rem <= 0:
                    raise TimeoutError("recv timeout")
                self.cv.wait(timeout=0.1 if rem is None else min(rem, 0.1))
            was_zero = self._rwnd() == 0
            msg, n = self.msgs.popleft()
            self.unread_segs -= n
            if was_zero:
                # 应用读走数据后主动发送窗口更新
                self._out(ACK, NO_SEQ, self.rcv_base)
                Log.log("TP", self.tl.host.name, f"{self.name} 窗口重新打开 rwnd={self._rwnd()}，发送窗口更新")
            return msg

    # ------------------------------------------------------------ dispatch
    def on_segment(self, seg: Segment):
        with self.cv:
            if self.state in ("BROKEN", "CLOSED", "REFUSED"):
                return
            f = seg.flags
            if f & RST:
                self.stats["rst_rx"] += 1
                self.state = "REFUSED" if self.state == "SYN_SENT" else "BROKEN"
                self.ctrl_pending = None
                self.closed_ev.set()
                self.cv.notify_all()
                return
            if f & PROBE:                 # 窗口探测：回复当前接收窗口
                self.stats["probe_rx"] += 1
                self._out(ACK, NO_SEQ, self.rcv_base)
                return
            if f & SYN and f & ACK:
                if self.state == "SYN_SENT":
                    self.state = "ESTABLISHED"
                    self.ctrl_pending = None
                    self.peer_rwnd = seg.rwnd
                    Log.log("TP", self.tl.host.name, f"{self.name} 连接建立 (收到 SYN-ACK)")
                self.cv.notify_all()
                return
            if f & SYN:   # 重复 SYN（对端没收到 SYN-ACK）
                self._out(SYN | ACK)
                return
            if f & FIN and f & ACK:
                if self.state == "FIN_WAIT":
                    self._fin_acked = True
                    self.state = "CLOSED"
                    self.ctrl_pending = None
                    self.closed_ev.set()
                    self.tl._remove(self)  # close 超时返回后，迟到的 FIN-ACK 也能释放端口
                self.cv.notify_all()
                return
            if f & FIN:
                self._out(FIN | ACK)
                if not self.peer_closed:
                    Log.log("TP", self.tl.host.name, f"{self.name} 对端关闭连接 (FIN)")
                self.peer_closed = True
                self.cv.notify_all()
                return
            if f & NAK:
                self.stats["nak_rx"] += 1
                self.peer_rwnd = seg.rwnd
                ent = self.unacked.get(seg.seq)
                # 距上次发送已超过一个 RTT 才快速重传，避免同一缺口被重复 NAK 触发多次
                if ent and ent.sent_at is not None and time.monotonic() - ent.sent_at > (self.srtt or 0.0):
                    self._retransmit(seg.seq, "NAK")
                return
            if f & ACK and not f & DATA:
                self._handle_ack(seg)
                return
            if f & DATA:
                self._handle_data(seg)

    def _handle_ack(self, seg):
        now = time.monotonic()
        self.peer_rwnd = seg.rwnd
        for s in list(self.unacked):
            if s < seg.ack or s == seg.seq:
                entry = self.unacked.pop(s)
                if entry.attempts == 1 and entry.sent_at is not None and s == seg.seq:
                    self._rtt_sample(now - entry.sent_at)  # Karn：只采样未重传的段
        old = self.snd_base
        self.snd_base = min(self.unacked) if self.unacked else self.snd_next
        if self.snd_base > old:
            self.stats["acked"] += self.snd_base - old
        if self.peer_rwnd == 0 and self.send_buf:
            self.stats["rwnd_zero"] += 1
        self._pump()

    def _handle_data(self, seg):
        s = seg.seq
        self.stats["data_rx"] += 1
        accept_limit = self.rcv_base + max(0, self.rcv_cap - self.unread_segs)
        if s < self.rcv_base:
            self.stats["dup_rx"] += 1
        elif s >= accept_limit:
            self.stats["overflow_drop"] += 1
            self._out(ACK, NO_SEQ, self.rcv_base)       # 告知当前窗口
            return
        elif s not in self.ooo:
            self.ooo[s] = (seg.data, bool(seg.flags & EOM))
            if s > self.rcv_base and self.nak_for != self.rcv_base:
                self.nak_for = self.rcv_base
                self.stats["nak_tx"] += 1
                Log.log("TP", self.tl.host.name, f"{self.name} 检测到缺口: 期望 seq={self.rcv_base} 收到 seq={s}，发送 NAK")
                self._out(NAK, self.rcv_base, self.rcv_base)
            while self.rcv_base in self.ooo:
                data, eom = self.ooo.pop(self.rcv_base)
                self.partial += data
                self.partial_segs += 1
                self.rcv_base += 1
                if eom:
                    self.msgs.append((bytes(self.partial), self.partial_segs))
                    self.unread_segs += self.partial_segs
                    self.partial, self.partial_segs = bytearray(), 0
            self.cv.notify_all()
        self._out(ACK, s, self.rcv_base)
        if self._rwnd() == 0:
            self.stats["rwnd_zero_adv"] += 1

    # ---------------------------------------------------------------- timer
    def on_tick(self, now):
        with self.cv:
            if self.ctrl_pending is not None and self.ctrl_t is not None and now - self.ctrl_t > self.rto:
                self.ctrl_tries += 1
                if self.ctrl_tries > self.tl.max_retries:
                    self.state = "BROKEN"
                    self.ctrl_pending = None
                    self.closed_ev.set()
                    self.cv.notify_all()
                    self.tl._remove(self)
                else:
                    self._out(self.ctrl_pending)
            if self.state != "ESTABLISHED":
                return
            # 每段独立计时，第 n 次重传的超时 = RTO * 2^(n-1)（有界指数退避，最多 x4）
            # 噪声信道的丢包是随机的而不是拥塞造成的，无限退避只会白白降低吞吐
            timed_out = [s for s, e in self.unacked.items() if e.sent_at is not None
                         and now - e.sent_at > min(self.tl.max_rto, self.rto * 2 ** min(e.attempts - 1, 2))]
            if timed_out:
                self.stats["timeouts"] += 1
                for s in timed_out:
                    self._retransmit(s, "超时")
            # 零窗口探测：发送不带数据的 PROBE 段（不占序号、不计入重传），接收端回复当前窗口
            if self.peer_rwnd == 0 and self.send_buf and now - self.last_probe > self.rto:
                self.last_probe = now
                self.stats["probe"] += 1
                Log.log("TP", self.tl.host.name, f"{self.name} 对端 rwnd=0，发送窗口探测 PROBE")
                self._out(PROBE, NO_SEQ, self.rcv_base)

    # --------------------------------------------------------------- close
    def close(self, timeout: float = 10.0):
        """在同一时限内排空数据并完成 FIN 握手。超时可重试 close，放弃时显式 abort。"""
        deadline = time.monotonic() + timeout
        with self.cv:
            if self._fin_acked:
                return
            self._closing = True
            self.cv.notify_all()
            if not self.flush(max(0.0, deadline - time.monotonic())):
                # 保留窗口和重传定时器。ACK 可能丢失，对端是否收到数据此时未知。
                raise ConnectionError_(f"close: unacknowledged data ({self.state})")
            if self.state == "ESTABLISHED":
                self.state = "FIN_WAIT"
                self.ctrl_pending, self.ctrl_tries = FIN, 0
                self._out(FIN)
            self.cv.wait_for(lambda: self.state != "FIN_WAIT",
                             timeout=max(0.0, deadline - time.monotonic()))
            if not self._fin_acked:
                raise ConnectionError_(f"close: FIN not acknowledged ({self.state})")

    def abort(self):
        """显式放弃该连接，通知对端复位。未确认的数据不能视作已交付。"""
        with self.cv:
            if self.state in ("ESTABLISHED", "FIN_WAIT") and not self.tl.stopped.is_set():
                self._out(RST)
            if self.state != "CLOSED":
                self.state = "BROKEN"
            self._closing = True
            self.ctrl_pending = None
            self.closed_ev.set()
            self.cv.notify_all()
        self.tl._remove(self)


class Listener:
    def __init__(self, tl, port):
        self.tl, self.port = tl, port
        self.q: "queue.Queue" = queue.Queue()

    def accept(self, timeout: float | None = None) -> Connection | None:
        try:
            return self.q.get(timeout=timeout)
        except queue.Empty:
            return None

    def close(self):
        self.tl.listeners.pop(self.port, None)


class TransportLayer:
    def __init__(self, host, window: int = 8, rcv_buf: int = 32, init_rto: float = 0.3,
                 min_rto: float = 0.05, max_rto: float = 1.0, max_retries: int = 50):
        self.host = host
        self.window, self.rcv_buf = window, rcv_buf
        self.init_rto, self.min_rto, self.max_rto, self.max_retries = init_rto, min_rto, max_rto, max_retries
        self.mss = host.mtu - SEG_HDR          # 每段正好装进一个 MAC 帧
        self.conns: dict = {}
        self.listeners: dict = {}
        self._lock = threading.Lock()
        self._eph = itertools.cycle(range(100, 255))
        self._txq: "queue.Queue" = queue.Queue()
        host.handlers[PROTO_TP] = self._on_raw
        host.transport = self
        self.stopped = threading.Event()
        self._workers = [threading.Thread(target=self._tx_loop, name=f"{host.name}-tp-tx", daemon=True),
                         threading.Thread(target=self._timer_loop, name=f"{host.name}-tp-timer", daemon=True)]
        for worker in self._workers:
            worker.start()

    def stop(self):
        """结束本次仿真的连接并回收工作线程。重新启动仿真时需重新挂载传输层。"""
        with self._lock:
            if self.stopped.is_set():
                return
            self.stopped.set()
            conns = list(self.conns.values())
            self.conns.clear()
            for listener in self.listeners.values():
                listener.q.put(None)
            self.listeners.clear()
        self._txq.put(None)
        for c in conns:
            with c.cv:
                c.state = "CLOSED"
                c.closed_ev.set()
                c.cv.notify_all()
        for worker in self._workers:
            worker.join()
        if self.host.transport is self:
            self.host.handlers.pop(PROTO_TP, None)
            self.host.transport = None

    # ---- API ----
    def listen(self, port: int) -> Listener:
        if self.stopped.is_set():
            raise ConnectionError_("transport stopped")
        l = Listener(self, port)
        self.listeners[port] = l
        Log.log("TP", self.host.name, f"监听端口 {port}")
        return l

    def connect(self, raddr: int, rport: int, timeout: float = 10.0, window: int | None = None) -> Connection:
        with self._lock:
            if self.stopped.is_set():
                raise ConnectionError_("transport stopped")
            used = {k[0] for k in self.conns}
            for _ in range(155):                     # 最多遍历一轮临时端口 100~254
                lport = next(self._eph)
                if lport not in used:
                    break
            else:
                raise ConnectionError_("no free ephemeral port (100~254 all in use)")
            c = Connection(self, lport, raddr, rport, window or self.window, self.rcv_buf)
            self.conns[(lport, raddr, rport)] = c
        with c.cv:
            c.state = "SYN_SENT"
            c.ctrl_pending, c.ctrl_tries = SYN, 0
            c._out(SYN)
            Log.log("TP", self.host.name, f"{c.name} 发送 SYN")
            deadline = time.monotonic() + timeout
            while c.state == "SYN_SENT" and time.monotonic() < deadline:
                c.cv.wait(0.05)
        if c.state != "ESTABLISHED":
            self._remove(c)
            if c.state == "REFUSED":
                raise ConnectionError_(f"connect to 0x{raddr:02X}:{rport} refused (RST: port not listening)")
            raise ConnectionError_(f"connect to 0x{raddr:02X}:{rport} failed (timeout)")
        return c

    # ---- 内部 ----
    def _remove(self, c):
        with self._lock:
            key = (c.lport, c.raddr, c.rport)
            if self.conns.get(key) is c:
                del self.conns[key]

    def _enqueue(self, raddr, seg: Segment, on_send=None):
        self._txq.put((raddr, seg.to_bytes(), on_send))

    def _tx_loop(self):
        while not self.stopped.is_set():
            item = self._txq.get()
            if item is None:
                break
            raddr, raw, on_send = item
            if on_send is not None and not on_send():
                continue
            try:
                self.host.send(raddr, raw, PROTO_TP)
            except Exception as e:            # 非法地址等错误不能让发送线程退出
                Log.log("ERR", self.host.name, f"传输层发送失败: {e}")

    def _timer_loop(self):
        while not self.stopped.is_set():
            time.sleep(0.01)
            if self.stopped.is_set():
                return
            now = time.monotonic()
            with self._lock:
                conns = list(self.conns.values())
            for c in conns:
                c.on_tick(now)

    def _on_raw(self, src: int, raw: bytes):
        seg = Segment.from_bytes(raw)
        if seg is None:
            return
        key = (seg.dport, src, seg.sport)
        with self._lock:
            c = self.conns.get(key)
            if c is None and seg.flags == SYN and seg.dport in self.listeners:
                c = Connection(self, seg.dport, src, seg.sport, self.window, self.rcv_buf)
                c.peer_rwnd = seg.rwnd
                c.state = "ESTABLISHED"
                self.conns[key] = c
                Log.log("TP", self.host.name, f"{c.name} 收到 SYN，回复 SYN-ACK，连接建立")
                c._out(SYN | ACK)
                self.listeners[seg.dport].q.put(c)
                return
        if c is None:
            if seg.flags & FIN and not seg.flags & ACK:      # 连接已拆除，仍然回 FIN-ACK
                self._enqueue(src, Segment(seg.dport, seg.sport, FIN | ACK))
            elif seg.flags == SYN:                           # 端口未监听：回 RST
                Log.log("TP", self.host.name, f"端口 {seg.dport} 未监听，回复 RST 给 0x{src:02X}:{seg.sport}")
                self._enqueue(src, Segment(seg.dport, seg.sport, RST | ACK))
            return
        c.on_segment(seg)
