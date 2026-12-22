"""
生成报告用插图（中文标注，按 13.8 cm 印制宽度设计，等效字号 >= 7 pt）
定量曲线直接取自 results/*.json。波形示意和星座图用固定输入绘制。
运行：python report/make_figures.py   -> report/figures/*.png
"""
import json
import os
import sys
import warnings

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "experiments"))
OUT = os.path.join(HERE, "figures")
os.makedirs(OUT, exist_ok=True)

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.patches import FancyBboxPatch
import numpy as np

# 缺字直接报错，避免交出方框
warnings.filterwarnings("error", message=".*Glyph.*missing.*")
from exp_modulation import MODS, theory

plt.rcParams.update({
    "font.sans-serif": ["Arial Unicode MS", "PingFang SC", "Microsoft YaHei", "SimHei", "Noto Sans CJK SC",
                        "Source Han Sans SC", "WenQuanYi Micro Hei"], "font.family": "sans-serif", "axes.unicode_minus": True,
    "font.size": 9, "axes.titlesize": 9.5, "legend.fontsize": 8.2, "xtick.labelsize": 8.5, "ytick.labelsize": 8.5,
    "axes.grid": True, "grid.alpha": 0.3, "axes.spines.top": False, "axes.spines.right": False,
    "legend.frameon": False, "savefig.dpi": 300, "lines.markersize": 4,
})
W = 6.3  # 英寸；以 13.8 cm (5.43 in) 插入 -> 缩放 0.86
CL = ["#2a6fdb", "#e4572e", "#17a398", "#f2a541", "#8e5cc4", "#5b6770", "#c2185b"]


def load(name):
    with open(os.path.join(ROOT, "results", name), encoding="utf-8") as f:
        return json.load(f)


def save(fig, name):
    fig.savefig(os.path.join(OUT, name), bbox_inches="tight")
    plt.close(fig)
    print("saved", name)


# ---------------------------------------------------------------- 架构与拓扑
def fig_arch():
    fig, ax = plt.subplots(figsize=(W, 2.9))
    ax.set_xlim(0, 10)
    ax.set_ylim(0, 4.6)
    ax.axis("off")
    layers = [("应用层 MFTP/1.0", "请求-响应文件传输", CL[1]), ("传输层 RTP", "选择重传·ACK/NAK·流控", CL[3]),
              ("链路层 MAC", "寻址·分片·CRC-32", CL[0]), ("物理层 PHY", "调制解调·同步·FEC", CL[2])]
    for k, side in enumerate(["H1", "H3"]):
        x0 = 0.1 if k == 0 else 6.9
        for i, (a, b, c) in enumerate(layers):
            y = 3.75 - i * 0.78
            ax.add_patch(FancyBboxPatch((x0, y), 3.0, 0.66, boxstyle="round,pad=0.02,rounding_size=0.08", fc=c, ec="none", alpha=0.9))
            ax.text(x0 + 1.5, y + 0.43, a, ha="center", va="center", color="white", fontsize=8.5, weight="bold")
            ax.text(x0 + 1.5, y + 0.17, b, ha="center", va="center", color="white", fontsize=7.6)
        ax.text(x0 + 1.5, 4.5, f"主机 {side}", ha="center", fontsize=9, weight="bold")
    # 交换机：只有 PHY + MAC
    sx = 3.95
    for i, (a, c) in enumerate([("MAC 学习/查表", CL[0]), ("PHY 解调/再调制", CL[2])]):
        y = 2.19 - i * 0.78
        ax.add_patch(FancyBboxPatch((sx, y), 2.1, 0.66, boxstyle="round,pad=0.02,rounding_size=0.08", fc=c, ec="none", alpha=0.9))
        ax.text(sx + 1.05, y + 0.33, a, ha="center", va="center", color="white", fontsize=8.2, weight="bold")
    ax.text(sx + 1.05, 3.0, "交换机 SW", ha="center", fontsize=9, weight="bold")
    for xa, xb in [(3.1, sx), (sx + 2.1, 6.9)]:
        ax.annotate("", xy=(xb, 0.85), xytext=(xa, 0.85), arrowprops=dict(arrowstyle="<->", color=CL[5], lw=1.4))
        ax.text((xa + xb) / 2, 0.55, "2×Cable", ha="center", fontsize=7.8, color=CL[5])
    ax.text(5.0, 0.12, "每条链路由两根课程提供的 Cable 组成全双工线路；交换机对每帧解调、校验、查表后重新调制转发",
            ha="center", fontsize=7.8, color="#333")
    save(fig, "f01_arch.png")


