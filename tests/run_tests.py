"""
单元/集成测试（无需 pytest）：python tests/run_tests.py
"""
import json
import os
from pathlib import Path
import platform
import sys
import tempfile
import threading
import traceback
import functools
from contextlib import contextmanager
from concurrent.futures import ThreadPoolExecutor
import time
import zlib

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import numpy as np

from cable import Cable
from netsim.app import Message, MFTPClient, MFTPServer
from netsim.coding import crc32, crc8, hamming74_decode, hamming74_encode, hamming74_metrics
from netsim.mac import Frame, Reassembler, fragment, max_message_len
from netsim.network import Network, build_p2p, build_star, build_two_switch
from netsim.phy import MOD_IDS, PREAMBLE_BITS, PhyConfig, PhyLayer
from netsim.transport import DATA, SEG_HDR, ConnectionError_, Segment, TransportLayer
from netsim.utils import Log, bits_to_bytes, bits_to_string, random_bits, seed_simulation, string_to_bits
from netsim.wireless import DiversityCable, EigenBeamformingCable

Log.quiet()
seed_simulation(315)
rng = np.random.default_rng(0)


def test_crc():
    for n in (0, 1, 13, 1000):
        d = bytes(rng.integers(0, 256, n, dtype=np.uint8))
        assert crc32(d) == zlib.crc32(d)
    assert crc8(b"123456789") == 0xF4


def test_hamming_corrects_single_errors():
    words = ((np.arange(16)[:, None] >> np.arange(3, -1, -1)) & 1).astype(np.uint8)
    info = np.repeat(words, 7, axis=0).ravel()
    code = hamming74_encode(info).reshape(-1, 7)
    code[np.arange(112), np.arange(112) % 7] ^= 1
    dec, n = hamming74_decode(code.ravel())
    assert (dec == info).all() and n == 112


def test_coding_counts_same_data_positions():
    info = np.zeros(12, dtype=np.uint8)
    rx = hamming74_encode(info)
    # 只有校验位出错时，信息位纠正比例没有分母。
    rx[0] ^= 1
    dec, _ = hamming74_decode(rx)
    stat = hamming74_metrics(info, rx, dec)
    assert stat["info_err_before"] == 0 and stat["correct_rate"] is None
    assert stat["net_reduction"] is None
    # 第二字的单个信息位被纠正，第三字的两个校验位错误导致误纠一个信息位。
    rx[[7 + 2, 14, 15]] ^= 1
    dec, _ = hamming74_decode(rx)
    stat = hamming74_metrics(info, rx, dec)
    assert stat["info_err_before"] == stat["corrected_info"] == stat["introduced_info"] == stat["res_err"] == 1
    assert stat["correct_rate"] == 1 and stat["net_reduction"] == 0


def test_string_bits_roundtrip():
    s = "Hello, 网络!"
    assert bits_to_string(string_to_bits(s)) == s


def test_phy_all_modulations():
    for mod in MOD_IDS:
        for cod in (False, True):
            p = PhyLayer(PhyConfig(sps=16))
            f = bytes(rng.integers(0, 256, 200, dtype=np.uint8))
            r = p.receive_frame(Cable(noise_level=0.05).transmit(p.transmit_frame(f, mod, cod)))
            assert r.data == f, (mod, cod, r.status)


def test_phy_noise_only_is_rejected():
    p = PhyLayer()
    r = p.receive_frame(np.random.normal(0, 0.5, 5000))
    assert r.data is None


