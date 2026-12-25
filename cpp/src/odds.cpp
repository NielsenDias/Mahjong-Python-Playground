// Monte Carlo outcome estimates (win odds in the GUI).
//
// From a position (the current round's setup + the actions so far) we play the rest of
// the round, and optionally the rest of the game, many times with the native heuristic
// bot on every seat. With ``reshuffle`` the tiles nobody has seen yet (live wall,
// unused rinshan tiles, unrevealed dora / ura indicators) are shuffled each sample: the
// estimate knows every hand but not the wall. Without it the real wall is kept and
// ``eps`` (a chance per own-turn decision to discard a random legal tile) is the only
// source of variation: "how good is this wall for each seat".
//
// With ``viewer`` (0..3; 4 = nobody) the estimate only knows what that seat can see: every
// other concealed hand and the unseen wall are redealt per playout, riichi hands kept
// tenpai and not furiten (GameState::redraw_hidden). Each playout then draws from its own
// stream, seeded by (seed, playout index), so two positions with the same seed are paired
// playout by playout (move review compares candidate moves this way). The last action
// (the viewer's own move: the candidate being judged) is held back and played after the
// redraw, so every other seat's options and answers come from the redealt hands. A last
// action by another seat is part of the position and applied before the redraw.
#include "odds.hpp"

#include <algorithm>
#include <exception>
#include <stdexcept>
#include <thread>