def fig_topology():
    fig, ax = plt.subplots(1, 3, figsize=(W, 2.3), gridspec_kw={"width_ratios": [1, 1.25, 1.05]})
    for a in ax:
        a.axis("off")
        a.set_aspect("equal")
    a = ax[0]
    a.set_xlim(-1.75, 1.75)
    a.set_ylim(-1.45, 1.45)
    pos = [(-1.15, 0.95), (1.15, 0.95), (-1.15, -0.95), (1.15, -0.95)]
    for i, (x, y) in enumerate(pos):
        a.plot([0, x], [0, y], color=CL[4], lw=1.6, zorder=1)
        a.add_patch(FancyBboxPatch((x - 0.5, y - 0.25), 1.0, 0.5, boxstyle="round,pad=0.02", fc="#0f1b2d", ec="none", zorder=2))
        a.text(x, y + 0.07, f"H{i + 1}", color="white", ha="center", va="center", fontsize=7.8, zorder=3)
        a.text(x, y - 0.13, f"0x0{i + 1}", color="white", ha="center", va="center", fontsize=6.6, zorder=3)
        a.text(x * 0.45 + (0.22 if x > 0 else -0.22), y * 0.45, f"p{i}", color=CL[4], fontsize=7.4, ha="center", va="center", weight="bold")
    a.add_patch(FancyBboxPatch((-0.45, -0.22), 0.9, 0.44, boxstyle="round,pad=0.02", fc=CL[4], ec="none", zorder=2))
    a.text(0, 0, "SW", color="white", ha="center", va="center", fontsize=9, weight="bold", zorder=3)
    a.set_title("(a) 星型（4 台主机）", fontsize=8.6)
    a = ax[1]
    a.set_xlim(-0.2, 4.6)
    a.set_ylim(-0.4, 2.3)
    a.plot([1.0, 3.4], [1.2, 1.2], color=CL[4], lw=1.8)
    for x, n in [(1.0, "SW1"), (3.4, "SW2")]:
        a.add_patch(FancyBboxPatch((x - 0.38, 1.0), 0.76, 0.4, boxstyle="round,pad=0.02", fc=CL[4], ec="none", zorder=2))
        a.text(x, 1.2, n, color="white", ha="center", va="center", fontsize=8.5, weight="bold", zorder=3)
    for (x, n, sx) in [(0.35, "H1", 1.0), (1.65, "H2", 1.0), (2.75, "H3", 3.4), (4.05, "H4", 3.4)]:
        a.plot([x, sx], [0.25, 1.0], color=CL[4], lw=1.4, zorder=1)
        a.add_patch(FancyBboxPatch((x - 0.3, 0.05), 0.6, 0.4, boxstyle="round,pad=0.02", fc="#0f1b2d", ec="none", zorder=2))
        a.text(x, 0.25, n, color="white", ha="center", va="center", fontsize=8, zorder=3)
    a.text(2.2, 1.5, "级联链路", ha="center", fontsize=7.6, color=CL[4])
    a.text(2.2, 2.0, "H1→H4 经两台交换机", ha="center", fontsize=8)
    a.set_title("(b) 两台交换机级联", fontsize=8.6)
    a = ax[2]
    a.set_xlim(-1.5, 1.5)
    a.set_ylim(-1.35, 1.45)
    P = {"S1": (-0.85, 0.55), "S2": (0.85, 0.55), "S3": (0.0, -0.75)}
    for u, v, blocked in [("S1", "S2", False), ("S2", "S3", True), ("S3", "S1", False)]:
        (x1, y1), (x2, y2) = P[u], P[v]
        a.plot([x1, x2], [y1, y2], color=CL[4] if not blocked else CL[5], lw=1.6, ls="-" if not blocked else "--", zorder=1)
    bx, by = 0.3 * P["S2"][0] + 0.7 * P["S3"][0], 0.3 * P["S2"][1] + 0.7 * P["S3"][1]
    a.text(bx + 0.05, by + 0.05, "×", color=CL[1], fontsize=12, ha="center", va="center", weight="bold", zorder=4)
    a.text(bx + 0.55, by - 0.05, "阻塞", color=CL[1], fontsize=7.8, ha="center")
    for n, (x, y) in P.items():
        a.add_patch(FancyBboxPatch((x - 0.3, y - 0.17), 0.6, 0.34, boxstyle="round,pad=0.02", fc=CL[4], ec="none", zorder=2))
        a.text(x, y, n, color="white", ha="center", va="center", fontsize=8, weight="bold", zorder=3)
    for n, (x, y), sx in [("H1", (-0.85, 1.25), "S1"), ("H2", (0.85, 1.25), "S2")]:
        a.plot([x, P[sx][0]], [y, P[sx][1]], color=CL[4], lw=1.2, zorder=1)
        a.add_patch(FancyBboxPatch((x - 0.25, y - 0.15), 0.5, 0.3, boxstyle="round,pad=0.02", fc="#0f1b2d", ec="none", zorder=2))
        a.text(x, y, n, color="white", ha="center", va="center", fontsize=7.8, zorder=3)
    a.text(0, 0.72, "根桥", fontsize=7.4, color=CL[4], ha="center")
    a.annotate("", xy=(-0.55, 0.55), xytext=(-0.18, 0.7), arrowprops=dict(arrowstyle="->", color=CL[4], lw=0.8))
    a.set_title("(c) 成环拓扑 + 生成树", fontsize=8.6)
    save(fig, "f06_topology.png")


