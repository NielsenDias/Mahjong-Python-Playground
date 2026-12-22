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
    import zipfile

    with zipfile.ZipFile(wheels["mahjong_playground-0.1.0-py3-none-any.whl"], "w") as z:
        z.writestr("mahjong_playground/__init__.py", "")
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


def test_website_wheel_leaves_out_tenhou_trained_networks(tmp_path):
    import zipfile

    b = _build_module()
    keep = ["mahjong_playground/__init__.py", "mahjong_playground/train/nets/shape-mid.npz",
            "mahjong_playground/train/numpy_net.py"]  # fmt: skip
    drop = ["mahjong_playground/train/bc_houou.npz",
            "mahjong_playground/train/nets_app/style-caller.npz"]  # fmt: skip
    record = "mahjong_playground-0.1.0.dist-info/RECORD"
    src = tmp_path / "mahjong_playground-0.1.0-py3-none-any.whl"
    with zipfile.ZipFile(src, "w") as z:
        for n in keep + drop:
            z.writestr(n, "x")
        z.writestr(record, "".join(f"{n},sha256=abc,1\n" for n in keep + drop) + f"{record},,\n")
    files = {}
    for name in ("core-0.1.0-cp313-cp313-pyemscripten_2025_0_wasm32.whl",
                 "mahjong-2.3.0-py3-none-any.whl", "tables_v3.pkl"):  # fmt: skip
        files[name] = tmp_path / name
        files[name].write_bytes(b"x")
    out = tmp_path / "_site"
    b.build(out, core_wheel=files[list(files)[0]], pkg_wheel=src,
            mahjong_wheel=files[list(files)[1]], tables=files[list(files)[2]])  # fmt: skip
    with zipfile.ZipFile(out / src.name) as z:
        names = set(z.namelist())
        rec = z.read(record).decode()
    assert set(keep) <= names and not set(drop) & names
    assert all(n not in rec for n in drop) and keep[1] in rec
