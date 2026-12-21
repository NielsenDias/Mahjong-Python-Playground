"""Leaderboard + head-to-head matrix: plain text and a standalone HTML page."""

import html
import json

import numpy as np

from .games import STAT_KEYS, as_games
from .rating import matrix, ratings
from .registry import BOTS


def summarize(records, bots: list[str], bootstrap: int = 100) -> dict:
    """Everything a report needs, JSON-friendly. Bots are sorted by rating.
    ``records``: a list of game records or a :class:`~.games.Games` table."""
    games = as_games(records)
    rt = ratings(games, bots, bootstrap=bootstrap)
    n = len(bots)
    idx = games.index(bots)
    seen = idx >= 0
    who = idx[seen]
    count = np.bincount(who, minlength=n)
    ranks = np.bincount(who * 4 + games.place[seen], minlength=4 * n).reshape(n, 4)
    points = np.bincount(who, weights=games.points[seen], minlength=n)
    st = games.stats[seen].astype(np.int64)
    sums = {k: np.bincount(who, weights=st[:, i], minlength=n) for i, k in enumerate(STAT_KEYS)}
    agg = {b: {"games": int(count[i]), "ranks": [int(x) for x in ranks[i]],
               "points": float(points[i]), **{k: int(v[i]) for k, v in sums.items()}}
           for i, b in enumerate(bots)}  # fmt: skip
    order = sorted(bots, key=lambda b: -rt[b]["elo"])
    rows = []
    for b in order:
        a, r = agg[b], rt[b]
        n, rounds = max(a["games"], 1), max(a["rounds"], 1)
        spec = BOTS.get(b)
        rows.append({
            "bot": b,
            "tier": spec.tier if spec else None,
            "desc": spec.desc if spec else "",
            "elo": round(r["elo"]), "lo": round(r["lo"]), "hi": round(r["hi"]),
            "games": a["games"],
            "avg_rank": round(sum((i + 1) * k for i, k in enumerate(a["ranks"])) / n, 3),
            "ranks": [round(k / n, 3) for k in a["ranks"]],
            "avg_points": round(a["points"] / n, 2),
            "win_rate": round(a["wins"] / rounds, 4),
            "tsumo_rate": round(a["tsumo"] / rounds, 4),
            "deal_in_rate": round(a["deal_ins"] / rounds, 4),
            "riichi_rate": round(a["riichi"] / rounds, 4),
            "call_rate": round(a["called_rounds"] / rounds, 4),
            "avg_win": round(a["win_points"] / a["wins"]) if a["wins"] else 0,
        })  # fmt: skip
    return {"leaderboard": rows, "matrix": matrix(games, order), "games": len(games)}


def text_table(summary: dict) -> str:
    head = f"{'#':>3} {'bot':<22} {'elo':>5} {'95% ci':>11} {'rank':>5} {'win%':>5} " \
           f"{'deal%':>5} {'games':>6}"  # fmt: skip
    lines = [head, "-" * len(head)]
    for i, r in enumerate(summary["leaderboard"], 1):
        lines.append(
            f"{i:>3} {r['bot']:<22} {r['elo']:>5} {r['lo']:>5}-{r['hi']:<5} "
            f"{r['avg_rank']:>5.2f} {100 * r['win_rate']:>5.1f} "
            f"{100 * r['deal_in_rate']:>5.1f} {r['games']:>6}"
        )
    return "\n".join(lines)


def _cell_color(share: float | None) -> str:
    if share is None:
        return "#e8e6df"
    # crimson (loses) -> paper (even) -> jade (wins), like the tile inks
    t = max(-1.0, min(1.0, (share - 0.5) * 2.5))
    lo, mid, hi = (178, 34, 52), (246, 244, 238), (0, 122, 94)
    end = hi if t > 0 else lo
    a = abs(t)
    rgb = [round(m + (e - m) * a) for m, e in zip(mid, end, strict=True)]
    return "#" + "".join(f"{c:02x}" for c in rgb)


