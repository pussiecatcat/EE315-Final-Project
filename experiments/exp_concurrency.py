"""多发送者交换、并发文件下载及三源突发汇聚。交付按来源与内容逐条核验。"""
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
import hashlib
import json
from pathlib import Path
from statistics import median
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
REPEATS = 3


def verify_messages(expected, received):
    """用 (源地址, 含序号的完整载荷) 区分丢失、重复和非预期消息。"""
    need, seen = Counter(expected), Counter(received)
    total = sum(need.values())
    verified = sum((need & seen).values())
    unexpected = sum(v for k, v in seen.items() if k not in need)
    return {"expected": total, "received": len(received), "verified": verified,
            "missing": total - verified, "unexpected": unexpected,
            "duplicates": len(received) - verified - unexpected, "delivered": verified / total}


def read_raw(net, dst):
    net.drain_star()
    got = []
    while (msg := dst.recv(0)) is not None:
        got.append(msg)
    return got


def switch_test(n_senders, concurrent):
    net = build_star(n_senders + 1, CFG, concurrent=concurrent, noise_level=.1, time_scale=1).start()
    dst = net[f"H{n_senders + 1}"]
    barrier = threading.Barrier(n_senders)
    messages = {i: [f"H{i}-{j}".encode() * 4 for j in range(MSGS)] for i in range(1, n_senders + 1)}

    def blast(i):
        barrier.wait(timeout=10)
        for payload in messages[i]:
            net[f"H{i}"].send(dst.addr, payload)

    try:
        with ThreadPoolExecutor(max_workers=n_senders) as pool:
            list(pool.map(blast, messages))
        got = read_raw(net, dst)
        check = verify_messages([(i, msg) for i, batch in messages.items() for msg in batch], got)
        return dict(check, senders=n_senders, concurrent=concurrent, busy_drop=net["SW"].stats["busy_drop"],
                    queue_drop=net["SW"].stats["queue_drop"])
    finally:
        net.stop()


def server_test(n_clients, concurrent=True, size=6000, seed=SEED):
    """从启动所有客户端到全部关闭连接计时，包含建连和传输，不含服务器初始化。"""
    seed_simulation(seed)
    data = np.random.default_rng(seed).bytes(size)
    with tempfile.TemporaryDirectory() as root:
        (Path(root) / "data.bin").write_bytes(data)
        net = build_star(n_clients + 1, CFG, noise_level=.1, time_scale=1, latency=.03).start()
        server = MFTPServer(TransportLayer(net[f"H{n_clients + 1}"]), root, concurrent=concurrent)
        barrier = threading.Barrier(n_clients)

        def client(i):
            barrier.wait(timeout=10)
            conn = MFTPClient(TransportLayer(net[f"H{i}"], window=4), n_clients + 1)
            try:
                r = conn.get("data.bin")
                if not r.ok or r.body != data:
                    raise ValueError(f"status={r.code}, bytes={len(r.body)}, content mismatch")
                return i
            finally:
                conn.close()

        try:
            verified, errors = [], []
            start = time.perf_counter()
            with ThreadPoolExecutor(max_workers=n_clients) as pool:
                jobs = {i: pool.submit(client, i) for i in range(1, n_clients + 1)}
                for i, future in jobs.items():
                    try:
                        verified.append(future.result())
                    except Exception as e:
                        errors.append({"client": i, "reason": f"{type(e).__name__}: {e}"})
            elapsed = time.perf_counter() - start
            return {"clients": n_clients, "concurrent": concurrent, "seed": seed, "time": elapsed,
                    "bytes_each": size, "sha256": hashlib.sha256(data).hexdigest(),
                    "verified": len(verified), "verified_clients": verified, "served": server.served, "errors": errors,
                    "ok": len(set(verified)) == n_clients == server.served and not errors}
        finally:
            server.stop()
            net.stop()


