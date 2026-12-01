"""一键运行全部实验并生成 figures/*.png 与 results/*.json（约 4 分钟）；EE315_SEED 环境变量可改随机种子"""
import runpy
import os
import time

HERE = os.path.dirname(os.path.abspath(__file__))
for name in ["exp_functional", "exp_modulation", "exp_shannon", "exp_coding", "exp_transport", "exp_concurrency",
             "exp_wireless", "exp_adaptive"]:
    t = time.time()
    print(f"\n### {name}")
    runpy.run_path(os.path.join(HERE, f"{name}.py"), run_name="__main__")
    print(f"### {name} done in {time.time() - t:.1f}s")
