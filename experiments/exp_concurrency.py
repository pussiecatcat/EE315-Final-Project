"""
实验 5：并发处理
  (a) N 台主机同时向同一台主机发送：多线程交换机 vs 不支持多路访问的交换机（忙时丢弃）
  (b) MFTP 服务器同时服务 N 个客户端（每连接一个线程）：总完成时间
"""
import json
import os
import shutil
import tempfile
import threading
import time

from common import *  # noqa

from netsim.app import MFTPClient, MFTPServer
from netsim.network import build_star
from netsim.phy import PhyConfig
from netsim.transport import TransportLayer
from netsim.utils import Log

Log.quiet()
CFG = PhyConfig(sps=16, fs=4e6)
MSGS = 20


def switch_test(n_senders, concurrent):
    net = build_star(n_senders + 1, CFG, concurrent=concurrent, noise_level=0.1, time_scale=1.0).start()
    dst = net.hosts[f"H{n_senders + 1}"]
    def blast(h):
        for i in range(MSGS):
            h.send(dst.addr, f"{h.name}-{i}".encode() * 4)
    ths = [threading.Thread(target=blast, args=(net.hosts[f"H{i + 1}"],)) for i in range(n_senders)]
    t0 = time.time()
    for t in ths: t.start()
    for t in ths: t.join()
    got = 0
    while dst.recv(timeout=1.0) is not None:
        got += 1
    dt = time.time() - t0
    sw = dict(net.switches["SW"].stats)
    net.stop()
    return got / (n_senders * MSGS), sw.get("busy_drop", 0), dt


def server_test(n_clients, concurrent=True, size=6000):
    root = tempfile.mkdtemp()
    with open(os.path.join(root, "data.bin"), "wb") as f:
        f.write(os.urandom(size))
    net = build_star(n_clients + 1, CFG, noise_level=0.1, time_scale=1.0, latency=0.03).start()
    srv = net.hosts[f"H{n_clients + 1}"]
    MFTPServer(TransportLayer(srv), root, concurrent=concurrent)
    ok = []
    def client(h):
        c = MFTPClient(TransportLayer(h, window=4), srv.addr)
        r = c.get("data.bin")
        ok.append(r.ok and len(r.body) == size)
        c.close()
    ths = [threading.Thread(target=client, args=(net.hosts[f"H{i + 1}"],)) for i in range(n_clients)]
    t0 = time.time()
    for t in ths: t.start()
    for t in ths: t.join()
    dt = time.time() - t0
    net.stop()
    shutil.rmtree(root)
    return dt, all(ok)


def oversubscription(n_msgs=200):
    """3 台主机同时各发 n_msgs 条到 H4：出口被 3 倍超额订阅。RAW 无重传会因输出队列溢出丢包，传输层可恢复"""
    out = {}
    for mode in ("raw", "transport"):
        net = build_star(4, PhyConfig(), noise_level=0.2).start()
        H = net.hosts
        dst = H["H4"]
        got = []
        if mode == "transport":
            srv = TransportLayer(dst)
            lis = srv.listen(9)

            def server():
                for _ in range(3):
                    c = lis.accept(10)
                    threading.Thread(target=lambda c=c: [got.append(c.recv(60)) for _ in range(n_msgs)], daemon=True).start()
            threading.Thread(target=server, daemon=True).start()

        def sender(h):
            if mode == "raw":
                for i in range(n_msgs):
                    h.send(4, f"{h.name}:{i}".encode())
            else:
                c = TransportLayer(h).connect(4, 9)
                for i in range(n_msgs):
                    c.send(f"{h.name}:{i}".encode())
                c.flush(60)
        ths = [threading.Thread(target=sender, args=(H[f"H{i}"],)) for i in (1, 2, 3)]
        t0 = time.time()
        for t in ths: t.start()
        for t in ths: t.join()
        if mode == "raw":
            while (m := dst.recv(timeout=1.0)) is not None:
                got.append(m[1])
        else:
            t_end = time.time() + 20
            while len(got) < 3 * n_msgs and time.time() < t_end:
                time.sleep(0.05)
        out[mode] = {"delivered": len(got) / (3 * n_msgs), "queue_drop": net.switches["SW"].stats["queue_drop"],
                     "time": time.time() - t0}
        print(f"  超额订阅 {mode:9s}: 交付 {len(got)}/{3 * n_msgs}，交换机队列丢弃 {out[mode]['queue_drop']}")
        net.stop()
    return out


def main():
    ns = [1, 2, 3, 4, 6]
    res = {"concurrent": [], "blocking": [], "server": [], "server_serial": []}
    for n in ns:
        for mode, conc in (("concurrent", True), ("blocking", False)):
            r, drops, dt = switch_test(n, conc)
            res[mode].append(r)
            print(f"  senders={n} {mode:<10} delivered={r * 100:5.1f}% busy_drop={drops}")
    cs = [1, 2, 4, 6]
    for n in cs:
        dt, ok = server_test(n, True)
        dt2, ok2 = server_test(n, False)
        res["server"].append(dt)
        res["server_serial"].append(dt2)
        print(f"  MFTP clients={n} concurrent={dt:.2f}s ({ok})  serial={dt2:.2f}s ({ok2})")
    res["oversubscription"] = oversubscription()
    with open(os.path.join(DATA_DIR, "concurrency.json"), "w") as f:
        json.dump(res, f, indent=1)

    fig, ax = plt.subplots(1, 2, figsize=(11, 4.2))
    x = np.arange(len(ns))
    ax[0].bar(x - 0.2, np.array(res["concurrent"]) * 100, 0.4, color=COLORS[0], label="multi-threaded switch (per-port queues)")
    ax[0].bar(x + 0.2, np.array(res["blocking"]) * 100, 0.4, color=COLORS[1], label="single-access switch (drop when busy)")
    ax[0].set_xticks(x)
    ax[0].set_xticklabels(ns)
    ax[0].set_xlabel("number of hosts sending simultaneously")
    ax[0].set_ylabel("messages delivered (%)")
    ax[0].set_ylim(0, 115)
    ax[0].set_title(f"Simultaneous transmissions ({MSGS} msgs per host, no retransmission)")
    ax[0].legend(fontsize=8, loc="upper right")
    ax[1].plot(cs, res["server"], "o-", color=COLORS[0], label="measured (concurrent server)")
    ax[1].plot(cs, res["server_serial"], "s--", color=COLORS[1], label="measured (serial server)")
    ax[1].set_xlabel("concurrent MFTP clients (GET 6 KB each)")
    ax[1].set_ylabel("time until all clients finish (s)")
    ax[1].set_title("MFTP server: thread-per-connection vs serial\n(30 ms latency per link)")
    ax[1].legend(fontsize=8)
    save(fig, "l3_concurrency.png")


if __name__ == "__main__":
    main()
