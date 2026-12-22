"""
通用工具：比特/字节/字符串转换、彩色日志。
"""
from __future__ import annotations

import sys
import threading
import time

import numpy as np


# Cable 使用传统 numpy 随机流。把设备随机源分开，避免空闲长度等消耗信道噪声序列。
_devices = np.random.SeedSequence()


def seed_simulation(seed: int):
    """在创建设备之前设置一次。多线程下各链路调用 Cable 的先后顺序仍会变化。"""
    global _devices
    np.random.seed(seed)
    _devices = np.random.SeedSequence(seed)


def device_rng():
    return np.random.default_rng(_devices.spawn(1)[0])


# ---------------------------------------------------------------------------
# 比特流转换（MSB first）
# ---------------------------------------------------------------------------
def bytes_to_bits(data: bytes) -> np.ndarray:
    """bytes -> 0/1 的 uint8 数组（每字节高位在前）"""
    if len(data) == 0:
        return np.zeros(0, dtype=np.uint8)
    return np.unpackbits(np.frombuffer(bytes(data), dtype=np.uint8))


def bits_to_bytes(bits: np.ndarray) -> bytes:
    """0/1 数组 -> bytes（长度不足 8 的倍数时末尾补 0）"""
    bits = np.asarray(bits, dtype=np.uint8)
    if bits.size % 8:
        bits = np.concatenate([bits, np.zeros(8 - bits.size % 8, dtype=np.uint8)])
    return np.packbits(bits).tobytes()


def string_to_bits(message: str) -> np.ndarray:
    return bytes_to_bits(message.encode("utf-8"))


def bits_to_string(bits: np.ndarray) -> str:
    return bits_to_bytes(bits).decode("utf-8", errors="replace")


def int_to_bits(value: int, width: int) -> np.ndarray:
    return np.array([(value >> (width - 1 - i)) & 1 for i in range(width)], dtype=np.uint8)


def bits_to_int(bits: np.ndarray) -> int:
    v = 0
    for b in bits:
        v = (v << 1) | int(b)
    return v


def random_bits(n: int, rng: np.random.Generator | None = None) -> np.ndarray:
    rng = rng or np.random.default_rng()
    return rng.integers(0, 2, n, dtype=np.uint8)


def bits_preview(bits: np.ndarray, n: int = 48) -> str:
    s = "".join(str(int(b)) for b in bits[:n])
    return s + ("..." if len(bits) > n else "")


# ---------------------------------------------------------------------------
# 日志：带颜色、带时间戳、线程安全，便于录屏展示
# ---------------------------------------------------------------------------
_COLORS = {
    "PHY": "\033[36m",      # 青
    "MAC": "\033[34m",      # 蓝
    "SW": "\033[35m",       # 品红
    "TP": "\033[33m",       # 黄
    "TPV": "\033[33m",
    "APP": "\033[32m",      # 绿
    "ERR": "\033[31m",      # 红
    "INFO": "\033[37m",
}
_RESET = "\033[0m"
_lock = threading.Lock()
_t0 = time.time()


class Log:
    enabled = {"PHY": False, "MAC": True, "SW": True, "TP": True, "TPV": False,
               "APP": True, "ERR": True, "INFO": True}
    color = sys.stdout.isatty()

    @classmethod
    def set_levels(cls, **kw):
        for k, v in kw.items():
            cls.enabled[k.upper()] = v

    @classmethod
    def quiet(cls):
        for k in cls.enabled:
            cls.enabled[k] = False

    @classmethod
    def verbose(cls):
        for k in cls.enabled:
            cls.enabled[k] = True

    @classmethod
    def log(cls, layer: str, who: str, msg: str):
        layer = layer.upper()
        if not cls.enabled.get(layer, True):
            return
        t = time.time() - _t0
        c = _COLORS.get(layer, "") if cls.color else ""
        r = _RESET if cls.color else ""
        with _lock:
            print(f"{c}[{t:7.3f}s][{layer:<4}][{who:<8}] {msg}{r}", flush=True)


def banner(title: str):
    line = "=" * 72
    print(f"\n{line}\n  {title}\n{line}", flush=True)