namespace mj {

namespace {

struct Acc {
  long n = 0, draws = 0;
  long win[4]{}, deal_in[4]{}, first[4]{};
  double delta[4]{}, rank[4]{}, final_score[4]{};
};

void reshuffle_unseen(GameState& st, SplitMix64& rng) {
  int pos[136], n = 0;
  for (int i = st.live_pos; i < st.live_end; i++) pos[n++] = i;
  for (int i = 122 + st.kans; i < 126; i++) pos[n++] = i;
  for (int i = st.num_dora; i < 5; i++) pos[n++] = 126 + 2 * i;
  for (int i = 0; i < 5; i++) pos[n++] = 127 + 2 * i;
  uint8_t tiles[136];
  for (int i = 0; i < n; i++) tiles[i] = st.wall[pos[i]];
  rng.shuffle(tiles, n);
  for (int i = 0; i < n; i++) st.wall[pos[i]] = tiles[i];
}

int choose(GameState& st, int p, SplitMix64& rng, double eps) {
  Mask m = st.legal_actions(p);
  if (!(m & (m - 1))) {
    for (int a = 0; a < NUM_ACTIONS; a++)
      if ((m >> a) & 1) return a;
  }
  if (eps > 0 && st.phase == SELF && !((m >> TSUMO) & 1)) {
    if ((double)(rng.next() >> 11) * (1.0 / 9007199254740992.0) < eps) {
      int opts[37], k = 0;
      for (int a = 0; a < 37; a++)
        if (a != RIICHI && ((m >> a) & 1)) opts[k++] = a;
      if (k) return opts[rng.next() % k];
    }
  }
  return heuristic_act(st, p, m);
}

void run(const Game& start, int first, int n, uint64_t seed, uint64_t user_seed, bool reshuffle,
         double eps, bool full_game, int viewer, int held, int ranks_of, uint8_t* ranks,
         int* finals, Acc& acc) {
  SplitMix64 shared(seed);
  int buf[4];
  for (int s = 0; s < n; s++) {
    Game g = start;
    SplitMix64 own(user_seed * 0x9E3779B97F4A7C15ULL + (uint64_t)(first + s) * 0xD1B54A32D192ED03ULL +
                   1);
    SplitMix64& rng = viewer >= 0 ? own : shared;
    g.state.rng = SplitMix64(rng.next());
    if (viewer >= 0)
      g.state.redraw_hidden(viewer, rng);
    else if (reshuffle)
      reshuffle_unseen(g.state, rng);
    const size_t h0 = g.history.size();
    int before[4];
    for (int q = 0; q < 4; q++) before[q] = g.scores[q];
    int next = held;
    while (!g.over) {
      int p, a;
      if (next >= 0) {
        p = next >> 7;
        a = next & 127;
        next = -1;
      } else {
        g.state.to_act(buf);
        p = buf[0];
        a = choose(g.state, p, rng, eps);
      }
      const bool ended = g.step(p, a, false);
      if (ended && g.history.size() == h0 + 1) {
        const RoundResult& r = g.history.back().result;
        if (is_win_kind(r.kind)) {
          for (int i = 0; i < r.nwinners; i++) acc.win[r.winners[i]]++;
          if (r.kind == R_RON && r.loser >= 0) acc.deal_in[r.loser]++;
        } else {
          acc.draws++;
        }
        for (int q = 0; q < 4; q++) acc.delta[q] += g.scores[q] - before[q];
        if (!full_game) break;
      }
    }
    if (full_game) {
      for (int k = 0; k < 4; k++) acc.rank[g.ranking[k]] += k + 1;
      if (ranks && ranks_of >= 0)
        for (int k = 0; k < 4; k++)
          if (g.ranking[k] == ranks_of) ranks[first + s] = (uint8_t)(k + 1);
      acc.first[g.ranking[0]]++;
      for (int q = 0; q < 4; q++) acc.final_score[q] += g.scores[q];
    }
    if (finals)
      for (int q = 0; q < 4; q++) finals[4 * (first + s) + q] = g.scores[q];
    acc.n++;
  }
}

}  // namespace

OddsResult odds(const Rules& rules, const uint8_t* wall, int round_wind, int dealer,
                const int* scores, int honba, int sticks, const int* actions, int nactions,
                int n, uint64_t seed, bool reshuffle, double eps, bool full_game,
                int threads, int viewer, int ranks_of, std::vector<uint8_t>* ranks,
                std::vector<int>* finals) {
  Game g(rules, 0, wall);
  // Game() dealt the first round as East 1; restart it with the real setup
  g.round_wind = round_wind;
  g.kyoku = dealer;
  g.honba = honba;
  g.sticks = sticks;
  for (int q = 0; q < 4; q++) g.scores[q] = scores[q];
  g.state.new_round(wall, dealer, round_wind, scores, honba, sticks);
  // only the viewer's own last move is held (another seat's move is part of the position)
  const int held = viewer >= 0 && viewer < 4 && nactions > 0 && (actions[nactions - 1] >> 7) == viewer
                       ? actions[nactions - 1]
                       : -1;
  for (int i = 0; i < nactions - (held >= 0 ? 1 : 0); i++) {
    const int p = actions[i] >> 7, a = actions[i] & 127;
    if (g.over || g.state.phase == ROUND_END)
      throw std::invalid_argument("actions run past the end of the round");
    if (g.step(p, a, true)) throw std::invalid_argument("actions end the round");
  }
  if (held >= 0) {  // check the held move now, on the real position
    Game probe = g;
    probe.step(held >> 7, held & 127, true);
  }
#ifdef __EMSCRIPTEN__
  threads = 1;  // no threads in the browser build (#129)
#endif
  threads = std::max(1, std::min(threads, n));
  std::vector<Acc> accs(threads);
  std::vector<std::thread> pool;
  const int per = n / threads, extra = n % threads;
  uint8_t* rk = nullptr;
  if (ranks) {
    ranks->assign(n, 0);
    rk = ranks->data();
  }
  int* fs = nullptr;
  if (finals) {
    finals->assign(4 * (size_t)n, 0);
    fs = finals->data();
  }
  std::vector<std::exception_ptr> errors(threads);
  auto guarded = [&](int t, int first, int k, uint64_t sd) {
    try {  // an exception must not leave a std::thread (it would abort the process)
      run(g, first, k, sd, seed, reshuffle, eps, full_game, viewer, held, ranks_of, rk, fs, accs[t]);
    } catch (...) {
      errors[t] = std::current_exception();
    }
  };
  int first = 0;
  for (int t = 0; t < threads; t++) {
    const int k = per + (t < extra ? 1 : 0);
    const uint64_t sd = seed * 0x9E3779B97F4A7C15ULL + (uint64_t)t * 0xBF58476D1CE4E5B9ULL;
    if (t == threads - 1)
      guarded(t, first, k, sd);
    else
      pool.emplace_back(guarded, t, first, k, sd);
    first += k;
  }
  for (auto& th : pool) th.join();
  for (auto& e : errors)
    if (e) std::rethrow_exception(e);
  Acc tot;
  for (const Acc& a : accs) {
    tot.n += a.n;
    tot.draws += a.draws;
    for (int q = 0; q < 4; q++) {
      tot.win[q] += a.win[q];
      tot.deal_in[q] += a.deal_in[q];
      tot.first[q] += a.first[q];
      tot.delta[q] += a.delta[q];
      tot.rank[q] += a.rank[q];
      tot.final_score[q] += a.final_score[q];
    }
  }
  OddsResult out;
  out.n = (int)tot.n;
  const double inv = tot.n ? 1.0 / tot.n : 0.0;
  out.draw = tot.draws * inv;
  for (int q = 0; q < 4; q++) {
    out.win[q] = tot.win[q] * inv;
    out.deal_in[q] = tot.deal_in[q] * inv;
    out.delta[q] = tot.delta[q] * inv;
    out.first[q] = full_game ? tot.first[q] * inv : 0.0;
    out.avg_rank[q] = full_game ? tot.rank[q] * inv : 0.0;
    out.final_score[q] = full_game ? tot.final_score[q] * inv : 0.0;
  }
  return out;
}

}  // namespace mj
