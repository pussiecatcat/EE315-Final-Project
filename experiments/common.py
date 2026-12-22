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

from netsim.utils import seed_simulation

# 每个实验在独立进程中启动。多线程链路共用课程 Cable 的随机流，调度会影响结果。
SEED = int(os.environ.get("EE315_SEED", "2024"))
seed_simulation(SEED)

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
