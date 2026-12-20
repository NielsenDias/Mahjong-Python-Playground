"""Bot profiles: every bot against three copies of a reference player, as a PDF.

    mahjong-profile --bots all --seeds 32 -o profiles/
    mahjong-profile --bots hitman,tilt --elo eloworld/full/summary.json -o profiles/

Each bot sits with three ``baseline`` players (--ref) in every seat over the same
seeds; a table of four reference players on those seeds gives the comparison numbers.
Writes DIR/profiles.pdf (overview pages plus one page per bot), DIR/profiles.json and
caches games in DIR/games.jsonl. Needs matplotlib (``pip install .[report]``).
"""

import argparse
import json
import math
import os
import sys
import time

from ..config import RuleConfig
from .blurbs import BLURBS
from .match import Job, iter_records, job_key, rules_key, run
from .registry import BOTS, resolve

REF = "baseline"


def profile_jobs(bots: list[str], seeds: list[int], ref: str = REF) -> list[Job]:
    jobs: list[Job] = [((ref,) * 4, s) for s in seeds]
    for b in bots:
        if b == ref:
            continue
        for s in seeds:
            for seat in range(4):
                seats = [ref] * 4
                seats[seat] = b
                jobs.append((tuple(seats), s))
    return jobs


def _pct(a, b):
    return a / b if b else 0.0


def _new_acc() -> dict:
    return {"games": 0, "ranks": [0, 0, 0, 0], "points": [], "yaku": {}, "opp_points": []}


def accumulate(records, bots: list[str], ref: str = REF) -> dict[str, dict]:
    """Stream records into per-bot accumulators (the reference only counts in
    all-reference games). Pass the result's entries to :func:`finish`."""
    accs = {b: _new_acc() for b in bots}
    for rec in records:
        seats = rec["seats"]
        if all(s == ref for s in seats):
            mine = [(ref, p) for p in range(4)]
        else:
            mine = [(s, p) for p, s in enumerate(seats) if s != ref]
        for b, p in mine:
            acc = accs.get(b)
            if acc is None:
                continue
            acc["games"] += 1
            acc["ranks"][rec["ranking"].index(p)] += 1
            acc["points"].append(rec["points"][p])
            if b != ref:
                acc["opp_points"].append(sum(rec["points"]) - rec["points"][p])
            for k, v in rec["stats"][p].items():
                if k == "yaku":
                    for y, n in v.items():
                        acc["yaku"][y] = acc["yaku"].get(y, 0) + n
                else:
                    acc[k] = acc.get(k, 0) + v
    return accs


def profile(records: list[dict], bot: str, ref: str = REF) -> dict:
    """Profile one bot from in-memory records."""
    return finish(accumulate(records, [bot], ref)[bot])


def finish(acc: dict) -> dict:
    n, r = max(acc["games"], 1), max(acc.get("rounds", 0), 1)
    w, d = acc.get("wins", 0), acc.get("deal_ins", 0)
    g = acc.get
    pts = acc["points"]
    mean = sum(pts) / n
    sd = math.sqrt(sum((x - mean) ** 2 for x in pts) / n) if pts else 0.0
    ar = sum((i + 1) * k for i, k in enumerate(acc["ranks"])) / n
    rank_sd = math.sqrt(sum(k * (i + 1 - ar) ** 2 for i, k in enumerate(acc["ranks"])) / n)
    z = 1.96  # 95% margins: games for placement/points, hands for rates
    ci = {
        "avg_rank": z * rank_sd / math.sqrt(n),
        "avg_points": z * sd / math.sqrt(n),
        "win": z * math.sqrt(w / r * (1 - w / r) / r),
        "deal_in": z * math.sqrt(d / r * (1 - d / r) / r),
    }
    m = {
        "ci": ci,
        "games": acc["games"],
        "rounds": g("rounds", 0),
        "avg_rank": sum((i + 1) * k for i, k in enumerate(acc["ranks"])) / n,
        "ranks": [k / n for k in acc["ranks"]],
        "avg_points": mean,
        "points_sd": sd,
        "busted": _pct(g("busted", 0), n),
        "win": _pct(w, r),
        "tsumo_share": _pct(g("tsumo", 0), w),
        "deal_in": _pct(d, r),
        "riichi": _pct(g("riichi", 0), r),
        "call": _pct(g("called_rounds", 0), r),
        "riichi_win": _pct(g("riichi_wins", 0), w),
        "open_win": _pct(g("open_wins", 0), w),
        "dama_win": _pct(g("dama_wins", 0), w),
        "riichi_success": _pct(g("riichi_wins", 0), g("riichi", 0)),
        "riichi_deal_in": _pct(g("riichi_deal_ins", 0), d),
        "dealer_win": _pct(g("dealer_wins", 0), g("dealer_rounds", 0)),
        "draw_tenpai": _pct(g("tenpai_draws", 0), g("draws", 0)),
        "win_value": _pct(g("win_points", 0), w),
        "deal_in_cost": _pct(g("deal_in_points", 0), d),
        "net_round": (g("win_points", 0) - g("deal_in_points", 0) - g("tsumo_paid", 0)) / r,
        "avg_han": _pct(g("win_han", 0), w),
        "mangan": _pct(g("mangan_wins", 0), w),
        "yakuman": g("yakuman_wins", 0),
        "win_turn": _pct(g("win_turns", 0), w),
        "yaku": {y: c / w for y, c in sorted(acc["yaku"].items(), key=lambda x: -x[1])}
                if w else {},
        "points_hist": pts,
        "opp_points": (sum(acc["opp_points"]) / 3 / len(acc["opp_points"])
                       if acc["opp_points"] else None),
    }  # fmt: skip
    return m


