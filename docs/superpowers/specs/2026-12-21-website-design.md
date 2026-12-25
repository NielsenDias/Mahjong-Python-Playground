# Website: the playground in the browser, with peer-to-peer rooms (#129)

Status: approved 2026-12-21 (import by game ID added the same day at the owner's request). Date: 2026-12-21.

## Why

The owner wants something **always available and simple** that anyone can open to try
the project, without installing anything. For the average visitor, the useful parts are
the **win odds**, the **wall favour** and, later, **cheat flagging**. So these have to
work on the website too, not only in the local app. The owner also wants to play with
friends: **one person hosts a room**, several real people sit at one table with bots, and
the guests see only their own play unless the host turns on "show all hands and wall".

The website runs **entirely in the visitor's browser**, on GitHub Pages: no server of
ours. Rooms are **peer to peer**: the host's browser runs the game.

The page links to the GitHub repository so people can download the full app, which adds
what the website can't do (Mortal, training, the full Elo World tournament data).

## Goals

1. A GitHub Pages site, published automatically on every merge to `main`, with:
   - **Play** against any registered rule bot, with the same GUI as the local app.
   - **Win odds and wall favour**, always shown, as in the local app.
   - **Analyze**: paste a wall or a log, get wall favour and the fair-deal test (and,
     as later phases land, cheat flags).
   - **Results**: the Elo World leaderboard and grid from a snapshot.
   - **Replays**: load a log.
   - A visible link to the repository and a short "run the full version" note.
2. **Rooms**: a host creates a room and gets a link. Guests open the link and take an
   open seat. The other seats are bots. The host owns the room (start, settings, reveal).
3. The local app keeps working exactly as now, and can host a room too (the room layer
   sits on top of the GUI's existing API calls, so it works with either back end).
4. Cheat-flagging phases are written so that they run on the website too.

## Non-goals

- Mortal on the website (large weights, AGPL licence, needs `libriichi`). Local only.
- Training, tournaments, `ckpt:` paths of the visitor's choosing.
- Head-to-head re-rating in Results (needs the 1.85 GB games cache). The website shows
  the global leaderboard and grid; head-to-head says "download the app for this".
- A relay (TURN) server for rooms. Without it, some strict networks (some offices,
  some mobile carriers) can't connect; the page says so clearly.
- Accounts, persistence of rooms, matchmaking with strangers.

## Anti-goals (a failure even if it works)

- The website showing different game rules or engine behaviour from the local app. It
  runs **the same Python code** and **the same C++ core**, built for the browser.
- A guest seeing another player's hand, the wall, or anything derived from them (win
  odds, wall favour) while the host has not turned on reveal.
- A slow-feeling page: the board must never freeze while odds compute.
- Two GUIs to maintain. There is one set of static files; the website adds a thin
  transport and a build step.

## What the spike showed (2026-12-21)

A throwaway test built the existing C++ core (`cpp/`) as a Pyodide (Python in the
browser) wheel with `pyodide build` (Pyodide 0.29.5, Emscripten 4.0.9) and ran the
project's Python code on top of it under Node:

- **It builds with two CMake changes:** link `Threads` only when not `EMSCRIPTEN`, and
  `set(CMAKE_CXX_SCAN_FOR_MODULES OFF)` (CMake's C++20 module scan chokes on an
  Emscripten flag). No C++ source changes. The wheel is 77 KB.
- **Results are bit for bit the same as native** with `threads=1`. With `threads > 1`
  the core raises `RuntimeError: thread constructor failed` (clean, no crash).
- **Python's thread pool can't start threads** in Pyodide (`favour.round_favour` on a
  partly known wall fails with "can't start new thread"); `os.cpu_count()` is 1.

Timings, single thread, same position (native vs Pyodide under Node):

| Work | Native | Browser |
|---|---|---|
| Live odds, n=256, rest of the game | 1.70 s | 3.32 s |
| Live odds, n=256, this round only | 0.14 s | 0.29 s |
| Wall favour, n=256 | 0.10 s | 0.21 s |
| Analyze, per round of a log (partly known wall) | ~0.16 s | ~0.32 s |
| Fair-deal null (once per page) | ~1 s | ~2 s |
| A full game, 4 Python heuristic bots | 0.17 s | 1.57 s |
| Shanten tables, built cold | ~1 s | 6.6 s |
| Pyodide boot + numpy + wheels | — | ~2 s (plus download) |

So: the C++ core runs at about half native speed; pure Python is about 9× slower but
fast enough for play; the tables must be shipped prebuilt (the pickle gzips to 210 KB).

## Approaches considered

1. **Pyodide + the C++ core as a Pyodide wheel (picked).** The browser runs the
   project's own Python (engine, bots, GUI session, Analyze) and its own C++ core.
   One code base, parity is automatic, the spike proved it works.
2. **Standalone Emscripten module for odds only, game logic in Pyodide.** Same speed
   for odds, but a second binding layer to keep in sync with `bindings.cpp`. No benefit
   over 1 now that 1 builds.
3. **Rewrite the game in JavaScript.** Fast to load, but a third engine to keep in
   parity. Rejected: works against "same rules everywhere".

Rooms: **PeerJS over WebRTC** with the free public PeerJS signalling server (picked by
the owner: peer to peer). A small relay server of ours was rejected (needs hosting).

## Design

### Shape of the website

```
browser tab
├── main thread: the existing GUI (index.html, app.js, analyze.js, results.js …)
│     api(path, body) ──► transport
│                          ├── local app: fetch() to web/server.py   (unchanged)
│                          └── website:   postMessage to the game worker
├── game worker: Pyodide + mahjong_playground + core wheel
│     web/api.py dispatch(path, body) → same Session code as the local server
└── odds workers (1–3): Pyodide + core wheel only
      compute odds / wall favour / Analyze playouts, one thread each
```

- **One API, two transports.** The request routing in `web/server.py` (`do_GET` /
  `do_POST`) moves into a plain function, `web/api.py: dispatch(session, method, path,
  query, body) -> (status, json)`. The HTTP handler calls it; the website's game worker
  calls it too. All GUI requests already go through `api()` in `app.js` (plus two direct
  `fetch` calls in `results.js`, which switch to `api()`).
- **Odds off the game worker.** The board never waits for odds. On the website,
  `/api/odds` returns the position (as JSON); the page sends it to the odds workers,
  which split the playouts (n/k each, seeds derived per worker, `threads=1`) and the
  page merges the results weighted by `n`. Number of odds workers:
  `min(3, navigator.hardwareConcurrency - 1)`, at least 1.
- **Analyze on the website** runs in the game worker, with its playouts farmed out the
  same way (each fill of a partly known wall is one job). In the core library,
  `favour.round_favour` gets a serial path when `threads == 1` (no thread pool), which is
  also what the website's Python uses.
- **Threads in the core.** On Emscripten, `odds()` clamps `threads` to 1 (C++
  `#ifdef __EMSCRIPTEN__`), so a caller asking for more never errors.
- **Numbers differ slightly from the local app** for the same position (the local app
  splits playouts over 4 threads with different seeds). That is Monte Carlo noise, not a
  rules difference, and is fine.

### What ships in the site

Built by a script (`site/build.py`, run in CI and runnable locally):

- the static GUI files (same files as the local app) plus `site/` additions: the worker
  scripts, the transport, the landing banner;
- the `mahjong_playground` pure-Python wheel and the core wheel built with
  `pyodide build`; the `mahjong==2.3.0` wheel downloaded at build time (no PyPI calls
  from visitors);
- the prebuilt shanten tables (generated in CI, gzip);
- the fair-deal null, precomputed (avoids 2 s per page);
- `eloworld.json`: the leaderboard and matrix snapshot. `eloworld/` is git-ignored, so
  the snapshot is **committed** (`site/data/eloworld.json`, ~240 KB) and refreshed with a
  command (`python -m site.snapshot eloworld/full` or similar) when the owner wants;
- later: the behaviour-cloning network as a numpy `.npz` (see below).

Pyodide itself loads from the jsDelivr CDN at a pinned version (the same one the core
wheel is built against). First visit downloads ~12 MB; later visits come from the
browser cache. A loading screen shows progress.

### Seats on the website

Every registered rule bot, by name, as in the local app. No `ckpt:` or `mortal:`
seats. When the BC network lands (its own PR), it is offered as one fixed seat
("Network: Houou behaviour cloning"), run by a small numpy forward pass of the policy
net (the net is ~150 k parameters: a 1-D conv stem, 3 residual blocks, a 256-unit
layer, 81 policy outputs). The numpy forward pass must match the torch one on a test set
of observations.

### Rooms (peer to peer)

```
host tab                                   guest tab
game worker runs the Session               no game worker
   ▲                                          │ act(seat, action)
   │ dispatch(path, body, seat=peer's seat)   ▼
room layer (PeerJS) ◄──── WebRTC data channel ────► room layer
   │ after every change: each peer gets view(seat)
```

- **Creating a room:** the host opens "Room" → "Create room". The page gets a PeerJS
  id and shows a link `https://<site>/#room=<id>` and a copy button. The host picks which
  seats are open for guests; the others are bots (any rule bot) or the host.
- **Joining:** a guest opens the link, types a display name, and takes an open seat.
  The host sees who sits where and starts the game.
- **Authority:** the host's game worker runs everything. A guest sends only "act
  (action)" and "continue"; the host's room layer fills in the seat from the connection
  (a guest can't act for another seat) and calls `dispatch`.
- **What guests see:** after every change, the host sends each guest
  `view(viewer=that guest's seat)`. Without reveal, that view has only public
  information plus the guest's own hand, and **no odds or wall favour** (they are computed
  from every hand). When the host turns on reveal, every guest gets the full view,
  including odds and wall favour.
- **Odds toggle (the owner's choice):** separately from reveal, the host has a switch
  "show odds to everyone". On: every seat, host included, sees win odds and wall favour
  (but still only their own hand). Off: no seated human sees them, host included. Reveal
  on implies odds on. The rule follows "a human seated at a table with other humans",
  so `view(viewer)` and `/api/odds` take it into account, not the transport. A host who
  takes no seat is a spectator and sees everything, as in the local GUI today. Alone at
  a table (no guests), nothing changes from today: odds are always shown.
- **Round end and game end** (builder's call, approved with this doc): at round end
  guests see every hand, as the local GUI shows today. During the game the view sent to
  guests drops the `seed` and guests can't fetch the log (seed + actions rebuild the
  wall). Once the game is over, every guest may download the log and replay it.
- **Idle guests** (builder's call): no turn timer. The host can hand any guest seat to
  a bot at any moment, also in the middle of a turn or a call window, and give it back.
- **Versions** (builder's call): the first room message carries a protocol version and
  the build's commit. A mismatch is refused with "The host runs a different version of
  the playground" and a hint to reload or update. No backward compatibility.
- **Bots** are stepped by the host's page, as today.
- **Leaving:** if a guest's connection drops, the heuristic bot plays that seat until
  they come back. A guest rejoins with the same link; a token kept in their browser's
  local storage gives them their seat back. The host can also hand a seat to a bot.
- **Can't connect:** if WebRTC fails, the guest sees "Your network blocks direct
  connections. Try another network, or download the app" instead of a spinner.
- **The local app can host too**: the room layer talks to `api()`, so a host running
  `mahjong-gui` can invite guests who use the website. (Guests always use the website.)
- **Session changes:** `Session.view()` takes a viewer seat (today it picks the first
  human). `Session.act()` already accepts a seat. Several humans in the same call
  window must each get their own choices.

### Import by game ID (added 2026-12-21, the owner's request)

The owner wants Analyze (and the replay loader) to be as plug and play as possible:
paste a link or game ID from Tenhou, Mahjong Soul or Riichi City, no exporting first.
Where that can't work, the website shows a short guide naming the site to open and what
to type there. Findings from checking each client (2026-12-21):

| Client | How | Local app | Website |
|---|---|---|---|
| Tenhou | `https://tenhou.net/0/log/?<id>` returns the mjlog XML, no login, `Access-Control-Allow-Origin: *` | direct | direct, from the browser |
| Riichi City | CityLogs `POST https://rc.honk.li/api/log` with `log_id` (20 chars; drop a trailing `@N`), returns tenhou.net/6 JSON, no login; **no CORS header** | direct (the server fetches) | guide: open rc.honk.li, paste the ID, copy the result into Analyze |
| Mahjong Soul | no public endpoint; replays are served only to a logged-in game client | helper bookmark | helper bookmark |

- **Tenhou walls are complete.** Recent mjlogs carry `<SHUFFLE seed="mt19937ar-sha512-n288-base64,…">`.
  Tenhou's published algorithm rebuilds every round's wall from it: MT19937
  `init_by_array` over the 624 seed words; per round 288 outputs, SHA-512 over 9 blocks of
  32 words gives 144 words `rnd`; `yama = 0..135`, then for `i < 135` swap `yama[i]` with
  `yama[i + rnd[i] % (136 - i)]`; dice `rnd[135] % 6`, `rnd[136] % 6`. Tiles are dealt
  from `yama[135]` downwards (4-4-4-1 from the dealer); the first dora indicator is
  `yama[5]`. Checked on a 2026-12-20 Houou game: every hand, dora and dice of all 8
  rounds match. So Tenhou games get full-wall favour, not the partial-wall estimate.
  Old logs (2009) have no SHUFFLE element and import as today (partly known walls).
- **mjlog XML importer:** a new `importers/mjlog.py` reads Tenhou's XML (INIT, draws
  T/U/V/W, discards D/E/F/G, N calls, REACH, DORA, AGARI, RYUUKYOKU) into the same
  `ImportResult` as `tenhou6.py`, plus the full walls from the seed (the engine's wall
  layout is filled from `yama`; parity is checked by replaying every round).
- **Update (2026-12-21): userscript, not a bookmark.** Mahjong Soul's web client is now a
  Unity build (4.0.13) without the `app` / `net` / `GameMgr` globals, and a bookmark runs
  after the game's WebSocket is open, so the bookmark below cannot work. Instead a
  `document-start` userscript (`web/static/majsoul-capture.user.js`, Violentmonkey or
  Tampermonkey) wraps the page's WebSocket, matches the `.lq.Lobby.fetchGameRecord`
  request to its response by index, and saves the raw response (base64, `"format":
  "majsoul-raw"`, plus the `data_url` file for older records). Python decodes the protobuf
  by field numbers. The original bookmark plan follows for the record.
- **Mahjong Soul helper bookmark:** the page offers a bookmarklet ("Send to Mahjong
  Playground"). The user drags it to the bookmarks bar once. On a Mahjong Soul replay
  tab, logged in, clicking it asks the game client for that record
  (`app.NetAgent.sendReq2Lobby("Lobby", "fetchGameRecord", {game_uuid, client_version_string})`),
  decodes it with the client's own protobuf wrapper and sends it to the Playground: it
  opens the Analyze page that generated it (website or `localhost`) and hands the record
  over with `postMessage`; if that fails it copies the JSON to the clipboard. The
  record's rounds include `paishan` (the full wall) and its `md5`, so Mahjong Soul games
  get full walls too, and the first record verifies `importers/paishan.py`'s order.
  A `importers/majsoul.py` reads the decoded record (both the older `records` and the
  newer `actions` layouts). Risk: links shared with hidden names carry an obfuscated
  UUID; if the client can't fetch it, the bookmark says so.
- **One input box:** Analyze accepts a URL, a bare ID, or pasted data, and recognises
  which client it is from the shape (Tenhou `YYYYMMDDHHgm-xxxx-xxxx-xxxxxxxx`, Riichi City
  20 lowercase base-32 chars, Mahjong Soul `YYMMDD-uuid[_aNNN]`). On the website, when
  direct fetch is impossible, the guide for that client appears in place of the result.
- No user details are sent anywhere beyond the game ID itself, to the game's own site or
  to CityLogs.

### Repository link

A slim header on the website: "Mahjong Playground in your browser · Full version on
GitHub" linking to the repository, and an About note listing what the full version adds
(Mortal, training, tournaments, head-to-head results). The local app does not show it.

### Publishing

`.github/workflows/pages.yml`: on push to `main` (and manually), set up Python 3.13 and
the Pyodide cross-build environment (cached), build both wheels, run `site/build.py`,
and deploy with `actions/deploy-pages`. The owner has switched Pages to "GitHub
Actions". The site lives at `https://nielsendias.github.io/Mahjong-Python-Playground/`.

CI also gets a smoke test that loads the built site's Python in Pyodide under Node and
plays a short game, computes odds, and runs Analyze on a test log. That catches a
browser-only break (for example, a new thread pool) before it ships.

### Cheat flagging on the website

Constraint for the later analysis phases: every detector must run in Pyodide, i.e. pure
Python, numpy and the core, single-threaded, no torch at analysis time. Networks are
exported to numpy like the BC net. Precomputed baselines ship as data files. Each phase
lands on the website and in the local app together.

## Order of work (one PR each)

1. **API split and browser-safe core**: `web/api.py dispatch`, the two CMake changes,
   the Emscripten thread clamp, the serial path in `favour`, `Session.view(viewer)`.
   The local app behaves exactly as before.
2. **Import by game ID**: mjlog importer with seed walls, Riichi City fetch, Mahjong
   Soul bookmarklet + record importer (finished once the owner sends a first record),
   one input box in Analyze. Local app first; the website's guide lands with step 3.
3. **Website**: workers, transport, build script, Pages workflow, Node smoke test,
   results snapshot, header link. Play, odds, wall favour, Analyze, replays, Results
   (global).
4. **BC network seat** (numpy).
5. **Rooms** (built in #149). As built: guest seats are a seat kind, **Guest**, chosen in New
   game; one nobody sits in is played by the heuristic. Guests boot the website as usual
   (Results and Analyze run on their own page); only game requests go to the host. The
   commit check applies only when both pages are website builds (a local-app host has no
   commit to match), the protocol version always. The next round waits until every seated
   person has pressed Next round (the host can hand an idle guest to the bot). Drops are
   seen by a goodbye message on page close and a 4-second heartbeat (15 s of silence), as a
   data channel doesn't always report that the other side went away.
6. **Cheat-flagging phases**, as already planned in the Analyze design, under the
   constraint above.

## Left to the builder

- File names and layout under `site/`, worker message formats, the loading screen.
- How odds results stream (progressive display is welcome, not required).
- PeerJS version and how it is vendored (CDN pin is fine).
- The exact snapshot command.
- Whether the precomputed null and tables are separate files or one bundle.
