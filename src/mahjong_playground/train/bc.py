"""Behaviour cloning from human game records (#82): warm start for PPO.

Two steps:

1. ``mahjong-bc prepare`` converts mjai logs (parquet with an ``events`` column, as in
   the public Tenhou Houou corpora, or ``.mjson``/``.jsonl`` files, one game per file or
   per line) into a compact round dataset: each round's wall, setup and action list.
   Every game is replayed through the engine on the way in, so only games that are legal
   under our rules survive.
2. ``mahjong-bc train`` replays random rounds in the C++ core, encodes each real
   decision (more than one legal action) from the deciding seat's point of view, and
   trains :class:`~.model.PolicyNet` to predict the human action (cross entropy) and the
   seat's PPO return (round score changes from here on + placement; MSE).

The checkpoint loads in PPO as a warm start (``mahjong-train --resume bc.pt``) and in the
arena as ``ckpt:PATH``.

    mahjong-bc prepare data/houou/*.parquet -o data/houou.npz --workers 8
    mahjong-bc train data/houou.npz -o runs/bc --steps 20000
    mahjong-bc fabricate shape-mid -o data/fab/shape-mid.npz --games 20000  # teacher games

Memory: the dataset is ~0.5 KB per round (a Houou game has ~11 rounds); training holds a
shuffle buffer of ``--buffer`` encoded decisions (6.9 KB each) per loader worker.
"""

from __future__ import annotations

import argparse
import glob
import json
import os
import time
from multiprocessing import Pool

import numpy as np

from ..actions import NUM_ACTIONS, PASS, RIICHI
from ..config import RuleConfig
from ..rewards import TENHOU_PLACEMENT

ROUND_DELTA = 0.05  # PPOConfig.round_delta: reward per 1000 points
META = ("dealer", "round_wind", "honba", "sticks", "s0", "s1", "s2", "s3")

# --- prepare --------------------------------------------------------------------------


def _iter_logs(paths: list[str]):
    """Yield mjai logs (JSON-lines text) from parquet / jsonl / mjson files."""
    for path in paths:
        if path.endswith(".parquet"):
            import pyarrow.parquet as pq

            f = pq.ParquetFile(path)
            cols = [c for c in ("events", "kyoku_first", "aka_flag") if c in f.schema_arrow.names]
            for b in f.iter_batches(batch_size=256, columns=cols):
                d = b.to_pydict()
                for i, ev in enumerate(d["events"]):
                    if d.get("kyoku_first", [0] * (i + 1))[i] != 0:
                        continue  # hanchan only: one rule set per dataset
                    if not d.get("aka_flag", [True] * (i + 1))[i]:
                        continue
                    yield ev
        else:
            opener = open
            if path.endswith(".gz"):
                import gzip

                opener = gzip.open
            with opener(path, "rt", encoding="utf-8") as f:
                game: list[str] = []
                for line in f:
                    if '"start_game"' in line and game:
                        yield "".join(game)
                        game = []
                    game.append(line)
                if game:
                    yield "".join(game)


def _convert(text: str):
    from ..importers.mjai import import_mjai
    from ..importers.tenhou6 import ImportError_

    try:
        r = import_mjai(text)
    except ImportError_:
        return None
    except Exception:  # noqa: BLE001 - a broken log must not kill a long prepare run
        return None
    if not r.final_scores or r.warnings:
        return None
    log = r.log
    acts = np.asarray(log.actions, np.uint16)
    bounds = r.bounds + [len(acts)]
    final = np.asarray(r.final_scores, np.int32)
    ranking = r.ranking
    rank = np.zeros(4, np.int8)
    for k, p in enumerate(ranking):
        rank[p] = k
    walls, meta, fut = [], [], []
    for rd in log.rounds:
        walls.append(np.asarray(rd["wall"], np.uint8))
        meta.append([rd["dealer"], rd["round_wind"], rd["honba"], rd["sticks"], *rd["scores"]])
        fut.append(final - np.asarray(rd["scores"], np.int32))
    lens = np.diff(np.asarray(bounds, np.int64))
    return (np.stack(walls), np.asarray(meta, np.int32), np.stack(fut),
            np.tile(rank, (len(walls), 1)), lens, acts)  # fmt: skip


_PARTS = ("walls", "meta", "fut", "rank", "lens", "acts")


