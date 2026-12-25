# Mahjong Playground

A **fast 4-player Riichi mahjong engine** written for self-play and adversarial
training of neural networks, and also playable by humans through a GUI.

**Try it in your browser:** <https://nielsendias.github.io/mahjong-playground/>. No install: you can play against the bots, invite friends
to the same table through a room link, see the win odds and wall favour, use the Analyze
tab and browse the Elo World results ([more](#website)).

Speed is the main design constraint. Every engine change is benchmarked
(`bench/`). The Python engine is the readable reference. A C++ core (`cpp/`, nanobind)
reproduces it exactly, with parity tests on seeds, masks, results and observations, and
is what training runs on.

> **Status:** complete 4-player Riichi rules (Tenhou-style: calls, kuikae, kan dora,
> riichi/ippatsu, furiten, pao, abortive draws, full hanchan/tonpuusen with uma/oka), a
> local web GUI for play-testing, replays, move review and multiplayer rooms (peer to
> peer), the same GUI as a website, game import from Tenhou (with complete walls) /
> Mahjong Soul / Riichi City and mjai logs, Mortal as a bot, the RL interface (observation
> encoding, PettingZoo and vectorized envs, rewards), the C++ core (wheels for Linux,
> Windows and macOS), PPO and league training with native bot opponents, behaviour cloning
> from Tenhou Houou games, a ladder of small networks, cheating networks for cheat-detection
> work, and **Elo World**: 134 bots and networks with duplicate tournaments, ratings and
> per-bot PDF profiles. See the
> [milestones](https://github.com/NielsenDias/mahjong-playground/milestones) and
> the roadmap below.
>
> Throughput on one CPU core:
>
> | | |
> |---|---|
> | C++ vector env, random play with observation encoding | ~390k steps/s |
> | C++ env, learner vs 3 native heuristic bots | ~11k learner steps/s |
> | Python engine, random play | ~670 rounds/s (~17 µs/step) |
> | Bot tournament (Python bots, C++ tile-efficiency helper) | ~215 hanchan/s on 12 workers |
>
> Shanten (~1 µs) and agari (~0.15 µs) use lookup tables.

## Quickstart

```bash
uv venv && . .venv/bin/activate && uv pip install -e '.[dev]'
# without uv: python -m venv .venv && . .venv/bin/activate && pip install -e '.[dev]'

pytest                         # fast test suite
pytest -m slow                 # long-running fuzz tests (bounded)
ruff check . && ruff format --check .

python bench/bench_random_play.py --rounds 2000 --seed 0     # throughput benchmark
pytest bench/ --benchmark-only                               # micro-benchmarks
```

```python
import random
from mahjong_playground import Game, RuleConfig, mask_to_list

game = Game(RuleConfig(aka=True, game_length="hanchan"), seed=42)  # deterministic per seed
rng = random.Random(0)
while not game.over:
    p = game.to_act()[0]  # a player whose decision is awaited
    legal = mask_to_list(game.legal_actions(p))  # legal actions as ints (81-action space)
    result = game.step(p, rng.choice(legal))  # RoundResult when the action ended a round
print(game.scores, game.ranking, game.final_points)
```

### Play against the bots

```bash
python -m mahjong_playground.web     # opens the GUI in your browser (http://127.0.0.1:8765)
scripts/gui.sh                       # same, with Mortal weights and runs/*/best.pt as extra seats
python -m mahjong_playground.tui     # minimal terminal view for debugging (--watch, --replay)
```

The GUI runs in its own process: choose who sits in each seat (you, any of the Elo World
bots, or a network), show all hands and the wall, watch bot-only games step by step, set up
a custom first hand, and download or replay game logs.

- **Seats.** The seat menu lists every registered bot and network strongest first, grouped
  into skill bands by Elo World rating (unrated bots last), with the Elo next to each name.
  Networks come from
  `--bot mortal:PATH.pth` / `--bot ckpt:PATH.pt` (repeatable) add Mortal weights or our own
  checkpoints. A network that can't load (no torch, no Mortal checkout, missing file) is
  shown greyed out with the reason. Mortal is found through `MORTAL_DIR`, or without it
  when the weights folder sits next to the `Mortal` checkout (`ext/weights` +
  `ext/Mortal/mortal`). `scripts/gui.sh` sets `MORTAL_DIR` and adds every `*.pth` in
  `$MORTAL_WEIGHTS` (default `~/Documents/git/ext/weights`) and every `runs/*/best.pt`.
  Each seat has a **How … plays** box that explains the bot's rules in full.
- **Rooms (play with friends).** Choose **Guest** for the seats your friends take, start the
  game, open the **Room** panel and press **Create room**, then send them the link (#149). They
  open it on the website, type a name and sit down; bots play every other seat and any guest
  seat nobody sits in. Your page runs the game, so keep it open; the local app can host too
  (guests always use the website). Browsers connect directly (WebRTC through PeerJS's free
  public signalling server), with no game server; some strict networks block that, and the
  guest is told so. Guests see only their own hand, and nobody seated at a shared table sees
  win odds, wall favour or bots' reasoning (they read hidden hands) unless you turn on **Show
  odds to everyone** or **Show all hands**. A spectating host (no seat of their own) sees
  everything. The next round starts once every seated person has pressed Next round; a
  guest who drops is played by the heuristic until they reopen the link, and you can hand
  any guest seat to the bot and back. Guests get the game log once the game is over.
  Discard hints and Judge moves work for guests too (the review covers only their own moves).
- **Reasoning.** "Last moves" shows why bots chose their action: the heuristic's candidate
  discards and their improving tiles, a checkpoint's top-3 policy probabilities and value,
  and Mortal's top-3 Q-values (expected outcome scores, not probabilities).
- **Results tab.** Elo World statistics from `--eloworld DIR` (default `eloworld/full`):
  pick the bots to compare and the columns to show, and switch between **global** stats
  (ratings from every game in the folder) and **head-to-head** (ratings refitted on only the
  games where all four seats were picked bots), with a bar chart and a pairwise grid.
- **Analyze tab.** Paste a **game link or ID** (Tenhou, Riichi City; Mahjong Soul through
  a userscript, see below), or paste (or drop) a wall or up to 20 game logs, and see which
  seats the walls favoured (#132, #129). Tenhou games get **complete walls**, rebuilt from
  the shuffle seed Tenhou stores in every record. It reads Tenhou mjlog XML, tenhou.net/6 JSON (one record, a list, or several pasted
  together; see "Import games from other clients" below for exporting from each client),
  mjai lines, playground logs, an engine wall (a JSON list of 136 tile ids) and a 136-tile
  wall string such as Mahjong Soul's `paishan` (`1m5p0s7z…`, `0` = red five). Per round and
  seat: starting shanten, ukeire, dora, and **wall favours** (the Play tab's number below).
  A log shows only the tiles that were dealt, drawn or turned over (the **Known** column);
  the other positions are filled in at random 32 times. **Replay** opens a round in the
  Play tab. Across the pasted games each player gets a **fair deal** test: are their
  starting hands better or worse than fair shuffles give (an exact tail probability)?
  Give two players the same name to merge accounts. The Mahjong Soul wall order was
  checked against a real record (deal, draws, kan replacement and dora, ura, hashes).
- **Logs.** Download the game as a playground log, tenhou.net/6 JSON (opens in the
  tenhou.net/6 viewer) or mjai events; **Open log…** reads all three.
- **Sounds.** Discards, calls, riichi, wins and "your turn" have short sound effects,
  synthesised in the browser with WebAudio (no audio files). Mute and volume sit under
  the table controls.
- **Scenario editor.** "Set up the first hand" takes tile strings or clicks on a tile
  palette; it flags hands over 13 tiles and tiles used more than four times.
- **Table.** Upright player plates (name, wind, score, dealer, riichi) glow on the player
  to act; the newest discard is outlined. The round-end panel names the winner and shows
  each score before → after, with dora and ura dora indicators.
- **Keyboard and helpers.** ←/→ pick a tile, Enter discards, 1–9 press the action buttons,
  Esc passes (the arrows work even after you click a checkbox or the speed slider).
  **Tile size** (Normal, Large, Larger) makes the tiles bigger, saved per browser.
  **Skip calls** auto-passes chi/pon/kan offers (never ron). **Discard hints** (off by
  default) put a number on each tile whose cut keeps you closest to tenpai: how many unseen
  tiles would improve the hand (gold = most). Once tenpai they count the waits, and the side
  panel lists the waits and furiten. "Unseen" uses only your hand, melds, ponds and dora
  indicators.

With the C++ core installed, a **win odds** panel works like
a chess engine's evaluation bar. From the current position, bots play the rest of the game a
few hundred times, knowing every hand but not the wall. The panel shows each seat's chance to
finish 1st (also shown on the table, next to each seat's score) and its chance to win the current
hand. **Wall favours** replays the hand on its real wall with slightly random play, to show
which seat the wall was dealt for. Both are always shown, also while you play with the
other hands hidden (they use every hand and the wall, so they give away information; the GUI
is a playground). The Wall panel likewise always lists each seat's starting shanten, ukeire,
dora and draws to tenpai on this wall; the wall's tiles need "Show all hands". Tile art:
[FluffyStuff/riichi-mahjong-tiles](https://github.com/FluffyStuff/riichi-mahjong-tiles)
(public domain).

### Move review

Tick **Judge moves** in the side panel to have one seat's moves reviewed. It is on by
default in replays (pick the seat) and off by default while you play. Only unexpected
moves get a mark:

| Mark | Meaning |
|---|---|
| `??` blunder | costs more than 0.25 places of expected final placement, or a textbook error (below) |
| `?` mistake | costs 0.10–0.25 places, or a smaller textbook error |
| `!!` brilliant | beats the move a strong player would usually make, which the network rated under 10 % |

Ordinary moves stay unmarked. The review panel lists the marked moves (click one to jump
the replay there) and shows the better move, with the change in expected placement and in
win and deal-in chance.

How it judges: the behaviour-cloning network (trained on Tenhou Houou games, shipped in
numpy) screens every decision. Where you played something it rated under 20 %, your move
and its top two are played out 512 times (192 on the website) by bots in the C++ core.
The playouts start from **your point of view**: the other hands and the wall are redealt
every time, riichi hands stay tenpai and not furiten, and every candidate is played on the
same redeals. A mark needs the difference to be clear of the noise (two standard errors).
So a move is judged on what you could know, never on the luck that followed. Moves the
network itself rates 20 % or more are never called mistakes: the playout bots are weaker
than strong players and may not follow up a good plan (a pon for all triplets, say).

Playouts rarely see what one discard costs, so discards are also checked against
textbook rules, marked at once with the reason:

- **Against a riichi:** a live tile (not genbutsu, not suji) while a genbutsu was in hand
  is a blunder from two or more away from tenpai, a mistake from one away. Tenpai hands
  may push.
- **Efficiency** (closed hands): breaking tenpai when a discard kept it is a blunder;
  going back in shanten is a mistake; keeping 60 % or less of the best discard's
  acceptance (8+ tiles fewer) is a mistake, a third or less (16+ fewer) a blunder.

The network can overrule these when it rates the move well (20 % for danger, 10 % for
efficiency), so deliberate value plays stay unmarked. On Tenhou Houou games this gives
about 1.6 marks per player per game; a random discarder gets about 26.

A full hanchan takes about a minute per seat in the app and on the website.

### Website

<https://nielsendias.github.io/mahjong-playground/> runs the same GUI entirely in the browser: Python through
[Pyodide](https://pyodide.org) and the C++ core compiled to WebAssembly. Nothing runs on a
server; the first visit downloads about 2 MB plus Pyodide (cached afterwards) and starts in
a few seconds.

| On the website | Only in the downloaded app |
|---|---|
| Playing against every Elo World bot and the Houou behaviour-cloning network, replays, custom hands, log export | Mortal and your own checkpoints as seats |
| Win odds, wall favour and move review (split over up to 3 browser workers) | head-to-head Elo World tables, running tournaments |
| Rooms: host a table and invite friends by link, or join one | (the app can host too; guests always join on the website) |
| Analyze tab: pasted walls and logs, Tenhou links (complete walls from the shuffle seed) | Riichi City by ID: the site shows a short guide for getting the log from CityLogs instead |
| Elo World results from a snapshot (`site/data/eloworld.json`) | training, benchmarks, the C++ speed |

The site is built and published by `.github/workflows/pages.yml` on every push to `main`;
`site/README.md` explains how to build and test it locally.

### Agents and logs

```python
from mahjong_playground.agents import Agent, HeuristicAgent, RandomAgent
from mahjong_playground.log import GameLog
from mahjong_playground.runner import play_game


class MyAgent(Agent):
    def act(self, obs, mask):  # obs: own hand + public info only; mask: legal actions
        return HeuristicAgent().act(obs, mask)


game, log = play_game([MyAgent(), HeuristicAgent(), RandomAgent(1), RandomAgent(2)], seed=7)
log.save("game.json")  # seed + rules + action list; replay recovers every state
assert GameLog.load("game.json").replay().scores == game.scores
```

### Import games from other clients

**By link or ID (#129).** Paste a link or ID into the Analyze tab, or use **Open game
link…** in the Play tab:

- **Tenhou**: a replay link or ID (`2026122000gm-00a9-0000-40448f13`) is fetched from
  `tenhou.net/0/log/` as mjlog XML. Records since about 2010 carry the wall's shuffle seed;
  with Tenhou's published shuffle the importer rebuilds **every round's complete wall** and
  checks it against the record. Three-player games are refused.
- **Riichi City**: a game ID (`d1qevh46mcid4gc9cop0`, a trailing `@1` is fine) is converted
  by [CityLogs](https://rc.honk.li/). No wall in these records: about 100 of 136 tiles known.
- **Mahjong Soul**: replays are served only to a logged-in player, so links can't be
  fetched, and the new web client hides its internals from bookmarklets. Install the
  userscript `web/static/majsoul-capture.user.js` (Analyze tab → "Mahjong Soul games") in
  Violentmonkey or Tampermonkey; when you open a replay it saves the game record from your
  own tab. Drop the saved `majsoul-….json` into the Analyze tab, open it as a replay, or
  convert it with `python -m mahjong_playground.importers`. These records carry every
  round's whole wall (checked against the round's hash), so the games get full-wall
  favour like Tenhou's.

Only the game ID is sent, to the game's own site or to CityLogs.

Games from Tenhou, Mahjong Soul and Riichi City also import from **tenhou.net/6 JSON**, the
format their community tools export, and Tenhou from mjlog XML files. **mjai** logs (Mortal's format, used by the public
Tenhou Houou corpora) import with `mahjong_playground.importers.mjai.import_mjai`; see
behaviour cloning below. `mahjong_playground.mjai.export_log` writes any game back out as
mjai, and `MjaiAgent` seats an mjai bot (Mortal and friends) at our table: it feeds the
bot the events its seat may see and maps its reactions back to actions.

**Playing Mortal.** Mortal (AGPL) is not bundled. Build its `libriichi`
(`cargo build -p libriichi --lib --release`, then copy `target/release/libriichi.so` into
`Mortal/mortal/`), grab a community checkpoint such as
[Yuchen1457/mortal-582500](https://huggingface.co/Yuchen1457/mortal-582500) or
[hhim8826/mortal3-b40c192](https://huggingface.co/hhim8826/mortal3-b40c192), and pass
`mortal:/path/to/model.pth` anywhere a bot name goes, with `MORTAL_DIR` pointing at
`Mortal/mortal` (or the weights folder next to the `Mortal` checkout). It runs in-process at ~75 ms per decision on one CPU thread
(`MORTAL_THREADS`), roughly 10 s per hanchan.

- **Mahjong Soul**: [tensoul](https://github.com/Equim-chan/tensoul) /
  [tensoul-py](https://github.com/ssttkkl/tensoul-py) (log in, give the `paipu=` id), or
  the Tampermonkey log-download userscript listed in the
  [riichi.moe library](https://repo.riichi.moe/library.html) (open the replay, press `s`).
- **Riichi City**: [CityLogs](https://rc.honk.li/) (paste the log id).
- **Tenhou**: the JSON of any tenhou.net/6 replay.

```bash
mahjong-import game.json tenhou.xml -o imported/   # -> imported/*.playground.json
```

Or open the tenhou.net/6 file directly with **Open log…** in the GUI. Each round's wall is
rebuilt from the record and every action is replayed through the engine with legality
checks, so imported games work everywhere playground logs do: the replay viewer, `stats`,
and as human-play data. If our rules score a hand differently from the client's, the
importer prints a warning, and the next round still starts from the record's scores.

### Reinforcement learning

```python
import numpy as np
from mahjong_playground.env import VectorEnv
from mahjong_playground.rewards import RewardConfig

venv = VectorEnv(64, reward=RewardConfig(), seed=0)  # placement rewards by default
obs, mask, seat = venv.reset()  # (64, 1697) float32, (64, 81) bool, acting seat per env
for _ in range(100):
    actions = np.where(mask, np.random.rand(*mask.shape), -1).argmax(axis=1)
    obs, mask, seat, rewards, done = venv.step(actions)  # rewards: (64, 4) per seat
```

Also available: a PettingZoo AEC env (`mahjong_playground.pz.env()`, `pip install -e
'.[rl]'`), opponents played by fixed bots (`opponents_factory`), oracle observations, and
`python -m mahjong_playground.evaluate` (average rank and rates against a baseline over
fixed seeds). `python bench/bench_env.py` measures env throughput (~16k
steps/s in process with encoding). `SubprocVectorEnv` spreads envs over processes with the
batch buffers in shared memory (~42k steps/s for 64 envs on 4 workers, #75); for training,
the C++ `NativeVectorEnv` is an order of magnitude faster still.

### Training (PyTorch, M8)

```bash
uv pip install -e '.[train]' --index-url https://download.pytorch.org/whl/cpu \
    --extra-index-url https://pypi.org/simple      # CPU torch; needs the C++ core too
mahjong-train --updates 500 -o runs/ppo1           # self-play PPO, all seats share the policy
mahjong-train --resume runs/ppo1/last.pt --updates 500 -o runs/ppo1
mahjong-train --bots 3 --updates 500 -o runs/vsbots # learner vs three native heuristic bots
mahjong-eloworld --bots ckpt:runs/ppo1/last.pt,heuristic,random --seeds 16 -o ew/
```

`mahjong-train` runs PPO on the C++ vector env with a small residual 1-D conv net over the
34 tile columns. Rewards are round score deltas plus Tenhou placement points at the end
of the game. It writes `log.csv`, periodic checkpoints and duplicate evaluations against
`--eval-opponents`. `--bots N` puts N native heuristic bots at every table (random seats
each game); they play inside C++, so the env stays fast. Every option is a flag (`mahjong-train -h`). Any checkpoint can be a
bot in the arena or evaluate as `ckpt:PATH` (greedy) or `ckpt:PATH?sample`;
`ckpt:PATH?rules=defense+riichi+placement` (any subset joined by `+`, also `?sample&rules=...`) puts the
plus bots' rules on top of the network: riichi-book-one's push/fold with kabe + mawashi
tile choice when it says fold, riichi whenever legal, last-hand placement sense. Memory use is
about `envs x steps x 7 KB` for the rollout (~56 MB by default). On CPU expect ~2k
steps/s.

#### League training

`mahjong-league` is PPO for one learner against a pool of frozen opponents (#127). At
each table the learner takes 1 or 2 seats; the others go to one opponent picked by
prioritized fictitious self-play (the opponents it beats least come up most). The pool
holds the `--opponents` checkpoints forever plus a snapshot of the learner every
`--snapshot-every` updates (newest `--pool-size` kept), and `--heuristic-envs` of the
tables also seat two native heuristic bots. A KL term (`--kl-coef`) keeps the learner
near its starting checkpoint, and the first `--warmup` updates train only the value head.

```bash
mahjong-league --resume runs/bc1/best.pt --opponents runs/bc1/best.pt -o runs/league1
```

`log.csv` has the usual PPO stats plus each opponent's recent win rate; `--eval-every`
plays duplicate games against `--eval-opponents` (default `heuristic-plus,book-plus`).

#### Warm start from human games (behaviour cloning)

`mahjong-bc` learns to imitate human play from mjai logs, the format Mortal trains on.
Tenhou Houou (Phoenix room) corpora are public on Hugging Face, for example
[hhim8826/tenhou-houou-mjai](https://huggingface.co/datasets/hhim8826/tenhou-houou-mjai)
(parquet, ~300 MB and ~96k games per shard). The repo downloads nothing itself; fetch a
shard and point `prepare` at it:

```bash
curl -L -o data/houou/shard0.parquet \
  https://huggingface.co/datasets/hhim8826/tenhou-houou-mjai/resolve/main/data/tenhou-release-00000.parquet
mahjong-bc prepare data/houou/shard0.parquet -o data/houou0.npz --workers 8  # ~10 min
mahjong-bc train data/houou0.npz -o runs/bc --steps 50000
mahjong-train --resume runs/bc/best.pt --bots 3 --updates 500 -o runs/ppo_bc  # PPO from there
```

`prepare` replays every game through the engine (games that don't replay under our rules
are skipped, about 0.1%) and stores each round compactly (wall, setup and actions;
about 0.5 KB a round). `train` replays rounds in the C++ core and trains on every real
decision (any time more than one action is legal, including passing on calls). The policy
learns the human move, and the value head learns the PPO return. It reports validation
accuracy overall, on discards, on call decisions and on riichi decisions. Training is
compute-bound on CPU, at ~5k decisions/s with the default 48-channel net. mjai files
(`.mjson`, `.jsonl`, `.gz`) work too.

The project redistributes no Tenhou logs: only the weights of networks trained on them
ship, in the app and on the website alike. It is not a Tenhou competitor.

#### Network ladder (small networks for Elo World)

Elo means most when every player has opponents a little stronger and a little weaker, so
Elo World gets a spread of small networks, all run in numpy (seats `net:NAME`, files in
`train/nets/`; they all play on the website too):

- **Teacher ladder.** A *teacher* (`train/teacher.py`) is a bot that plays a set share
  of its decisions badly in believable ways: a 2nd–4th best discard by shape, pushing
  or folding against riichi when it shouldn't, needless calls, odd riichi choices.
  `mahjong-bc fabricate PROFILE` plays teacher games into a BC dataset; a small network
  learns each profile. A network that always plays its top move averages its teacher's
  flaws away, so each network is stored with a sampling **temperature** (seeded, so
  tournament games stay reproducible): the strength dial of the ladder.
  `heuristic-clone` has no flaws: a network copy of the heuristic bot.
- **Fading into the Houou network.** Small networks trained on the Houou games
  (`houou-xs` to `houou-l`).
- **Style networks.** The Houou dataset has no names, so styles are measured per
  seat-game on three decision rates: calls taken when allowed, riichi declared when
  allowed, and pushes against riichi while holding a genbutsu. Twelve groups (the Caller,
  the Wall, the Gambler, …; `train/styles.py`) fine-tune the Houou network on their
  seat-games only (datasets carry a per-round `learn` mask of target seats).
- **Plays like you.** `python -m mahjong_playground.train.styles player DIR` builds a
  dataset from your own games (tenhou.net/6 `NAME.json` + `NAME.seat.json`); fine-tuning
  the Houou network on it gives a network that leans toward your habits. Kept local.

`scripts/networks.sh` and `scripts/networks-houou.sh` run the whole pipeline, resumable,
as `systemd-run --user` units (they survive closing the terminal), logging to
`logs/networks.log`. Elo World caches games by bot name: a network whose weights or
temperature change needs a new name. Keep a private network out of the website's
snapshot with `python -m mahjong_playground.web.snapshot ... --exclude net:runs/you/you.npz`.

Result (2026-12-23, 128 bots, 1.09M games): the teacher ladder fills the middle and bottom
of the field (`steady` 1651, `shape-light` 1649, `chicken` 1627, `rookie` 1612,
`shape-mid` 1584, `call-happy` 1547, `shape-heavy` 1445, `beginner` 1285), the Houou fade
climbs from `houou-xs` 1649 to `houou-l` 1731 next to BC (1735), and the style networks
spread from 1687 (the Turtle) to 1762 (the Riichi Machine). In 60 games each against
heuristic bots, the Caller takes 16% of the calls it is offered and the Purist 8% (BC: 12%);
the Riichi Machine declares every riichi it can, the Silent One 22% (BC: 48%).

#### Cheating networks

Ground truth for cheat flagging (#92), and a look at how far cheating goes. Cheaters read
what nobody may see (the other hands, the wall, the ura dora) straight from the game
state; honest observations never include it.

- **The teacher** (`train/cheater.py`, bots `cheat-houou` and `cheat-houou-sometimes`,
  tier 5) plays the Houou network and overrules it with hidden information: a win is
  always taken, a discard (or kan) never deals into an actual wait when another move
  doesn't, close discards are decided by which one its real next draws improve soonest,
  and it skips a call when one of its next two draws would win. A riichi locks the hand
  (every draw must be thrown), so it only declares one when it will tsumo within its next
  three draws and throws nothing that completes another hand before that (as it is, or
  after that player swaps in one of their own next draws); otherwise it stays dama. That
  costs some strength (average rank 1.97 → 2.14 against three Houou networks) but took its
  deal-ins from 30 in 160 games to none. The
  "sometimes" version cheats on a quarter of its moves. Against three Houou networks
  (2.5 = even) the full teacher averages 2.16, the occasional one 2.33.
- **The cheater network** (`net:cheater`, "Cheater: sees everything") is the Houou network
  widened with 13 hidden-information input planes (other hands, ura dora, the live wall,
  this seat's next four draws, each opponent's winning tiles; zero-initialised, so it
  starts honest) and trained on the teacher's moves:
  `mahjong-bc fabricate cheater` then `mahjong-bc train ... --resume runs/bc1/best.pt --oracle`.
  A copy is never exact, so when it plays it keeps the teacher's safety check
  (`cheater.guard`): a move that deals in, now or by riichi into a forced deal-in, is
  replaced by its most likely move that doesn't. Against heuristic bots that took it from
  42 deal-ins in 100 games to none (average rank 2.03 → 2.17: fewer riichi). Retraining
  on the fixed teacher made it worse (it learned to skip riichi: 12 in 160 games instead of
  78, average rank 2.53 against Houou networks instead of 2.23), so it keeps the first
  training run.
- **The occasional cheater** (`net:cheater-sometimes`) is a mix seat: a seeded coin per
  decision plays the cheater network (25 %, safety check included) or the honest Houou
  network (no check), and records which
  (`python -m mahjong_playground.train.numpy_net mix OUT PARTNER RATE`).

The cheater network copies the teacher's moves 88.5 % of the time (discards 85.7 %, calls
98.5 %). Elo World with the cheaters and Mortal (2026-12-24, 134 bots, 1.12M games): the
cheater network (1799) and the teacher `cheat-houou` (1797) share the top with Mortal v4
(1794) and v3 (1791); the intervals overlap. They get there differently: the cheaters win
fewer hands (23.7 % against Mortal's 29.5 %) but almost never deal in (0.04 % against
8.9 %), declaring riichi on only 6 % of hands. The best honest network of ours, the Riichi
Machine, is at 1749. The occasional cheaters (both 1726) sit just above BC (1721) among
the style networks: peeking at a quarter of the moves buys little, which is
what makes that kind of cheating hard to spot.

`scripts/cheaters.sh` runs it all (resumable `systemd-run --user` unit, `logs/cheaters.log`).
In the GUI a cheater's Last moves panel is computed from hidden information, so its hints
reveal hidden tiles; its description says so.

### C++ core (optional)

```bash
pip install ./cpp                                  # builds mahjong_core (C++20, nanobind)
python bench/bench_env.py --native --envs 256      # ~400k env steps/s with encoding
```

```python
from mahjong_playground.native import NativeGame, NativeVectorEnv  # drop-in replacements
```

The C++ core reproduces the Python engine exactly: same seeds, masks, results and
observations, checked by `tests/test_native.py`. Its scorer is a native port of the
`mahjong` library's calculator, checked against the library hand by hand
(`tests/test_scorer.py`), so the C++ path makes no Python calls.

It builds on Linux, macOS and Windows (MSVC). On compilers without a 128-bit integer the
81-bit action mask is a small two-word struct (`cpp/src/mj.hpp`); `pip wheel ./cpp -C
cmake.define.MJ_PORTABLE_MASK=ON` builds that variant with GCC or Clang to test it. The
`wheels` workflow (`.github/workflows/wheels.yml`, cibuildwheel) builds wheels for Python
3.11–3.13 on Linux, Windows and macOS (arm64 and Intel) whenever `cpp/` changes, tests each
one against the Python reference on its own platform, and keeps them as workflow artifacts
(#78).

### Analytics

```bash
python -m mahjong_playground.stats --play 50 --csv stats.csv   # or: stats logs/*.json
python -m mahjong_playground.wall_analysis --seeds 500 --uniformity 2000
```

`stats` aggregates win, deal-in, riichi and call rates, average hand value and placement
per agent. `wall_analysis` measures how favorable walls are per seat: starting shanten,
ukeire, dora, and draws to tenpai when each seat plays alone on its own draws. It also
runs a chi-square test of shuffle uniformity per wall position. Over 300 seeds no seat
bias shows beyond noise, and the shuffle's z-scores match Python's `random.shuffle`.

### Elo World (bot tournaments)

```bash
mahjong-eloworld --list                         # registered bots
mahjong-eloworld --bots all --seeds 8 -o ew/    # round-robin + ratings + ew/report.html
mahjong-eloworld --bots tier1,heuristic --tables 100 --tonpuusen -o ew/
```

Every pair of bots plays duplicate games: seats A B A B and B A B A over the same seeds,
so neither side gets luckier walls. `--tables` adds random four-bot tables. Ratings are a
Bradley-Terry fit of who placed above whom, on the Elo scale, with bootstrap confidence
intervals. The HTML report has the leaderboard and a head-to-head heatmap. Games are
cached in `games.jsonl`, so adding a bot only plays its new games, and the report rates
every cached game (same rules) among the listed bots, so a later run with fewer seeds never
shrinks the data. Results are read into a compact column table (~160 bytes a game), so
caches of a million games are fine. New bots register with
`@register(name, tier, desc)` in `mahjong_playground.arena.registry`.

**Current results** (2026-12-24, 134 bots, 1.12M games; on the website's Results tab):
the two full cheaters (`net:cheater` 1799, `cheat-houou` 1797) and Mortal v4 / v3 (1794 /
1791) share the top within their confidence intervals: the cheaters win fewer hands but
almost never deal in, Mortal wins more and deals in like a strong human. Our best honest
network, `net:style-riichi`, follows at 1749, the occasional cheaters at 1726, behaviour
cloning at 1721 and the best rule bot, `heuristic-plus`, at 1689; the network ladder spans
1638 to 1272, PPO 1233, and the weird bots go down to 945 (`never-win`).

The **plus** bots measure what single rules are worth: `book-*` and `heuristic-*` add one
rule to riichi-book-one or the stock heuristic (`kabe`: suji/kabe/one-chance danger
reading; `mawashi`: side-step with safe-enough tiles instead of a full fold; `lookahead`:
two-step tile efficiency; `placement`: last-hand leader folds, last place pushes), and
`book-plus` / `heuristic-plus` add all four.

The **search** bots (tier 5, #89) search instead of following rules. `ev-bot` and
`monte-carlo` list a few candidates at every real choice (heuristic-plus's move, the most
efficient discards, the safest tile, riichi or not, call or pass), play each out to the end
of the hand 64 times in the C++ core, and keep the best: `ev-bot` by expected points,
`monte-carlo` by expected placement. The playouts are fair (only the bot's own hand is
known; the other hands and the wall are redealt each time, with the same deals for every
candidate), and a bot leaves heuristic-plus's move only when another is better beyond the
noise. A decision costs ~40 ms. `ukeire-max` is pure two-step tile efficiency that never
folds. In 60 short duplicate games each against heuristic-plus, `monte-carlo` averaged
rank 2.35 to 2.65 and `ev-bot` 2.48 to 2.53.

Bot profiles put each bot at a table with three `baseline` players (pushes for 6 turns,
then folds to any riichi or three-meld hand unless tenpai) in every seat, and write a
PDF with one page per bot: placements, points per game, win/deal-in/riichi/call rates,
points per win and per deal-in, tenpai at draw, favourite yaku, all against the baseline.

```bash
uv pip install -e ".[report]"   # matplotlib
mahjong-profile --bots all --seeds 32 --elo ew/summary.json -o profiles/   # profiles/profiles.pdf
```

A single round can be driven directly through `GameState` (`new_round()`, `to_act()`,
`legal_actions()`, `step()`), which is what `Game` uses internally.

The action space and engine design are described in
[docs/architecture.md](docs/architecture.md).

## Ruleset

The target is standard modern Riichi (Tenhou / M-League style), with house rules
configurable through a rules config (#28):

- 4 players, 136 tiles, 14-tile dead wall
- Hanchan (East + South) by default, tonpuusen optional
- 25,000 starting points, 30,000 return, uma configurable
- Red fives, open tanyao (kuitan), and multiple ron vs. atamahane: configurable
- Abortive draws: configurable
- Pao (Tenhou): feeding the call that completes someone's third dragon set or fourth
  wind set makes you liable for daisangen / daisuushii. On tsumo you pay the yakuman
  and the honba. On ron by someone else you pay half and the discarder pays the rest
  plus honba. Turn off with `pao=False`.
- Renhou (ron before your first draw): off like Tenhou, or `renhou="mangan"` /
  `"yakuman"`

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
convert between ids and strings. Red fives are copy 0 of each five (ids 16, 52, 88) and
are written `0m` / `0p` / `0s`. The encoding is the same as in the
[`mahjong`](https://pypi.org/project/mahjong/) library, which we use for scoring and
as a reference oracle in tests.

## Project layout

```
src/mahjong_playground/            engine package (engine, game, agents, runner, log, stats)
src/mahjong_playground/web/        web GUI: API, session, static page (play, review, rooms, Results, Analyze)
src/mahjong_playground/arena/      bot zoo, duplicate tournaments, ratings, reports, profiles
src/mahjong_playground/importers/  tenhou.net/6, Tenhou mjlog, Mahjong Soul, mjai importers, fetch by link
src/mahjong_playground/exporters/  tenhou.net/6 exporter (mjai export lives in mjai.py)
src/mahjong_playground/train/      PyTorch: policy net, PPO, league, behaviour cloning, network ladder, cheaters
cpp/                               C++ core (engine, scorer, vector env, native heuristic)
site/                              the website: build script, browser transport, Pyodide worker, JS tests
tests/                             pytest suite (long fuzz runs use the `slow` marker)
bench/                             throughput and micro-benchmarks
docs/                              design docs
```

## Roadmap

| Milestone | Focus | Status |
|---|---|---|
| M0 Foundation & Cleanup | packaging, tests, CI, benchmarks | done |
| M1 Fast Core Engine | state layout, phase state machine, action masks, fast agari/shanten | done |
| M2 Complete Riichi Rules | calls, riichi, furiten, scoring, draws, round progression | done |
| M3 Agents & Playable Game | agent API, bots, web GUI, replays | done |
| M4 RL Training Interface | PettingZoo env, observations, vectorized self-play | done |
| M5 Analytics | game statistics, wall analysis | done |
| M6 Performance & C++ Port | profiling, C++ core, bindings, parity tests | done |
| M7 Backlog | done: sounds, tenhou.net/6 export, mjai bots, website, rooms, wheels; open: sanma (#73), collusion study (#92) | open |
| M8 Training Pipeline | done: PPO, warm start from real games (BC), league trainer, checkpoints in the GUI; open: a league run to close the gap to Mortal (#127, #81) | in progress |
| M9 Elo World | done: weird bots, tournaments, ratings, profiles, Mortal and the cheaters placed; open: tier-5 search bots (#89) | in progress |

## License

MIT
