"""
网络设备与拓扑：Wire（基于 Cable 的单向线路）、NIC、Host、Switch、Network

- 主机间的全双工有线链路使用两根单向 Cable。本机回环在主机内交付。
- Host：收发线程 + MAC 地址过滤 + 分片/重组 + 按协议号分发给上层
- Switch：星型拓扑中心节点，自学习 MAC 转发表 + 泛洪 + 过滤，存储转发（解调->校验->重新调制）
          每个端口独立的接收线程和发送队列，可同时处理多台主机的并发流量；
          concurrent=False 时退化为"一次只能处理一个帧"的设备，忙时到达的帧被丢弃（用于对比）
          多台交换机时自动运行简化生成树协议（STP），阻塞环路上的冗余端口
- 链路自适应（PhyConfig.adaptive=True）：网卡用从同一链路收到的帧估计 SNR（信道互易），
          发送时按 MCS 门限表选择调制方式和是否编码
"""
from __future__ import annotations

import collections
import itertools
import queue
import threading
import time

import struct

import numpy as np

from cable import Cable
from .mac import BROADCAST, DEFAULT_MTU, PROTO_RAW, PROTO_STP, PROTO_TP, Frame, Reassembler, fragment
from .phy import MCS_TABLE, PhyConfig, PhyLayer
from .utils import Log, device_rng

CTRL_ADDR = 0x00          # 保留地址：交换机之间的控制帧（BPDU）使用，主机不可用


# ---------------------------------------------------------------------------
# 线路
# ---------------------------------------------------------------------------
class Wire:
    """
    单向线路：发送端调用 send(signal) -> Cable.transmit() -> 经过传播时延后进入接收端队列

    time_scale > 0 时按 "采样点数 / fs" 模拟发送时延（线路忙），latency 模拟额外传播时延，
    drop_prob 模拟突发干扰导致整帧丢失（用于演示重传）。
    """

    def __init__(self, name: str, cable: Cable, sink: "queue.Queue", fs: float = 1e6,
                 time_scale: float = 0.0, latency: float = 0.0, drop_prob: float = 0.0):
        self.name, self.cable, self.sink = name, cable, sink
        self.fs, self.time_scale, self.latency, self.drop_prob = fs, time_scale, latency, drop_prob
        self.rng = device_rng()
        self.stats = collections.Counter()
        self._lock = threading.Lock()
        self._stopped = threading.Event()
        self._worker = None
        self.start()

    def start(self):
        self._stopped.clear()
        if self.latency > 0 and self._worker is None:
            self._delay_q = queue.Queue()
            self._worker = threading.Thread(target=self._deliver_loop, daemon=True)
            self._worker.start()

    def stop(self):
        self._stopped.set()
        if self._worker is not None:
            self._delay_q.put(None)
            self._worker.join()
            self._worker = None

    def _wait_until(self, deadline):
        """长等待可被 stop 唤醒，最后几十毫秒采用更细粒度的 sleep。"""
        # Windows 上 Event.wait(0.005) 可能实际等待约 16 ms，足以改变各档 MCS 的相对耗时。
        remaining = deadline - time.perf_counter()
        if remaining > .05 and self._stopped.wait(remaining - .04):
            return
        remaining = deadline - time.perf_counter()
        if remaining > 0 and not self._stopped.is_set():
            time.sleep(remaining)

    def send(self, signal: np.ndarray):
        with self._lock:
            rx = self.cable.transmit(signal)           # <-- 课程提供的 Cable
            self.stats["bursts"] += 1
            self.stats["samples"] += signal.size
            if self.time_scale > 0:
                self._wait_until(time.perf_counter() + signal.size / self.fs * self.time_scale)
        if self._stopped.is_set():
            return
        if self.drop_prob and self.rng.random() < self.drop_prob:
            self.stats["dropped"] += 1
            return
        if self.latency > 0:
            self._delay_q.put((time.perf_counter() + self.latency + self.cable.get_propagation_delay(), rx))
        else:
            self.sink.put(rx)

    def _deliver_loop(self):
        while not self._stopped.is_set():
            item = self._delay_q.get()
            if item is None:
                return
            t, rx = item
            self._wait_until(t)
            if self._stopped.is_set():
                return
            self.sink.put(rx)


