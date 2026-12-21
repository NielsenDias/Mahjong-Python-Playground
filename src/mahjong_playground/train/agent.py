"""Play with a trained network as a regular :class:`~mahjong_playground.agents.Agent`.

Arena / evaluate / GUI use bot names of the form ``ckpt:PATH`` (greedy) or
``ckpt:PATH?sample`` (sample from the policy); see :func:`registry.make`.

``?rules=a+b`` (also ``?sample&rules=...``) puts rule overlays from the plus bots
(:mod:`~mahjong_playground.arena.bots.plus`, #125) on top of the network. Overlays are
joined with ``+``, not ``,``, because bot lists are comma-separated:

- ``defense``: when riichi-book-one's push/fold says fold, fold with its kabe + mawashi
  tile choice (and skip calls) instead of asking the network;
- ``riichi``: declare riichi whenever it is legal (and not folding);
- ``placement``: in the last hand, a leader 4000+ ahead folds to any riichi or big open
  hand.
"""

import numpy as np
import torch

from ..actions import NUM_ACTIONS, RIICHI
from ..agents import WIN_BITS, Agent
from ..config import DEFAULT_RULES
from ..encode import Encoder
from .model import PolicyNet, load_checkpoint

_CACHE: dict[str, PolicyNet] = {}


class PolicyAgent(Agent):
    name = "policy"

    def __init__(self, model: PolicyNet, greedy: bool = True, seed: int = 0) -> None:
        self.model = model
        self.greedy = greedy
        self.enc = Encoder(oracle=False)
        self.buf = np.zeros(self.enc.size, np.float32)
        self.mbuf = np.zeros(NUM_ACTIONS, bool)
        self.gen = torch.Generator().manual_seed(seed)

    @torch.inference_mode()
    def act(self, obs, mask: int) -> int:
        if not mask & (mask - 1):
            return mask.bit_length() - 1
        x = torch.from_numpy(self.enc.encode_obs(obs, self.buf)).unsqueeze(0)
        m = self.mbuf
        for a in range(NUM_ACTIONS):
            m[a] = mask >> a & 1
        logits, v = self.model(x, torch.from_numpy(m).unsqueeze(0))
        if self.greedy:
            a = int(logits.argmax())
        else:
            a = int(torch.multinomial(torch.softmax(logits[0], 0), 1, generator=self.gen))
        top = torch.topk(torch.softmax(logits[0], 0), 3)
        pol = [[int(i), round(float(p), 3)] for p, i in zip(top.values, top.indices, strict=True)]
        self.last_info = {"value": round(float(v), 3), "policy": pol}
        return a


OVERLAYS = ("defense", "riichi", "placement")


def _helper(overlays: set[str]):
    """A riichi-book-one built from the plus mixins the overlays need (it only ever
    decides folds)."""
    from ..arena.bots.book import RiichiBookOne
    from ..arena.bots.plus import Kabe, Mawashi, Placement

    class NeverFolds(RiichiBookOne):
        def _threats(self, obs):
            return []

    base = (Mawashi, Kabe, RiichiBookOne) if "defense" in overlays else (Mawashi, Kabe, NeverFolds)
    mixins = (Placement,) if "placement" in overlays else ()
    return type("OverlayHelper", (*mixins, *base), {})()


class RuledAgent(Agent):
    """A network with rule overlays (see the module docstring)."""

    def __init__(self, inner: PolicyAgent, overlays: set[str]) -> None:
        self.inner = inner
        self.overlays = overlays
        self.helper = _helper(overlays) if overlays & {"defense", "placement"} else None

    def reset(self, seat: int, rules=DEFAULT_RULES) -> None:
        super().reset(seat, rules)
        self.inner.reset(seat, rules)
        if self.helper:
            self.helper.reset(seat, rules)

    def _folding(self, obs) -> bool:
        h = self.helper
        if h is None:
            return False
        threats = h._threats(obs)
        return bool(threats) and h._defending(obs, threats, obs.shanten())

    def act(self, obs, mask: int) -> int:
        if not mask & WIN_BITS:
            folding = self._folding(obs)
            if folding:
                self.last_info = {"overlay": "fold"}
                return self.helper.act(obs, mask)
            if "riichi" in self.overlays and mask >> RIICHI & 1:
                self.last_info = {"overlay": "riichi"}
                return RIICHI
        a = self.inner.act(obs, mask)
        self.last_info = self.inner.last_info
        return a


def load_agent(spec: str, seed: int = 0) -> Agent:
    """``PATH``, ``PATH?sample``, ``PATH?rules=a+b`` or ``PATH?sample&rules=a+b``. Models
    are cached per process (one per path)."""
    torch.set_num_threads(1)
    path, _, opt = spec.partition("?")
    parts = [x for x in opt.split("&") if x]
    overlays: set[str] = set()
    for part in parts:
        if part.startswith("rules="):
            overlays |= {r for r in part[6:].split("+") if r}
        elif part != "sample":
            raise ValueError(f"unknown checkpoint option {part!r} (sample, rules=...)")
    bad = overlays - set(OVERLAYS)
    if bad:
        raise ValueError(f"unknown rule overlay {', '.join(sorted(bad))}; known: {OVERLAYS}")
    model = _CACHE.get(path)
    if model is None:
        model = _CACHE[path] = load_checkpoint(path)[0]
    agent = PolicyAgent(model, greedy="sample" not in parts, seed=seed)
    return RuledAgent(agent, overlays) if overlays else agent
