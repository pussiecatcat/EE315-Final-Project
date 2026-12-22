"""
数据链路层（MAC）：帧格式、CRC-32 差错检测、分片与重组

MAC 帧格式（头 9 字节 + 载荷 + CRC 4 字节）：

  0       1       2       3      4      5         6         7       8
  +-------+-------+-------+--------------+---------+---------+---------------+---------...---+--------+
  |  DST  |  SRC  | PROTO |  MSGID (16)  | FRAGIDX | FRAGCNT |    LENGTH     |   PAYLOAD     | CRC-32 |
  +-------+-------+-------+--------------+---------+---------+---------------+---------...---+--------+

- DST/SRC：1 字节主机地址（0x01~0xFE），0xFF 为广播地址
- PROTO  ：上层协议号（STP=0 生成树 BPDU, RAW=1 原始消息, TP=6 传输层）
- MSGID/FRAGIDX/FRAGCNT：分片标识，长消息被切成 <= MTU 的若干帧，接收端按 (SRC, PROTO, MSGID) 重组
- CRC-32 ：覆盖头和载荷，校验失败直接丢帧
- 多片消息：在消息前附加 4 字节整条消息的 CRC-32，重组后再校验一次，防止不同消息的分片被误拼
"""
from __future__ import annotations

import struct
import threading
import time
from dataclasses import dataclass

from .coding import crc32

BROADCAST = 0xFF
PROTO_STP = 0x00
PROTO_RAW = 0x01
PROTO_TP = 0x06
PROTO_NAMES = {PROTO_STP: "STP", PROTO_RAW: "RAW", PROTO_TP: "TP"}

HDR_FMT = ">BBBHBBH"
HDR_LEN = struct.calcsize(HDR_FMT)   # 9
MSG_CRC_LEN = 4                      # 多片消息附加的整条消息 CRC-32
CRC_LEN = 4
DEFAULT_MTU = 128                    # 每帧最大载荷字节数


@dataclass
class Frame:
    dst: int
    src: int
    proto: int
    msg_id: int
    frag_idx: int
    frag_cnt: int
    payload: bytes

    def to_bytes(self) -> bytes:
        hdr = struct.pack(HDR_FMT, self.dst, self.src, self.proto, self.msg_id,
                          self.frag_idx, self.frag_cnt, len(self.payload))
        body = hdr + self.payload
        return body + struct.pack(">I", crc32(body))

    @staticmethod
    def from_bytes(raw: bytes) -> "Frame | None":
        """CRC 校验失败或格式错误时返回 None"""
        if raw is None or len(raw) < HDR_LEN + CRC_LEN:
            return None
        body, fcs = raw[:-CRC_LEN], struct.unpack(">I", raw[-CRC_LEN:])[0]
        if crc32(body) != fcs:
            return None
        dst, src, proto, mid, fi, fc, ln = struct.unpack(HDR_FMT, body[:HDR_LEN])
        payload = body[HDR_LEN:]
        if ln != len(payload) or fc == 0 or fi >= fc:
            return None
        return Frame(dst, src, proto, mid, fi, fc, payload)

    def describe(self) -> str:
        d = "BCAST" if self.dst == BROADCAST else f"0x{self.dst:02X}"
        return (f"[{PROTO_NAMES.get(self.proto, self.proto)} 0x{self.src:02X}->{d} "
                f"msg#{self.msg_id} frag {self.frag_idx + 1}/{self.frag_cnt} {len(self.payload)}B]")


def max_message_len(mtu: int = DEFAULT_MTU) -> int:
    return 255 * mtu - MSG_CRC_LEN


def fragment(data: bytes, dst: int, src: int, proto: int, msg_id: int, mtu: int = DEFAULT_MTU):
    """把一条上层消息切成若干 MAC 帧；超过一个 MTU 时先在前面附加整条消息的 CRC-32"""
    if len(data) > mtu:
        if len(data) > max_message_len(mtu):
            raise ValueError(f"消息过长：最多 {max_message_len(mtu)} 字节（255 个分片）")
        data = struct.pack(">I", crc32(data)) + data
    chunks = [data[i:i + mtu] for i in range(0, len(data), mtu)] or [b""]
    n = len(chunks)
    return [Frame(dst, src, proto, msg_id, i, n, c) for i, c in enumerate(chunks)]


class Reassembler:
    """
    按 (src, proto, msg_id) 收集分片，收齐后拼接并校验整条消息的 CRC-32；
    超时未收齐的残片被丢弃。忽略完全相同的重复片，若同一键上的分片数不同
    或同序号片的载荷不同，则丢弃旧残片重新开始。
    """

    def __init__(self, timeout: float = 5.0):
        self.timeout = timeout
        self._buf = {}
        self._lock = threading.Lock()
        self.expired = 0
        self.reset = 0
        self.crc_fail = 0

    def add(self, f: Frame):
        """返回完整消息 bytes 或 None"""
        if f.frag_cnt == 1:
            return f.payload
        key = (f.src, f.proto, f.msg_id)
        now = time.time()
        with self._lock:
            for k in [k for k, v in self._buf.items() if now - v["t"] > self.timeout]:
                del self._buf[k]
                self.expired += 1
            ent = self._buf.get(key)
            if ent is not None and ent["cnt"] == f.frag_cnt and ent["parts"].get(f.frag_idx) == f.payload:
                return None
            if ent is not None and (ent["cnt"] != f.frag_cnt or f.frag_idx in ent["parts"]):
                self.reset += 1
                ent = None
            if ent is None:
                ent = self._buf[key] = {"cnt": f.frag_cnt, "parts": {}, "t": now}
            ent["parts"][f.frag_idx] = f.payload
            ent["t"] = now
            if len(ent["parts"]) < ent["cnt"]:
                return None
            del self._buf[key]
        whole = b"".join(ent["parts"][i] for i in range(ent["cnt"]))
        if len(whole) < MSG_CRC_LEN or struct.unpack(">I", whole[:MSG_CRC_LEN])[0] != crc32(whole[MSG_CRC_LEN:]):
            self.crc_fail += 1
            return None
        return whole[MSG_CRC_LEN:]

    def pending(self):
        with self._lock:
            return {k: (len(v["parts"]), v["cnt"]) for k, v in self._buf.items()}
