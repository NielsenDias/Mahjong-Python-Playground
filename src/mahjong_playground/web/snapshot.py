"""Write the website's Elo World results snapshot (#129).

    python -m mahjong_playground.web.snapshot eloworld/full site/data/eloworld.json \
        --exclude net:runs/you/you.npz

Copies the whole-field leaderboard and grid of a tournament folder into a small JSON file
(``site/data/eloworld.json`` is committed; the website's Results tab reads it).
"""

import argparse

from .results import write_snapshot


def main(argv=None) -> None:
    ap = argparse.ArgumentParser(description="Write the website's Elo World snapshot")
    ap.add_argument("src", help="tournament folder (summary.json or games.jsonl)")
    ap.add_argument("out", help="output JSON, e.g. site/data/eloworld.json")
    ap.add_argument("--exclude", action="append", default=[], metavar="BOT",
                    help="leave a bot out (repeatable), e.g. a private network")  # fmt: skip
    args = ap.parse_args(argv)
    snap = write_snapshot(args.src, args.out, args.exclude)
    print(f"{args.out}: {len(snap['leaderboard'])} bots, {snap['games']} games ({snap['created']})")


if __name__ == "__main__":
    main()
