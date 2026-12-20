"""PPO self-play on the C++ vector env (#80).

All four seats of every env are played by the same policy. Each (env, seat) is its own
trajectory: a transition's reward is everything that seat received from its action until
its next decision, and its successor is that seat's next decision. A seat's last
transition of a rollout has no successor yet; it is carried into the next rollout and
trained there (GAE is truncated at the rollout edge and bootstrapped with the value of
the carried state). Forced decisions (one legal action) stay in the trajectories but
are left out of the loss. With ``--bots N`` N random seats per table are played by the
native heuristic bot instead; they never produce transitions.

    mahjong-train --updates 500 -o runs/ppo1
    mahjong-train --resume runs/ppo1/last.pt --updates 1000 -o runs/ppo1

Memory: rollout buffers are ``envs x steps x 1697`` float32 (128 x 64 -> ~56 MB).
"""

import argparse
import csv
import json
import os
import time
from dataclasses import asdict, dataclass, fields

import numpy as np
import torch
from torch import nn

from ..actions import NUM_ACTIONS
from ..config import RuleConfig
from ..rewards import TENHOU_PLACEMENT, RewardConfig
from .model import NetConfig, PolicyNet, load_checkpoint, save_checkpoint


@dataclass
class PPOConfig:
    envs: int = 128
    steps: int = 64  # per env per update
    updates: int = 200
    lr: float = 3e-4
    gamma: float = 0.997
    lam: float = 0.95
    clip: float = 0.2
    epochs: int = 3
    minibatch: int = 2048
    vf_coef: float = 0.5
    ent_coef: float = 0.01
    max_grad_norm: float = 0.5
    round_delta: float = 0.05  # reward per 1000 points won/lost in a round
    placement: bool = True  # Tenhou rank points at the end of the game
    tonpuusen: bool = False
    seed: int = 0
    threads: int = 4
    channels: int = 32
    blocks: int = 3
    hidden: int = 256
    save_every: int = 25
    eval_every: int = 50
    eval_seeds: int = 8
    eval_workers: int = 2
    eval_opponents: str = "heuristic,random"
    bots: int = 0  # seats per table played by the native heuristic (0 = pure self-play)


class Rollout:
    """Rollout storage with carried-over open transitions (see module docstring)."""

    def __init__(self, K: int, T: int, D: int) -> None:
        self.K, self.T, self.D = K, T, D
        self.C = 4 * K  # max carried transitions
        n = self.C + T * K
        self.obs = np.zeros((n, D), np.float32)
        self.mask = np.zeros((n, NUM_ACTIONS), bool)
        self.act = np.zeros(n, np.int64)
        self.logp = np.zeros(n, np.float32)
        self.val = np.zeros(n, np.float32)
        self.rew = np.zeros(n, np.float32)
        self.nxt = np.full(n, -1, np.int64)  # successor index, -1 open, -2 terminal
        self.valid = np.zeros(n, bool)  # slot holds a transition
        self.last = np.full((K, 4), -1, np.int64)  # open transition per (env, seat)

    def begin(self) -> None:
        """Move open transitions into the carried slots [0, C); clear the rest."""
        open_idx = self.last[self.last >= 0]
        c = len(open_idx)
        for name in ("obs", "mask", "act", "logp", "val", "rew"):
            arr = getattr(self, name)
            arr[:c] = arr[open_idx]
        remap = np.full(len(self.nxt), -1, np.int64)
        remap[open_idx] = np.arange(c)
        self.last = np.where(self.last >= 0, remap[np.maximum(self.last, 0)], -1)
        self.valid[:] = False
        self.valid[:c] = True
        self.rew[c:] = 0
        self.nxt[:] = -1

    def record(self, t: int, seat: np.ndarray, obs, mask, act, logp, val) -> np.ndarray:
        K = self.K
        idx = self.C + t * K + np.arange(K)
        self.obs[idx], self.mask[idx], self.act[idx] = obs, mask, act
        self.logp[idx], self.val[idx] = logp, val
        self.valid[idx] = True
        prev = self.last[np.arange(K), seat]
        linked = prev >= 0
        self.nxt[prev[linked]] = idx[linked]
        self.last[np.arange(K), seat] = idx
        return idx

    def reward(self, rewards: np.ndarray, done: np.ndarray) -> None:
        ks, qs = np.nonzero(rewards)
        for k, q in zip(ks.tolist(), qs.tolist(), strict=True):
            i = self.last[k, q]
            if i >= 0:  # a seat that has not acted this episode yet gets nothing
                self.rew[i] += rewards[k, q]
        for k in np.nonzero(done)[0].tolist():
            for q in range(4):
                i = self.last[k, q]
                if i >= 0:
                    self.nxt[i] = -2
            self.last[k] = -1

    def advantages(self, gamma: float, lam: float) -> tuple[np.ndarray, np.ndarray]:
        """GAE over successor links. Returns (adv, trainable mask)."""
        adv = np.zeros(len(self.val), np.float32)
        K, C = self.K, self.C

        def step(idx):
            n = self.nxt[idx]
            linked = n >= 0
            nn_ = np.where(linked, n, 0)
            nv = np.where(linked, self.val[nn_], 0.0)
            na = np.where(linked, adv[nn_], 0.0)
            delta = self.rew[idx] + gamma * nv - self.val[idx]
            adv[idx] = delta + gamma * lam * na

        for t in reversed(range(self.T)):
            step(C + t * K + np.arange(K))
        step(np.arange(C))  # carried slots precede everything in time
        trainable = self.valid & (self.nxt != -1) & (self.mask.sum(1) > 1)
        return adv, trainable