def write_dataset(results, out: str, learn=None, oracle: bool = False) -> dict:
    """Write round arrays (one ``(walls, meta, fut, rank, lens, acts)`` tuple per game)
    as a training dataset (``.npz``). ``learn``: per game, a per-round array of 4-bit
    masks of the seats whose decisions are training targets (default: every seat).
    ``oracle``: train on observations with the hidden-information planes (cheaters)."""
    parts = {k: [] for k in (*_PARTS, "game")}
    for g, res in enumerate(results):
        for k, v in zip(_PARTS, res, strict=True):
            parts[k].append(v)
        parts["game"].append(np.full(len(res[0]), g, np.int32))
    if not parts["game"]:
        raise SystemExit("no usable games")
    data = {k: np.concatenate(v) for k, v in parts.items()}
    if learn is not None:
        data["learn"] = np.concatenate([np.asarray(x, np.uint8) for x in learn])
    if oracle:
        data["oracle"] = np.bool_(True)
    data["off"] = np.concatenate([[0], np.cumsum(data.pop("lens"))]).astype(np.int64)
    os.makedirs(os.path.dirname(os.path.abspath(out)), exist_ok=True)
    np.savez(out, **data)
    return {"games": len(parts["game"]), "rounds": len(data["walls"]),
            "actions": len(data["acts"])}  # fmt: skip


def prepare(paths: list[str], out: str, max_games: int = 0, workers: int = 4) -> dict:
    kept_games = []
    seen = 0
    t0 = time.perf_counter()

    def logs():
        for i, text in enumerate(_iter_logs(paths)):
            if max_games and i >= max_games:
                return
            yield text

    with Pool(workers) as pool:
        for res in pool.imap(_convert, logs(), chunksize=16):
            seen += 1
            if res is not None:
                kept_games.append(res)
            if seen % 2000 == 0:
                print(f"{seen} games read, {len(kept_games)} kept, "
                      f"{time.perf_counter() - t0:.0f}s", flush=True)  # fmt: skip
    info = {"games_read": seen, **write_dataset(kept_games, out),
            "seconds": round(time.perf_counter() - t0, 1)}  # fmt: skip
    print(json.dumps(info), flush=True)
    return info


# --- replay ---------------------------------------------------------------------------


def _mask_bits(mask: int) -> np.ndarray:
    b = np.frombuffer(mask.to_bytes(11, "little"), np.uint8)
    return np.unpackbits(b, bitorder="little")[:NUM_ACTIONS].astype(bool)


class Replayer:
    """Replays dataset rounds in the C++ core and writes decisions into buffers."""

    def __init__(self, data, rules: RuleConfig | None = None,
                 placement=TENHOU_PLACEMENT, round_delta: float = ROUND_DELTA) -> None:  # fmt: skip
        from .. import native

        self.core = native._require()
        self.rules = native.make_rules(rules or RuleConfig())
        self.d = data
        self.place = np.asarray(placement, np.float32)
        self.rd = round_delta / 1000.0
        self.oracle = bool(data.get("oracle", False))
        self.size = self.core.obs_size(self.oracle)

    def round(self, r: int, X, M, A, V, n: int) -> int:
        """Append round ``r``'s decisions at ``X[n:]`` ...; returns the new count."""
        d = self.d
        st = self.core.GameState(self.rules, 0)
        meta = d["meta"][r]
        st.new_round(d["walls"][r].tolist(), int(meta[0]), int(meta[1]), meta[4:8].tolist(),
                     int(meta[2]), int(meta[3]))  # fmt: skip
        ret = self.rd * d["fut"][r] + self.place[d["rank"][r]]
        cap = len(A)
        learn = int(d["learn"][r]) if "learn" in d else 15  # seats whose moves are targets
        for packed in d["acts"][d["off"][r] : d["off"][r + 1]].tolist():
            p, a = packed >> 7, packed & 127
            mask = st.legal_actions(p)
            if learn >> p & 1 and mask & (mask - 1) and n < cap:
                st.encode(p, X[n], self.oracle)
                M[n] = _mask_bits(mask)
                A[n] = a
                V[n] = ret[p]
                n += 1
            st.step(p, a, False)
        return n


def _split_games(data, val_frac: float, seed: int):
    games = int(data["game"][-1]) + 1
    rng = np.random.default_rng(seed)
    val_games = set(rng.choice(games, max(1, int(games * val_frac)), replace=False).tolist())
    is_val = np.fromiter((g in val_games for g in data["game"].tolist()), bool)
    return np.nonzero(~is_val)[0], np.nonzero(is_val)[0]


def _load(path: str) -> dict:
    with np.load(path) as z:
        return {k: z[k] for k in z.files}


