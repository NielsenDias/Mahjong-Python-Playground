"""PettingZoo AEC environment (#48). Requires the ``rl`` extra (pettingzoo, gymnasium).

    from mahjong_playground.pz import env
    e = env()
    e.reset(seed=0)
    for agent in e.agent_iter():
        obs, reward, term, trunc, info = e.last()
        action = None if term or trunc else policy(obs["observation"], obs["action_mask"])
        e.step(action)

Observations are dicts ``{"observation": float32[obs_size], "action_mask": int8[81]}``
(see :mod:`.encode`). Call windows are handled sequentially: every seat that may react
is selected in turn and its choice stays hidden until all have answered.
"""

import numpy as np
from gymnasium import spaces
from pettingzoo import AECEnv

from .actions import NUM_ACTIONS
from .config import DEFAULT_RULES, RuleConfig
from .env import MahjongEnv
from .rewards import RewardConfig

AGENTS = ["player_0", "player_1", "player_2", "player_3"]


class MahjongAECEnv(AECEnv):
    metadata = {"name": "riichi_mahjong_v0", "render_modes": ["ansi"], "is_parallelizable": False}

    def __init__(
        self,
        rules: RuleConfig = DEFAULT_RULES,
        reward: RewardConfig | None = None,
        oracle: bool = False,
        episode: str = "game",
        render_mode: str | None = None,
    ) -> None:
        super().__init__()
        self.core = MahjongEnv(rules, reward, oracle, episode)
        self.render_mode = render_mode
        self.possible_agents = list(AGENTS)
        n = self.core.obs_size
        obs_space = spaces.Dict({
            "observation": spaces.Box(-5.0, 5.0, (n,), np.float32),
            "action_mask": spaces.Box(0, 1, (NUM_ACTIONS,), np.int8),
        })  # fmt: skip
        self.observation_spaces = {a: obs_space for a in AGENTS}
        self.action_spaces = {a: spaces.Discrete(NUM_ACTIONS) for a in AGENTS}
        self._seed = None

    def observation_space(self, agent):
        return self.observation_spaces[agent]

    def action_space(self, agent):
        return self.action_spaces[agent]

    def observe(self, agent):
        p = AGENTS.index(agent)
        core = self.core
        return {
            "observation": core.observe(p),
            "action_mask": core.action_mask(p).astype(np.int8),
        }

    def reset(self, seed=None, options=None):
        if seed is not None:
            self._seed = seed
        elif self._seed is None:
            self._seed = int(np.random.SeedSequence().generate_state(1)[0])
        else:
            self._seed += 1
        self.core.reset(self._seed)
        self.agents = list(AGENTS)
        self.rewards = {a: 0.0 for a in AGENTS}
        self._cumulative_rewards = {a: 0.0 for a in AGENTS}
        self.terminations = {a: False for a in AGENTS}
        self.truncations = {a: False for a in AGENTS}
        self.infos = {a: {} for a in AGENTS}
        self.agent_selection = AGENTS[self.core.current]

    def step(self, action):
        agent = self.agent_selection
        if self.terminations[agent] or self.truncations[agent]:
            self._was_dead_step(action)
            return
        self._cumulative_rewards[agent] = 0.0
        r = self.core.step(int(action))
        for p, a in enumerate(AGENTS):
            self.rewards[a] = float(r[p])
        if self.core.done:
            for a in AGENTS:
                self.terminations[a] = True
            g = self.core.game
            for p, a in enumerate(AGENTS):
                self.infos[a] = {
                    "scores": list(g.scores),
                    "rank": g.ranking.index(p) if g.over else -1,
                }
            self.agent_selection = agent
        else:
            self.agent_selection = AGENTS[self.core.current]
        self._accumulate_rewards()

    def render(self):
        if self.render_mode == "ansi":
            from .tui import render

            return render(self.core.game.state, 0, reveal=True)
        return None

    def close(self):
        pass


def env(**kwargs) -> MahjongAECEnv:
    return MahjongAECEnv(**kwargs)
