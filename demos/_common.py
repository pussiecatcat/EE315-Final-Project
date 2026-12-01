import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

import numpy as np

STEP = "--step" in sys.argv     # 录屏时加 --step，每一步按回车继续

# --seed N 固定随机种子（默认 315）。Cable 使用 numpy 全局随机数，单线程部分可完全复现；
# 多线程网络演示中各线程抽取随机数的先后次序取决于调度，数值仍可能有小幅差异。
SEED = int(sys.argv[sys.argv.index("--seed") + 1]) if "--seed" in sys.argv else 315
np.random.seed(SEED)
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
        input(f"\n>>> {msg}")
