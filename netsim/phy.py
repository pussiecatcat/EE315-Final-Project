"""
物理层（PHY）：调制 / 解调 / 帧同步

一次 "突发"（burst）在电缆上的样子：

    [随机空闲] [前导码 Barker-13 x2, BPSK] [PHY 头 32bit -> Hamming(7,4) -> 56bit, BPSK] [载荷] [随机空闲]

- 前导码：接收端在整段接收信号上用 FFT 互相关找到帧起点，同时估计信道增益 g（衰减）和 SNR
- 多天线：receive_frame 接受 (N_r, N) 的二维信号，按各支路增益做最大比合并（MRC）
- PHY 头：载荷长度(16) | 调制方式(4) | 是否信道编码(1) | 末字节填充比特数(3) | CRC-8(8)
         PHY 头总是用最鲁棒的 BPSK + Hamming 发送（类似 802.11 的 SIGNAL 域）
- 载荷：MAC 帧比特，可选 Hamming(7,4) 编码，可选 ASK / FSK / BPSK / QPSK / 16QAM

所有调制都是 "实数通带" 信号：每个符号 sps 个采样点，载波每符号 cyc 个整周期，
相干相关（匹配滤波）解调。
"""
from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np

from .coding import crc8, hamming74_decode, hamming74_encode
from .utils import bits_to_bytes, bits_to_int, bytes_to_bits, device_rng, int_to_bits

MOD_IDS = {"bpsk": 0, "ask": 1, "fsk": 2, "qpsk": 3, "qam16": 4}
MOD_NAMES = {v: k for k, v in MOD_IDS.items()}
BITS_PER_SYMBOL = {"bpsk": 1, "ask": 1, "fsk": 1, "qpsk": 2, "qam16": 4}

# 链路自适应的 MCS 门限表（sps=16、141 字节 MAC 帧）：(所需每采样 SNR dB, 调制, 是否 Hamming)
# 按速率从高到低排列；门限为帧成功率 >= 95% 所需的 SNR，由 experiments/exp_adaptive.py 标定
# （BPSK 不编码与 QPSK+Hamming 门限相同而速率更低，故不入表）
MCS_TABLE = [
    (9.4, "qam16", False),   # 250.0 kb/s @ fs=1MHz
    (6.9, "qam16", True),    # 142.9 kb/s
    (3.2, "qpsk", False),    # 125.0 kb/s
    (0.7, "qpsk", True),     # 71.4 kb/s
    (-3.0, "bpsk", True),    # 35.7 kb/s
]

BARKER13 = np.array([1, 1, 1, 1, 1, 0, 0, 1, 1, 0, 1, 0, 1], dtype=np.uint8)
PREAMBLE_BITS = np.concatenate([BARKER13, BARKER13])
PHY_HDR_BITS = 32


