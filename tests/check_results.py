"""在制图前独立复算 results/ 的统计量。只读，不要求多线程复跑得到相同秒数。"""
import ast
import json
import math
from pathlib import Path
from statistics import median

ROOT = Path(__file__).resolve().parents[1]


def read(name):
    return json.loads((ROOT / "results" / f"{name}.json").read_text(encoding="utf-8"))


def equal(x, y):
    if x is None or y is None:
        assert x is y, (x, y)
    else:
        assert math.isclose(x, y, rel_tol=1e-9, abs_tol=1e-12), (x, y)


def check_tests():
    t = read("tests")
    tree = ast.parse((ROOT / "tests" / "run_tests.py").read_text(encoding="utf-8"))
    names = [n.name for n in tree.body if isinstance(n, ast.FunctionDef) and n.name.startswith("test_")]
    assert names and sorted(t["passed"]) == sorted(names) and not t["failed"], "请先运行 tests/run_tests.py --save"


def check_functional():
    d = read("functional")
    l1, l2 = d["level1"], d["level2"]
    bs, msg = l1["bitstream"], l1["long"]
    assert bs["n_bits"] == bs["n_rx"] and bs["errors"] == 0 and l1["string"]["ok"]
    assert msg["ok"] and msg["frames"] == math.ceil((msg["bytes"] + 4) / 128)
    assert len(l1["noise_table"]) == 7
    for r in l1["noise_table"]:
        assert r["frame_bits"] == 141 * 8 and r["frames"] == 200
        assert r["bits_compared"] == (r["frames"] - r["phy_lost"]) * r["frame_bits"]
        equal(r["ber"], r["bit_errors"] / r["bits_compared"])
        equal(r["success"], 1 - (r["crc_detected"] + r["phy_lost"] + r["undetected"]) / r["frames"])
        assert r["undetected"] == 0, r
    assert len(l2) == 7
    for row, expected in zip(l2, [(0, 0, 1, 0), (1, 0, 0, 0), (1, 0, 1, 1), (5, 5, 5, 5), (1, 0, 0, 0)]):
        assert row["received"] == dict(zip(("H1", "H2", "H3", "H4"), expected)), row
    assert l2[5]["received_total"] == 12
    ring = l2[6]
    assert ring["h2_received"] == 1 and ring["fwd_1s"] == ring["fwd_2s"]
    assert sum(p.count("blocked") for p in ring["roles"].values()) == 1
    assert [r["code"] for r in d["mftp"]] == [200, 200, 201, 200, 204, 404, 400, 405, 200]


def check_curves():
    sh, mod, radio = read("shannon"), read("modulation"), read("wireless")
    assert len({r["noise"] for r in sh}) == 12
    for r in sh:
        equal(r["capacity"], 5e5 * math.log2(1 + 10 ** (r["snr_db"] / 10)))
        assert len(r["cfgs"]) == 24
        equal(r["best"], max(r["cfgs"].values()))
        if r["best"] == 0:
            assert r["best_cfg"] == "none"
        else:
            equal(r["best"], r["cfgs"][r["best_cfg"]])
    assert set(mod["ber"]) == set(mod["ber_noise"]) == {"ask", "fsk", "bpsk", "qpsk", "qam16"}
    assert len(radio["ber"]) == 7 and len(radio["capacity"]) == 4
    for data, x, y in ((mod, "ebn0_db", "ber"), (mod, "noise", "ber_noise"),
                       (radio, "snr_db", "ber"), (radio, "capacity_snr_db", "capacity")):
        for series in data[y].values():
            assert len(series) == len(data[x]) > 1
            assert all(math.isfinite(v) and v >= 0 and (y == "capacity" or v <= 1) for v in series)


def check_coding():
    d = read("coding")
    assert len(d["bit"]) == len(d["frame"]) == 11
    for b, f in zip(d["bit"], d["frame"]):
        assert b["noise"] == f["noise"] and b["info_bits"] == 200000 and f["frames"] == 150
        before, fixed, new, left = (b[k] for k in ("info_err_before", "corrected_info", "introduced_info", "res_err"))
        assert 0 <= fixed <= before <= b["raw_err"] and 0 <= new <= left == before - fixed + new
        equal(b["ber_channel"], b["raw_err"] / b["coded_bits"])
        equal(b["ber_before"], before / b["info_bits"])
        equal(b["ber_decoded"], left / b["info_bits"])
        equal(b["correct_rate"], fixed / before if before else None)
        equal(b["net_reduction"], 1 - left / before if before else None)
        for k in ("uncoded", "coded"):
            ok = f[f"success_{k}"]
            assert 0 <= ok <= f["frames"]
            equal(f[f"fsr_{k}"], ok / f["frames"])
            equal(f[f"goodput_{k}"], ok * 128 * 8 * d["fs"] / f[f"samples_{k}"])


def check_acknowledgements(row, nbytes):
    assert row["acked"] == row["segments"] == math.ceil(nbytes / 115), row
    assert math.isfinite(row["ack_wait_s"]) and row["ack_wait_s"] >= 0


