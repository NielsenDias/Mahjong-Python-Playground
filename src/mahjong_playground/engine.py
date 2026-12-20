"""Performance-oriented game engine: one round of 4-player Riichi (#22-#24, #27, M2 rules).

An explicit state machine driven by ``step(player, action)``. See docs/architecture.md.
Multi-round games (dealer rotation, honba, game end) live in :mod:`.game`.

Rules: draw/discard with red fives, chi/pon/daiminkan/ankan/shouminkan with kuikae,
rinshan draws and kan dora, call priority, riichi (deposit, ippatsu, double riichi,
locked hand, ankan only if waits are unchanged), furiten (permanent, temporary,
riichi), tsumo/ron with yaku checks and scoring, exhaustive draw with noten payments
and nagashi mangan, and abortive draws (kyuushu kyuuhai, suufon renda, suucha riichi,
suukaikan, sanchahou).
"""

from .actions import (
    CHI_HIGH,
    CHI_LOW,
    CHI_MID,
    DAIMINKAN,
    DISCARD_AKA,
    FIVES,
    KYUUSHU,
    PASS,
    PON,
    RIICHI,
    RON,
    SELF_KAN,
    TSUMO,
)
from .config import DEFAULT_RULES, RuleConfig
from .hand import TYPE_SUIT, TYPE_WEIGHT, is_agari, is_kokushi, shanten, waits
from .rng import SplitMix64
from .scoring import ANKAN, CHI, SHOUMINKAN, evaluate
from .scoring import DAIMINKAN as M_DAIMINKAN
from .scoring import PON as M_PON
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
SELF = 0  # current player acts on their own hand (after a draw or a call)
CALL = 1  # players react to a discard / added kan (simultaneous decisions)
ROUND_END = 2

# call windows
W_DISCARD = 0
W_CHANKAN = 1  # shouminkan: any winning hand may rob it
W_CHANKAN_ANKAN = 2  # ankan: only kokushi may rob it

# --- discard flags (packed into discard entries: type | flags) -----------------
F_RED = 1 << 6
F_TSUMOGIRI = 1 << 7
F_RIICHI = 1 << 8
F_CALLED = 1 << 9

WIN_KINDS = ("tsumo", "ron")
ABORTIVE_KINDS = ("kyuushu", "suufon_renda", "suucha_riichi", "suukaikan", "sanchahou")

_BIT = tuple(1 << t for t in range(34))
_YAOCHUU = (0, 8, 9, 17, 18, 26, 27, 28, 29, 30, 31, 32, 33)
_YAOCHUU_MASK = sum(_BIT[t] for t in _YAOCHUU)
_ALL_DISCARDS = (1 << 37) - 1


def _popcount(x: int) -> int:
    return bin(x).count("1")


class RoundResult:
    __slots__ = ("kind", "winners", "loser", "win_tile", "deltas", "hands", "tenpai", "renchan")

    def __init__(
        self,
        kind: str,
        winners=(),
        loser: int = -1,
        win_tile: int = -1,
        deltas=(0, 0, 0, 0),
        hands=(),
        tenpai=(),
        renchan: bool = False,
    ) -> None:
        self.kind = kind  # "tsumo" | "ron" | "ryuukyoku" | "nagashi_mangan" | ABORTIVE_KINDS
        self.winners = tuple(winners)
        self.loser = loser
        self.win_tile = win_tile  # tile type
        self.deltas = tuple(deltas)  # score change per seat (incl. riichi sticks won)
        self.hands = tuple(hands)  # per winner: dict(han, fu, yaku, cost, yaku_level)
        self.tenpai = tuple(tenpai)  # seats in tenpai at an exhaustive draw
        self.renchan = renchan  # dealer keeps the seat

    def __repr__(self) -> str:
        return (
            f"RoundResult({self.kind!r}, winners={self.winners}, loser={self.loser}, "
            f"win_tile={self.win_tile}, deltas={self.deltas})"
        )

    def __eq__(self, other) -> bool:
        return isinstance(other, RoundResult) and all(
            getattr(self, k) == getattr(other, k) for k in self.__slots__ if k != "hands"
        )


