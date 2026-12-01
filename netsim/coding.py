"""
信道编码与差错检测（全部手写实现，不调用 zlib 等库）

- CRC-32 (IEEE 802.3, 反射多项式 0xEDB88320)：MAC 帧校验
- CRC-8  (多项式 x^8+x^2+x+1 = 0x07)：PHY 头校验
- Hamming(7,4)：前向纠错，每 7 位码字可纠正 1 位错误
"""
from __future__ import annotations

import numpy as np

# ---------------------------------------------------------------------------
# CRC
# ---------------------------------------------------------------------------
def _make_crc32_table():
    table = []
    for i in range(256):
        c = i
        for _ in range(8):
            c = (c >> 1) ^ 0xEDB88320 if c & 1 else c >> 1
        table.append(c)
    return table


_CRC32_TABLE = _make_crc32_table()


def crc32(data: bytes) -> int:
    """标准 CRC-32（与 Ethernet / zlib 结果一致）"""
    crc = 0xFFFFFFFF
    for b in data:
        crc = (crc >> 8) ^ _CRC32_TABLE[(crc ^ b) & 0xFF]
    return crc ^ 0xFFFFFFFF


def crc8(data: bytes, poly: int = 0x07) -> int:
    crc = 0
    for b in data:
        crc ^= b
        for _ in range(8):
            crc = ((crc << 1) ^ poly) & 0xFF if crc & 0x80 else (crc << 1) & 0xFF
    return crc


# ---------------------------------------------------------------------------
# Hamming(7,4)
#   码字排列: [p1 p2 d1 p3 d2 d3 d4]（经典位置编号 1..7）
#   伴随式 s = H·r 的二进制值直接指出出错位置
# ---------------------------------------------------------------------------
# 生成矩阵 G (4x7)：codeword = data @ G (mod 2)
_G = np.array([
    [1, 1, 1, 0, 0, 0, 0],
    [1, 0, 0, 1, 1, 0, 0],
    [0, 1, 0, 1, 0, 1, 0],
    [1, 1, 0, 1, 0, 0, 1],
], dtype=np.uint8)

# 校验矩阵 H (3x7)：第 j 列是 j 的二进制 (p1 对应 LSB)
_H = np.array([
    [1, 0, 1, 0, 1, 0, 1],
    [0, 1, 1, 0, 0, 1, 1],
    [0, 0, 0, 1, 1, 1, 1],
], dtype=np.uint8)

_DATA_POS = [2, 4, 5, 6]  # d1..d4 在码字中的下标 (0-based)


def hamming74_encode(bits: np.ndarray) -> np.ndarray:
    """信息位长度需为 4 的倍数（调用者负责补齐）"""
    bits = np.asarray(bits, dtype=np.uint8)
    assert bits.size % 4 == 0, "Hamming(7,4) 输入长度必须是 4 的倍数"
    d = bits.reshape(-1, 4)
    return (d @ _G % 2).astype(np.uint8).reshape(-1)


def hamming74_decode(bits: np.ndarray):
    """
    返回 (信息位, 纠正的比特数)
    """
    bits = np.asarray(bits, dtype=np.uint8)
    n = bits.size // 7
    r = bits[: n * 7].reshape(n, 7).copy()
    syn = (r @ _H.T) % 2                         # (n,3)
    pos = syn[:, 0] + 2 * syn[:, 1] + 4 * syn[:, 2]  # 1..7 为错误位置，0 表示无错
    err_rows = np.nonzero(pos)[0]
    r[err_rows, pos[err_rows] - 1] ^= 1
    return r[:, _DATA_POS].reshape(-1).astype(np.uint8), int(err_rows.size)


def hamming_encoded_len(n_info_bits: int) -> int:
    return (n_info_bits + 3) // 4 * 7
