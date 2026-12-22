"""
实验 1：多种调制方式（ASK/FSK/BPSK/QPSK/16QAM）性能对比
  (a) 波形：同一段比特在 5 种调制下的发送/接收波形
  (b) BER vs Eb/N0：仿真（真实经过 Cable）与理论曲线
  (c) BER vs noise_level：固定幅度参数 A=1（OOK 的平均功率较低）
  (d) QPSK / 16QAM 星座图
"""
import json

from common import *  # noqa

from cable import Cable
from netsim.phy import BITS_PER_SYMBOL, Modem
from netsim.utils import string_to_bits

MODS = ["ask", "fsk", "bpsk", "qpsk", "qam16"]
LABEL = {"ask": "ASK (OOK)", "fsk": "BFSK", "bpsk": "BPSK", "qpsk": "QPSK", "qam16": "16-QAM"}
AVG_E = {"ask": 0.5, "fsk": 1.0, "bpsk": 1.0, "qpsk": 1.0, "qam16": 1.0}   # 平均符号能量 (相对 A^2*sps/2)


def theory(mod, ebn0):
    if mod in ("bpsk", "qpsk"):
        return Q(np.sqrt(2 * ebn0))
    if mod in ("ask", "fsk"):
        return Q(np.sqrt(ebn0))
    if mod == "qam16":
        return 0.75 * Q(np.sqrt(0.8 * ebn0))
    raise ValueError(mod)


def sim_ber(mod, sigma, sps, rng, max_bits=300_000, min_err=300):
    m = Modem(mod, sps)
    err = tot = 0
    while tot < max_bits and err < min_err:
        bits = rng.integers(0, 2, 6000, dtype=np.uint8)
        rx = Cable(noise_level=sigma).transmit(m.modulate(bits))
        out, _ = m.demodulate(rx, gain=ATT, nbits=bits.size)
        err += int(np.sum(out != bits))
        tot += bits.size
    return err / tot


def fig_waveforms():
    bits = string_to_bits("Hi")[:16]
    fig, axes = plt.subplots(len(MODS), 1, figsize=(10, 9), sharex=True)
    for ax, mod in zip(axes, MODS):
        m = Modem(mod, 16)
        tx = m.modulate(bits)
        rx = Cable(noise_level=0.2).transmit(tx)
        ax.plot(rx, color=COLORS[1], lw=0.6, alpha=0.7, label="RX (after Cable, noise=0.2)")
        ax.plot(tx, color=COLORS[0], lw=1.0, label="TX")
        ax.set_ylabel(LABEL[mod])
        k = BITS_PER_SYMBOL[mod]
        for i in range(0, bits.size, k):
            ax.axvline(i // k * 16, color="k", lw=0.3, alpha=0.3)
            ax.text(i // k * 16 + 1, 1.25, "".join(str(b) for b in bits[i:i + k]), fontsize=7)
        ax.set_ylim(-1.6, 1.8)
    axes[0].legend(loc="lower center", bbox_to_anchor=(0.5, 1.15), ncol=2, fontsize=8)
    axes[-1].set_xlabel("sample index  (16 samples / symbol)")
    fig.suptitle('Modulated waveforms of the bit string "Hi" (first 16 bits)')
    save(fig, "l1_waveforms.png")


def fig_ber(rng):
    sps = 8
    ebn0_db = np.arange(0, 15, 1.0)
    fig, ax = plt.subplots(1, 2, figsize=(12, 4.6))
    res = {}
    for c, mod in zip(COLORS, MODS):
        k = BITS_PER_SYMBOL[mod]
        es = (ATT ** 2) * sps / 2 * AVG_E[mod]          # 每符号接收能量
        eb = es / k
        sims = []
        for e in ebn0_db:
            ebn0 = 10 ** (e / 10)
            sigma = np.sqrt(eb / (2 * ebn0))            # 每采样噪声方差 = N0/2
            sims.append(sim_ber(mod, sigma, sps, rng))
        res[mod] = sims
        x = np.linspace(0, 14, 200)
        ax[0].semilogy(x, theory(mod, 10 ** (x / 10)), color=c, lw=1)
        ax[0].semilogy(ebn0_db, np.where(np.array(sims) > 0, sims, np.nan), "o", color=c, ms=4, label=LABEL[mod])
        print(f"  {mod:6s} BER@EbN0=" + " ".join(f"{e:.0f}:{b:.1e}" for e, b in zip(ebn0_db, sims)))
    ax[0].set_ylim(1e-5, 0.6)
    ax[0].set_xlabel("Eb/N0 (dB)")
    ax[0].set_ylabel("Bit error rate")
    ax[0].set_title("BER vs Eb/N0\n(markers: simulated through Cable, lines: theory)")
    ax[0].legend()

    # BER vs noise_level（相同幅度参数 A=1、相同 sps=16）
    noise = np.array([0.3, 0.5, 0.7, 0.9, 1.1, 1.3, 1.6, 2.0])
    fixed = {}
    for c, mod in zip(COLORS, MODS):
        b = [sim_ber(mod, s, 16, rng, max_bits=120_000, min_err=150) for s in noise]
        fixed[mod] = b
        ax[1].semilogy(noise, np.where(np.array(b) > 0, b, np.nan), "o-", color=c, ms=4, label=LABEL[mod])
    ax[1].set_xlabel("Cable noise_level (σ per sample)")
    ax[1].set_ylabel("Bit error rate")
    ax[1].set_title("BER vs Cable noise_level\n(same amplitude A=1, 16 samples/symbol)")
    ax[1].set_ylim(1e-6, 0.6)
    ax[1].legend()
    save(fig, "l3_modulation_ber.png")
    with open(os.path.join(DATA_DIR, "modulation.json"), "w", encoding="utf-8") as f:
        json.dump({"seed": SEED, "ebn0_db": ebn0_db.tolist(), "ber": res,
                   "noise": noise.tolist(), "ber_noise": fixed}, f, indent=1, allow_nan=False)
    return res


def fig_constellation():
    from netsim.phy import PhyConfig, PhyLayer
    fig, ax = plt.subplots(1, 2, figsize=(8, 4))
    for a, mod, sig in zip(ax, ["qpsk", "qam16"], [0.5, 0.3]):
        p = PhyLayer(PhyConfig(sps=16))
        f = bytes(np.random.default_rng(1).integers(0, 256, 400, dtype=np.uint8))
        r = p.receive_frame(Cable(noise_level=sig).transmit(p.transmit_frame(f, mod)))
        s = r.soft
        a.scatter(s.real, s.imag, s=3, alpha=0.4, color=COLORS[0])
        a.set_aspect("equal")
        a.axhline(0, color="k", lw=0.5)
        a.axvline(0, color="k", lw=0.5)
        a.set_title(f"{LABEL[mod]} received constellation\nnoise={sig}, est. SNR={r.snr_db:.1f} dB")
    save(fig, "l3_constellation.png")


if __name__ == "__main__":
    rng = np.random.default_rng(SEED)
    fig_waveforms()
    fig_constellation()
    fig_ber(rng)
