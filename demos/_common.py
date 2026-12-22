import os
import re
import sys
import threading

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)


class _Transcript:
    """保留真实终端输出，同时将演示过程写入指定的 UTF-8 文件。"""

    def __init__(self, console, path):
        self.console = console
        self.file = open(path, "x", encoding="utf-8")
        self.lock = threading.Lock()

    def write(self, text):
        with self.lock:
            n = self.console.write(text)
            self.file.write(re.sub(r"\x1b\[[0-9;]*m", "", text))
            return n

    def flush(self):
        with self.lock:
            self.console.flush()
            self.file.flush()

    def __getattr__(self, key):
        return getattr(self.console, key)


for option in sys.argv[1:]:
    if option.startswith("--log="):
        sys.stdout = _Transcript(sys.stdout, option.split("=", 1)[1])
        break

import numpy as np

STEP = "--step" in sys.argv     # 录屏时加 --step，每一步按回车继续

from netsim.utils import seed_simulation

# 固定载荷、设备随机源及 Cable 的初始种子。多线程的运行次序仍会影响结果。
SEED = int(sys.argv[sys.argv.index("--seed") + 1]) if "--seed" in sys.argv else 315
seed_simulation(SEED)
RNG = np.random.default_rng(SEED)


def args():
    """去掉 --step / --seed N 之后的位置参数"""
    out, skip = [], False
    for a in sys.argv[1:]:
        if skip:
            skip = False
            continue
        if a == "--seed":
            skip = True
            continue
        if not a.startswith("--"):
            out.append(a)
    return out


def pause(msg="按回车继续..."):
    if STEP:
        print(f"\n>>> {msg}", end="", flush=True)
        input()
        if isinstance(sys.stdout, _Transcript):
            # 回车的回显由终端完成，文本副本也需另起一行。
            with sys.stdout.lock:
                sys.stdout.file.write("\n")
