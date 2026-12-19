# Mahjong Python Playground

A **fast 4-player Riichi mahjong engine** written for self-play and adversarial
training of neural networks, and also playable by humans through a GUI.

Speed is the main design constraint. Every engine change is benchmarked
(`bench/`). The Python engine is the reference implementation, and a C++ core with
Python bindings is planned once the rules are complete (milestone M6).

> **Status:** early prototype. Dealing, drawing and discarding work, and riichi/tsumo
> are detected. Calls, wins, scoring and round flow are still to come. See the
> [milestones](https://github.com/NielsenDias/Mahjong-Python-Playground/milestones).

## Quickstart

```bash
python -m venv .venv && . .venv/bin/activate   # or: uv venv && uv pip install -e '.[dev]'
pip install -e '.[dev]'

pytest                         # fast test suite
pytest -m slow                 # long-running fuzz tests (bounded)
ruff check . && ruff format --check .

python bench/bench_random_play.py --rounds 2000 --seed 0     # throughput benchmark
pytest bench/ --benchmark-only                               # micro-benchmarks
```

```python
from mahjong_playground import GameBoard

board = GameBoard(seed=42)  # same seed + same actions => same game
ok, turn, actions = board.setup_board()
ok, turn, actions = board.update("discard")  # tsumogiri (discard the drawn tile)
ok, turn, actions = board.update("discard", [3])  # discard closed[3], keep the drawn tile
```

## Ruleset

The target is standard modern Riichi (Tenhou / M-League style), with house rules
configurable through a rules config (#28):

- 4 players, 136 tiles, 14-tile dead wall
- Hanchan (East + South) by default, tonpuusen optional
- 25,000 starting points, 30,000 return, uma configurable
- Red fives, open tanyao (kuitan), and multiple ron vs. atamahane: configurable
- Abortive draws: configurable

## Tile encoding

Each tile has an **id** `0..135` (4 copies of each of the 34 **types**). The type is
`id // 4`.

| ids     | types | tiles                         | string |
|---------|-------|-------------------------------|--------|
| 0-35    | 0-8   | Man 1-9                       | `1m`-`9m` |
| 36-71   | 9-17  | Pin 1-9                       | `1p`-`9p` |
| 72-107  | 18-26 | Sou 1-9                       | `1s`-`9s` |
| 108-123 | 27-30 | East, South, West, North      | `1z`-`4z` |
| 124-135 | 31-33 | White, Green, Red dragons     | `5z`-`7z` |

`mahjong_playground.tiles.parse_tiles("123m456p789s11z")` and `tiles_to_string(...)`
convert between ids and strings. The encoding is the same as in the
[`mahjong`](https://pypi.org/project/mahjong/) library, which we use for scoring and
as a reference oracle in tests.

## Project layout

```
src/mahjong_playground/   engine package
tests/                    pytest suite (fixed sizes; long fuzz runs use the `slow` marker)
bench/                    throughput and micro-benchmarks
examples/                 usage examples for the `mahjong` library
```

## Roadmap

| Milestone | Focus |
|---|---|
| M0 Foundation & Cleanup | packaging, tests, CI, benchmarks, prototype fixes |
| M1 Fast Core Engine | state layout, phase state machine, action masks, fast agari/shanten |
| M2 Complete Riichi Rules | calls, riichi, furiten, scoring, draws, round progression |
| M3 Agents & Playable Game | agent API, bots, graphical UI for play-testing, replays |
| M4 RL Training Interface | PettingZoo env, observations, vectorized self-play |
| M5 Analytics | game statistics, wall analysis |
| M6 Performance & C++ Port | profiling, C++ core, bindings, parity tests |

## License

MIT
