// Monte Carlo outcome estimates (win odds in the GUI).
//
// From a position (the current round's setup + the actions so far) we play the rest of
// the round, and optionally the rest of the game, many times with the native heuristic
// bot on every seat. With ``reshuffle`` the tiles nobody has seen yet (live wall,
// unused rinshan tiles, unrevealed dora / ura indicators) are shuffled each sample: the
// estimate knows every hand but not the wall. Without it the real wall is kept and
// ``eps`` (a chance per own-turn decision to discard a random legal tile) is the only
// source of variation: "how good is this wall for each seat".
#include "odds.hpp"

#include <algorithm>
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

void run(const Game& start, int n, uint64_t seed, bool reshuffle, double eps, bool full_game,
         Acc& acc) {
  SplitMix64 rng(seed);
  int buf[4];
  for (int s = 0; s < n; s++) {
    Game g = start;
    g.state.rng = SplitMix64(rng.next());
    if (reshuffle) reshuffle_unseen(g.state, rng);
    const size_t h0 = g.history.size();
    int before[4];
    for (int q = 0; q < 4; q++) before[q] = g.scores[q];
    while (!g.over) {
      g.state.to_act(buf);
      const int p = buf[0];
      const bool ended = g.step(p, choose(g.state, p, rng, eps), false);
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
      acc.first[g.ranking[0]]++;
      for (int q = 0; q < 4; q++) acc.final_score[q] += g.scores[q];
    }
    acc.n++;
  }
}

}  // namespace

OddsResult odds(const Rules& rules, const uint8_t* wall, int round_wind, int dealer,
                const int* scores, int honba, int sticks, const int* actions, int nactions,
                int n, uint64_t seed, bool reshuffle, double eps, bool full_game,
                int threads) {
  Game g(rules, 0, wall);
  // Game() dealt the first round as East 1; restart it with the real setup
  g.round_wind = round_wind;
  g.kyoku = dealer;
  g.honba = honba;
  g.sticks = sticks;
  for (int q = 0; q < 4; q++) g.scores[q] = scores[q];
  g.state.new_round(wall, dealer, round_wind, scores, honba, sticks);
  for (int i = 0; i < nactions; i++) {
    const int p = actions[i] >> 7, a = actions[i] & 127;
    if (g.over || g.state.phase == ROUND_END)
      throw std::invalid_argument("actions run past the end of the round");
    if (g.step(p, a, true)) throw std::invalid_argument("actions end the round");
  }
#ifdef __EMSCRIPTEN__
  threads = 1;  // no threads in the browser build (#129)
#endif
  threads = std::max(1, std::min(threads, n));
  std::vector<Acc> accs(threads);
  std::vector<std::thread> pool;
  const int per = n / threads, extra = n % threads;
  for (int t = 0; t < threads; t++) {
    const int k = per + (t < extra ? 1 : 0);
    const uint64_t sd = seed * 0x9E3779B97F4A7C15ULL + (uint64_t)t * 0xBF58476D1CE4E5B9ULL;
    if (t == threads - 1)
      run(g, k, sd, reshuffle, eps, full_game, accs[t]);
    else
      pool.emplace_back(run, std::cref(g), k, sd, reshuffle, eps, full_game, std::ref(accs[t]));
  }
  for (auto& th : pool) th.join();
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
