"""mjai bot backends for :class:`~.mjai.MjaiAgent` (#72).

Mortal (https://github.com/Equim-chan/Mortal, AGPL) is not bundled. To play it:

1. build ``libriichi`` (``cargo build -p libriichi --lib --release``) and copy
   ``target/release/libriichi.so`` to ``Mortal/mortal/libriichi.so``;
2. point ``MORTAL_DIR`` at ``Mortal/mortal`` (or keep the weights in a folder next to the
   ``Mortal`` checkout, e.g. ``ext/weights`` + ``ext/Mortal``, and it is found without
   the variable) and pass a checkpoint as ``mortal:/path/to/mortal.pth`` wherever a bot
   name is accepted.

The bot runs in-process: libriichi's ``Bot.react`` takes one mjai event and returns
the reaction when that seat has a decision. Networks are loaded once per process.
"""

from __future__ import annotations

import json
import os
import sys

from .mjai import MjaiAgent

_ENGINES: dict[str, object] = {}


def find_mortal_dir(weights: str | None = None) -> str | None:
    """``MORTAL_DIR`` if set, else ``Mortal/mortal`` (with libriichi) beside the folder
    holding ``weights`` (#123); None when neither exists."""
    d = os.environ.get("MORTAL_DIR")
    if d:
        return d if os.path.isdir(d) else None
    if weights:
        cand = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(weights))),
                            "Mortal", "mortal")  # fmt: skip
        if os.path.isdir(cand) and any(f.startswith("libriichi") for f in os.listdir(cand)):
            return cand
    return None


def _mortal_path(weights: str | None = None) -> str:
    d = find_mortal_dir(weights)
    if not d:
        raise RuntimeError("set MORTAL_DIR to Mortal's mortal/ directory (with libriichi.so)")
    if d not in sys.path:
        sys.path.insert(0, d)
    return d


def mortal_engine(weights: str):
    """A Mortal engine for ``weights`` (cached per process)."""
    if weights in _ENGINES:
        return _ENGINES[weights]
    _mortal_path(weights)
    import torch
    from engine import MortalEngine  # Mortal's own modules
    from model import DQN, Brain

    torch.set_num_threads(int(os.environ.get("MORTAL_THREADS", "1")))
    state = torch.load(weights, weights_only=True, map_location="cpu")
    cfg = state["config"]
    version = cfg["control"].get("version", 1)
    brain = Brain(version=version, num_blocks=cfg["resnet"]["num_blocks"],
                  conv_channels=cfg["resnet"]["conv_channels"]).eval()  # fmt: skip
    dqn = DQN(version=version).eval()
    brain.load_state_dict(state["mortal"])
    dqn.load_state_dict(state["current_dqn"])
    eng = MortalEngine(brain, dqn, version=version, is_oracle=False,
                       device=torch.device("cpu"), enable_amp=False, enable_quick_eval=True,
                       enable_rule_based_agari_guard=True, name="mortal")  # fmt: skip
    _ENGINES[weights] = eng
    return eng


class MortalBackend:
    def __init__(self, weights: str) -> None:
        self.engine = mortal_engine(weights)
        self.bot = None

    def start(self, seat: int) -> None:
        from libriichi.mjai import Bot

        self.bot = Bot(self.engine, seat)

    def react(self, event: dict) -> dict | None:
        r = self.bot.react(json.dumps(event, separators=(",", ":")))
        return json.loads(r) if r else None


def mortal_agent(weights: str, name: str | None = None) -> MjaiAgent:
    return MjaiAgent(MortalBackend(weights), name or f"mortal:{weights}")
