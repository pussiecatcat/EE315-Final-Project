"""重放波形、分片、传输控制和文件往返。仅在重放过程中注入故障。无需重跑八组实验。"""
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
import hashlib
import json
import sys

import numpy as np

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
from cable import Cable
from netsim.app import MFTPClient, MFTPServer, Message
from netsim.coding import hamming74_decode, hamming74_encode
from netsim.mac import CRC_LEN, HDR_LEN, PROTO_RAW, PROTO_TP, Frame, Reassembler, fragment
from netsim.network import build_star
from netsim.phy import PhyConfig, PhyLayer
from netsim.transport import ACK, DATA, EOM, SEG_HDR, Segment, TransportLayer, flag_str
from netsim.utils import Log, random_bits, seed_simulation


def waveform():
    """同 exp_functional.level1 的第一组数据，保留有效载荷前 8 位的收发采样。"""
    fn = json.loads((HERE.parent / "results" / "functional.json").read_text(encoding="utf-8"))
    expected = fn["level1"]["bitstream"]
    seed_simulation(fn["seed"])
    rng = np.random.default_rng(fn["seed"])
    cfg = PhyConfig()
    phy = PhyLayer(cfg, rng)
    bits = random_bits(expected["n_bits"], rng)
    tx = phy.transmit_bits(bits)
    cable = Cable(noise_level=0.3)
    rx = cable.transmit(tx)
    result = phy.receive_frame(rx)
    if (not np.array_equal(result.bits, bits) or result.start != expected["start"]
            or not np.isclose(result.gain, expected["gain"])
            or not np.isclose(cable.get_signal_stats()["snr_db"], expected["snr_db"])):
        raise ValueError("波形与本轮 functional.json 不一致，请检查种子与物理层配置")
    offset = result.start + phy.preamble.size + 56 * cfg.sps
    zoom = slice(offset, offset + 8 * cfg.sps)
    corr = np.abs(np.correlate(rx, phy.preamble, "valid"))
    corr /= corr.max()
    first = int(np.argmax(corr >= .7))
    if result.start != first + int(np.argmax(corr[first:first + phy.preamble.size])):
        raise ValueError("前导码定位与直接互相关结果不符")
    return {"seed": fn["seed"], "start": result.start, "sps": cfg.sps, "offset": offset,
            "samples": int(tx.size), "preamble_samples": int(phy.preamble.size),
            "first_crossing": first, "corr": corr[:121].round(8).tolist(),
            "decisions": result.soft[:8].round(6).tolist(),
            "input": "".join(map(str, bits)), "recovered": "".join(map(str, result.bits)),
            "bits": "".join(map(str, bits[:8])), "tx": tx[zoom].round(9).tolist(),
            "rx": rx[zoom].round(9).tolist()}


def file_transfer():
    """实际记录 H1 网卡送出的 PUT 帧，按段序号去重，再与服务器落盘和 GET 结果核对。"""
    seed_simulation(315)
    body = b"EE315 final project report draft\n" * 60  # demos/demo_level3.py 的 report.txt
    with TemporaryDirectory() as root:
        net = build_star(4, noise_level=0.5).start()
        server = client = None
        try:
            host = net["H1"]
            server = MFTPServer(TransportLayer(net["H4"]), root)
            client = MFTPClient(TransportLayer(host), 4)
            sent = []
            send_frame = host.nic.send_frame

            def observe(raw, *args, **kwargs):
                sent.append(raw)
                return send_frame(raw, *args, **kwargs)

            host.nic.send_frame = observe
            try:
                put = client.put("report.txt", body)
            finally:
                host.nic.send_frame = send_frame
            saved = (Path(root) / "report.txt").read_bytes()
            get = client.get("report.txt")
            digest = hashlib.sha256(body).hexdigest()
            if (put.code, get.code) != (201, 200) or not (body == saved == get.body):
                raise ValueError("PUT、服务器文件或 GET 回读内容不匹配")
            if not digest == get.headers["X-File-SHA256"] == get.headers["Content-SHA256"]:
                raise ValueError("返回的散列与原件不匹配")
            segments = {}
            lengths = {}
            for raw in sent:
                frame = Frame.from_bytes(raw)
                if not frame or frame.proto != PROTO_TP or frame.dst != 4 or frame.src != 1:
                    raise ValueError("H1 的发出帧不符合协议或目标地址")
                seg = Segment.from_bytes(frame.payload)
                if seg.flags & DATA:
                    if frame.frag_cnt != 1 or seg.dport != 21:
                        raise ValueError("MFTP 段发生额外分片或目的端口错误")
                    if seg.seq in segments and segments[seg.seq].data != seg.data:
                        raise ValueError("相同段号对应了不同内容")
                    segments[seg.seq], lengths[seg.seq] = seg, len(raw)
            ordered = [segments[i] for i in range(len(segments))]
            message = b"".join(s.data for s in ordered)
            request = Message.decode(message)
            if not ordered[-1].flags & EOM or request.body != body or request.start != "PUT /report.txt MFTP/1.0":
                raise ValueError("请求重组失败")
            return {"header": message.split(b"\r\n\r\n")[0].decode().split("\r\n"),
                    "path": "H1-SW-H4", "noise": 0.5, "put": put.code, "get": get.code,
                    "request": request.start, "body_bytes": len(body), "request_bytes": len(message),
                    "header_bytes": len(message) - len(body), "mss": client.tl.mss, "rtp_header": SEG_HDR,
                    "mac_header": HDR_LEN, "mac_crc": CRC_LEN,
                    "segment_bytes": [len(s.data) for s in ordered],
                    "frame_bytes": [lengths[i] for i in range(len(segments))],
                    "sha256": {key: hashlib.sha256(data).hexdigest()
                               for key, data in (("sent", body), ("saved", saved), ("received", get.body))}}
        finally:
            if client is not None:
                client.close()
            if server is not None:
                server.stop()
            net.stop()


