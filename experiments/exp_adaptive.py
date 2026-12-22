"""
实验 7：链路自适应调制编码（MCS）
  (a) 门限标定：sps=16 下 6 种 MCS 在不同 SNR 的帧成功率（141 字节 MAC 帧），
      取成功率 >= 95% 的最小每采样 SNR 作为门限 -> 与 netsim/phy.py 中的 MCS_TABLE 对照
  (b) 网络实测：星型网络中用传输层传 20 KB，比较"固定 BPSK / 固定 16QAM / 固定 BPSK+Hamming / 自适应"
      在不同噪声下的完成时间与所选 MCS
"""
import json
from statistics import median
import time

from common import *  # noqa

from cable import Cable
from netsim.mac import Frame
from netsim.network import build_star
from netsim.phy import MCS_TABLE, PhyConfig, PhyLayer
from netsim.transport import ConnectionError_, TransportLayer
from netsim.utils import Log

Log.quiet()
MCS = [("qam16", False), ("qam16", True), ("qpsk", False), ("qpsk", True), ("bpsk", False), ("bpsk", True)]  # 标定全部 6 种
LAB = lambda m, c: f"{m.upper()}{'+H' if c else ''}"


def calibrate(rng, nf=120):
    noises = np.round(np.geomspace(0.08, 1.6, 22), 3)
    out = {LAB(*k): [] for k in MCS}
    snrs = []
    for n in noises:
        snr_n = []
        for m, c in MCS:
            p = PhyLayer(PhyConfig(sps=16), rng=rng)
            ok = 0
            for _ in range(nf):
                pl = bytes(rng.integers(0, 256, 128, dtype=np.uint8))
                cab = Cable(noise_level=n)
                r = p.receive_frame(cab.transmit(p.transmit_frame(Frame(2, 1, 1, 0, 0, 1, pl).to_bytes(), m, c)))
                snr_n.append(cab.get_signal_stats()["snr_db"])
                f = Frame.from_bytes(r.data) if r.data else None
                ok += f is not None and f.payload == pl
            out[LAB(m, c)].append(ok / nf)
        snrs.append(float(np.mean(snr_n)))
    thr = {}
    for k, v in out.items():
        good = [s for s, f in zip(snrs, v) if f >= 0.95]
        thr[k] = min(good) if good else None
    return noises.tolist(), snrs, out, thr


def transfer(noise, cfg, n=20000, connect_timeout=10, data_timeout=25):
    """成功时间只统计数据阶段。无论成败都记录实际阶段、耗时和每个端口的 MCS。"""
    net = build_star(2, cfg, noise_level=noise, time_scale=1.0).start()
    h1, h2 = net["H1"], net["H2"]
    ts, tc = TransportLayer(h2), TransportLayer(h1)
    lis = ts.listen(9)
    data = np.random.default_rng(0).bytes(n)
    phase, reason, c, dt = "connect", None, None, None
    start = time.perf_counter()
    data_start = None
    try:
        try:
            c = tc.connect(2, 9, timeout=connect_timeout)
            receiver = lis.accept(0)
            if receiver is None:
                raise RuntimeError("已建连但服务端未收到连接")
            phase = "data"
            data_start = time.perf_counter()
            c.send(data, timeout=data_timeout)
            remaining = max(0, data_timeout - (time.perf_counter() - data_start))
            got = receiver.recv(remaining)
            end = time.perf_counter()
            if got is None:
                reason = "connection closed"
            elif got != data:
                reason = "content mismatch"
            elif end - data_start > data_timeout:
                reason = "data deadline exceeded"
            else:
                dt, phase = end - data_start, "complete"
        except (ConnectionError_, TimeoutError) as exc:
            end = time.perf_counter()
            reason = str(exc)
        ports = [h1.nic, *net["SW"].ports, h2.nic]
        # 成功组等待最终 ACK，仍以完整消息到达为交付时刻。失败组仅保存超时现场。
        stats = c.confirmed_stats(30) if dt is not None else (dict(c.stats) if c is not None else {})
        stats["ack_wait_s"] = time.perf_counter() - end if dt is not None else None
        # 采样数包含建连和最终数据确认前的重传，排除 FIN。
        used = dict(h1.nic.mcs_used)
        stats.update(phase=phase, reason=reason, elapsed=end - start,
                     connect_s=(data_start or end) - start,
                     data_s=end - data_start if data_start else None,
                     source_samples=h1.nic.tx_wire.stats["samples"],
                     mcs_per_port={nic.owner: {LAB(*k): v for k, v in nic.mcs_used.copy().items()}
                                   for nic in ports})
        if dt is not None:
            c.close()
        return dt, used, stats
    finally:
        net.stop()


