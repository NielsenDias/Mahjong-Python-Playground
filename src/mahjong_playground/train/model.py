"""Policy/value network and checkpoints (#80).

The observation (see :mod:`~mahjong_playground.encode`) is ``NUM_PLANES x 34`` tile planes
plus scalars. Tile planes go through a small 1-D residual conv tower over the 34 tile
columns (neighbouring columns are neighbouring ranks, which is where shapes live); the
result is flattened, joined with the scalars and fed to policy (81 logits) and value
heads. Illegal actions are masked to -inf-ish before the softmax.
"""

from dataclasses import asdict, dataclass

import torch
from torch import nn

from ..actions import NUM_ACTIONS
from ..encode import NUM_PLANES, NUM_SCALARS, ORACLE_PLANES

NEG = -1e9


@dataclass(frozen=True)
class NetConfig:
    channels: int = 32
    blocks: int = 3
    hidden: int = 256
    oracle: bool = False

    @property
    def planes(self) -> int:
        return NUM_PLANES + (ORACLE_PLANES if self.oracle else 0)


class _Block(nn.Module):
    def __init__(self, c: int) -> None:
        super().__init__()
        self.c1 = nn.Conv1d(c, c, 3, padding=1)
        self.c2 = nn.Conv1d(c, c, 3, padding=1)

    def forward(self, x):
        return torch.relu(x + self.c2(torch.relu(self.c1(x))))


class PolicyNet(nn.Module):
    def __init__(self, cfg: NetConfig = NetConfig()) -> None:
        super().__init__()
        self.cfg = cfg
        c = cfg.channels
        self.stem = nn.Conv1d(cfg.planes, c, 3, padding=1)
        self.tower = nn.Sequential(*[_Block(c) for _ in range(cfg.blocks)])
        self.squeeze = nn.Conv1d(c, 8, 1)
        self.fc = nn.Linear(8 * 34 + NUM_SCALARS, cfg.hidden)
        self.pi = nn.Linear(cfg.hidden, NUM_ACTIONS)
        self.v = nn.Linear(cfg.hidden, 1)
        nn.init.zeros_(self.pi.bias)
        self.pi.weight.data.mul_(0.01)  # near-uniform initial policy

    def forward(self, x: torch.Tensor, mask: torch.Tensor):
        n = self.cfg.planes * 34
        planes = x[:, :n].view(-1, self.cfg.planes, 34)
        h = torch.relu(self.stem(planes))
        h = torch.relu(self.squeeze(self.tower(h))).flatten(1)
        h = torch.relu(self.fc(torch.cat([h, x[:, n:]], 1)))
        logits = self.pi(h).masked_fill(~mask, NEG)
        return logits, self.v(h).squeeze(-1)


def save_checkpoint(path: str, model: PolicyNet, **meta) -> None:
    torch.save({"net": asdict(model.cfg), "state_dict": model.state_dict(), "meta": meta}, path)


def load_checkpoint(path: str, map_location: str = "cpu") -> tuple[PolicyNet, dict]:
    ck = torch.load(path, map_location=map_location, weights_only=True)
    model = PolicyNet(NetConfig(**ck["net"]))
    model.load_state_dict(ck["state_dict"])
    model.eval()
    return model, ck.get("meta", {})


def widen_to_oracle(model: PolicyNet) -> PolicyNet:
    """The same network with the oracle input planes added (cheater networks): their
    stem weights start at zero, so it plays exactly like ``model`` until trained."""
    if model.cfg.oracle:
        return model
    wide = PolicyNet(NetConfig(**{**asdict(model.cfg), "oracle": True}))
    state = model.state_dict()
    w = state["stem.weight"]
    pad = torch.zeros(w.shape[0], ORACLE_PLANES, w.shape[2], dtype=w.dtype)
    state["stem.weight"] = torch.cat([w, pad], 1)
    wide.load_state_dict(state)
    return wide
