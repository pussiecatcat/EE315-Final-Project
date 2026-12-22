"""
Level 1 演示：点对点通信
  1. 随机比特流逐级传输（比特 -> 调制 -> Cable -> 同步/解调 -> 比特）
  2. 字符串传输
  3. 长消息分片与重组
  4. 有噪声时系统表现 + CRC 差错检测
  5. 不同噪声下传输速率 vs 香农容量

用法: python demos/demo_level1.py [--step] [--seed N] [--log=新文件.log]
"""
import time

from _common import RNG, ROOT, SEED, pause  # noqa

import numpy as np

from cable import Cable
from netsim.mac import Frame
from netsim.network import build_p2p
from netsim.phy import PREAMBLE_BITS, PhyConfig, PhyLayer
from netsim.utils import Log, banner, bits_preview, bits_to_bytes, bytes_to_bits, random_bits, string_to_bits


def part1_bitstream():
    banner("1. 随机比特流的完整传输过程 (Host A --Cable--> Host B)")
    bits = random_bits(61, RNG)
    print(f"[上层] 随机生成 {bits.size} bit 比特流（不要求是 8 的倍数，种子 {SEED}）:\n       {bits_preview(bits, 64)}")
    phy = PhyLayer(PhyConfig(sps=16, modulation="bpsk"), rng=RNG)
    sig = phy.transmit_bits(bits)
    print(f"[PHY ] BPSK 调制: 每比特 16 个采样点，载波 2 周期/比特")
    padded = bits.size + (-bits.size) % 8
    print(f"       突发 = 空闲 + 前导码({PREAMBLE_BITS.size}bit Barker-13x2) + PHY头(32bit→Hamming 56bit)"
          f" + 载荷({bits.size}bit + {padded - bits.size}bit 补位) + 空闲")
    print(f"       共 {sig.size} 个采样点，前 8 个: {np.round(sig[:8], 3)}")
    cable = Cable(length=100, attenuation=0.1, noise_level=0.3)
    print("[线路] Cable(length=100 m, attenuation=0.1, noise_level=0.3)")
    rx = cable.transmit(sig)
    st = cable.get_signal_stats()
    print(f"       接收信号均值 {st['output_mean']:.4f}, 标准差 {st['output_std']:.4f}, 实测 SNR {st['snr_db']:.2f} dB")
    res = phy.receive_frame(rx)
    print(f"[PHY ] 互相关帧同步: 前导码起点 = 采样点 {res.start}，信道增益估计 g = {res.gain:.4f} "
          f"(理论 e^-0.1 = {np.exp(-0.1):.4f})，估计 SNR = {res.snr_db:.1f} dB")
    print(f"       PHY 头解析: 长度 {len(res.data)}B（末字节填充 {len(res.data) * 8 - res.bits.size} bit）, "
          f"调制 {res.modulation}, 编码 {res.coding}")
    rbits = res.bits
    print(f"[上层] 恢复比特流:\n       {bits_preview(rbits, 64)}")
    print(f"       恢复 {rbits.size} bit，比特错误数: {int(np.sum(rbits != bits))} / {bits.size}")
    if not np.array_equal(bits, rbits):
        raise RuntimeError("收到的比特流与原文不符")
    # 画一张突发结构图
    try:
        import matplotlib
        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
        fig, ax = plt.subplots(2, 1, figsize=(12, 5), sharex=True)
        ax[0].plot(sig, lw=0.6)
        ax[1].plot(rx, lw=0.6, color="#e4572e")
        L = phy.preamble.size
        for a in ax:
            a.axvspan(res.start, res.start + L, color="#f2a541", alpha=0.25, label="preamble")
            a.axvspan(res.start + L, res.start + L + 56 * 16, color="#17a398", alpha=0.2, label="PHY header")
            a.axvspan(res.start + L + 56 * 16, res.start + L + 56 * 16 + padded * 16, color="#2a6fdb", alpha=0.12, label="payload")
        ax[0].set_title("TX burst (BPSK, 16 samples/bit)")
        ax[1].set_title(f"RX after Cable (noise=0.3, SNR={st['snr_db']:.1f} dB) — detected start at sample {res.start}")
        ax[0].legend(loc="upper right", ncol=3, fontsize=8)
        fig.tight_layout()
        p = f"{ROOT}/figures/demo_l1_burst.png"
        fig.savefig(p, dpi=160)
        plt.close(fig)
        print("       波形图已保存: figures/demo_l1_burst.png")
    except Exception as e:
        print("plot skipped:", e)


