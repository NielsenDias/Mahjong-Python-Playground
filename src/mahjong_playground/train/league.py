"""League training (#127): PPO for one learner against a pool of frozen opponents.

Every table gives the learner ``learner_seats`` seats (1 or 2, drawn per episode); the
other seats go to one opponent drawn from the pool with prioritized fictitious self-play
(PFSP): an opponent's weight is ``(1 - p) ** pfsp_power`` where ``p`` is how often the
learner has out-scored it lately, so the opponents it struggles with come up most.

The pool holds the ``--opponents`` checkpoints (e.g. the behaviour-cloning net, kept
forever) and snapshots of the learner taken every ``snapshot_every`` updates (the newest
``pool_size`` kept). ``heuristic_envs`` of the tables also seat two native heuristic bots
(they play inside C++), which keeps rule-based styles in the mix.

Loss: the PPO loss of :mod:`.ppo`, plus ``kl_coef * KL(anchor || learner)`` where the
anchor is the starting checkpoint (or ``--anchor``, to continue a run from one of its
checkpoints with the original anchor), so the human prior is not forgotten while the value
head and advantages are still noisy. The first ``warmup`` updates train the value head
only.

    mahjong-league --resume runs/bc1/best.pt --opponents runs/bc1/best.pt -o runs/league1

Outputs ``log.csv`` (with per-opponent PFSP rates), ``uNNNNN.pt`` checkpoints, ``pool/``
snapshots and ``last.pt``; ``--eval-every`` runs duplicate games against
``--eval-opponents`` (any arena bot names).
"""

import argparse
import copy
import csv
import json
import os
import time
from dataclasses import asdict, dataclass, fields

import numpy as np
import torch
from torch import nn

from ..rewards import TENHOU_PLACEMENT, RewardConfig
from .model import PolicyNet, load_checkpoint, save_checkpoint
from .ppo import PPOConfig, Rollout, _evaluate, _rules

LEARNER, BOT = 0, -1  # seat owners; pool members are 1..


@dataclass
class LeagueConfig(PPOConfig):
    lr: float = 3e-5
    ent_coef: float = 0.003
    opponents: str = ""  # comma list of checkpoints kept in the pool forever
    snapshot_every: int = 25
    pool_size: int = 8
    pfsp_power: float = 2.0
    learner_seats: int = 2  # max learner seats per table (drawn 1..this)
    heuristic_envs: float = 0.25  # share of tables with two native heuristic seats
    kl_coef: float = 0.05
    warmup: int = 5
    eval_opponents: str = "heuristic-plus,book-plus"
    anchor: str = ""  # KL anchor checkpoint (default: the --resume checkpoint)


class _Envs:
    """Two native vector envs (without / with native heuristic seats) as one batch."""

    def __init__(self, cfg: LeagueConfig, reward: RewardConfig, seed: int) -> None:
        from ..native import NativeVectorEnv

        kb = int(round(cfg.envs * cfg.heuristic_envs))
        sizes = [(cfg.envs - kb, 0), (kb, 2)]
        self.parts = [NativeVectorEnv(k, _rules(cfg), reward, seed=seed + 104729 * i, bots=b)
                      for i, (k, b) in enumerate(sizes) if k]  # fmt: skip
        self.obs_size = self.parts[0].obs_size

    def _cat(self, items):
        return np.concatenate(items) if len(items) > 1 else items[0].copy()

    def reset(self):
        out = [p.reset() for p in self.parts]
        return tuple(self._cat([o[i] for o in out]) for i in range(3))

    def step(self, actions):
        out, i = [], 0
        for p in self.parts:
            out.append(p.step(actions[i : i + p.num_envs]))
            i += p.num_envs
        return tuple(self._cat([o[j] for o in out]) for j in range(5))

    @property
    def bot_mask(self):
        return self._cat([p.bot_mask for p in self.parts]).astype(bool)

    @property
    def episodes(self) -> int:
        return sum(p.episodes for p in self.parts)


