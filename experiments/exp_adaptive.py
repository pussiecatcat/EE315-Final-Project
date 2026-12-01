"""
实验 7：链路自适应调制编码（MCS）
  (a) 门限标定：sps=16 下 6 种 MCS 在不同 SNR 的帧成功率（140 字节 MAC 帧），
      取成功率 >= 95% 的最小每采样 SNR 作为门限 -> 与 netsim/phy.py 中的 MCS_TABLE 对照
  (b) 网络实测：星型网络中用传输层传 20 KB，比较"固定 BPSK / 固定 16QAM / 固定 BPSK+Hamming / 自适应"
      在不同噪声下的完成时间与所选 MCS
"""
import json
import threading
import time

from common import *  # noqa

from cable import Cable
from netsim.mac import Frame
from netsim.network import build_star
from netsim.phy import MCS_TABLE, PhyConfig, PhyLayer
from netsim.transport import TransportLayer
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


def transfer(noise, cfg, n=20000):
    net = build_star(2, cfg, noise_level=noise, time_scale=1.0).start()
    h1, h2 = net.hosts["H1"], net.hosts["H2"]
    ts, tc = TransportLayer(h2), TransportLayer(h1)
    lis = ts.listen(9)
    try:
        c = tc.connect(2, 9, timeout=10)
    except Exception:                 # 固定高阶调制在高噪声下连 SYN 都无法送达
        used = dict(h1.nic.mcs_used)
        net.stop()
        return None, used, {"retx": 0, "connect_failed": 1}
    s = lis.accept(5)
    data = np.random.default_rng(0).integers(0, 256, n, dtype=np.uint8).tobytes()
    t0 = time.time()
    def _send():
        try:
            c.send(data, timeout=25)
        except Exception:
            pass
    threading.Thread(target=_send, daemon=True).start()
    try:
        got = s.recv(25)
        dt = time.time() - t0 if got == data else None
    except Exception:
        dt = None
    used = dict(h1.nic.mcs_used)
    stats = dict(c.stats)
    c.close(2)
    net.stop()
    return dt, used, stats


def main():
    np.random.seed(7)
    rng = np.random.default_rng(7)
    noises, snrs, fsr, thr = calibrate(rng)
    print("  标定门限（FSR>=95% 所需每采样 SNR, dB）:")
    for k in fsr:
        print(f"    {k:9s} {thr[k]:+.1f}" if thr[k] is not None else f"    {k:9s} 未达到")
    print("  代码中的 MCS_TABLE:", [(t, LAB(m, c)) for t, m, c in MCS_TABLE])

    rows = []
    F = 4e6
    cases = [("固定 BPSK", PhyConfig(fs=F, modulation="bpsk")), ("固定 BPSK+H", PhyConfig(fs=F, modulation="bpsk", coding=True)),
             ("固定 16QAM", PhyConfig(fs=F, modulation="qam16")), ("自适应", PhyConfig(fs=F, adaptive=True))]
    for noise in [0.1, 0.3, 0.6, 0.9]:
        for name, cfg in cases:
            dt, used, st = transfer(noise, cfg)
            top = max(used, key=used.get) if used else None
            rows.append({"noise": noise, "scheme": name, "time": dt, "retx": st.get("retx", 0),
                         "mcs_used": {LAB(*k): v for k, v in used.items()}})
            print(f"  noise={noise:<4} {name:10s} 完成={'%.2fs' % dt if dt else '失败(25s)':>9} retx={st.get('retx', 0):4d} "
                  f"主要 MCS={LAB(*top) if top else '-'}")
    with open(os.path.join(DATA_DIR, "adaptive.json"), "w") as f:
        json.dump({"noises": noises, "snr_db": snrs, "fsr": fsr, "threshold": thr, "transfer": rows}, f, indent=1)

    plot()


EN = {"固定 BPSK": "fixed BPSK", "固定 BPSK+H": "fixed BPSK+Hamming", "固定 16QAM": "fixed 16QAM", "自适应": "adaptive"}


def plot():
    """只根据 results/adaptive.json 画图（不重跑实验）"""
    with open(os.path.join(DATA_DIR, "adaptive.json")) as f:
        d = json.load(f)
    snrs, fsr, thr, rows = d["snr_db"], d["fsr"], d["threshold"], d["transfer"]
    noises = sorted({r["noise"] for r in rows})
    fig, ax = plt.subplots(1, 2, figsize=(12, 4.3))
    for c, k in zip(COLORS, fsr):
        ax[0].plot(snrs, fsr[k], "o-", ms=3, color=c, label=f"{k} (thr {thr[k]:+.1f} dB)" if thr[k] is not None else k)
    ax[0].axhline(0.95, color="k", lw=0.6, ls=":")
    ax[0].set_xlabel("measured SNR per sample (dB)")
    ax[0].set_ylabel("frame success rate (140 B)")
    ax[0].set_title("MCS calibration (sps=16)")
    ax[0].legend(fontsize=8)
    x = np.arange(len(noises))
    for i, (c, n) in enumerate(zip(COLORS, EN)):
        t = [next(r["time"] for r in rows if r["noise"] == nz and r["scheme"] == n) for nz in noises]
        ax[1].bar(x + (i - 1.5) * 0.2, [v if v else 0 for v in t], 0.2, color=c, label=EN[n])
        for xi, v in zip(x, t):
            if not v:
                ax[1].text(xi + (i - 1.5) * 0.2, 0.05, "×", ha="center", color=c, fontsize=12)
    ax[1].set_xticks(x)
    ax[1].set_xticklabels([str(n) for n in noises])
    ax[1].set_xlabel("Cable noise_level")
    ax[1].set_ylabel("time to transfer 20 KB (s)")
    ax[1].set_title("Reliable transfer: fixed vs adaptive MCS (× = failed in 25 s)")
    ax[1].legend(fontsize=8)
    save(fig, "l3_adaptive.png")


if __name__ == "__main__":
    main()