# (key, label, kind) kind: pct | num | pts ; "good" says which direction is better
ROWS = [
    ("avg_rank", "Average placement", "num2", -1),
    ("avg_points", "Points per game (uma incl.)", "num1", 1),
    ("busted", "Busted (below 0)", "pct", -1),
    ("win", "Win rate (per hand)", "pct", 1),
    ("deal_in", "Deal-in rate", "pct", -1),
    ("riichi", "Riichi rate", "pct", 0),
    ("call", "Call rate (hands with a call)", "pct", 0),
    ("tsumo_share", "Wins by tsumo", "pct", 0),
    ("riichi_win", "Wins with riichi", "pct", 0),
    ("open_win", "Wins with an open hand", "pct", 0),
    ("dama_win", "Wins closed without riichi", "pct", 0),
    ("riichi_success", "Riichi hands won", "pct", 1),
    ("riichi_deal_in", "Deal-ins while in riichi", "pct", 0),
    ("dealer_win", "Win rate as dealer", "pct", 1),
    ("draw_tenpai", "Tenpai at exhaustive draw", "pct", 1),
    ("win_value", "Points per win", "int", 1),
    ("deal_in_cost", "Points per deal-in", "int", -1),
    ("net_round", "Net hand points per hand", "int", 1),
    ("avg_han", "Average han", "num1", 1),
    ("mangan", "Wins worth mangan or more", "pct", 1),
    ("win_turn", "Average win turn (own discards)", "num1", -1),
    ("yakuman", "Yakuman", "int", 1),
]


def fmt(v, kind: str) -> str:
    if v is None:
        return "-"
    if kind == "pct":
        return f"{100 * v:.1f}%"
    if kind == "int":
        return f"{v:,.0f}"
    if kind == "num1":
        return f"{v:.1f}"
    return f"{v:.2f}"


def fmt_delta(a, b, kind: str) -> str:
    if a is None or b is None:
        return ""
    d = a - b
    if kind == "pct":
        return f"{100 * d:+.1f} pt"
    if kind == "int":
        return f"{d:+,.0f}"
    if kind == "num1":
        return f"{d:+.1f}"
    return f"{d:+.2f}"


# --- PDF -----------------------------------------------------------------------------

INK, MUTED, GRID, PAPER = "#1d1d1b", "#6b6b66", "#dcdad3", "#ffffff"
BOT, REFC = "#1f6f5c", "#a19f97"  # jade bot, warm gray reference
GOOD, BAD = "#1f6f5c", "#b3261e"


def _style(plt):
    plt.rcParams.update({
        "font.family": "DejaVu Sans", "font.size": 8, "axes.edgecolor": GRID,
        "axes.labelcolor": MUTED, "xtick.color": MUTED, "ytick.color": MUTED,
        "axes.spines.top": False, "axes.spines.right": False, "axes.titlesize": 9,
        "axes.titleweight": "bold", "axes.titlelocation": "left", "axes.titlecolor": INK,
        "axes.grid": True, "grid.color": GRID, "grid.linewidth": 0.5, "axes.axisbelow": True,
        "legend.frameon": False, "legend.fontsize": 7,
    })  # fmt: skip