class GameState:
    __slots__ = (
        "rules", "rng", "wall", "live_pos", "live_end", "num_dora", "pending_dora",
        "counts", "keys", "present", "aka", "drawn", "discards", "discarded_types",
        "melds", "open_melds", "kans", "kan_owners",
        "dealer", "round_wind", "scores", "honba", "sticks",
        "turn", "phase", "last_discard", "last_discarder", "window", "window_tile",
        "window_red", "completes", "call_masks", "call_choices", "pending",
        "riichi", "double_riichi", "ippatsu", "riichi_declaring", "riichi_mask",
        "declare_double", "temp_furiten", "riichi_furiten", "any_call", "after_call",
        "kuikae_forbid", "rinshan", "result", "_wins", "pao",
    )  # fmt: skip

    def __init__(self, rules: RuleConfig = DEFAULT_RULES, seed: int = 0) -> None:
        self.rules = rules
        self.rng = SplitMix64(seed)
        self.wall: list[int] = []
        self.phase = ROUND_END
        self.result: RoundResult | None = None
        self.scores = [rules.start_points] * 4

    # --- setup ------------------------------------------------------------------

    def new_round(
        self,
        wall: list[int] | None = None,
        dealer: int = 0,
        round_wind: int = 0,
        scores: list[int] | None = None,
        honba: int = 0,
        sticks: int = 0,
    ) -> None:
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
        self.pending_dora = 0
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
        self.discarded_types = [0, 0, 0, 0]
        self.melds = [[], [], [], []]
        self.open_melds = [0, 0, 0, 0]
        self.kans = 0
        self.kan_owners = []
        self.dealer = dealer
        self.round_wind = round_wind
        self.scores = list(scores) if scores is not None else [self.rules.start_points] * 4
        self.honba = honba
        self.sticks = sticks
        self.turn = dealer
        self.last_discard = -1
        self.last_discarder = -1
        self.window = W_DISCARD
        self.window_tile = -1
        self.window_red = False
        self.completes = 0  # bitmask: players whose hand the window tile completes
        self.call_masks = [0, 0, 0, 0]
        self.call_choices = [-1, -1, -1, -1]
        self.pending = 0  # bitmask of players that still must answer in CALL
        self.riichi = [False] * 4
        self.double_riichi = [False] * 4
        self.ippatsu = [False] * 4
        self.riichi_declaring = False
        self.riichi_mask = 0
        self.declare_double = False
        self.temp_furiten = [False] * 4
        self.riichi_furiten = [False] * 4
        self.any_call = False
        self.after_call = False
        self.kuikae_forbid = 0
        self.rinshan = False
        self.result = None
        self._wins: dict = {}
        self.pao = [-1, -1, -1, -1]  # seat liable for this player's daisangen/daisuushii
        self._draw(dealer)

    # --- tile movement (hot path) -------------------------------------------------

    def _add(self, p: int, tid: int) -> None:
        t = tid >> 2
        self.counts[p][t] += 1
        self.keys[p][TYPE_SUIT[t]] += TYPE_WEIGHT[t]
        self.present[p] |= _BIT[t]
        if tid in RED_IDS and self.rules.aka:
            self.aka[p] |= 1 << RED_IDS.index(tid)

    def _remove(self, p: int, t: int, red: bool = False) -> None:
        c = self.counts[p]
        c[t] -= 1
        self.keys[p][TYPE_SUIT[t]] -= TYPE_WEIGHT[t]
        if not c[t]:
            self.present[p] &= ~_BIT[t]
        if red:
            self.aka[p] &= ~(1 << (t // 9))

    def _take_for_meld(self, p: int, t: int, n: int) -> bool:
        """Remove ``n`` copies of ``t`` for a meld, using the red five if held."""
        red = bool(t in FIVES and self.aka[p] >> (t // 9) & 1)
        for i in range(n):
            self._remove(p, t, red and i == 0)
        return red

    def _draw(self, p: int, rinshan: bool = False) -> None:
        if rinshan:
            tid = self.wall[RINSHAN[self.kans - 1]]
            self.live_end -= 1  # dead wall is replenished from the end of the live wall
        else:
            tid = self.wall[self.live_pos]
            self.live_pos += 1
        self._add(p, tid)
        self.drawn[p] = tid
        self.turn = p
        self.phase = SELF
        self.rinshan = rinshan
        self.after_call = False
        self.riichi_declaring = False

    # --- queries ------------------------------------------------------------------

    @property
    def tiles_left(self) -> int:
        return self.live_end - self.live_pos

    @property
    def dora_indicators(self) -> list[int]:
        return [self.wall[i] for i in DORA_INDICATORS[: self.num_dora]]

    @property
    def ura_indicators(self) -> list[int]:
        return [self.wall[i] for i in URA_INDICATORS[: self.num_dora]]

    def seat_wind(self, p: int) -> int:
        return (p - self.dealer) % 4

    def is_closed(self, p: int) -> bool:
        return not self.open_melds[p]

    def to_act(self) -> list[int]:
        """Players whose decision the engine is waiting for."""
        if self.phase == SELF:
            return [self.turn]
        if self.phase == CALL:
            return [p for p in range(4) if self.pending >> p & 1]
        return []

    def legal_actions(self, p: int) -> int:
        """Bitmask of legal actions for player ``p`` (pure)."""
        if self.phase == SELF:
            return self._self_mask(p) if p == self.turn else 0
        if self.phase == CALL:
            return self.call_masks[p] if self.pending >> p & 1 else 0
        return 0

    def _discard_mask(self, p: int, forbid: int) -> int:
        m = self.present[p] & ~forbid
        red = self.aka[p]
        if red:
            c = self.counts[p]
            for s in range(3):
                if red >> s & 1:
                    five = FIVES[s]
                    if not forbid >> five & 1:
                        m |= 1 << (DISCARD_AKA + s)
                    if c[five] == 1:  # the only copy held is the red one
                        m &= ~_BIT[five]
        return m

    def _discard_action(self, tid: int) -> int:
        t = tid >> 2
        if self.rules.aka and tid in RED_IDS:
            return DISCARD_AKA + t // 9
        return t

    def _self_mask(self, p: int) -> int:
        if self.after_call:
            return self._discard_mask(p, self.kuikae_forbid)
        if self.riichi_declaring:
            return self.riichi_mask
        c = self.counts[p]
        drawn = self.drawn[p]
        if self.riichi[p]:
            m = 1 << self._discard_action(drawn)
            t = drawn >> 2
            if c[t] == 4 and self._can_kan() and self._riichi_ankan_ok(p, t):
                m |= 1 << (SELF_KAN + t)
        else:
            m = self._discard_mask(p, 0)
            closed = not self.open_melds[p]
            if (
                closed
                and self.scores[p] >= 1000
                and self.tiles_left >= 4
                and shanten(c, self.keys[p], 4 - len(self.melds[p])) <= 0
            ):
                m |= 1 << RIICHI
            if self._can_kan():
                if 4 in c:  # C-level scan; quads are rare
                    for t in range(34):
                        if c[t] == 4:
                            m |= 1 << (SELF_KAN + t)
                if self.open_melds[p]:
                    for kind, t, _f, _r in self.melds[p]:
                        if kind == M_PON and c[t]:
                            m |= 1 << (SELF_KAN + t)
            if (
                self.rules.abortive_draws
                and not self.any_call
                and not self.discards[p]
                and _popcount(self.present[p] & _YAOCHUU_MASK) >= 9
            ):
                m |= 1 << KYUUSHU
        if (
            drawn >= 0
            and is_agari(c, self.keys[p], not self.melds[p])
            and self._win_value(p, drawn >> 2, self._is_red(drawn), True, False) is not None
        ):
            m |= 1 << TSUMO
        return m

    def _is_red(self, tid: int) -> bool:
        return self.rules.aka and tid in RED_IDS

    def _can_kan(self) -> bool:
        return self.kans < 4 and self.tiles_left > 0

    def _riichi_ankan_ok(self, p: int, t: int) -> bool:
        """During riichi, ankan of the drawn tile is allowed only if waits don't change."""
        c, k = self.counts[p], self.keys[p]
        s, w = TYPE_SUIT[t], TYPE_WEIGHT[t]
        c[t] -= 1
        k[s] -= w
        before = waits(c, k, not self.melds[p])
        c[t] -= 3
        k[s] -= 3 * w
        after = waits(c, k, False)
        c[t] += 4
        k[s] += 4 * w
        return bool(before) and before == after

    def _furiten(self, p: int) -> bool:
        if self.temp_furiten[p] or self.riichi_furiten[p]:
            return True
        w = waits(self.counts[p], self.keys[p], not self.melds[p])
        d = self.discarded_types[p]
        return any(d >> t & 1 for t in w)

    def _win_value(self, p: int, t: int, red: bool, tsumo: bool, chankan: bool):
        """HandResponse if ``p`` can legally win on tile ``t`` (has yaku), else None.

        For tsumo the tile is already in hand; for ron it is added temporarily.
        Cached until the next state change.
        """
        key = (p, t, red, tsumo, chankan)
        cache = self._wins
        if key in cache:
            return cache[key]
        resp = self._evaluate(p, t, red, tsumo, chankan, 0, 0)
        out = None if resp.error else resp
        cache[key] = out
        return out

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
                d = self.drawn[p]
                self._win((p,), -1, d >> 2, self._is_red(d), True, False)
            elif action == RIICHI:
                self._declare_riichi(p)
            elif SELF_KAN <= action < SELF_KAN + 34:
                self._self_kan(p, action - SELF_KAN)
            elif action == KYUUSHU:
                self._end(RoundResult("kyuushu", renchan=True))
            else:  # pragma: no cover
                raise NotImplementedError(action)
        else:
            self.call_choices[p] = action
            self.pending &= ~(1 << p)
            if not self.pending:
                self._resolve_window()
        self._wins = {}

    def _declare_riichi(self, p: int) -> None:
        c, k = self.counts[p], self.keys[p]
        needed = 4 - len(self.melds[p])
        mask = 0
        for a in range(37):
            if not self._discard_mask(p, 0) >> a & 1:
                continue
            t = FIVES[a - DISCARD_AKA] if a >= DISCARD_AKA else a
            s, w = TYPE_SUIT[t], TYPE_WEIGHT[t]
            c[t] -= 1
            k[s] -= w
            if shanten(c, k, needed) == 0:
                mask |= 1 << a
            c[t] += 1
            k[s] += w
        self.riichi_declaring = True
        self.riichi_mask = mask
        self.declare_double = not self.discards[p] and not self.any_call

    def _discard(self, p: int, action: int) -> None:
        if action >= DISCARD_AKA:
            t = FIVES[action - DISCARD_AKA]
            red = True
        else:
            t = action
            red = False
        self._remove(p, t, red)
        drawn = self.drawn[p]
        flags = t
        if red:
            flags |= F_RED
        if drawn >= 0 and drawn >> 2 == t and self._is_red(drawn) == red:
            flags |= F_TSUMOGIRI
        if self.riichi_declaring:
            flags |= F_RIICHI
        elif self.ippatsu[p]:
            self.ippatsu[p] = False
        self.drawn[p] = -1
        self.discards[p].append(flags)
        self.discarded_types[p] |= _BIT[t]
        self.temp_furiten[p] = False
        self.last_discard = flags
        self.last_discarder = p
        self.after_call = False
        self.rinshan = False
        if self.pending_dora:
            self.num_dora += self.pending_dora
            self.pending_dora = 0
        self._open_window(W_DISCARD, p, t, red)

    def _open_window(self, kind: int, p: int, t: int, red: bool) -> None:
        """Ask the other players for ron / calls on tile ``t``; resolve now if nobody can."""
        self.window = kind
        self.window_tile = t
        self.window_red = red
        s, w = TYPE_SUIT[t], TYPE_WEIGHT[t]
        houtei = self.tiles_left == 0
        # the discard after a 4th kan by different players: only ron, then abort
        suukaikan = self.rules.abortive_draws and self.kans == 4 and len(set(self.kan_owners)) > 1
        completes = 0
        pending = 0
        for q in ((p + 1) % 4, (p + 2) % 4, (p + 3) % 4):
            c = self.counts[q]
            k = self.keys[q]
            m = 0
            c[t] += 1
            k[s] += w
            if kind == W_CHANKAN_ANKAN:
                win = not self.melds[q] and is_kokushi(c)
            else:
                win = is_agari(c, k, not self.melds[q])
            c[t] -= 1
            k[s] -= w
            if win:
                completes |= 1 << q
                if not self._furiten(q) and self._win_value(q, t, red, False, kind != W_DISCARD):
                    m |= 1 << RON
            if kind == W_DISCARD and not self.riichi[q] and not houtei and not suukaikan:
                n = c[t]
                if n >= 2 and self.present[q] & ~_BIT[t]:  # kuikae: something else to discard
                    m |= 1 << PON
                if n == 3 and self.kans < 4:
                    m |= 1 << DAIMINKAN
                if q == (p + 1) % 4 and t < 27:
                    m |= self._chi_mask(q, t)
            if m:
                m |= 1 << PASS
                pending |= 1 << q
            self.call_masks[q] = m
        self.call_masks[p] = 0
        self.completes = completes
        self.call_choices = [-1, -1, -1, -1]
        if pending:
            self.pending = pending
            self.phase = CALL
        else:
            self._resolve_window()

    @staticmethod
    def _chi_tiles(t: int, action: int) -> tuple[int, int]:
        if action == CHI_LOW:
            return t + 1, t + 2
        if action == CHI_MID:
            return t - 1, t + 1
        return t - 2, t - 1

    @staticmethod
    def _chi_forbid(t: int, action: int) -> int:
        """Kuikae: the called type and the swap tile on the other side of the run."""
        f = _BIT[t]
        r = t % 9
        if action == CHI_LOW and r <= 5:
            f |= _BIT[t + 3]
        elif action == CHI_HIGH and r >= 3:
            f |= _BIT[t - 3]
        return f

    def _chi_mask(self, q: int, t: int) -> int:
        c = self.counts[q]
        r = t % 9
        m = 0
        for action, ok in (
            (CHI_LOW, r <= 6),
            (CHI_MID, 1 <= r <= 7),
            (CHI_HIGH, r >= 2),
        ):
            if not ok:
                continue
            a, b = self._chi_tiles(t, action)
            if not (c[a] and c[b]):
                continue
            # after taking a and b, some tile outside the kuikae set must remain
            left = sum(c) - 2 - c[t]
            if action == CHI_LOW and r <= 5:
                left -= c[t + 3]
            elif action == CHI_HIGH and r >= 3:
                left -= c[t - 3]
            if left > 0:
                m |= 1 << action
        return m

    def _resolve_window(self) -> None:
        p = self.last_discarder if self.window == W_DISCARD else self.turn
        order = ((p + 1) % 4, (p + 2) % 4, (p + 3) % 4)
        choices = self.call_choices
        rons = [q for q in order if choices[q] == RON]
        self.pending = 0
        if rons:
            mode = self.rules.multiple_ron
            if mode == "atamahane":
                rons = rons[:1]
            elif mode == "double" and len(rons) == 3 and self.rules.abortive_draws:
                self._end(RoundResult("sanchahou", renchan=True))
                return
            self._win(tuple(rons), p, self.window_tile, self.window_red, False,
                      self.window != W_DISCARD)  # fmt: skip
            return
        # nobody won: players who could have won on this tile become furiten
        for q in order:
            if self.completes >> q & 1:
                self.temp_furiten[q] = True
                if self.riichi[q]:
                    self.riichi_furiten[q] = True
        for q in range(4):
            self.call_masks[q] = 0

        if self.window == W_CHANKAN:
            self._finish_shouminkan(p)
            return
        if self.window == W_CHANKAN_ANKAN:
            self._draw(p, rinshan=True)
            return

        if self.riichi_declaring:  # the riichi discard went through
            self.riichi[p] = True
            self.double_riichi[p] = self.declare_double
            self.ippatsu[p] = True
            self.scores[p] -= 1000
            self.sticks += 1
            self.riichi_declaring = False

        caller, call = -1, -1
        for q in order:
            a = choices[q]
            if a in (PON, DAIMINKAN):
                caller, call = q, a
                break
        if caller < 0:
            q = order[0]
            if choices[q] in (CHI_LOW, CHI_MID, CHI_HIGH):
                caller, call = q, choices[q]

        if self.rules.abortive_draws:
            if all(self.riichi):
                self._end(RoundResult("suucha_riichi", renchan=True))
                return
            if self.kans == 4 and len(set(self.kan_owners)) > 1:
                self._end(RoundResult("suukaikan", renchan=True))
                return
            if caller < 0 and not self.any_call and sum(map(len, self.discards)) == 4:
                first = [d[0] & 63 for d in self.discards]
                if 27 <= first[0] <= 30 and first.count(first[0]) == 4:
                    self._end(RoundResult("suufon_renda", renchan=True))
                    return

        if caller >= 0:
            self._call(caller, call, p)
        elif self.tiles_left <= 0:
            self._exhaustive_draw()
        else:
            self._draw((p + 1) % 4)

    def _call(self, q: int, action: int, p: int) -> None:
        t = self.window_tile
        called_red = self.window_red
        self.discards[p][-1] |= F_CALLED
        self._break_first_turn()
        rel = (p - q) % 4
        if action == PON:
            red = self._take_for_meld(q, t, 2) or called_red
            self.melds[q].append((M_PON, t, rel, red))
            self.open_melds[q] += 1
            self._check_pao(q, t, p)
            self._after_call(q, _BIT[t])
        elif action == DAIMINKAN:
            red = self._take_for_meld(q, t, 3) or called_red
            self.melds[q].append((M_DAIMINKAN, t, rel, red))
            self.open_melds[q] += 1
            self._check_pao(q, t, p)
            self.kans += 1
            self.kan_owners.append(q)
            self.pending_dora += 1
            self.drawn[q] = -1
            self._draw(q, rinshan=True)
        else:
            a, b = self._chi_tiles(t, action)
            red = called_red
            for u in (a, b):
                red = self._take_for_meld(q, u, 1) or red
            self.melds[q].append((CHI, min(a, t), rel, red))
            self.open_melds[q] += 1
            self._after_call(q, self._chi_forbid(t, action))

    def _check_pao(self, q: int, t: int, p: int) -> None:
        """``p`` fed ``q`` the third dragon set or fourth wind set: ``p`` becomes liable."""
        if not self.rules.pao or t < 27:
            return
        lo, need = (31, 3) if t >= 31 else (27, 4)
        sets = sum(1 for kind, u, _r, _red in self.melds[q] if kind != CHI and lo <= u < lo + need)
        if sets == need:
            self.pao[q] = p

    def _after_call(self, q: int, forbid: int) -> None:
        self.turn = q
        self.phase = SELF
        self.after_call = True
        self.kuikae_forbid = forbid
        self.drawn[q] = -1
        self.rinshan = False

    def _self_kan(self, p: int, t: int) -> None:
        self.drawn[p] = -1 if self.drawn[p] >> 2 == t else self.drawn[p]
        self.turn = p
        if self.counts[p][t] == 4:
            red = self._take_for_meld(p, t, 4)
            self.melds[p].append((ANKAN, t, 0, red))
            self.kans += 1
            self.kan_owners.append(p)
            self.num_dora += 1 + self.pending_dora  # closed kan: kan dora at once
            self.pending_dora = 0
            self._break_first_turn()
            if self.rules.kokushi_chankan_ankan:
                self._open_window(W_CHANKAN_ANKAN, p, t, False)
            else:
                self._draw(p, rinshan=True)
        else:
            # added kan: the tile can be robbed (chankan) before the kan takes effect, so
            # ippatsu and the meld upgrade wait until the window passes
            red = self._take_for_meld(p, t, 1)
            self._open_window(W_CHANKAN, p, t, red)

    def _break_first_turn(self) -> None:
        self.any_call = True
        self.ippatsu = [False] * 4

    def _finish_shouminkan(self, p: int) -> None:
        t = self.window_tile
        i = next(i for i, m in enumerate(self.melds[p]) if m[0] == M_PON and m[1] == t)
        _, _, rel, meld_red = self.melds[p][i]
        self.melds[p][i] = (SHOUMINKAN, t, rel, meld_red or self.window_red)
        self.kans += 1
        self.kan_owners.append(p)
        self.pending_dora += 1
        self._break_first_turn()
        self._draw(p, rinshan=True)

    # --- round end ----------------------------------------------------------------

    def _win(self, winners: tuple, loser: int, t: int, red: bool, tsumo: bool, chankan: bool):
        deltas = [0, 0, 0, 0]
        hands = []
        for i, w in enumerate(winners):
            first = i == 0  # honba and riichi sticks go to the first winner in turn order
            honba, sticks = (self.honba, self.sticks) if first else (0, 0)
            resp = self._evaluate(w, t, red, tsumo, chankan, honba, sticks)
            cost = resp.cost
            liable = self.pao[w]
            if tsumo:
                gain = 0
                base = []
                for q in range(4):
                    if q == w:
                        continue
                    if w == self.dealer or q == self.dealer:
                        base.append((q, cost["main"], cost["main_bonus"]))
                    else:
                        base.append((q, cost["additional"], cost["additional_bonus"]))
                if liable >= 0:  # pao: the liable seat pays one yakuman and all honba
                    y = 48000 if w == self.dealer else 32000
                    v = sum(b for _q, b, _h in base)
                    for q, b, h in base:
                        pay = b * (v - y) // v
                        if q == liable:
                            pay += y
                        deltas[q] -= pay
                        deltas[liable] -= h
                        gain += pay + h
                else:
                    for q, b, h in base:
                        deltas[q] -= b + h
                        gain += b + h
            else:
                gain = cost["main"] + cost["main_bonus"]
                if 0 <= liable != loser:  # pao: half of one yakuman from the liable seat
                    half = min(cost["main"], 48000 if w == self.dealer else 32000) // 2
                    deltas[liable] -= half
                    deltas[loser] -= gain - half
                else:
                    deltas[loser] -= gain
            deltas[w] += gain + cost["kyoutaku_bonus"]
            hands.append({
                "han": resp.han,
                "fu": resp.fu,
                "yaku": [str(y) for y in resp.yaku],
                "cost": dict(cost),
                "yaku_level": cost.get("yaku_level", ""),
            })  # fmt: skip
        self.sticks = 0
        for q in range(4):
            self.scores[q] += deltas[q]
        kind = "tsumo" if tsumo else "ron"
        self._end(RoundResult(kind, winners, loser, t, deltas, hands,
                              renchan=self.dealer in winners))  # fmt: skip

    def _evaluate(self, p, t, red, tsumo, chankan, honba, sticks):
        """Run the library hand calculator for ``p`` winning on ``t`` (ron adds it)."""
        c = self.counts[p]
        aka = self.aka[p]
        if not tsumo:
            c[t] += 1
            if red:
                aka |= 1 << (t // 9)
        first = not self.discards[p] and not self.any_call
        try:
            return evaluate(
                closed=c, closed_aka=aka, melds=self.melds[p], win_type=t, win_red=red,
                is_tsumo=tsumo, seat_wind=self.seat_wind(p), round_wind=self.round_wind,
                dora_indicators=self.dora_indicators, ura_indicators=self.ura_indicators,
                rules=self.rules, honba=honba, sticks=sticks, riichi=self.riichi[p],
                double_riichi=self.double_riichi[p], ippatsu=self.ippatsu[p],
                rinshan=tsumo and self.rinshan, chankan=chankan,
                haitei=tsumo and not self.rinshan and self.tiles_left == 0,
                houtei=not tsumo and not chankan and self.tiles_left == 0,
                tenhou=tsumo and first and p == self.dealer,
                chiihou=tsumo and first and p != self.dealer,
                renhou=not tsumo and first and p != self.dealer and self.rules.renhou != "off",
            )  # fmt: skip
        finally:
            if not tsumo:
                c[t] -= 1

    def _exhaustive_draw(self) -> None:
        tenpai = tuple(
            p for p in range(4) if waits(self.counts[p], self.keys[p], not self.melds[p])
        )
        deltas = [0, 0, 0, 0]
        nagashi = []
        if self.rules.nagashi_mangan:
            for p in range(4):
                d = self.discards[p]
                if d and all((f & 63) in _YAOCHUU and not f & F_CALLED for f in d):
                    nagashi.append(p)
        if nagashi:
            for p in nagashi:
                for q in range(4):
                    if q == p:
                        continue
                    pay = 4000 if (p == self.dealer or q == self.dealer) else 2000
                    deltas[q] -= pay
                    deltas[p] += pay
            kind = "nagashi_mangan"
        else:
            n = len(tenpai)
            if 0 < n < 4:
                for p in range(4):
                    deltas[p] = 3000 // n if p in tenpai else -3000 // (4 - n)
            kind = "ryuukyoku"
        for q in range(4):
            self.scores[q] += deltas[q]
        self._end(RoundResult(kind, nagashi, -1, -1, deltas, (), tenpai,
                              renchan=self.dealer in tenpai))  # fmt: skip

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
        n.pending_dora = self.pending_dora
        n.counts = [c[:] for c in self.counts]
        n.keys = [k[:] for k in self.keys]
        n.present = self.present[:]
        n.aka = self.aka[:]
        n.drawn = self.drawn[:]
        n.discards = [d[:] for d in self.discards]
        n.discarded_types = self.discarded_types[:]
        n.melds = [m[:] for m in self.melds]  # meld entries are immutable tuples
        n.open_melds = self.open_melds[:]
        n.kans = self.kans
        n.kan_owners = self.kan_owners[:]
        n.dealer = self.dealer
        n.round_wind = self.round_wind
        n.scores = self.scores[:]
        n.honba = self.honba
        n.sticks = self.sticks
        n.turn = self.turn
        n.phase = self.phase
        n.last_discard = self.last_discard
        n.last_discarder = self.last_discarder
        n.window = self.window
        n.window_tile = self.window_tile
        n.window_red = self.window_red
        n.completes = self.completes
        n.call_masks = self.call_masks[:]
        n.call_choices = self.call_choices[:]
        n.pending = self.pending
        n.riichi = self.riichi[:]
        n.double_riichi = self.double_riichi[:]
        n.ippatsu = self.ippatsu[:]
        n.riichi_declaring = self.riichi_declaring
        n.riichi_mask = self.riichi_mask
        n.declare_double = self.declare_double
        n.temp_furiten = self.temp_furiten[:]
        n.riichi_furiten = self.riichi_furiten[:]
        n.any_call = self.any_call
        n.after_call = self.after_call
        n.kuikae_forbid = self.kuikae_forbid
        n.rinshan = self.rinshan
        n.result = self.result  # immutable once set
        n._wins = {}
        n.pao = self.pao[:]
        return n
