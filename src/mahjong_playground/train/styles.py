"""Style groups of Houou play and personal datasets (network ladder).

The Houou dataset has no player names, so styles are measured per *seat-game* (one
player's decisions in one game) on three axes, each a rate of decisions taken when the
choice was there, so luck matters less than it would for win or deal-in rates:

- ``calls``: chi / pon / open kan taken when one was allowed;
- ``riichi``: riichi declared when allowed;
- ``push``: against a riichi (not in riichi oneself), a discard that is not genbutsu
  while a genbutsu was in hand.

A style picks the top (``hi``) or bottom (``lo``) share of seat-games on one or more
axes; :func:`subset` writes those games with a ``learn`` mask, so fine-tuning the Houou
network on them (``mahjong-bc train --resume``) learns only from the chosen seats.
:func:`player_dataset` does the same for one player's own games (``mahjong-bc train``
on the owner's Riichi City records gives a "plays like you" network).

    python -m mahjong_playground.train.styles build data/houou0.npz -o data/styles
    python -m mahjong_playground.train.styles player data/riichicity -o data/you.npz
"""

from __future__ import annotations

import argparse
import json
import os
from pathlib import Path

import numpy as np

from ..actions import PASS, RIICHI
from ..config import RuleConfig

_CALLS = (38, 39, 40, 41, 42)
_DISCARDS = 37
FIVES = (4, 13, 22)
KEYS = ("call_opp", "call_taken", "riichi_opp", "riichi_taken", "push_opp", "pushed")
AXES = {"calls": ("call_taken", "call_opp", 3), "riichi": ("riichi_taken", "riichi_opp", 1),
        "push": ("pushed", "push_opp", 2)}  # axis -> (taken, chances, fewest chances)  # fmt: skip

#: name -> label, description, axes. Twelve groups, from single tendencies to mixes.
STYLES: dict[str, dict] = {
    "style-caller": {"label": "the Caller", "axes": {"calls": "hi"},
                     "desc": "Calls a lot: chi and pon whenever they speed the hand up."},
    "style-closed": {"label": "the Purist", "axes": {"calls": "lo"},
                     "desc": "Keeps the hand closed and rarely calls."},
    "style-riichi": {"label": "the Riichi Machine", "axes": {"riichi": "hi"},
                     "desc": "Declares riichi at nearly every chance."},
    "style-dama": {"label": "the Silent One", "axes": {"riichi": "lo"},
                   "desc": "Often stays quiet in tenpai instead of declaring riichi."},
    "style-pusher": {"label": "the Daredevil", "axes": {"push": "hi"},
                     "desc": "Keeps pushing its own hand against riichi."},
    "style-wall": {"label": "the Wall", "axes": {"push": "lo"},
                   "desc": "Folds against riichi: throws safe tiles when it has them."},
    "style-speedster": {"label": "the Speedster", "axes": {"calls": "hi", "push": "hi"},
                        "desc": "Calls for speed and pushes through riichi to win first."},
    "style-fortress": {"label": "the Fortress", "axes": {"calls": "lo", "push": "lo"},
                       "desc": "Closed and careful: builds quietly, folds when threatened."},
    "style-gambler": {"label": "the Gambler", "axes": {"riichi": "hi", "push": "hi"},
                      "desc": "Riichi and push: plays every hand for the big win."},
    "style-sniper": {"label": "the Sniper", "axes": {"riichi": "lo", "calls": "lo"},
                     "desc": "Closed hands, quiet tenpai: waits for the unsuspecting deal-in."},
    "style-brawler": {"label": "the Brawler",
                      "axes": {"calls": "hi", "riichi": "hi", "push": "hi"},
                      "desc": "Aggressive every way: calls, declares and pushes."},
    "style-turtle": {"label": "the Turtle", "axes": {"calls": "lo", "riichi": "lo", "push": "lo"},
                     "desc": "Passive every way: closed, quiet and quick to fold."},
}  # fmt: skip


def _dtype(a: int) -> int:
    return FIVES[a - 34] if a >= 34 else a


def seat_game_features(data: dict) -> dict[str, np.ndarray]:
    """Per (game, seat) counts of the decisions behind the style axes (:data:`KEYS`)."""
    from .. import native

    core = native._require()
    rules = native.make_rules(RuleConfig())
    games = int(data["game"][-1]) + 1
    f = {k: np.zeros((games, 4), np.int32) for k in KEYS}
    acts, off, game, walls, meta = (data[k] for k in ("acts", "off", "game", "walls", "meta"))
    for r in range(len(walls)):
        g = int(game[r])
        m = meta[r]
        st = core.GameState(rules, 0)
        st.new_round(walls[r].tolist(), int(m[0]), int(m[1]), m[4:8].tolist(), int(m[2]),
                     int(m[3]))  # fmt: skip
        pond = [0, 0, 0, 0]
        riichi = [False] * 4
        for packed in acts[off[r] : off[r + 1]].tolist():
            p, a = packed >> 7, packed & 127
            mask = st.legal_actions(p)
            if mask & (mask - 1):
                if mask >> PASS & 1:
                    if any(mask >> c & 1 for c in _CALLS):
                        f["call_opp"][g, p] += 1
                        f["call_taken"][g, p] += a in _CALLS
                else:
                    if mask >> RIICHI & 1 and not riichi[p]:
                        f["riichi_opp"][g, p] += 1
                        f["riichi_taken"][g, p] += a == RIICHI
                    threats = [q for q in range(4) if q != p and riichi[q]]
                    if a < _DISCARDS and threats and not riichi[p]:
                        safe = (1 << 34) - 1
                        for q in threats:
                            safe &= pond[q]
                        opts = {_dtype(x) for x in range(_DISCARDS) if mask >> x & 1}
                        if any(safe >> t & 1 for t in opts):
                            f["push_opp"][g, p] += 1
                            f["pushed"][g, p] += not safe >> _dtype(a) & 1
            st.step(p, a, False)
            if a == RIICHI:
                riichi[p] = True
            elif a < _DISCARDS:
                pond[p] |= 1 << _dtype(a)
    return f