class NIC:
    """网卡/端口：持有 PHY，发送 = 调制 + 上线；接收队列中是线路上来的模拟信号"""

    def __init__(self, owner: str, phy: PhyLayer):
        self.owner = owner
        self.phy = phy
        self.tx_wire: Wire | None = None
        self.rx_queue: "queue.Queue" = queue.Queue()
        self._tx_lock = threading.Lock()
        self.link_snr_db: float | None = None      # 本链路 SNR 的指数平滑估计
        self.mcs_used = collections.Counter()

    def receive(self, sig):
        """解调一个突发；PHY 头解析成功时用其 SNR 估计更新链路质量"""
        res = self.phy.receive_frame(sig)
        if res.status == "ok" and np.isfinite(res.snr_db):
            a = 0.3
            self.link_snr_db = res.snr_db if self.link_snr_db is None else (1 - a) * self.link_snr_db + a * res.snr_db
        return res

    def choose_mcs(self):
        """链路自适应：按估计 SNR 选能达到的最高速率；尚无估计时用最鲁棒的 BPSK+Hamming"""
        if self.link_snr_db is None:
            return "bpsk", True
        for thr, mod, cod in MCS_TABLE:
            if self.link_snr_db >= thr + self.phy.cfg.mcs_margin_db:
                return mod, cod
        return "bpsk", True

    def send_frame(self, raw: bytes, modulation=None, coding=None):
        if modulation is None and self.phy.cfg.adaptive:
            modulation, coding = self.choose_mcs()
        self.mcs_used[(modulation or self.phy.cfg.modulation,
                       self.phy.cfg.coding if coding is None else coding)] += 1
        sig = self.phy.transmit_frame(raw, modulation, coding)
        with self._tx_lock:
            self.tx_wire.send(sig)
        return sig


def connect(a: NIC, b: NIC, length=100.0, attenuation=0.1, noise_level=0.01, cable_cls=Cable,
            **wire_kw):
    """用两根 Cable 把两个 NIC 连成一条全双工链路"""
    fs = a.phy.cfg.fs
    a.tx_wire = Wire(f"{a.owner}->{b.owner}",
                     cable_cls(length=length, attenuation=attenuation, noise_level=noise_level),
                     b.rx_queue, fs=fs, **wire_kw)
    b.tx_wire = Wire(f"{b.owner}->{a.owner}",
                     cable_cls(length=length, attenuation=attenuation, noise_level=noise_level),
                     a.rx_queue, fs=fs, **wire_kw)
    return a.tx_wire, b.tx_wire


