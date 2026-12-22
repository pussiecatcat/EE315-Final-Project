"""
实验 4：传输层性能
  (a) 滑动窗口大小 vs 有效吞吐（模拟真实发送时延 + 传播时延，窗口=1 即停等协议）
  (b) 噪声水平 vs 重传次数 / 完成时间（有无信道编码）
  (c) 流量控制时序：接收端应用读得慢 -> rwnd 降为 0 -> 发送端暂停 -> 窗口更新后恢复
"""
import json
import threading
import time

from common import *  # noqa

from netsim.network import build_star
from netsim.phy import PhyConfig
from netsim.transport import TransportLayer
from netsim.utils import Log

Log.quiet()


def transfer(nbytes, window, noise=0.1, coding=False, time_scale=0.0, latency=0.0, rcv_buf=64, seed=0):
    cfg = PhyConfig(sps=16, fs=4e6, coding=coding)
    net = build_star(2, cfg, noise_level=noise, time_scale=time_scale, latency=latency).start()
    h1, h2 = net.hosts["H1"], net.hosts["H2"]
    try:
        ts, tc = TransportLayer(h2, rcv_buf=rcv_buf), TransportLayer(h1, window=window)
        lis = ts.listen(9)
        c = tc.connect(2, 9)
        s = lis.accept(5)
        if s is None:
            raise TimeoutError("未收到传输连接")
        data = np.random.default_rng(seed).bytes(nbytes)
        # 单条消息可独立重组。只计从提交数据到接收完整消息的时间，握手和关闭在外。
        start = time.perf_counter()
        c.send(data, timeout=240)
        got = s.recv(timeout=max(0, 300 - (time.perf_counter() - start)))
        dt = time.perf_counter() - start
        if got != data:
            raise RuntimeError("接收数据与发送内容不符")
        # 交付时刻已记录。等最后一份 ACK 返回再读取重传次数，不把 FIN 混入统计。
        st = c.confirmed_stats(30)
        ack_wait = time.perf_counter() - start - dt
        c.close()
        return {"time": dt, "goodput": nbytes * 8 / dt, "bytes": nbytes, "verified": True,
                "acked": st["acked"], "ack_wait_s": ack_wait,
                "segments": st["data_tx"], "retx": st.get("retx", 0),
                "retx_nak": st.get("retx_NAK", 0), "retx_to": st.get("retx_超时", 0)}
    finally:
        net.stop()


def exp_window():
    windows = [1, 2, 4, 8, 16, 32]
    trials = []
    for k in range(3):
        for w in windows[::(-1) ** k]:
            r = transfer(8000, w, noise=0.1, time_scale=1.0, latency=0.01, seed=k)
            r.update(window=w, trial=k + 1)
            trials.append(r)
            print(f"  trial={k+1} window={w:<3} time={r['time']:.2f}s goodput={r['goodput']/1e3:.1f} kb/s "
                  f"ACK {r['acked']}/{r['segments']}")
    rows = [sorted((r for r in trials if r["window"] == w), key=lambda r: r["time"])[1] for w in windows]
    return rows, trials


def exp_noise():
    rows = []
    for n in [0.2, 0.4, 0.5, 0.6, 0.7, 0.75, 0.8, 0.9, 1.0, 1.1]:
        for cod in (False, True):
            if not cod and n > 0.8:      # 无编码时误帧率接近 100%，传输几乎停滞
                continue
            r = transfer(12000, 16, noise=n, coding=cod)
            r.update(noise=n, coding=cod)
            rows.append(r)
            print(f"  noise={n:<5} coding={cod!s:<5} time={r['time']:.2f}s ACK {r['acked']}/{r['segments']} retx={r['retx']} "
                  f"(NAK {r['retx_nak']}, timeout {r['retx_to']})")
    return rows


def exp_flow():
    cfg = PhyConfig(sps=16, fs=4e6)
    net = build_star(2, cfg, noise_level=0.1, time_scale=1.0, latency=0.005).start()
    try:
        return _measure_flow(net)
    finally:
        net.stop()


