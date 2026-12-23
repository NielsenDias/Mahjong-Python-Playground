"""Bot registry: every playable bot by name, with a tier and a one-line description.

    @register("random", tier=1, desc="Any legal action; always takes a win")
    def _random(seed):
        return RandomAgent(seed)

Factories take a seed and return a fresh :class:`~mahjong_playground.agents.Agent`.
Workers re-create bots by name, so a registered factory must be importable (module level).
"""

from collections.abc import Callable
from dataclasses import dataclass

from ..agents import Agent, HeuristicAgent, RandomAgent, RuleBasedAgent


@dataclass(frozen=True, slots=True)
class BotSpec:
    name: str
    factory: Callable[[int], Agent]
    tier: int
    desc: str


BOTS: dict[str, BotSpec] = {}


def register(name: str, tier: int, desc: str):
    def deco(factory: Callable[[int], Agent]):
        if name in BOTS:
            raise ValueError(f"bot {name!r} registered twice")
        BOTS[name] = BotSpec(name, factory, tier, desc)
        return factory

    return deco


def make(name: str, seed: int = 0) -> Agent:
    """A fresh bot; its ``name`` is set to the registry name.

    ``ckpt:PATH`` (or ``ckpt:PATH?sample``) loads a trained network (needs torch).
    ``mortal:PATH`` seats Mortal with that checkpoint (see :mod:`..mjai_bots`).
    ``net:NAME`` is a packaged numpy network (``train/nets/NAME.npz``) or an ``.npz`` path.
    """
    if name.startswith("net:"):
        from ..train.numpy_net import net_agent

        return net_agent(name[4:], seed)
    if name.startswith("mortal:"):
        from ..mjai_bots import mortal_agent

        return mortal_agent(name[7:], name)
    if name.startswith("ckpt:"):
        from ..train.agent import load_agent

        agent = load_agent(name[5:], seed)
        agent.name = name
        return agent
    try:
        spec = BOTS[name]
    except KeyError:
        raise KeyError(f"unknown bot {name!r}; known: {', '.join(sorted(BOTS))}") from None
    agent = spec.factory(seed)
    agent.name = name
    return agent


def resolve(names: str | list[str]) -> list[str]:
    """Expand a comma list / ``all`` / ``tierN`` / ``nets`` (the packaged numpy networks)
    selectors into registry names."""
    if isinstance(names, str):
        names = [n.strip() for n in names.split(",") if n.strip()]
    out: list[str] = []
    for n in names:
        if n == "all":
            sel = list(BOTS)
        elif n.startswith("tier") and n[4:].isdigit():
            sel = [b for b, s in BOTS.items() if s.tier == int(n[4:])]
        elif n == "nets":
            from ..train.numpy_net import packaged_nets

            sel = packaged_nets()
        elif n in BOTS or n.startswith(("ckpt:", "mortal:", "net:")):
            sel = [n]
        else:
            raise KeyError(f"unknown bot {n!r}; known: {', '.join(sorted(BOTS))}")
        out += [b for b in sel if b not in out]
    return out


# --- built-in bots ----------------------------------------------------------------------


@register("random", 1, "Any legal action; always takes a win")
def _random(seed: int) -> Agent:
    return RandomAgent(seed)


@register("tsumogiri", 1, "Throws whatever it just drew")
def _tsumogiri(seed: int) -> Agent:
    return RuleBasedAgent(tsumogiri=True, seed=seed)


@register("caller", 1, "Calls everything, dumps non-honors at random")
def _caller(seed: int) -> Agent:
    return RuleBasedAgent("both", "honors", seed=seed)


@register("heuristic", 2, "Shanten + ukeire efficiency with basic riichi defense")
def _heuristic(seed: int) -> Agent:
    return HeuristicAgent()
