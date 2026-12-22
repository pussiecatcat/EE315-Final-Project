"""
Level 3 现场演示（全部基于 Level 2 的星型交换网络）

    python demos/demo_level3.py transport     # 可靠传输：噪声 + 丢帧下的 ACK/NAK/超时重传 + 流量控制
    python demos/demo_level3.py coding        # 信道编码：同一噪声下 有/无 Hamming(7,4) 对比
    python demos/demo_level3.py modulation    # 多种调制方式在网络中的对比
    python demos/demo_level3.py app           # 应用层 MFTP：LIST/PUT/GET/HEAD/DELETE/错误处理
    python demos/demo_level3.py concurrency   # 并发：多客户端同时访问 MFTP 服务器 + 非并发交换机对比
    python demos/demo_level3.py adaptive      # 链路自适应调制编码：不同噪声下自动选择 MCS
    python demos/demo_level3.py wireless      # 星型网络中的瑞利衰落、MRC 和 2×2 SVD 波束成形
    python demos/demo_level3.py all           （可加 --step 逐步执行、--seed N 固定随机种子、--log=新文件.log 保存输出）
"""
import functools
import hashlib
import os
import shutil
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor

from _common import RNG, args, pause  # noqa

from netsim.app import MFTPClient, MFTPServer
from netsim.network import build_star
from netsim.phy import PhyConfig
from netsim.transport import TransportLayer
from netsim.utils import Log, banner
from netsim.wireless import DiversityCable, EigenBeamformingCable


def verified_messages(receiver, expected):
    """排空已完成的 RAW 交付，并核验来源、序号与完整内容。"""
    received = set()
    while (record := receiver.recv(0)) is not None:
        if record not in expected or record in received:
            raise RuntimeError(f"{receiver.name} 收到错误来源、错误内容或重复消息")
        received.add(record)
    return len(received)


def demo_transport():
    banner("传输层：H1 -> H3 传 6 KB，noise=0.7 且每条线路 10% 突发丢帧")
    Log.set_levels(SW=False, MAC=False, ERR=False, TP=True)
    net = build_star(3, noise_level=0.7, drop_prob=0.1).start()
    h1, h3 = net.hosts["H1"], net.hosts["H3"]
    srv, cli = TransportLayer(h3, rcv_buf=32), TransportLayer(h1, window=8)
    lis = srv.listen(7)
    c = cli.connect(3, 7)
    s = lis.accept(5)
    data = RNG.bytes(6000)
    t0 = time.perf_counter()
    c.send(data)
    got = s.recv(60)
    delivery_s = time.perf_counter() - t0
    if got != data:
        raise RuntimeError("可靠传输的内容不符")
    sent = c.confirmed_stats(30)
    print(f"\n  收到 {len(got)}B，SHA-256 一致: {hashlib.sha256(got).digest() == hashlib.sha256(data).digest()}，"
          f"交付用时 {delivery_s:.2f}s")
    print(f"  已确认数据段 {sent['acked']}/{sent['data_tx']}，重传 {sent.get('retx', 0)} 次")
    print(f"  发送端统计: {sent}")
    print(f"  接收端统计: {dict(s.stats)}")
    c.close()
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
            if m != bytes([i]) * 50:
                raise RuntimeError("流控演示收到错误消息")
            print(f"  [应用] 读取消息 #{m[0]}，当前通告窗口 rwnd={s._rwnd()}")
    with ThreadPoolExecutor(max_workers=1) as worker:
        reading = worker.submit(slow_reader)
        for i in range(8):
            c.send(bytes([i]) * 50)
            print(f"  [发送] 消息 #{i} 已进入发送窗口，对端 rwnd={c.peer_rwnd} 在途={c.snd_next - c.snd_base}")
        reading.result()
    sent = c.confirmed_stats(10)
    print(f"  收齐 8 条，内容与顺序一致，已确认 {sent['acked']}/{sent['data_tx']}，窗口探测 {sent.get('probe', 0)} 次")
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
        net.drain_star()
        got = verified_messages(h2, {(1, bytes([i]) * 128) for i in range(30)})
        st = h2.stats
        sw = net.switches["SW"].stats
        print(f"  {'Hamming(7,4)' if coding else '无编码      '}: 交付 {got:2d}/30，交换机丢弃坏帧 {sw['rx_error']:2d}，"
              f"H2 CRC 丢弃 {st['crc_drop']:2d}，H2 通过校验的帧共执行 FEC 翻转 {st['fec_corrected']} 个比特")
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
            net.drain_star()
            got = verified_messages(h2, {(1, bytes([i]) * 128) for i in range(20)})
            sps = 16
            rate = 1e6 / sps * {"ask": 1, "fsk": 1, "bpsk": 1, "qpsk": 2, "qam16": 4}[mod]
            print(f"    {mod:6s} 比特率 {rate / 1e3:5.1f} kb/s   交付 {got:2d}/20")
        net.stop()
    print("固定幅度参数和采样数时，16QAM 每符号传 4 位，BPSK 的判决余量更大。详见 figures/l3_modulation_ber.png")
    Log.set_levels(SW=True, MAC=True, ERR=True, TP=True, APP=True, INFO=True)


