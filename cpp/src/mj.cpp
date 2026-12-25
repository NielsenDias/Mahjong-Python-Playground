// Implementation of the C++ core. See mj.hpp; mirrors the Python reference closely so
// that the parity tests can compare states, masks and results step by step.
#include "mj.hpp"

#include <algorithm>
#include <bit>
#include <cstring>
#include <mutex>
#include <stdexcept>
#include <utility>

namespace mj {

const char* const RESULT_NAMES[9] = {"tsumo",         "ron",           "ryuukyoku",
                                     "nagashi_mangan", "kyuushu",       "suufon_renda",
                                     "suucha_riichi",  "suukaikan",     "sanchahou"};

static inline Mask bit(int a) { return Mask(1) << a; }
static inline uint64_t tbit(int t) { return uint64_t(1) << t; }

const int TYPE_SUIT[34] = {0, 0, 0, 0, 0, 0, 0, 0, 0, 1, 1, 1, 1, 1, 1, 1, 1,
                           1, 2, 2, 2, 2, 2, 2, 2, 2, 2, 3, 3, 3, 3, 3, 3, 3};
const int TYPE_WEIGHT[34] = {1, 5, 25, 125, 625, 3125, 15625, 78125, 390625,
                             1, 5, 25, 125, 625, 3125, 15625, 78125, 390625,
                             1, 5, 25, 125, 625, 3125, 15625, 78125, 390625,
                             1, 5, 25, 125, 625, 3125, 15625};
static const int YAOCHUU[13] = {0, 8, 9, 17, 18, 26, 27, 28, 29, 30, 31, 32, 33};
static uint64_t yaochuu_mask() {
  uint64_t m = 0;
  for (int t : YAOCHUU) m |= tbit(t);
  return m;
}
static const uint64_t YAOCHUU_MASK = yaochuu_mask();
static inline bool is_yaochuu(int t) { return (YAOCHUU_MASK >> t) & 1; }
static const int RED_IDS[3] = {16, 52, 88};
static inline int red_index(int tid) {
  return tid == 16 ? 0 : tid == 52 ? 1 : tid == 88 ? 2 : -1;
}

// =====================================================================================
// tables (tables.py)
// =====================================================================================

using Vec10 = std::array<int8_t, 10>;
static std::vector<Vec10> SUIT, HONOR;
static std::vector<uint8_t> SUIT_AG, HONOR_AG;
static std::once_flag tables_once;
constexpr int INF = 99;

static int pow5(int n) {
  int r = 1;
  while (n--) r *= 5;
  return r;
}

static void gen_targets(int n, bool honors, int melds, bool pair, std::vector<uint8_t>& hit) {
  // kinds: triplets, then sequences (suits only)
  std::vector<std::array<int8_t, 9>> kinds;
  for (int i = 0; i < n; i++) {
    std::array<int8_t, 9> k{};
    k[i] = 3;
    kinds.push_back(k);
  }
  if (!honors)
    for (int i = 0; i + 2 < n; i++) {
      std::array<int8_t, 9> k{};
      k[i] = k[i + 1] = k[i + 2] = 1;
      kinds.push_back(k);
    }
  std::array<int8_t, 9> base{};
  auto emit = [&](const std::array<int8_t, 9>& v) {
    int key = 0, w = 1;
    for (int i = 0; i < n; i++) {
      if (v[i] > 4) return;
      key += v[i] * w;
      w *= 5;
    }
    hit[key] = 1;
  };
  std::function<void(int, int)> rec = [&](int start, int left) {
    if (left == 0) {
      if (pair) {
        for (int p = 0; p < n; p++) {
          auto t = base;
          t[p] += 2;
          emit(t);
        }
      } else {
        emit(base);
      }
      return;
    }
    for (int k = start; k < (int)kinds.size(); k++) {
      for (int i = 0; i < n; i++) base[i] += kinds[k][i];
      rec(k, left - 1);
      for (int i = 0; i < n; i++) base[i] -= kinds[k][i];
    }
  };
  rec(0, melds);
}

static void build_table(int n, bool honors, std::vector<Vec10>& table,
                        std::vector<uint8_t>& agari) {
  const int size = pow5(n);
  table.assign(size, Vec10{});
  std::vector<int16_t> grid(size);
  std::vector<uint8_t> hit(size);
  for (int g = 0; g < 10; g++) {
    const int melds = g % 5;
    const bool pair = g >= 5;
    std::fill(hit.begin(), hit.end(), 0);
    gen_targets(n, honors, melds, pair, hit);
    for (int i = 0; i < size; i++) grid[i] = hit[i] ? 0 : INF;
    // separable min-plus transform: new[c] = min_t v[t] + max(0, t - c)
    //   = min(min_{t<=c} v[t], min_{t>c} (v[t] + t) - c)
    for (int axis = 0, stride = 1; axis < n; axis++, stride *= 5) {
      const int block = stride * 5;
      for (int hi = 0; hi < size; hi += block) {
        for (int lo = 0; lo < stride; lo++) {
          int16_t* g0 = &grid[hi + lo];
          int v[5];
          for (int t = 0; t < 5; t++) v[t] = g0[t * stride];
          int suffix[6];
          suffix[5] = 1 << 20;
          for (int t = 4; t >= 0; t--) suffix[t] = std::min(suffix[t + 1], v[t] + t);
          int prefix = 1 << 20;
          for (int c = 0; c < 5; c++) {
            prefix = std::min(prefix, v[c]);
            g0[c * stride] = (int16_t)std::min(prefix, suffix[c + 1] - c);
          }
        }
      }
    }
    for (int i = 0; i < size; i++) table[i][g] = (int8_t)std::min<int>(grid[i], INF);
  }
  agari.assign(size, 0);
  for (int key = 0; key < size; key++) {
    int total = 0;
    for (int k = key; k; k /= 5) total += k % 5;
    if (total > 14) continue;
    if (total % 3 == 0 && table[key][total / 3] == 0)
      agari[key] = 1;
    else if (total % 3 == 2 && table[key][5 + total / 3] == 0)
      agari[key] = 8;
  }
}

void init_tables() {
  std::call_once(tables_once, [] {
    build_table(9, false, SUIT, SUIT_AG);
    build_table(7, true, HONOR, HONOR_AG);
  });
}

// =====================================================================================
// hand evaluation (hand.py)
// =====================================================================================

void suit_keys(const uint8_t* c, int* keys) {
  keys[0] = keys[1] = keys[2] = keys[3] = 0;
  for (int t = 0; t < 34; t++) keys[TYPE_SUIT[t]] += c[t] * TYPE_WEIGHT[t];
}

bool is_agari_regular(const int* keys) {
  return SUIT_AG[keys[0]] + SUIT_AG[keys[1]] + SUIT_AG[keys[2]] + HONOR_AG[keys[3]] == 11;
}

struct Meta {
  int pairs = 0, kinds = 0, yao_kinds = 0, total = 0;
  bool yao_pair = false;
};
static inline Meta meta(const uint8_t* c) {
  Meta m;
  for (int t = 0; t < 34; t++) {
    int x = c[t];
    if (!x) continue;
    m.kinds++;
    m.total += x;
    if (x >= 2) m.pairs++;
    if (is_yaochuu(t)) {
      m.yao_kinds++;
      if (x >= 2) m.yao_pair = true;
    }
  }
  return m;
}

bool is_kokushi(const uint8_t* c) {
  bool pair = false;
  int total = 0;
  for (int t : YAOCHUU) {
    int x = c[t];
    if (x == 0 || x > 2) return false;
    if (x == 2) {
      if (pair) return false;
      pair = true;
    }
  }
  for (int t = 0; t < 34; t++) total += c[t];
  return pair && total == 14;
}

bool is_agari(const uint8_t* c, const int* keys, bool closed) {
  if (is_agari_regular(keys)) return true;
  if (!closed) return false;
  Meta m = meta(c);
  if (m.kinds == 7 && m.pairs == 7) return m.total == 14;
  return m.kinds == 13 && m.yao_kinds == 13 && m.yao_pair && m.total == 14;
}

static inline void combine(const int* a, const int* b, int* o) {
  const int a0 = a[0], a1 = a[1], a2 = a[2], a3 = a[3], a4 = a[4];
  const int p0 = a[5], p1 = a[6], p2 = a[7], p3 = a[8], p4 = a[9];
  const int b0 = b[0], b1 = b[1], b2 = b[2], b3 = b[3], b4 = b[4];
  const int q0 = b[5], q1 = b[6], q2 = b[7], q3 = b[8], q4 = b[9];
  o[0] = a0 + b0;
  o[1] = std::min({a0 + b1, a1 + b0});
  o[2] = std::min({a0 + b2, a1 + b1, a2 + b0});
  o[3] = std::min({a0 + b3, a1 + b2, a2 + b1, a3 + b0});
  o[4] = std::min({a0 + b4, a1 + b3, a2 + b2, a3 + b1, a4 + b0});
  o[5] = std::min({p0 + b0, a0 + q0});
  o[6] = std::min({p0 + b1, p1 + b0, a0 + q1, a1 + q0});
  o[7] = std::min({p0 + b2, p1 + b1, p2 + b0, a0 + q2, a1 + q1, a2 + q0});
  o[8] = std::min({p0 + b3, p1 + b2, p2 + b1, p3 + b0, a0 + q3, a1 + q2, a2 + q1, a3 + q0});
  o[9] = std::min({p0 + b4, p1 + b3, p2 + b2, p3 + b1, p4 + b0, a0 + q4, a1 + q3, a2 + q2,
                   a3 + q1, a4 + q0});
}

int shanten_regular(const int* keys, int m) {
  int a[10], b[10], c[10], h[10], ab[10], abc[10];
  for (int i = 0; i < 10; i++) {
    a[i] = SUIT[keys[0]][i];
    b[i] = SUIT[keys[1]][i];
    c[i] = SUIT[keys[2]][i];
    h[i] = HONOR[keys[3]][i];
  }
  combine(a, b, ab);
  combine(ab, c, abc);
  int best = 1 << 20;
  for (int j = 0; j <= m; j++) best = std::min(best, abc[5 + j] + h[m - j]);
  for (int j = 0; j <= m; j++) best = std::min(best, abc[j] + h[5 + m - j]);
  return best - 1;
}

int shanten(const uint8_t* c, const int* keys, int melds_needed) {
  int s = shanten_regular(keys, melds_needed);
  if (melds_needed == 4 && s >= 0) {
    Meta m = meta(c);
    int chiitoi = 6 - m.pairs + (m.kinds < 7 ? 7 - m.kinds : 0);
    int kokushi = 13 - m.yao_kinds - (m.yao_pair ? 1 : 0);
    s = std::min({s, chiitoi, kokushi});
  }
  return s;
}

uint64_t waits(const uint8_t* c, int* keys, bool closed) {
  uint64_t out = 0;
  for (int t = 0; t < 34; t++) {
    if (c[t] == 4) continue;
    const int s = TYPE_SUIT[t], w = TYPE_WEIGHT[t];
    keys[s] += w;
    if (is_agari_regular(keys)) out |= tbit(t);
    keys[s] -= w;
  }
  if (closed) {
    Meta m = meta(c);
    int chiitoi = 6 - m.pairs + (m.kinds < 7 ? 7 - m.kinds : 0);
    if (chiitoi == 0) {
      for (int t = 0; t < 34; t++)
        if (c[t] == 1) {
          out |= tbit(t);
          break;
        }
    }
    int kokushi = 13 - m.yao_kinds - (m.yao_pair ? 1 : 0);
    if (kokushi == 0) {
      bool missing = false;
      for (int t : YAOCHUU)
        if (c[t] == 0) missing = true;
      for (int t : YAOCHUU)
        if ((!missing || c[t] == 0) && c[t] < 4) out |= tbit(t);
    }
  }
  return out;
}

// =====================================================================================
// PRNG (rng.py)
// =====================================================================================

uint64_t SplitMix64::next() {
  uint64_t z = (state += 0x9E3779B97F4A7C15ULL);
  z = (z ^ (z >> 30)) * 0xBF58476D1CE4E5B9ULL;
  z = (z ^ (z >> 27)) * 0x94D049BB133111EBULL;
  return z ^ (z >> 31);
}

void SplitMix64::shuffle(uint8_t* items, int n) {
  int i = n - 1;
  while (i > 0) {
    uint64_t z = next();
    uint64_t j = ((z & 0xFFFFFFFFULL) * uint64_t(i + 1)) >> 32;
    std::swap(items[i], items[j]);
    i--;
    if (i > 0) {
      j = ((z >> 32) * uint64_t(i + 1)) >> 32;
      std::swap(items[i], items[j]);
      i--;
    }
  }
}

// =====================================================================================
// scorer bridge
// =====================================================================================

static Scorer g_scorer;  // empty = native_score
void set_scorer(Scorer s) { g_scorer = std::move(s); }

// =====================================================================================
// GameState (engine.py)
// =====================================================================================

GameState::GameState(const Rules& r, uint64_t seed) : rules(r), rng(seed) {
  init_tables();
  for (int p = 0; p < 4; p++) scores[p] = r.start_points;
  wins.reserve(8);
}

void GameState::new_round(const uint8_t* w, int dealer_, int round_wind_, const int* scores_,
                          int honba_, int sticks_) {
  if (dealer_ < 0 || dealer_ > 3) throw std::invalid_argument("dealer out of range");
  if (round_wind_ < 0 || round_wind_ > 3) throw std::invalid_argument("round_wind out of range");
  if (w) {
    uint64_t seen[3] = {0, 0, 0};
    for (int i = 0; i < 136; i++) {
      int x = w[i];
      if (x >= 136 || (seen[x >> 6] >> (x & 63) & 1))
        throw std::invalid_argument("wall must be a permutation of 0..135");
      seen[x >> 6] |= uint64_t(1) << (x & 63);
      wall[i] = w[i];
    }
  } else {
    for (int i = 0; i < 136; i++) wall[i] = (uint8_t)i;
    rng.shuffle(wall.data(), 136);
  }
  live_pos = LIVE_START;
  live_end = DEAD_START;
  num_dora = 1;
  pending_dora = 0;
  for (int p = 0; p < 4; p++) {
    std::fill(counts[p], counts[p] + 34, 0);
    keys[p][0] = keys[p][1] = keys[p][2] = keys[p][3] = 0;
    present[p] = 0;
    aka[p] = 0;
    for (int i = HAND_SIZE * p; i < HAND_SIZE * (p + 1); i++) {
      int tid = wall[i], t = tid >> 2;
      counts[p][t]++;
      keys[p][TYPE_SUIT[t]] += TYPE_WEIGHT[t];
      present[p] |= tbit(t);
      int ri = red_index(tid);
      if (rules.aka && ri >= 0) aka[p] |= 1 << ri;
    }
    drawn[p] = -1;
    ndiscards[p] = 0;
    discarded_types[p] = 0;
    nmelds[p] = 0;
    open_melds[p] = 0;
    scores[p] = scores_ ? scores_[p] : rules.start_points;
    call_masks[p] = 0;
    call_choices[p] = -1;
    riichi[p] = double_riichi[p] = ippatsu[p] = false;
    temp_furiten[p] = riichi_furiten[p] = false;
  }
  kans = 0;
  dealer = dealer_;
  round_wind = round_wind_;
  honba = honba_;
  sticks = sticks_;
  turn = dealer_;
  last_discard = -1;
  last_discarder = -1;
  window = W_DISCARD;
  window_tile = -1;
  window_red = false;
  completes = 0;
  pending = 0;
  riichi_declaring = false;
  riichi_mask = 0;
  declare_double = false;
  any_call = false;
  for (int q = 0; q < 4; q++) pao[q] = -1;
  after_call = false;
  kuikae_forbid = 0;
  rinshan = false;
  has_result = false;
  result = RoundResult();
  wins.clear();
  draw(dealer_, false);
}

void GameState::add(int p, int tid) {
  int t = tid >> 2;
  counts[p][t]++;
  keys[p][TYPE_SUIT[t]] += TYPE_WEIGHT[t];
  present[p] |= tbit(t);
  int ri = red_index(tid);
  if (ri >= 0 && rules.aka) aka[p] |= 1 << ri;
}

void GameState::remove(int p, int t, bool red) {
  counts[p][t]--;
  keys[p][TYPE_SUIT[t]] -= TYPE_WEIGHT[t];
  if (!counts[p][t]) present[p] &= ~tbit(t);
  if (red) aka[p] &= ~(1 << (t / 9));
}

bool GameState::take_for_meld(int p, int t, int n) {
  bool red = (t == 4 || t == 13 || t == 22) && ((aka[p] >> (t / 9)) & 1);
  for (int i = 0; i < n; i++) remove(p, t, red && i == 0);
  return red;
}

void GameState::draw(int p, bool rinshan_draw) {
  int tid;
  if (rinshan_draw) {
    tid = wall[122 + kans - 1];
    live_end--;
  } else {
    tid = wall[live_pos++];
  }
  add(p, tid);
  drawn[p] = tid;
  turn = p;
  phase = SELF;
  rinshan = rinshan_draw;
  after_call = false;
  riichi_declaring = false;
}

int GameState::to_act(int* out) const {
  if (phase == SELF) {
    out[0] = turn;
    return 1;
  }
  if (phase == CALL) {
    int n = 0;
    for (int p = 0; p < 4; p++)
      if ((pending >> p) & 1) out[n++] = p;
    return n;
  }
  return 0;
}

Mask GameState::legal_actions(int p) {
  if (p < 0 || p > 3) throw std::invalid_argument("player out of range");
  if (phase == SELF) return p == turn ? self_mask(p) : 0;
  if (phase == CALL) return ((pending >> p) & 1) ? call_masks[p] : 0;
  return 0;
}

Mask GameState::discard_mask(int p, uint64_t forbid) const {
  Mask m = present[p] & ~forbid;
  int red = aka[p];
  if (red) {
    for (int s = 0; s < 3; s++) {
      if (!((red >> s) & 1)) continue;
      int five = FIVES[s];
      if (!((forbid >> five) & 1)) m |= bit(DISCARD_AKA + s);
      if (counts[p][five] == 1) m &= ~bit(five);
    }
  }
  return m;
}

int GameState::discard_action(int tid) const {
  int t = tid >> 2;
  if (rules.aka && red_index(tid) >= 0) return DISCARD_AKA + t / 9;
  return t;
}

bool GameState::is_red(int tid) const { return rules.aka && red_index(tid) >= 0; }
bool GameState::can_kan() const { return kans < 4 && tiles_left() > 0; }

Mask GameState::self_mask(int p) {
  if (after_call) return discard_mask(p, kuikae_forbid);
  if (riichi_declaring) return riichi_mask;
  uint8_t* c = counts[p];
  int d = drawn[p];
  Mask m;
  if (riichi[p]) {
    m = bit(discard_action(d));
    int t = d >> 2;
    if (c[t] == 4 && can_kan() && riichi_ankan_ok(p, t)) m |= bit(SELF_KAN + t);
  } else {
    m = discard_mask(p, 0);
    bool closed = !open_melds[p];
    if (closed && scores[p] >= 1000 && tiles_left() >= 4 &&
        shanten(c, keys[p], 4 - nmelds[p]) <= 0)
      m |= bit(RIICHI);
    if (can_kan()) {
      for (int t = 0; t < 34; t++)
        if (c[t] == 4) m |= bit(SELF_KAN + t);
      if (open_melds[p])
        for (int i = 0; i < nmelds[p]; i++)
          if (melds[p][i].kind == M_PON && c[melds[p][i].t]) m |= bit(SELF_KAN + melds[p][i].t);
    }
    if (rules.abortive_draws && !any_call && !ndiscards[p] &&
        std::popcount(present[p] & YAOCHUU_MASK) >= 9)
      m |= bit(KYUUSHU);
  }
  if (d >= 0 && is_agari(c, keys[p], nmelds[p] == 0) &&
      win_value(p, d >> 2, is_red(d), true, false))
    m |= bit(TSUMO);
  return m;
}

bool GameState::riichi_ankan_ok(int p, int t) {
  uint8_t* c = counts[p];
  int* k = keys[p];
  int s = TYPE_SUIT[t], w = TYPE_WEIGHT[t];
  c[t] -= 1;
  k[s] -= w;
  uint64_t before = waits(c, k, nmelds[p] == 0);
  c[t] -= 3;
  k[s] -= 3 * w;
  uint64_t after = waits(c, k, false);
  c[t] += 4;
  k[s] += 4 * w;
  return before && before == after;
}

bool GameState::furiten(int p) {
  if (temp_furiten[p] || riichi_furiten[p]) return true;
  uint64_t w = waits(counts[p], keys[p], nmelds[p] == 0);
  return (w & discarded_types[p]) != 0;
}

bool GameState::win_value(int p, int t, bool red, bool tsumo, bool chankan) {
  int key = p | (t << 2) | (red << 8) | (tsumo << 9) | (chankan << 10);
  for (auto& e : wins)
    if (e.key == key) return e.ok;
  ScoreOutput out;
  evaluate(p, t, red, tsumo, chankan, 0, 0, out);  // may throw: publish only on success
  bool ok = out.ok;
  wins.push_back(WinCacheEntry{key, ok, std::move(out)});
  return ok;
}

void GameState::evaluate(int p, int t, bool red, bool tsumo, bool chankan, int honba_,
                         int sticks_, ScoreOutput& out) {
  ScoreInput in;
  std::copy(counts[p], counts[p] + 34, in.closed.begin());
  in.closed_aka = aka[p];
  if (!tsumo) {
    in.closed[t]++;
    if (red) in.closed_aka |= 1 << (t / 9);
  }
  bool first = !ndiscards[p] && !any_call;
  in.melds = melds[p];
  in.nmelds = nmelds[p];
  in.win_type = t;
  in.win_red = red;
  in.is_tsumo = tsumo;
  in.seat_wind = (p - dealer + 4) % 4;
  in.round_wind = round_wind;
  in.ndora = num_dora;
  for (int i = 0; i < num_dora; i++) {
    in.dora[i] = dora_indicator(i);
    in.ura[i] = ura_indicator(i);
  }
  in.honba = honba_;
  in.sticks = sticks_;
  in.riichi = riichi[p];
  in.double_riichi = double_riichi[p];
  in.ippatsu = ippatsu[p];
  in.rinshan = tsumo && rinshan;
  in.chankan = chankan;
  in.haitei = tsumo && !rinshan && tiles_left() == 0;
  in.houtei = !tsumo && !chankan && tiles_left() == 0;
  in.tenhou = tsumo && first && p == dealer;
  in.chiihou = tsumo && first && p != dealer;
  in.renhou = !tsumo && first && p != dealer && rules.renhou != 0;
  in.renhou_yakuman = rules.renhou == 2;
  in.aka_rule = rules.aka;
  in.kuitan = rules.kuitan;
  in.kiriage = rules.kiriage_mangan;
  out = ScoreOutput();
  if (g_scorer) g_scorer(in, out);
  else native_score(in, out);
}

void GameState::step(int p, int action, bool validate) {
  if (action < 0 || action >= NUM_ACTIONS)
    throw std::invalid_argument("action out of range");
  if (p < 0 || p > 3) throw std::invalid_argument("player out of range");
  if (validate && !((legal_actions(p) >> action) & 1))
    throw std::invalid_argument("illegal action " + std::to_string(action) + " for player " +
                                std::to_string(p) + " in phase " + std::to_string(phase));
  if (phase == SELF) {
    if (action < 37) {
      discard(p, action);
    } else if (action == TSUMO) {
      int d = drawn[p];
      int w[1] = {p};
      win(w, 1, -1, d >> 2, is_red(d), true, false);
    } else if (action == RIICHI) {
      declare_riichi(p);
    } else if (action >= SELF_KAN && action < SELF_KAN + 34) {
      self_kan(p, action - SELF_KAN);
    } else if (action == KYUUSHU) {
      RoundResult r;
      r.kind = R_KYUUSHU;
      r.renchan = true;
      end(std::move(r));
    } else {
      throw std::invalid_argument("action not valid in SELF phase");
    }
  } else if (phase == CALL) {
    if (!((pending >> p) & 1)) throw std::invalid_argument("player has no pending decision");
    const int saved_choice = call_choices[p];
    call_choices[p] = action;
    pending &= ~(1 << p);
    if (!pending) {
      try {
        resolve_window();
      } catch (...) {
        // a scorer failure while settling a ron happens before any other mutation
        // (win() evaluates every winner first): restore the pending decision
        if (phase == CALL) {
          pending |= 1 << p;
          call_choices[p] = saved_choice;
        }
        throw;
      }
    }
  } else {
    throw std::invalid_argument("round is over");
  }
  wins.clear();
}

void GameState::declare_riichi(int p) {
  uint8_t* c = counts[p];
  int* k = keys[p];
  int needed = 4 - nmelds[p];
  Mask mask = 0;
  Mask dm = discard_mask(p, 0);
  for (int a = 0; a < 37; a++) {
    if (!((dm >> a) & 1)) continue;
    int t = a >= DISCARD_AKA ? FIVES[a - DISCARD_AKA] : a;
    int s = TYPE_SUIT[t], w = TYPE_WEIGHT[t];
    c[t]--;
    k[s] -= w;
    if (shanten(c, k, needed) == 0) mask |= bit(a);
    c[t]++;
    k[s] += w;
  }
  riichi_declaring = true;
  riichi_mask = mask;
  declare_double = !ndiscards[p] && !any_call;
}

void GameState::discard(int p, int action) {
  int t;
  bool red;
  if (action >= DISCARD_AKA) {
    t = FIVES[action - DISCARD_AKA];
    red = true;
  } else {
    t = action;
    red = false;
  }
  remove(p, t, red);
  int d = drawn[p];
  int flags = t;
  if (red) flags |= F_RED;
  if (d >= 0 && (d >> 2) == t && is_red(d) == red) flags |= F_TSUMOGIRI;
  if (riichi_declaring)
    flags |= F_RIICHI;
  else if (ippatsu[p])
    ippatsu[p] = false;
  drawn[p] = -1;
  if (ndiscards[p] >= MAX_DISCARDS) throw std::runtime_error("too many discards");
  discards[p][ndiscards[p]++] = (uint16_t)flags;
  discarded_types[p] |= tbit(t);
  temp_furiten[p] = false;
  last_discard = flags;
  last_discarder = p;
  after_call = false;
  rinshan = false;
  if (pending_dora) {
    num_dora += pending_dora;
    pending_dora = 0;
  }
  open_window(W_DISCARD, p, t, red);
}

static bool distinct_owners(const int* owners, int n) {
  for (int i = 1; i < n; i++)
    if (owners[i] != owners[0]) return true;
  return false;
}

void GameState::open_window(int kind, int p, int t, bool red) {
  window = kind;
  window_tile = t;
  window_red = red;
  const bool no_calls = tiles_left() == 0 ||  // houtei, or a fifth kan is impossible
                        (rules.abortive_draws && kans == 4 && distinct_owners(kan_owners, kans));
  int comp = 0, pend = 0;
  for (int i = 1; i <= 3; i++) {
    int q = (p + i) % 4;
    bool complete = false;
    Mask m = window_mask(kind, p, q, t, red, no_calls, complete);
    if (complete) comp |= 1 << q;
    if (m) pend |= 1 << q;
    call_masks[q] = m;
  }
  call_masks[p] = 0;
  completes = comp;
  for (int q = 0; q < 4; q++) call_choices[q] = -1;
  if (pend) {
    pending = pend;
    phase = CALL;
  } else {
    resolve_window();
  }
}

// What seat ``q`` may do with tile ``t`` that ``p`` let go (``kind`` of window).
Mask GameState::window_mask(int kind, int p, int q, int t, bool red, bool no_calls,
                            bool& complete) {
  int s = TYPE_SUIT[t], w = TYPE_WEIGHT[t];
  uint8_t* c = counts[q];
  int* k = keys[q];
  Mask m = 0;
  c[t]++;
  k[s] += w;
  bool win_ = kind == W_CHANKAN_ANKAN ? (nmelds[q] == 0 && is_kokushi(c))
                                      : is_agari(c, k, nmelds[q] == 0);
  c[t]--;
  k[s] -= w;
  complete = win_;
  if (win_ && !furiten(q) && win_value(q, t, red, false, kind != W_DISCARD)) m |= bit(RON);
  if (kind == W_DISCARD && !riichi[q] && !no_calls) {
    int n = c[t];
    if (n >= 2 && (present[q] & ~tbit(t))) m |= bit(PON);
    if (n == 3 && kans < 4) m |= bit(DAIMINKAN);
    if (q == (p + 1) % 4 && t < 27) m |= chi_mask(q, t);
  }
  if (m) m |= bit(PASS);
  return m;
}

// A tenpai hand of ``size`` (3n+1) tiles for seat ``q`` from ``pool`` (codes: type * 2 +
// red), built as a complete hand minus one tile. Returns 1 (tenpai, not furiten on q's
// discards), 2 (tenpai but furiten: the last try) or 0 (none found); ``pick`` gets the
// chosen pool indices, earliest first (the pool is already shuffled).
int GameState::tenpai_draw(int q, const uint8_t* pool, int n, int size, SplitMix64& r,
                           int* pick) {
  int avail[34] = {0};
  for (int i = 0; i < n; i++) avail[pool[i] >> 1]++;
  const int groups = 4 - nmelds[q];
  if (3 * groups + 1 != size) return 0;
  uint8_t best[34];
  int result = 0;
  for (int attempt = 0; attempt < 64 && result != 1; attempt++) {
    int a[34];
    std::memcpy(a, avail, sizeof a);
    uint8_t c[34] = {0};
    bool pair = false;
    for (int tries = 0; tries < 40 && !pair; tries++) {
      const int t = (int)(r.next() % 34);
      if (a[t] >= 2) {
        a[t] -= 2;
        c[t] += 2;
        pair = true;
      }
    }
    if (!pair) continue;
    int made = 0;
    for (int tries = 0; tries < 200 && made < groups; tries++) {
      const uint64_t z = r.next();
      const int t = (int)(z % 34);
      if ((z >> 40) % 3 == 0) {
        if (a[t] >= 3) {
          a[t] -= 3;
          c[t] += 3;
          made++;
        }
      } else if (t < 27 && t % 9 <= 6 && a[t] && a[t + 1] && a[t + 2]) {
        for (int j = 0; j < 3; j++) {
          a[t + j]--;
          c[t + j]++;
        }
        made++;
      }
    }
    if (made < groups) continue;
    int k = (int)(r.next() % (uint64_t)(size + 1));  // drop one tile
    for (int t = 0; t < 34; t++) {
      if (k < c[t]) {
        c[t]--;
        break;
      }
      k -= c[t];
    }
    int ks[4] = {0, 0, 0, 0};
    for (int t = 0; t < 34; t++) ks[TYPE_SUIT[t]] += c[t] * TYPE_WEIGHT[t];
    const uint64_t w = waits(c, ks, nmelds[q] == 0);
    if (!w) continue;
    const bool clean = !(w & discarded_types[q]);
    if (clean || !result) {
      std::memcpy(best, c, sizeof best);
      result = clean ? 1 : 2;
    }
  }
  if (!result) return 0;
  int m = 0;
  for (int i = 0; i < n && m < size; i++) {
    const int t = pool[i] >> 1;
    if (best[t]) {
      best[t]--;
      pick[m++] = i;
    }
  }
  return result;
}

void GameState::redraw_hidden(int viewer, SplitMix64& r) {
  int pos[136], np = 0;  // unseen wall positions, as reshuffle_unseen in odds.cpp
  for (int i = live_pos; i < live_end; i++) pos[np++] = i;
  for (int i = 122 + kans; i < 126; i++) pos[np++] = i;
  for (int i = num_dora; i < 5; i++) pos[np++] = 126 + 2 * i;
  for (int i = 0; i < 5; i++) pos[np++] = 127 + 2 * i;
  uint8_t pool[136];
  int n = 0;
  for (int i = 0; i < np; i++) {
    const int tid = wall[pos[i]];
    pool[n++] = (uint8_t)((tid >> 2) * 2 + (red_index(tid) >= 0 ? 1 : 0));
  }
  int size[4] = {0, 0, 0, 0};
  bool hidden[4] = {false, false, false, false}, had_drawn[4] = {false, false, false, false};
  for (int q = 0; q < 4; q++) {
    if (q == viewer) continue;
    hidden[q] = true;
    had_drawn[q] = drawn[q] >= 0;
    for (int t = 0; t < 34; t++) {
      const bool red = (t == 4 || t == 13 || t == 22) && ((aka[q] >> (t / 9)) & 1);
      for (int j = 0; j < counts[q][t]; j++) pool[n++] = (uint8_t)(t * 2 + (red && j == 0));
      size[q] += counts[q][t];
      counts[q][t] = 0;
    }
    keys[q][0] = keys[q][1] = keys[q][2] = keys[q][3] = 0;
    present[q] = 0;
    aka[q] = 0;
  }
  r.shuffle(pool, n);
  bool used[136] = {false};
  uint8_t hand[4][14];
  int hn[4] = {0, 0, 0, 0};
  for (int q = 0; q < 4; q++) {  // riichi hands first: tenpai, not furiten
    const bool declaring = riichi_declaring && phase == CALL && q == last_discarder;
    if (!hidden[q] || !(riichi[q] || declaring)) continue;
    const int core = had_drawn[q] ? size[q] - 1 : size[q];
    uint8_t rest[136];
    int idx[136], m = 0, pick[14];
    for (int i = 0; i < n; i++)
      if (!used[i]) {
        rest[m] = pool[i];
        idx[m++] = i;
      }
    if (tenpai_draw(q, rest, m, core, r, pick))
      for (int j = 0; j < core; j++) {
        used[idx[pick[j]]] = true;
        hand[q][hn[q]++] = pool[idx[pick[j]]];
      }
  }
  int cur = 0;
  for (int q = 0; q < 4; q++) {
    if (!hidden[q]) continue;
    while (hn[q] < size[q]) {
      while (used[cur]) cur++;
      used[cur] = true;
      hand[q][hn[q]++] = pool[cur];
    }
  }
  int copy[34] = {0};
  auto to_id = [&](int code) {
    const int t = code >> 1;
    if (code & 1) return RED_IDS[t / 9];
    const int j = copy[t]++;
    return (t == 4 || t == 13 || t == 22) ? t * 4 + 1 + j % 3 : t * 4 + j % 4;
  };
  int wi = 0;
  for (int i = 0; i < n; i++)
    if (!used[i]) wall[pos[wi++]] = (uint8_t)to_id(pool[i]);
  for (int q = 0; q < 4; q++) {
    if (!hidden[q]) continue;
    for (int j = 0; j < hn[q]; j++) {
      const int id = to_id(hand[q][j]);
      add(q, id);
      if (had_drawn[q] && j == hn[q] - 1) drawn[q] = id;  // the last tile dealt
    }
    temp_furiten[q] = riichi_furiten[q] = false;
  }
  if (phase == CALL) {
    // Every call window (discard, robbing a kan) is asked again of the redealt hands, and
    // answers they gave before are dropped: they were made with the real hands. The
    // window is never resolved here; whoever is still to answer does so in the playout
    // (odds.cpp holds the viewer's own last move back, so a judged viewer is pending).
    const int p = window == W_DISCARD ? last_discarder : turn;
    const bool no_calls = tiles_left() == 0 ||
                          (rules.abortive_draws && kans == 4 && distinct_owners(kan_owners, kans));
    for (int i = 1; i <= 3; i++) {
      const int q = (p + i) % 4;
      if (!hidden[q]) continue;
      call_choices[q] = -1;
      bool complete = false;
      const Mask m = window_mask(window, p, q, window_tile, window_red, no_calls, complete);
      completes = complete ? (completes | 1 << q) : (completes & ~(1 << q));
      call_masks[q] = m;
      pending = m ? (pending | 1 << q) : (pending & ~(1 << q));
    }
    if (!pending) {
      // nobody is left to answer (the last answer was made with the real hands and the
      // redealt ones cannot call): a hidden seat passes, so the window closes in a normal
      // step and a round that ends there is recorded like any other
      for (int i = 1; i <= 3; i++) {
        const int q = (p + i) % 4;
        if (!hidden[q]) continue;
        call_masks[q] = (Mask)1 << PASS;
        pending = 1 << q;
        break;
      }
    }
  }
  wins.clear();
}

static inline void chi_tiles(int t, int action, int& a, int& b) {
  if (action == CHI_LOW) {
    a = t + 1;
    b = t + 2;
  } else if (action == CHI_MID) {
    a = t - 1;
    b = t + 1;
  } else {
    a = t - 2;
    b = t - 1;
  }
}

static inline uint64_t chi_forbid(int t, int action) {
  uint64_t f = tbit(t);
  int r = t % 9;
  if (action == CHI_LOW && r <= 5)
    f |= tbit(t + 3);
  else if (action == CHI_HIGH && r >= 3)
    f |= tbit(t - 3);
  return f;
}

Mask GameState::chi_mask(int q, int t) const {
  const uint8_t* c = counts[q];
  int r = t % 9;
  Mask m = 0;
  int total = 0;
  for (int i = 0; i < 34; i++) total += c[i];
  const int acts[3] = {CHI_LOW, CHI_MID, CHI_HIGH};
  const bool oks[3] = {r <= 6, 1 <= r && r <= 7, r >= 2};
  for (int i = 0; i < 3; i++) {
    if (!oks[i]) continue;
    int a, b;
    chi_tiles(t, acts[i], a, b);
    if (!(c[a] && c[b])) continue;
    int left = total - 2 - c[t];
    if (acts[i] == CHI_LOW && r <= 5)
      left -= c[t + 3];
    else if (acts[i] == CHI_HIGH && r >= 3)
      left -= c[t - 3];
    if (left > 0) m |= bit(acts[i]);
  }
  return m;
}

void GameState::resolve_window() {
  int p = window == W_DISCARD ? last_discarder : turn;
  int order[3] = {(p + 1) % 4, (p + 2) % 4, (p + 3) % 4};
  int rons[3], nr = 0;
  for (int q : order)
    if (call_choices[q] == RON) rons[nr++] = q;
  pending = 0;
  if (nr) {
    if (rules.multiple_ron == 2) {
      nr = 1;
    } else if (rules.multiple_ron == 0 && nr == 3 && rules.abortive_draws) {
      RoundResult r;
      r.kind = R_SANCHAHOU;
      r.renchan = true;
      end(std::move(r));
      return;
    }
    win(rons, nr, p, window_tile, window_red, false, window != W_DISCARD);
    return;
  }
  for (int q : order) {
    if ((completes >> q) & 1) {
      temp_furiten[q] = true;
      if (riichi[q]) riichi_furiten[q] = true;
    }
  }
  for (int q = 0; q < 4; q++) call_masks[q] = 0;

  if (window == W_CHANKAN) {
    finish_shouminkan(p);
    return;
  }
  if (window == W_CHANKAN_ANKAN) {
    draw(p, true);
    return;
  }
  if (riichi_declaring) {
    riichi[p] = true;
    double_riichi[p] = declare_double;
    ippatsu[p] = true;
    scores[p] -= 1000;
    sticks++;
    riichi_declaring = false;
  }
  int caller = -1, act = -1;
  for (int q : order) {
    int a = call_choices[q];
    if (a == PON || a == DAIMINKAN) {
      caller = q;
      act = a;
      break;
    }
  }
  if (caller < 0) {
    int q = order[0];
    int a = call_choices[q];
    if (a == CHI_LOW || a == CHI_MID || a == CHI_HIGH) {
      caller = q;
      act = a;
    }
  }
  if (rules.abortive_draws) {
    if (riichi[0] && riichi[1] && riichi[2] && riichi[3]) {
      RoundResult r;
      r.kind = R_SUUCHA;
      r.renchan = true;
      end(std::move(r));
      return;
    }
    if (kans == 4 && distinct_owners(kan_owners, kans)) {
      RoundResult r;
      r.kind = R_SUUKAIKAN;
      r.renchan = true;
      end(std::move(r));
      return;
    }
    if (caller < 0 && !any_call &&
        ndiscards[0] + ndiscards[1] + ndiscards[2] + ndiscards[3] == 4) {
      int f0 = discards[0][0] & 63;
      bool same = true;
      for (int q = 1; q < 4; q++)
        if ((discards[q][0] & 63) != f0) same = false;
      if (27 <= f0 && f0 <= 30 && same) {
        RoundResult r;
        r.kind = R_SUUFON;
        r.renchan = true;
        end(std::move(r));
        return;
      }
    }
  }
  if (caller >= 0)
    call(caller, act, p);
  else if (tiles_left() <= 0)
    exhaustive_draw();
  else
    draw((p + 1) % 4, false);
}

void GameState::check_pao(int q, int t, int p) {
  if (!rules.pao || t < 27) return;
  const int lo = t >= 31 ? 31 : 27, need = t >= 31 ? 3 : 4;
  int sets = 0;
  for (int i = 0; i < nmelds[q]; i++) {
    const Meld& m = melds[q][i];
    if (m.kind != M_CHI && m.t >= lo && m.t < lo + need) sets++;
  }
  if (sets == need) pao[q] = p;
}

void GameState::call(int q, int action, int p) {
  int t = window_tile;
  bool called_red = window_red;
  discards[p][ndiscards[p] - 1] |= F_CALLED;
  break_first_turn();
  uint8_t rel = (uint8_t)((p - q + 4) % 4);
  if (action == PON) {
    bool red = take_for_meld(q, t, 2) || called_red;
    melds[q][nmelds[q]++] = Meld{M_PON, (uint8_t)t, rel, red};
    open_melds[q]++;
    check_pao(q, t, p);
    after_call_(q, tbit(t));
  } else if (action == DAIMINKAN) {
    bool red = take_for_meld(q, t, 3) || called_red;
    melds[q][nmelds[q]++] = Meld{M_DAIMINKAN, (uint8_t)t, rel, red};
    open_melds[q]++;
    check_pao(q, t, p);
    kan_owners[kans++] = q;
    pending_dora++;
    drawn[q] = -1;
    draw(q, true);
  } else {
    int a, b;
    chi_tiles(t, action, a, b);
    bool red = called_red;
    red = take_for_meld(q, a, 1) || red;
    red = take_for_meld(q, b, 1) || red;
    melds[q][nmelds[q]++] = Meld{M_CHI, (uint8_t)std::min(a, t), rel, red};
    open_melds[q]++;
    after_call_(q, chi_forbid(t, action));
  }
}

void GameState::after_call_(int q, uint64_t forbid) {
  turn = q;
  phase = SELF;
  after_call = true;
  kuikae_forbid = forbid;
  drawn[q] = -1;
  rinshan = false;
}

void GameState::self_kan(int p, int t) {
  if (drawn[p] >= 0 && (drawn[p] >> 2) == t) drawn[p] = -1;
  turn = p;
  if (counts[p][t] == 4) {
    bool red = take_for_meld(p, t, 4);
    melds[p][nmelds[p]++] = Meld{M_ANKAN, (uint8_t)t, 0, red};
    kan_owners[kans++] = p;
    num_dora += 1 + pending_dora;
    pending_dora = 0;
    break_first_turn();
    if (rules.kokushi_chankan_ankan)
      open_window(W_CHANKAN_ANKAN, p, t, false);
    else
      draw(p, true);
  } else {
    bool red = take_for_meld(p, t, 1);
    open_window(W_CHANKAN, p, t, red);
  }
}

void GameState::break_first_turn() {
  any_call = true;
  for (int q = 0; q < 4; q++) ippatsu[q] = false;
}

void GameState::finish_shouminkan(int p) {
  int t = window_tile;
  for (int i = 0; i < nmelds[p]; i++) {
    Meld& m = melds[p][i];
    if (m.kind == M_PON && m.t == t) {
      m.kind = M_SHOUMINKAN;
      m.red = m.red || window_red;
      break;
    }
  }
  kan_owners[kans++] = p;
  pending_dora++;
  break_first_turn();
  draw(p, true);
}

void GameState::win(const int* winners, int n, int loser, int t, bool red, bool tsumo,
                    bool chankan) {
  // evaluate every winner before touching the state, so a scorer failure leaves the
  // round untouched (see step())
  ScoreOutput outs[3];
  for (int i = 0; i < n; i++) {
    bool first = i == 0;
    evaluate(winners[i], t, red, tsumo, chankan, first ? honba : 0, first ? sticks : 0,
             outs[i]);
    if (!outs[i].ok) throw std::runtime_error("scorer rejected a hand it accepted before");
  }
  RoundResult r;
  r.kind = tsumo ? R_TSUMO : R_RON;
  for (int i = 0; i < n; i++) {
    int w = winners[i];
    ScoreOutput& out = outs[i];
    int gain = 0;
    const int liable = pao[w];
    const int y = w == dealer ? 48000 : 32000;  // one yakuman: the liable part
    if (tsumo) {
      int base[4] = {0, 0, 0, 0}, bonus[4] = {0, 0, 0, 0}, v = 0;
      for (int q = 0; q < 4; q++) {
        if (q == w) continue;
        const bool main = w == dealer || q == dealer;
        base[q] = main ? out.main : out.additional;
        bonus[q] = main ? out.main_bonus : out.additional_bonus;
        v += base[q];
      }
      for (int q = 0; q < 4; q++) {
        if (q == w) continue;
        if (liable >= 0) {  // pao: the liable seat pays one yakuman and all honba
          int pay = (int)((long long)base[q] * (v - y) / v);
          if (q == liable) pay += y;
          r.deltas[q] -= pay;
          r.deltas[liable] -= bonus[q];
          gain += pay + bonus[q];
        } else {
          r.deltas[q] -= base[q] + bonus[q];
          gain += base[q] + bonus[q];
        }
      }
    } else {
      gain = out.main + out.main_bonus;
      if (liable >= 0 && liable != loser) {  // pao: half of one yakuman from the liable seat
        const int half = std::min(out.main, y) / 2;
        r.deltas[liable] -= half;
        r.deltas[loser] -= gain - half;
      } else {
        r.deltas[loser] -= gain;
      }
    }
    r.deltas[w] += gain + out.kyoutaku_bonus;
    HandValue hv;
    hv.han = out.han;
    hv.fu = out.fu;
    hv.main = out.main;
    hv.main_bonus = out.main_bonus;
    hv.additional = out.additional;
    hv.additional_bonus = out.additional_bonus;
    hv.kyoutaku_bonus = out.kyoutaku_bonus;
    hv.total = out.total;
    hv.yaku_level = std::move(out.yaku_level);
    hv.yaku = out.yaku.empty() ? yaku_names(out) : std::move(out.yaku);
    r.hands.push_back(std::move(hv));
    r.winners[i] = w;
  }
  r.nwinners = n;
  r.loser = loser;
  r.win_tile = t;
  sticks = 0;
  for (int q = 0; q < 4; q++) scores[q] += r.deltas[q];
  r.renchan = false;
  for (int i = 0; i < n; i++)
    if (winners[i] == dealer) r.renchan = true;
  end(std::move(r));
}

void GameState::exhaustive_draw() {
  RoundResult r;
  int tenpai = 0, ntenpai = 0;
  for (int p = 0; p < 4; p++)
    if (waits(counts[p], keys[p], nmelds[p] == 0)) {
      tenpai |= 1 << p;
      ntenpai++;
    }
  int nagashi[4], nn = 0;
  if (rules.nagashi_mangan) {
    for (int p = 0; p < 4; p++) {
      if (!ndiscards[p]) continue;
      bool all = true;
      for (int i = 0; i < ndiscards[p]; i++) {
        int f = discards[p][i];
        if (!is_yaochuu(f & 63) || (f & F_CALLED)) {
          all = false;
          break;
        }
      }
      if (all) nagashi[nn++] = p;
    }
  }
  if (nn) {
    for (int i = 0; i < nn; i++) {
      int p = nagashi[i];
      for (int q = 0; q < 4; q++) {
        if (q == p) continue;
        int pay = (p == dealer || q == dealer) ? 4000 : 2000;
        r.deltas[q] -= pay;
        r.deltas[p] += pay;
      }
      r.winners[i] = p;
    }
    r.nwinners = nn;
    r.kind = R_NAGASHI;
  } else {
    if (ntenpai > 0 && ntenpai < 4)
      for (int p = 0; p < 4; p++)
        r.deltas[p] = ((tenpai >> p) & 1) ? 3000 / ntenpai : -3000 / (4 - ntenpai);
    r.kind = R_RYUUKYOKU;
  }
  for (int q = 0; q < 4; q++) scores[q] += r.deltas[q];
  r.tenpai_mask = tenpai;
  r.renchan = (tenpai >> dealer) & 1;
  end(std::move(r));
}

void GameState::end(RoundResult&& r) {
  result = std::move(r);
  has_result = true;
  phase = ROUND_END;
  pending = 0;
}

// =====================================================================================
// Game (game.py)
// =====================================================================================

Game::Game(const Rules& r, uint64_t seed, const uint8_t* first_wall)
    : rules(r), state(r, seed) {
  for (int p = 0; p < 4; p++) scores[p] = r.start_points;
  start_round(first_wall);
}

void Game::reset(uint64_t seed) {
  state.rng = SplitMix64(seed);
  for (int p = 0; p < 4; p++) {
    scores[p] = rules.start_points;
    ranking[p] = p;
    final_points[p] = 0.0;
  }
  round_wind = kyoku = honba = sticks = 0;
  history.clear();
  over = false;
  start_round(nullptr);
}

void Game::start_round(const uint8_t* wall) {
  state.new_round(wall, kyoku, round_wind, scores, honba, sticks);
}

bool Game::step(int p, int action, bool validate) {
  if (over) throw std::invalid_argument("game is over");
  state.step(p, action, validate);
  if (state.phase != ROUND_END) return false;
  finish_round(std::move(state.result));
  return true;
}

void Game::finish_round(RoundResult&& res) {
  history.push_back(HistoryEntry{round_wind, kyoku, honba, std::move(res)});
  const RoundResult& r = history.back().result;
  for (int q = 0; q < 4; q++) scores[q] = state.scores[q];
  sticks = state.sticks;
  bool renchan = r.renchan;
  if (is_win_kind(r.kind))
    honba = renchan ? honba + 1 : 0;
  else
    honba++;
  int last_wind = rules.hanchan ? 1 : 0;
  auto lt = [](int a1, int a2, int b1, int b2) { return a1 < b1 || (a1 == b1 && a2 < b2); };
  bool cur_ge_last = !lt(round_wind, kyoku, last_wind, 3);
  int top = *std::max_element(scores, scores + 4);
  int target = rules.return_points;
  bool end_ = false;
  int mn = *std::min_element(scores, scores + 4);
  if (rules.bust_ends_game && mn < 0) {
    end_ = true;
  } else if (cur_ge_last) {
    int leader = 0;
    for (int q = 1; q < 4; q++)
      if (scores[q] > scores[leader]) leader = q;
    if (renchan) {
      end_ = rules.agari_yame && leader == kyoku && top >= target &&
             !is_abortive_kind(r.kind);
    } else if (top >= target || !lt(round_wind, kyoku, last_wind + 1, 3)) {
      end_ = true;
    }
  }
  if (end_) {
    finish_game();
    return;
  }
  if (!renchan) {
    kyoku++;
    if (kyoku == 4) {
      kyoku = 0;
      round_wind++;
    }
  }
  start_round(nullptr);
}

void Game::finish_game() {
  over = true;
  int order[4] = {0, 1, 2, 3};
  std::stable_sort(order, order + 4, [&](int a, int b) { return scores[a] > scores[b]; });
  scores[order[0]] += sticks * 1000;
  sticks = 0;
  double oka = 4.0 * (rules.return_points - rules.start_points) / 1000;
  for (int rank = 0; rank < 4; rank++) {
    int p = order[rank];
    ranking[rank] = p;
    final_points[p] = double(scores[p] - rules.return_points) / 1000 + rules.uma[rank];
    if (rank == 0) final_points[p] += oka;
  }
}

// =====================================================================================
// encoding (encode.py)
// =====================================================================================

int obs_size(bool oracle) { return (NUM_PLANES + (oracle ? ORACLE_PLANES : 0)) * 34 + NUM_SCALARS; }

static inline int dora_of(int i) {
  if (i < 27) return i - i % 9 + (i % 9 + 1) % 9;
  return i < 31 ? 27 + (i - 26) % 4 : 31 + (i - 30) % 3;
}

static inline void meld_types(int kind, int t, int* out, int& n) {
  if (kind == M_CHI) {
    out[0] = t;
    out[1] = t + 1;
    out[2] = t + 2;
    n = 3;
  } else if (kind == M_PON) {
    out[0] = out[1] = out[2] = t;
    n = 3;
  } else {
    out[0] = out[1] = out[2] = out[3] = t;
    n = 4;
  }
}

void encode(const GameState& st, int p, bool oracle, float* out) {
  if (p < 0 || p > 3) throw std::invalid_argument("player out of range");
  const int n_planes = NUM_PLANES + (oracle ? ORACLE_PLANES : 0);
  const int n = n_planes * 34;
  std::fill(out, out + n + NUM_SCALARS, 0.0f);
  float* buf = out;
  const uint8_t* c = st.counts[p];
  for (int t = 0; t < 34; t++)
    for (int j = 0; j < c[t]; j++) buf[j * 34 + t] = 1.0f;
  int ak = st.aka[p];
  if (ak & 1) buf[4 * 34 + 4] = 1.0f;
  if (ak & 2) buf[4 * 34 + 13] = 1.0f;
  if (ak & 4) buf[4 * 34 + 22] = 1.0f;
  if (st.drawn[p] >= 0) buf[5 * 34 + (st.drawn[p] >> 2)] = 1.0f;
  for (int i = 0; i < st.num_dora; i++) {
    int t = st.dora_indicator(i) >> 2;
    buf[6 * 34 + t] += 1.0f;
    buf[7 * 34 + dora_of(t)] += 1.0f;
  }
  if (st.phase == CALL) buf[8 * 34 + st.window_tile] = 1.0f;
  for (int r = 0; r < 4; r++) {
    int q = (p + r) % 4;
    int base = (9 + 10 * r) * 34;
    for (int i = 0; i < st.nmelds[q]; i++) {
      int ts[4], nt;
      meld_types(st.melds[q][i].kind, st.melds[q][i].t, ts, nt);
      for (int j = 0; j < nt; j++) buf[base + ts[j]] += 1.0f;
    }
    int nd = st.ndiscards[q];
    if (nd) {
      int b1 = base + 34;
      for (int i = 0; i < nd; i++) {
        int x = st.discards[q][i], t = x & 63;
        buf[b1 + t] += 1.0f;
        if (x & F_CALLED) buf[b1 + 34 + t] += 1.0f;
        if (x & F_TSUMOGIRI) buf[b1 + 68 + t] += 1.0f;
        if (x & F_RIICHI) buf[b1 + 102 + t] = 1.0f;
      }
      int b = base + 5 * 34;
      for (int i = nd - 1; i >= std::max(0, nd - 5); i--) {
        buf[b + (st.discards[q][i] & 63)] = 1.0f;
        b += 34;
      }
    }
  }
  if (oracle) {
    int o = NUM_PLANES * 34;
    for (int r = 1; r <= 3; r++) {
      const uint8_t* cq = st.counts[(p + r) % 4];
      int b = o + (r - 1) * 34;
      for (int t = 0; t < 34; t++)
        if (cq[t]) buf[b + t] = cq[t];
    }
    for (int i = 0; i < st.num_dora; i++) buf[o + 3 * 34 + (st.ura_indicator(i) >> 2)] += 1.0f;
    int b = o + 4 * 34;
    for (int i = st.live_pos; i < st.live_end; i++) buf[b + (st.wall[i] >> 2)] += 1.0f;
    if (st.live_pos < st.live_end) buf[o + 5 * 34 + (st.wall[st.live_pos] >> 2)] = 1.0f;
    // this seat's next 4 draws if nobody calls (encode.own_draws)
    int i = st.live_pos + ((p - st.turn - 1) % 4 + 4) % 4;
    for (int k = 0; k < 4 && i < st.live_end; k++, i += 4)
      buf[o + (6 + k) * 34 + (st.wall[i] >> 2)] = 1.0f;
    for (int r = 1; r <= 3; r++) {
      int q = (p + r) % 4;
      int n = 0;
      for (int t = 0; t < 34; t++) n += st.counts[q][t];
      if (n % 3 != 1) continue;
      int k[4];
      for (int s = 0; s < 4; s++) k[s] = st.keys[q][s];
      uint64_t w = waits(st.counts[q], k, st.nmelds[q] == 0);
      for (int t = 0; t < 34; t++)
        if (w >> t & 1) buf[o + (9 + r) * 34 + t] = 1.0f;
    }
  }
  float* sc = out + n;
  sc[(p - st.dealer + 4) % 4] = 1.0f;
  sc[4 + st.round_wind % 4] = 1.0f;
  for (int r = 0; r < 4; r++) {
    int q = (p + r) % 4;
    if (st.riichi[q]) sc[8 + r] = 1.0f;
    sc[12 + r] = (float)(st.scores[q] / 100000.0);
  }
  sc[16 + (st.dealer - p + 4) % 4] = 1.0f;
  if (st.phase == CALL) {
    int src = st.window == W_DISCARD ? st.last_discarder : st.turn;
    sc[20 + (src - p + 4) % 4] = 1.0f;
  }
  sc[24] = (float)(st.honba / 10.0);
  sc[25] = (float)(st.sticks / 10.0);
  sc[26] = (float)(st.tiles_left() / 70.0);
  sc[27] = (float)(st.kans / 4.0);
  bool own = st.phase == SELF && st.turn == p;
  sc[28] = own ? 1.0f : 0.0f;
  sc[29] = st.phase == CALL ? 1.0f : 0.0f;
  sc[30] = (own && st.riichi_declaring) ? 1.0f : 0.0f;
}

// =====================================================================================
// Native heuristic bot (agents.py HeuristicAgent)
// =====================================================================================

static const bool YAOCHUU_T[34] = {1, 0, 0, 0, 0, 0, 0, 0, 1, 1, 0, 0, 0, 0, 0, 0, 0, 1,
                                   1, 0, 0, 0, 0, 0, 0, 0, 1, 1, 1, 1, 1, 1, 1, 1};

int ukeire_after(uint8_t* c, int* keys, int needed, const int* unseen, bool closed, int s0) {
  if (s0 < 0) return 0;
  bool cand[34] = {};
  for (int u = 0; u < 34; u++) {
    if (!c[u]) continue;
    cand[u] = true;
    if (u < 27) {
      const int r = u % 9;
      for (int d = -2; d <= 2; d++)
        if (d && r + d >= 0 && r + d <= 8) cand[u + d] = true;
    }
  }
  int n = 0;
  for (int u = 0; u < 34; u++) {
    if (!(cand[u] || (closed && YAOCHUU_T[u])) || !unseen[u] || c[u] >= 4) continue;
    const int su = TYPE_SUIT[u], wu = TYPE_WEIGHT[u];
    c[u]++;
    keys[su] += wu;
    if (shanten(c, keys, needed) < s0) n += unseen[u];
    c[u]--;
    keys[su] -= wu;
  }
  return n;
}

namespace {

struct HView {
  const GameState& st;
  int p, seat_wind;
  bool yakuhai(int t) const {
    return t >= 31 || t == 27 + seat_wind || t == 27 + st.round_wind;
  }
  bool has_yaku_meld() const {
    for (int i = 0; i < st.nmelds[p]; i++) {
      const Meld& m = st.melds[p][i];
      if (m.kind != M_CHI && yakuhai(m.t)) return true;
    }
    return false;
  }
  void unseen(int* u) const {
    for (int t = 0; t < 34; t++) u[t] = 4 - st.counts[p][t];
    for (int q = 0; q < 4; q++) {
      for (int i = 0; i < st.ndiscards[q]; i++) {
        const int d = st.discards[q][i];
        if (!(d & F_CALLED)) u[d & 63]--;
      }
      for (int i = 0; i < st.nmelds[q]; i++) {
        int ts[4], n;
        meld_types(st.melds[q][i].kind, st.melds[q][i].t, ts, n);
        for (int j = 0; j < n; j++) u[ts[j]]--;
      }
    }
    for (int i = 0; i < st.num_dora; i++) u[st.dora_indicator(i) >> 2]--;
  }
  int value(int t, int a) const {
    int v;
    if (t >= 27)
      v = yakuhai(t) ? 2 : 0;
    else if (YAOCHUU_T[t])
      v = 1;
    else if (t % 9 == 1 || t % 9 == 7)
      v = 3;
    else
      v = 4;
    if (a >= DISCARD_AKA) v += 5;
    for (int i = 0; i < st.num_dora; i++)
      if (dora_of(st.dora_indicator(i) >> 2) == t) v += 5;
    return v;
  }
  int danger(int t, const int* threats, int nthreats, const int* u) const {
    int total = 0;
    for (int k = 0; k < nthreats; k++) {
      const int q = threats[k];
      uint64_t pond = 0;
      for (int i = 0; i < st.ndiscards[q]; i++) pond |= tbit(st.discards[q][i] & 63);
      if ((pond >> t) & 1) continue;
      if (t >= 27) {
        total += u[t] <= 1 ? 1 : 3;
        continue;
      }
      const int r = t % 9;
      const bool low = r >= 3 && ((pond >> (t - 3)) & 1);
      const bool high = r <= 5 && ((pond >> (t + 3)) & 1);
      if (r == 0 || r == 8)
        total += (low || high) ? 2 : 6;
      else if (r == 1 || r == 2 || r == 6 || r == 7)
        total += (low || high) ? 4 : 8;
      else
        total += (low && high) ? 5 : ((low || high) ? 8 : 10);
    }
    return total;
  }
};

inline int discard_type(int a) { return a < DISCARD_AKA ? a : FIVES[a - DISCARD_AKA]; }

int heuristic_call(const HView& v, Mask mask, int nthreats) {
  const Mask chi_bits = bit(CHI_LOW) | bit(CHI_MID) | bit(CHI_HIGH);
  if (nthreats || !(mask & (bit(PON) | chi_bits))) return PASS;
  const GameState& st = v.st;
  const int p = v.p, t = st.window_tile;
  uint8_t c[34];
  int k[4];
  std::memcpy(c, st.counts[p], 34);
  std::memcpy(k, st.keys[p], sizeof k);
  const int needed = 4 - st.nmelds[p];
  const int s_now = shanten(c, k, needed);
  const bool has_yaku = v.has_yaku_meld();
  if ((mask >> PON) & 1) {
    if (v.yakuhai(t) && c[t] >= 2) return PON;
    if (has_yaku) {
      const int s = TYPE_SUIT[t], w = TYPE_WEIGHT[t];
      c[t] -= 2;
      k[s] -= 2 * w;
      const int sh = shanten(c, k, needed - 1);
      c[t] += 2;
      k[s] += 2 * w;
      if (sh < s_now) return PON;
    }
  }
  if (has_yaku && (mask & chi_bits)) {
    for (int a = CHI_LOW; a <= CHI_HIGH; a++) {
      if (!((mask >> a) & 1)) continue;
      int x, y;
      if (a == CHI_LOW) {
        x = t + 1;
        y = t + 2;
      } else if (a == CHI_MID) {
        x = t - 1;
        y = t + 1;
      } else {
        x = t - 2;
        y = t - 1;
      }
      c[x]--;
      k[TYPE_SUIT[x]] -= TYPE_WEIGHT[x];
      c[y]--;
      k[TYPE_SUIT[y]] -= TYPE_WEIGHT[y];
      const int sh = shanten(c, k, needed - 1);
      c[x]++;
      k[TYPE_SUIT[x]] += TYPE_WEIGHT[x];
      c[y]++;
      k[TYPE_SUIT[y]] += TYPE_WEIGHT[y];
      if (sh < s_now) return a;
    }
  }
  return PASS;
}

}  // namespace

int heuristic_act(const GameState& st, int p, Mask mask) {
  if (mask & (bit(TSUMO) | bit(RON))) return ((mask >> TSUMO) & 1) ? TSUMO : RON;
  HView v{st, p, ((p - st.dealer) % 4 + 4) % 4};
  int threats[3], nthreats = 0;
  for (int q = 0; q < 4; q++)
    if (q != p && st.riichi[q]) threats[nthreats++] = q;
  if (st.phase == CALL) return heuristic_call(v, mask, nthreats);
  if ((mask >> KYUUSHU) & 1) return KYUUSHU;
  uint8_t c[34];
  int k[4];
  std::memcpy(c, st.counts[p], 34);
  std::memcpy(k, st.keys[p], sizeof k);
  const int needed = 4 - st.nmelds[p];
  bool closed = true;
  for (int i = 0; i < st.nmelds[p]; i++)
    if (st.melds[p][i].kind != M_ANKAN) closed = false;
  const int s_now = shanten(c, k, needed);
  const bool defending = nthreats && s_now - 1 >= 1 && !st.riichi[p];
  if (!defending && ((mask >> RIICHI) & 1)) return RIICHI;
  if (!defending) {
    for (int t = 0; t < 34; t++) {
      if (!((mask >> (SELF_KAN + t)) & 1)) continue;
      const int s = TYPE_SUIT[t], w = TYPE_WEIGHT[t];
      int sh;
      if (c[t] == 4) {
        c[t] -= 4;
        k[s] -= 4 * w;
        sh = shanten(c, k, needed - 1);
        c[t] += 4;
        k[s] += 4 * w;
      } else {
        c[t] -= 1;
        k[s] -= w;
        sh = shanten(c, k, needed);
        c[t] += 1;
        k[s] += w;
      }
      if (sh <= s_now) return SELF_KAN + t;
    }
  }
  int discards[37], nd = 0;
  for (int a = 0; a < 37; a++)
    if ((mask >> a) & 1) discards[nd++] = a;
  if (nd == 1) return discards[0];
  int u[34];
  v.unseen(u);
  struct Cand {
    int key[4];
    int a, t, sh;
  };
  Cand best[37];
  int nb = 0;
  for (int i = 0; i < nd; i++) {
    const int a = discards[i], t = discard_type(a);
    const int s = TYPE_SUIT[t], w = TYPE_WEIGHT[t];
    c[t]--;
    k[s] -= w;
    const int sh = shanten(c, k, needed);
    c[t]++;
    k[s] += w;
    Cand cd{{sh, 0, 0, 0}, a, t, sh};
    if (defending) {
      cd.key[0] = v.danger(t, threats, nthreats, u);
      cd.key[1] = sh;
      cd.key[3] = v.value(t, a);
    }
    if (nb == 0 || std::lexicographical_compare(cd.key, cd.key + 4, best[0].key,
                                                best[0].key + 4)) {
      best[0] = cd;
      nb = 1;
    } else if (std::equal(cd.key, cd.key + 4, best[0].key)) {
      best[nb++] = cd;
    }
  }
  if (nb == 1) return best[0].a;
  int choice = -1, ck[5] = {0, 0, 0, 0, 0};
  for (int i = 0; i < nb; i++) {
    const Cand& cd = best[i];
    const int s = TYPE_SUIT[cd.t], w = TYPE_WEIGHT[cd.t];
    c[cd.t]--;
    k[s] -= w;
    const int uk = cd.sh >= 0 ? ukeire_after(c, k, needed, u, closed, cd.sh) : 0;
    c[cd.t]++;
    k[s] += w;
    const int key[5] = {cd.key[0], cd.key[1], -uk, v.value(cd.t, cd.a), cd.a};
    if (choice < 0 || std::lexicographical_compare(key, key + 5, ck, ck + 5)) {
      choice = cd.a;
      std::memcpy(ck, key, sizeof ck);
    }
  }
  return choice;
}

// =====================================================================================
// VecEnv (env.py)
// =====================================================================================

VecEnv::VecEnv(int k, const Rules& r, const RewardConfig& rw, uint64_t seed, bool oracle_,
               bool round_episode_, int bots_)
    : num_envs(k),
      size(obs_size(oracle_)),
      oracle(oracle_),
      round_episode(round_episode_),
      rules(r),
      reward(rw),
      next_seed(seed),
      current(k, -1),
      legal(k, 0),
      done_flag(k, true),
      obs((size_t)k * obs_size(oracle_)),
      mask((size_t)k * NUM_ACTIONS),
      seat(k),
      rewards((size_t)k * 4),
      done(k),
      bots(bots_),
      seat_rng(seed ^ 0x9E3779B97F4A7C15ULL),
      bot_mask((size_t)k * 4) {
  if (bots < 0 || bots > 3) throw std::invalid_argument("bots: 0..3");
  init_tables();
  games.reserve(k);
  for (int i = 0; i < k; i++) games.emplace_back(r, 0);
}

void VecEnv::reset_env(int i) {
  games[i].reset(next_seed++);
  done_flag[i] = false;
  uint8_t* bm = &bot_mask[(size_t)i * 4];
  for (int q = 0; q < 4; q++) bm[q] = 0;
  if (bots) {
    uint8_t seats[4] = {0, 1, 2, 3};
    seat_rng.shuffle(seats, 4);
    for (int j = 0; j < bots; j++) bm[seats[j]] = 1;
  }
  int buf[4];
  games[i].state.to_act(buf);
  current[i] = buf[0];
}

void VecEnv::write(int i) {
  GameState& st = games[i].state;
  int p = current[i];
  seat[i] = p;
  encode(st, p, oracle, &obs[(size_t)i * size]);
  Mask m = st.legal_actions(p);
  legal[i] = m;
  uint8_t* row = &mask[(size_t)i * NUM_ACTIONS];
  for (int a = 0; a < NUM_ACTIONS; a++) row[a] = (uint8_t)((m >> a) & 1);
}

void VecEnv::reset() {
  for (int i = 0; i < num_envs; i++) {
    reset_env(i);
    if (bots) {
      double scratch[4] = {0.0, 0.0, 0.0, 0.0};
      advance(i, scratch);
    }
    write(i);
  }
}

bool VecEnv::apply(int i, int p, int a, double* r) {
  Game& g = games[i];
  if (!g.step(p, a, false)) return false;
  const RoundResult& res = g.history.back().result;
  const double w = reward.round_delta / 1000.0;
  if (w != 0.0)
    for (int q = 0; q < 4; q++) r[q] += res.deltas[q] * w;
  if (round_episode) return true;
  if (!g.over) return false;
  for (int q = 0; q < 4; q++) {
    double gq = 0.0;
    if (reward.final_points != 0.0) gq += reward.final_points * g.final_points[q];
    if (reward.use_placement) {
      int rank = 0;
      while (g.ranking[rank] != q) rank++;
      gq += reward.placement[rank];
    }
    r[q] += gq;
  }
  return true;
}

bool VecEnv::advance(int i, double* r) {
  // Play bot seats until a learner decides. Rewards up to the first episode end go to
  // ``r`` (returns true if that end happened); rewards of a following episode before
  // the learner's first decision are dropped, like for any seat that has not acted yet.
  double scratch[4] = {0.0, 0.0, 0.0, 0.0};
  double* acc = r;
  bool ended = false;
  int buf[4];
  for (;;) {
    games[i].state.to_act(buf);
    current[i] = buf[0];
    if (!bot_mask[(size_t)i * 4 + current[i]]) return ended;
    GameState& st = games[i].state;
    const int p = current[i];
    const int a = heuristic_act(st, p, st.legal_actions(p));
    if (apply(i, p, a, acc)) {
      if (acc == r) ended = true;
      acc = scratch;
      episodes++;
      reset_env(i);
    }
  }
}

void VecEnv::step(const int64_t* actions) {
  for (int i = 0; i < num_envs; i++) {
    const int64_t a64 = actions[i];
    if (a64 < 0 || a64 >= NUM_ACTIONS || !((legal[i] >> a64) & 1))
      throw std::invalid_argument("illegal action " + std::to_string(a64) + " in env " +
                                  std::to_string(i));
    double r[4] = {0.0, 0.0, 0.0, 0.0};
    bool ended = apply(i, current[i], (int)a64, r);
    if (ended) {
      episodes++;
      reset_env(i);
    }
    if (bots) {
      double scratch[4] = {0.0, 0.0, 0.0, 0.0};
      if (advance(i, ended ? scratch : r)) ended = true;
    } else if (!ended) {
      int buf[4];
      games[i].state.to_act(buf);
      current[i] = buf[0];
    }
    for (int q = 0; q < 4; q++) rewards[(size_t)i * 4 + q] = (float)(0.0 + r[q]);
    done[i] = ended;
    write(i);
  }
}

}  // namespace mj
