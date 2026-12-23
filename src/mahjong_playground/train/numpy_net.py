"""The policy network's forward pass in numpy (move review, website seat; #129).

Mirrors :class:`~.model.PolicyNet` without torch, so it runs in the browser (Pyodide has
numpy, not torch) and in the app without the ``train`` extra. Weights come from an
``.npz`` written by :mod:`.export_npz`; ``bc_houou.npz`` next to this file is the
behaviour-cloning run ``runs/bc1/best.pt`` (Tenhou Houou games, 74.2 % validation
accuracy). ``tests/test_numpy_net.py`` checks it against torch.
"""

from __future__ import annotations

from pathlib import Path

import numpy as np

from ..actions import NUM_ACTIONS, RON, TSUMO
from ..agents import Agent
from ..config import DEFAULT_RULES, RuleConfig
from ..encode import NUM_PLANES, ORACLE_PLANES, Encoder

BC_HOUOU = Path(__file__).with_name("bc_houou.npz")
NETS_DIR = Path(__file__).with_name("nets")  # packaged small networks: seats ``net:NAME``
NEG = -1e9


def _conv(x: np.ndarray, w: np.ndarray, b: np.ndarray) -> np.ndarray:
    """``Conv1d`` with padding ``(k - 1) // 2``: x (B, Cin, L), w (Cout, Cin, k)."""
    k = w.shape[2]
    if k == 1:
        return np.einsum("bcl,oc->bol", x, w[:, :, 0]) + b[None, :, None]
    pad = (k - 1) // 2
    xp = np.pad(x, ((0, 0), (0, 0), (pad, pad)))
    n = x.shape[2]
    out = sum(np.einsum("bcl,oc->bol", xp[:, :, j : j + n], w[:, :, j]) for j in range(k))
    return out + b[None, :, None]


def _relu(x: np.ndarray) -> np.ndarray:
    return np.maximum(x, 0, out=x)