class _OwnRollout(Rollout):
    """A rollout that remembers which transitions are the learner's."""

    def __init__(self, K: int, T: int, D: int) -> None:
        super().__init__(K, T, D)
        self.own = np.zeros(len(self.nxt), bool)

    def begin(self) -> None:
        open_idx = self.last[self.last >= 0]
        self.own[: len(open_idx)] = self.own[open_idx]
        self.own[len(open_idx) :] = False
        super().begin()


class Pool:
    """Frozen opponents with PFSP sampling."""

    def __init__(self, cfg: LeagueConfig, rng: np.random.Generator) -> None:
        self.cfg = cfg
        self.rng = rng
        self.models: list[PolicyNet] = []
        self.names: list[str] = []
        self.fixed: list[bool] = []
        self.wins: list[float] = []  # EMA of the learner out-scoring this opponent
        self.games: list[int] = []
        self.added: list[int] = []  # insertion order, to replace the oldest snapshot
        self.count = 0

    def add(self, model: PolicyNet, name: str, fixed: bool) -> None:
        """Add an opponent. When the snapshot slots are full the oldest snapshot is
        replaced in place, so owner ids of tables still in play stay valid."""
        model.eval()
        for p in model.parameters():
            p.requires_grad_(False)
        entry = (model, name, fixed, 0.5, 0)
        snaps = [i for i, f in enumerate(self.fixed) if not f]
        if not fixed and len(snaps) >= self.cfg.pool_size:
            i = min(snaps, key=lambda j: self.added[j])
            self.models[i], self.names[i], self.fixed[i], self.wins[i], self.games[i] = entry
            self.added[i] = self.count
        else:
            for lst, v in zip((self.models, self.names, self.fixed, self.wins, self.games),
                              entry, strict=True):  # fmt: skip
                lst.append(v)
            self.added.append(self.count)
        self.count += 1

    def sample(self) -> int:
        """Pool index + 1 (owner id)."""
        w = (1.0 - np.array(self.wins)) ** self.cfg.pfsp_power + 1e-3
        return int(self.rng.choice(len(w), p=w / w.sum())) + 1

    def result(self, owner: int, score: float) -> None:
        i = owner - 1
        if 0 <= i < len(self.wins):
            self.wins[i] = 0.98 * self.wins[i] + 0.02 * score
            self.games[i] += 1

    def table(self) -> dict:
        return {n: {"win": round(w, 3), "games": g}
                for n, w, g in zip(self.names, self.wins, self.games, strict=True)}  # fmt: skip


def _assign(owner: np.ndarray, k: int, bots: np.ndarray, pool: Pool, cfg, rng) -> None:
    free = [q for q in range(4) if not bots[k, q]]
    n_learn = int(rng.integers(1, min(cfg.learner_seats, len(free) - 1) + 1)) if len(free) > 1 \
        else 1  # fmt: skip
    learn = set(rng.choice(free, n_learn, replace=False).tolist())
    opp = pool.sample() if pool.models else LEARNER
    for q in range(4):
        owner[k, q] = BOT if bots[k, q] else (LEARNER if q in learn else opp)


def _act(model, x, m, gen=None):
    logits, v = model(x, m)
    probs = torch.softmax(logits, -1)
    a = torch.multinomial(probs, 1, generator=gen).squeeze(1)
    lp = torch.log(probs.gather(1, a[:, None]).squeeze(1) + 1e-12)
    return a, lp, v