def check_transport():
    d = read("transport")
    assert len(d["window_trials"]) == 18 and len(d["noise"]) == 17
    assert len({(r["noise"], r["coding"]) for r in d["noise"]}) == len(d["noise"])
    for r in d["window_trials"] + d["noise"]:
        assert r["verified"]
        check_acknowledgements(r, r["bytes"])
        assert r["retx"] == r["retx_nak"] + r["retx_to"]
        equal(r["goodput"], r["bytes"] * 8 / r["time"])
    assert [r["window"] for r in d["window"]] == [1, 2, 4, 8, 16, 32]
    for r in d["window"]:
        trials = [x for x in d["window_trials"] if x["window"] == r["window"]]
        assert {x["trial"] for x in trials} == {1, 2, 3} and r in trials
        equal(r["time"], median(x["time"] for x in trials))
    assert d["flow_stats"]["acked"] == d["flow_stats"]["data_tx"] == 60
    assert all(len(x) == len(d["flow_columns"]) for x in d["flow"])
    assert all(a[0] <= b[0] for a, b in zip(d["flow"], d["flow"][1:]))
    assert all(a[3] <= b[3] for a, b in zip(d["flow"], d["flow"][1:]))
    # 最终采样必须覆盖最后一个 ACK，曲线不能在 59/60 时提前结束。
    assert d["flow"] and d["flow"][-1][2:] == [0, d["flow_stats"]["acked"], 8], d["flow"][-1:]


def check_concurrency():
    d = read("concurrency")
    assert len(d["switch_trials"]) == 2 * len(d["senders"])
    assert len(d["server_trials"]) == d["repeats"] * len(d["client_counts"])
    for x in d["switch_trials"] + list(d["burst"].values()):
        assert x["verified"] + x["missing"] == x["expected"]
        assert x["received"] == x["verified"] and not x["unexpected"] and not x["duplicates"]
        equal(x["delivered"], x["verified"] / x["expected"])
        if "senders" in x:
            key = "concurrent" if x["concurrent"] else "blocking"
            equal(x["delivered"], d[key][d["senders"].index(x["senders"])])
    assert d["burst"]["transport"]["verified"] == d["burst"]["raw"]["expected"] == 600
    for i, n in enumerate(d["client_counts"]):
        pairs = [p for p in d["server_trials"] if p["server"]["clients"] == n]
        assert len(pairs) == d["repeats"] == 3
        for p in pairs:
            assert p["server"]["sha256"] == p["server_serial"]["sha256"]
            equal(p["speedup"], p["server_serial"]["time"] / p["server"]["time"])
        for k in ("server", "server_serial"):
            for r in (p[k] for p in pairs):
                assert r["ok"] and not r["errors"] and r["clients"] == r["verified"] == r["served"] == n
                assert sorted(r["verified_clients"]) == list(range(1, n + 1))
            equal(d[k][i], median(p[k]["time"] for p in pairs))
        equal(d["server_speedup"][i], median(p["speedup"] for p in pairs))


def check_wireless_net():
    d = read("wireless_net")
    assert len({(r["noise"], r["scheme"]) for r in d["frame_trials"]}) == 35
    for r in d["frame_trials"]:
        assert r["frames"] == r["uplink_bad"] + r["forwarded_to_dst"] == 150
        assert r["verified"] + r["downlink_bad"] == r["forwarded_to_dst"]
        equal(r["delivery"], r["verified"] / r["frames"])
        equal(r["delivery"], d["delivery"][r["scheme"]][d["noises"].index(r["noise"])])
    assert len(d["transport"]) == 4
    assert all(r["ok"] and r["bytes"] == 20000 and r["fwd_to_dst"] > 0 for r in d["transport"].values())
    for r in d["transport"].values():
        check_acknowledgements(r, r["bytes"])


def check_adaptive():
    d = read("adaptive")
    assert d["frame_bytes"] == 141 and len(d["fsr"]) == 6
    for k, values in d["fsr"].items():
        assert len(values) == len(d["snr_db"]) == 22
        equal(d["threshold"][k], min((s for s, p in zip(d["snr_db"], values) if p >= .95), default=None))
    trials = {(r["noise"], r["scheme"], r["trial"]): r for r in d["trials"]}
    assert len(trials) == len(d["trials"]) == 24 and len(d["transfer"]) == 16 and len(d["pairs"]) == 3
    for r in trials.values():
        equal(r["elapsed"], r["connect_s"] + (r["data_s"] or 0))
        assert r["mcs_used"] == r["mcs_per_port"]["H1"]
        assert r["retx"] == r["retx_nak"] + r["retx_timeout"]
        assert r["source_samples"] > 0 and r["connect_s"] > 0
        if r["phase"] == "complete":
            check_acknowledgements(r, 20000)
            assert r["time"] == r["data_s"] > 0 and not r["reason"]
        else:
            assert r["ack_wait_s"] is None and 0 <= r["acked"] <= r["segments"]
            assert r["time"] is None and r["reason"] and r["phase"] in ("connect", "data")
    for r in d["transfer"]:
        runs = [v for (n, s, _), v in trials.items() if n == r["noise"] and s == r["scheme"]]
        assert len(runs) == (3 if r["noise"] == .1 else 1)
        assert r == sorted(runs, key=lambda t: t["time"] or math.inf)[len(runs) // 2]
    for p in d["pairs"]:
        a, b = (trials[.1, k, p["trial"]] for k in ("固定 BPSK", "自适应"))
        equal(p["speedup"], a["time"] / b["time"])
        equal(p["sample_saving"], 1 - b["source_samples"] / a["source_samples"])
    for k in ("speedup", "sample_saving"):
        equal(d["median_" + k], median(p[k] for p in d["pairs"]))


if __name__ == "__main__":
    if not __debug__:
        raise RuntimeError("请去掉 -O 后重新运行，结果复核依赖断言")
    checks = (check_tests, check_functional, check_curves, check_coding, check_transport,
              check_concurrency, check_wireless_net, check_adaptive)
    for check in checks:
        check()
        print("PASS", check.__name__)
    print("All saved-result checks passed.")
