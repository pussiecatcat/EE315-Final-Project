"""
实验 3：信道编码 Hamming(7,4) 性能测试
  (a) 对相同信息位，比较译码前后的 BER、原有错误纠正比例及新增错误
  (b) 有/无编码的帧成功率（PHY+MAC 真实帧，CRC 判定）
  (c) 有/无编码的有效传输速率
"""
import json

from common import *  # noqa

from cable import Cable
from netsim.coding import hamming74_decode, hamming74_encode, hamming74_metrics
from netsim.mac import Frame
from netsim.phy import Modem, PhyConfig, PhyLayer

FS = 1e6
SPS = 16


def bit_level(noises, rng, nbits=200_000):
    m = Modem("bpsk", SPS)
    out = []
    for n in noises:
        info = rng.integers(0, 2, nbits, dtype=np.uint8)
        # 无编码
        rx, _ = m.demodulate(Cable(noise_level=n).transmit(m.modulate(info)), gain=ATT)
        ber_unc = np.mean(rx != info)
        # 编码
        code = hamming74_encode(info)
        rxc, _ = m.demodulate(Cable(noise_level=n).transmit(m.modulate(code)), gain=ATT)
        raw_err = int(np.sum(rxc != code))
        dec, flips = hamming74_decode(rxc)
        row = hamming74_metrics(info, rxc, dec)
        row.update(noise=n, ber_uncoded=ber_unc, ber_channel=raw_err / code.size,
                   raw_err=raw_err, decoder_flips=flips)
        out.append(row)
        rate = f"{row['correct_rate']:.2%}" if row["correct_rate"] is not None else "N/A"
        print(f"  noise={n:.2f} BER unc={ber_unc:.2e} before={row['ber_before']:.2e} "
              f"after={row['ber_decoded']:.2e} corrected={rate} new={row['introduced_info']}")
    return out


def frame_level(noises, rng, nf=150):
    out = []
    for n in noises:
        row = {"noise": n, "frames": nf}
        for cod in (False, True):
            p = PhyLayer(PhyConfig(sps=SPS, fs=FS, max_idle=16), rng=rng)
            ok = samples = 0
            for _ in range(nf):
                pl = bytes(rng.integers(0, 256, 128, dtype=np.uint8))
                sig = p.transmit_frame(Frame(2, 1, 1, 0, 0, 1, pl).to_bytes(), "bpsk", cod)
                samples += sig.size
                r = p.receive_frame(Cable(noise_level=n).transmit(sig))
                f = Frame.from_bytes(r.data) if r.data else None
                ok += f is not None and f.payload == pl
            k = "coded" if cod else "uncoded"
            row[f"success_{k}"] = ok
            row[f"samples_{k}"] = samples
            row[f"fsr_{k}"] = ok / nf
            row[f"goodput_{k}"] = ok * 128 * 8 / (samples / FS)
        print(f"  noise={n:.2f} FSR unc={row['fsr_uncoded']:.2f} coded={row['fsr_coded']:.2f} "
              f"goodput unc={row['goodput_uncoded'] / 1e3:.1f} coded={row['goodput_coded'] / 1e3:.1f} kb/s")
        out.append(row)
    return out


def main():
    rng = np.random.default_rng(11)
    noises = np.round(np.arange(0.4, 1.45, 0.1), 2)
    bl = bit_level(noises, rng)
    fl = frame_level(noises, rng)
    with open(os.path.join(DATA_DIR, "coding.json"), "w", encoding="utf-8") as f:
        json.dump({"seed": SEED, "info_seed": 11, "fs": FS, "sps": SPS, "bit": bl, "frame": fl},
                  f, indent=1, allow_nan=False, default=float)

    fig, ax = plt.subplots(1, 3, figsize=(15.5, 4.3), gridspec_kw={"wspace": 0.42})
    ax[0].semilogy(noises, [r["ber_uncoded"] for r in bl], "o-", color=COLORS[1], label="uncoded BER")
    ax[0].semilogy(noises, [r["ber_before"] or np.nan for r in bl], "^--", color=COLORS[5], label="information bits before decoding")
    ax[0].semilogy(noises, [r["ber_decoded"] or np.nan for r in bl], "s-", color=COLORS[0], label="information bits after decoding")
    ax[0].set_xlabel("Cable noise_level")
    ax[0].set_ylabel("BER")
    ax[0].set_title("BPSK, sps=16 (zero BER omitted)")
    ax[0].legend(fontsize=7.5, loc="lower right")
    a2 = ax[0].twinx()
    a2.plot(noises, [r["correct_rate"] * 100 if r["correct_rate"] is not None else np.nan for r in bl], "d:", color=COLORS[2])
    a2.set_ylabel("initial data errors corrected (%)", color=COLORS[2])
    a2.set_ylim(0, 105)
    a2.grid(False)

    ax[1].plot(noises, [r["fsr_uncoded"] for r in fl], "o-", color=COLORS[1], label="no coding")
    ax[1].plot(noises, [r["fsr_coded"] for r in fl], "s-", color=COLORS[0], label="Hamming(7,4)")
    ax[1].set_xlabel("Cable noise_level")
    ax[1].set_ylabel("frame success rate (CRC-32 pass)")
    ax[1].set_title("Frame delivery, 128-byte payload")
    ax[1].legend()

    ax[2].plot(noises, [r["goodput_uncoded"] / 1e3 for r in fl], "o-", color=COLORS[1], label="no coding")
    ax[2].plot(noises, [r["goodput_coded"] / 1e3 for r in fl], "s-", color=COLORS[0], label="Hamming(7,4)")
    ax[2].set_xlabel("Cable noise_level")
    ax[2].set_ylabel("goodput (kb/s, fs=1MHz)")
    ax[2].set_title("Effective transmission rate")
    ax[2].legend()
    save(fig, "l3_coding.png")


if __name__ == "__main__":
    main()