@dataclass
class PhyConfig:
    sps: int = 16                 # samples per symbol
    fs: float = 1e6               # 采样率 (Hz)，只用于把 "每采样点" 换算成 "每秒"
    modulation: str = "bpsk"
    coding: bool = False          # 载荷是否使用 Hamming(7,4)
    amplitude: float = 1.0
    max_idle: int = 64            # 突发前后随机空闲采样点上限（模拟异步到达）
    adaptive: bool = False        # 链路自适应调制编码（由 NIC 按链路 SNR 选择 MCS）
    mcs_margin_db: float = 1.0    # 选择 MCS 时在门限上加的余量

    @property
    def cyc(self) -> int:
        """每个符号内载波周期数"""
        return max(1, self.sps // 8)

    @property
    def symbol_rate(self) -> float:
        return self.fs / self.sps

    def bit_rate(self, modulation: str | None = None, coding: bool | None = None) -> float:
        m = modulation or self.modulation
        c = self.coding if coding is None else coding
        r = self.symbol_rate * BITS_PER_SYMBOL[m]
        return r * (4 / 7 if c else 1.0)


# ---------------------------------------------------------------------------
# 符号级调制解调器（不含帧结构，实验中也直接使用）
# ---------------------------------------------------------------------------
_QAM16_LEVELS = {(0, 0): -3, (0, 1): -1, (1, 1): 1, (1, 0): 3}  # Gray 映射


class Modem:
    def __init__(self, modulation: str = "bpsk", sps: int = 16, amplitude: float = 1.0):
        if modulation not in MOD_IDS:
            raise ValueError(f"unknown modulation {modulation}")
        if modulation == "fsk" and sps < 8:
            raise ValueError("FSK 需要 sps >= 8")
        self.mod = modulation
        self.sps = sps
        self.A = amplitude
        self.k = BITS_PER_SYMBOL[modulation]
        cyc = max(1, sps // 8)
        n = np.arange(sps)
        self.cos = np.cos(2 * np.pi * cyc * n / sps)
        self.sin = np.sin(2 * np.pi * cyc * n / sps)
        # FSK 两个正交音：f0 = cyc, f1 = 2*cyc
        self.f0 = np.cos(2 * np.pi * cyc * n / sps)
        self.f1 = np.cos(2 * np.pi * 2 * cyc * n / sps)
        self.e = sps / 2.0            # 每个基函数的能量

    # ---- 发送 ----
    def pad_bits(self, bits: np.ndarray) -> np.ndarray:
        r = (-bits.size) % self.k
        return np.concatenate([bits, np.zeros(r, dtype=np.uint8)]) if r else bits

    def modulate(self, bits: np.ndarray) -> np.ndarray:
        bits = self.pad_bits(np.asarray(bits, dtype=np.uint8))
        A, m = self.A, self.mod
        if m == "bpsk":
            sym = 2.0 * bits - 1.0
            return A * np.outer(sym, self.cos).reshape(-1)
        if m == "ask":  # OOK
            return A * np.outer(bits.astype(float), self.cos).reshape(-1)
        if m == "fsk":
            b = bits.astype(bool)[:, None]
            return A * np.where(b, self.f1[None, :], self.f0[None, :]).reshape(-1)
        if m == "qpsk":
            b = bits.reshape(-1, 2)
            i = 2.0 * b[:, 0] - 1.0
            q = 2.0 * b[:, 1] - 1.0
            s = A / np.sqrt(2)
            return (s * (np.outer(i, self.cos) - np.outer(q, self.sin))).reshape(-1)
        if m == "qam16":
            b = bits.reshape(-1, 4)
            i = np.array([_QAM16_LEVELS[(x[0], x[1])] for x in b], dtype=float)
            q = np.array([_QAM16_LEVELS[(x[2], x[3])] for x in b], dtype=float)
            s = A / np.sqrt(10)
            return (s * (np.outer(i, self.cos) - np.outer(q, self.sin))).reshape(-1)
        raise ValueError(m)

    # ---- 接收 ----
    def demodulate(self, signal: np.ndarray, gain: float = 1.0, nbits: int | None = None):
        # numpy 2.0 + Apple Accelerate 的 matmul 会报虚假的浮点警告，这里屏蔽
        with np.errstate(all="ignore"):
            return self._demodulate(signal, gain, nbits)

    def _demodulate(self, signal: np.ndarray, gain: float = 1.0, nbits: int | None = None):
        """
        相干解调。gain 为信道增益估计（来自前导码），用于幅度归一化。
        返回 (bits, soft)；soft 为每符号的判决统计量（星座点），用于画图。
        """
        sps = self.sps
        nsym = signal.size // sps
        r = signal[: nsym * sps].reshape(nsym, sps) / gain
        A, m = self.A, self.mod
        if m in ("bpsk", "ask"):
            y = r @ self.cos / (self.e * A)
            bits = (y > (0.0 if m == "bpsk" else 0.5)).astype(np.uint8)
            soft = y
        elif m == "fsk":
            y0 = r @ self.f0 / (self.e * A)
            y1 = r @ self.f1 / (self.e * A)
            bits = (y1 > y0).astype(np.uint8)
            soft = y1 - y0
        elif m == "qpsk":
            s = A / np.sqrt(2)
            yi = r @ self.cos / (self.e * s)
            yq = -(r @ self.sin) / (self.e * s)
            bits = np.stack([yi > 0, yq > 0], axis=1).astype(np.uint8).reshape(-1)
            soft = yi + 1j * yq
        elif m == "qam16":
            s = A / np.sqrt(10)
            yi = r @ self.cos / (self.e * s)
            yq = -(r @ self.sin) / (self.e * s)
            bits = np.concatenate([self._qam_axis(yi), self._qam_axis(yq)], axis=1).reshape(-1)
            soft = yi + 1j * yq
        else:
            raise ValueError(m)
        if nbits is not None:
            bits = bits[:nbits]
        return bits, soft

    @staticmethod
    def _qam_axis(y):
        # 判决到 {-3,-1,1,3}，再 Gray 反映射为 2 bit
        b0 = (y > 0).astype(np.uint8)                 # -3,-1 -> 0 ; 1,3 -> 1
        b1 = (np.abs(y) < 2).astype(np.uint8)         # ±1 -> 1 ; ±3 -> 0
        return np.stack([b0, b1], axis=1)

    def samples_for_bits(self, nbits: int) -> int:
        return (nbits + self.k - 1) // self.k * self.sps


# ---------------------------------------------------------------------------
# 帧级 PHY 收发
# ---------------------------------------------------------------------------
@dataclass
class PhyRxResult:
    data: bytes | None
    status: str                     # ok / no_signal / hdr_error / truncated
    gain: float = 0.0
    snr_db: float = float("nan")
    start: int = -1
    modulation: str = ""
    coding: bool = False
    corrected_bits: int = 0         # 译码器执行的翻转次数，含校验位和可能的误纠
    soft: np.ndarray = field(default=None, repr=False)
    bits: np.ndarray = field(default=None, repr=False)   # 精确到比特的载荷（去掉末字节填充）
    branch_gains: tuple = ()                             # 多天线接收时各支路的增益估计


def _xcorr_valid(x: np.ndarray, p: np.ndarray) -> np.ndarray:
    """与 np.correlate(x, p, 'valid') 等价，用 FFT 实现，适合在整段长信号上搜索前导码"""
    n = x.size + p.size - 1
    nfft = 1 << (n - 1).bit_length()
    c = np.fft.irfft(np.fft.rfft(x, nfft) * np.conj(np.fft.rfft(p, nfft)), nfft)
    return c[: x.size - p.size + 1]


class PhyLayer:
    def __init__(self, cfg: PhyConfig | None = None, rng: np.random.Generator | None = None):
        self.cfg = cfg or PhyConfig()
        self.rng = rng if rng is not None else device_rng()
        self.bpsk = Modem("bpsk", self.cfg.sps, self.cfg.amplitude)
        self.preamble = self.bpsk.modulate(PREAMBLE_BITS)
        self._modems = {}

    def modem(self, mod: str) -> Modem:
        if mod not in self._modems:
            self._modems[mod] = Modem(mod, self.cfg.sps, self.cfg.amplitude)
        return self._modems[mod]

    # ---- PHY 头：长度(16) | 调制(4) | 编码(1) | 末字节填充比特数(3) | CRC-8(8) ----
    @staticmethod
    def _build_header(length: int, mod: str, coding: bool, pad_bits: int = 0) -> np.ndarray:
        b = bytes([(length >> 8) & 0xFF, length & 0xFF,
                   (MOD_IDS[mod] << 4) | (0x08 if coding else 0) | (pad_bits & 0x07)])
        return hamming74_encode(bytes_to_bits(b + bytes([crc8(b)])))

    @staticmethod
    def _parse_header(bits: np.ndarray):
        info, _ = hamming74_decode(bits)
        raw = bits_to_bytes(info)[:4]
        if crc8(raw[:3]) != raw[3]:
            return None
        length = (raw[0] << 8) | raw[1]
        mod_id = raw[2] >> 4
        if mod_id not in MOD_NAMES:
            return None
        return length, MOD_NAMES[mod_id], bool(raw[2] & 0x08), raw[2] & 0x07

    # ---- 发送 ----
    def transmit_frame(self, frame: bytes, modulation: str | None = None, coding: bool | None = None,
                       add_idle: bool = True, pad_bits: int = 0) -> np.ndarray:
        mod = modulation or self.cfg.modulation
        cod = self.cfg.coding if coding is None else coding
        if len(frame) > 0xFFFF:
            raise ValueError("frame too long")
        hdr = self.bpsk.modulate(self._build_header(len(frame), mod, cod, pad_bits))
        bits = bytes_to_bits(frame)
        if cod:
            bits = hamming74_encode(np.concatenate([bits, np.zeros((-bits.size) % 4, np.uint8)]))
        payload = self.modem(mod).modulate(bits)
        parts = [self.preamble, hdr, payload]
        if add_idle:
            m = self.cfg.max_idle
            parts = [np.zeros(self.rng.integers(0, m + 1))] + parts + [np.zeros(self.rng.integers(0, m + 1))]
        return np.concatenate(parts)

    def transmit_bits(self, bits: np.ndarray, modulation: str | None = None, coding: bool | None = None,
                      add_idle: bool = True) -> np.ndarray:
        """发送任意长度的比特流（不要求是 8 的倍数），接收端由 PHY 头恢复精确长度"""
        bits = np.asarray(bits, dtype=np.uint8)
        pad = (-bits.size) % 8
        return self.transmit_frame(bits_to_bytes(bits), modulation, coding, add_idle, pad)

    # ---- 接收 ----
    def receive_frame(self, rx: np.ndarray) -> PhyRxResult:
        """rx 为一维信号；或二维 (N_r, N) 的多天线接收信号，此时先做最大比合并"""
        if rx.ndim == 2:
            return self._receive_diversity(rx)
        return self._receive_1d(rx)

    def _sync(self, corr_abs: np.ndarray) -> int:
        # 取最早出现的强峰（>= 0.7 x 最大值）：前导码一定在载荷之前，
        # 即使载荷里恰好含有与前导码相同的比特模式也不会误同步
        # 载波使相邻采样的相关值也接近峰值，所以先找最早超过门限的位置，
        # 再在其后一个前导码长度内取局部最大值作为精确起点
        peak = corr_abs.max()
        first = int(np.argmax(corr_abs >= 0.7 * peak))
        w = corr_abs[first:first + self.preamble.size]
        return first + int(np.argmax(w))

    def _receive_diversity(self, rx: np.ndarray) -> PhyRxResult:
        pre, L = self.preamble, self.preamble.size
        if rx.shape[1] < L:
            return PhyRxResult(None, "no_signal")
        corrs = np.array([_xcorr_valid(r, pre) for r in rx])
        k = self._sync(np.abs(corrs).sum(axis=0))
        gains = corrs[:, k] / (pre @ pre)
        combined = (gains[:, None] * rx).sum(axis=0)    # MRC：按各支路增益加权
        res = self._receive_1d(combined)
        res.branch_gains = tuple(float(g) for g in gains)
        return res

    def _receive_1d(self, rx: np.ndarray) -> PhyRxResult:
        cfg, pre = self.cfg, self.preamble
        L = pre.size
        if rx.size < L:
            return PhyRxResult(None, "no_signal")
        corr = _xcorr_valid(rx, pre)
        k = self._sync(np.abs(corr))
        seg = rx[k:k + L]
        rho = abs(corr[k]) / (np.linalg.norm(seg) * np.linalg.norm(pre) + 1e-12)
        if rho < 0.3:
            return PhyRxResult(None, "no_signal")
        g = corr[k] / (pre @ pre)                       # 信道增益（含符号）
        noise = seg - g * pre
        snr = (g ** 2) * np.mean(pre ** 2) / (np.mean(noise ** 2) + 1e-15)
        snr_db = 10 * np.log10(snr)

        pos = k + L
        hdr_len = 56 * cfg.sps
        if rx.size < pos + hdr_len:
            return PhyRxResult(None, "truncated", g, snr_db, k)
        hbits, _ = self.bpsk.demodulate(rx[pos:pos + hdr_len], gain=g)
        hdr = self._parse_header(hbits)
        if hdr is None:
            return PhyRxResult(None, "hdr_error", g, snr_db, k)
        length, mod, cod, pad = hdr
        pos += hdr_len

        nbits = length * 8
        ncoded = (nbits + 3) // 4 * 7 if cod else nbits
        modem = self.modem(mod)
        need = modem.samples_for_bits(ncoded)
        if rx.size < pos + need:
            return PhyRxResult(None, "truncated", g, snr_db, k, mod, cod)
        bits, soft = modem.demodulate(rx[pos:pos + need], gain=g, nbits=ncoded)
        corrected = 0
        if cod:
            bits, corrected = hamming74_decode(bits)
        bits = bits[:nbits]
        data = bits_to_bytes(bits)[:length]
        return PhyRxResult(data, "ok", g, snr_db, k, mod, cod, corrected, soft, bits[: nbits - pad])
