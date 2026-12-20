"""Minimal PPO with action masking against baseline bots and frozen copies of itself (#52).

Requires PyTorch (CPU is fine):  pip install torch

    python examples/selfplay_ppo.py --updates 200 --envs 32
    python examples/selfplay_ppo.py --updates 3 --envs 8 --eval-seeds 2   # smoke run

The learner always sits in seat 0 of each env (the env rotates the dealer every round,
so it plays every wind). The other seats are baseline bots; every ``--snapshot-every``
updates one seat per env switches to a frozen copy of the current policy (adversarial
self-play). Episodes are single rounds with a score-delta reward for fast feedback;
``--episode game`` trains on full games with placement rewards instead.
"""

import argparse
import copy
import time

import numpy as np
import torch
from torch import nn

from mahjong_playground.agents import Agent, RandomAgent, RuleBasedAgent
from mahjong_playground.encode import Encoder, obs_size
from mahjong_playground.env import VectorEnv, mask_to_array
from mahjong_playground.evaluate import evaluate
from mahjong_playground.rewards import RewardConfig


class Policy(nn.Module):
    def __init__(self, n_obs: int, hidden: int = 256) -> None:
        super().__init__()
        self.body = nn.Sequential(
            nn.Linear(n_obs, hidden), nn.ReLU(), nn.Linear(hidden, hidden), nn.ReLU()
        )
        self.pi = nn.Linear(hidden, 81)
        self.v = nn.Linear(hidden, 1)

    def forward(self, x, mask):
        h = self.body(x)
        logits = self.pi(h).masked_fill(~mask, -1e9)
        return logits, self.v(h).squeeze(-1)


class PolicyAgent(Agent):
    """Plays with a (frozen) policy network; greedy or sampled."""

    name = "policy"

    def __init__(self, model: Policy, greedy: bool = False) -> None:
        self.model = model
        self.greedy = greedy
        self.enc = Encoder()
        self.buf = np.zeros(self.enc.size, np.float32)

    @torch.no_grad()
    def act(self, obs, mask):
        x = torch.from_numpy(self.enc.encode_obs(obs, self.buf)).unsqueeze(0)
        m = torch.from_numpy(mask_to_array(mask)).unsqueeze(0)
        logits, _ = self.model(x, m)
        if self.greedy:
            return int(logits.argmax())
        return int(torch.distributions.Categorical(logits=logits).sample())


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--envs", type=int, default=32)
    ap.add_argument("--steps", type=int, default=64, help="rollout length per env")
    ap.add_argument("--updates", type=int, default=200)
    ap.add_argument("--episode", choices=["round", "game"], default="round")
    ap.add_argument("--snapshot-every", type=int, default=20)
    ap.add_argument("--eval-seeds", type=int, default=10)
    ap.add_argument("--seed", type=int, default=0)
    args = ap.parse_args()
    torch.manual_seed(args.seed)
    torch.set_num_threads(1)  # tiny network: threading overhead dominates

    model = Policy(obs_size())
    opt = torch.optim.Adam(model.parameters(), lr=3e-4)
    frozen = PolicyAgent(copy.deepcopy(model))

    def opponents(i):
        bots = [
            RuleBasedAgent("pon", seed=i),
            RandomAgent(i),
            RuleBasedAgent(keep="honors", seed=i),
        ]
        return [None, *bots]

    reward = (
        RewardConfig(round_delta=0.1, placement=None)
        if args.episode == "round"
        else RewardConfig(placement=(0.9, 0.45, 0.0, -1.35))
    )
    venv = VectorEnv(args.envs, reward=reward, seed=args.seed, episode=args.episode,
                     opponents_factory=opponents)  # fmt: skip
    obs, mask, _seat = venv.reset()
    K, T = args.envs, args.steps
    gamma, lam, clip = 0.99, 0.95, 0.2
    t0 = time.perf_counter()
    for update in range(1, args.updates + 1):
        if update % args.snapshot_every == 0:  # adversarial: seat 2 becomes a frozen self
            frozen.model.load_state_dict(model.state_dict())
            for e in venv.envs:
                e.opponents[2] = frozen
        b_obs = torch.zeros(T, K, venv.obs_size)
        b_mask = torch.zeros(T, K, 81, dtype=torch.bool)
        b_act = torch.zeros(T, K, dtype=torch.long)
        b_logp = torch.zeros(T, K)
        b_val = torch.zeros(T, K)
        b_rew = torch.zeros(T, K)
        b_done = torch.zeros(T, K)
        for t in range(T):
            x = torch.from_numpy(obs.copy())
            m = torch.from_numpy(mask.copy())
            with torch.no_grad():
                logits, v = model(x, m)
                dist = torch.distributions.Categorical(logits=logits)
                a = dist.sample()
            b_obs[t], b_mask[t], b_act[t] = x, m, a
            b_logp[t], b_val[t] = dist.log_prob(a), v
            obs, mask, _seat, rew, done = venv.step(a.numpy())
            b_rew[t] = torch.from_numpy(rew[:, 0].copy())
            b_done[t] = torch.from_numpy(done.astype(np.float32))
        with torch.no_grad():
            _, next_v = model(torch.from_numpy(obs.copy()), torch.from_numpy(mask.copy()))
        adv = torch.zeros(T, K)
        last = torch.zeros(K)
        for t in reversed(range(T)):
            nv = next_v if t == T - 1 else b_val[t + 1]
            nonterm = 1.0 - b_done[t]
            delta = b_rew[t] + gamma * nv * nonterm - b_val[t]
            last = delta + gamma * lam * nonterm * last
            adv[t] = last
        ret = adv + b_val
        f = lambda x: x.reshape(T * K, *x.shape[2:])  # noqa: E731
        o, mk, ac, lp, ad, rt = map(f, (b_obs, b_mask, b_act, b_logp, adv, ret))
        ad = (ad - ad.mean()) / (ad.std() + 1e-8)
        for _ in range(4):
            for idx in torch.randperm(T * K).split(256):
                logits, v = model(o[idx], mk[idx])
                dist = torch.distributions.Categorical(logits=logits)
                ratio = (dist.log_prob(ac[idx]) - lp[idx]).exp()
                pg = -torch.min(ratio * ad[idx], ratio.clamp(1 - clip, 1 + clip) * ad[idx]).mean()
                loss = pg + 0.5 * (v - rt[idx]).pow(2).mean() - 0.01 * dist.entropy().mean()
                opt.zero_grad()
                loss.backward()
                nn.utils.clip_grad_norm_(model.parameters(), 0.5)
                opt.step()
        if update % 10 == 0 or update == args.updates:
            sps = update * T * K / (time.perf_counter() - t0)
            print(f"update {update}: episodes {venv.episodes}, mean reward/step "
                  f"{b_rew.mean():.4f}, {sps:.0f} learner steps/s")  # fmt: skip

    print("evaluating greedy policy vs rule-based bots ...")
    res = evaluate(lambda s: PolicyAgent(model, greedy=True),
                   lambda s: RuleBasedAgent("pon", seed=s), range(args.eval_seeds))  # fmt: skip
    print({k: (round(v, 3) if isinstance(v, float) else v) for k, v in res.items()})


if __name__ == "__main__":
    main()