def _stream(path, rounds, batch, buffer, seed, worker, workers):
    """Infinite shuffled batches (numpy) from the given rounds."""
    data = _load(path)
    rep = Replayer(data)
    rng = np.random.default_rng(seed * 1000 + worker)
    mine = rounds[worker::workers]
    X = np.zeros((buffer, rep.size), np.float32)
    M = np.zeros((buffer, NUM_ACTIONS), bool)
    A = np.zeros(buffer, np.int64)
    V = np.zeros(buffer, np.float32)
    n = 0
    while True:
        while n < buffer:
            n = rep.round(int(mine[rng.integers(len(mine))]), X, M, A, V, n)
        perm = rng.permutation(n)
        half = n // 2
        for i in range(0, half - batch + 1, batch):
            j = perm[i : i + batch]
            yield X[j].copy(), M[j].copy(), A[j].copy(), V[j].copy()
        keep = perm[half:]
        k = len(keep)
        X[:k], M[:k], A[:k], V[:k] = X[keep], M[keep], A[keep], V[keep]
        n = k


def _loader(path, rounds, batch, buffer, seed, workers):
    import torch
    from torch.utils.data import DataLoader, IterableDataset, get_worker_info

    class _DS(IterableDataset):
        def __iter__(self):
            wi = get_worker_info()
            w, nw = (wi.id, wi.num_workers) if wi else (0, 1)
            torch.set_num_threads(1)
            for X, M, A, V in _stream(path, rounds, batch, buffer, seed, w, nw):
                yield (
                    torch.from_numpy(X),
                    torch.from_numpy(M),
                    torch.from_numpy(A),
                    torch.from_numpy(V),
                )

    return DataLoader(
        _DS(),
        batch_size=None,
        num_workers=workers,
        persistent_workers=workers > 0,
        prefetch_factor=4 if workers else None,
    )


def _val_set(data, rounds, limit: int):
    rep = Replayer(data)
    X = np.zeros((limit, rep.size), np.float32)
    M = np.zeros((limit, NUM_ACTIONS), bool)
    A = np.zeros(limit, np.int64)
    V = np.zeros(limit, np.float32)
    n = 0
    for r in rounds.tolist():
        n = rep.round(r, X, M, A, V, n)
        if n >= limit:
            break
    return X[:n], M[:n], A[:n], V[:n]


def evaluate(model, val, batch: int = 4096) -> dict:
    """Accuracy overall and by decision kind; value MSE."""
    import torch

    X, M, A, V = val
    pred = np.zeros(len(A), np.int64)
    vs = np.zeros(len(A), np.float32)
    model.eval()
    with torch.inference_mode():
        for i in range(0, len(A), batch):
            lg, v = model(torch.from_numpy(X[i : i + batch]), torch.from_numpy(M[i : i + batch]))
            pred[i : i + batch] = lg.argmax(1).numpy()
            vs[i : i + batch] = v.numpy()
    hit = pred == A
    call = M[:, PASS]
    riichi = M[:, RIICHI]
    out = {"acc": float(hit.mean()), "acc_discard": float(hit[~call].mean()),
           "acc_call": float(hit[call].mean()) if call.any() else 0.0,
           "acc_riichi": float(hit[riichi].mean()) if riichi.any() else 0.0,
           "v_mse": float(((vs - V) ** 2).mean()), "n": len(A)}  # fmt: skip
    return {k: round(v, 4) if isinstance(v, float) else v for k, v in out.items()}


