"""
单元/集成测试（无需 pytest）：python tests/run_tests.py
"""
import os
import sys
import tempfile
import threading
import traceback
import functools
import time
import zlib

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import numpy as np

from cable import Cable
from netsim.app import Message, MFTPClient, MFTPServer
from netsim.coding import crc32, crc8, hamming74_decode, hamming74_encode
from netsim.mac import Frame, Reassembler, fragment, max_message_len
from netsim.network import Network, build_p2p, build_star, build_two_switch
from netsim.phy import MOD_IDS, PREAMBLE_BITS, PhyConfig, PhyLayer
from netsim.transport import ConnectionError_, TransportLayer
from netsim.utils import Log, bits_to_bytes, bits_to_string, random_bits, string_to_bits
from netsim.wireless import DiversityCable

Log.quiet()
rng = np.random.default_rng(0)


def test_crc():
    for n in (0, 1, 13, 1000):
        d = bytes(rng.integers(0, 256, n, dtype=np.uint8))
        assert crc32(d) == zlib.crc32(d)
    assert crc8(b"123456789") == 0xF4


def test_hamming_corrects_single_errors():
    info = rng.integers(0, 2, 4000, dtype=np.uint8)
    code = hamming74_encode(info)
    pos = np.arange(0, code.size, 7) + rng.integers(0, 7, code.size // 7)
    code[pos] ^= 1
    dec, n = hamming74_decode(code)
    assert (dec == info).all() and n == info.size // 4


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
    raw[9] ^= 0x10
    assert Frame.from_bytes(bytes(raw)) is None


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
    root = tempfile.mkdtemp()
    net = build_star(2, noise_level=0.3).start()
    MFTPServer(TransportLayer(net.hosts["H2"]), root)
    cli = MFTPClient(TransportLayer(net.hosts["H1"]), 2)
    blob = os.urandom(3000)
    assert cli.put("a.bin", blob).code == 201
    assert cli.get("a.bin").body == blob
    assert cli.get("none").code == 404
    assert cli.get("../x").code == 400
    assert cli.delete("a.bin").code == 204
    cli.close()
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


if __name__ == "__main__":
    tests = [(k, v) for k, v in list(globals().items()) if k.startswith("test_")]
    fails = 0
    for name, fn in tests:
        try:
            fn()
            print(f"PASS  {name}")
        except Exception:
            fails += 1
            print(f"FAIL  {name}")
            traceback.print_exc()
    print(f"\n{len(tests) - fails}/{len(tests)} passed")
    sys.exit(1 if fails else 0)
