"""
Level 3 现场演示（全部基于 Level 2 的星型交换网络）

    python demos/demo_level3.py transport     # 可靠传输：噪声 + 丢帧下的 ACK/NAK/超时重传 + 流量控制
    python demos/demo_level3.py coding        # 信道编码：同一噪声下 有/无 Hamming(7,4) 对比
    python demos/demo_level3.py modulation    # 多种调制方式在网络中的对比
    python demos/demo_level3.py app           # 应用层 MFTP：LIST/PUT/GET/HEAD/DELETE/错误处理
    python demos/demo_level3.py concurrency   # 并发：多客户端同时访问 MFTP 服务器 + 非并发交换机对比
    python demos/demo_level3.py adaptive      # 链路自适应调制编码：不同噪声下自动选择 MCS
    python demos/demo_level3.py wireless      # 无线：瑞利衰落链路接入网络，1/2/4 支路 MRC 分集
    python demos/demo_level3.py all           （可加 --step 逐步执行、--seed N 固定随机种子）
"""
import hashlib
import os
import shutil
import sys
import tempfile
import threading
import time

import functools

from _common import ROOT, args, pause  # noqa

import numpy as np

from netsim.app import MFTPClient, MFTPServer
from netsim.network import build_p2p, build_star
from netsim.phy import PhyConfig
from netsim.transport import TransportLayer
from netsim.utils import Log, banner
from netsim.wireless import DiversityCable


def demo_transport():
    banner("传输层：H1 -> H3 传 6 KB，noise=0.7 且每条线路 10% 突发丢帧")
    Log.set_levels(SW=False, MAC=False, ERR=False, TP=True)
    net = build_star(3, noise_level=0.7, drop_prob=0.1).start()
    h1, h3 = net.hosts["H1"], net.hosts["H3"]
    srv, cli = TransportLayer(h3, rcv_buf=32), TransportLayer(h1, window=8)
    lis = srv.listen(7)
    c = cli.connect(3, 7)
    s = lis.accept(5)
    data = os.urandom(6000)
    t0 = time.time()
    threading.Thread(target=c.send, args=(data,), daemon=True).start()
    got = s.recv(60)
    print(f"\n  收到 {len(got)}B，SHA-256 一致: {hashlib.sha256(got).digest() == hashlib.sha256(data).digest()}，"
          f"用时 {time.time() - t0:.2f}s")
    print(f"  发送端统计: {dict(c.stats)}")
    print(f"  接收端统计: {dict(s.stats)}")
    c.close(3)
    net.stop()
    pause()

    banner("流量控制：接收缓冲 4 段，接收端应用每 0.3s 才读一条消息")
    net = build_star(2, noise_level=0.1).start()
    srv, cli = TransportLayer(net.hosts["H2"], rcv_buf=4), TransportLayer(net.hosts["H1"], window=8)
    lis = srv.listen(7)
    c = cli.connect(2, 7)
    s = lis.accept(5)
    def slow_reader():
        for i in range(8):
            time.sleep(0.3)
            m = s.recv(10)
            print(f"  [应用] 读取消息 #{m[0]}，当前通告窗口 rwnd={s._rwnd()}")
    th = threading.Thread(target=slow_reader)
    th.start()
    for i in range(8):
        c.send(bytes([i]) * 50)
        print(f"  [发送] 消息 #{i} 已进入发送窗口，对端 rwnd={c.peer_rwnd} 在途={c.snd_next - c.snd_base}")
    th.join()
    c.close(3)
    net.stop()
    Log.set_levels(SW=True, MAC=True, ERR=True)


def demo_coding():
    banner("信道编码：noise=0.9，H1 -> H2 发送 30 条 128B 消息（无重传，直接看交付率）")
    Log.quiet()
    for coding in (False, True):
        net = build_star(2, PhyConfig(coding=coding), noise_level=0.9).start()
        h1, h2 = net.hosts["H1"], net.hosts["H2"]
        for i in range(30):
            h1.send(2, bytes([i]) * 128)
        got = 0
        while h2.recv(0.5) is not None:
            got += 1
        st = h2.stats
        sw = net.switches["SW"].stats
        print(f"  {'Hamming(7,4)' if coding else '无编码      '}: 交付 {got:2d}/30，交换机丢弃坏帧 {sw['rx_error']:2d}，"
              f"H2 CRC 丢弃 {st['crc_drop']:2d}，H2 处 FEC 纠正 {st['fec_corrected']} 个比特")
        net.stop()
    Log.set_levels(SW=True, MAC=True, ERR=True, TP=True, APP=True, INFO=True)


