"""Export a policy checkpoint to ``.npz`` for :mod:`.numpy_net` (needs torch).

    python -m mahjong_playground.train.export_npz runs/bc1/best.pt \\
        src/mahjong_playground/train/bc_houou.npz
"""

from __future__ import annotations

import argparse

import numpy as np

from .model import load_checkpoint


def export(ckpt: str, out: str) -> None:
    model, _ = load_checkpoint(ckpt)
    arrays = {k: v.detach().cpu().numpy().astype(np.float32)
              for k, v in model.state_dict().items()}  # fmt: skip
    cfg = model.cfg
    np.savez_compressed(out, **arrays, cfg_channels=cfg.channels, cfg_blocks=cfg.blocks,
                        cfg_hidden=cfg.hidden, cfg_oracle=cfg.oracle)  # fmt: skip


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(description="Export a policy checkpoint to .npz")
    ap.add_argument("ckpt")
    ap.add_argument("out")
    a = ap.parse_args(argv)
    export(a.ckpt, a.out)


if __name__ == "__main__":
    main()
