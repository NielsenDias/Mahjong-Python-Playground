"""Duplicate-match scheduling and a multi-process game runner.

Duplicate play: a table is replayed over the same seeds with the bots rotated through
the seats, so every bot sees every seat's tiles and the luck of the wall cancels out.

- :func:`pair_jobs`: head-to-head for every pair, seats ``A B A B`` and ``B A B A``.
- :func:`table_jobs`: random four-bot tables, all four rotations.

Results are appended to a JSONL file keyed by (seats, seed, rules), so re-running with
an extra bot only plays the new games.
"""

import hashlib
import json
import os
from collections.abc import Iterable
from concurrent.futures import ProcessPoolExecutor
from contextlib import ExitStack
from dataclasses import asdict
from itertools import combinations
from multiprocessing import get_context

from ..config import DEFAULT_RULES, RuleConfig
from ..rng import SplitMix64
from ..runner import Table
from ..stats import StatsTracker
from . import registry

Job = tuple[tuple[str, str, str, str], int]  # (seat names, seed)


def rules_key(rules: RuleConfig) -> str:
    blob = json.dumps(asdict(rules), sort_keys=True).encode()
    return hashlib.sha1(blob).hexdigest()[:10]


def job_key(job: Job, rk: str) -> str:
    seats, seed = job
    return f"{'|'.join(seats)}#{seed}#{rk}"


def pair_jobs(bots: list[str], seeds: Iterable[int]) -> list[Job]:
    seeds = list(seeds)
    jobs: list[Job] = []
    for a, b in combinations(bots, 2):
        for s in seeds:
            jobs.append(((a, b, a, b), s))
            jobs.append(((b, a, b, a), s))
    return jobs


def table_jobs(bots: list[str], tables: int, seed: int = 0) -> list[Job]:
    """``tables`` random 4-bot tables (distinct bots when possible) x 4 rotations."""
    if not bots:
        return []
    g = SplitMix64(seed)
    jobs: list[Job] = []
    for t in range(tables):
        pool = list(bots)
        g.shuffle(pool)
        four = (pool * 4)[:4]
        s = seed * 1_000_003 + t
        jobs.extend((tuple(four[r:] + four[:r]), s) for r in range(4))
    return jobs


def play_job(job: Job, rules: RuleConfig = DEFAULT_RULES) -> dict:
    """Play one game; returns a JSON-friendly record."""
    seats, seed = job
    agents = [registry.make(n, (seed * 4 + p) & 0xFFFFFFFF) for p, n in enumerate(seats)]
    tracker = StatsTracker(seats)
    t = Table(agents, rules, seed, tracker=tracker)
    t.play()
    rows = tracker.finish(t.game)
    return {
        "seats": list(seats),
        "seed": seed,
        "ranking": t.game.ranking,
        "points": [round(x, 3) for x in t.game.final_points],
        "stats": [
            {k: v for k, v in r.items() if k not in ("agent", "seat", "rank", "points")}
            for r in rows
        ],
    }


def _worker(args: tuple[Job, RuleConfig]) -> dict:
    return play_job(*args)


def load_records(path: str) -> dict[str, dict]:
    out: dict[str, dict] = {}
    if os.path.exists(path):
        with open(path) as f:
            for line in f:
                try:
                    rec = json.loads(line)
                except json.JSONDecodeError:
                    continue  # blank or torn line from an interrupted run
                out[rec["key"]] = rec
    return out


def cached_keys(path: str) -> set[str]:
    """Keys in a JSONL cache without keeping the records."""
    out: set[str] = set()
    if os.path.exists(path):
        with open(path) as f:
            for line in f:
                i = line.rfind('"key": "')
                j = line.find('"', i + 8) if i >= 0 else -1
                # a torn line from an interrupted run is not done: it gets replayed
                if j >= 0 and line.rstrip().endswith("}"):
                    out.add(line[i + 8 : j])
    return out


def iter_records(path: str, keys: set[str] | None = None):
    """Stream records from a JSONL cache, optionally only those with ``keys``."""
    seen: set[str] = set()
    with open(path) as f:
        for line in f:
            if not line.strip():
                continue
            try:
                rec = json.loads(line)
            except json.JSONDecodeError:
                continue  # torn line from an interrupted run
            k = rec["key"]
            if (keys is None or k in keys) and k not in seen:
                seen.add(k)
                yield rec


def run(
    jobs: list[Job],
    rules: RuleConfig = DEFAULT_RULES,
    workers: int | None = None,
    cache: str | None = None,
    progress=None,
    keep: bool = True,
) -> list[dict]:
    """Play every job (skipping cached ones) and return the records for ``jobs``.

    ``workers``: processes (default ``min(8, cpu_count - 1)``; 1 = in-process).
    ``progress(done, total)``: optional callback.
    ``keep=False`` (needs ``cache``) only plays and appends: returns ``[]`` and never
    holds the records in memory; read them back with :func:`iter_records`.
    """
    rk = rules_key(rules)
    if keep:
        done = load_records(cache) if cache else {}
    else:
        if not cache:
            raise ValueError("keep=False needs a cache file")
        done = dict.fromkeys(cached_keys(cache))
    keys = [job_key(j, rk) for j in jobs]
    todo = [(j, k) for j, k in zip(jobs, keys, strict=True) if k not in done]
    todo = list({k: (j, k) for j, k in todo}.values())  # dedupe
    total = len(todo)
    if workers is None:
        workers = max(1, min(8, (os.cpu_count() or 2) - 1))
    with ExitStack() as stack:
        sink = stack.enter_context(open(cache, "a+")) if cache else None
        if sink and sink.tell():
            sink.seek(sink.tell() - 1)
            if sink.read(1) != "\n":  # an interrupted run left a torn line
                sink.write("\n")
        results: Iterable[dict]
        if workers <= 1 or total < 8:
            results = (play_job(j, rules) for j, _ in todo)
        else:
            pool = stack.enter_context(
                ProcessPoolExecutor(workers, mp_context=get_context("spawn"))
            )
            chunk = max(1, min(16, total // (workers * 8)))
            results = pool.map(_worker, [(j, rules) for j, _ in todo], chunksize=chunk)
        for n, ((_, k), rec) in enumerate(zip(todo, results, strict=True), 1):
            rec["key"] = k
            done[k] = rec if keep else None
            if sink:
                sink.write(json.dumps(rec) + "\n")
                if n % 64 == 0:
                    sink.flush()
            if progress:
                progress(n, total)
    return [done[k] for k in dict.fromkeys(keys)] if keep else []
