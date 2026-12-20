"""Minimal terminal debug viewer (#45).

Play-testing happens in the GUI (``python -m mahjong_playground.web``); this is a quick
text view for debugging.

    python -m mahjong_playground.tui                   # play seat 0 against heuristic bots
    python -m mahjong_playground.tui --watch --reveal  # step through a bot-only game
    python -m mahjong_playground.tui --replay game.json --reveal
"""

import argparse

from .actions import action_name, mask_to_list
from .agents import Agent, HeuristicAgent, RandomAgent
from .engine import CALL, F_CALLED, F_RED, F_RIICHI, F_TSUMOGIRI, GameState
from .log import WIND_NAMES, GameLog
from .observation import Observation
from .runner import Table
from .scoring import ANKAN, CHI, meld_types
from .tiles import tiles_to_string

KIND_NAMES = ("chi", "pon", "minkan", "ankan", "shouminkan")


def _tiles(types: list[int]) -> str:
    return tiles_to_string([t * 4 + 1 for t in types])  # copy 1 is never red


def _hand(state: GameState, p: int) -> str:
    c = state.counts[p]
    aka = state.aka[p]
    drawn = state.drawn[p]
    ids = []
    for t in range(34):
        n = c[t]
        if drawn >= 0 and drawn >> 2 == t:
            n -= 1
        red = t in (4, 13, 22) and aka >> (t // 9) & 1
        if red and drawn >= 0 and drawn >> 2 == t and drawn in (16, 52, 88):
            red = False
        ids.extend(t * 4 if red and i == 0 else t * 4 + 1 for i in range(n))
    s = tiles_to_string(ids, state.rules.aka)
    if drawn >= 0:
        s += " + " + tiles_to_string([drawn], state.rules.aka)
    return s


def _meld(m: tuple) -> str:
    kind, t, rel, red = m
    s = _tiles(meld_types(kind, t))
    if red:
        s += "*"
    who = "" if kind == ANKAN else "<" + "-RAL"[rel]  # from Right / Across / Left
    return f"[{KIND_NAMES[kind]} {s}{who}]" if kind != CHI else f"[{s}{who}]"


def _pond(ds: list[int]) -> str:
    out = []
    for d in ds:
        s = _tiles([d & 63])
        if d & F_RED:
            s = s.replace("5", "0")
        if d & F_RIICHI:
            s = "/" + s
        if d & F_CALLED:
            s = "(" + s + ")"
        elif d & F_TSUMOGIRI:
            s += "'"
        out.append(s)
    return " ".join(out)


def render(state: GameState, seat: int = 0, reveal: bool = False) -> str:
    """Text view of a round from ``seat``'s point of view (``reveal`` shows all hands)."""
    rw = WIND_NAMES[state.round_wind]
    lines = [
        f"{rw}{state.dealer + 1}  honba {state.honba}  sticks {state.sticks}  "
        f"tiles left {state.tiles_left}  dora {tiles_to_string(state.dora_indicators, True)}"
    ]
    for p in range(4):
        mark = ">" if p == state.turn else " "
        wind = WIND_NAMES[(p - state.dealer) % 4]
        r = " RIICHI" if state.riichi[p] else ""
        hand = _hand(state, p) if (reveal or p == seat) else f"({sum(state.counts[p])} tiles)"
        melds = " ".join(_meld(m) for m in state.melds[p])
        lines.append(f"{mark}{p} {wind} {state.scores[p]:>6}{r}  {hand} {melds}")
        lines.append(f"      pond: {_pond(state.discards[p])}")
    if state.phase == CALL:
        lines.append(f"  offered: {_tiles([state.window_tile])} from {state.last_discarder}")
    return "\n".join(lines)


class TerminalAgent(Agent):
    """Human player on stdin."""

    name = "human"

    def __init__(self, reveal: bool = False) -> None:
        self.reveal = reveal

    def act(self, obs: Observation, mask: int) -> int:
        print("\n" + render(obs._s, obs.player, self.reveal))
        acts = mask_to_list(mask)
        print("  " + "  ".join(f"{i}:{action_name(a)}" for i, a in enumerate(acts)))
        while True:
            try:
                i = int(input("> "))
                return acts[i]
            except (ValueError, IndexError):
                print("pick a number from the list")

    def observe(self, obs, event):
        if event[0] == "round_end":
            r = event[2]
            print(f"\n*** {r.kind} winners={r.winners} deltas={r.deltas}")
            for h in r.hands:
                print(f"    {h['han']} han {h['fu']} fu: {', '.join(h['yaku'])}")


def _watch(table: Table, reveal: bool) -> None:
    while True:
        print("\n" + render(table.game.state, 0, reveal))
        if input("[enter] step, q quit > ").strip() == "q" or not table.step():
            break


def _replay(path: str, reveal: bool) -> None:
    log = GameLog.load(path)
    g = log.new_game()
    print(render(g.state, 0, reveal))
    for x in log.actions:
        p, a = x >> 7, x & 127
        if input(f"next: seat {p} {action_name(a)}  [enter/q] > ").strip() == "q":
            return
        r = g.step(p, a)
        if r is not None:
            print(f"*** {r.kind} winners={r.winners} deltas={r.deltas}")
        print("\n" + render(g.state, 0, reveal))


def main(argv=None) -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    ap.add_argument("--seed", type=int, default=0)
    ap.add_argument("--watch", action="store_true", help="bots only, step with enter")
    ap.add_argument("--reveal", action="store_true", help="show all hands")
    ap.add_argument("--random", action="store_true", help="random bots instead of heuristic")
    ap.add_argument("--replay", help="step through a saved log")
    ap.add_argument("--save", help="save the game log here when done")
    args = ap.parse_args(argv)
    if args.replay:
        _replay(args.replay, args.reveal)
        return

    def bot(i):
        return RandomAgent(args.seed + i) if args.random else HeuristicAgent()

    agents = [bot(0) if args.watch else TerminalAgent(args.reveal)] + [bot(i) for i in (1, 2, 3)]
    table = Table(agents, seed=args.seed)
    try:
        if args.watch:
            _watch(table, args.reveal)
        else:
            table.play()
    except (KeyboardInterrupt, EOFError):
        print()
    g = table.game
    if g.over:
        print("final:", g.scores, "points:", [round(x, 1) for x in g.final_points])
    if args.save:
        table.log.save(args.save)
        print("saved", args.save)


if __name__ == "__main__":
    main()