# ---------------------------------------------------------------------------
# 主机
# ---------------------------------------------------------------------------
class Host:
    def __init__(self, name: str, addr: int, phy_cfg: PhyConfig | None = None, mtu: int = DEFAULT_MTU):
        if not (CTRL_ADDR < addr < BROADCAST):
            raise ValueError(f"主机地址必须在 0x01~0xFE 之间，收到 {addr!r}")
        self.name, self.addr, self.mtu = name, addr, mtu
        self.phy = PhyLayer(phy_cfg or PhyConfig())
        self.nic = NIC(name, self.phy)
        self.inbox: "queue.Queue" = queue.Queue()
        self.reasm = Reassembler()
        self.handlers = {PROTO_RAW: self._on_raw}
        self.stats = collections.Counter()
        self._msg_ids = itertools.count()
        self._running = False
        self._worker = None
        self.transport = None   # 由 transport.TransportLayer 挂载

    # ---- 发送 ----
    def send(self, dst: int, data, proto: int = PROTO_RAW, modulation=None, coding=None) -> int:
        if isinstance(data, str):
            data = data.encode("utf-8")
        if not isinstance(dst, int) or not (CTRL_ADDR < dst <= BROADCAST):
            raise ValueError(f"目的地址必须是 0x01~0xFE 的主机地址或 0xFF 广播，收到 {dst!r}")
        if dst == self.addr:
            # 本机回环：发给自己的数据不经过网卡和信道，直接交给本机上层（同 127.0.0.1）
            self.stats["loopback"] += 1
            Log.log("MAC", self.name, f"目的地址是本机，回环交付 {len(data)}B")
            h = self.handlers.get(proto)
            if h:
                h(self.addr, data)
            return 0
        mid = next(self._msg_ids) & 0xFFFF
        frames = fragment(data, dst, self.addr, proto, mid, self.mtu)
        if proto == PROTO_RAW:
            Log.log("MAC", self.name, f"发送 {len(data)}B -> 0x{dst:02X}，分为 {len(frames)} 个分片 (MTU={self.mtu})")
        for f in frames:
            raw = f.to_bytes()
            self.nic.send_frame(raw, modulation, coding)
            self.stats["tx_frames"] += 1
            if proto == PROTO_RAW:
                Log.log("PHY", self.name, f"  TX {f.describe()} -> {len(raw) * 8} bits 调制上线")
        return len(frames)

    def recv(self, timeout: float | None = None):
        """返回 (src, bytes)；超时返回 None"""
        try:
            return self.inbox.get(timeout=timeout)
        except queue.Empty:
            return None

    # ---- 接收 ----
    def start(self):
        if not self._running:
            self._running = True
            self._worker = threading.Thread(target=self._rx_loop, name=f"{self.name}-rx", daemon=True)
            self._worker.start()
        return self

    def stop(self):
        self._running = False

    def _rx_loop(self):
        while self._running:
            try:
                sig = self.nic.rx_queue.get(timeout=0.1)
            except queue.Empty:
                continue
            try:
                res = self.nic.receive(sig)
                if res.data is None:
                    self.stats["phy_drop"] += 1
                    Log.log("ERR", self.name, f"PHY 丢弃突发: {res.status}")
                    continue
                f = Frame.from_bytes(res.data)
                if f is None:
                    self.stats["crc_drop"] += 1
                    Log.log("ERR", self.name, f"CRC-32 校验失败，丢弃帧 (SNR≈{res.snr_db:.1f}dB)")
                    continue
                if f.dst not in (self.addr, BROADCAST) or f.proto == PROTO_STP:
                    self.stats["not_mine"] += 1
                    continue
                self.stats["rx_frames"] += 1
                self.stats["fec_corrected"] += res.corrected_bits
                if f.proto == PROTO_RAW:
                    Log.log("PHY", self.name, f"  RX {f.describe()} SNR≈{res.snr_db:.1f}dB gain={res.gain:.3f}"
                            + (f" FEC翻转{res.corrected_bits}bit" if res.corrected_bits else ""))
                msg = self.reasm.add(f)
                self.stats["msg_crc_drop"] = self.reasm.crc_fail
                if msg is not None:
                    h = self.handlers.get(f.proto)
                    if h:
                        h(f.src, msg)
            finally:
                self.nic.rx_queue.task_done()

    def _on_raw(self, src: int, msg: bytes):
        Log.log("MAC", self.name, f"收到来自 0x{src:02X} 的完整消息 {len(msg)}B")
        self.inbox.put((src, msg))

    def __repr__(self):
        return f"Host({self.name}, 0x{self.addr:02X})"


