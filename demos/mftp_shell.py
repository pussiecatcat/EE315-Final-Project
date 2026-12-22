"""
交互式 MFTP 客户端（现场演示用）

在一个进程内搭建星型网络：H1 = 你的客户端，H4 = MFTP 服务器（根目录 demos/server_files/）
命令: ls | get <name> | put <local-path> [remote-name] | head <name> | rm <name> | echo <text>
      noise <level>（修改所有线路噪声）| stats | quit

用法: python demos/mftp_shell.py [--noise 0.5] [--coding]
"""
import os
import shlex
import sys

from _common import ROOT  # noqa

from netsim.app import MFTPClient, MFTPServer
from netsim.network import build_star
from netsim.phy import PhyConfig
from netsim.transport import TransportLayer
from netsim.utils import Log


def main():
    noise = float(sys.argv[sys.argv.index("--noise") + 1]) if "--noise" in sys.argv else 0.3
    coding = "--coding" in sys.argv
    Log.set_levels(SW=False, MAC=False, TP=True, ERR=False, APP=True)
    root = os.path.join(ROOT, "demos", "server_files")
    os.makedirs(root, exist_ok=True)
    dl = os.path.join(ROOT, "demos", "downloads")
    os.makedirs(dl, exist_ok=True)
    net = build_star(4, PhyConfig(coding=coding), noise_level=noise).start()
    MFTPServer(TransportLayer(net.hosts["H4"]), root)
    cli = MFTPClient(TransportLayer(net.hosts["H1"]), 4)
    print(f"已连接 MFTP 服务器 H4 (0x04:21)，noise={noise}，信道编码={'Hamming(7,4)' if coding else '关'}。输入 help 查看命令。")
    while True:
        try:
            line = input("mftp> ").strip()
        except (EOFError, KeyboardInterrupt):
            break
        if not line:
            continue
        try:
            cmd, *a = shlex.split(line)
            if cmd in ("quit", "exit"):
                break
            elif cmd == "help":
                print(__doc__)
            elif cmd == "ls":
                for r in cli.list():
                    print(f"  {r[0]:<24}{r[1]:>8} B   sha256:{r[2]}")
            elif cmd == "get":
                r = cli.get(a[0], save_to=os.path.join(dl, a[0]))
                print(f"  {r.code} {r.reason}" + (f"，已保存到 demos/downloads/{a[0]} ({len(r.body)}B)" if r.ok else ""))
            elif cmd == "put":
                with open(a[0], "rb") as f:
                    data = f.read()
                r = cli.put(a[1] if len(a) > 1 else os.path.basename(a[0]), data)
                print(f"  {r.code} {r.reason}")
            elif cmd == "head":
                r = cli.head(a[0])
                print(f"  {r.code} {r.reason} {r.headers}")
            elif cmd == "rm":
                r = cli.delete(a[0])
                print(f"  {r.code} {r.reason}")
            elif cmd == "echo":
                r = cli.echo(" ".join(a).encode())
                print(f"  {r.code} {r.text()}")
            elif cmd == "noise":
                for w in net.wires:
                    w.cable.noise_level = float(a[0])
                print(f"  所有线路 noise_level = {a[0]}")
            elif cmd == "stats":
                print("  连接:", dict(cli.conn.stats))
                print("  交换机:", dict(net.switches["SW"].stats))
            else:
                print("  未知命令，输入 help")
        except Exception as e:
            print("  错误:", e)
    cli.close()
    net.stop()


if __name__ == "__main__":
    main()