_CSS = """
:root { --ink: #1d2a26; --jade: #007a5e; --crimson: #b22234; --paper: #fbfaf6; }
* { box-sizing: border-box; }
body { margin: 0; background: var(--paper); color: var(--ink);
  font: 15px/1.5 "Iowan Old Style", "Palatino Linotype", Palatino, Georgia, serif; }
main { max-width: 1200px; margin: 0 auto; padding: 40px 24px 80px; }
h1 { font-size: 40px; line-height: 1.1; margin: 0 0 6px; letter-spacing: -0.01em; }
h2 { font-size: 22px; margin: 48px 0 12px; }
p.lede { margin: 0 0 24px; max-width: 64ch; color: #4a5a54; }
table.board { border-collapse: collapse; width: 100%; font-variant-numeric: tabular-nums; }
.board th, .board td { padding: 6px 10px; text-align: right; border-bottom: 1px solid #dedad0; }
.board th { font-weight: 600; font-size: 13px; color: #4a5a54; }
.board td.name, .board th.name { text-align: left; }
.board td.name small { display: block; color: #6b7a74; font-size: 12px; }
.board tr:hover td { background: #f0eee6; }
.ci { color: #8a958f; font-size: 12px; }
.bar { display: inline-block; height: 8px; background: var(--jade); vertical-align: middle;
  border-radius: 1px; }
.wrap { overflow: auto; }
table.grid { border-collapse: separate; border-spacing: 1px; font-size: 11px; }
.grid td { width: var(--c); height: var(--c); min-width: var(--c); padding: 0; }
.grid td.self { background: #d3d0c6; }
.grid th.row { text-align: right; padding-right: 6px; white-space: nowrap; font-weight: 400; }
.grid th.col { height: 120px; vertical-align: bottom; padding: 0; font-weight: 400; }
.grid th.col div { transform: rotate(-60deg); transform-origin: left bottom; width: var(--c);
  white-space: nowrap; margin-left: calc(var(--c) * 0.6); }
.grid td:hover { outline: 2px solid var(--ink); }
.legend { display: flex; gap: 8px; align-items: center; font-size: 13px; color: #4a5a54;
  margin: 8px 0 16px; }
.legend span.sw { width: 80px; height: 10px; border-radius: 1px;
  background: linear-gradient(90deg, #b22234, #f6f4ee, #007a5e); }
"""


def html_report(summary: dict, title: str = "Mahjong Elo World") -> str:
    lb = summary["leaderboard"]
    mx = summary["matrix"]
    bots = mx["bots"]
    e = html.escape
    top = max((r["elo"] for r in lb), default=1)
    bottom = min((r["elo"] for r in lb), default=0)
    span = max(top - bottom, 1)
    rows = []
    for i, r in enumerate(lb, 1):
        w = 4 + 120 * (r["elo"] - bottom) / span
        rows.append(
            f"<tr><td>{i}</td><td class=name>{e(r['bot'])}<small>{e(r['desc'])}</small></td>"
            f"<td>{r['elo']} <span class=ci>{r['lo']}&ndash;{r['hi']}</span></td>"
            f"<td><span class=bar style='width:{w:.0f}px'></span></td>"
            f"<td>{r['avg_rank']:.2f}</td><td>{r['avg_points']:+.1f}</td>"
            f"<td>{100 * r['win_rate']:.1f}%</td><td>{100 * r['deal_in_rate']:.1f}%</td>"
            f"<td>{100 * r['riichi_rate']:.1f}%</td><td>{100 * r['call_rate']:.1f}%</td>"
            f"<td>{r['avg_win']}</td><td>{r['games']}</td></tr>"
        )
    cell = 22 if len(bots) <= 24 else (16 if len(bots) <= 48 else 12)
    grid = ["<tr><th></th>" + "".join(f"<th class=col><div>{e(b)}</div></th>" for b in bots)
            + "</tr>"]  # fmt: skip
    for i, a in enumerate(bots):
        tds = []
        for j, b in enumerate(bots):
            if i == j:
                tds.append("<td class=self></td>")
                continue
            s, n, pts = mx["share"][i][j], mx["games"][i][j], mx["points"][i][j]
            tip = (f"{a} vs {b}: no games" if s is None else
                   f"{a} vs {b}: placed higher {100 * s:.0f}% of {n}, "
                   f"{pts:+.1f} pts/comparison")  # fmt: skip
            tds.append(f"<td style='background:{_cell_color(s)}' title='{e(tip)}'></td>")
        grid.append(f"<tr><th class=row>{e(a)}</th>{''.join(tds)}</tr>")
    data = json.dumps(summary).replace("</", "<\\/")
    return f"""<!doctype html>
<html lang=en><head><meta charset=utf-8>
<meta name=viewport content="width=device-width, initial-scale=1">
<title>{e(title)}</title><style>{_CSS}</style></head>
<body><main>
<h1>{e(title)}</h1>
<p class=lede>{summary["games"]} duplicate hanchan. Ratings are Bradley&ndash;Terry fits of
who placed above whom, on the Elo scale (400 points = 10:1 odds), with 95% bootstrap
intervals.</p>
<h2>Leaderboard</h2>
<table class=board>
<tr><th>#</th><th class=name>Bot</th><th>Elo</th><th></th><th>Avg rank</th><th>Points</th>
<th>Win</th><th>Deal-in</th><th>Riichi</th><th>Call</th><th>Avg win</th><th>Games</th></tr>
{"".join(rows)}
</table>
<h2>Head to head</h2>
<div class=legend>Row placed below column <span class=sw></span> Row placed above column</div>
<div class=wrap><table class=grid style="--c:{cell}px">{"".join(grid)}</table></div>
<script type="application/json" id=data>{data}</script>
</main></body></html>
"""
