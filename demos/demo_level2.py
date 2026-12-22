"""
Level 2 演示：星型拓扑多主机通信
  H1..H4 通过各自的全双工 Cable 连到交换机 SW（不是全连接）
  1. 首次通信：交换机学习源地址，目的未知 -> 泛洪；其他主机按目的地址过滤
  2. 回复：交换机已学到地址 -> 查表单播转发
  3. 广播
  4. 多主机同时发送
  5. 两台交换机级联（多跳转发）
  6. 三台交换机成环：生成树（STP）阻塞冗余端口，防止广播风暴

用法: python demos/demo_level2.py [--step] [--seed N] [--log=新文件.log]
"""
import time
from concurrent.futures import ThreadPoolExecutor

from _common import pause  # noqa

from netsim.network import Network, build_star, build_two_switch
from netsim.utils import Log, banner


def show_table(sw):
    print(f"  [{sw.name} 转发表]\n{sw.table_str()}")


def main():
    banner("星型拓扑: H1(0x01) H2(0x02) H3(0x03) H4(0x04) <-> SW")
    net = build_star(4, noise_level=0.2).start()
    H, sw = net.hosts, net.switches["SW"]
    show_table(sw)

    banner("1. H1 -> H3（交换机还不认识 H3：学习 H1 + 泛洪）")
    H["H1"].send(0x03, "Hi H3, this is H1")
    print("  H3 收到:", H["H3"].recv(5))
    net.drain_star()
    if H["H2"].recv(0) is not None or H["H4"].recv(0) is not None:
        raise RuntimeError("非目标主机收到单播")
    print(f"  H2/H4 收到了泛洪帧但目的地址不是自己，已丢弃: H2.not_mine={H['H2'].stats['not_mine']}, "
          f"H4.not_mine={H['H4'].stats['not_mine']}")
    show_table(sw)
    pause()

    banner("2. H3 -> H1（交换机已学到 H1 在端口 0：查表单播）")
    H["H3"].send(0x01, "Hello H1, got your message")
    print("  H1 收到:", H["H1"].recv(5))
    show_table(sw)
    pause()

    banner("3. H2 广播 (目的地址 0xFF)")
    H["H2"].send(0xFF, "broadcast from H2")
    for n in ("H1", "H3", "H4"):
        print(f"  {n} 收到:", H[n].recv(5))
    show_table(sw)
    pause()

    banner("4. 多主机同时发送：H1->H2, H2->H3, H3->H4, H4->H1 各 5 条")
    Log.set_levels(SW=False, MAC=False)
    pairs = [("H1", 2), ("H2", 3), ("H3", 4), ("H4", 1)]
    def payload(src, dst, i):
        return (f"{src}->0x{dst:02X} #{i} " + "x" * 150).encode()

    def go(src, dst):
        for i in range(5):
            H[src].send(dst, payload(src, dst, i))

    with ThreadPoolExecutor(max_workers=4) as workers:
        runs = [workers.submit(go, *pair) for pair in pairs]
        for run in runs:
            run.result()
    net.drain_star()
    for src, dst in pairs:
        host = H[f"H{dst}"]
        got = []
        while (m := host.recv(0)) is not None:
            got.append(m)
        expected = [(H[src].addr, payload(src, dst, i)) for i in range(5)]
        if sorted(got) != sorted(expected):
            raise RuntimeError(f"{host.name} 收到的来源、序号或内容不符")
        print(f"  {host.name} 从 {src} 收到 {len(got)} 条，逐条核验通过")
    print(f"  交换机统计: {dict(sw.stats)}")
    net.stop()
    Log.set_levels(SW=True, MAC=True)
    pause()

    banner("5. 两台交换机级联: H1,H2 - SW1 === SW2 - H3,H4")
    net2 = build_two_switch(noise_level=0.2).start()
    H2 = net2.hosts
    H2["H1"].send(0x04, "H1 -> H4 across two switches")
    print("  H4 收到:", H2["H4"].recv(5))
    H2["H4"].send(0x01, "H4 -> H1 reply")
    print("  H1 收到:", H2["H1"].recv(5))
    for s in net2.switches.values():
        show_table(s)
    net2.stop()
    pause()

    banner("6. 三台交换机成环 S1-S2-S3-S1：生成树 BPDU 经 Cable 交换，阻塞冗余端口")
    net3 = Network()
    s1 = net3.add_switch("S1", 3); s2 = net3.add_switch("S2", 3); s3 = net3.add_switch("S3", 3)
    h1 = net3.add_host("H1", 1); h2 = net3.add_host("H2", 2)
    net3.link(h1, (s1, 0)); net3.link(h2, (s2, 0))
    net3.link((s1, 1), (s2, 1)); net3.link((s2, 2), (s3, 0)); net3.link((s3, 1), (s1, 2))
    net3.start()
    for s in net3.switches.values():
        print(f"  {s.name}: 根桥={s.root_id} 到根代价={s.root_cost} 端口角色={s.port_role}")
    h1.send(0xFF, "broadcast in a loop")
    time.sleep(1.0)
    first = {s.name: s.stats["fwd"] for s in net3.switches.values()}
    print("  H2 收到:", h2.recv(1))
    time.sleep(1.0)
    second = {s.name: s.stats["fwd"] for s in net3.switches.values()}
    print("  1 s / 2 s 转发帧数:", first, second, "计数稳定:", first == second)
    net3.stop()


if __name__ == "__main__":
    main()
