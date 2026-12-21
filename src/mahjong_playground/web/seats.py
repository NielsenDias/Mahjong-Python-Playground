"""Who can sit at the GUI table: every registered bot plus trained networks (#83).

Networks are ``ckpt:PATH`` (our PPO / behaviour-cloning checkpoints) and ``mortal:PATH``
(Mortal through the mjai bridge). They come from ``--bot`` flags and from the Elo World
results file, and are offered only if they can load here.
"""

import importlib.util
import os

from ..arena import BOTS

NETWORK_PREFIXES = ("ckpt:", "mortal:")
MORTAL_LABELS = {"mortal_582500": "Mortal v4 (582k)", "mortal3": "Mortal v3"}

MORTAL_TEXT = (
    "Mortal is an open-source deep-learning mahjong AI (AGPL, by Equim). It reads the "
    "whole public game state plus its own hand through a large residual network and "
    "scores every legal move with a Q-value: the expected final result of the game if it "
    "plays that move. It then picks the highest one. It was trained by self-play "
    "reinforcement learning on top of human game records, so it has no hand-written "
    "rules: its defence, calls and riichi timing all come from training. It runs through "
    "the mjai bridge at about 75 ms per decision. In Last moves you see its top three "
    "moves with their Q-values (scores, not probabilities)."
)
CKPT_TEXT = (
    "A neural network trained in this project. Runs under runs/bc* are behaviour cloning: "
    "the network learned to copy the moves of Tenhou Houou (top-room) players. Runs under "
    "runs/ppo* were trained by PPO self-play (possibly warm-started from a behaviour "
    "cloning checkpoint). It sees the same observation a learning agent gets (own hand "
    "plus public information, 1697 numbers) and outputs a probability for every legal "
    "move plus a value: its estimate of the final result. At the table it plays its most "
    "likely move. In Last moves you see the value and the top three moves with their "
    "probabilities. It follows no hand-written rules."
)


def is_network(name: str) -> bool:
    return name.startswith(NETWORK_PREFIXES)


def _path(name: str) -> str:
    return name.split(":", 1)[1].partition("?")[0]


def network_label(name: str) -> str:
    path = _path(name)
    stem = os.path.splitext(os.path.basename(path))[0]
    if name.startswith("mortal:"):
        return MORTAL_LABELS.get(stem, f"Mortal ({stem})")
    parent = os.path.basename(os.path.dirname(os.path.abspath(path)))
    return f"Network {parent}/{os.path.basename(path)}"


def network_description(name: str) -> str:
    text = MORTAL_TEXT if name.startswith("mortal:") else CKPT_TEXT
    return f"{text}\n\nWeights: {_path(name)}"


def network_status(name: str) -> tuple[bool, str]:
    """(can it load here, why not)."""
    if not os.path.isfile(_path(name)):
        return False, f"file not found: {_path(name)}"
    if importlib.util.find_spec("torch") is None:
        return False, "needs torch (pip install -e '.[train]')"
    if name.startswith("mortal:"):
        d = os.environ.get("MORTAL_DIR")
        if not d or not os.path.isdir(d):
            return False, "set MORTAL_DIR to Mortal's mortal/ directory (see scripts/gui.sh)"
    return True, ""


def _long(name: str) -> str:
    try:
        from ..arena.descriptions import describe
    except ImportError:  # descriptions not written yet
        return BOTS[name].desc
    return describe(name)


def seat_catalog(extra: list[str], results_bots: list[str]) -> list[dict]:
    """Every seatable bot: registry bots by tier, then networks (deduplicated)."""
    out = []
    for name, spec in sorted(BOTS.items(), key=lambda kv: (kv[1].tier, kv[0])):
        out.append({"name": name, "label": name, "tier": spec.tier,
                    "group": f"Tier {spec.tier}", "desc": spec.desc, "long": _long(name),
                    "available": True, "reason": ""})  # fmt: skip
    seen = set()
    for name in [*extra, *results_bots]:
        if not is_network(name) or name in seen:
            continue
        seen.add(name)
        ok, why = network_status(name)
        desc = "Mortal (deep Q-network)" if name.startswith("mortal:") else "Trained network"
        out.append({"name": name, "label": network_label(name), "tier": None,
                    "group": "Networks", "desc": desc, "long": network_description(name),
                    "available": ok, "reason": why})  # fmt: skip
    return out
