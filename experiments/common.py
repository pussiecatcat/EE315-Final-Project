"""实验公共设置：路径、绘图风格、理论公式"""
import math
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)
FIG_DIR = os.path.join(ROOT, "figures")
DATA_DIR = os.path.join(ROOT, "results")
os.makedirs(FIG_DIR, exist_ok=True)
os.makedirs(DATA_DIR, exist_ok=True)

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np

plt.rcParams.update({
    "figure.dpi": 130, "savefig.dpi": 200, "font.size": 10, "axes.grid": True,
    "grid.alpha": 0.3, "axes.spines.top": False, "axes.spines.right": False,
    "legend.frameon": False,
})
COLORS = ["#2a6fdb", "#e4572e", "#17a398", "#f2a541", "#8e5cc4", "#5b6770", "#c2185b"]

# 统一随机种子：Cable 使用 numpy 全局随机数。单线程实验可完全复现；
# 多线程网络实验中各线程抽取随机数的次序取决于调度，结果会有统计范围内的小幅差异。
SEED = int(os.environ.get("EE315_SEED", "2024"))
np.random.seed(SEED)

ATT = math.exp(-0.1 * 100 / 100)   # Cable 默认 length=100, attenuation=0.1 时的幅度衰减


def Q(x):
    x = np.asarray(x, dtype=float)
    return 0.5 * np.vectorize(math.erfc)(x / math.sqrt(2))


def save(fig, name):
    p = os.path.join(FIG_DIR, name)
    fig.savefig(p, bbox_inches="tight")
    plt.close(fig)
    print(f"  saved {p}")
    return p