def burst_fanin(n_msgs=200):
    """三源突发汇聚。关闭按采样计算的发送时延，只观察同一实现下的排队和交付。"""
    out = {}
    messages = {i: [f"H{i}:{j}".encode() for j in range(n_msgs)] for i in (1, 2, 3)}
    expected = [(src, msg) for src, batch in messages.items() for msg in batch]
    for mode in ("raw", "transport"):
        net = build_star(4, PhyConfig(), noise_level=.2, time_scale=0).start()
        dst = net["H4"]
        senders, receivers = {}, []
        barrier = threading.Barrier(3)

        def sender(i):
            barrier.wait(timeout=10)
            for msg in messages[i]:
                if mode == "raw":
                    net[f"H{i}"].send(4, msg)
                else:
                    senders[i].send(msg)
            if mode == "transport" and not senders[i].flush(60):
                raise TimeoutError("sender did not receive all acknowledgements")

        def receive(c):
            return [(c.raddr, c.recv(60)) for _ in range(n_msgs)]

        try:
            if mode == "transport":
                listener = TransportLayer(dst).listen(9)
                for i in messages:
                    senders[i] = TransportLayer(net[f"H{i}"]).connect(4, 9)
                    receivers.append(listener.accept(5))
                if None in receivers:
                    raise TimeoutError("missing connection")
            with ThreadPoolExecutor(max_workers=6) as pool:
                readers = [pool.submit(receive, c) for c in receivers]
                t0 = time.perf_counter()
                list(pool.map(sender, messages))
                got = read_raw(net, dst) if mode == "raw" else [v for r in readers for v in r.result()]
                elapsed = time.perf_counter() - t0
            out[mode] = dict(verify_messages(expected, got), queue_drop=net["SW"].stats["queue_drop"],
                             time=elapsed, retx=sum(c.stats["retx"] for c in senders.values()))
            print(f"  burst fan-in {mode}: {out[mode]}")
        finally:
            net.stop()
    return out


def main():
    ns, cs = [1, 2, 3, 4, 6], [1, 2, 4, 6]
    res = {"concurrent": [], "blocking": [], "server": [], "server_serial": [], "server_speedup": [],
           "switch_trials": [], "server_trials": [], "client_counts": cs, "senders": ns, "repeats": REPEATS}
    for n in ns:
        for mode, conc in (("concurrent", True), ("blocking", False)):
            stats = switch_test(n, conc)
            res[mode].append(stats["delivered"])
            res["switch_trials"].append(stats)
            print(f"  {mode} {stats}")
    for n in cs:
        pairs = []
        for k in range(REPEATS):
            pair = {}
            for mode in ("server", "server_serial")[::(-1) ** k]:
                r = server_test(n, mode == "server", seed=SEED + k)
                pair[mode] = r
                print(f"  clients={n} trial={k+1} {mode} {r['time']:.2f}s verified={r['verified']}/{n}")
            pair["speedup"] = (pair["server_serial"]["time"] / pair["server"]["time"]
                               if pair["server_serial"]["ok"] and pair["server"]["ok"] else None)
            pairs.append(pair)
        res["server_trials"].extend(pairs)
        valid = all(p["speedup"] is not None for p in pairs)
        for mode in ("server", "server_serial"):
            res[mode].append(median(p[mode]["time"] for p in pairs) if valid else None)
        res["server_speedup"].append(median(p["speedup"] for p in pairs) if valid else None)
    res["burst"] = burst_fanin()
    with open(os.path.join(DATA_DIR, "concurrency.json"), "w", encoding="utf-8") as f:
        json.dump(res, f, indent=1, allow_nan=False)
    if None in res["server_speedup"] or res["burst"]["transport"]["delivered"] != 1:
        raise RuntimeError("未完成所有下载或可靠消息交付，详情见 concurrency.json")
    if any(r["unexpected"] or r["duplicates"] for r in res["switch_trials"] + list(res["burst"].values())):
        raise RuntimeError("检测到不一致或重复的消息")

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
    ax[1].set_ylabel("median time for all clients (s, 3 runs)")
    ax[1].set_title("MFTP server: thread-per-connection vs serial\n(30 ms latency per link, 3 paired runs)")
    ax[1].legend(fontsize=8)
    save(fig, "l3_concurrency.png")


if __name__ == "__main__":
    main()
