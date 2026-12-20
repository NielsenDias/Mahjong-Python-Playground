"""Bot arena: registry, duplicate matches, ratings and reports (#79, #84).

mahjong-eloworld --bots all --seeds 8 -o results/
"""

from . import bots  # noqa: F401  (registers the Elo World bots)
from .match import pair_jobs, play_job, run, table_jobs
from .rating import bradley_terry, matrix, pairwise, ratings
from .registry import BOTS, BotSpec, make, register, resolve
from .report import html_report, summarize, text_table

__all__ = ["BOTS", "BotSpec", "bradley_terry", "html_report", "make", "matrix", "pair_jobs",
           "pairwise", "play_job", "ratings", "register", "resolve", "run", "summarize",
           "table_jobs", "text_table"]  # fmt: skip