def train(path: str, out: str, steps: int = 20000, batch: int = 1024, lr: float = 1e-3,
          channels: int = 48, blocks: int = 3, hidden: int = 256, vf_coef: float = 0.25,
          workers: int = 2, threads: int = 4, buffer: int = 16384, val_games: float = 0.02,
          val_size: int = 50000, eval_every: int = 1000, seed: int = 0,
          resume: str | None = None, oracle: bool = False) -> dict:  # fmt: skip
    """Behaviour cloning. ``oracle``: the network also sees the hidden-information planes
    (the dataset must have them); a non-oracle ``resume`` is widened first."""
    import torch
    import torch.nn.functional as F

    from .model import NetConfig, PolicyNet, load_checkpoint, save_checkpoint, widen_to_oracle

    torch.manual_seed(seed)
    torch.set_num_threads(threads)
    os.makedirs(out, exist_ok=True)
    data = _load(path)
    tr, va = _split_games(data, val_games, seed)
    val = _val_set(data, va, val_size)
    del data
    if resume:
        model, _ = load_checkpoint(resume)
        if oracle:
            model = widen_to_oracle(model)
    else:
        model = PolicyNet(NetConfig(channels, blocks, hidden, oracle))
    opt = torch.optim.AdamW(model.parameters(), lr=lr, weight_decay=1e-4)
    sched = torch.optim.lr_scheduler.OneCycleLR(opt, lr, total_steps=steps, pct_start=0.03)
    cfg = {
        "data": path,
        "steps": steps,
        "batch": batch,
        "lr": lr,
        "vf_coef": vf_coef,
        "net": [channels, blocks, hidden],
        "train_rounds": len(tr),
        "val": len(val[2]),
    }
    print(json.dumps(cfg), flush=True)
    logf = open(os.path.join(out, "log.jsonl"), "a")  # noqa: SIM115
    it = iter(_loader(path, tr, batch, buffer, seed, workers))
    t0 = time.perf_counter()
    best = None
    run_loss = run_acc = 0.0
    for step in range(1, steps + 1):
        model.train()
        X, M, A, V = next(it)
        logits, v = model(X, M)
        pi = F.cross_entropy(logits, A)
        vl = F.mse_loss(v, V)
        loss = pi + vf_coef * vl
        opt.zero_grad(set_to_none=True)
        loss.backward()
        torch.nn.utils.clip_grad_norm_(model.parameters(), 1.0)
        opt.step()
        sched.step()
        pl = pi.item()
        run_loss = 0.98 * run_loss + 0.02 * pl if step > 1 else pl
        acc = float((logits.argmax(1) == A).float().mean())
        run_acc = 0.98 * run_acc + 0.02 * acc if step > 1 else acc
        if step % eval_every == 0 or step == steps:
            ev = evaluate(model, val)
            rec = {"step": step, "samples": step * batch, "loss": round(run_loss, 4),
                   "train_acc": round(run_acc, 4), **ev,
                   "sps": round(step * batch / (time.perf_counter() - t0))}  # fmt: skip
            print(json.dumps(rec), flush=True)
            logf.write(json.dumps(rec) + "\n")
            logf.flush()
            save_checkpoint(os.path.join(out, "last.pt"), model, update=0, bc=rec)
            if best is None or ev["acc"] > best["acc"]:
                best = rec
                save_checkpoint(os.path.join(out, "best.pt"), model, update=0, bc=rec)
    logf.close()
    return best or {}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="mahjong-bc", description=__doc__.split("\n\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("prepare", help="mjai logs -> round dataset (.npz)")
    p.add_argument("inputs", nargs="+", help="parquet / jsonl / mjson files (globs ok)")
    p.add_argument("-o", "--out", required=True)
    p.add_argument("--games", type=int, default=0, help="stop after N games (0 = all)")
    p.add_argument("--workers", type=int, default=4)
    f = sub.add_parser("fabricate", help="teacher bot games -> round dataset (.npz)")
    f.add_argument("profile", help="teacher profile (train/teacher.py PROFILES)")
    f.add_argument("-o", "--out", required=True)
    f.add_argument("--games", type=int, default=20000)
    f.add_argument("--workers", type=int, default=4)
    f.add_argument("--seed", type=int, default=0)
    t = sub.add_parser("train", help="behaviour cloning on a prepared dataset")
    t.add_argument("data")
    t.add_argument("-o", "--out", required=True)
    t.add_argument("--steps", type=int, default=20000)
    t.add_argument("--batch", type=int, default=1024)
    t.add_argument("--lr", type=float, default=1e-3)
    t.add_argument("--channels", type=int, default=48)
    t.add_argument("--blocks", type=int, default=3)
    t.add_argument("--hidden", type=int, default=256)
    t.add_argument("--workers", type=int, default=2, help="replay worker processes")
    t.add_argument("--threads", type=int, default=4, help="torch threads for the update")
    t.add_argument("--buffer", type=int, default=16384, help="shuffle buffer per worker")
    t.add_argument("--eval-every", type=int, default=1000)
    t.add_argument("--resume", help="start from this checkpoint's weights")
    t.add_argument("--oracle", action="store_true",
                   help="see the hidden-information planes (cheater datasets)")  # fmt: skip
    t.add_argument("--seed", type=int, default=0)
    a = ap.parse_args(argv)
    if a.cmd == "prepare":
        paths = sorted({f for pat in a.inputs for f in (glob.glob(pat) or [pat])})
        prepare(paths, a.out, a.games, a.workers)
    elif a.cmd == "fabricate":
        from .teacher import fabricate

        print(json.dumps(fabricate(a.profile, a.games, a.out, a.seed, a.workers)), flush=True)
    else:
        best = train(a.data, a.out, a.steps, a.batch, a.lr, a.channels, a.blocks, a.hidden,
                     workers=a.workers, threads=a.threads, buffer=a.buffer,
                     eval_every=a.eval_every, seed=a.seed, resume=a.resume,
                     oracle=a.oracle)  # fmt: skip
        print("best", json.dumps(best))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
