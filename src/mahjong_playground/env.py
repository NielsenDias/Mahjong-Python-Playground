"""Learning environments: single env core and vectorized envs (#48, #51).

``MahjongEnv`` is a small turn-based core: ``current`` is the seat whose decision is
awaited, ``observe``/``action_mask`` give that seat's inputs, ``step(action)`` applies it.
Seats listed in ``opponents`` are played automatically by fixed agents, so the caller
only ever sees learner seats. In call windows several seats decide; they are asked one
after another (choices stay hidden until the window resolves, so order is irrelevant).

``VectorEnv`` runs K envs in lockstep with batched numpy buffers and auto-reset;
``SubprocVectorEnv`` splits them over worker processes. The PettingZoo wrapper lives in
:mod:`.pz`.
"""

import contextlib
import multiprocessing as mp

import numpy as np

from .actions import NUM_ACTIONS
from .agents import Agent
from .config import DEFAULT_RULES, RuleConfig
from .encode import Encoder
from .game import Game
from .observation import Observation
from .rewards import RewardConfig


def mask_to_array(mask: int, out: np.ndarray | None = None) -> np.ndarray:
    """Action-mask int -> bool array of length 81."""
    bits = np.unpackbits(np.frombuffer(mask.to_bytes(11, "little"), np.uint8), bitorder="little")[
        :NUM_ACTIONS
    ]
    if out is None:
        return bits.astype(bool)
    out[:] = bits
    return out


class MahjongEnv:
    """One game (or one round, ``episode="round"``) as a turn-based environment."""

    def __init__(
        self,
        rules: RuleConfig = DEFAULT_RULES,
        reward: RewardConfig | None = None,
        oracle: bool = False,
        episode: str = "game",
        opponents: list[Agent | None] | None = None,
    ) -> None:
        if episode not in ("game", "round"):
            raise ValueError(f"episode: {episode!r}")
        self.rules = rules
        self.reward = reward or RewardConfig()
        self.encoder = Encoder(oracle)
        self.episode = episode
        self.opponents = list(opponents) if opponents else [None, None, None, None]
        if len(self.opponents) != 4 or all(o is not None for o in self.opponents):
            raise ValueError("opponents: 4 entries, at least one None (learner) seat")
        self.game: Game | None = None
        self.done = True
        self.current = -1
        self.pending = [0.0, 0.0, 0.0, 0.0]  # rewards accumulated since the last step()

    @property
    def obs_size(self) -> int:
        return self.encoder.size

    def reset(self, seed: int = 0) -> None:
        self.game = Game(self.rules, seed)
        self.done = False
        self._obs = [Observation(self.game.state, p) for p in range(4)]
        for p, o in enumerate(self.opponents):
            if o is not None:
                o.reset(p, self.rules)
        self.pending = [0.0, 0.0, 0.0, 0.0]
        self._advance()

    def observe(self, seat: int, out: np.ndarray | None = None) -> np.ndarray:
        return self.encoder.encode(self.game.state, seat, out)

    def legal_mask(self, seat: int) -> int:
        return 0 if self.done else self.game.legal_actions(seat)

    def action_mask(self, seat: int, out: np.ndarray | None = None) -> np.ndarray:
        return mask_to_array(self.legal_mask(seat), out)

    def step(self, action: int, validate: bool = True) -> list[float]:
        """Apply ``action`` for ``current``; returns per-seat rewards since the last step."""
        if self.done:
            raise ValueError("episode is over; call reset()")
        self._apply(self.current, action, validate)
        self._advance()
        r = self.pending
        self.pending = [0.0, 0.0, 0.0, 0.0]
        return r

    # --- internals ------------------------------------------------------------------

    def _apply(self, p: int, a: int, validate: bool) -> None:
        g = self.game
        result = g.step(p, a, validate)
        if result is None:
            return
        rw = self.reward
        if self.episode == "round":
            r = rw.round_rewards(result)
            self.done = True
        else:
            r = rw.step_rewards(g, result)
            self.done = g.over
        pend = self.pending
        for q in range(4):
            pend[q] += r[q]

    def _advance(self) -> None:
        """Auto-play opponent seats until a learner seat must act or the episode ends."""
        g = self.game
        opp = self.opponents
        while not self.done:
            seats = g.to_act()
            for p in seats:
                if opp[p] is None:
                    self.current = p
                    return
            p = seats[0]
            mask = g.legal_actions(p)
            a = opp[p].act(self._obs[p], mask) if mask & (mask - 1) else mask.bit_length() - 1
            self._apply(p, a, False)
        self.current = -1


