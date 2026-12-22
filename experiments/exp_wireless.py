"""
实验 6：无线信道与多天线技术
  (a) 瑞利衰落下 BPSK 误码率：AWGN / SISO / 1x2 MRC / 1x4 MRC / 2x1 MRT 波束成形 / 2x2 特征波束成形 / 2x2 空间复用 ZF
  (b) MIMO 遍历容量 vs SNR
  (c) 三主机星型交换网络 H1 → SW → H3，比较单支路、MRC 和 2×2 单流 SVD 波束成形。
      比较 128 B 载荷交付率和 20 KB 可靠传输，空间复用与遍历容量单独在符号级测量。
"""
import functools
import json
import time
from common import *  # noqa

from cable import Cable
from netsim.network import build_star
from netsim.transport import TransportLayer
from netsim.utils import Log
from netsim.wireless import DiversityCable, EigenBeamformingCable, ber_scheme, ergodic_capacity

Log.quiet()

SCHEMES = [("awgn", "AWGN (no fading)"), ("siso", "SISO Rayleigh"), ("mrc2", "1x2 SIMO, MRC combining"),
           ("mrt2", "2x1 MISO, MRT beamforming"), ("mrc4", "1x4 SIMO, MRC"),
           ("eig2x2", "2x2 eigen-beamforming (SVD)"), ("smux2x2_zf", "2x2 spatial multiplexing, ZF (2x rate)")]


def main():
    snr = np.arange(0, 26, 2.5)
    bers, capacities = {}, {}
    fig, ax = plt.subplots(1, 2, figsize=(12, 4.5))
    for c, (k, lab) in zip(COLORS, SCHEMES):
        b = [ber_scheme(k, s, n_blocks=6000) for s in snr]
        bers[k] = b
        print(f"  {k:<11}" + " ".join(f"{x:.1e}" for x in b))
        ax[0].semilogy(snr, np.where(np.array(b) > 0, b, np.nan), "o-", ms=3, color=c, label=lab)
    ax[0].set_ylim(1e-5, 0.5)
    ax[0].set_xlabel("average SNR per receive antenna (dB)")
    ax[0].set_ylabel("BER (BPSK)")
    ax[0].set_title("Diversity & beamforming over Rayleigh fading")
    ax[0].legend(fontsize=7.5)
    s2 = np.arange(0, 31, 3)
    for c, (nt, nr) in zip(COLORS, [(1, 1), (1, 2), (2, 2), (4, 4)]):
        key = f"{nt}x{nr}"
        capacities[key] = [float(ergodic_capacity(nt, nr, s, trials=600)) for s in s2]
        ax[1].plot(s2, capacities[key], "o-", ms=3, color=c, label=key)
    with open(os.path.join(DATA_DIR, "wireless.json"), "w", encoding="utf-8") as f:
        json.dump({"snr_db": snr.tolist(), "ber": bers, "blocks": 6000, "symbols_per_block": 64,
                   "capacity_snr_db": s2.tolist(), "capacity": capacities, "capacity_trials": 600},
                  f, indent=1, allow_nan=False)
    ax[1].set_xlabel("SNR (dB)")
    ax[1].set_ylabel("ergodic capacity (bit/s/Hz)")
    ax[1].set_title("MIMO capacity  log2 det(I + SNR/Nt · HH^H)")
    ax[1].legend()
    save(fig, "l3_wireless.png")


KINDS = [("AWGN Cable", Cable),
         ("Rayleigh 1 rx", functools.partial(DiversityCable, n_rx=1)),
         ("Rayleigh 2 rx MRC", functools.partial(DiversityCable, n_rx=2)),
         ("Rayleigh 4 rx MRC", functools.partial(DiversityCable, n_rx=4)),
         ("2x2 SVD", EigenBeamformingCable)]


