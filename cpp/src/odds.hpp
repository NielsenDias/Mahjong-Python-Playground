// Monte Carlo win odds from a position (see odds.cpp).
#pragma once

#include "mj.hpp"

namespace mj {

struct OddsResult {
  int n = 0;
  double draw = 0;     // round ends without a winner
  double win[4]{};     // this round
  double deal_in[4]{};  // this round
  double delta[4]{};   // mean score change this round
  double first[4]{};   // finishes the game 1st (full_game)
  double avg_rank[4]{};
  double final_score[4]{};
};

// ``actions``: this round's actions so far, packed seat << 7 | action. Scores, honba and
// sticks are the values at the start of the round.
OddsResult odds(const Rules& rules, const uint8_t* wall, int round_wind, int dealer,
                const int* scores, int honba, int sticks, const int* actions, int nactions,
                int n, uint64_t seed, bool reshuffle, double eps, bool full_game,
                int threads);

}  // namespace mj