def train(cfg: LeagueConfig, out: str, resume: str, log=None) -> PolicyNet:
    if log is None:

        def log(msg):
            print(msg, flush=True)

    os.makedirs(os.path.join(out, "pool"), exist_ok=True)
    torch.manual_seed(cfg.seed)
    torch.set_num_threads(cfg.threads)
    rng = np.random.default_rng(cfg.seed)
    model, meta = load_checkpoint(resume)
    start = meta.get("league_update", 0)
    anchor = (load_checkpoint(cfg.anchor)[0] if cfg.anchor else copy.deepcopy(model)).eval()
    for p in anchor.parameters():
        p.requires_grad_(False)
    model.train()
    opt = torch.optim.Adam(model.parameters(), lr=cfg.lr, eps=1e-5)
    pool = Pool(cfg, rng)
    for path in [p for p in cfg.opponents.split(",") if p]:
        pool.add(load_checkpoint(path)[0], path, fixed=True)
    reward = RewardConfig(round_delta=cfg.round_delta,
                          placement=TENHOU_PLACEMENT if cfg.placement else None)  # fmt: skip
    envs = _Envs(cfg, reward, cfg.seed + 7919 * start)
    obs, mask, seat = envs.reset()
    K, T = cfg.envs, cfg.steps
    owner = np.zeros((K, 4), np.int64)
    bots = envs.bot_mask
    for k in range(K):
        _assign(owner, k, bots, pool, cfg, rng)
    ret = np.zeros((K, 4))
    buf = _OwnRollout(K, T, envs.obs_size)
    with open(os.path.join(out, "config.json"), "w") as f:
        json.dump({**asdict(cfg), "resume": resume}, f, indent=1)
    logf = open(os.path.join(out, "log.csv"), "a", newline="")  # noqa: SIM115
    writer = csv.writer(logf)
    if logf.tell() == 0:
        writer.writerow(["update", "steps", "episodes", "sps", "pi_loss", "v_loss", "entropy",
                         "approx_kl", "anchor_kl", "clipfrac", "pool", "eval"])  # fmt: skip
    t0 = time.perf_counter()
    total = 0
    update = start
    rows = np.arange(K)
    try:
        for update in range(start + 1, start + cfg.updates + 1):
            buf.begin()
            model.eval()
            for t in range(T):
                x = torch.from_numpy(obs)
                m = torch.from_numpy(mask.view(bool))
                own = owner[rows, seat]
                act = np.zeros(K, np.int64)
                lp = np.zeros(K, np.float32)
                val = np.zeros(K, np.float32)
                with torch.inference_mode():
                    for o in np.unique(own):
                        sel = np.nonzero(own == o)[0]
                        net = model if o == LEARNER else pool.models[o - 1]
                        a, lpi, v = _act(net, x[sel], m[sel])
                        act[sel] = a.numpy()
                        if o == LEARNER:
                            lp[sel], val[sel] = lpi.numpy(), v.numpy()
                idx = buf.record(t, seat, obs, m.numpy(), act, lp, val)
                buf.own[idx] = own == LEARNER
                obs, mask, seat, rewards, done = envs.step(act)
                ret += rewards
                buf.reward(rewards, done)
                if done.any():
                    bots = envs.bot_mask
                    for k in np.nonzero(done)[0].tolist():
                        learn = [q for q in range(4) if owner[k, q] == LEARNER]
                        opp = [q for q in range(4) if owner[k, q] > LEARNER]
                        if learn and opp:
                            a, b = ret[k, learn].mean(), ret[k, opp].mean()
                            score = 1.0 if a > b else 0.5 if a == b else 0.0
                            pool.result(int(owner[k, opp[0]]), score)
                        ret[k] = 0
                        _assign(owner, k, bots, pool, cfg, rng)
            total += T * K
            adv, trainable = buf.advantages(cfg.gamma, cfg.lam)
            idx = np.nonzero(trainable & buf.own)[0]
            warm = update - start <= cfg.warmup
            stats = _update(model, anchor, opt, buf, adv, idx, cfg, value_only=warm)
            sps = total / (time.perf_counter() - t0)
            ev = ""
            if cfg.snapshot_every and update % cfg.snapshot_every == 0:
                path = os.path.join(out, "pool", f"u{update:05d}.pt")
                save_checkpoint(path, model, update=update, league_update=update)
                pool.add(copy.deepcopy(model), path, fixed=False)
            if cfg.save_every and update % cfg.save_every == 0:
                save_checkpoint(os.path.join(out, f"u{update:05d}.pt"), model, update=update,
                                league_update=update, config=asdict(cfg))  # fmt: skip
            if cfg.eval_every and update % cfg.eval_every == 0:
                path = os.path.join(out, "eval.pt")
                save_checkpoint(path, model, update=update, league_update=update)
                ev = json.dumps(_evaluate(path, cfg))
            ptab = json.dumps(pool.table())
            keys = ("pi", "v", "ent", "kl", "akl", "clip")
            writer.writerow([update, total, envs.episodes, round(sps),
                             *(round(stats[k], 5) for k in keys), ptab, ev])  # fmt: skip
            logf.flush()
            log(f"update {update}: {sps:.0f} steps/s, episodes {envs.episodes}, "
                f"ent {stats['ent']:.3f}, kl {stats['kl']:.4f}, anchor {stats['akl']:.4f}, "
                f"v {stats['v']:.4f}, pool {ptab}" + (f", eval {ev}" if ev else ""))  # fmt: skip
    finally:
        save_checkpoint(os.path.join(out, "last.pt"), model, update=update,
                        league_update=update, config=asdict(cfg))  # fmt: skip
        logf.close()
    return model