def trial(noise, name, cfg, repeat):
    seed_simulation(7 + repeat)
    dt, used, st = transfer(noise, cfg)
    row = {"noise": noise, "scheme": name, "trial": repeat + 1, "seed": 7 + repeat,
           "segments": st.get("data_tx", 0), "acked": st.get("acked", 0), "ack_wait_s": st["ack_wait_s"],
           "time": dt, "retx": st.get("retx", 0), "retx_nak": st.get("retx_NAK", 0),
           "retx_timeout": st.get("retx_超时", 0), "mcs_used": {LAB(*k): v for k, v in used.items()}}
    for key in ("phase", "reason", "elapsed", "connect_s", "data_s", "source_samples", "mcs_per_port"):
        row[key] = st[key]
    if dt is not None:
        outcome = f"{dt:.2f} s ACK {row['acked']}/{row['segments']}"
    else:
        phase = st["phase"]
        outcome = f"{phase} {st[phase + '_s']:.2f} s (total {st['elapsed']:.2f} s, {st['reason']})"
    print(f"  noise={noise} {name} trial={repeat + 1} {outcome} retx={row['retx']} H1={row['mcs_used']}")
    return row


def main():
    seed_simulation(7)
    noises, snrs, fsr, thr = calibrate(np.random.default_rng(7))
    print("  FSR>=95% calibration (dB):", thr)
    print("  MCS_TABLE:", [(t, LAB(m, c)) for t, m, c in MCS_TABLE])
    rows, runs, pairs = [], [], []
    cases = {"固定 BPSK": PhyConfig(fs=4e6), "固定 BPSK+H": PhyConfig(fs=4e6, coding=True),
             "固定 16QAM": PhyConfig(fs=4e6, modulation="qam16"), "自适应": PhyConfig(fs=4e6, adaptive=True)}
    for noise in [.1, .3, .6, .9]:
        for k in range(3 if noise == .1 else 1):
            names = list(cases)   # 低噪声下四种方案均测三次，交替先后顺序
            if k % 2:
                names.reverse()
            group = {name: trial(noise, name, cases[name], k) for name in names}
            runs.extend(group.values())
            if noise == .1:
                fixed, auto = group["固定 BPSK"], group["自适应"]
                if not fixed["time"] or not auto["time"]:
                    raise RuntimeError("低噪声配对实验未完成")
                pairs.append({"trial": k + 1, "speedup": fixed["time"] / auto["time"],
                              "sample_saving": 1 - auto["source_samples"] / fixed["source_samples"]})
        for name in cases:
            trials = [r for r in runs if r["noise"] == noise and r["scheme"] == name]
            rows.append(sorted(trials, key=lambda r: r["time"] or float("inf"))[len(trials) // 2])
    with open(os.path.join(DATA_DIR, "adaptive.json"), "w", encoding="utf-8") as f:
        json.dump({"noises": noises, "snr_db": snrs, "fsr": fsr, "threshold": thr,
                   "frame_bytes": len(Frame(2, 1, 1, 0, 0, 1, bytes(128)).to_bytes()),
                   "transfer": rows, "trials": runs, "pairs": pairs, "connect_timeout": 10, "data_timeout": 25,
                   "median_speedup": median(p["speedup"] for p in pairs),
                   "median_sample_saving": median(p["sample_saving"] for p in pairs)},
                  f, indent=1, ensure_ascii=False, allow_nan=False)

    plot()


EN = {"固定 BPSK": "fixed BPSK", "固定 BPSK+H": "fixed BPSK+Hamming", "固定 16QAM": "fixed 16QAM", "自适应": "adaptive"}


def plot():
    """只根据 results/adaptive.json 画图（不重跑实验）"""
    with open(os.path.join(DATA_DIR, "adaptive.json"), encoding="utf-8") as f:
        d = json.load(f)
    snrs, fsr, thr, rows = d["snr_db"], d["fsr"], d["threshold"], d["transfer"]
    noises = sorted({r["noise"] for r in rows})
    fig, ax = plt.subplots(1, 2, figsize=(12, 4.3))
    for c, k in zip(COLORS, fsr):
        ax[0].plot(snrs, fsr[k], "o-", ms=3, color=c, label=f"{k} (thr {thr[k]:+.1f} dB)" if thr[k] is not None else k)
    ax[0].axhline(0.95, color="k", lw=0.6, ls=":")
    ax[0].set_xlabel("measured SNR per sample (dB)")
    ax[0].set_ylabel(f"frame success rate ({d['frame_bytes']} B)")
    ax[0].set_title("MCS calibration (sps=16)")
    ax[0].legend(fontsize=8)
    x = np.arange(len(noises))
    for i, (c, n) in enumerate(zip(COLORS, EN)):
        t = [next(r["time"] for r in rows if r["noise"] == nz and r["scheme"] == n) for nz in noises]
        ax[1].bar(x + (i - 1.5) * 0.2, [v if v else 0 for v in t], 0.2, color=c, label=EN[n])
        for xi, v in zip(x, t):
            if not v:
                stage = next(r["phase"] for r in rows if r["scheme"] == n and r["noise"] == noises[xi])
                ax[1].text(xi + (i - 1.5) * 0.2, 0.03, "C" if stage == "connect" else "D", ha="center", color=c, fontsize=10)
    ax[1].set_xticks(x)
    ax[1].set_xticklabels([str(n) for n in noises])
    ax[1].set_xlabel("Cable noise_level")
    ax[1].set_ylabel("time to transfer 20 KB (s)")
    ax[1].set_title("Failure stage: C = connection, D = data")
    ax[1].legend(fontsize=8)
    save(fig, "l3_adaptive.png")


if __name__ == "__main__":
    main()
