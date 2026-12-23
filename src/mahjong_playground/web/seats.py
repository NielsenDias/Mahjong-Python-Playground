"""Who can sit at the GUI table: every registered bot plus trained networks (#83).

Networks are ``ckpt:PATH`` (our PPO / behaviour-cloning checkpoints), ``mortal:PATH``
(Mortal through the mjai bridge) and ``net:NAME`` (small numpy networks packaged in
``train/nets``; they play on the website too). They come from ``--bot`` flags, the
packaged networks and the Elo World results file, and are offered only if they can load
here.
"""

import importlib.util
import os
import sys

from ..arena import BOTS
from ..arena.descriptions import describe

NETWORK_PREFIXES = ("ckpt:", "mortal:", "net:")
BC_HOUOU = "bc-houou"  # the packaged numpy copy of runs/bc1/best.pt (move review, website)
BC_HOUOU_SOURCE = "ckpt:runs/bc1/best.pt"  # its Elo World name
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


NET_TEXT = (
    "A small neural network trained in this project, run in numpy (so it plays on the "
    "website too). It sees the same observation a learning agent gets (own hand plus "
    "public information) and plays its most likely move. In Last moves you see the value "
    "and the top three moves with their probabilities."
)


CHEATER_TIER = 5  # arena/bots/cheaters.py
CHEATER_NOTE = ("This bot sees everything: other hands and the wall. Its move hints (Last "
                "moves) are computed from that, so they reveal hidden tiles.")  # fmt: skip


def network_label(name: str) -> str:
    if name.startswith("net:"):
        from ..train.numpy_net import net_meta

        return net_meta(_path(name))["label"] or f"Network {_path(name)}"
    path = _path(name)
    stem = os.path.splitext(os.path.basename(path))[0]
    if name.startswith("mortal:"):
        return MORTAL_LABELS.get(stem, f"Mortal ({stem})")
    parent = os.path.basename(os.path.dirname(os.path.abspath(path)))
    label = f"Network {parent}/{os.path.basename(path)}"
    for part in name.partition("?")[2].split("&"):
        if part.startswith("rules="):  # rule overlays (#125)
            label += " + " + ", ".join(r for r in part[6:].split("+") if r)
        elif part == "sample":
            label += " (sampled)"
    return label


def network_description(name: str) -> str:
    if name.startswith("net:"):
        from ..train.numpy_net import net_meta

        meta = net_meta(_path(name))
        desc = meta["desc"]
        text = f"{desc}\n\n{NET_TEXT}" if desc else NET_TEXT
        return f"{text}\n\n{CHEATER_NOTE}" if meta["label"].startswith("Cheater") else text
    text = MORTAL_TEXT if name.startswith("mortal:") else CKPT_TEXT
    return f"{text}\n\nWeights: {_path(name)}"


def network_status(name: str) -> tuple[bool, str]:
    """(can it load here, why not)."""
    if name.startswith("net:"):
        from ..train.numpy_net import net_path

        ok = net_path(_path(name)).is_file()
        return ok, "" if ok else f"file not found: {net_path(_path(name))}"
    if sys.platform == "emscripten":  # the website (#129): networks need the app
        return False, ("needs the full app (download it from GitHub); the website can't run "
                       "this network")  # fmt: skip
    if not os.path.isfile(_path(name)):
        return False, f"file not found: {_path(name)}"
    if importlib.util.find_spec("torch") is None:
        return False, "needs torch (pip install -e '.[train]')"
    if name.startswith("mortal:"):
        from ..mjai_bots import find_mortal_dir

        if not find_mortal_dir(_path(name)):
            return False, "set MORTAL_DIR to Mortal's mortal/ directory (see scripts/gui.sh)"
    return True, ""


BANDS = ((1750, "Strongest (1750+)"), (1650, "Strong (1650–1749)"),
         (1500, "Middling (1500–1649)"), (-10**9, "Weak (below 1500)"))  # fmt: skip


def skill_band(elo: int | None) -> str:
    if elo is None:
        return "Unrated"
    return next(label for floor, label in BANDS if elo >= floor)


def seat_catalog(extra: list[str], ratings: dict[str, int]) -> list[dict]:
    """Every seatable bot (registry + networks, deduplicated), strongest Elo World rating
    first; unrated bots last by name. ``group`` keeps the tier for the Results tab,
    ``band`` is the skill band the seat picker groups by."""
    out = []
    for name, spec in BOTS.items():
        out.append({"name": name, "label": name, "tier": spec.tier,
                    "group": f"Tier {spec.tier}", "desc": spec.desc, "long": describe(name),
                    "available": True, "reason": ""})  # fmt: skip
    out.append({"name": BC_HOUOU, "label": "Network: Houou behaviour cloning", "tier": None,
                "group": "Networks", "desc": "Trained network (runs in numpy)",
                "long": network_description(BC_HOUOU_SOURCE),
                "available": True, "reason": ""})  # fmt: skip
    seen = set()
    from ..train.numpy_net import packaged_nets

    for name in [*extra, *packaged_nets(), *ratings]:
        if not is_network(name) or name in seen or name == BC_HOUOU_SOURCE:
            continue  # (the Houou network is listed once, as the numpy seat above)
        seen.add(name)
        ok, why = network_status(name)
        desc = {"mortal:": "Mortal (deep Q-network)", "net:": "Small network (runs in numpy)"
                }.get(name[: name.index(":") + 1], "Trained network")  # fmt: skip
        out.append({"name": name, "label": network_label(name), "tier": None,
                    "group": "Networks", "desc": desc, "long": network_description(name),
                    "available": ok, "reason": why})  # fmt: skip
    web = sys.platform == "emscripten"
    for e in out:
        # cheaters (tier 5 bots, "Cheater: ..." networks) read hidden information
        e["cheater"] = e["tier"] == CHEATER_TIER or e["label"].startswith("Cheater")
        if e["tier"] == CHEATER_TIER:
            e["long"] = f"{e['long']}\n\n{CHEATER_NOTE}"
        e["elo"] = ratings.get(BC_HOUOU_SOURCE if e["name"] == BC_HOUOU else e["name"])
        e["note"] = "" if e["available"] else ("app only" if web else "unavailable")
        e["band"] = skill_band(e["elo"])
    out.sort(key=lambda e: (e["elo"] is None, -(e["elo"] or 0), e["name"]))
    return out