def frame_trial(cls, noise, frames=150):
    net = build_star(3, cable_cls=cls, noise_level=noise).start()
    try:
        packets = {i.to_bytes(2, "big") + bytes([i % 256]) * 126 for i in range(frames)}
        for msg in sorted(packets):
            net["H1"].send(3, msg)
        net.drain_star()
        got = set()
        while (record := net["H3"].recv(0)) is not None:
            src, msg = record
            if src != 1 or msg not in packets or msg in got:
                raise RuntimeError("无线链路出现错误来源、内容不符或重复交付")
            got.add(msg)
        if net["H2"].recv(0) is not None:
            raise RuntimeError("非目标主机收到单播消息")
        sw = net["SW"]
        if sw.stats["queue_drop"]:
            raise RuntimeError("输出队列丢帧，无法隔离衰落影响")
        down = sw.ports[2].tx_wire.stats["bursts"]
        if not (len(got) <= down <= frames and down + sw.stats["rx_error"] == frames):
            raise RuntimeError("上行与下行的帧计数不一致")
        return {"frames": frames, "verified": len(got), "uplink_bad": sw.stats["rx_error"],
                "forwarded_to_dst": down, "downlink_bad": down - len(got), "delivery": len(got) / frames}
    finally:
        net.stop()


def file_trial(cls, noise=.4):
    net = build_star(3, cable_cls=cls, noise_level=noise).start()
    try:
        listener = TransportLayer(net["H3"]).listen(9)
        c = TransportLayer(net["H1"]).connect(3, 9, timeout=20)
        s = listener.accept(3)
        data = np.random.default_rng(1).bytes(20000)
        start = time.perf_counter()
        c.send(data, timeout=120)
        got = s.recv(timeout=120)
        dt = time.perf_counter() - start
        if data != got:
            raise RuntimeError("无线传输内容不一致")
        st = c.confirmed_stats(30)
        ack_wait = time.perf_counter() - start - dt
        row = {"ok": True, "bytes": len(data), "time": dt, "noise": noise,
               "retx": st.get("retx", 0), "segments": st["data_tx"],
               "acked": st["acked"], "ack_wait_s": ack_wait,
               "fwd_to_dst": net["SW"].ports[2].tx_wire.stats["bursts"]}
        c.close()
        return row
    finally:
        net.stop()


def network_part():
    """星型网络 H1 → SW → H3，全程用相同的无线配置，H2 验证非目标过滤。"""
    seed_simulation(11)
    noises = [.1, .2, .3, .4, .5, .6, .7]
    res = {k: [] for k, _ in KINDS}
    frame_rows = []
    for n in noises:
        for name, cls in KINDS:
            row = frame_trial(cls, n)
            frame_rows.append(dict(row, scheme=name, noise=n))
            res[name].append(row["delivery"])
        print(f"  noise={n}: " + "  ".join(f"{k}={res[k][-1]:.2f}" for k, _ in KINDS))
    tr = {}
    for name, cls in KINDS[1:]:
        tr[name] = file_trial(cls)
        print(f"  H1 -> SW -> H3, 20 KB, {name} {tr[name]}")
    with open(os.path.join(DATA_DIR, "wireless_net.json"), "w", encoding="utf-8") as f:
        json.dump({"topology": "H1 -> SW -> H3 (3-host star)", "seed": 11, "noises": noises,
                   "delivery": res, "frame_trials": frame_rows, "transport": tr}, f, indent=1, allow_nan=False)
    fig, ax = plt.subplots(figsize=(6, 4))
    for c, (k, _) in zip(COLORS, KINDS):
        ax.plot(noises, res[k], "o-", color=c, ms=4, label=k)
    ax.set_xlabel("Cable noise_level")
    ax.set_ylabel("end-to-end delivery (128 B payload)")
    ax.set_title("H1 → switch → H3, two wireless links")
    ax.set_ylim(-.04, 1.08)
    ax.legend(fontsize=8, loc="lower left")
    save(fig, "l3_wireless_net.png")


if __name__ == "__main__":
    main()
    network_part()
