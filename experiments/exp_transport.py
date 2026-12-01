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
    ts, tc = TransportLayer(h2, rcv_buf=rcv_buf), TransportLayer(h1, window=window)
    lis = ts.listen(9)
    c = tc.connect(2, 9)
    s = lis.accept(5)
    data = np.random.default_rng(seed).integers(0, 256, nbytes, dtype=np.uint8).tobytes()
    t0 = time.time()
    threading.Thread(target=c.send, args=(data,), daemon=True).start()
    got = s.recv(timeout=300)
    dt = time.time() - t0
    st = dict(c.stats)
    c.close(2)
    net.stop()
    assert got == data
    return {"time": dt, "goodput": nbytes * 8 / dt, "segments": st.get("data_tx", 0),
            "retx": st.get("retx", 0), "retx_nak": st.get("retx_NAK", 0), "retx_to": st.get("retx_超时", 0)}


def exp_window():
    rows = []
    for w in [1, 2, 4, 8, 16, 32]:
        r = transfer(8000, w, noise=0.1, time_scale=1.0, latency=0.01)
        r["window"] = w
        rows.append(r)
        print(f"  window={w:<3} time={r['time']:.2f}s goodput={r['goodput'] / 1e3:.1f} kb/s retx={r['retx']}")
    return rows


def exp_noise():
    rows = []
    for n in [0.2, 0.4, 0.5, 0.6, 0.7, 0.75, 0.8, 0.9, 1.0, 1.1]:
        for cod in (False, True):
            if not cod and n > 0.8:      # 无编码时误帧率接近 100%，传输几乎停滞
                continue
            r = transfer(12000, 16, noise=n, coding=cod)
            r.update(noise=n, coding=cod)
            rows.append(r)
            print(f"  noise={n:<5} coding={cod!s:<5} time={r['time']:.2f}s segs={r['segments']} retx={r['retx']} "
                  f"(NAK {r['retx_nak']}, timeout {r['retx_to']})")
    return rows


def exp_flow():
    cfg = PhyConfig(sps=16, fs=4e6)
    net = build_star(2, cfg, noise_level=0.1, time_scale=1.0, latency=0.005).start()
    h1, h2 = net.hosts["H1"], net.hosts["H2"]
    ts, tc = TransportLayer(h2, rcv_buf=8), TransportLayer(h1, window=16)
    lis = ts.listen(9)
    c = tc.connect(2, 9)
    s = lis.accept(5)
    trace, stop = [], threading.Event()
    t0 = time.time()

    def sampler():
        while not stop.is_set():
            trace.append((time.time() - t0, c.peer_rwnd, c.snd_next - c.snd_base, c.stats["acked"], s._rwnd()))
            time.sleep(0.003)

    def reader():
        for i in range(60):
            s.recv(timeout=30)
            time.sleep(0.08 if 15 <= i < 45 else 0.0)   # 中间一段应用读取变慢

    threading.Thread(target=sampler, daemon=True).start()
    rd = threading.Thread(target=reader)
    rd.start()
    for i in range(60):
        c.send(bytes([i]) * 100)
    c.flush(30)
    rd.join()
    stop.set()
    st = dict(c.stats)
    c.close(2)
    net.stop()
    print(f"  flow control: rwnd=0 events={st.get('rwnd_zero', 0)} probes={st.get('probe', 0)}")
    return trace


def main():
    print("[a] window size")
    w = exp_window()
    print("[b] noise")
    n = exp_noise()
    print("[c] flow control")
    tr = np.array(exp_flow())
    with open(os.path.join(DATA_DIR, "transport.json"), "w") as f:
        json.dump({"window": w, "noise": n}, f, indent=1)

    fig, ax = plt.subplots(1, 3, figsize=(15, 4.3))
    ax[0].plot([r["window"] for r in w], [r["goodput"] / 1e3 for r in w], "o-", color=COLORS[0])
    ax[0].set_xscale("log", base=2)
    ax[0].set_xlabel("sender window (segments)")
    ax[0].set_ylabel("goodput (kb/s)")
    ax[0].set_title("Sliding window vs stop-and-wait\n(8 KB, 2 hops, tx delay 4.5 ms/frame, 10 ms latency/link)")
    ax[0].annotate("stop-and-wait", (1, w[0]["goodput"] / 1e3), textcoords="offset points", xytext=(5, 10))

    for c, cod in zip([COLORS[1], COLORS[0]], (False, True)):
        rr = [r for r in n if r["coding"] == cod]
        ax[1].plot([r["noise"] for r in rr], [r["retx"] / r["segments"] for r in rr], "o-", color=c,
                   label=f"retx / segment, {'Hamming(7,4)' if cod else 'no coding'}")
    ax[1].set_xlabel("Cable noise_level")
    ax[1].set_ylabel("retransmissions per segment")
    ax[1].set_title("Reliable transfer of 12 KB under noise\n(always delivered intact)")
    ax[1].legend(fontsize=8)

    ax[2].step(tr[:, 0], tr[:, 1], where="post", color=COLORS[1], label="advertised rwnd (receiver)")
    ax[2].step(tr[:, 0], tr[:, 2], where="post", color=COLORS[0], label="segments in flight (sender)")
    a2 = ax[2].twinx()
    a2.plot(tr[:, 0], tr[:, 3], color=COLORS[2], lw=1)
    a2.set_ylabel("cumulative ACKed segments", color=COLORS[2])
    a2.grid(False)
    ax[2].set_xlabel("time (s)")
    ax[2].set_ylabel("segments")
    ax[2].set_title("Flow control: receiver app slows down (msgs 15-45)")
    ax[2].legend(fontsize=8, loc="upper right")
    save(fig, "l3_transport.png")


if __name__ == "__main__":
    main()
