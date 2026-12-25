// C++ core of the mahjong playground engine (#56).
//
// A line-by-line port of the Python reference (src/mahjong_playground/engine.py,
// game.py, encode.py, rewards.py, env.py). Same action space, same semantics, same
// PRNG; parity is enforced by tests/test_native.py. No heap allocation per step.
#pragma once

#include <array>
#include <cstdint>
#include <functional>
#include <string>
#include <vector>

namespace mj {

// 81 action bits. GCC and Clang have a native 128-bit integer; MSVC doesn't (#78), so it
// gets this two-word stand-in with the few operators the engine uses. MJ_PORTABLE_MASK
// forces it on GCC/Clang too, so the parity tests can check it on Linux.
#if defined(__SIZEOF_INT128__) && !defined(MJ_PORTABLE_MASK)
using Mask = unsigned __int128;
#else
struct Mask {
  uint64_t lo = 0, hi = 0;
  constexpr Mask() = default;
  constexpr Mask(uint64_t v) : lo(v), hi(0) {}  // NOLINT: implicit, like an integer
  constexpr Mask(uint64_t l, uint64_t h) : lo(l), hi(h) {}
  constexpr explicit operator bool() const { return lo || hi; }
  constexpr explicit operator uint64_t() const { return lo; }
  constexpr explicit operator uint8_t() const { return (uint8_t)lo; }
  friend constexpr Mask operator|(Mask a, Mask b) { return {a.lo | b.lo, a.hi | b.hi}; }
  friend constexpr Mask operator&(Mask a, Mask b) { return {a.lo & b.lo, a.hi & b.hi}; }
  friend constexpr Mask operator^(Mask a, Mask b) { return {a.lo ^ b.lo, a.hi ^ b.hi}; }
  constexpr Mask operator~() const { return {~lo, ~hi}; }
  friend constexpr Mask operator-(Mask a, Mask b) {
    return {a.lo - b.lo, a.hi - b.hi - (a.lo < b.lo ? 1u : 0u)};
  }
  constexpr Mask operator<<(int n) const {
    if (n <= 0) return n == 0 ? *this : Mask();
    if (n >= 128) return {};
    if (n >= 64) return {0, lo << (n - 64)};
    return {lo << n, (hi << n) | (lo >> (64 - n))};
  }
  constexpr Mask operator>>(int n) const {
    if (n <= 0) return n == 0 ? *this : Mask();
    if (n >= 128) return {};
    if (n >= 64) return {hi >> (n - 64), 0};
    return {(lo >> n) | (hi << (64 - n)), hi >> n};
  }
  Mask& operator|=(Mask b) { return *this = *this | b; }
  Mask& operator&=(Mask b) { return *this = *this & b; }
  friend constexpr bool operator==(Mask a, Mask b) { return a.lo == b.lo && a.hi == b.hi; }
};
#endif

constexpr int NUM_ACTIONS = 81;
constexpr int DISCARD_AKA = 34, RIICHI = 37, CHI_LOW = 38, CHI_MID = 39, CHI_HIGH = 40,
              PON = 41, DAIMINKAN = 42, SELF_KAN = 43, TSUMO = 77, RON = 78, KYUUSHU = 79,
              PASS = 80;
constexpr int M_CHI = 0, M_PON = 1, M_DAIMINKAN = 2, M_ANKAN = 3, M_SHOUMINKAN = 4;
constexpr int SELF = 0, CALL = 1, ROUND_END = 2;
constexpr int W_DISCARD = 0, W_CHANKAN = 1, W_CHANKAN_ANKAN = 2;
constexpr int F_RED = 1 << 6, F_TSUMOGIRI = 1 << 7, F_RIICHI = 1 << 8, F_CALLED = 1 << 9;
constexpr int HAND_SIZE = 13, LIVE_START = 52, DEAD_START = 122;
constexpr int FIVES[3] = {4, 13, 22};

enum ResultKind {
  R_TSUMO, R_RON, R_RYUUKYOKU, R_NAGASHI, R_KYUUSHU, R_SUUFON, R_SUUCHA, R_SUUKAIKAN,
  R_SANCHAHOU
};
extern const char* const RESULT_NAMES[9];
inline bool is_win_kind(int k) { return k == R_TSUMO || k == R_RON; }
inline bool is_abortive_kind(int k) { return k >= R_KYUUSHU; }

struct Rules {
  bool aka = true, kuitan = true;
  bool hanchan = true;  // false = tonpuusen
  int start_points = 25000, return_points = 30000;
  int uma[4] = {20, 10, -10, -20};
  int multiple_ron = 0;  // 0 double, 1 all, 2 atamahane
  bool abortive_draws = true, nagashi_mangan = true, kiriage_mangan = false,
       agari_yame = true, kokushi_chankan_ankan = false, bust_ends_game = true;
  bool pao = true;  // liability for feeding the last daisangen / daisuushii set
  int renhou = 0;   // 0 off, 1 mangan (5 han), 2 yakuman
};

struct Meld {
  uint8_t kind, t, rel;
  bool red;
};

// --- scoring bridge -------------------------------------------------------------
struct ScoreInput {
  std::array<uint8_t, 34> closed;  // incl. the win tile
  int closed_aka;
  const Meld* melds;
  int nmelds;
  int win_type;
  bool win_red, is_tsumo;
  int seat_wind, round_wind;
  int dora[5], ura[5], ndora;
  int honba, sticks;
  bool riichi, double_riichi, ippatsu, rinshan, chankan, haitei, houtei, tenhou, chiihou;
  bool aka_rule, kuitan, kiriage;
  bool renhou = false, renhou_yakuman = false;
};
struct ScoreOutput {
  bool ok = false;  // false = no yaku / invalid
  int han = 0, fu = 0;
  int main = 0, main_bonus = 0, additional = 0, additional_bonus = 0, kyoutaku_bonus = 0;
  int total = 0;
  std::string yaku_level;
  std::vector<std::string> yaku;  // names (set by a custom scorer), or empty: see yaku_ids
  uint8_t yaku_ids[24];           // native scorer: library yaku ids, in order
  int nyaku = 0, dora = 0, aka = 0, ura = 0;
};
using Scorer = std::function<void(const ScoreInput&, ScoreOutput&)>;
void set_scorer(Scorer s);  // empty = the native scorer (default)
void native_score(const ScoreInput& in, ScoreOutput& out);  // score.cpp (#59)
std::vector<std::string> yaku_names(const ScoreOutput& out);

// --- hand evaluation ----------------------------------------------------------------
extern const int TYPE_SUIT[34];
extern const int TYPE_WEIGHT[34];
void init_tables();  // idempotent, thread-safe
bool is_agari_regular(const int* keys);
bool is_agari(const uint8_t* c, const int* keys, bool closed);
bool is_kokushi(const uint8_t* c);
int shanten_regular(const int* keys, int melds_needed);
int shanten(const uint8_t* c, const int* keys, int melds_needed);
uint64_t waits(const uint8_t* c, int* keys, bool closed);  // bit t = wait on type t
void suit_keys(const uint8_t* c, int* keys);

// --- PRNG (bit-identical to rng.py) ---------------------------------------------------
struct SplitMix64 {
  uint64_t state;
  explicit SplitMix64(uint64_t seed = 0) : state(seed) {}
  uint64_t next();
  void shuffle(uint8_t* items, int n);
};

// --- round state ------------------------------------------------------------------
struct HandValue {
  int han = 0, fu = 0;
  int main = 0, main_bonus = 0, additional = 0, additional_bonus = 0, kyoutaku_bonus = 0;
  int total = 0;
  std::string yaku_level;
  std::vector<std::string> yaku;
};

struct RoundResult {
  int kind = R_RYUUKYOKU;
  int winners[3] = {-1, -1, -1};
  int nwinners = 0;
  int loser = -1, win_tile = -1;
  int deltas[4] = {0, 0, 0, 0};
  int tenpai_mask = 0;
  bool renchan = false;
  std::vector<HandValue> hands;
};

constexpr int MAX_DISCARDS = 32;

struct WinCacheEntry {
  int key;
  bool ok;
  ScoreOutput out;
};

class GameState {
 public:
  Rules rules;
  SplitMix64 rng;
  std::array<uint8_t, 136> wall{};
  int live_pos = 0, live_end = 0, num_dora = 1, pending_dora = 0;
  uint8_t counts[4][34]{};
  int keys[4][4]{};
  uint64_t present[4]{};
  int aka[4]{};
  int drawn[4]{};
  uint16_t discards[4][MAX_DISCARDS]{};
  int ndiscards[4]{};
  uint64_t discarded_types[4]{};
  Meld melds[4][4]{};
  int nmelds[4]{};
  int open_melds[4]{};
  int kans = 0;
  int kan_owners[4]{};
  int dealer = 0, round_wind = 0;
  int scores[4]{};
  int honba = 0, sticks = 0;
  int turn = 0, phase = ROUND_END;
  int last_discard = -1, last_discarder = -1;
  int window = W_DISCARD, window_tile = -1;
  bool window_red = false;
  int completes = 0;
  Mask call_masks[4]{};
  int call_choices[4]{};
  int pending = 0;
  bool riichi[4]{}, double_riichi[4]{}, ippatsu[4]{};
  bool riichi_declaring = false;
  Mask riichi_mask = 0;
  bool declare_double = false;
  bool temp_furiten[4]{}, riichi_furiten[4]{};
  bool any_call = false, after_call = false;
  uint64_t kuikae_forbid = 0;
  bool rinshan = false;
  int pao[4] = {-1, -1, -1, -1};  // seat liable for this player's daisangen/daisuushii
  bool has_result = false;
  RoundResult result;
  std::vector<WinCacheEntry> wins;  // cleared after every step (capacity kept)