def _bars_placement(ax, m, ref, name):
    xs = range(4)
    w = 0.38
    ax.bar([x - w / 2 - 0.01 for x in xs], [100 * v for v in m["ranks"]], w, color=BOT,
           label=name)  # fmt: skip
    ax.bar([x + w / 2 + 0.01 for x in xs], [100 * v for v in ref["ranks"]], w, color=REFC,
           label=REF)  # fmt: skip
    ax.axhline(25, color=MUTED, lw=0.6, ls=":")
    ax.set_xticks(list(xs), ["1st", "2nd", "3rd", "4th"])
    ax.set_ylabel("% of games")
    ax.set_title("Placements", pad=18)
    ax.grid(axis="x", visible=False)
    ax.set_ylim(0, max(30, 100 * max(m["ranks"] + ref["ranks"]) * 1.1))
    ax.legend(loc="lower left", bbox_to_anchor=(0, 1.04), ncol=2, borderaxespad=0)


DUMBBELL = [("win", "Win"), ("deal_in", "Deal-in"), ("riichi", "Riichi"), ("call", "Call"),
            ("draw_tenpai", "Tenpai at draw"), ("dealer_win", "Dealer win"),
            ("riichi_success", "Riichi won"), ("mangan", "Mangan+ wins"),
            ("busted", "Busted")]  # fmt: skip


def _dumbbell(ax, m, ref, name):
    keys = DUMBBELL[::-1]
    for i, (k, _lbl) in enumerate(keys):
        a, b = 100 * m[k], 100 * ref[k]
        ax.plot([a, b], [i, i], color=GRID, lw=2, zorder=1)
        ax.scatter([b], [i], s=36, color=REFC, zorder=2, edgecolor=PAPER, linewidth=1)
        ax.scatter([a], [i], s=36, color=BOT, zorder=3, edgecolor=PAPER, linewidth=1)
        ax.annotate(f"{a:.0f}%", (a, i), xytext=(0, 5), textcoords="offset points",
                    ha="center", fontsize=6.5, color=INK)  # fmt: skip
    ax.set_yticks(range(len(keys)), [lbl for _k, lbl in keys])
    hi = max(max(100 * m[k], 100 * ref[k]) for k, _ in keys)
    ax.set_xlim(0, min(100, hi * 1.15 + 3))
    ax.set_xlabel("% (hands, wins or games)")
    ax.set_title("Rates vs baseline")
    ax.grid(axis="y", visible=False)
    ax.scatter([], [], color=BOT, label=name)
    ax.scatter([], [], color=REFC, label=REF)
    ax.legend(loc="lower right")


def _hist_points(ax, m, ref, name):
    vals = m["points_hist"] + ref["points_hist"]
    lo, hi = min(vals, default=-50), max(vals, default=50)
    step = max(5, (hi - lo) / 24)
    bins = [lo + i * step for i in range(int((hi - lo) / step) + 2)]
    ax.hist(ref["points_hist"], bins=bins, color=REFC, alpha=0.55, label=REF, density=True,
            edgecolor=PAPER, linewidth=0.6)  # fmt: skip
    ax.hist(m["points_hist"], bins=bins, histtype="step", color=BOT, lw=2, label=name,
            density=True)  # fmt: skip
    ax.axvline(m["avg_points"], color=BOT, lw=1, ls="--")
    ax.axvline(ref["avg_points"], color=MUTED, lw=1, ls="--")
    ax.set_xlabel("final points incl. uma (thousands)")
    ax.set_yticks([])
    ax.set_title("Points per game")
    ax.grid(axis="y", visible=False)
    ax.legend(loc="upper right")


def _yaku(ax, m, ref):
    top = list(m["yaku"].items())[:8]
    if not top:
        ax.text(0.5, 0.5, "No wins, no yaku.", ha="center", va="center", color=MUTED,
                transform=ax.transAxes)  # fmt: skip
        ax.axis("off")
        ax.set_title("Favourite yaku")
        return
    top = top[::-1]
    ys = range(len(top))
    ax.barh(list(ys), [100 * v for _y, v in top], 0.6, color=BOT)
    ax.scatter([100 * ref["yaku"].get(y, 0) for y, _v in top], list(ys), marker="|", s=120,
               color=INK, linewidths=1.5, label=f"{REF} rate", zorder=3)  # fmt: skip
    ax.set_yticks(list(ys), [y for y, _v in top])
    ax.set_xlabel("% of wins containing it")
    ax.set_title("Favourite yaku")
    ax.grid(axis="y", visible=False)
    ax.legend(loc="lower right")


