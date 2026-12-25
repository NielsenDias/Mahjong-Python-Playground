# The website (#129)

The playground on GitHub Pages: the local GUI's static files, run against Python in the
browser (Pyodide 0.29.5) and the C++ core compiled to WebAssembly. Published by
`.github/workflows/pages.yml` on every push to `main`.

| File | What |
|---|---|
| `build.py` | assembles `_site/`: static GUI files + config + `web.js` + `worker.js` + wheels + gzipped tables + results snapshot |
| `web.js` | transport: the GUI's `api()` goes to a game worker; odds split over 1–3 odds workers and merged; Analyze on an odds worker; loading screen, failure text, header link |
| `worker.js` | a Pyodide worker (`game` or `odds` role) calling `web/api.py` `dispatch` and `web/odds_job.py` |
| `smoke.mjs` | Node smoke test of the built site's Python side |
| `web.test.mjs` | unit tests of `web.js` with fake workers (`node --test site/web.test.mjs`) |
| `room.test.mjs` | unit tests of the rooms layer (`src/mahjong_playground/web/static/room.js`, #149) with an in-memory connection |
| `data/eloworld.json` | Elo World snapshot (`python -m mahjong_playground.web.snapshot eloworld/full site/data/eloworld.json`) |

Build and test locally (the core wheel needs the Pyodide toolchain, see
`docs/agents/workflows.md` "Build the core for the browser"):

```bash
pyodide build -o dist cpp                       # core wheel (wasm32)
uv build --wheel -o dist .                       # the playground package
curl -sL -o dist/mahjong-2.3.0-py3-none-any.whl "$(curl -s https://pypi.org/pypi/mahjong/2.3.0/json \
  | python -c 'import json,sys; print([u["url"] for u in json.load(sys.stdin)["urls"] if u["packagetype"]=="bdist_wheel"][0])')"
python -c "import mahjong_playground.tables"     # builds ~/.cache/mahjong_playground/tables_v3.pkl
python site/build.py --out _site --core-wheel dist/mahjong_playground_core-*.whl \
  --pkg-wheel dist/mahjong_playground-*.whl --mahjong-wheel dist/mahjong-2.3.0-py3-none-any.whl \
  --tables ~/.cache/mahjong_playground/tables_v3.pkl
npm install --no-save pyodide@0.29.5 && node site/smoke.mjs _site
python -m http.server -d _site 8000              # then open http://127.0.0.1:8000/
```

Website-only behaviour lives in Python behind `sys.platform == "emscripten"`: results from
the snapshot (no head-to-head), Tenhou fetched with a synchronous XHR from the worker,
Riichi City shows the CityLogs guide, network seats say "only in the downloadable app".