def _update(model, anchor, opt, buf, adv, idx, cfg, value_only: bool) -> dict:
    model.train()
    obs = torch.from_numpy(buf.obs)
    mask = torch.from_numpy(buf.mask)
    act = torch.from_numpy(buf.act)
    old_lp = torch.from_numpy(buf.logp)
    ret = torch.from_numpy(adv + buf.val)
    adv_t = torch.from_numpy(adv)
    sel = torch.from_numpy(idx)
    acc = {"pi": 0.0, "v": 0.0, "ent": 0.0, "kl": 0.0, "akl": 0.0, "clip": 0.0}
    if not len(sel):
        return acc
    a_sel = adv_t[sel]
    adv_t[sel] = (a_sel - a_sel.mean()) / (a_sel.std() + 1e-8)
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
            legal = mask[mb]
            ent = -(p * logp_all.masked_fill(~legal, 0)).sum(1).mean()
            with torch.no_grad():
                alog = torch.log_softmax(anchor(obs[mb], legal)[0], -1)
            akl = (alog.exp() * (alog - logp_all)).masked_fill(~legal, 0).sum(1).mean()
            if value_only:
                loss = cfg.vf_coef * v_loss
            else:
                loss = pi_loss + cfg.vf_coef * v_loss - cfg.ent_coef * ent + cfg.kl_coef * akl
            opt.zero_grad(set_to_none=True)
            loss.backward()
            nn.utils.clip_grad_norm_(model.parameters(), cfg.max_grad_norm)
            opt.step()
            with torch.no_grad():
                acc["pi"] += float(pi_loss)
                acc["v"] += float(v_loss)
                acc["ent"] += float(ent)
                acc["kl"] += float((old_lp[mb] - lp).mean())
                acc["akl"] += float(akl)
                acc["clip"] += float(((ratio - 1).abs() > cfg.clip).float().mean())
            n += 1
    return {k: v / max(n, 1) for k, v in acc.items()}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="mahjong-league", description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)  # fmt: skip
    for f in fields(LeagueConfig):
        flag = "--" + f.name.replace("_", "-")
        if f.type in (bool, "bool"):
            ap.add_argument(flag, action=argparse.BooleanOptionalAction, default=f.default)
        else:
            typ = {"int": int, "float": float, "str": str}.get(f.type, f.type)
            ap.add_argument(flag, type=typ, default=f.default)
    ap.add_argument("-o", "--out", default="runs/league")
    ap.add_argument("--resume", required=True, help="starting checkpoint (and KL anchor)")
    args = ap.parse_args(argv)
    cfg = LeagueConfig(**{f.name: getattr(args, f.name) for f in fields(LeagueConfig)})
    train(cfg, args.out, args.resume)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