def demo_modulation():
    banner("多种调制方式：同一网络中逐帧切换调制方式（PHY 头里携带调制类型）")
    Log.quiet()
    for noise in (0.3, 0.6):
        net = build_star(2, noise_level=noise).start()
        h1, h2 = net.hosts["H1"], net.hosts["H2"]
        print(f"  noise_level = {noise}")
        for mod in ["ask", "fsk", "bpsk", "qpsk", "qam16"]:
            for i in range(20):
                h1.send(2, bytes([i]) * 128, modulation=mod)
            got = 0
            while h2.recv(0.3) is not None:
                got += 1
            sps = 16
            rate = 1e6 / sps * {"ask": 1, "fsk": 1, "bpsk": 1, "qpsk": 2, "qam16": 4}[mod]
            print(f"    {mod:6s} 比特率 {rate / 1e3:5.0f} kb/s   交付 {got:2d}/20")
        net.stop()
    print("  结论: 16QAM 速率最高但最怕噪声；BPSK 最鲁棒；ASK/FSK 在相同峰值功率下距离更小、更怕噪声。详见 figures/l3_modulation_ber.png")
    Log.set_levels(SW=True, MAC=True, ERR=True, TP=True, APP=True, INFO=True)


def demo_app():
    banner("应用层 MFTP/1.0：H4 为文件服务器，H1 为客户端（noise=0.5）")
    Log.set_levels(SW=False, MAC=False, TP=False, ERR=False)
    root = tempfile.mkdtemp(prefix="mftp_")
    with open(os.path.join(root, "readme.txt"), "w") as f:
        f.write("Welcome to the MFTP server running on our own network stack!\n")
    with open(os.path.join(root, "photo.bin"), "wb") as f:
        f.write(os.urandom(5000))
    net = build_star(4, noise_level=0.5).start()
    MFTPServer(TransportLayer(net.hosts["H4"]), root)
    cli = MFTPClient(TransportLayer(net.hosts["H1"]), 4)
    print("\n> LIST");             [print("   ", *r) for r in cli.list()]
    print("\n> GET readme.txt");   print("   ", cli.get("readme.txt").text().strip())
    r = cli.get("photo.bin")
    print(f"\n> GET photo.bin  -> {r.code} {r.reason}, {len(r.body)}B, Content-SHA256 校验通过, "
          f"X-File-SHA256={r.headers['X-File-SHA256'][:16]}...")
    pause()
    report = ("EE315 final project report draft\n" * 60).encode()
    r = cli.put("report.txt", report)
    print(f"\n> PUT report.txt ({len(report)}B) -> {r.code} {r.reason}")
    r = cli.head("report.txt")
    print(f"> HEAD report.txt -> {r.code}, X-File-Size={r.headers['X-File-Size']}")
    print("\n> LIST");             [print("   ", *r) for r in cli.list()]
    print(f"\n> DELETE report.txt -> {cli.delete('report.txt').code}")
    print(f"> GET nofile.txt     -> {cli.get('nofile.txt').code}")
    print(f"> GET ../etc/passwd  -> {cli.get('../etc/passwd').code}  (路径穿越被拒绝)")
    print(f"> FOO /              -> {cli.request('FOO', '/').code}")
    raw = cli.request("ECHO", "/", b"ping")
    print(f"> ECHO ping          -> {raw.code} {raw.body!r}")
    cli.close()
    net.stop()
    shutil.rmtree(root)
    Log.set_levels(SW=True, MAC=True, TP=True, ERR=True)