def select(feats: dict, axes: dict[str, str], frac: float = 0.3) -> np.ndarray:
    """Per game, a 4-bit mask of the seats in the top (``hi``) or bottom (``lo``) ``frac``
    of seat-games on every given axis (seat-games with too few chances never qualify)."""
    games = feats["call_opp"].shape[0]
    ok = np.ones((games, 4), bool)
    for axis, side in axes.items():
        taken, opp, least = AXES[axis]
        n = feats[opp]
        has = n >= least
        rate = np.where(has, feats[taken] / np.maximum(n, 1), np.nan)
        vals = rate[has]
        if not len(vals):
            return np.zeros(games, np.uint8)
        if side == "hi":
            ok &= has & (rate >= np.quantile(vals, 1 - frac))
        else:
            ok &= has & (rate <= np.quantile(vals, frac))
    return (ok * (1 << np.arange(4))).sum(1).astype(np.uint8)


def subset(data: dict, masks: np.ndarray, out: str) -> dict:
    """Write the rounds of games with a non-zero mask, with ``learn`` = that mask."""
    keep = np.nonzero(masks[data["game"]])[0]
    off = data["off"]
    lens = off[keep + 1] - off[keep]
    acts = np.concatenate([data["acts"][off[r] : off[r + 1]] for r in keep]) if len(keep) else \
        np.zeros(0, np.uint16)  # fmt: skip
    _, game = np.unique(data["game"][keep], return_inverse=True)
    sub = {"walls": data["walls"][keep], "meta": data["meta"][keep], "fut": data["fut"][keep],
           "rank": data["rank"][keep], "acts": acts, "game": game.astype(np.int32),
           "off": np.concatenate([[0], np.cumsum(lens)]).astype(np.int64),
           "learn": masks[data["game"][keep]].astype(np.uint8)}  # fmt: skip
    os.makedirs(os.path.dirname(os.path.abspath(out)), exist_ok=True)
    np.savez(out, **sub)
    return {"games": int(game.max()) + 1 if len(keep) else 0, "rounds": len(keep),
            "seats": int(np.unpackbits(masks[:, None], axis=1).sum())}  # fmt: skip


def build(data_path: str, out_dir: str, frac: float = 0.3) -> dict:
    """Measure every seat-game once and write one dataset per style."""
    with np.load(data_path) as z:
        data = {k: z[k] for k in z.files}
    feats_path = Path(out_dir) / "features.npz"
    if feats_path.exists():
        with np.load(feats_path) as z:
            feats = {k: z[k] for k in z.files}
    else:
        feats = seat_game_features(data)
        os.makedirs(out_dir, exist_ok=True)
        np.savez(feats_path, **feats)
    info = {}
    for name, style in STYLES.items():
        out = Path(out_dir) / f"{name}.npz"
        if out.exists():
            continue
        info[name] = subset(data, select(feats, style["axes"], frac), str(out))
        print(name, json.dumps(info[name]), flush=True)
    return info


def player_dataset(records, out: str) -> dict:
    """One player's games: ``records`` = [(tenhou.net/6 record, the player's seat)]."""
    from ..importers import import_tenhou6
    from .bc import write_dataset
    from .teacher import game_rounds

    results, learn = [], []
    for rec, seat in records:
        res = game_rounds(import_tenhou6(rec).log)
        results.append(res)
        learn.append(np.full(len(res[0]), 1 << seat, np.uint8))
    return write_dataset(results, out, learn=learn)


def export(name: str, ckpt: str, out: str) -> None:
    """Export a style checkpoint with its seat label and description (needs torch)."""
    from .export_npz import export as export_npz

    s = STYLES[name]
    axes = ", ".join(f"{'high' if v == 'hi' else 'low'} {k}" for k, v in s["axes"].items())
    desc = (f"{s['desc']}\n\nThe Houou behaviour-cloning network fine-tuned on Tenhou Houou "
            f"games of players in this style ({axes}).")  # fmt: skip
    export_npz(ckpt, out, label=f"Network: {s['label']}", desc=desc)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="style groups and personal datasets")
    sub = ap.add_subparsers(dest="cmd", required=True)
    b = sub.add_parser("build", help="Houou dataset -> one dataset per style")
    b.add_argument("data")
    b.add_argument("-o", "--out", required=True)
    b.add_argument("--frac", type=float, default=0.3)
    p = sub.add_parser("player", help="a folder of NAME.json + NAME.seat.json -> dataset")
    p.add_argument("folder")
    p.add_argument("-o", "--out", required=True)
    e = sub.add_parser("export", help="style checkpoint -> packaged numpy network")
    e.add_argument("style", choices=sorted(STYLES))
    e.add_argument("ckpt")
    e.add_argument("out")
    a = ap.parse_args(argv)
    if a.cmd == "build":
        build(a.data, a.out, a.frac)
    elif a.cmd == "player":
        recs = []
        for f in sorted(Path(a.folder).glob("*.json")):
            if not f.name.endswith(".seat.json"):
                seat = json.loads(f.with_suffix(".seat.json").read_text())["seat"]
                recs.append((json.loads(f.read_text()), seat))
        print(json.dumps(player_dataset(recs, a.out)))
    else:
        export(a.style, a.ckpt, a.out)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())


__all__ = ["AXES", "STYLES", "build", "player_dataset", "seat_game_features", "select",
           "subset"]  # fmt: skip
