"""Performance-oriented game engine (#22, #23, #24, #27).

One round of 4-player Riichi as an explicit state machine driven by
``step(player, action)``. See docs/architecture.md for the design.

Implemented so far: deal, draw, discard (incl. red fives), tsumo, ron with the
simultaneous call window, exhaustive draw. Chi/pon/kan/riichi, furiten, yaku checks,
scoring and round progression arrive in M2 through the same action space.
"""

from .actions import (
    DISCARD_AKA,
    FIVES,
    PASS,
    RON,
    TSUMO,
)
from .config import DEFAULT_RULES, RuleConfig
from .hand import TYPE_SUIT, TYPE_WEIGHT, is_agari
from .rng import SplitMix64
from .tiles import RED_FIVE_IDS

# --- wall layout --------------------------------------------------------------
# wall[0:52]    initial hands, 13 per seat (seat p gets wall[13p : 13p + 13])
# wall[52:122]  live wall, drawn in order (first draw is the dealer's 14th tile)
# wall[122:136] dead wall: 122..125 rinshan, 126/128/.. dora indicators, 127/129/.. ura
HAND_SIZE = 13
LIVE_START = 52
DEAD_START = 122
RINSHAN = (122, 123, 124, 125)
DORA_INDICATORS = (126, 128, 130, 132, 134)
URA_INDICATORS = (127, 129, 131, 133, 135)
RED_IDS = RED_FIVE_IDS  # copy 0 of 5m / 5p / 5s

# --- phases ---------------------------------------------------------------------
SELF = 0  # current player acts on their own 14-tile hand
CALL = 1  # players react to a discard (simultaneous decisions)
ROUND_END = 2

# --- discard flags (packed into discard entries: type | flags) -----------------
F_RED = 1 << 6
F_TSUMOGIRI = 1 << 7
F_RIICHI = 1 << 8
F_CALLED = 1 << 9

_BIT = tuple(1 << t for t in range(34))
_RED_OF_TYPE = {4: 0, 13: 1, 22: 2}


class RoundResult:
    __slots__ = ("kind", "winners", "loser", "win_tile")

    def __init__(self, kind: str, winners=(), loser: int = -1, win_tile: int = -1) -> None:
        self.kind = kind  # "tsumo" | "ron" | "ryuukyoku"
        self.winners = tuple(winners)
        self.loser = loser
        self.win_tile = win_tile  # tile type

    def __repr__(self) -> str:
        return (
            f"RoundResult({self.kind!r}, winners={self.winners}, "
            f"loser={self.loser}, win_tile={self.win_tile})"
        )

    def __eq__(self, other) -> bool:
        return isinstance(other, RoundResult) and (
            self.kind,
            self.winners,
            self.loser,
            self.win_tile,
        ) == (other.kind, other.winners, other.loser, other.win_tile)