# ---------------------------------------------------------------- Level 1
def fig_burst():
    from cable import Cable
    from netsim.phy import PhyConfig, PhyLayer
    from netsim.utils import random_bits
    fn = load("functional.json")
    rng = np.random.default_rng(fn["seed"])
    bits = random_bits(fn["level1"]["bitstream"]["n_bits"], rng)
    phy = PhyLayer(PhyConfig(sps=16), rng=rng)
    np.random.seed(fn["seed"])
    sig = phy.transmit_bits(bits)
    cab = Cable(noise_level=0.3)
    rx = cab.transmit(sig)
    res = phy.receive_frame(rx)
    assert res.start == fn["level1"]["bitstream"]["start"] and np.array_equal(res.bits, bits)
    L = phy.preamble.size
    fig, ax = plt.subplots(2, 1, figsize=(W, 3.2), sharex=True, gridspec_kw={"hspace": 0.45})
    ax[0].plot(sig, lw=0.4, color=CL[0])
    ax[1].plot(rx, lw=0.4, color=CL[1])
    spans = [(res.start, res.start + L, CL[3], "前导码"), (res.start + L, res.start + L + 56 * 16, CL[2], "PHY 头"),
             (res.start + L + 56 * 16, res.start + L + 56 * 16 + 64 * 16, CL[0], "载荷")]
    for a in ax:
        for s0, s1, c, lab in spans:
            a.axvspan(s0, s1, color=c, alpha=0.18, label=lab)
        a.set_ylabel("幅度")
    ax[0].legend(loc="upper right", ncol=3, fontsize=7.8, bbox_to_anchor=(1.0, 1.32))
    ax[0].set_title("发送突发（BPSK，16 采样/比特）", loc="left")
    ax[1].set_title(f"经 Cable 后接收（noise=0.3，实测 SNR={cab.get_signal_stats()['snr_db']:.1f} dB），"
                    f"前导码起点索引 = {res.start}", loc="left")
    ax[1].set_xlabel("采样序号")
    save(fig, "f02_burst.png")
    return res, cab.get_signal_stats()