  explicit GameState(const Rules& r = Rules(), uint64_t seed = 0);
  void new_round(const uint8_t* wall_or_null, int dealer, int round_wind, const int* scores,
                 int honba, int sticks);
  int tiles_left() const { return live_end - live_pos; }
  int to_act(int* out) const;  // returns count
  Mask legal_actions(int p);
  void step(int p, int action, bool validate = true);
  // Monte Carlo from one seat's point of view (odds.cpp, move review): every tile
  // ``viewer`` cannot see is redealt; riichi hands stay tenpai and not furiten. ``viewer``
  // 4: nobody's view (every concealed hand redealt).
  void redraw_hidden(int viewer, SplitMix64& r);
  int dora_indicator(int i) const { return wall[126 + 2 * i]; }
  int ura_indicator(int i) const { return wall[127 + 2 * i]; }

 private:
  void add(int p, int tid);
  void remove(int p, int t, bool red);
  bool take_for_meld(int p, int t, int n);
  void draw(int p, bool rinshan_draw);
  Mask discard_mask(int p, uint64_t forbid) const;
  int discard_action(int tid) const;
  Mask self_mask(int p);
  bool is_red(int tid) const;
  bool can_kan() const;
  bool riichi_ankan_ok(int p, int t);
  bool furiten(int p);
  bool win_value(int p, int t, bool red, bool tsumo, bool chankan);
  void evaluate(int p, int t, bool red, bool tsumo, bool chankan, int honba, int sticks,
                ScoreOutput& out);
  void declare_riichi(int p);
  void discard(int p, int action);
  void open_window(int kind, int p, int t, bool red);
  Mask window_mask(int kind, int p, int q, int t, bool red, bool no_calls, bool& complete);
  int tenpai_draw(int q, const uint8_t* pool, int n, int size, SplitMix64& r, int* pick);
  Mask chi_mask(int q, int t) const;
  void resolve_window();
  void call(int q, int action, int p);
  void check_pao(int q, int t, int p);
  void after_call_(int q, uint64_t forbid);
  void self_kan(int p, int t);
  void break_first_turn();
  void finish_shouminkan(int p);
  void win(const int* winners, int n, int loser, int t, bool red, bool tsumo, bool chankan);
  void exhaustive_draw();
  void end(RoundResult&& r);
};

// --- full game ------------------------------------------------------------------------
struct HistoryEntry {
  int round_wind, kyoku, honba;
  RoundResult result;
};

class Game {
 public:
  Rules rules;
  GameState state;
  int scores[4];
  int round_wind = 0, kyoku = 0, honba = 0, sticks = 0;
  std::vector<HistoryEntry> history;
  bool over = false;
  int ranking[4] = {0, 1, 2, 3};
  double final_points[4] = {0, 0, 0, 0};