def demo_concurrency():
    banner("并发：4 个客户端同时从 H5 的 MFTP 服务器下载 6 KB 文件")
    Log.set_levels(SW=False, MAC=False, TP=False, ERR=False)
    root = tempfile.mkdtemp(prefix="mftp_")
    blob = os.urandom(6000)
    with open(os.path.join(root, "data.bin"), "wb") as f:
        f.write(blob)
    net = build_star(5, PhyConfig(fs=4e6), noise_level=0.2, time_scale=1.0, latency=0.02).start()
    srv = MFTPServer(TransportLayer(net.hosts["H5"]), root)
    res = {}
    def client(name):
        t = time.time()
        c = MFTPClient(TransportLayer(net.hosts[name], window=4), 5)
        r = c.get("data.bin")
        res[name] = (r.body == blob, time.time() - t)
        c.close()
    ths = [threading.Thread(target=client, args=(f"H{i}",)) for i in range(1, 5)]
    t0 = time.time()
    for t in ths: t.start()
    for t in ths: t.join()
    for k, (ok, dt) in sorted(res.items()):
        print(f"  {k}: 正确={ok} 用时 {dt:.2f}s")
    print(f"  全部完成 {time.time() - t0:.2f}s（串行服务约为单客户端时间 x4），服务器共处理 {srv.served} 个请求")
    net.stop()
    shutil.rmtree(root)
    pause()

    banner("对比：不支持多路访问的交换机（处理一帧时其他到达的帧被丢弃）")
    Log.quiet()
    for conc in (True, False):
        net = build_star(4, PhyConfig(fs=4e6), concurrent=conc, noise_level=0.1, time_scale=1.0).start()
        dst = net.hosts["H4"]
        def blast(h):
            for i in range(10):
                h.send(4, f"{h.name}#{i}")
        ths = [threading.Thread(target=blast, args=(net.hosts[f"H{i}"],)) for i in range(1, 4)]
        for t in ths: t.start()
        for t in ths: t.join()
        n = 0
        while dst.recv(1.0) is not None:
            n += 1
        print(f"  {'多线程交换机' if conc else '单访问交换机'}: 3 台主机同时各发 10 条，H4 收到 {n}/30，"
              f"忙时丢弃 {net.switches['SW'].stats['busy_drop']}")
        net.stop()
    Log.set_levels(SW=True, MAC=True, TP=True, ERR=True, APP=True, INFO=True)


def demo_adaptive():
    banner("链路自适应调制编码：网卡按本链路 SNR 估计（信道互易）从 MCS 表中选择，交换机每个出端口独立选择")
    Log.quiet()
    for noise in (0.05, 0.3, 0.6, 1.0):
        net = build_star(2, PhyConfig(adaptive=True), noise_level=noise).start()
        H = net.hosts
        ts, tc = TransportLayer(H["H2"]), TransportLayer(H["H1"])
        lis = ts.listen(9)
        c = tc.connect(2, 9)
        s = lis.accept(3)
        data = os.urandom(12000)
        t0 = time.time()
        threading.Thread(target=c.send, args=(data,), daemon=True).start()
        ok = s.recv(30) == data
        used = H["H1"].nic.mcs_used
        top = max(used, key=used.get)
        print(f"  noise={noise:<4} 估计 SNR={H['H1'].nic.link_snr_db:+5.1f} dB  主要 MCS={top[0].upper()}{'+Hamming' if top[1] else ''}"
              f"  12KB 正确={ok} 用时 {time.time() - t0:.2f}s 重传 {c.stats['retx']}")
        c.close(2)
        net.stop()
    Log.set_levels(SW=True, MAC=True, TP=True, ERR=True, APP=True, INFO=True)


def demo_wireless():
    banner("无线：A--B 链路为瑞利块衰落（每个突发独立衰落），接收端 N_r 支路做最大比合并；经完整 PHY/MAC")
    Log.quiet()
    for nr in (1, 2, 4):
        net = build_p2p(cable_cls=functools.partial(DiversityCable, n_rx=nr), noise_level=0.4).start()
        for i in range(60):
            net.hosts["A"].send(0x0B, bytes([i]) * 128)
        got = 0
        while net.hosts["B"].recv(0.4) is not None:
            got += 1
        print(f"  N_r={nr}: 交付 {got}/60 帧   B 的 CRC 丢弃 {net.hosts['B'].stats['crc_drop']}，PHY 丢弃 {net.hosts['B'].stats['phy_drop']}")
        net.stop()
    Log.set_levels(SW=True, MAC=True, TP=True, ERR=True, APP=True, INFO=True)


DEMOS = {"transport": demo_transport, "coding": demo_coding, "modulation": demo_modulation,
         "app": demo_app, "concurrency": demo_concurrency, "adaptive": demo_adaptive, "wireless": demo_wireless}

if __name__ == "__main__":
    for a in args() or ["all"]:
        for name, fn in DEMOS.items():
            if a in (name, "all"):
                fn()
                pause()