def fig_waveforms():
    from cable import Cable
    from netsim.phy import BITS_PER_SYMBOL, Modem
    from netsim.utils import string_to_bits
    np.random.seed(3)
    bits = string_to_bits("Hi")[:8]
    mods = [("ask", "ASK"), ("fsk", "FSK"), ("bpsk", "BPSK"), ("qpsk", "QPSK"), ("qam16", "16QAM")]
    fig, axes = plt.subplots(len(mods), 1, figsize=(W, 4.6), sharex=True)
    for a, (m, lab) in zip(axes, mods):
        md = Modem(m, 16)
        tx = md.modulate(bits)
        rx = Cable(noise_level=0.2).transmit(tx)
        a.plot(rx, color=CL[1], lw=0.6, alpha=0.75)
        a.plot(tx, color=CL[0], lw=0.9)
        k = BITS_PER_SYMBOL[m]
        for i in range(0, bits.size, k):
            a.axvline(i // k * 16, color="k", lw=0.3, alpha=0.3)
            a.text(i // k * 16 + 1, 1.3, "".join(str(b) for b in bits[i:i + k]), fontsize=7.5)
        a.set_ylim(-1.6, 1.9)
        a.set_ylabel(lab)
        a.set_yticks([-1, 0, 1])
    axes[0].plot([], [], color=CL[0], label="发送")
    axes[0].plot([], [], color=CL[1], label="接收（noise=0.2）")
    axes[0].legend(loc="lower right", ncol=2, bbox_to_anchor=(1.0, 1.05))
    axes[-1].set_xlabel("采样序号（16 采样/符号）")
    save(fig, "f03_waveforms.png")


def fig_shannon():
    rows = load("shannon.json")
    snr = np.array([r["snr_db"] for r in rows])
    fs = 1e6
    fig, ax = plt.subplots(1, 2, figsize=(W, 2.8), gridspec_kw={"width_ratios": [1.25, 1]})
    x = np.linspace(snr.min() - 1, snr.max() + 1, 200)
    ax[0].plot(x, fs / 2 * np.log2(1 + 10 ** (x / 10)) / 1e3, "k-", lw=1.6, label="香农容量 C")
    for c, key, lab in zip(CL, ["bpsk/sps16/raw", "bpsk/sps4/H74", "qpsk/sps4/raw", "qam16/sps4/raw"],
                           ["BPSK sps16", "BPSK sps4+Hamming", "QPSK sps4", "16QAM sps4"]):
        ax[0].plot(snr, [r["cfgs"][key] / 1e3 or np.nan for r in rows], "o--", color=c, ms=2.5, lw=0.9, label=lab)
    ax[0].plot(snr, [r["best"] / 1e3 or np.nan for r in rows], "s-", color=CL[6], lw=1.6, ms=3.5, label="离线最优（24 种配置）")
    ax[0].set_yscale("log")
    ax[0].set_ylim(8, 8000)
    ax[0].set_xlabel("实测每采样 SNR (dB)")
    ax[0].set_ylabel("速率 (kb/s)")
    ax[0].set_title("(a) 有效速率与香农容量")
    ax[0].legend(fontsize=7.4, loc="lower right")
    eff = [r["best"] / r["capacity"] * 100 for r in rows]
    ax[1].bar(range(len(rows)), eff, color=CL[0])
    ax[1].set_xticks(range(len(rows)))
    ax[1].set_xticklabels([f"{r['snr_db']:.0f}" for r in rows], fontsize=7.5)
    ax[1].set_xlabel("SNR (dB)")
    ax[1].set_ylabel("最优速率 / 容量 (%)")
    ax[1].set_ylim(0, 35)
    ax[1].set_title("(b) 离线最优配置的效率")
    save(fig, "f05_shannon.png")


# ---------------------------------------------------------------- Level 3
def fig_modulation():
    d = load("modulation.json")
    lab = {"ask": "ASK", "fsk": "FSK", "bpsk": "BPSK", "qpsk": "QPSK", "qam16": "16QAM"}
    fig, ax = plt.subplots(1, 2, figsize=(W, 2.9))
    eb = np.array(d["ebn0_db"])
    out = d["ber"]
    for c, m in zip(CL, MODS):
        sims = out[m]
        xx = np.linspace(0, 14, 200)
        ax[0].semilogy(xx, theory(m, 10 ** (xx / 10)), color=c, lw=0.9)
        ax[0].semilogy(eb, np.where(np.array(sims) > 0, sims, np.nan), "o", color=c, ms=3, label=lab[m])
    ax[0].set_ylim(1e-5, 0.6)
    ax[0].set_xlabel("$E_b/N_0$ (dB)")
    ax[0].set_ylabel("误比特率")
    ax[0].set_title("(a) 仿真（点）与理论（线）")
    ax[0].legend(fontsize=7.6)
    noise = d["noise"]
    for c, m in zip(CL, MODS):
        b = d["ber_noise"][m]
        ax[1].semilogy(noise, np.where(np.array(b) > 0, b, np.nan), "o-", color=c, ms=3, lw=1, label=lab[m])
    ax[1].set_ylim(1e-6, 0.6)
    ax[1].set_xlabel("Cable noise_level")
    ax[1].set_ylabel("误比特率")
    ax[1].set_title("(b) 相同幅度 A=1、sps=16")
    ax[1].legend(fontsize=7.6)
    save(fig, "f11_modulation.png")
    return eb, out


def fig_constellation():
    from cable import Cable
    from netsim.phy import PhyConfig, PhyLayer
    np.random.seed(1)
    fig, ax = plt.subplots(1, 2, figsize=(W * 0.72, 2.4))
    for a, m, s, t in zip(ax, ["qpsk", "qam16"], [0.5, 0.3], ["QPSK", "16QAM"]):
        p = PhyLayer(PhyConfig(sps=16), rng=np.random.default_rng(1))
        f = bytes(np.random.default_rng(1).integers(0, 256, 400, dtype=np.uint8))
        r = p.receive_frame(Cable(noise_level=s).transmit(p.transmit_frame(f, m)))
        a.scatter(r.soft.real, r.soft.imag, s=1.5, alpha=0.4, color=CL[0])
        a.set_aspect("equal")
        a.set_xlabel("同相分量 I")
        a.set_ylabel("正交分量 Q")
        a.set_title(f"{t}，noise={s}，估计 SNR={r.snr_db:.1f} dB", fontsize=8.5)
    fig.tight_layout()
    save(fig, "f12_constellation.png")


def fig_coding():
    d = load("coding.json")
    bl, fl = d["bit"], d["frame"]
    n = [r["noise"] for r in bl]
    fig, ax = plt.subplots(2, 2, figsize=(W, 4.6))
    a = ax[0, 0]
    a.semilogy(n, [r["ber_uncoded"] for r in bl], "o-", color=CL[1], label="无编码")
    a.semilogy(n, [r["ber_before"] or np.nan for r in bl], "^--", color=CL[5], label="信息位译码前")
    a.semilogy(n, [r["ber_decoded"] or np.nan for r in bl], "s-", color=CL[0], label="Hamming 译码后")
    a.set_xlabel("noise_level")
    a.set_ylabel("误比特率")
    a.set_title("(a) 误码率")
    a.legend(fontsize=7.4, loc="lower right")
    a = ax[0, 1]
    xs = [r for r in bl if r["correct_rate"] is not None]
    a.plot([r["noise"] for r in xs], [r["correct_rate"] * 100 for r in xs], "d-", color=CL[2], label="纠正原有错误")
    a.plot([r["noise"] for r in xs], [r["net_reduction"] * 100 for r in xs], "s--", color=CL[4], label="误码率净降幅")
    a.set_xlabel("noise_level")
    a.set_ylabel("比例 (%)")
    a.set_ylim(min(r["net_reduction"] * 100 for r in xs) - 4, 103)
    a.set_title("(b) 同一批信息位的译码效果")
    a.legend(loc="lower left", fontsize=7.5)
    a = ax[1, 0]
    a.plot(n, [r["fsr_uncoded"] for r in fl], "o-", color=CL[1], label="无编码")
    a.plot(n, [r["fsr_coded"] for r in fl], "s-", color=CL[0], label="Hamming(7,4)")
    a.set_xlabel("noise_level")
    a.set_ylabel("帧成功率")
    a.set_title("(c) 128 字节载荷的交付率")
    a.legend()
    a = ax[1, 1]
    a.plot(n, [r["goodput_uncoded"] / 1e3 for r in fl], "o-", color=CL[1], label="无编码")
    a.plot(n, [r["goodput_coded"] / 1e3 for r in fl], "s-", color=CL[0], label="Hamming(7,4)")
    a.set_xlabel("noise_level")
    a.set_ylabel("有效速率 (kb/s)")
    a.set_title("(d) 有效传输速率（fs=1 MHz）")
    a.legend()
    fig.tight_layout()
    save(fig, "f10_coding.png")


def fig_transport():
    d = load("transport.json")
    w, nz = d["window"], d["noise"]
    fig, ax = plt.subplots(1, 2, figsize=(W, 2.6))
    ax[0].plot([r["window"] for r in w], [r["goodput"] / 1e3 for r in w], "o-", color=CL[0])
    ax[0].set_xscale("log", base=2)
    ax[0].set_xlabel("发送窗口（段）")
    ax[0].set_ylabel("有效吞吐 (kb/s)")
    ax[0].set_title("(a) 窗口与吞吐（三轮中位数）")
    ax[0].annotate("停等", (1, w[0]["goodput"] / 1e3), xytext=(1.3, 30), fontsize=8)
    for c, cod, lab in [(CL[1], False, "无编码"), (CL[0], True, "Hamming(7,4)")]:
        rr = [r for r in nz if r["coding"] == cod]
        ax[1].plot([r["noise"] for r in rr], [r["retx"] / r["segments"] for r in rr], "o-", color=c, label=lab)
    ax[1].set_xlabel("noise_level")
    ax[1].set_ylabel("每段平均重传次数")
    ax[1].set_title("(b) 12 KB 传输的重传次数")
    ax[1].legend()
    fig.tight_layout()
    save(fig, "f08_transport.png")


def fig_flow():
    tr = np.array(load("transport.json")["flow"])
    fig, ax = plt.subplots(figsize=(W, 2.3))
    ax.step(tr[:, 0], tr[:, 1], where="post", color=CL[1], lw=1, label="接收端通告 rwnd")
    ax.step(tr[:, 0], tr[:, 2], where="post", color=CL[0], lw=1, label="发送端在途段数")
    a2 = ax.twinx()
    a2.plot(tr[:, 0], tr[:, 3], color=CL[2], lw=1.2, label="累计确认段数",
            marker="o", markevery=[-1], markersize=3)
    a2.set_ylabel("累计确认段数", color=CL[2])
    a2.grid(False)
    ax.set_xlabel("时间 (s)")
    ax.set_ylabel("段数")
    ax.legend(handles=ax.get_lines() + a2.get_lines(), ncol=3, loc="lower center",
              bbox_to_anchor=(0.5, 1.0), fontsize=7.5, columnspacing=1.4)
    save(fig, "f09_flow.png")
    return tr


def fig_concurrency():
    d = load("concurrency.json")
    ns, cs = d["senders"], d["client_counts"]
    fig, ax = plt.subplots(1, 2, figsize=(W, 2.6))
    x = np.arange(len(ns))
    ax[0].bar(x - 0.2, np.array(d["concurrent"]) * 100, 0.4, color=CL[0], label="多线程交换机")
    ax[0].bar(x + 0.2, np.array(d["blocking"]) * 100, 0.4, color=CL[1], label="单访问交换机")
    ax[0].set_xticks(x)
    ax[0].set_xticklabels(ns)
    ax[0].set_ylim(0, 125)
    ax[0].set_xlabel("同时发送的主机数")
    ax[0].set_ylabel("消息交付率 (%)")
    ax[0].set_title("(a) 同时发送（每台 20 条，无重传）")
    ax[0].legend(fontsize=7.6, loc="upper right", ncol=2)
    ax[1].plot(cs, d["server"], "o-", color=CL[0], label="每连接一线程")
    ax[1].plot(cs, d["server_serial"], "s--", color=CL[1], label="串行服务")
    ax[1].set_xlabel("同时下载的客户端数")
    ax[1].set_ylabel("用时中位数 (s)")
    ax[1].set_title("(b) MFTP 服务器（各取 6 KB）")
    ax[1].legend()
    fig.tight_layout()
    save(fig, "f14_concurrency.png")


def fig_wireless():
    d = load("wireless.json")
    sch = [("awgn", "AWGN 无衰落"), ("siso", "SISO 瑞利"), ("mrc2", "1×2 MRC"), ("mrt2", "2×1 MRT"),
           ("mrc4", "1×4 MRC"), ("eig2x2", "2×2 SVD 波束成形"), ("smux2x2_zf", "2×2 空间复用 ZF")]
    snr = np.array(d["snr_db"])
    fig, ax = plt.subplots(1, 2, figsize=(W, 3.3))
    res = {}
    for c, (k, lab) in zip(CL, sch):
        b = d["ber"][k]
        res[k] = b
        ax[0].semilogy(snr, np.where(np.array(b) > 0, b, np.nan), "o-", ms=2.5, lw=1, color=c, label=lab)
    ax[0].set_ylim(1e-5, 0.5)
    ax[0].set_xlabel("每接收天线平均 SNR (dB)")
    ax[0].set_ylabel("误比特率 (BPSK)")
    ax[0].set_title("(a) 分集与波束成形")
    h, l = ax[0].get_legend_handles_labels()
    fig.legend(h, l, fontsize=7.6, ncol=4, loc="lower center", bbox_to_anchor=(0.5, 0.0))
    s2 = d["capacity_snr_db"]
    for c, (nt, nr) in zip(CL, [(1, 1), (1, 2), (2, 2), (4, 4)]):
        ax[1].plot(s2, d["capacity"][f"{nt}x{nr}"], "o-", ms=2.5, lw=1, color=c, label=f"{nt}×{nr}")
    ax[1].set_xlabel("SNR (dB)")
    ax[1].set_ylabel("遍历容量 (bit/s/Hz)")
    ax[1].set_title("(b) MIMO 容量")
    ax[1].legend()
    fig.subplots_adjust(bottom=0.3, wspace=0.35)
    save(fig, "f15_wireless.png")
    return snr, res


def fig_wireless_net():
    d = load("wireless_net.json")
    lab = {"AWGN Cable": "有线 AWGN", "Rayleigh 1 rx": "瑞利单支路",
           "Rayleigh 2 rx MRC": "1×2 MRC", "Rayleigh 4 rx MRC": "1×4 MRC", "2x2 SVD": "2×2 SVD"}
    fig, ax = plt.subplots(figsize=(5.1, 2.5))
    for c, (k, v) in zip(CL, d["delivery"].items()):
        ax.plot(d["noises"], np.array(v) * 100, "o-", ms=3, color=c, label=lab.get(k, k))
    ax.set_xlabel("Cable noise_level")
    ax.set_ylabel("两段链路端到端交付率 (%)")
    ax.set_ylim(-3, 105)
    ax.legend(fontsize=8, bbox_to_anchor=(1.0, .5), loc="center left")
    fig.tight_layout()
    save(fig, "f16_wireless_net.png")


def fig_adaptive():
    d = load("adaptive.json")
    fig, ax = plt.subplots(1, 2, figsize=(W, 2.8), gridspec_kw={"width_ratios": [1.1, 1]})
    for c, (k, v) in zip(CL, d["fsr"].items()):
        t = d["threshold"][k]
        ax[0].plot(d["snr_db"], v, "o-", ms=2.3, lw=1, color=c, label=f"{k}（{t:+.1f} dB）")
    ax[0].axhline(0.95, color="k", lw=0.6, ls=":")
    ax[0].set_xlabel("实测每采样 SNR (dB)")
    ax[0].set_ylabel("帧成功率")
    ax[0].set_title(f"(a) MCS 标定（{d['frame_bytes']} B 帧）")
    ax[0].legend(fontsize=6.9, loc="lower right")
    rows = d["transfer"]
    noises = sorted({r["noise"] for r in rows})
    schemes = ["固定 BPSK", "固定 BPSK+H", "固定 16QAM", "自适应"]
    x = np.arange(len(noises))
    for i, (c, n) in enumerate(zip([CL[0], CL[2], CL[4], CL[1]], schemes)):
        t = [next(r["time"] for r in rows if r["noise"] == nz and r["scheme"] == n) for nz in noises]
        ax[1].bar(x + (i - 1.5) * 0.2, [v if v else 0 for v in t], 0.2, color=c, label=n)
        for xi, v in zip(x, t):
            if not v:
                stage = next(r["phase"] for r in rows if r["noise"] == noises[xi] and r["scheme"] == n)
                ax[1].text(xi + (i - 1.5) * 0.2, 0.04, "C" if stage == "connect" else "D",
                           ha="center", color=c, fontsize=8)
    ax[1].set_xticks(x)
    ax[1].set_xticklabels([str(n) for n in noises])
    ax[1].set_xlabel("Cable noise_level")
    ax[1].set_ylabel("传完 20 KB 用时 (s)")
    ax[1].set_title("(b) 失败阶段（C 建连，D 传输）")
    ax[1].set_ylim(0, 1.45 * max(r["time"] or 0 for r in rows))
    ax[1].legend(fontsize=7, loc="upper left", ncol=2, columnspacing=0.7, handlelength=1.1)
    fig.tight_layout()
    save(fig, "f17_adaptive.png")


if __name__ == "__main__":
    from netsim.utils import Log
    Log.quiet()
    fig_arch()
    fig_topology()
    r, st = fig_burst()
    print("burst:", r.start, r.gain, r.snr_db, st["snr_db"])
    fig_waveforms()
    fig_shannon()
    eb, out = fig_modulation()
    print("BER@EbN0:", {m: [f"{v:.1e}" for v in out[m]] for m in out})
    fig_constellation()
    fig_coding()
    fig_transport()
    fig_flow()
    fig_concurrency()
    snr, res = fig_wireless()
    print("wireless@10dB:", {k: f"{v[4]:.1e}" for k, v in res.items()})
    fig_wireless_net()
    fig_adaptive()