def _rules(cfg: PPOConfig) -> RuleConfig:
    return RuleConfig(game_length="tonpuusen" if cfg.tonpuusen else "hanchan")


def _evaluate(path: str, cfg: PPOConfig) -> dict:
    from ..arena import pair_jobs, resolve, run
    from ..arena.rating import matrix

    me = "ckpt:" + path
    opps = resolve(cfg.eval_opponents)
    out = {}
    for o in opps:
        recs = run(pair_jobs([me, o], range(10_000, 10_000 + cfg.eval_seeds)), _rules(cfg),
                   workers=cfg.eval_workers)  # fmt: skip
        m = matrix(recs, [me, o])
        share = m["share"][0][1]
        avg_rank = np.mean([r["ranking"].index(p) + 1 for r in recs
                            for p in range(4) if r["seats"][p] == me])  # fmt: skip
        out[o] = {"share": share, "avg_rank": round(float(avg_rank), 3)}
    return out


def train(cfg: PPOConfig, out: str, resume: str | None = None, log=None) -> PolicyNet:
    from ..native import NativeVectorEnv

    if log is None:

        def log(msg):
            print(msg, flush=True)

    os.makedirs(out, exist_ok=True)
    torch.manual_seed(cfg.seed)
    torch.set_num_threads(cfg.threads)
    start = 0
    if resume:
        model, meta = load_checkpoint(resume)
        model.train()
        start = meta.get("update", 0)
    else:
        model = PolicyNet(NetConfig(cfg.channels, cfg.blocks, cfg.hidden))
    opt = torch.optim.Adam(model.parameters(), lr=cfg.lr, eps=1e-5)
    reward = RewardConfig(round_delta=cfg.round_delta,
                          placement=TENHOU_PLACEMENT if cfg.placement else None)  # fmt: skip
    venv = NativeVectorEnv(cfg.envs, _rules(cfg), reward, seed=cfg.seed + 7919 * start,
                           bots=cfg.bots)  # fmt: skip
    obs, mask, seat = venv.reset()
    K, T = cfg.envs, cfg.steps
    buf = Rollout(K, T, venv.obs_size)
    with open(os.path.join(out, "config.json"), "w") as f:
        json.dump(asdict(cfg), f, indent=1)
    logf = open(os.path.join(out, "log.csv"), "a", newline="")  # noqa: SIM115
    writer = csv.writer(logf)
    if logf.tell() == 0:
        writer.writerow(["update", "steps", "episodes", "sps", "reward_per_step", "pi_loss",
                         "v_loss", "entropy", "approx_kl", "clipfrac", "eval"])  # fmt: skip
    t0 = time.perf_counter()
    total_steps = 0
    update = start
    try:
        for update in range(start + 1, start + cfg.updates + 1):
            buf.begin()
            model.eval()
            rew_sum = 0.0
            for t in range(T):
                x = torch.from_numpy(obs.copy())
                m = torch.from_numpy(mask.view(bool).copy())
                with torch.inference_mode():
                    logits, v = model(x, m)
                    probs = torch.softmax(logits, -1)
                    a = torch.multinomial(probs, 1).squeeze(1)
                    lp = torch.log(probs.gather(1, a[:, None]).squeeze(1) + 1e-12)
                buf.record(t, seat, obs, m.numpy(), a.numpy(), lp.numpy(), v.numpy())
                obs, mask, seat, rewards, done = venv.step(a.numpy())
                rew_sum += float(rewards.sum())
                buf.reward(rewards, done)
            total_steps += T * K
            adv, trainable = buf.advantages(cfg.gamma, cfg.lam)
            idx = np.nonzero(trainable)[0]
            stats = _update(model, opt, buf, adv, idx, cfg)
            sps = total_steps / (time.perf_counter() - t0)
            ev = ""
            if cfg.save_every and update % cfg.save_every == 0:
                save_checkpoint(os.path.join(out, f"u{update:05d}.pt"), model, update=update,
                                config=asdict(cfg))  # fmt: skip
            if cfg.eval_every and update % cfg.eval_every == 0:
                path = os.path.join(out, "eval.pt")
                save_checkpoint(path, model, update=update, config=asdict(cfg))
                ev = json.dumps(_evaluate(path, cfg))
            writer.writerow([update, total_steps, venv.episodes, round(sps), rew_sum / (T * K),
                             *(round(stats[k], 5) for k in ("pi", "v", "ent", "kl", "clip")),
                             ev])  # fmt: skip
            logf.flush()
            log(f"update {update}: {sps:.0f} steps/s, episodes {venv.episodes}, "
                f"ent {stats['ent']:.3f}, kl {stats['kl']:.4f}, v {stats['v']:.4f}"
                + (f", eval {ev}" if ev else ""))  # fmt: skip
    finally:
        save_checkpoint(os.path.join(out, "last.pt"), model,
                        update=update, config=asdict(cfg))  # fmt: skip
        logf.close()
    return model