class VectorEnv:
    """K environments stepped in lockstep with batched buffers and auto-reset.

    ``reset()`` / ``step(actions)`` return ``(obs, mask, seat)`` for the seat that must
    act next in each env, plus on ``step``: ``rewards`` (K, 4) per seat and ``done`` (K,)
    (the env was reset afterwards; its row already shows the next game's first decision).
    Buffers are reused between calls: copy them if you keep them.
    """

    def __init__(
        self,
        num_envs: int,
        rules: RuleConfig = DEFAULT_RULES,
        reward: RewardConfig | None = None,
        seed: int = 0,
        oracle: bool = False,
        episode: str = "game",
        opponents_factory=None,
    ) -> None:
        self.num_envs = num_envs
        self.envs = [
            MahjongEnv(rules, reward, oracle, episode,
                       opponents_factory(i) if opponents_factory else None)
            for i in range(num_envs)
        ]  # fmt: skip
        self.obs_size = self.envs[0].obs_size
        self.obs = np.zeros((num_envs, self.obs_size), np.float32)
        self.mask = np.zeros((num_envs, NUM_ACTIONS), bool)
        self.seat = np.zeros(num_envs, np.int64)
        self.rewards = np.zeros((num_envs, 4), np.float32)
        self.done = np.zeros(num_envs, bool)
        self._seed = seed
        self.episodes = 0

    def _next_seed(self) -> int:
        s = self._seed
        self._seed += 1
        return s

    def _write(self, i: int) -> None:
        e = self.envs[i]
        p = e.current
        self.seat[i] = p
        e.observe(p, self.obs[i])
        e.action_mask(p, self.mask[i])

    def reset(self):
        for i, e in enumerate(self.envs):
            e.reset(self._next_seed())
            self._write(i)
        return self.obs, self.mask, self.seat

    def step(self, actions, validate: bool = False):
        rew = self.rewards
        done = self.done
        for i, e in enumerate(self.envs):
            r = e.step(int(actions[i]), validate)
            rew[i] = r
            done[i] = e.done
            if e.done:
                self.episodes += 1
                e.reset(self._next_seed())
            self._write(i)
        return self.obs, self.mask, self.seat, rew, done


# (name, dtype, trailing shape) of the buffers SubprocVectorEnv shares with its workers;
# "obs" has obs_size columns
_SHARED = (
    ("obs", np.float32, None),
    ("mask", np.bool_, (NUM_ACTIONS,)),
    ("seat", np.int64, ()),
    ("rewards", np.float32, (4,)),
    ("done", np.bool_, ()),
    ("actions", np.int64, ()),
)


def _views(raws: dict, num_envs: int, obs_size: int) -> dict:
    """numpy views of the shared buffers, one row per env."""
    out = {}
    for name, dtype, tail in _SHARED:
        shape = (num_envs, obs_size) if tail is None else (num_envs, *tail)
        out[name] = np.frombuffer(raws[name], dtype, int(np.prod(shape))).reshape(shape)
    return out


def _worker(conn, kwargs, raws, rows, obs_size) -> None:
    """One process of a :class:`SubprocVectorEnv`: its envs write straight into rows
    ``lo:hi`` of the shared buffers (``rows`` = lo, hi, total envs), so only a command and
    an "ok" cross the pipe (#75)."""
    venv = VectorEnv(**kwargs)
    lo, hi, total = rows
    v = {k: x[lo:hi] for k, x in _views(raws, total, obs_size).items()}
    venv.obs, venv.mask, venv.seat = v["obs"], v["mask"], v["seat"]
    venv.rewards, venv.done = v["rewards"], v["done"]
    actions = v["actions"]
    while True:
        cmd = conn.recv()
        try:
            if cmd == "reset":
                venv.reset()
            elif cmd == "step":
                venv.step(actions)
            elif cmd == "close":
                conn.close()
                return
            conn.send(None)
        except Exception as e:  # the parent raises it
            conn.send(f"{type(e).__name__}: {e}")


class SubprocVectorEnv:
    """Same interface as :class:`VectorEnv`, with envs split over worker processes.

    Observations, masks, seats, rewards, done flags and actions live in shared memory
    (#75): workers write their rows in place and the returned arrays are views of it, so
    nothing is pickled per step. As with :class:`VectorEnv`, the buffers are reused between
    calls: copy them if you keep them."""

    def __init__(self, num_envs: int, num_workers: int = 2, seed: int = 0, **kwargs) -> None:
        if num_envs % num_workers:
            raise ValueError("num_envs must be a multiple of num_workers")
        self.num_envs = num_envs
        per = num_envs // num_workers
        self.obs_size = Encoder(kwargs.get("oracle", False)).size
        ctx = mp.get_context("spawn")
        raws = {}
        for name, dtype, tail in _SHARED:
            n = num_envs * (self.obs_size if tail is None else int(np.prod(tail or (1,))))
            raws[name] = ctx.RawArray("b", n * np.dtype(dtype).itemsize)
        self._buf = _views(raws, num_envs, self.obs_size)
        self.conns = []
        self.procs = []
        for w in range(num_workers):
            parent, child = ctx.Pipe()
            # give each worker a disjoint seed range
            kw = dict(kwargs, num_envs=per, seed=seed + w * 1_000_000_007)
            rows = (w * per, (w + 1) * per, num_envs)
            proc = ctx.Process(target=_worker, args=(child, kw, raws, rows, self.obs_size),
                               daemon=True)  # fmt: skip
            proc.start()
            self.conns.append(parent)
            self.procs.append(proc)
        self.per = per

    def _run(self, cmd: str) -> None:
        for c in self.conns:
            c.send(cmd)
        errors = [e for e in (c.recv() for c in self.conns) if e is not None]
        if errors:
            raise RuntimeError(f"SubprocVectorEnv worker failed: {errors[0]}")

    def reset(self):
        self._run("reset")
        b = self._buf
        return b["obs"], b["mask"], b["seat"]

    def step(self, actions):
        b = self._buf
        b["actions"][:] = actions
        self._run("step")
        return b["obs"], b["mask"], b["seat"], b["rewards"], b["done"]

    def close(self) -> None:
        for c in self.conns:
            with contextlib.suppress(BrokenPipeError, OSError):
                c.send("close")
        for p in self.procs:
            p.join(timeout=5)

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()