def demo_app():
    banner("应用层 MFTP/1.0：H4 为文件服务器，H1 为客户端（noise=0.5）")
    Log.set_levels(SW=False, MAC=False, TP=False, ERR=False)
    root = tempfile.mkdtemp(prefix="mftp_")
    with open(os.path.join(root, "readme.txt"), "w") as f:
        f.write("Welcome to the MFTP server running on our own network stack!\n")
    with open(os.path.join(root, "photo.bin"), "wb") as f:
        photo = RNG.bytes(5000)
        f.write(photo)
    net = build_star(4, noise_level=0.5).start()
    MFTPServer(TransportLayer(net.hosts["H4"]), root)
    cli = MFTPClient(TransportLayer(net.hosts["H1"]), 4)
    print("\n> LIST");             [print("   ", *r) for r in cli.list()]
    print("\n> GET readme.txt");   print("   ", cli.get("readme.txt").text().strip())
    r = cli.get("photo.bin")
    if r.body != photo:
        raise RuntimeError("下载内容与原文件不符")
    print(f"\n> GET photo.bin  -> {r.code} {r.reason}, {len(r.body)}B, Content-SHA256 校验通过, "
          f"X-File-SHA256={r.headers['X-File-SHA256'][:16]}...")
    pause()
    report = ("EE315 final project report draft\n" * 60).encode()
    r = cli.put("report.txt", report)
    print(f"\n> PUT report.txt ({len(report)}B) -> {r.code} {r.reason}")
    if r.code != 201 or cli.get("report.txt").body != report:
        raise RuntimeError("上传文件的状态或回读内容有误")
    print(f"> GET report.txt  -> 与上传内容一致，SHA-256 {hashlib.sha256(report).hexdigest()[:16]}...")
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
    blob = RNG.bytes(6000)
    with open(os.path.join(root, "data.bin"), "wb") as f:
        f.write(blob)
    net = build_star(5, PhyConfig(fs=4e6), noise_level=0.2, time_scale=1.0, latency=0.02).start()
    srv = MFTPServer(TransportLayer(net.hosts["H5"]), root)
    def client(name):
        t = time.perf_counter()
        c = MFTPClient(TransportLayer(net.hosts[name], window=4), 5)
        try:
            r = c.get("data.bin")
            return name, (r.ok and r.body == blob, time.perf_counter() - t)
        finally:
            c.close()

    t0 = time.perf_counter()
    with ThreadPoolExecutor(max_workers=4) as workers:
        res = dict(workers.map(client, ("H1", "H2", "H3", "H4")))
    for k, (ok, dt) in sorted(res.items()):
        print(f"  {k}: 正确={ok} 用时 {dt:.2f}s")
    if len(res) != 4 or not all(ok for ok, _ in res.values()) or srv.served != 4:
        raise RuntimeError("部分客户端未完成或内容不符")
    print(f"  4 个客户端均验证通过，用时 {time.perf_counter() - t0:.2f}s，服务器共处理 {srv.served} 个请求")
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
        with ThreadPoolExecutor(max_workers=3) as workers:
            list(workers.map(blast, (net["H1"], net["H2"], net["H3"])))
        net.drain_star()
        n = verified_messages(dst, {(h, f"H{h}#{i}".encode()) for h in range(1, 4) for i in range(10)})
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
        data = RNG.bytes(12000)
        t0 = time.perf_counter()
        c.send(data, timeout=30)
        ok = s.recv(30) == data
        delivery_s = time.perf_counter() - t0
        if not ok:
            raise RuntimeError(f"自适应演示在 noise={noise} 时未正确交付")
        sent = c.confirmed_stats(30)
        used = H["H1"].nic.mcs_used
        top = max(used, key=used.get)
        print(f"  noise={noise:<4} 估计 SNR={H['H1'].nic.link_snr_db:+5.1f} dB  主要 MCS={top[0].upper()}{'+Hamming' if top[1] else ''}"
              f"  12KB 正确={ok} 用时 {delivery_s:.2f}s ACK {sent['acked']}/{sent['data_tx']} 重传 {sent.get('retx', 0)}")
        c.close()
        net.stop()
    Log.set_levels(SW=True, MAC=True, TP=True, ERR=True, APP=True, INFO=True)