# ---------------------------------------------------------------------------
# 交换机
# ---------------------------------------------------------------------------
class Switch:
    """
    生成树（简化 802.1D）：每台交换机有桥 ID（越小越优先）。每隔 hello 秒在每个端口发送
    BPDU = (根桥 ID, 到根的代价, 本桥 ID, 端口号)，BPDU 与数据帧一样调制后经过 Cable 传输。
    - 根端口：收到的 (根, 代价+1, 发送桥, 发送端口) 最优的端口
    - 指定端口：本桥向该网段通告的向量优于从该端口收到的向量（或从未收到 BPDU，例如接主机的端口）
    - 其余端口阻塞：不学习、不接收也不发送数据帧（仍收发 BPDU）
    启动后 forward_delay 秒内所有端口只收发 BPDU，之后按角色进入转发或阻塞状态。
    """

    BPDU_FMT = ">BHBB"

    def __init__(self, name: str, n_ports: int, phy_cfg: PhyConfig | None = None,
                 concurrent: bool = True, queue_size: int = 256, aging: float = 300.0,
                 bridge_id: int = 1, stp: bool = False, hello: float = 0.1, forward_delay: float = 0.6,
                 max_age: float = 1.0):
        self.name = name
        self.phy_cfg = phy_cfg or PhyConfig()
        self.ports = [NIC(f"{name}.p{i}", PhyLayer(self.phy_cfg)) for i in range(n_ports)]
        self.concurrent = concurrent
        self.aging = aging
        self.table: dict = {}           # addr -> (port, last_seen)
        self.out_q = [queue.Queue(maxsize=queue_size) for _ in range(n_ports)]
        self.stats = collections.Counter()
        self._table_lock = threading.Lock()
        self._busy = threading.Lock()
        self._running = False
        self._workers = []
        self._stopped = threading.Event()
        self._next_free = 0
        # ---- STP 状态 ----
        self.bridge_id, self.stp = bridge_id, stp
        self.hello, self.forward_delay, self.max_age = hello, forward_delay, max_age
        self.root_id, self.root_cost, self.root_port = bridge_id, 0, None
        self.port_info: dict = {}       # port -> ((root, cost, sender, sender_port), t)
        self.port_role = ["designated"] * n_ports
        self._stp_lock = threading.Lock()
        self._start_t = 0.0

    def free_port(self) -> int:
        p = self._next_free
        self._next_free += 1
        return p

    def start(self):
        if self._running:
            return self
        self._running = True
        self._stopped.clear()
        self._start_t = time.time()
        self._workers = []
        for i in range(len(self.ports)):
            self._workers.append(threading.Thread(target=self._rx_loop, args=(i,), name=f"{self.name}-rx{i}", daemon=True))
            if self.concurrent:
                self._workers.append(threading.Thread(target=self._tx_loop, args=(i,), name=f"{self.name}-tx{i}", daemon=True))
        if self.stp:
            self._workers.append(threading.Thread(target=self._hello_loop, name=f"{self.name}-stp", daemon=True))
        for worker in self._workers:
            worker.start()
        return self

    def stop(self):
        self._running = False
        self._stopped.set()

    # ---- 生成树 ----
    def forwarding(self, port: int) -> bool:
        if not self.stp:
            return True
        if time.time() - self._start_t < self.forward_delay:
            return False
        return self.port_role[port] in ("root", "designated")

    def _hello_loop(self):
        while self._running:
            self._recompute()
            for p, nic in enumerate(self.ports):
                if nic.tx_wire is None:
                    continue
                payload = struct.pack(self.BPDU_FMT, self.root_id, self.root_cost, self.bridge_id, p)
                raw = Frame(CTRL_ADDR, self.bridge_id, PROTO_STP, 0, 0, 1, payload).to_bytes()
                try:
                    self.out_q[p].put_nowait((raw, "bpsk", True)) if self.concurrent else nic.send_frame(raw, "bpsk", True)
                    self.stats["bpdu_tx"] += 1
                except queue.Full:
                    pass
            self._stopped.wait(self.hello)

    def _on_bpdu(self, port: int, payload: bytes):
        if len(payload) != struct.calcsize(self.BPDU_FMT):
            return
        self.stats["bpdu_rx"] += 1
        with self._stp_lock:
            self.port_info[port] = (struct.unpack(self.BPDU_FMT, payload), time.time())
        self._recompute()

    def _recompute(self):
        now = time.time()
        with self._stp_lock:
            for p in [p for p, (_, t) in self.port_info.items() if now - t > self.max_age]:
                del self.port_info[p]
            best = None
            for p, ((root, cost, sb, sp), _) in self.port_info.items():
                cand = (root, cost + 1, sb, sp, p)
                if best is None or cand < best:
                    best = cand
            if best is not None and best[0] < self.bridge_id:
                self.root_id, self.root_cost, self.root_port = best[0], best[1], best[4]
            else:
                self.root_id, self.root_cost, self.root_port = self.bridge_id, 0, None
            roles = []
            for p in range(len(self.ports)):
                if p == self.root_port:
                    roles.append("root")
                elif p not in self.port_info:
                    roles.append("designated")
                else:
                    mine = (self.root_id, self.root_cost, self.bridge_id, p)
                    roles.append("designated" if mine < self.port_info[p][0] else "blocked")
            if roles != self.port_role:
                changed = [f"p{p}:{r}" for p, r in enumerate(roles) if r != self.port_role[p]]
                self.port_role = roles
                Log.log("SW", self.name, f"STP 根桥={self.root_id} 代价={self.root_cost} 端口角色变化 {changed}")

    # ---- 转发表 ----
    def _learn(self, addr: int, port: int):
        if addr == BROADCAST:
            return
        with self._table_lock:
            old = self.table.get(addr)
            self.table[addr] = (port, time.time())
        if old is None or old[0] != port:
            Log.log("SW", self.name, f"学习: 地址 0x{addr:02X} 位于端口 {port}")

    def _lookup(self, addr: int):
        with self._table_lock:
            ent = self.table.get(addr)
            if ent and time.time() - ent[1] > self.aging:
                del self.table[addr]
                return None
            return ent[0] if ent else None

    def table_str(self) -> str:
        with self._table_lock:
            rows = sorted(self.table.items())
        return "\n".join(f"    0x{a:02X} -> port {p}" for a, (p, _) in rows) or "    (empty)"

    # ---- 数据通路 ----
    def _rx_loop(self, i: int):
        while self._running:
            try:
                sig = self.ports[i].rx_queue.get(timeout=0.1)
            except queue.Empty:
                continue
            try:
                if self.concurrent:
                    self._process(i, sig)
                else:
                    # 非并发设备：正在处理别的帧时，新到达的帧直接被丢弃
                    if not self._busy.acquire(blocking=False):
                        self.stats["busy_drop"] += 1
                        Log.log("ERR", self.name, f"端口 {i} 到达帧时设备忙，丢弃")
                        continue
                    try:
                        self._process(i, sig)
                    finally:
                        self._busy.release()
            finally:
                self.ports[i].rx_queue.task_done()

    def _process(self, i: int, sig):
        res = self.ports[i].receive(sig)
        f = Frame.from_bytes(res.data) if res.data is not None else None
        if f is None:
            self.stats["rx_error"] += 1
            Log.log("ERR", self.name, f"端口 {i} 收到损坏帧 ({res.status if res.data is None else 'CRC'})，丢弃")
            return
        if f.proto == PROTO_STP:
            if self.stp:
                self._on_bpdu(i, f.payload)
            return
        if not self.forwarding(i):
            self.stats["stp_block_drop"] += 1
            return
        self.stats["rx"] += 1
        self._learn(f.src, i)
        flood = [k for k in range(len(self.ports)) if k != i and self.ports[k].tx_wire and self.forwarding(k)]
        if f.dst == BROADCAST:
            outs, why = flood, "广播泛洪"
        else:
            j = self._lookup(f.dst)
            if j is None or not self.forwarding(j):
                outs, why = flood, "未知目的，泛洪"
            elif j == i:
                self.stats["filtered"] += 1
                return
            else:
                outs, why = [j], "查表转发"
        Log.log("SW", self.name, f"端口 {i} 收到 {f.describe()} -> {why} 到端口 {outs}")
        for j in outs:
            # 自适应模式下由出端口按本链路质量重新选择调制编码；否则沿用入帧的方式
            item = (res.data, None, None) if self.phy_cfg.adaptive else (res.data, res.modulation, res.coding)
            if self.concurrent:
                try:
                    self.out_q[j].put_nowait(item)
                    self.stats["fwd"] += 1
                except queue.Full:
                    self.stats["queue_drop"] += 1
                    Log.log("ERR", self.name, f"端口 {j} 输出队列满，丢弃")
            else:
                self.ports[j].send_frame(*item)
                self.stats["fwd"] += 1

    def _tx_loop(self, j: int):
        while self._running:
            try:
                raw, mod, cod = self.out_q[j].get(timeout=0.1)
            except queue.Empty:
                continue
            try:
                self.ports[j].send_frame(raw, mod, cod)   # 重新调制（再生）后发出
            finally:
                self.out_q[j].task_done()


