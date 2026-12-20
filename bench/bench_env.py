"""Throughput of the learning interface (#51): VectorEnv with observation encoding.

python bench/bench_env.py --envs 64 --steps 200 [--oracle] [--workers 4]
"""

import argparse
import json
import time

import numpy as np

from mahjong_playground.env import SubprocVectorEnv, VectorEnv


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--envs", type=int, default=64)
    ap.add_argument("--steps", type=int, default=200)
    ap.add_argument("--workers", type=int, default=0, help="0 = in-process VectorEnv")
    ap.add_argument("--oracle", action="store_true")
    ap.add_argument("--native", action="store_true", help="C++ core (pip install ./cpp)")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args()
    kw = {"seed": 0, "oracle": args.oracle}
    if args.native:
        from mahjong_playground.native import NativeVectorEnv

        venv = NativeVectorEnv(args.envs, **kw)
    elif args.workers:
        venv = SubprocVectorEnv(args.envs, num_workers=args.workers, **kw)
    else:
        venv = VectorEnv(args.envs, **kw)
    rng = np.random.default_rng(0)
    _obs, mask, _seat = venv.reset()
    t0 = time.perf_counter()
    for _ in range(args.steps):
        # random legal action per env: argmax of noise over the mask (vectorized)
        a = np.where(mask, rng.random(mask.shape), -1.0).argmax(axis=1)
        _obs, mask, _seat, _rew, _done = venv.step(a)
    dt = time.perf_counter() - t0
    if args.workers:
        venv.close()
    n = args.steps * args.envs
    res = {"envs": args.envs, "workers": args.workers, "oracle": args.oracle, "native": args.native,
           "steps_per_s": round(n / dt), "us_per_step": round(dt / n * 1e6, 2)}  # fmt: skip
    print(json.dumps(res) if args.json else res)


if __name__ == "__main__":
    main()