  Game(const Rules& r, uint64_t seed, const uint8_t* first_wall = nullptr);
  void reset(uint64_t seed);  // new game, reusing storage
  // returns true when the action ended a round (result in history.back())
  bool step(int p, int action, bool validate = true);

 private:
  void start_round(const uint8_t* wall);
  void finish_round(RoundResult&& r);
  void finish_game();
};

// --- observation encoding (encode.py) ----------------------------------------------------
constexpr int NUM_PLANES = 49, NUM_SCALARS = 31, ORACLE_PLANES = 13;
int obs_size(bool oracle);
void encode(const GameState& st, int p, bool oracle, float* out);

// --- rewards (rewards.py) ------------------------------------------------------------------
struct RewardConfig {
  double round_delta = 0.0, final_points = 0.0;
  bool use_placement = true;
  double placement[4] = {0.9, 0.45, 0.0, -1.35};
};

// --- native bots (agents.py) ------------------------------------------------------------
// HeuristicAgent, decision for decision (fold_shanten = 1, default hooks).
int heuristic_act(const GameState& st, int p, Mask mask);
// Shanten after each discard / ukeire of the hand after discarding t (agents.py _ukeire).
int ukeire_after(uint8_t* c, int* keys, int needed, const int* unseen, bool closed, int s0);

// --- vectorized env (env.py VectorEnv, learner on every seat) -------------------------------
class VecEnv {
 public:
  int num_envs, size;
  bool oracle, round_episode;
  Rules rules;
  RewardConfig reward;
  uint64_t next_seed;
  long episodes = 0;
  std::vector<Game> games;
  std::vector<int> current;
  std::vector<Mask> legal;     // authoritative legal masks (the numpy mask is a copy)
  std::vector<bool> done_flag;
  std::vector<float> obs;      // (K, size)
  std::vector<uint8_t> mask;   // (K, 81) bool
  std::vector<int64_t> seat;   // (K,)
  std::vector<float> rewards;  // (K, 4)
  std::vector<uint8_t> done;   // (K,) bool

  // bot seats: each episode `bots` random seats (0..3) are played by the native heuristic
  int bots = 0;
  SplitMix64 seat_rng{0};
  std::vector<uint8_t> bot_mask;  // (K, 4) bool: seat played by a bot this episode

  VecEnv(int num_envs, const Rules& rules, const RewardConfig& reward, uint64_t seed,
         bool oracle, bool round_episode, int bots = 0);
  void reset();
  void step(const int64_t* actions);

 private:
  void reset_env(int i);
  void write(int i);
  bool apply(int i, int p, int a, double* r);  // returns true when the episode ended
  bool advance(int i, double* r);              // run bot seats up to a learner decision
};

}  // namespace mj