# ---------------------------------------------------------------------------
# 拓扑
# ---------------------------------------------------------------------------
class Network:
    def __init__(self, stp_converge: float = 1.0):
        self.hosts: dict = {}
        self.switches: dict = {}
        self.wires: list = []
        self.stp_converge = stp_converge

    def add_host(self, name, addr, phy_cfg=None, mtu=DEFAULT_MTU) -> Host:
        if name in self.hosts or name in self.switches:
            raise ValueError(f"设备名重复：{name}")
        if any(h.addr == addr for h in self.hosts.values()):
            raise ValueError(f"主机地址重复：{addr!r}")
        h = Host(name, addr, phy_cfg, mtu)
        self.hosts[name] = h
        return h

    def add_switch(self, name, n_ports, phy_cfg=None, **kw) -> Switch:
        if name in self.hosts or name in self.switches:
            raise ValueError(f"设备名重复：{name}")
        kw.setdefault("bridge_id", len(self.switches) + 1)
        s = Switch(name, n_ports, phy_cfg, **kw)
        self.switches[name] = s
        return s

    def link(self, a, b, **kw):
        """a/b 可以是 Host 或 (Switch, port)"""
        na = a.nic if isinstance(a, Host) else a[0].ports[a[1]]
        nb = b.nic if isinstance(b, Host) else b[0].ports[b[1]]
        self.wires += list(connect(na, nb, **kw))

    def start(self):
        # 多台交换机才可能成环，此时启用生成树并等待收敛后再让主机开始收发
        multi = len(self.switches) > 1
        for wire in self.wires:
            wire.start()
        for s in self.switches.values():
            s.stp = s.stp or multi
            s.start()
        for h in self.hosts.values():
            h.start()
        if multi:
            time.sleep(self.stp_converge)
        return self

    def drain_star(self):
        """等待一次星型 RAW 突发全部处理完，再统计交付结果。

        只用于发送者均已停止、无额外延迟队列和后台控制流量的单交换机实验。
        按上行接收、交换机发送、主机接收的顺序等待，包含正在处理的最后一帧。
        """
        if len(self.switches) != 1 or any(w.latency for w in self.wires):
            raise ValueError("drain_star 仅支持无额外传播延迟的单交换机星型网络")
        switch = next(iter(self.switches.values()))
        if not switch._running or switch.stp:
            raise RuntimeError("需要正在运行且未启用 STP 的星型交换机")
        for port in switch.ports:
            port.rx_queue.join()
        for q in switch.out_q:
            q.join()
        for host in self.hosts.values():
            host.nic.rx_queue.join()

    def stop(self):
        for x in list(self.hosts.values()) + list(self.switches.values()):
            x.stop()
        for wire in self.wires:
            wire.stop()
        for host in self.hosts.values():
            if host.transport is not None:
                host.transport.stop()
        workers = [h._worker for h in self.hosts.values()]
        workers.extend(t for sw in self.switches.values() for t in sw._workers)
        for worker in workers:
            if worker is not None and worker is not threading.current_thread():
                worker.join()

    def __getitem__(self, name):
        return self.hosts.get(name) or self.switches[name]


