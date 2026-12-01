"""
实验 2：不同噪声下系统实际传输速率 vs 香农容量 C = B log2(1+SNR)

- 每个采样点是一个实数自由度，采样率 fs => 信道带宽 B = fs/2（奈奎斯特）
- SNR 用 Cable.get_signal_stats() 测得的每采样点信噪比
- 对每个噪声水平，尝试 {BPSK,QPSK,16QAM} x {sps=32,16,8,4} x {有/无 Hamming 编码} 共 24 种配置，
  真实发送 MAC 帧（含前导码/PHY头/CRC），统计成功交付的有效载荷比特 / 占用信道时间 = 有效速率 (goodput)
- 取各配置最大值 = "自适应调制编码" 能达到的速率，与香农容量比较
"""
import json

from common import *  # noqa

from cable import Cable
from netsim.mac import Frame
from netsim.phy import PhyConfig, PhyLayer

FS = 1e6
PAYLOAD = 128
N_FRAMES = 25
MODS = ["bpsk", "qpsk", "qam16"]
SPS = [32, 16, 8, 4]


def measure_snr(noise, rng):
    c = Cable(noise_level=noise)
    p = PhyLayer(PhyConfig(sps=16))
    c.transmit(p.modem("bpsk").modulate(rng.integers(0, 2, 4000, dtype=np.uint8)))
    return c.get_signal_stats()["snr_db"]


def goodput(noise, mod, sps, coding, rng):
    p = PhyLayer(PhyConfig(sps=sps, fs=FS, max_idle=16), rng=rng)
    ok = samples = 0
    for _ in range(N_FRAMES):
        payload = bytes(rng.integers(0, 256, PAYLOAD, dtype=np.uint8))
        raw = Frame(2, 1, 1, 0, 0, 1, payload).to_bytes()
        sig = p.transmit_frame(raw, mod, coding)
        samples += sig.size
        r = p.receive_frame(Cable(noise_level=noise).transmit(sig))
        f = Frame.from_bytes(r.data) if r.data else None
        ok += f is not None and f.payload == payload
    return ok * PAYLOAD * 8 / (samples / FS), ok / N_FRAMES


def main():
    rng = np.random.default_rng(7)
    noises = [0.03, 0.05, 0.08, 0.12, 0.18, 0.25, 0.35, 0.5, 0.7, 1.0, 1.4, 2.0]
    rows = []
    for n in noises:
        snr_db = measure_snr(n, rng)
        best, cfgs = (0, "none"), {}
        for mod in MODS:
            for sps in SPS:
                for cod in (False, True):
                    g, fsr = goodput(n, mod, sps, cod, rng)
                    cfgs[f"{mod}/sps{sps}/{'H74' if cod else 'raw'}"] = g
                    if g > best[0]:
                        best = (g, f"{mod}/sps{sps}/{'H74' if cod else 'raw'}")
        cap = FS / 2 * np.log2(1 + 10 ** (snr_db / 10))
        rows.append({"noise": n, "snr_db": snr_db, "capacity": cap, "best": best[0], "best_cfg": best[1],
                     "cfgs": cfgs})
        print(f"  noise={n:<5} SNR={snr_db:6.2f}dB  C={cap / 1e3:8.1f} kb/s  best={best[0] / 1e3:7.1f} kb/s "
              f"({best[1]}, {best[0] / cap * 100:.0f}% of C)")
    with open(os.path.join(DATA_DIR, "shannon.json"), "w") as f:
        json.dump(rows, f, indent=1)

    snr = np.array([r["snr_db"] for r in rows])
    fig, ax = plt.subplots(1, 2, figsize=(12, 4.6))
    x = np.linspace(snr.min() - 1, snr.max() + 1, 200)
    ax[0].plot(x, FS / 2 * np.log2(1 + 10 ** (x / 10)) / 1e3, "k-", lw=2, label="Shannon  C = B·log2(1+SNR), B = fs/2")
    for c, key in zip(COLORS, ["bpsk/sps16/raw", "bpsk/sps4/H74", "qpsk/sps4/raw", "qam16/sps8/raw", "qam16/sps4/raw"]):
        ax[0].plot(snr, [r["cfgs"][key] / 1e3 or np.nan for r in rows], "o--", color=c, ms=3, lw=1, label=key)
    ax[0].plot(snr, [r["best"] / 1e3 or np.nan for r in rows], "s-", color=COLORS[6], lw=2, ms=5, label="adaptive (best of 24 configs)")
    ax[0].set_yscale("log")
    ax[0].set_ylim(8, 8000)
    ax[0].set_xlabel("measured SNR per sample (dB)")
    ax[0].set_ylabel("rate (kb/s)")
    ax[0].set_title("Measured goodput vs Shannon capacity  (fs = 1 MHz)")
    ax[0].legend(fontsize=7.5, loc="lower right")
    for r in rows[::2]:
        ax[0].annotate(f"σ={r['noise']}", (r["snr_db"], r["capacity"] / 1e3), textcoords="offset points",
                       xytext=(0, 6), fontsize=7, ha="center")
    ax[1].bar(range(len(rows)), [r["best"] / r["capacity"] * 100 for r in rows], color=COLORS[0])
    ax[1].set_xticks(range(len(rows)))
    ax[1].set_xticklabels([f"{r['snr_db']:.0f}dB" for r in rows], rotation=45)
    for i, r in enumerate(rows):
        ax[1].text(i, r["best"] / r["capacity"] * 100 + 1, r["best_cfg"].replace("/", "\n"), ha="center", fontsize=6)
    ax[1].set_ylabel("best goodput / capacity (%)")
    ax[1].set_title("Efficiency of the adaptive scheme (label = chosen config)")
    ax[1].set_ylim(0, 100)
    save(fig, "l1_shannon.png")


if __name__ == "__main__":
    main()
