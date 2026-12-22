"""
实验 0：功能性结果（报告表 4/6/11 的数据来源，固定随机种子）
  - Level 1：比特流 / 字符串 / 长消息分片的端到端结果；BPSK 在不同噪声下的误码与帧成功率（每点 200 帧）
  - Level 2：星型与级联拓扑下各转发场景的交换机行为与接收结果；环路拓扑下生成树的端口角色
  - Level 3：MFTP 请求序列的状态码
输出：results/functional.json
"""
import json
import math
import shutil
import tempfile
import time

from common import *  # noqa

from cable import Cable
from netsim.app import MFTPClient, MFTPServer
from netsim.mac import Frame
from netsim.network import Network, build_p2p, build_star, build_two_switch
from netsim.phy import PhyConfig, PhyLayer
from netsim.transport import TransportLayer
from netsim.utils import Log, bytes_to_bits, random_bits

Log.quiet()
SEED = 315


def drain(h, t=0.5):
    out = []
    while True:
        m = h.recv(t)
        if m is None:
            return out
        out.append(m)


def level1(rng):
    res = {}
    p = PhyLayer(PhyConfig(), rng=rng)
    bits = random_bits(61, rng)
    cab = Cable(noise_level=0.3)
    r = p.receive_frame(cab.transmit(p.transmit_bits(bits)))
    res["bitstream"] = {"n_bits": int(bits.size), "n_rx": int(r.bits.size), "errors": int((r.bits != bits).sum()),
                        "start": r.start, "gain": float(r.gain), "snr_db": float(cab.get_signal_stats()["snr_db"])}
    net = build_p2p(noise_level=0.2).start()
    A, B = net.hosts["A"], net.hosts["B"]
    msg = "Hello, EE315! 你好，计算机网络！"
    A.send(0x0B, msg)
    got = B.recv(5)
    res["string"] = {"text": msg, "bytes": len(msg.encode()), "ok": got is not None and got[1].decode() == msg}
    long_msg = ("Computer networks are built layer by layer: the physical layer moves bits, "
                "the link layer frames them, the network layer routes them. ") * 7
    nf = A.send(0x0B, long_msg)
    got = B.recv(10)
    res["long"] = {"bytes": len(long_msg.encode()), "frames": nf, "ok": got is not None and got[1].decode() == long_msg}
    net.stop()

    np.random.seed(SEED)        # 重新设种子：前面网络部分消耗的随机数个数不固定
    rng = np.random.default_rng(SEED)
    rows = []
    g = math.exp(-0.1)
    for noise in [0.0, 0.3, 0.6, 0.7, 0.8, 0.9, 1.0]:
        p = PhyLayer(PhyConfig(), rng=rng)
        ok = crc = lost = err = tot = undetected = 0
        snrs = []
        for _ in range(200):
            pl = bytes(rng.integers(0, 256, 128, dtype=np.uint8))
            raw = Frame(0x0B, 0x0A, 1, 0, 0, 1, pl).to_bytes()
            c = Cable(noise_level=noise)
            r = p.receive_frame(c.transmit(p.transmit_frame(raw)))
            snrs.append(c.get_signal_stats()["snr_db"])
            if r.data is None:
                lost += 1
                continue
            if len(r.data) == len(raw):
                err += int(np.sum(bytes_to_bits(r.data) != bytes_to_bits(raw)))
                tot += len(raw) * 8
            if Frame.from_bytes(r.data) is None:
                crc += 1
            elif r.data != raw:
                undetected += 1
            else:
                ok += 1
        nbits = (9 + 128 + 4) * 8
        pb = Q(math.sqrt(g * g * 16 / 2 / noise ** 2)) if noise > 0 else 0.0
        rows.append({"noise": noise, "snr_db": float(np.mean(snrs)) if noise > 0 else None, "ber": err / max(tot, 1),
                     "ber_theory": float(pb), "crc_detected": crc, "undetected": undetected, "phy_lost": lost, "success": ok / 200,
                     "success_theory": float((1 - pb) ** nbits), "frame_bits": nbits,
                     "bits_compared": tot, "bit_errors": err, "frames": 200})
        print(f"  L1 noise={noise}: BER={err / max(tot, 1):.2e} (理论 {float(pb):.2e}) CRC检出={crc} 成功率={ok / 200:.3f}")
    res["noise_table"] = rows
    return res


