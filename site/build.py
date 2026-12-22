"""Assemble the static website in one folder (#129).

    python site/build.py --out _site --core-wheel dist/mahjong_playground_core-…wasm32.whl \
        --pkg-wheel dist/mahjong_playground-…whl --mahjong-wheel dist/mahjong-2.3.0-…whl \
        --tables ~/.cache/mahjong_playground/tables_v3.pkl

The site is the local GUI's static files plus a config script and the website transport
(``site/web.js``, ``site/worker.js``), the three wheels, the shanten tables (gzipped) and
the Elo World results snapshot (``site/data/eloworld.json``). Pyodide itself loads from the
jsDelivr CDN, pinned to the version the core wheel is built against.
"""

from __future__ import annotations

import argparse
import gzip
import json
import re
import shutil
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
STATIC = ROOT / "src" / "mahjong_playground" / "web" / "static"
PYODIDE = "0.29.5"
CDN = f"https://cdn.jsdelivr.net/pyodide/v{PYODIDE}/full/"
REPO = "https://github.com/NielsenDias/mahjong-playground"


def _tables_name() -> str:
    src = (ROOT / "src" / "mahjong_playground" / "tables.py").read_text()
    version = re.search(r"^CACHE_VERSION = (\d+)", src, re.M).group(1)
    return f"tables_v{version}.pkl"


#: left out of the website's copy of the package: networks trained on Tenhou games (Tenhou's
#: terms don't allow its logs in services that don't need Tenhou; the full app keeps them)
APP_ONLY = ("mahjong_playground/train/bc_houou.npz", "mahjong_playground/train/nets_app/")


def _strip_wheel(src: Path, dst: Path) -> None:
    """Copy a wheel without the ``APP_ONLY`` files (and their RECORD lines)."""
    import zipfile

    def dropped(name: str) -> bool:
        return name.startswith(APP_ONLY)

    with zipfile.ZipFile(src) as zin, zipfile.ZipFile(dst, "w", zipfile.ZIP_DEFLATED) as zout:
        for info in zin.infolist():
            if dropped(info.filename):
                continue
            data = zin.read(info)
            if info.filename.endswith(".dist-info/RECORD"):
                lines = data.decode().splitlines(keepends=True)
                data = "".join(x for x in lines if not dropped(x.split(",", 1)[0])).encode()
            zout.writestr(info, data)


def build(out: Path, core_wheel: Path, pkg_wheel: Path, mahjong_wheel: Path,
          tables: Path) -> None:  # fmt: skip
    out = Path(out)
    if out.exists():
        shutil.rmtree(out)
    shutil.copytree(STATIC, out)
    wheels = []
    for w in (mahjong_wheel, core_wheel):  # dependencies first
        shutil.copy2(w, out / Path(w).name)
        wheels.append(Path(w).name)
    _strip_wheel(Path(pkg_wheel), out / Path(pkg_wheel).name)
    wheels.append(Path(pkg_wheel).name)
    with open(tables, "rb") as src, gzip.open(out / "tables.pkl.gz", "wb", compresslevel=9) as dst:
        shutil.copyfileobj(src, dst)
    shutil.copy2(ROOT / "site" / "data" / "eloworld.json", out / "eloworld.json")
    for f in ("web.js", "worker.js"):
        shutil.copy2(ROOT / "site" / f, out / f)
    (out / ".nojekyll").write_text("")
    config = {"pyodide": CDN, "wheels": wheels, "tables": "tables.pkl.gz",
              "tablesName": _tables_name(), "repo": REPO}  # fmt: skip
    head = (f"<script>window.PLAYGROUND_WEB = {json.dumps(config)};</script>\n"
            '<script src="web.js"></script>\n')  # fmt: skip
    html = (out / "index.html").read_text(encoding="utf-8")
    first = html.index("<script src=")
    html = html[:first] + head + html[first:]
    html = html.replace("<title>", "<title>Web · ", 1)
    (out / "index.html").write_text(html, encoding="utf-8")


def main(argv=None) -> None:
    ap = argparse.ArgumentParser(description="Build the static website")
    ap.add_argument("--out", type=Path, default=Path("_site"))
    ap.add_argument("--core-wheel", type=Path, required=True)
    ap.add_argument("--pkg-wheel", type=Path, required=True)
    ap.add_argument("--mahjong-wheel", type=Path, required=True)
    ap.add_argument("--tables", type=Path, required=True)
    a = ap.parse_args(argv)
    build(a.out, a.core_wheel, a.pkg_wheel, a.mahjong_wheel, a.tables)
    print(f"site in {a.out}")


if __name__ == "__main__":
    main()