def build_p2p(phy_cfg=None, **link_kw) -> Network:
    """Level 1：两台主机直连"""
    net = Network()
    a = net.add_host("A", 0x0A, phy_cfg)
    b = net.add_host("B", 0x0B, phy_cfg)
    net.link(a, b, **link_kw)
    return net


def build_star(n_hosts=4, phy_cfg=None, concurrent=True, **link_kw) -> Network:
    """Level 2：星型拓扑，n 台主机连到一台交换机"""
    net = Network()
    sw = net.add_switch("SW", n_hosts, phy_cfg, concurrent=concurrent)
    for i in range(n_hosts):
        h = net.add_host(f"H{i + 1}", i + 1, phy_cfg)
        net.link(h, (sw, i), **link_kw)
    return net


def build_two_switch(phy_cfg=None, **link_kw) -> Network:
    """扩展拓扑：两台交换机级联，每台下挂 2 台主机（树形），验证多跳转发与自学习"""
    net = Network()
    s1 = net.add_switch("SW1", 3, phy_cfg)
    s2 = net.add_switch("SW2", 3, phy_cfg)
    for i, (sw, p) in enumerate([(s1, 0), (s1, 1), (s2, 0), (s2, 1)]):
        h = net.add_host(f"H{i + 1}", i + 1, phy_cfg)
        net.link(h, (sw, p), **link_kw)
    net.link((s1, 2), (s2, 2), **link_kw)
    return net