class NumpyPolicy:
    def __init__(self, weights: dict[str, np.ndarray], planes: int, blocks: int,
                 source: Path | None = None, temperature: float = 0.0) -> None:  # fmt: skip
        self.w = weights
        self.planes = planes
        self.blocks = blocks
        self.source = source
        self.temperature = temperature  # seats sample at this temperature (0: top move)

    @classmethod
    def load(cls, path: str | Path | None = None) -> NumpyPolicy:
        """The network in ``path`` (default: the packaged Houou behaviour-cloning net)."""
        path = Path(path or BC_HOUOU)
        with np.load(path) as z:
            w = {k: z[k].astype(np.float32) for k in z.files if not k.startswith("cfg_")}
            oracle = bool(z["cfg_oracle"])
            blocks = int(z["cfg_blocks"])
            temp = float(z["cfg_temperature"]) if "cfg_temperature" in z.files else 0.0
        planes = NUM_PLANES + (ORACLE_PLANES if oracle else 0)
        if w["stem.weight"].shape[1] != planes:
            raise ValueError(f"{path}: the network takes {w['stem.weight'].shape[1]} input "
                             f"planes, this version encodes {planes} (oracle planes changed; "
                             "re-export or retrain it)")  # fmt: skip
        return cls(w, planes, blocks, path, temp)

    @property
    def oracle(self) -> bool:
        """Sees the hidden-information planes (a cheater network)."""
        return self.planes > NUM_PLANES

    def forward(self, x: np.ndarray, mask: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
        """``(logits (B, 81), value (B,))`` for observations ``x`` (B, obs) and legal
        ``mask`` (B, 81) bool; illegal logits are ``-1e9`` as in torch."""
        w = self.w
        n = self.planes * 34
        h = _relu(_conv(x[:, :n].reshape(-1, self.planes, 34), w["stem.weight"], w["stem.bias"]))
        for i in range(self.blocks):
            p = f"tower.{i}."
            t = _relu(_conv(h, w[p + "c1.weight"], w[p + "c1.bias"]))
            h = _relu(h + _conv(t, w[p + "c2.weight"], w[p + "c2.bias"]))
        h = _relu(_conv(h, w["squeeze.weight"], w["squeeze.bias"])).reshape(len(x), -1)
        h = _relu(np.concatenate([h, x[:, n:]], 1) @ w["fc.weight"].T + w["fc.bias"])
        logits = h @ w["pi.weight"].T + w["pi.bias"]
        logits = np.where(mask, logits, NEG).astype(np.float32)
        value = (h @ w["v.weight"].T + w["v.bias"])[:, 0]
        return logits, value

    def probs(self, x: np.ndarray, mask: int) -> np.ndarray:
        """Move probabilities (81,) for one observation; 0 for illegal actions."""
        m = np.array([mask >> a & 1 for a in range(NUM_ACTIONS)], bool)[None]
        logits, _ = self.forward(x[None].astype(np.float32), m)
        z = logits[0] - logits[0].max()
        e = np.where(m[0], np.exp(z), 0.0)
        return e / e.sum()


_SHARED: NumpyPolicy | None = None


def shared() -> NumpyPolicy:
    """One loaded copy of the packaged network per process."""
    global _SHARED
    if _SHARED is None:
        _SHARED = NumpyPolicy.load()
    return _SHARED


class NumpyPolicyAgent(Agent):
    """A seat played by the numpy network: its most likely legal move, or (a network
    stored with a ``temperature``) a move drawn from its probabilities, seeded."""

    name = "bc-houou"

    def __init__(self, net: NumpyPolicy | None = None, seed: int = 0) -> None:
        self.net = net or shared()
        self.rng = np.random.default_rng(seed)
        self.enc = Encoder(oracle=self.net.oracle)  # cheaters read the whole game state
        self.buf = np.zeros(self.enc.size, np.float32)
        self.last_info = None

    def evaluate(self, obs, mask: int) -> tuple[np.ndarray, float, np.ndarray]:
        """(probabilities over the 81 actions, value, raw logits) for this decision."""
        x = self.enc.encode_obs(obs, self.buf)
        m = np.array([[mask >> a & 1 for a in range(NUM_ACTIONS)]], bool)
        logits, v = self.net.forward(x[None], m)
        z = logits[0] - logits[0].max()
        p = np.where(m[0], np.exp(z), 0.0)
        p /= p.sum()
        return p, float(v[0]), logits[0]

    def act(self, obs, mask: int) -> int:
        if not mask & (mask - 1):
            return mask.bit_length() - 1
        if self.net.oracle:  # cheaters never decline a win
            for win in (TSUMO, RON):
                if mask >> win & 1:
                    return win
        p, v, z = self.evaluate(obs, mask)
        m = np.array([[mask >> a & 1 for a in range(NUM_ACTIONS)]], bool)
        top = np.argsort(-p)[:3]
        self.last_info = {"value": round(v, 3),
                          "policy": [[int(i), round(float(p[i]), 3)] for i in top]}  # fmt: skip
        t = self.net.temperature
        if t <= 0:
            move = int(np.argmax(p))
        else:
            q = np.where(m[0], np.exp((z - z.max()) / t), 0.0)
            move = int(self.rng.choice(NUM_ACTIONS, p=q / q.sum()))
        if self.net.oracle:  # cheaters never deal in when another move doesn't
            from .cheater import guard

            safe = guard(obs._s, obs.player, mask, p, move)
            if safe != move:
                self.last_info["guarded"] = move
                move = safe
        return move


def net_path(name: str) -> Path:
    """``net:NAME`` -> the packaged ``nets/NAME.npz``; a name with a slash or ending in
    ``.npz`` is a file path."""
    if name.endswith(".npz") or "/" in name:
        return Path(name)
    return Path(NETS_DIR) / f"{name}.npz"


def packaged_nets() -> list[str]:
    """Seat names (``net:NAME``) of the packaged networks."""
    return [f"net:{p.stem}" for p in sorted(Path(NETS_DIR).glob("*.npz"))]


def net_meta(name: str) -> dict:
    """``{"label", "desc"}`` stored with a network (``export_npz --label/--desc``)."""
    with np.load(net_path(name)) as z:
        return {k: str(z[f"cfg_{k}"]) if f"cfg_{k}" in z.files else "" for k in ("label", "desc")}


_LOADED: dict[str, NumpyPolicy] = {}


def set_temperature(path: str | Path, t: float) -> None:
    """Store the sampling temperature of a network file (0: always the top move)."""
    with np.load(path) as z:
        arrays = {k: z[k] for k in z.files}
    arrays["cfg_temperature"] = np.float32(t)
    np.savez_compressed(path, **arrays)
    _LOADED.pop(str(path), None)


class MixAgent(Agent):
    """The occasional cheater: on each decision with a choice, a seeded coin picks the
    ``cheat`` seat (share ``rate``) or the ``honest`` one. ``last_info["cheated"]`` says
    which played (ground truth for cheat flagging)."""

    def __init__(self, honest: Agent, cheat: Agent, rate: float, seed: int = 0) -> None:
        import random

        self.honest, self.cheat, self.rate = honest, cheat, rate
        self.rng = random.Random(seed)
        self.last_info = None

    def reset(self, seat: int, rules: RuleConfig = DEFAULT_RULES) -> None:
        super().reset(seat, rules)
        self.honest.reset(seat, rules)
        self.cheat.reset(seat, rules)

    def act(self, obs, mask: int) -> int:
        if not mask & (mask - 1):
            return mask.bit_length() - 1
        cheated = self.rng.random() < self.rate
        seat = self.cheat if cheated else self.honest
        move = seat.act(obs, mask)
        self.last_info = {**(seat.last_info or {}), "cheated": cheated}
        return move


def make_mix(out: str | Path, partner: str, rate: float, label: str = "",
             desc: str = "") -> None:  # fmt: skip
    """Write a mix seat: the Houou network, playing the network ``partner`` (a packaged
    name or a path) on a share ``rate`` of its decisions. No weights of its own."""
    np.savez_compressed(out, cfg_mix=partner, cfg_mix_rate=np.float32(rate),
                        cfg_label=label, cfg_desc=desc)  # fmt: skip


def net_agent(name: str, seed: int = 0) -> Agent:
    """A seat played by the numpy network ``name`` (see :func:`net_path`); a mix file
    (:func:`make_mix`) gives a :class:`MixAgent`."""
    path = str(net_path(name))
    with np.load(path) as z:
        mix = (str(z["cfg_mix"]), float(z["cfg_mix_rate"])) if "cfg_mix" in z.files else None
    if mix:
        honest = NumpyPolicyAgent(shared(), seed)
        agent: Agent = MixAgent(honest, net_agent(mix[0], seed), mix[1], seed)
    else:
        if path not in _LOADED:
            _LOADED[path] = NumpyPolicy.load(path)
        agent = NumpyPolicyAgent(_LOADED[path], seed)
    agent.name = f"net:{name}"
    return agent


def main(argv: list[str] | None = None) -> None:
    import argparse

    ap = argparse.ArgumentParser(description="packaged numpy networks")
    sub = ap.add_subparsers(dest="cmd", required=True)
    m = sub.add_parser("mix", help="write a mix seat (the occasional cheater)")
    m.add_argument("out")
    m.add_argument("partner", help="packaged network name or .npz path")
    m.add_argument("rate", type=float)
    m.add_argument("--label", default="")
    m.add_argument("--desc", default="")
    a = ap.parse_args(argv)
    make_mix(a.out, a.partner, a.rate, a.label, a.desc)


if __name__ == "__main__":
    main()
