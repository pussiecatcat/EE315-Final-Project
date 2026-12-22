"""按顺序运行八项实验，各自在新进程内初始化随机数和网络线程。"""
import os
from pathlib import Path
import subprocess
import sys
import time

EXPERIMENTS = ("functional", "modulation", "shannon", "coding", "transport", "concurrency",
               "wireless", "adaptive")


def main():
    here = Path(__file__).resolve().parent
    env = dict(os.environ, PYTHONUTF8="1", OPENBLAS_NUM_THREADS="1", MKL_NUM_THREADS="1",
               OMP_NUM_THREADS="1", MPLBACKEND="Agg")
    start = time.perf_counter()
    for name in EXPERIMENTS:
        t = time.perf_counter()
        print(f"\n### exp_{name}", flush=True)
        subprocess.run([sys.executable, "-u", str(here / f"exp_{name}.py")], env=env, check=True)
        print(f"### exp_{name} done in {time.perf_counter() - t:.1f}s", flush=True)
    print(f"Completed {len(EXPERIMENTS)} experiments in {time.perf_counter() - start:.1f}s")


if __name__ == "__main__":
    main()
