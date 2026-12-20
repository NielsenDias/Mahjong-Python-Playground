"""Play with a trained network as a regular :class:`~mahjong_playground.agents.Agent`.

Arena / evaluate / GUI use bot names of the form ``ckpt:PATH`` (greedy) or
``ckpt:PATH?sample`` (sample from the policy); see :func:`registry.make`.
"""

import numpy as np
import torch

from ..actions import NUM_ACTIONS
from ..agents import Agent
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


def load_agent(spec: str, seed: int = 0) -> PolicyAgent:
    """``PATH`` or ``PATH?sample``. Models are cached per process (one per path)."""
    torch.set_num_threads(1)
    path, _, opt = spec.partition("?")
    model = _CACHE.get(path)
    if model is None:
        model = _CACHE[path] = load_checkpoint(path)[0]
    return PolicyAgent(model, greedy=opt != "sample", seed=seed)