def _table(fig, top, m, ref, name):
    """Hand-laid stats table (matplotlib's table clips long ones)."""
    xs = (0.06, 0.62, 0.77, 0.94)
    step = 0.0127
    for x, h in zip(xs, ["", name, REF, "difference"], strict=True):
        fig.text(x, top, h, fontsize=7.5, weight="bold", color=INK,
                 ha="left" if x == xs[0] else "right")  # fmt: skip
    y = top - 0.004
    fig.add_artist(_hline(y))
    for key, label, kind, good in ROWS:
        a, b = m[key], ref[key]
        d = 0 if a is None or b is None else (a - b) * good
        tol = 0.005 if kind == "pct" else 1e-9
        c = GOOD if d > tol else BAD if d < -tol else MUTED
        y -= step
        vals = [label, fmt(a, kind), fmt(b, kind), fmt_delta(a, b, kind)]
        for x, v, col in zip(xs, vals, [INK, INK, MUTED, c], strict=True):
            fig.text(x, y + 0.003, v, fontsize=7.3, color=col,
                     ha="left" if x == xs[0] else "right")  # fmt: skip
        fig.add_artist(_hline(y - 0.0012, GRID))


def _hline(y, color=INK):
    from matplotlib.lines import Line2D

    return Line2D([0.06, 0.94], [y, y], lw=0.4, color=color)


def _bot_page(plt, name, m, ref, elo):
    fig = plt.figure(figsize=(8.27, 11.69))
    spec = BOTS.get(name)
    tier = f"Tier {spec.tier}" if spec else "Checkpoint"
    fig.text(0.06, 0.955, name, fontsize=22, weight="bold", color=INK)
    fig.text(0.06, 0.935, spec.desc if spec else "", fontsize=9.5, color=MUTED)
    sub = f"{tier}   |   {m['games']} games, {m['rounds']} hands, seated with three {REF} players"
    if elo:
        sub += f"   |   Elo World {elo['elo']} ({elo['lo']}-{elo['hi']}), rank {elo['rank']}"
    fig.text(0.06, 0.918, sub, fontsize=8, color=MUTED)

    blurb = BLURBS.get(name)
    if blurb:
        labels = ("The idea", "Why it could work", "Why it could fail")
        for i, (lbl, txt) in enumerate(zip(labels, blurb, strict=True)):
            y = 0.89 - i * 0.016
            fig.text(0.06, y, lbl, fontsize=8, weight="bold", color=INK)
            fig.text(0.22, y, txt, fontsize=8, color=INK)

    heads = [
        ("Average placement", "avg_rank", "num2", -1),
        ("Points per game", "avg_points", "num1", 1),
        ("Win rate", "win", "pct", 1),
        ("Deal-in rate", "deal_in", "pct", -1),
    ]
    for i, (lbl, key, kind, good) in enumerate(heads):
        x = 0.06 + i * 0.225
        fig.text(x, 0.815, fmt(m[key], kind), fontsize=20, color=INK)
        d = (m[key] - ref[key]) * good
        c = GOOD if d > 1e-9 else BAD if d < -1e-9 else MUTED
        fig.text(x, 0.798, f"{lbl}  (±{fmt(m['ci'][key], kind)})", fontsize=8, color=MUTED)
        fig.text(x, 0.785, f"{fmt_delta(m[key], ref[key], kind)} vs {REF}", fontsize=7.5,
                 color=c)  # fmt: skip

    _bars_placement(fig.add_axes((0.08, 0.56, 0.38, 0.165)), m, ref, name)
    _hist_points(fig.add_axes((0.56, 0.56, 0.38, 0.165)), m, ref, name)
    _dumbbell(fig.add_axes((0.18, 0.36, 0.28, 0.145)), m, ref, name)
    _yaku(fig.add_axes((0.66, 0.36, 0.28, 0.145)), m, ref)
    _table(fig, 0.305, m, ref, name)
    if m["opp_points"] is not None:
        fig.text(0.06, 0.012,
                 f"The three {REF} players at its table averaged {m['opp_points']:+.1f} "
                 f"points per game.", fontsize=7, color=MUTED)  # fmt: skip
    return fig


