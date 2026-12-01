"""
无线通信扩展：瑞利平坦衰落信道 + 多天线 (MIMO) 技术（复基带符号级仿真）

- WirelessChannel：y = H x + n，H 的元素 ~ CN(0,1)（瑞利衰落），每个块独立
- SISO            ：单发单收，接收端已知 h，做相干检测（等效于 PHY 用前导码估计增益）
- SIMO + MRC      ：1 发 N 收，最大比合并 w = h^H / ||h||，获得 N 阶分集
- MISO + MRT      ：N 发 1 收，发射端预编码（波束成形）w = h^H / ||h||
- MIMO 特征波束成形：对 H 做 SVD，发端预编码 v1、收端合并 u1，等效信道增益 = 最大奇异值 σ1
- MIMO 空间复用   ：2 路独立数据流，ZF 检测 x̂ = H^+ y，速率翻倍
- 容量            ：C = log2 det(I + SNR/Nt · H H^H) 的遍历平均

接入网络协议栈（波形级）：
- FadingCable    ：继承课程的 Cable，每个突发乘一个独立的瑞利块衰落增益 h 再经过 Cable（衰减 + 噪声）。
                   采用实数等效模型：|h| 服从瑞利分布（E[h²]=1），相位只取 0 或 π，
                   因为本系统的通带收发机只做同相相干检测，不估计任意载波相位。
- DiversityCable ：N_r 根相互独立的 FadingCable，transmit 返回 (N_r, N) 的多支路信号；
                   PhyLayer.receive_frame 在前导码上估计各支路增益并做最大比合并（MRC）。
                   用法：build_p2p(cable_cls=functools.partial(DiversityCable, n_rx=2), noise_level=...)
"""
from __future__ import annotations

import numpy as np

from cable import Cable


class FadingCable(Cable):
    """瑞利块衰落线路：每次 transmit（一个突发）抽取一个新的衰落增益"""

    def __init__(self, length: float = 100.0, attenuation: float = 0.1, noise_level: float = 0.01,
                 debug_mode: bool = False, rng=None):
        super().__init__(length, attenuation, noise_level, debug_mode)
        self.rng = rng or np.random.default_rng()
        self.last_h = 1.0

    def transmit(self, signal: np.ndarray) -> np.ndarray:
        h = self.rng.rayleigh(scale=1 / np.sqrt(2)) * (1 if self.rng.random() < 0.5 else -1)
        self.last_h = h
        return super().transmit(signal * h)


class DiversityCable:
    """N_r 支路接收：每个支路一根独立衰落的 FadingCable，返回 (N_r, N) 信号"""

    def __init__(self, n_rx: int = 2, length: float = 100.0, attenuation: float = 0.1,
                 noise_level: float = 0.01, rng=None):
        rng = rng or np.random.default_rng()
        self.branches = [FadingCable(length, attenuation, noise_level, rng=np.random.default_rng(rng.integers(1 << 31)))
                         for _ in range(n_rx)]

    @property
    def noise_level(self):
        return self.branches[0].noise_level

    @noise_level.setter
    def noise_level(self, v):
        for b in self.branches:
            b.noise_level = v

    def transmit(self, signal: np.ndarray) -> np.ndarray:
        return np.vstack([b.transmit(signal) for b in self.branches])

    def get_propagation_delay(self, signal_speed: float = 2e8) -> float:
        return self.branches[0].get_propagation_delay(signal_speed)


class WirelessChannel:
    """块瑞利衰落 MIMO 信道。每次 transmit 对应一个相干块"""

    def __init__(self, n_tx: int = 1, n_rx: int = 1, snr_db: float = 10.0, rng=None):
        self.nt, self.nr = n_tx, n_rx
        self.snr_db = snr_db
        self.rng = rng or np.random.default_rng()
        self.H = None

    def draw(self):
        self.H = (self.rng.standard_normal((self.nr, self.nt)) +
                  1j * self.rng.standard_normal((self.nr, self.nt))) / np.sqrt(2)
        return self.H

    def transmit(self, X: np.ndarray) -> np.ndarray:
        """X: (n_tx, n_sym) 复符号，总发射功率归一化为 1/符号"""
        n0 = 10 ** (-self.snr_db / 10)
        N = np.sqrt(n0 / 2) * (self.rng.standard_normal((self.nr, X.shape[1])) +
                               1j * self.rng.standard_normal((self.nr, X.shape[1])))
        return self.H @ X + N


def _bpsk(bits):
    return 2.0 * bits - 1.0


def ber_scheme(scheme: str, snr_db: float, n_blocks: int = 2000, block_len: int = 64, rng=None) -> float:
    """
    scheme: siso | mrc2 | mrc4 | mrt2 | eig2x2 | smux2x2_zf | awgn
    snr_db: 每接收天线的平均 SNR（总发射功率固定）
    """
    rng = rng or np.random.default_rng(0)
    cfg = {"awgn": (1, 1), "siso": (1, 1), "mrc2": (1, 2), "mrc4": (1, 4), "mrt2": (2, 1),
           "eig2x2": (2, 2), "smux2x2_zf": (2, 2)}[scheme]
    ch = WirelessChannel(*cfg, snr_db=snr_db, rng=rng)
    err = tot = 0
    for _ in range(n_blocks):
        H = ch.draw()
        if scheme == "awgn":
            ch.H = H = np.ones((1, 1), dtype=complex)
        if scheme == "smux2x2_zf":
            bits = rng.integers(0, 2, (2, block_len))
            X = _bpsk(bits) / np.sqrt(2)                 # 两路流平分功率
            Y = ch.transmit(X)
            Xh = np.linalg.pinv(H) @ Y
            det = (Xh.real > 0).astype(int)
        else:
            bits = rng.integers(0, 2, block_len)
            s = _bpsk(bits)
            if scheme in ("awgn", "siso", "mrc2", "mrc4"):
                Y = ch.transmit(s[None, :])
                h = H[:, 0]
                z = (h.conj() @ Y) / np.linalg.norm(h)    # MRC（SISO 时即相干检测）
            elif scheme == "mrt2":
                h = H[0, :]
                w = h.conj() / np.linalg.norm(h)          # 发端波束成形
                Y = ch.transmit(np.outer(w, s))
                z = Y[0]
            elif scheme == "eig2x2":
                U, S, Vh = np.linalg.svd(H)
                v1, u1 = Vh.conj().T[:, 0], U[:, 0]
                Y = ch.transmit(np.outer(v1, s))           # 预编码
                z = u1.conj() @ Y                          # 合并
            det = (z.real > 0).astype(int)
        err += int(np.sum(det != bits))
        tot += bits.size
    return err / tot


def ergodic_capacity(nt: int, nr: int, snr_db: float, trials: int = 2000, rng=None) -> float:
    rng = rng or np.random.default_rng(1)
    snr = 10 ** (snr_db / 10)
    c = 0.0
    for _ in range(trials):
        H = (rng.standard_normal((nr, nt)) + 1j * rng.standard_normal((nr, nt))) / np.sqrt(2)
        c += np.log2(np.linalg.det(np.eye(nr) + snr / nt * H @ H.conj().T).real)
    return c / trials