def level2():
    res = []
    net = build_star(4, noise_level=0.2).start()
    H, sw = net.hosts, net.switches["SW"]

    def rec(name, action):
        net.drain_star()
        st = dict(sw.stats)
        got = {k: len(drain(h, 0)) for k, h in H.items()}
        res.append({"scene": name, "action": action, "received": got, "sw_stats": st, "table": sw.table_str()})

    H["H1"].send(3, "Hi H3")
    time.sleep(0.2)
    rec("H1 -> H3（首次）", "学习 0x01@p0，未知目的，泛洪到 p1~p3")
    res[-1]["not_mine"] = {k: H[k].stats["not_mine"] for k in ("H2", "H4")}
    H["H3"].send(1, "Hello H1")
    time.sleep(0.2)
    rec("H3 -> H1", "学习 0x03@p2，查表单播到 p0")
    H["H2"].send(0xFF, "broadcast")
    time.sleep(0.2)
    rec("H2 广播", "学习 0x02@p1，泛洪到 p0/p2/p3")
    import threading
    pairs = [("H1", 2), ("H2", 3), ("H3", 4), ("H4", 1)]
    ths = [threading.Thread(target=lambda s=s, d=d: [H[s].send(d, f"{s}->{d}#{i} " + "x" * 150) for i in range(5)])
           for s, d in pairs]
    for t in ths: t.start()
    for t in ths: t.join()
    time.sleep(0.3)
    rec("4 台主机同时互发各 5 条（每条 2 个分片）", "4 个端口并行处理")
    H["H1"].send(1, "loop")
    rec("H1 发给自己", "本机回环，不经过信道")
    net.stop()

    net = build_two_switch(noise_level=0.2).start()
    H = net.hosts
    for a in range(1, 5):
        for b in range(1, 5):
            if a != b:
                H[f"H{a}"].send(b, f"{a}->{b}")
    time.sleep(0.3)
    got = sum(len(drain(H[f"H{d}"], 0.3)) for d in range(1, 5))
    res.append({"scene": "两级交换全部 12 种组合", "action": "多跳转发", "received_total": got,
                "roles": {s.name: s.port_role for s in net.switches.values()}})
    net.stop()

    net = Network()
    s1 = net.add_switch("S1", 3); s2 = net.add_switch("S2", 3); s3 = net.add_switch("S3", 3)
    h1 = net.add_host("H1", 1); h2 = net.add_host("H2", 2)
    net.link(h1, (s1, 0)); net.link(h2, (s2, 0))
    net.link((s1, 1), (s2, 1)); net.link((s2, 2), (s3, 0)); net.link((s3, 1), (s1, 2))
    net.start()
    h1.send(0xFF, "bc")
    time.sleep(1.0)
    fwd1 = [s.stats["fwd"] for s in net.switches.values()]
    time.sleep(1.0)
    fwd2 = [s.stats["fwd"] for s in net.switches.values()]
    res.append({"scene": "三台交换机成环 + 广播", "action": "STP 阻塞冗余端口",
                "roles": {s.name: s.port_role for s in net.switches.values()},
                "root": {s.name: s.root_id for s in net.switches.values()},
                "fwd_1s": fwd1, "fwd_2s": fwd2, "h2_received": len(drain(h2, 0.3))})
    net.stop()
    for r in res:
        print("  L2", r["scene"], {k: v for k, v in r.items() if k in ("received", "received_total", "roles", "fwd_2s")})
    return res


def mftp():
    root = tempfile.mkdtemp()
    with open(os.path.join(root, "readme.txt"), "w", encoding="utf-8", newline="\n") as f:
        f.write("Welcome to the MFTP server running on our own network stack!\n")
    with open(os.path.join(root, "photo.bin"), "wb") as f:
        photo = np.random.default_rng(1).bytes(5000)
        f.write(photo)
    net = build_star(4, noise_level=0.5).start()
    MFTPServer(TransportLayer(net.hosts["H4"]), root)
    cli = MFTPClient(TransportLayer(net.hosts["H1"]), 4)
    seq = []

    def do(label, fn):
        r = fn()
        seq.append({"request": label, "code": r.code, "reason": r.reason, "body_len": len(r.body)})
        return r

    do("LIST /", lambda: cli.request("LIST"))
    image = do("GET /photo.bin", lambda: cli.get("photo.bin"))
    assert image.ok and image.body == photo
    report = ("EE315 final project report draft\n" * 60).encode()
    do(f"PUT /report.txt（{len(report)} B）", lambda: cli.put("report.txt", report))
    do("HEAD /report.txt", lambda: cli.head("report.txt"))
    do("DELETE /report.txt", lambda: cli.delete("report.txt"))
    do("GET /nofile.txt", lambda: cli.get("nofile.txt"))
    do("GET /../etc/passwd", lambda: cli.get("../etc/passwd"))
    do("FOO /", lambda: cli.request("FOO", "/"))
    echo = do("ECHO /", lambda: cli.echo(b"ping"))
    assert echo.body == b"ping"
    assert [r["code"] for r in seq] == [200, 200, 201, 200, 204, 404, 400, 405, 200]
    cli.close()
    net.stop()
    shutil.rmtree(root)
    for r in seq:
        print("  MFTP", r)
    return seq


def main():
    seed_simulation(SEED)
    rng = np.random.default_rng(SEED)
    out = {"seed": SEED, "level1": level1(rng), "level2": level2(), "mftp": mftp()}
    with open(os.path.join(DATA_DIR, "functional.json"), "w", encoding="utf-8") as f:
        json.dump(out, f, indent=1, ensure_ascii=False, default=lambda o: o.tolist() if hasattr(o, "tolist") else str(o))
    print("  saved results/functional.json")


if __name__ == "__main__":
    main()
