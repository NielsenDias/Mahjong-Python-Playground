"""The website's build script assembles a static site (#129)."""

import importlib.util
from pathlib import Path

ROOT = Path(__file__).parents[1]


def _build_module():
    spec = importlib.util.spec_from_file_location("site_build", ROOT / "site" / "build.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_build_layout(tmp_path):
    b = _build_module()
    wheels = {}
    for name in ("mahjong_playground_core-0.1.0-cp313-cp313-pyemscripten_2025_0_wasm32.whl",
                 "mahjong_playground-0.1.0-py3-none-any.whl", "mahjong-2.3.0-py3-none-any.whl",
                 "tables_v3.pkl"):  # fmt: skip
        p = tmp_path / name
        p.write_bytes(b"x")
        wheels[name] = p
    out = tmp_path / "_site"
    names = list(wheels)
    b.build(out, core_wheel=wheels[names[0]], pkg_wheel=wheels[names[1]],
            mahjong_wheel=wheels[names[2]], tables=wheels[names[3]])  # fmt: skip
    html = (out / "index.html").read_text()
    cfg, web = html.index("PLAYGROUND_WEB"), html.index('src="web.js"')
    app = html.index('src="app.js"')
    assert cfg < web < app and html.index('src="web.js"') < html.index('src="results.js"')
    assert "https://cdn.jsdelivr.net/pyodide/v0.29.5/full/" in html
    assert "github.com/NielsenDias/mahjong-playground" in html
    assert (out / "tables.pkl.gz").exists() and not (out / names[3]).exists()
    for f in (*names[:3], "web.js", "worker.js", "eloworld.json", ".nojekyll", "app.js",
              "style.css", "tiles/Man1.svg", "majsoul-capture.user.js"):  # fmt: skip
        assert (out / f).exists(), f
    for n in names[:3]:
        assert n in html  # listed in the config


def test_website_wheel_is_the_package_as_built(tmp_path):
    # the Houou networks ship on the website too (owner decision 2026-12-22)
    b = _build_module()
    files = {}
    for name in ("core-0.1.0-cp313-cp313-pyemscripten_2025_0_wasm32.whl",
                 "mahjong_playground-0.1.0-py3-none-any.whl",
                 "mahjong-2.3.0-py3-none-any.whl", "tables_v3.pkl"):  # fmt: skip
        files[name] = tmp_path / name
        files[name].write_bytes(name.encode())
    n = list(files)
    out = tmp_path / "_site"
    b.build(out, core_wheel=files[n[0]], pkg_wheel=files[n[1]], mahjong_wheel=files[n[2]],
            tables=files[n[3]])  # fmt: skip
    assert (out / n[1]).read_bytes() == files[n[1]].read_bytes()