def test_mac_crc_detects_corruption():
    raw = bytearray(Frame(1, 2, 1, 0, 0, 1, b"payload").to_bytes())
    assert Frame.from_bytes(bytes(raw)) is not None
    raw = bytearray(Frame(1, 2, 1, 0, 0, 1, bytes(128)).to_bytes())
    assert len(raw) == 141
    for index in range(8 * len(raw)):
        bit = 1 << (index % 8)
        raw[index // 8] ^= bit
        assert Frame.from_bytes(bytes(raw)) is None
        raw[index // 8] ^= bit


def test_fragment_reassembly_out_of_order():
    data = bytes(rng.integers(0, 256, 1000, dtype=np.uint8))
    fr = fragment(data, 2, 1, 1, 7, mtu=128)
    assert len(fr) == 8
    r = Reassembler()
    out = None
    for f in reversed(fr):
        out = r.add(Frame.from_bytes(f.to_bytes())) or out
    assert out == data


def test_p2p_long_message():
    net = build_p2p(noise_level=0.2).start()
    msg = "x" * 3000
    net.hosts["A"].send(0x0B, msg)
    src, data = net.hosts["B"].recv(5)
    net.stop()
    assert src == 0x0A and data.decode() == msg


def test_star_unicast_and_filtering():
    net = build_star(4, noise_level=0.2).start()
    H = net.hosts
    H["H1"].send(3, "to-3")
    assert H["H3"].recv(5) == (1, b"to-3")
    assert H["H2"].recv(0.3) is None and H["H4"].recv(0.3) is None
    H["H3"].send(1, "back")
    assert H["H1"].recv(5) == (3, b"back")
    assert net.switches["SW"]._lookup(1) == 0 and net.switches["SW"]._lookup(3) == 2
    net.stop()


def test_two_switch():
    net = build_two_switch(noise_level=0.2).start()
    net.hosts["H1"].send(4, "far")
    assert net.hosts["H4"].recv(5) == (1, b"far")
    net.stop()


def test_reliable_transport_with_loss():
    net = build_star(2, noise_level=0.2, drop_prob=0.15).start()
    ts, tc = TransportLayer(net.hosts["H2"]), TransportLayer(net.hosts["H1"])
    # 每个满载段（含 13 字节段头）恰好放入一个默认 MAC 载荷。
    assert SEG_HDR == 13 and tc.mss == 115
    full = Segment(100, 5, DATA, seq=1, ack=2, rwnd=32, data=bytes(tc.mss))
    assert len(full.to_bytes()) == net.hosts["H1"].mtu
    assert Segment.from_bytes(full.to_bytes()) == full
    lis = ts.listen(5)
    c = tc.connect(2, 5)
    s = lis.accept(5)
    data = os.urandom(8000)
    threading.Thread(target=c.send, args=(data,), daemon=True).start()
    assert s.recv(60) == data
    assert c.stats["retx"] > 0
    c.close(3)
    net.stop()


def test_mftp():
    with tempfile.TemporaryDirectory() as root:
        net = build_star(2, noise_level=0.3).start()
        server = MFTPServer(TransportLayer(net["H2"]), root)
        cli = MFTPClient(TransportLayer(net["H1"]), 2)
        try:
            blob = rng.bytes(3000)
            for name in ("a.bin", "lab  通信 notes.txt"):
                assert cli.put(name, blob).code == 201
                assert cli.get(name).body == blob
                assert cli.head(name).code == 200
                assert name in [item[0] for item in cli.list()]
                assert cli.delete(name).code == 204
            assert cli.get("none").code == 404
            assert cli.get("../x").code == 400
        finally:
            cli.close()
            server.stop()
            net.stop()


def test_message_integrity_check():
    raw = bytearray(Message("GET / MFTP/1.0", {}, b"abc").encode())
    raw[-1] ^= 1
    try:
        Message.decode(bytes(raw))
        assert False
    except ValueError:
        pass


# ---------------------------------------------------------------- 审查后新增的回归测试
def test_bitstream_exact_length():
    p = PhyLayer()
    for n in (1, 7, 13, 61):
        bits = random_bits(n, rng)
        r = p.receive_frame(Cable(noise_level=0.2).transmit(p.transmit_bits(bits)))
        assert r.bits.size == n and (r.bits == bits).all()


def test_sync_large_offset_and_preamble_in_payload():
    p = PhyLayer()
    f = bits_to_bytes(np.tile(PREAMBLE_BITS, 4))            # 载荷里含前导码图案
    rx = np.concatenate([np.random.normal(0, 0.2, 5000), Cable(noise_level=0.2).transmit(p.transmit_frame(f))])
    assert p.receive_frame(rx).data == f


def test_reassembler_rejects_mixed_messages():
    r = Reassembler()
    a = fragment(b"A" * 200, 2, 1, 1, 5)
    b = fragment(b"B" * 200, 2, 1, 1, 5)
    assert r.add(a[0]) is None and r.add(b[1]) is None and r.crc_fail == 1
    big = Frame(2, 1, 1, 40000, 0, 1, b"x")                 # MSGID 16 位
    assert Frame.from_bytes(big.to_bytes()).msg_id == 40000
    try:
        fragment(b"x" * (max_message_len() + 1), 2, 1, 1, 0)
        assert False
    except ValueError:
        pass


def test_loopback_and_invalid_dst():
    net = build_star(2).start()
    h = net.hosts["H1"]
    assert h.send(1, "self") == 0 and h.recv(1) == (1, b"self")
    for bad in (0, 300, -1):
        try:
            h.send(bad, "x")
            assert False
        except ValueError:
            pass
    net.stop()


def test_stp_breaks_loop():
    net = Network()
    s1 = net.add_switch("S1", 3); s2 = net.add_switch("S2", 3); s3 = net.add_switch("S3", 3)
    h1 = net.add_host("H1", 1); h2 = net.add_host("H2", 2)
    net.link(h1, (s1, 0)); net.link(h2, (s2, 0))
    net.link((s1, 1), (s2, 1)); net.link((s2, 2), (s3, 0)); net.link((s3, 1), (s1, 2))
    net.start()
    assert sum(r == "blocked" for s in net.switches.values() for r in s.port_role) == 1
    h1.send(0xFF, "bc")
    time.sleep(0.8)
    fwd = sum(s.stats["fwd"] for s in net.switches.values())
    time.sleep(0.8)
    assert fwd == sum(s.stats["fwd"] for s in net.switches.values()) and fwd <= 6      # 无广播风暴
    assert h2.recv(1) == (1, b"bc")
    h1.send(2, "u")
    assert h2.recv(2) == (1, b"u")
    net.stop()


def test_rst_and_port_exhaustion():
    net = build_star(2).start()
    tc = TransportLayer(net.hosts["H1"]); TransportLayer(net.hosts["H2"])
    t0 = time.time()
    try:
        tc.connect(2, 77)
        assert False
    except ConnectionError_ as e:
        assert "refused" in str(e) and time.time() - t0 < 2
    for p in range(100, 255):
        tc.conns[(p, 9, 9)] = object()
    try:
        tc.connect(2, 9)
        assert False
    except ConnectionError_ as e:
        assert "no free" in str(e)
    tc.conns.clear()
    net.stop()


def test_zero_window_probe_not_counted_as_retx():
    net = build_star(2, noise_level=0.0).start()
    ts, tc = TransportLayer(net.hosts["H2"], rcv_buf=2), TransportLayer(net.hosts["H1"])
    lis = ts.listen(9); c = tc.connect(2, 9); s = lis.accept(3)
    # 接收缓冲 2 段、应用暂不读：后两条消息的 send 会阻塞在窗口外，放到后台线程
    threading.Thread(target=lambda: [c.send(bytes([i]) * 50) for i in range(4)], daemon=True).start()
    time.sleep(0.8)                                            # 窗口为 0 期间发送端只发 PROBE
    assert c.stats["probe"] > 0 and c.stats["retx"] == 0
    assert [s.recv(5)[0] for _ in range(4)] == [0, 1, 2, 3]
    c.close(3)
    net.stop()


def test_adaptive_mcs():
    for noise, expect in ((0.05, "qam16"), (0.6, "bpsk")):
        net = build_star(2, PhyConfig(adaptive=True), noise_level=noise).start()
        ts, tc = TransportLayer(net.hosts["H2"]), TransportLayer(net.hosts["H1"])
        lis = ts.listen(9); c = tc.connect(2, 9); s = lis.accept(3)
        data = os.urandom(6000)
        threading.Thread(target=c.send, args=(data,), daemon=True).start()
        assert s.recv(30) == data
        used = net.hosts["H1"].nic.mcs_used
        assert max(used, key=used.get)[0] == expect, used
        c.close(2)
        net.stop()


def test_wireless_diversity_in_network():
    res = {}
    for nr in (1, 4):
        net = build_p2p(cable_cls=functools.partial(DiversityCable, n_rx=nr), noise_level=0.4).start()
        for i in range(40):
            net.hosts["A"].send(0x0B, bytes([i]) * 128)
        n = 0
        while net.hosts["B"].recv(0.4) is not None:
            n += 1
        res[nr] = n
        net.stop()
    assert res[4] >= 38 and res[4] > res[1], res


def test_unique_device_addresses_and_names():
    net = Network()
    net.add_host("H1", 1)
    net.add_switch("SW", 2)
    for add, name, arg in [(net.add_host, "H2", 1), (net.add_host, "SW", 2),
                           (net.add_switch, "H1", 2), (net.add_switch, "SW", 3)]:
        try:
            add(name, arg)
        except ValueError:
            continue
        raise AssertionError("accepted duplicate")
    assert len(net.hosts) == len(net.switches) == 1


def test_duplicate_fragment():
    data = rng.bytes(300)
    frames = fragment(data, 2, 1, 1, 42)
    r = Reassembler()
    assert [r.add(frames[i]) for i in (0, 1, 1, 2)] == [None, None, None, data]
    assert not r.pending() and r.reset == 0
    conflict = fragment(b"Z" * 300, 2, 1, 1, 42)
    r.add(frames[0])
    assert [r.add(f) for f in conflict] == [None, None, b"Z" * 300]
    assert r.reset == 1


def test_initial_peer_window():
    net = build_star(2, noise_level=0, latency=.005).start()
    try:
        listener = TransportLayer(net["H2"], rcv_buf=32).listen(12)
        c = TransportLayer(net["H1"], rcv_buf=1).connect(2, 12)
        s = listener.accept(3)
        assert s.peer_rwnd == 1
        s.send(b"one")
        assert s.flush(3) and s.peer_rwnd == 0
        with ThreadPoolExecutor(max_workers=1) as pool:
            task = pool.submit(s.send, b"two", 3)
            assert c.recv(2) == b"one" and c.recv(2) == b"two"
            task.result()
        assert not c.stats["overflow_drop"]
    finally:
        net.stop()


def test_cancel_unsent_message():
    net = build_star(2, noise_level=0).start()
    try:
        listener = TransportLayer(net["H2"], rcv_buf=1).listen(12)
        c = TransportLayer(net["H1"]).connect(2, 12)
        s = listener.accept(3)
        c.send(b"first")
        assert c.flush(3) and c.peer_rwnd == 0
        try:
            c.send(b"cancel", timeout=.1)
            assert False
        except ConnectionError_ as err:
            assert str(err) == "send timeout"
        assert not c.send_buf and c.state == "ESTABLISHED"
        assert s.recv(2) == b"first"
        c.send(b"next", timeout=3)
        assert s.recv(2) == b"next"
    finally:
        net.stop()


def test_queued_data_does_not_time_out_before_dispatch():
    # 一条连接占住主机发送线程，另一条连接只能排队。即使计时器触发也不应重传。
    net = build_star(2, noise_level=0).start()
    ready, release = threading.Event(), threading.Event()
    try:
        listener = TransportLayer(net["H2"]).listen(12)
        tx = TransportLayer(net["H1"], init_rto=.05)
        first, second = tx.connect(2, 12), tx.connect(2, 12)
        a, b = listener.accept(2), listener.accept(2)
        original = net["H1"].send

        def busy(*args, **kwargs):
            ready.set()
            release.wait(3)
            return original(*args, **kwargs)

        net["H1"].send = busy
        first.send(b"busy")
        assert ready.wait(2)
        data = b"pending" * 80
        second.send(data)
        second.on_tick(time.monotonic() + 1)
        assert second.stats["data_tx"] == second.stats["timeouts"] == second.stats["retx"] == 0
        release.set()
        assert a.recv(2) == b"busy" and b.recv(2) == data and second.flush(2)
        assert second.stats["data_tx"] == 5 and not second.stats["retx"]
    finally:
        release.set()
        net.stop()


def test_partial_send_aborts_connection():
    net = build_star(2, noise_level=0, latency=.04).start()
    try:
        listener = TransportLayer(net["H2"]).listen(12)
        c = TransportLayer(net["H1"], window=1).connect(2, 12)
        s = listener.accept(3)
        try:
            c.send(bytes(300), timeout=.05)
            assert False
        except ConnectionError_ as err:
            assert str(err) == "send timeout"
        assert c.state == "BROKEN" and not c.send_buf and c.stats["data_tx"] == 1
        assert s.recv(2) is None and s.state == "BROKEN"
    finally:
        net.stop()


def test_stop_reaps_workers_and_unblocks_waiters():
    for _ in range(3):
        net = build_star(2, noise_level=0, latency=.002).start()
        a, b = TransportLayer(net["H1"]), TransportLayer(net["H2"])
        listener = b.listen(12)
        c = a.connect(2, 12)
        assert listener.accept(3) is not None
        workers = [w._worker for w in net.wires] + a._workers + b._workers + net["SW"]._workers
        with ThreadPoolExecutor(max_workers=2) as pool:
            pending = [pool.submit(c.recv, 5), pool.submit(listener.accept, 5)]
            time.sleep(.03)
            net.stop()
            assert all(f.result(timeout=1) is None for f in pending)
        assert all(not w.is_alive() for w in workers)
        assert not a.conns and not b.conns


def test_mimo_svd_phy_and_star():
    beam = EigenBeamformingCable(noise_level=0, rng=np.random.default_rng(17))
    wave = np.linspace(-1., 1., 127)
    rx = beam.transmit(wave)
    top = np.linalg.svd(beam.channel.H, compute_uv=False)[0]
    assert np.allclose(rx, np.exp(-.1) * top * wave)
    assert all(len(path.last_input_signal) == len(wave) for pair in beam.paths for path in pair)
    net = build_star(3, cable_cls=EigenBeamformingCable, noise_level=.2).start()
    try:
        net["H1"].send(3, b"hello MIMO")
        net.drain_star()
        assert net["H3"].recv(0) == (1, b"hello MIMO") and net["H2"].recv(0) is None
        assert net["SW"].stats["fwd"] >= 1
        listener = TransportLayer(net["H3"]).listen(9)
        c = TransportLayer(net["H1"]).connect(3, 9)
        s = listener.accept(3)
        payload = rng.bytes(5000)
        c.send(payload, timeout=10)
        assert s.recv(10) == payload and c.flush(5)
        assert all(net["SW"].ports[j].tx_wire.cable.last_gain is not None for j in (0, 2))
    finally:
        net.stop()


@contextmanager
def _close_pair(rto=.20, **kw):
    net = build_star(3, noise_level=0).start()
    try:
        listener = TransportLayer(net["H3"]).listen(12)
        sender = TransportLayer(net["H1"], init_rto=rto, min_rto=rto, **kw).connect(3, 12)
        receiver = listener.accept(3)
        assert receiver is not None
        yield sender, receiver
    finally:
        net.stop()


def _must_fail(action, expected):
    try:
        action()
    except ConnectionError_ as exc:
        assert expected in str(exc), str(exc)
    else:
        raise AssertionError(f"没有报告预期的连接错误 {expected}")


def test_close_last_data_loss_retries_before_fin():
    # 先丢掉末条数据。短时关闭必须可重试，不能先发 FIN 让对端读到 EOF。
    with _close_pair() as (c, s):
        wire = c.tl.host.nic.tx_wire
        wire.drop_prob = 1
        c.send(b"last")
        _must_fail(lambda: c.close(.05), "unacknowledged data")
        assert c.unacked and not s.peer_closed and c.ctrl_pending is None
        _must_fail(lambda: c.send(b"too late"), "closing")
        wire.drop_prob = 0
        c.close(3)
        assert s.recv(1) == b"last" and s.recv(1) is None
        assert c.stats["acked"] == c.stats["data_tx"] == 1 and c.stats["retx"] >= 1
        assert not c.tl.conns
        c.close(0)  # 成功关闭后可重复调用


def test_close_lost_ack_no_duplicate_delivery():
    with _close_pair() as (c, s):
        wire = s.tl.host.nic.tx_wire
        wire.drop_prob = 1
        c.send(b"once")
        assert s.recv(1) == b"once"
        _must_fail(lambda: c.close(.03), "unacknowledged data")
        assert not s.peer_closed
        wire.drop_prob = 0
        c.close(3)
        assert c.stats["acked"] == 1 and s.stats["dup_rx"] >= 1
        assert s.recv(1) is None and not s.msgs


def test_close_continuous_loss_one_deadline_and_abort():
    with _close_pair(rto=.05) as (c, s):
        c.tl.host.nic.tx_wire.drop_prob = 1
        c.send(b"still pending")
        start = time.monotonic()
        _must_fail(lambda: c.close(.25), "unacknowledged data")
        assert time.monotonic() - start < .45
        assert c.unacked and not c.stats["acked"] and not s.peer_closed
        c.tl.host.nic.tx_wire.drop_prob = 0
        c.abort()
        assert not c.tl.conns and s.recv(1) is None and s.state == "BROKEN"


def test_close_fin_ack_timeout_is_distinct():
    with _close_pair() as (c, s):
        c.send(b"done")
        assert s.recv(1) == b"done" and c.flush(2)
        s.tl.host.nic.tx_wire.drop_prob = 1
        _must_fail(lambda: c.close(.05), "FIN")
        assert c.state == "FIN_WAIT" and not c.unacked
        s.tl.host.nic.tx_wire.drop_prob = 0
        c.close(3)
        assert c.state == "CLOSED" and not c.tl.conns and c.stats["ctrl_retx"] >= 1


def test_close_retry_exhaustion_is_not_success():
    with _close_pair(rto=.05, max_retries=0) as (c, s):
        c.tl.host.nic.tx_wire.drop_prob = 1
        _must_fail(lambda: c.close(2), "FIN")
        assert c.state == "BROKEN" and not c.tl.conns


def test_close_no_success_on_concurrent_stop():
    with _close_pair() as (c, s):
        c.tl.host.nic.tx_wire.drop_prob = 1
        c.send(b"will not arrive")
        with ThreadPoolExecutor(max_workers=1) as pool:
            closing = pool.submit(c.close, 5)
            with c.cv:
                assert c.cv.wait_for(lambda: c._closing, timeout=1)
            c.tl.stop()
            _must_fail(lambda: closing.result(1), "unacknowledged data")
            assert not s.msgs


def test_confirmed_stats_wait_for_last_ack():
    # 暂停最后一个 ACK，精确复现实验中 recv 已返回但发送端计数尚未更新的时刻。
    from unittest.mock import patch
    with _close_pair(rto=.5) as (c, s):
        release, pending = threading.Event(), threading.Event()

        # 在反向线路上暂存确认，不能占住接收端的连接锁。
        wire = s.tl.host.nic.tx_wire
        real_send = wire.send
        def delay(signal):
            if wire.stats["bursts"] == 53:  # 1 次握手响应 + 前 52 个 ACK
                pending.set()
                assert release.wait(3)
            real_send(signal)

        with patch.object(wire, "send", side_effect=delay), ThreadPoolExecutor(max_workers=1) as pool:
            try:
                data = b"x" * 6000
                c.send(data)
                assert s.recv(3) == data and pending.wait(1)
                assert c.stats["acked"] < 53 and not c.flush(0)
                _must_fail(lambda: c.confirmed_stats(0), "unacknowledged data")
                final = pool.submit(c.confirmed_stats, 3)
                assert not final.done()
            finally:
                release.set()
            snapshot = final.result(3)
        assert snapshot["acked"] == snapshot["data_tx"] == 53
        c.send(b"independent snapshot")
        assert s.recv(1) == b"independent snapshot"
        c.close(2)
        assert snapshot["acked"] == 53 and c.stats["acked"] == 54


def test_close_drains_queued_segments_at_zero_window():
    with _close_pair() as (c, s):
        with c.cv:
            c.peer_rwnd = 0
            c.last_probe = time.monotonic()
        with ThreadPoolExecutor(max_workers=1) as pool:
            sending = pool.submit(c.send, b"queued", 3)
            with c.cv:
                assert c.cv.wait_for(lambda: bool(c.send_buf), timeout=1)
            _must_fail(lambda: c.close(.01), "unacknowledged data")
            assert not s.peer_closed
            sending.result(3)
        c.close(2)
        assert s.recv(1) == b"queued" and s.recv(1) is None
        assert c.stats["probe"] and c.stats["acked"] == 1


def test_close_default_recovers_last_frame_in_one_call():
    from unittest.mock import patch
    with _close_pair(rto=.10) as (c, s):
        wire = c.tl.host.nic.tx_wire
        original = wire.send

        def lose_first(signal):
            wire.drop_prob = 1 if wire.stats["dropped"] == 0 else 0
            original(signal)

        with patch.object(wire, "send", side_effect=lose_first):
            c.send(b"end")
            c.close()
        assert wire.stats["dropped"] == 1 and c.stats["retx"] >= 1
        assert s.recv(1) == b"end" and s.recv(1) is None
        assert c.confirmed_stats(0)["acked"] == 1


def test_demo_reports_confirmed_segments():
    import subprocess
    demo = Path(__file__).resolve().parents[1] / "demos" / "demo_level3.py"
    run = subprocess.run([sys.executable, "-X", "utf8", str(demo), "transport", "--seed", "315"],
                         stdout=subprocess.PIPE, stderr=subprocess.STDOUT, encoding="utf-8", timeout=100)
    assert not run.returncode and "Traceback" not in run.stdout, run.stdout[-1200:]
    assert "已确认数据段 53/53" in run.stdout and "已确认 8/8" in run.stdout


def test_fragment_boundaries():
    net = build_p2p(noise_level=.1).start()
    try:
        for n in (0, 1, 127, 128, 129, 256, 938, 1000, max_message_len()):
            data = rng.bytes(n)
            count = net["A"].send(11, data)
            assert count == (1 if n <= 128 else (n + 4 + 127) // 128)
            assert net["B"].recv(15) == (10, data)
        try:
            net["A"].send(11, bytes(max_message_len() + 1))
            assert False
        except ValueError:
            pass
    finally:
        net.stop()


def test_interhost_signal_path():
    from unittest.mock import patch
    net = build_star(3, noise_level=0).start()
    try:
        # 切断仿真波形，远端不应再收到任何应用消息。本机回环仍然可用。
        with patch.object(Cable, "transmit", lambda wire, x: np.zeros_like(x)):
            net["H1"].send(3, b"remote")
            net.drain_star()
            assert net["H3"].recv(0) is None
            net["H1"].send(1, b"self")
            assert net["H1"].recv(0) == (1, b"self")
        net["H1"].send(3, b"restored")
        net.drain_star()
        assert net["H3"].recv(0) == (1, b"restored")
    finally:
        net.stop()


if __name__ == "__main__":
    tests = [(k, v) for k, v in list(globals().items()) if k.startswith("test_")]
    if not __debug__:
        raise RuntimeError("测试需要启用 assert，请勿使用 python -O")
    passed, failed = [], []
    for name, fn in tests:
        try:
            fn()
            passed.append(name)
            print(f"PASS  {name}")
        except Exception:
            failed.append(name)
            print(f"FAIL  {name}")
            traceback.print_exc()
    print(f"\n{len(passed)}/{len(tests)} passed")
    if "--save" in sys.argv:
        import matplotlib
        output = Path(__file__).resolve().parents[1] / "results" / "tests.json"
        output.parent.mkdir(exist_ok=True)
        output.write_text(json.dumps({"passed": passed, "failed": failed, "python": platform.python_version(),
                                     "numpy": np.__version__, "matplotlib": matplotlib.__version__,
                                     "system": platform.system()}, indent=1) + "\n", encoding="utf-8")
    sys.exit(int(bool(failed)))
