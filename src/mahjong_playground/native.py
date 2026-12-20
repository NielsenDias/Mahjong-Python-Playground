"""Optional C++ backend (#56, #57).

The C++ core lives in ``cpp/`` and is installed separately::

    pip install ./cpp        # builds the ``mahjong_core`` extension (needs a C++20 compiler)

It mirrors the Python engine exactly (same seeds, actions, masks, results and
observations; see tests/test_native.py). Hands are still scored by the ``mahjong``
library through a callback until the native scorer (#59) lands; scoring only runs for
complete hands, so it stays off the per-step path.

- :class:`NativeGame`: drop-in for :class:`~.game.Game` (``to_act`` / ``legal_actions`` /
  ``step``), returning round results as dicts.
Objects are not thread-safe: use one game/env per thread (or a lock).

- :class:`NativeVectorEnv`: drop-in for :class:`~.env.VectorEnv` (learner on every seat);
  stepping, encoding and masks run in C++ and write into numpy arrays without copies.
"""

from types import SimpleNamespace

import numpy as np

from .config import DEFAULT_RULES, RuleConfig
from .rewards import RewardConfig

try:
    import mahjong_core as _core
except ImportError:  # pragma: no cover - depends on the optional build
    _core = None

MASK64 = (1 << 64) - 1  # seeds are normalized like rng.SplitMix64
_MULTIPLE_RON = {"double": 0, "all": 1, "atamahane": 2}


def available() -> bool:
    return _core is not None


def _require():
    if _core is None:
        raise ImportError("the C++ core is not installed: pip install ./cpp")
    return _core


def make_rules(rules: RuleConfig = DEFAULT_RULES):
    core = _require()
    r = core.Rules()
    r.aka = rules.aka
    r.kuitan = rules.kuitan
    r.hanchan = rules.game_length == "hanchan"
    r.start_points = rules.start_points
    r.return_points = rules.return_points
    r.uma = list(rules.uma)
    r.multiple_ron = _MULTIPLE_RON[rules.multiple_ron]
    r.abortive_draws = rules.abortive_draws
    r.nagashi_mangan = rules.nagashi_mangan
    r.kiriage_mangan = rules.kiriage_mangan
    r.agari_yame = rules.agari_yame
    r.kokushi_chankan_ankan = rules.kokushi_chankan_ankan
    r.bust_ends_game = rules.bust_ends_game
    r.pao = rules.pao
    r.renhou = ("off", "mangan", "yakuman").index(rules.renhou)
    return r


_rule_views: dict = {}


def _score(closed, closed_aka, melds, win_type, win_red, is_tsumo, seat_wind, round_wind,
           dora, ura, honba, sticks, riichi, double_riichi, ippatsu, rinshan, chankan, haitei,
           houtei, tenhou, chiihou, aka, kuitan, kiriage, renhou=False,
           renhou_yakuman=False):  # fmt: skip
    """Library scorer callback (see :func:`use_library_scorer`): the Python engine's bridge."""
    from .scoring import evaluate

    key = (aka, kuitan, kiriage, renhou_yakuman)
    rules = _rule_views.get(key)
    if rules is None:
        rules = _rule_views[key] = SimpleNamespace(
            aka=aka, kuitan=kuitan, kiriage_mangan=kiriage,
            renhou="yakuman" if renhou_yakuman else "mangan")  # fmt: skip
    resp = evaluate(
        closed=closed, closed_aka=closed_aka, melds=melds, win_type=win_type, win_red=win_red,
        is_tsumo=is_tsumo, seat_wind=seat_wind, round_wind=round_wind, dora_indicators=dora,
        ura_indicators=ura, rules=rules, honba=honba, sticks=sticks, riichi=riichi,
        double_riichi=double_riichi, ippatsu=ippatsu, rinshan=rinshan, chankan=chankan,
        haitei=haitei, houtei=houtei, tenhou=tenhou, chiihou=chiihou, renhou=renhou,
    )  # fmt: skip
    if resp.error:
        return None
    c = resp.cost
    return (resp.han, resp.fu, c["main"], c["main_bonus"], c["additional"],
            c["additional_bonus"], c["kyoutaku_bonus"], c["total"], c.get("yaku_level", "") or "",
            [str(y) for y in resp.yaku])  # fmt: skip


def use_library_scorer(enable: bool = True) -> None:
    """Score hands with the `mahjong` library (via :func:`_score`) instead of the native
    C++ scorer (#59, the default). Process-wide; for debugging and cross-checks."""
    _require().set_scorer(_score if enable else None)


def score_hand(*args, **kwargs):
    """Native scorer with :func:`_score`'s signature: None or the 10-tuple."""
    return _require().score_hand(*args, **kwargs)


class NativeGame:
    """C++ :class:`~.game.Game`. ``step`` returns the round result dict when a round ends."""

    def __init__(self, rules: RuleConfig = DEFAULT_RULES, seed: int = 0, first_wall=None):
        core = _require()
        self.rules = rules
        self._g = core.Game(make_rules(rules), seed & MASK64, first_wall)

    def to_act(self) -> list[int]:
        return self._g.to_act()

    def legal_actions(self, p: int) -> int:
        return self._g.legal_actions(p)

    def step(self, p: int, action: int, validate: bool = True):
        if self._g.step(p, action, validate):
            return self._g.last_result
        return None

    def __getattr__(self, name):  # over, scores, ranking, final_points, history, state
        return getattr(self._g, name)


class NativeVectorEnv:
    """C++ :class:`~.env.VectorEnv`.

    ``bots``: number of seats per table (0-3, re-drawn at random every episode) played by
    the native heuristic bot (decision-identical to :class:`~.agents.HeuristicAgent`).
    Their decisions never surface: ``seat`` is always a learner seat, and ``bot_mask``
    (K, 4) says which seats are bots in the current episode. Rewards are still reported
    for all four seats.
    """

    def __init__(
        self,
        num_envs: int,
        rules: RuleConfig = DEFAULT_RULES,
        reward: RewardConfig | None = None,
        seed: int = 0,
        oracle: bool = False,
        episode: str = "game",
        bots: int = 0,
    ) -> None:
        core = _require()
        if episode not in ("game", "round"):
            raise ValueError(f"episode: {episode!r}")
        reward = reward or RewardConfig()
        self.num_envs = num_envs
        self._v = core.VecEnv(
            num_envs, make_rules(rules), seed & MASK64, oracle, episode == "round",
            reward.round_delta, reward.final_points,
            list(reward.placement) if reward.placement is not None else None, bots,
        )  # fmt: skip
        self.obs_size = self._v.obs_size
        # zero-copy views of the C++ buffers (valid for the lifetime of this object)
        self.obs = self._v.obs
        self.mask = self._v.mask
        self.seat = self._v.seat
        self.rewards = self._v.rewards
        self.done = self._v.done
        self.bot_mask = self._v.bot_mask

    @property
    def episodes(self) -> int:
        return self._v.episodes

    def reset(self):
        self._v.reset()
        return self.obs, self.mask, self.seat

    def step(self, actions):
        self._v.step(np.ascontiguousarray(actions, dtype=np.int64))
        return self.obs, self.mask, self.seat, self.rewards, self.done