class GameState:
    __slots__ = (
        "rules", "rng", "wall", "live_pos", "live_end", "num_dora",
        "counts", "keys", "present", "aka", "drawn", "discards", "melds",
        "dealer", "turn", "phase", "last_discard", "last_discarder",
        "call_masks", "call_choices", "pending", "result",
    )  # fmt: skip

    def __init__(self, rules: RuleConfig = DEFAULT_RULES, seed: int = 0) -> None:
        self.rules = rules
        self.rng = SplitMix64(seed)
        self.wall: list[int] = []
        self.phase = ROUND_END
        self.result: RoundResult | None = None

    # --- setup ------------------------------------------------------------------

    def new_round(self, wall: list[int] | None = None, dealer: int = 0) -> None:
        """Shuffle (from the game RNG) or use ``wall`` (permutation of 0..135), then deal."""
        if wall is None:
            wall = list(range(136))
            self.rng.shuffle(wall)
        elif len(wall) != 136 or set(wall) != set(range(136)):
            raise ValueError("wall must be a permutation of 0..135")
        self.wall = wall  # never mutated after this point (shared by clones)
        self.live_pos = LIVE_START
        self.live_end = DEAD_START
        self.num_dora = 1
        aka_on = self.rules.aka
        self.counts = []
        self.keys = []
        self.present = []
        self.aka = []
        for p in range(4):
            c = [0] * 34
            k = [0, 0, 0, 0]
            pres = 0
            red = 0
            for tid in wall[HAND_SIZE * p : HAND_SIZE * (p + 1)]:
                t = tid >> 2
                c[t] += 1
                k[TYPE_SUIT[t]] += TYPE_WEIGHT[t]
                pres |= _BIT[t]
                if aka_on and tid in RED_IDS:
                    red |= 1 << RED_IDS.index(tid)
            self.counts.append(c)
            self.keys.append(k)
            self.present.append(pres)
            self.aka.append(red)
        self.drawn = [-1, -1, -1, -1]
        self.discards = [[], [], [], []]
        self.melds = [[], [], [], []]
        self.dealer = dealer
        self.turn = dealer
        self.last_discard = -1
        self.last_discarder = -1
        self.call_masks = [0, 0, 0, 0]
        self.call_choices = [-1, -1, -1, -1]
        self.pending = 0  # bitmask of players that still must answer in CALL
        self.result = None
        self._draw(dealer)

    # --- tile movement (hot path) -------------------------------------------------

    def _add(self, p: int, tid: int) -> None:
        t = tid >> 2
        c = self.counts[p]
        c[t] += 1
        self.keys[p][TYPE_SUIT[t]] += TYPE_WEIGHT[t]
        self.present[p] |= _BIT[t]
        if tid in RED_IDS and self.rules.aka:
            self.aka[p] |= 1 << RED_IDS.index(tid)

    def _draw(self, p: int) -> None:
        tid = self.wall[self.live_pos]
        self.live_pos += 1
        self._add(p, tid)
        self.drawn[p] = tid
        self.turn = p
        self.phase = SELF

    # --- queries ------------------------------------------------------------------

    @property
    def tiles_left(self) -> int:
        return self.live_end - self.live_pos

    @property
    def dora_indicators(self) -> list[int]:
        return [self.wall[i] for i in DORA_INDICATORS[: self.num_dora]]

    def to_act(self) -> list[int]:
        """Players whose decision the engine is waiting for."""
        if self.phase == SELF:
            return [self.turn]
        if self.phase == CALL:
            return [p for p in range(4) if self.pending >> p & 1]
        return []

    def legal_actions(self, p: int) -> int:
        """Bitmask of legal actions for player ``p`` (pure)."""
        phase = self.phase
        if phase == SELF:
            if p != self.turn:
                return 0
            m = self.present[p]
            red = self.aka[p]
            if red:
                c = self.counts[p]
                for s in range(3):
                    if red >> s & 1:
                        m |= 1 << (DISCARD_AKA + s)
                        if c[FIVES[s]] == 1:  # the only 5 held is the red one
                            m &= ~_BIT[FIVES[s]]
            if is_agari(self.counts[p], self.keys[p], not self.melds[p]):
                m |= 1 << TSUMO
            return m
        if phase == CALL:
            return self.call_masks[p] if self.pending >> p & 1 else 0
        return 0

    # --- transitions ----------------------------------------------------------------

    def step(self, p: int, action: int, validate: bool = True) -> None:
        """Apply ``action`` for player ``p``. ``validate=False`` skips the legality check
        for callers that already sample from ``legal_actions`` (training loops)."""
        if validate and not (self.legal_actions(p) >> action & 1):
            raise ValueError(f"illegal action {action} for player {p} in phase {self.phase}")
        if self.phase == SELF:
            if action < 37:
                self._discard(p, action)
            elif action == TSUMO:
                self._end(RoundResult("tsumo", (p,), -1, self.drawn[p] >> 2))
            else:  # pragma: no cover - masks never allow it yet
                raise NotImplementedError(action)
        else:
            self.call_choices[p] = action
            self.pending &= ~(1 << p)
            if not self.pending:
                self._resolve_calls()

    def _discard(self, p: int, action: int) -> None:
        if action >= DISCARD_AKA:
            s = action - DISCARD_AKA
            t = FIVES[s]
            red = True
        else:
            t = action
            red = False
        c = self.counts[p]
        c[t] -= 1
        self.keys[p][TYPE_SUIT[t]] -= TYPE_WEIGHT[t]
        if not c[t]:
            self.present[p] &= ~_BIT[t]
        if red:
            self.aka[p] &= ~(1 << s)
        drawn = self.drawn[p]
        flags = t
        if red:
            flags |= F_RED
        if drawn >= 0 and drawn >> 2 == t and (drawn in RED_IDS and self.rules.aka) == red:
            flags |= F_TSUMOGIRI
        self.drawn[p] = -1
        self.discards[p].append(flags)
        self.last_discard = flags
        self.last_discarder = p

        # call window: only ron for now (chi/pon/kan in M2)
        pending = 0
        bit = TYPE_SUIT[t]
        w = TYPE_WEIGHT[t]
        for q in range(4):
            if q == p:
                continue
            k = self.keys[q]
            cq = self.counts[q]
            k[bit] += w
            cq[t] += 1
            win = is_agari(cq, k, not self.melds[q])
            cq[t] -= 1
            k[bit] -= w
            if win:
                self.call_masks[q] = (1 << RON) | (1 << PASS)
                self.call_choices[q] = -1
                pending |= 1 << q
            else:
                self.call_masks[q] = 0
        if pending:
            self.pending = pending
            self.phase = CALL
        else:
            self._next_turn()

    def _resolve_calls(self) -> None:
        p = self.last_discarder
        # priority by seat order after the discarder
        rons = [q for q in ((p + 1) % 4, (p + 2) % 4, (p + 3) % 4) if self.call_choices[q] == RON]
        for q in range(4):
            self.call_masks[q] = 0
        if rons:
            mode = self.rules.multiple_ron
            if mode == "atamahane":
                rons = rons[:1]
            elif mode == "double" and len(rons) == 3:
                self._end(RoundResult("ryuukyoku_sanchahou"))
                return
            self._end(RoundResult("ron", rons, p, self.last_discard & 63))
            return
        self._next_turn()

    def _next_turn(self) -> None:
        if self.live_pos >= self.live_end:
            self._end(RoundResult("ryuukyoku"))
        else:
            self._draw((self.last_discarder + 1) % 4)

    def _end(self, result: RoundResult) -> None:
        self.result = result
        self.phase = ROUND_END
        self.pending = 0

    # --- copying ------------------------------------------------------------------

    def clone(self) -> "GameState":
        """Independent copy for search/rollouts. The wall is immutable and shared."""
        n = GameState.__new__(GameState)
        n.rules = self.rules
        n.rng = SplitMix64(0)
        n.rng.state = self.rng.state
        n.wall = self.wall
        n.live_pos = self.live_pos
        n.live_end = self.live_end
        n.num_dora = self.num_dora
        n.counts = [c[:] for c in self.counts]
        n.keys = [k[:] for k in self.keys]
        n.present = self.present[:]
        n.aka = self.aka[:]
        n.drawn = self.drawn[:]
        n.discards = [d[:] for d in self.discards]
        n.melds = [m[:] for m in self.melds]
        n.dealer = self.dealer
        n.turn = self.turn
        n.phase = self.phase
        n.last_discard = self.last_discard
        n.last_discarder = self.last_discarder
        n.call_masks = self.call_masks[:]
        n.call_choices = self.call_choices[:]
        n.pending = self.pending
        n.result = self.result  # immutable once set
        return n
