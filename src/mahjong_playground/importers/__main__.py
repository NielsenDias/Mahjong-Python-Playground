"""``python -m mahjong_playground.importers record.json game.xml ... [-o DIR]``

Converts Tenhou mjlog XML (complete walls from the shuffle seed, #129), Mahjong Soul files
saved by the Playground's userscript (complete walls), and tenhou.net/6 JSON records
(Tenhou, Mahjong Soul via tensoul, Riichi City via CityLogs) into playground logs, which
open in the GUI's replay viewer (it also opens tenhou.net/6 files directly) and work with ``stats``.
"""

import argparse
import json
import sys
from pathlib import Path

from .majsoul import import_majsoul
from .mjlog import import_mjlog
from .tenhou6 import ImportError_, import_tenhou6


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Import Tenhou mjlog / tenhou.net/6 game records")
    ap.add_argument(
        "records", nargs="+", type=Path, help="tenhou.net/6 or Mahjong Soul .json, or mjlog .xml"
    )
    ap.add_argument("-o", "--out", type=Path, default=Path("."), help="output directory")
    ap.add_argument("--strict", action="store_true", help="fail on score differences too")
    args = ap.parse_args(argv)
    args.out.mkdir(parents=True, exist_ok=True)
    failed = 0
    for path in args.records:
        try:
            text = path.read_text(encoding="utf-8")
            if text.lstrip().startswith("<"):
                res = import_mjlog(text, ref=path.stem)
            else:
                rec = json.loads(text)
                if isinstance(rec, dict) and rec.get("format") == "majsoul-raw":
                    res = import_majsoul(rec)
                else:
                    res = import_tenhou6(rec)
        except (ImportError_, json.JSONDecodeError, OSError) as e:
            print(f"{path}: FAILED: {e}", file=sys.stderr)
            failed += 1
            continue
        for w in res.warnings:
            print(f"{path}: warning: {w}", file=sys.stderr)
        if args.strict and res.warnings:
            failed += 1
            continue
        out = args.out / f"{path.stem}.playground.json"
        res.log.save(str(out))
        game = res.log.replay()
        print(f"{path} -> {out}: {len(game.history)} rounds, final scores {game.scores}")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