def transport_example(drop_ack=False):
    """在两跳星型网中只丢弃指定帧一次。按方向记录，避免把线程调度顺序解释成线路时序。"""
    seed_simulation(315)
    net = build_star(4, noise_level=0).start()
    sent, replies, arrivals = [], [], []
    lost = []
    try:
        listen = TransportLayer(net["H4"], rcv_buf=4).listen(21)
        client = TransportLayer(net["H1"], window=8, rcv_buf=32, init_rto=.5, min_rto=.5)

        def observe(nic, target, reverse):
            emit = nic.send_frame

            def record(raw, *args, **kwargs):
                frame = Frame.from_bytes(raw)
                seg = Segment.from_bytes(frame.payload)
                row = {"flags": flag_str(seg.flags), "seq": seg.seq, "ack": seg.ack,
                       "rwnd": seg.rwnd, "bytes": len(seg.data)}
                target.append(row)
                # 用原 Wire 的整帧丢弃选项。被丢弃的波形仍然经过 Cable.transmit。
                discard = (reverse and drop_ack and seg.flags == ACK) or (
                    not reverse and not drop_ack and seg.flags & DATA and seg.seq == 0)
                if discard and not lost:
                    lost.append(row)
                    row["lost"] = True
                    with patch.object(nic.tx_wire, "drop_prob", 1.0):
                        return emit(raw, *args, **kwargs)
                return emit(raw, *args, **kwargs)
            return patch.object(nic, "send_frame", record)

        with observe(net["H1"].nic, sent, False), observe(net["H4"].nic, replies, True):
            c = client.connect(4, 21)
            s = listen.accept(5)
            if s is None or s.peer_rwnd != 32 or c.peer_rwnd != 4:
                raise ValueError("握手窗口不符")
            message = b"once" if drop_ack else bytes(range(241))
            original = s._handle_data

            def receive(seg):
                original(seg)
                arrivals.append({"seq": seg.seq, "next": s.rcv_base, "ooo": sorted(s.ooo),
                                 "pending": len(s.msgs), "rwnd": s._rwnd()})

            with patch.object(s, "_handle_data", receive):
                c.send(message)
                if drop_ack:
                    c.close(5)  # 等待丢失的 ACK 所触发的重传，此前不得发出 FIN。
                else:
                    c.confirmed_stats(5)
                    c.close(5)
                if s.recv(2) != message or s.recv(2) is not None or s.msgs:
                    raise ValueError("交付次数、顺序或文件内容不符")
            final = c.confirmed_stats(1)
            expected = [0, 0] if drop_ack else [1, 2, 0]
            if (len(lost) != 1 or [a["seq"] for a in arrivals] != expected
                    or final.get("retx") != 1 or final["acked"] != (1 if drop_ack else 3)
                    or (drop_ack and (s.stats["dup_rx"] != 1 or final.get("retx_超时") != 1))
                    or (not drop_ack and final.get("retx_NAK") != 1)
                    or sent[-1]["flags"] != "FIN" or replies[-1]["flags"] != "ACK|FIN"):
                raise ValueError(f"重放帧序列不符，请核对线程负载与协议行为：{sent}, {replies}")
            return {"connection": [c.lport, c.raddr, c.rport], "bytes": len(message),
                    "sender": sent, "receiver": replies, "arrivals": arrivals,
                    "acked": final["acked"], "retx": final["retx"], "duplicate": s.stats["dup_rx"],
                    "trigger": "timeout" if drop_ack else "NAK", "delivered": 1}
    finally:
        net.stop()


def reassembly_example():
    """构造相同消息号下的重复片、冲突片及来自不同消息的片，逐帧 CRC 均通过。"""
    a, b = b"A" * 300, b"B" * 300
    f, g = (fragment(data, 2, 1, PROTO_RAW, 9) for data in (a, b))
    cases = {"repeat": ([f[2], f[0], f[0], f[1]], a, 0, 0),
             "conflict": ([f[0], g[0], g[1], g[2]], b, 1, 0),
             "mixed": ([f[0], g[1], f[2]], None, 0, 1)}
    out = {}
    for name, (frames, expected, resets, errors) in cases.items():
        assembler = Reassembler()
        complete = []
        order = []
        for packet in frames:
            valid = Frame.from_bytes(packet.to_bytes())
            order.append(("A" if packet in f else "B") + str(packet.frag_idx))
            result = assembler.add(valid)
            if result is not None:
                complete.append(result)
        if (complete != ([expected] if expected else []) or assembler.reset != resets
                or assembler.crc_fail != errors):
            raise ValueError(f"分片重组结果不符：{name}")
        out[name] = {"order": order, "resets": resets, "bad_crc": errors,
                     "delivered": [m[:1].decode() for m in complete]}
    return out


def hamming_example():
    data = np.array([1, 0, 1, 1], dtype=np.uint8)
    code = hamming74_encode(data)
    received = code.copy()
    received[5] ^= 1
    output, flips = hamming74_decode(received)
    if flips != 1 or not np.array_equal(output, data):
        raise ValueError("单错演示未恢复")
    return {k: "".join(map(str, v)) for k, v in
            (("input", data), ("code", code), ("received", received), ("decoded", output))}


if __name__ == "__main__":
    Log.quiet()
    data = {"wave": waveform(), "file": file_transfer(), "hamming": hamming_example(),
            "fragments": reassembly_example(), "gap": transport_example(), "last_ack": transport_example(True)}
    (HERE / "evidence.json").write_text(json.dumps(data, indent=2, allow_nan=False) + "\n", encoding="utf-8")
    print("Verified:", ", ".join(data))