def demo_wireless():
    banner("无线星型网络 H1 → SW → H3，H2 检查非目标过滤。比较 MRC 与 2×2 单流 SVD（已知信道）")
    Log.quiet()
    cases = [(f"1×{nr} MRC", functools.partial(DiversityCable, n_rx=nr)) for nr in (1, 2, 4)]
    for name, cls in cases + [("2×2 SVD", EigenBeamformingCable)]:
        net = build_star(3, cable_cls=cls, noise_level=.5).start()
        try:
            sent = [bytes([i]) * 128 for i in range(60)]
            for payload in sent:
                net["H1"].send(3, payload)
            net.drain_star()
            got = verified_messages(net["H3"], {(1, data) for data in sent})
            if net["H2"].recv(0) is not None:
                raise RuntimeError("非目标主机错误交付")
            down = net["SW"].ports[2].tx_wire.stats["bursts"]
            print(f"  {name}  H1 发出 60 帧，交换机向 H3 转发 {down} 帧，H3 正确交付 {got}/60，H2 交付 0")
            if cls is EigenBeamformingCable:
                listener = TransportLayer(net["H3"]).listen(9)
                client = TransportLayer(net["H1"]).connect(3, 9)
                server = listener.accept(3)
                data = RNG.bytes(5000)
                client.send(data, timeout=20)
                if server.recv(20) != data:
                    raise RuntimeError("MIMO 文件传输失败")
                sent = client.confirmed_stats(20)
                print(f"  2×2 SVD 可靠传输 {len(data)} B，逐字节一致，ACK {sent['acked']}/{sent['data_tx']}，"
                      f"重传 {sent.get('retx', 0)} 次")
                client.close()
        finally:
            net.stop()
    Log.set_levels(SW=True, MAC=True, TP=True, ERR=True, APP=True, INFO=True)


DEMOS = {"transport": demo_transport, "coding": demo_coding, "modulation": demo_modulation,
         "app": demo_app, "concurrency": demo_concurrency, "adaptive": demo_adaptive, "wireless": demo_wireless}

if __name__ == "__main__":
    for name in args() or ["all"]:
        if name != "all" and name not in DEMOS:
            raise SystemExit(f"未知演示 {name}，可选 all, " + ", ".join(DEMOS))
        for demo in DEMOS.values() if name == "all" else [DEMOS[name]]:
            demo()
            pause()