def _measure_flow(net):
    h1, h2 = net.hosts["H1"], net.hosts["H2"]
    ts, tc = TransportLayer(h2, rcv_buf=8), TransportLayer(h1, window=16)
    lis = ts.listen(9)
    c = tc.connect(2, 9)
    s = lis.accept(5)
    trace, stop = [], threading.Event()
    t0 = time.perf_counter()

    def sample():
        with c.cv:
            sender = (round(time.perf_counter() - t0, 5), c.peer_rwnd,
                      c.snd_next - c.snd_base, c.stats["acked"])
        with s.cv:
            trace.append((*sender, s._rwnd()))

    def sampler():
        while not stop.is_set():
            sample()
            time.sleep(0.003)

    def reader():
        for i in range(60):
            if s.recv(timeout=30) != bytes([i]) * 100:
                raise RuntimeError("流量控制实验中出现交付错误")
            if 15 <= i < 45:
                time.sleep(.08)

    from concurrent.futures import ThreadPoolExecutor
    with ThreadPoolExecutor(max_workers=2) as workers:
        sampling = workers.submit(sampler)
        reading = workers.submit(reader)
        try:
            for i in range(60):
                c.send(bytes([i]) * 100)
            st = c.confirmed_stats(30)
            reading.result()
        finally:
            stop.set()
        sampling.result()
    # 两次周期采样之间也可能收到最后一份 ACK。在线程退出后实测一次终态，
    # 保留真实时刻及窗口值，避免时序图比确认统计少最后一段。
    sample()
    c.close(2)
    print(f"  flow control: rwnd=0 events={st.get('rwnd_zero', 0)} probes={st.get('probe', 0)} "
          f"ACK {st['acked']}/{st['data_tx']} in_flight={trace[-1][2]}")
    return trace, st


def main():
    print("[a] window size")
    w, trials = exp_window()
    print("[b] noise")
    n = exp_noise()
    print("[c] flow control")
    trace, st = exp_flow()
    save_results(w, trials, n, trace, st)


def save_results(w, trials, n, trace, st):
    tr = np.array(trace)
    with open(os.path.join(DATA_DIR, "transport.json"), "w", encoding="utf-8") as f:
        json.dump({"window": w, "window_trials": trials, "noise": n, "flow": trace, "flow_stats": st,
                   "flow_columns": ["time_s", "peer_rwnd", "inflight", "acked", "receiver_rwnd"]}, f, indent=1)

    fig, ax = plt.subplots(1, 3, figsize=(15, 4.3))
    ax[0].plot([r["window"] for r in w], [r["goodput"] / 1e3 for r in w], "o-", color=COLORS[0])
    ax[0].set_xscale("log", base=2)
    ax[0].set_xlabel("sender window (segments)")
    ax[0].set_ylabel("goodput (kb/s)")
    ax[0].set_title("Sliding window vs stop-and-wait\n(8 KB, 2 hops, median of 3 runs, 10 ms latency/link)")
    ax[0].annotate("stop-and-wait", (1, w[0]["goodput"] / 1e3), textcoords="offset points", xytext=(5, 10))

    for c, cod in zip([COLORS[1], COLORS[0]], (False, True)):
        rr = [r for r in n if r["coding"] == cod]
        ax[1].plot([r["noise"] for r in rr], [r["retx"] / r["segments"] for r in rr], "o-", color=c,
                   label=f"retx / segment, {'Hamming(7,4)' if cod else 'no coding'}")
    ax[1].set_xlabel("Cable noise_level")
    ax[1].set_ylabel("retransmissions per segment")
    ax[1].set_title("Reliable transfer of 12 KB under noise\n(verified deliveries)")
    ax[1].legend(fontsize=8)

    ax[2].step(tr[:, 0], tr[:, 1], where="post", color=COLORS[1], label="advertised rwnd (receiver)")
    ax[2].step(tr[:, 0], tr[:, 2], where="post", color=COLORS[0], label="segments in flight (sender)")
    a2 = ax[2].twinx()
    a2.plot(tr[:, 0], tr[:, 3], color=COLORS[2], lw=1)
    a2.set_ylabel("cumulative ACKed segments", color=COLORS[2])
    a2.grid(False)
    ax[2].set_xlabel("time (s)")
    ax[2].set_ylabel("segments")
    ax[2].set_title("Flow control: receiver app slows down (messages 16-45)")
    ax[2].legend(fontsize=8, loc="upper right")
    save(fig, "l3_transport.png")


if __name__ == "__main__":
    main()
