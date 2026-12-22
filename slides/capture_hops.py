"""答辩补充对照：交换两条链路的噪声，跟踪同一份 MFTP PUT 在两个出口的实际调制编码。
不修改协议配置以外的行为。按段号取首次发送的 DATA 波形，排除控制帧、重传及 GET。
输出写到指定的新文件；默认保留仓库中的原始记录。
"""
import argparse
from collections import Counter
from contextlib import ExitStack
from hashlib import sha256
import json
from pathlib import Path
from statistics import median
import sys
from tempfile import TemporaryDirectory
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from netsim.app import MFTPClient, MFTPServer, Message
from netsim.mac import Frame, PROTO_TP
from netsim.network import Network
from netsim.phy import PhyConfig
from netsim.transport import DATA, Segment, TransportLayer
from netsim.utils import Log, seed_simulation

BODY = b"EE315 final project report draft\n" * 60
SEEDS = (315, 316, 317)
LINKS = ((0.1, 0.6), (0.6, 0.1))


def watch(nic, rows):
    """观察进入真实 PHY 的帧与输出采样数组，不替换档位选择或信道函数。"""
    emit = nic.phy.transmit_frame

    def observed(frame, modulation=None, coding=None, *args, **kwargs):
        signal = emit(frame, modulation, coding, *args, **kwargs)
        f = Frame.from_bytes(frame)
        if f is not None and (f.proto, f.src, f.dst) == (PROTO_TP, 1, 4):
            seg = Segment.from_bytes(f.payload)
            if seg.flags & DATA:
                cfg = nic.phy.cfg
                m = modulation or cfg.modulation
                h = cfg.coding if coding is None else coding
                mode = ("16QAM" if m == "qam16" else m.upper()) + ("+H" if h else "")
                rows.append((seg.seq, bytes(frame), mode, int(signal.size)))
        return signal

    return patch.object(nic.phy, "transmit_frame", observed)


def summarize(rows):
    by_seq = {}
    for seq, frame, mode, length in rows:
        first = by_seq.setdefault(seq, (frame, mode, length))
        if Segment.from_bytes(Frame.from_bytes(first[0]).payload).data != Segment.from_bytes(Frame.from_bytes(frame).payload).data:
            raise ValueError("同一段号对应的请求载荷发生了变化")
    ordered = [by_seq[i] for i in range(len(by_seq))]
    raw = [frame for frame, _, _ in ordered]
    waves = [length for _, _, length in ordered]
    modes = [mode for _, mode, _ in ordered]
    return raw, {"data_frames": len(rows), "unique": len(raw), "modes": dict(Counter(modes)),
                 "mode_by_seq": modes, "samples_by_seq": waves, "samples": sum(waves)}


def trial(seed, noise, adaptive):
    seed_simulation(seed)
    cfg = PhyConfig(sps=16, modulation="bpsk", coding=True, adaptive=adaptive)
    net = Network()
    sw = net.add_switch("SW", 4, cfg)
    for i, n in enumerate([noise[0], .1, .1, noise[1]], 1):
        host = net.add_host(f"H{i}", i, cfg)
        net.link(host, (sw, i-1), noise_level=n, time_scale=1.0)
    a, b = [], []
    with TemporaryDirectory() as root, ExitStack() as cleanup:
        net.start()
        cleanup.callback(net.stop)
        server = MFTPServer(TransportLayer(net["H4"]), root)
        cleanup.callback(server.stop)
        client = MFTPClient(TransportLayer(net["H1"]), 4)
        cleanup.callback(client.close)
        with watch(net["H1"].nic, a), watch(sw.ports[3], b):
            put = client.put("report.txt", BODY)
            stats = client.conn.confirmed_stats(10)
        saved = (Path(root)/"report.txt").read_bytes()
        get = client.get("report.txt")
        frames_in, hop1 = summarize(a)
        frames_out, hop2 = summarize(b)
        packets = [Segment.from_bytes(Frame.from_bytes(f).payload) for f in frames_in]
        request = b"".join(seg.data for seg in packets)
        data = Message.decode(request)
        if frames_in != frames_out or data.start != "PUT /report.txt MFTP/1.0" or data.body != BODY:
            raise ValueError("两跳首发 MAC 帧或重组后的 PUT 请求不一致")
        if not (put.code == 201 and get.code == 200 and saved == get.body == BODY
                and stats["acked"] == stats["data_tx"] == len(packets) == 20):
            raise ValueError("数据未全部确认或落盘与回读不一致")
        return {"seed": seed, "sigma": list(noise), "adaptive": adaptive,
                "acked": stats["acked"], "retransmissions": stats.get("retx", 0),
                "request_bytes": len(request), "body_bytes": len(BODY),
                "same_mac_frames": True, "put": put.code, "get": get.code,
                "sha256": sha256(saved).hexdigest(), "H1": hop1, "SW.p3": hop2,
                "forward_samples": hop1["samples"] + hop2["samples"]}


def run():
    Log.quiet()
    trials, pairs = [], []
    for sigmas in LINKS:
        for i, seed in enumerate(SEEDS):
            for adaptive in ((False, True) if i % 2 == 0 else (True, False)):
                r = trial(seed, sigmas, adaptive)
                trials.append(r)
                print(seed, sigmas, adaptive, r["H1"]["modes"], r["SW.p3"]["modes"],
                      r["forward_samples"], r["acked"], r["retransmissions"], flush=True)
            base, adapt = sorted(trials[-2:], key=lambda t: t["adaptive"])
            pairs.append({"seed": seed, "sigma": list(sigmas), "fixed": base["forward_samples"],
                          "adaptive": adapt["forward_samples"],
                          "saving": 1 - adapt["forward_samples"] / base["forward_samples"]})
    return {"metric": "First DATA transmission per PUT sequence on H1 and SW.p3, including PHY headers and idle samples",
            "fs_hz": 1000000, "samples_per_symbol": 16, "trials": trials, "pairs": pairs,
            "median_saving": median(p["saving"] for p in pairs)}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path, nargs="?", help="另存为新 JSON，省略时只输出统计")
    args = parser.parse_args()
    if args.output and args.output.exists():
        parser.error("输出已存在，请换一个新文件名")
    result = run()
    print("Median paired sample saving: {:.3%}".format(result["median_saving"]))
    if args.output:
        with args.output.open("x", encoding="utf-8") as file:
            json.dump(result, file, ensure_ascii=False, indent=2, allow_nan=False)
            file.write("\n")