def part2_string(net):
    banner("2. 字符串传输 (Host A -> Host B)")
    a, b = net.hosts["A"], net.hosts["B"]
    msg = "Hello, EE315! 你好，计算机网络！"
    print(f"[A] 发送: {msg!r}  ({len(msg.encode())} 字节, {len(string_to_bits(msg))} bit)")
    a.send(b.addr, msg)
    src, data = b.recv(timeout=5)
    if src != a.addr or data != msg.encode():
        raise RuntimeError("短消息的来源或内容有误")
    print(f"[B] 收到来自 0x{src:02X}: {data.decode()!r}  一致: {data.decode() == msg}")


def part3_fragment(net):
    banner("3. 长消息分片传输 (MTU = 128 字节)")
    a, b = net.hosts["A"], net.hosts["B"]
    Log.set_levels(PHY=True)
    long_msg = ("Computer networks are built layer by layer: the physical layer moves bits, "
                "the link layer frames them, the network layer routes them. ") * 7
    a.send(b.addr, long_msg)
    src, data = b.recv(timeout=10)
    Log.set_levels(PHY=False)
    if src != a.addr or data != long_msg.encode():
        raise RuntimeError("分片重组后来源或内容有误")
    print(f"[B] 重组得到 {len(data)} 字节，与原文一致: {data.decode() == long_msg}")


def part4_noise():
    banner("4. 有噪声时的系统表现（每个噪声水平发送 40 帧 x 128B，BPSK）")
    # 中文字符在终端中占两列，表头按实际显示列宽对齐。
    print(f"{'noise':>6} {'SNR(dB)':>8} {'误码率BER':>7} {'CRC检出':>6} {'PHY丢弃':>6} {'成功率':>4}")
    np.random.seed(SEED)        # 重新设种子：前面网络部分消耗的随机数个数不固定
    rng = np.random.default_rng(SEED)
    undetected = 0
    for noise in [0.0, 0.3, 0.6, 0.7, 0.8, 0.9, 1.0]:
        phy = PhyLayer(PhyConfig(sps=16), rng=rng)
        ok = crc = lost = err = tot = 0
        snrs = []
        for _ in range(40):
            pl = bytes(rng.integers(0, 256, 128, dtype=np.uint8))
            raw = Frame(0x0B, 0x0A, 1, 0, 0, 1, pl).to_bytes()
            c = Cable(noise_level=noise)
            r = phy.receive_frame(c.transmit(phy.transmit_frame(raw)))
            snrs.append(c.get_signal_stats()["snr_db"])
            if r.data is None:
                lost += 1
                continue
            if len(r.data) == len(raw):
                err += int(np.sum(bytes_to_bits(r.data) != bytes_to_bits(raw)))
                tot += len(raw) * 8
            if Frame.from_bytes(r.data) is None:
                crc += 1
            elif r.data != raw:
                undetected += 1
            else:
                ok += 1
        snr = np.mean(snrs) if noise > 0 else float("inf")
        print(f"{noise:>6} {snr:>8.1f} {err / max(tot, 1):>10.2e} {crc:>8} {lost:>8} {ok / 40 * 100:>6.0f}%")
    print(f"本轮共有 {undetected} 帧通过校验但内容不符。")
    print("每点 40 帧用于现场演示，报告表格采用独立的每点 200 帧实验。")


def part5_shannon():
    banner("5. 不同噪声下的传输速率 vs 香农公式 C = B·log2(1+SNR)（读取 experiments/exp_shannon.py 的离线实验结果）")
    import json, os
    p = f"{ROOT}/results/shannon.json"
    if not os.path.exists(p):
        print("先运行 python experiments/exp_shannon.py 生成数据")
        return
    with open(p, encoding="utf-8") as f:
        rows = json.load(f)
    print(f"{'noise':>6} {'SNR(dB)':>8} {'香农容量(kb/s)':>10} {'实测最优(kb/s)':>10}  最优配置")
    for r in rows:
        print(f"{r['noise']:>6} {r['snr_db']:>8.1f} {r['capacity'] / 1e3:>14.1f} {r['best'] / 1e3:>14.1f}  {r['best_cfg']}")
    print("图: figures/l1_shannon.png")


if __name__ == "__main__":
    Log.set_levels(PHY=False)
    part1_bitstream()
    pause()
    net = build_p2p(noise_level=0.2).start()
    part2_string(net)
    pause()
    part3_fragment(net)
    pause()
    net.stop()
    part4_noise()
    pause()
    part5_shannon()
