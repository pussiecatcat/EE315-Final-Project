"""
实验 6：无线信道与多天线技术
  (a) 瑞利衰落下 BPSK 误码率：AWGN / SISO / 1x2 MRC / 1x4 MRC / 2x1 MRT 波束成形 / 2x2 特征波束成形 / 2x2 空间复用 ZF
  (b) MIMO 遍历容量 vs SNR
  (c) 接入网络协议栈：A--B 链路换成瑞利块衰落 + N_r 支路 MRC（DiversityCable），
      经完整的 PHY/MAC 收发 128 字节帧，统计不同噪声下的帧交付率；并用传输层传 20 KB 比较完成时间
"""
import functools
import json
import threading
import time
from common import *  # noqa

from cable import Cable
from netsim.network import build_p2p
from netsim.transport import TransportLayer
from netsim.utils import Log
from netsim.wireless import DiversityCable, ber_scheme, ergodic_capacity

Log.quiet()

SCHEMES = [("awgn", "AWGN (no fading)"), ("siso", "SISO Rayleigh"), ("mrc2", "1x2 SIMO, MRC combining"),
           ("mrt2", "2x1 MISO, MRT beamforming"), ("mrc4", "1x4 SIMO, MRC"),
           ("eig2x2", "2x2 eigen-beamforming (SVD)"), ("smux2x2_zf", "2x2 spatial multiplexing, ZF (2x rate)")]


def main():
    snr = np.arange(0, 26, 2.5)
    fig, ax = plt.subplots(1, 2, figsize=(12, 4.5))
    for c, (k, lab) in zip(COLORS, SCHEMES):
        b = [ber_scheme(k, s, n_blocks=6000) for s in snr]
        print(f"  {k:<11}" + " ".join(f"{x:.1e}" for x in b))
        ax[0].semilogy(snr, np.where(np.array(b) > 0, b, np.nan), "o-", ms=3, color=c, label=lab)
    ax[0].set_ylim(1e-5, 0.5)
    ax[0].set_xlabel("average SNR per receive antenna (dB)")
    ax[0].set_ylabel("BER (BPSK)")
    ax[0].set_title("Diversity & beamforming over Rayleigh fading")
    ax[0].legend(fontsize=7.5)
    s2 = np.arange(0, 31, 3)
    for c, (nt, nr) in zip(COLORS, [(1, 1), (1, 2), (2, 2), (4, 4)]):
        ax[1].plot(s2, [ergodic_capacity(nt, nr, s, trials=600) for s in s2], "o-", ms=3, color=c, label=f"{nt}x{nr}")
    ax[1].set_xlabel("SNR (dB)")
    ax[1].set_ylabel("ergodic capacity (bit/s/Hz)")
    ax[1].set_title("MIMO capacity  log2 det(I + SNR/Nt · HH^H)")
    ax[1].legend()
    save(fig, "l3_wireless.png")


def network_part():
    """无线链路接入 Host/MAC/PHY：比较 AWGN Cable 与瑞利衰落 1/2/4 支路 MRC 的帧交付率"""
    np.random.seed(11)
    noises = [0.1, 0.2, 0.3, 0.4, 0.5, 0.6, 0.7]
    kinds = [("AWGN Cable", Cable), ("Rayleigh 1 rx", functools.partial(DiversityCable, n_rx=1)),
             ("Rayleigh 2 rx MRC", functools.partial(DiversityCable, n_rx=2)),
             ("Rayleigh 4 rx MRC", functools.partial(DiversityCable, n_rx=4))]
    res = {k: [] for k, _ in kinds}
    for n in noises:
        for name, cls in kinds:
            net = build_p2p(cable_cls=cls, noise_level=n).start()
            for i in range(150):
                net.hosts["A"].send(0x0B, bytes([i % 256]) * 128)
            got = 0
            while net.hosts["B"].recv(0.4) is not None:
                got += 1
            res[name].append(got / 150)
            net.stop()
        print(f"  noise={n}: " + "  ".join(f"{k}={res[k][-1]:.2f}" for k, _ in kinds))
    tr = {}
    for name, cls in kinds[1:]:
        net = build_p2p(cable_cls=cls, noise_level=0.4).start()
        ta, tb = TransportLayer(net.hosts["A"]), TransportLayer(net.hosts["B"])
        lis = tb.listen(9)
        c = ta.connect(0x0B, 9)
        s = lis.accept(3)
        data = np.random.default_rng(1).integers(0, 256, 20000, dtype=np.uint8).tobytes()
        t0 = time.time()
        threading.Thread(target=c.send, args=(data,), daemon=True).start()
        ok = s.recv(60) == data
        tr[name] = {"ok": ok, "time": time.time() - t0, "retx": c.stats.get("retx", 0), "segments": c.stats.get("data_tx", 0)}
        print(f"  传输层 20KB noise=0.4 {name}: 正确={ok} {tr[name]['time']:.2f}s retx={tr[name]['retx']}")
        c.close(2)
        net.stop()
    with open(os.path.join(DATA_DIR, "wireless_net.json"), "w") as f:
        json.dump({"noises": noises, "delivery": res, "transport": tr}, f, indent=1)
    fig, ax = plt.subplots(figsize=(6, 4))
    for c, (k, _) in zip(COLORS, kinds):
        ax.plot(noises, res[k], "o-", color=c, label=k)
    ax.set_xlabel("Cable noise_level")
    ax.set_ylabel("frame delivery ratio (128 B, through PHY/MAC)")
    ax.set_title("Wireless link inside the network stack")
    ax.legend()
    save(fig, "l3_wireless_net.png")


if __name__ == "__main__":
    main()
    network_part()