def _update(model, opt, buf: Rollout, adv, idx, cfg: PPOConfig) -> dict:
    model.train()
    obs = torch.from_numpy(buf.obs)
    mask = torch.from_numpy(buf.mask)
    act = torch.from_numpy(buf.act)
    old_lp = torch.from_numpy(buf.logp)
    ret = torch.from_numpy(adv + buf.val)
    adv_t = torch.from_numpy(adv)
    sel = torch.from_numpy(idx)
    a_sel = adv_t[sel]
    adv_t[sel] = (a_sel - a_sel.mean()) / (a_sel.std() + 1e-8)
    acc = {"pi": 0.0, "v": 0.0, "ent": 0.0, "kl": 0.0, "clip": 0.0}
    n = 0
    for _ in range(cfg.epochs):
        for mb in sel[torch.randperm(len(sel))].split(cfg.minibatch):
            logits, v = model(obs[mb], mask[mb])
            logp_all = torch.log_softmax(logits, -1)
            lp = logp_all.gather(1, act[mb, None]).squeeze(1)
            ratio = (lp - old_lp[mb]).exp()
            a = adv_t[mb]
            pi_loss = -torch.min(ratio * a, ratio.clamp(1 - cfg.clip, 1 + cfg.clip) * a).mean()
            v_loss = 0.5 * (v - ret[mb]).pow(2).mean()
            p = logp_all.exp()
            ent = -(p * logp_all.masked_fill(~mask[mb], 0)).sum(1).mean()
            loss = pi_loss + cfg.vf_coef * v_loss - cfg.ent_coef * ent
            opt.zero_grad(set_to_none=True)
            loss.backward()
            nn.utils.clip_grad_norm_(model.parameters(), cfg.max_grad_norm)
            opt.step()
            with torch.no_grad():
                acc["pi"] += float(pi_loss)
                acc["v"] += float(v_loss)
                acc["ent"] += float(ent)
                acc["kl"] += float((old_lp[mb] - lp).mean())
                acc["clip"] += float(((ratio - 1).abs() > cfg.clip).float().mean())
            n += 1
    return {k: v / max(n, 1) for k, v in acc.items()}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="mahjong-train", description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)  # fmt: skip
    for f in fields(PPOConfig):
        flag = "--" + f.name.replace("_", "-")
        if f.type in (bool, "bool"):
            ap.add_argument(flag, action=argparse.BooleanOptionalAction, default=f.default)
        else:
            typ = {"int": int, "float": float, "str": str}.get(f.type, f.type)
            ap.add_argument(flag, type=typ, default=f.default)
    ap.add_argument("-o", "--out", default="runs/ppo")
    ap.add_argument("--resume", default=None, help="checkpoint to continue from")
    args = ap.parse_args(argv)
    cfg = PPOConfig(**{f.name: getattr(args, f.name) for f in fields(PPOConfig)})
    train(cfg, args.out, args.resume)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