def _overview_table(plt, names, profs, ref, elos, page, pages):
    fig = plt.figure(figsize=(8.27, 11.69))
    title = "Bot profiles" if page == 0 else "Bot profiles (continued)"
    fig.text(0.06, 0.955, title, fontsize=20, weight="bold", color=INK)
    if page == 0:
        fig.text(0.06, 0.935, f"Every bot seated with three {REF} players. "
                 f"{REF}: {BOTS[REF].desc}." if REF in BOTS else "", fontsize=8,
                 color=MUTED)  # fmt: skip
    cols = ["bot", "tier", "Elo", "place", "pts/game", "win", "deal-in", "riichi", "call",
            "pts/win", "1st", "4th"]  # fmt: skip
    xs = [0.06, 0.31, 0.37, 0.44, 0.52, 0.59, 0.67, 0.74, 0.81, 0.88, 0.94, 1.0]
    xs = [0.06] + [0.24 + (x - 0.31) * (0.94 - 0.24) / (1.0 - 0.31) for x in xs[1:]]
    top, step = 0.915, min(0.0145, 0.885 / max(len(names), 1))
    for x, c in zip(xs, cols, strict=True):
        fig.text(x, top, c, fontsize=7, weight="bold", color=INK,
                 ha="left" if c == "bot" else "right")  # fmt: skip
    fig.add_artist(_hline(top - 0.004))
    y = top - 0.004
    for b in names:
        m = profs[b]
        spec = BOTS.get(b)
        e = elos.get(b)
        row = [b, str(spec.tier) if spec else "-", str(e["elo"]) if e else "-",
               f"{m['avg_rank']:.2f}", f"{m['avg_points']:+.1f}", fmt(m["win"], "pct"),
               fmt(m["deal_in"], "pct"), fmt(m["riichi"], "pct"), fmt(m["call"], "pct"),
               fmt(m["win_value"], "int"), fmt(m["ranks"][0], "pct"),
               fmt(m["ranks"][3], "pct")]  # fmt: skip
        y -= step
        hi = b == ref
        for x, v in zip(xs, row, strict=True):
            fig.text(x, y + 0.0035, v, fontsize=6.6, color=BOT if hi else INK,
                     weight="bold" if hi else "normal",
                     ha="left" if x == xs[0] else "right")  # fmt: skip
        fig.add_artist(_hline(y + 0.0005, GRID))
    fig.text(0.94, 0.015, f"{page + 1}/{pages}", fontsize=7, color=MUTED, ha="right")
    return fig


def _scatter(plt, names, profs, ref):
    fig = plt.figure(figsize=(8.27, 11.69))
    fig.text(0.06, 0.955, "Win rate against deal-in rate", fontsize=20, weight="bold",
             color=INK)  # fmt: skip
    fig.text(
        0.06,
        0.935,
        "Up and left is better. Dot size is points per win; color is "
        "points per game against the baseline table.",
        fontsize=8.5,
        color=MUTED,
    )
    ax = fig.add_axes((0.1, 0.42, 0.84, 0.48))
    xs = [100 * profs[b]["deal_in"] for b in names]
    ys = [100 * profs[b]["win"] for b in names]
    pts = [profs[b]["avg_points"] for b in names]
    size = [12 + profs[b]["win_value"] / 120 for b in names]
    lim = max(abs(p) for p in pts) or 1
    sc = ax.scatter(xs, ys, s=size, c=pts, cmap="BrBG", vmin=-lim, vmax=lim,
                    edgecolor=INK, linewidth=0.3)  # fmt: skip
    for b, x, y in zip(names, xs, ys, strict=True):
        ax.annotate(b, (x, y), xytext=(3, 2), textcoords="offset points", fontsize=5.5,
                    color=INK if b != ref else BOT,
                    weight="bold" if b == ref else "normal")  # fmt: skip
    r = profs[ref]
    ax.axvline(100 * r["deal_in"], color=MUTED, lw=0.7, ls=":")
    ax.axhline(100 * r["win"], color=MUTED, lw=0.7, ls=":")
    ax.set_xlabel("deal-in rate (% of hands)")
    ax.set_ylabel("win rate (% of hands)")
    cb = fig.colorbar(sc, ax=ax, fraction=0.03, pad=0.01)
    cb.set_label("points per game")
    cb.outline.set_visible(False)

    ax2 = fig.add_axes((0.24, 0.04, 0.7, 0.32))
    order = sorted(names, key=lambda b: profs[b]["avg_points"])
    vals = [profs[b]["avg_points"] - r["avg_points"] for b in order]
    ax2.barh(range(len(order)), vals, 0.7,
             color=[GOOD if v > 0 else BAD for v in vals])  # fmt: skip
    ax2.set_yticks(range(len(order)), order, fontsize=4.6)
    ax2.axvline(0, color=INK, lw=0.6)
    ax2.set_xlabel(f"points per game minus {REF}'s own")
    ax2.set_title(f"Who does better than {REF} in its seat")
    ax2.grid(axis="y", visible=False)
    ax2.set_ylim(-0.7, len(order) - 0.3)
    return fig


def write_pdf(path: str, profs: dict, ref: str, elos: dict) -> None:
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from matplotlib.backends.backend_pdf import PdfPages

    _style(plt)
    names = sorted(profs, key=lambda b: (profs[b]["avg_rank"], b))
    per = 64
    chunks = [names[i : i + per] for i in range(0, len(names), per)]
    with PdfPages(path) as pdf:
        for i, chunk in enumerate(chunks):
            fig = _overview_table(plt, chunk, profs, ref, elos, i, len(chunks))
            pdf.savefig(fig)
            plt.close(fig)
        fig = _scatter(plt, names, profs, ref)
        pdf.savefig(fig)
        plt.close(fig)
        for b in names:
            if b == ref:
                continue
            fig = _bot_page(plt, b, profs[b], profs[ref], elos.get(b))
            pdf.savefig(fig)
            plt.close(fig)
        info = pdf.infodict()
        info["Title"] = "Mahjong bot profiles"


def load_elos(path: str | None) -> dict:
    if not path:
        return {}
    with open(path) as f:
        board = json.load(f)["leaderboard"]
    return {r["bot"]: {"elo": r["elo"], "lo": r["lo"], "hi": r["hi"], "rank": i + 1}
            for i, r in enumerate(board)}  # fmt: skip


def main(argv=None) -> int:
    global REF
    ap = argparse.ArgumentParser(
        prog="mahjong-profile", description=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter)  # fmt: skip
    ap.add_argument("--bots", default="all", help="comma list, 'all', 'tierN' or ckpt:PATH")
    ap.add_argument("--ref", default=REF, help="reference bot filling the other seats")
    ap.add_argument("--seeds", type=int, default=32, help="seeds per bot (x4 seats)")
    ap.add_argument("--first-seed", type=int, default=0)
    ap.add_argument("--hanchan", action="store_true", help="full games (default East-only)")
    ap.add_argument("--workers", type=int, default=None)
    ap.add_argument("--elo", help="Elo World summary.json to show ratings")
    ap.add_argument("-o", "--out", default="profiles")
    args = ap.parse_args(argv)
    REF = args.ref

    bots = resolve(args.bots)
    if REF not in bots:
        bots.append(REF)
    rules = RuleConfig(game_length="hanchan" if args.hanchan else "tonpuusen")
    seeds = list(range(args.first_seed, args.first_seed + args.seeds))
    jobs = profile_jobs(bots, seeds, REF)
    os.makedirs(args.out, exist_ok=True)
    t0 = time.time()

    tty = sys.stderr.isatty()

    def progress(done, total):
        if not tty and done % 1000 and done != total:
            return
        el = time.time() - t0
        eta = el / done * (total - done) if done else 0
        print(f"\r{done}/{total} games  {el:.0f}s  eta {eta:.0f}s ", end="" if tty else "\n",
              file=sys.stderr, flush=True)  # fmt: skip

    cache = os.path.join(args.out, "games.jsonl")
    run(jobs, rules, workers=args.workers, cache=cache, progress=progress, keep=False)
    print(file=sys.stderr)
    rk = rules_key(rules)
    keys = {job_key(j, rk) for j in jobs}
    accs = accumulate(iter_records(cache, keys), bots, REF)
    profs = {b: finish(a) for b, a in accs.items()}
    with open(os.path.join(args.out, "profiles.json"), "w") as f:
        json.dump({b: {k: v for k, v in m.items() if k != "points_hist"}
                   for b, m in profs.items()}, f, indent=1)  # fmt: skip
    pdf = os.path.join(args.out, "profiles.pdf")
    write_pdf(pdf, profs, REF, load_elos(args.elo))
    print(f"{len(keys)} games in {time.time() - t0:.0f}s -> {pdf}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
