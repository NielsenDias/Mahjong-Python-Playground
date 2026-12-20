// Native yaku / fu / score calculator (#59).
//
// A faithful port of `mahjong==2.3.0`'s HandCalculator.estimate_hand_value under the
// options the engine uses (Tenhou-style: no double yakuman, kazoe limited, open pinfu
// fu, optional kuitan / aka / kiriage). It reproduces the library's decomposition
// order, yaku order, hand selection and tie-breaking, so results (han, fu, cost dict,
// yaku names, sorted by id like HandResponse) are identical; tests/test_scorer.py checks this differentially.
#include <algorithm>
#include <cstring>
#include <stdexcept>

#include "mj.hpp"

namespace mj {
namespace {

// yaku ids = the library's yaku_id
enum : uint8_t {
  Y_TSUMO = 0, Y_RIICHI = 1, Y_IPPATSU = 3, Y_CHANKAN = 4, Y_RINSHAN = 5, Y_HAITEI = 6,
  Y_HOUTEI = 7, Y_DABURU_RIICHI = 8, Y_RENHOU = 11, Y_PINFU = 12, Y_TANYAO = 13, Y_IIPEIKO = 14,
  Y_HAKU = 15, Y_HATSU = 16, Y_CHUN = 17, Y_SEAT_WIND = 18, Y_ROUND_WIND = 22,
  Y_SANSHOKU = 26, Y_ITTSU = 27, Y_CHANTAI = 28, Y_HONROTO = 29, Y_TOITOI = 30,
  Y_SANANKOU = 31, Y_SANKANTSU = 32, Y_SANSHOKU_DOUKO = 33, Y_CHIITOITSU = 34,
  Y_SHOSANGEN = 35, Y_HONITSU = 36, Y_JUNCHAN = 37, Y_RYANPEIKO = 38, Y_CHINITSU = 39,
  Y_KOKUSHI = 100, Y_CHUUREN = 101, Y_SUUANKOU = 102, Y_DAISANGEN = 103,
  Y_SHOSUUSHI = 104, Y_RYUISOU = 105, Y_SUUKANTSU = 106, Y_TSUISOU = 107,
  Y_CHINROTO = 108, Y_DAISUUSHI = 111, Y_DABURU_KOKUSHI = 112, Y_SUUANKOU_TANKI = 113,
  Y_DABURU_CHUUREN = 114, Y_TENHOU = 115, Y_CHIIHOU = 116, Y_RENHOU_YAKUMAN = 117,
  Y_DORA = 120,
  Y_AKA_DORA = 121, Y_URA_DORA = 122
};

struct YakuInfo {
  int8_t han_open, han_closed;
  const char* name;
};
// has_double_yakuman=False: the double yakuman count as 13
YakuInfo yinfo(int id) {
  switch (id) {
    case Y_TSUMO: return {0, 1, "Menzen Tsumo"};
    case Y_RIICHI: return {0, 1, "Riichi"};
    case Y_IPPATSU: return {0, 1, "Ippatsu"};
    case Y_CHANKAN: return {1, 1, "Chankan"};
    case Y_RINSHAN: return {1, 1, "Rinshan Kaihou"};
    case Y_HAITEI: return {1, 1, "Haitei Raoyue"};
    case Y_HOUTEI: return {1, 1, "Houtei Raoyui"};
    case Y_DABURU_RIICHI: return {0, 2, "Double Riichi"};
    case Y_PINFU: return {0, 1, "Pinfu"};
    case Y_TANYAO: return {1, 1, "Tanyao"};
    case Y_IIPEIKO: return {0, 1, "Iipeiko"};
    case Y_HAKU: return {1, 1, "Yakuhai (haku)"};
    case Y_HATSU: return {1, 1, "Yakuhai (hatsu)"};
    case Y_CHUN: return {1, 1, "Yakuhai (chun)"};
    case Y_SEAT_WIND + 0: return {1, 1, "Yakuhai (seat wind east)"};
    case Y_SEAT_WIND + 1: return {1, 1, "Yakuhai (seat wind south)"};
    case Y_SEAT_WIND + 2: return {1, 1, "Yakuhai (seat wind west)"};
    case Y_SEAT_WIND + 3: return {1, 1, "Yakuhai (seat wind north)"};
    case Y_ROUND_WIND + 0: return {1, 1, "Yakuhai (round wind east)"};
    case Y_ROUND_WIND + 1: return {1, 1, "Yakuhai (round wind south)"};
    case Y_ROUND_WIND + 2: return {1, 1, "Yakuhai (round wind west)"};
    case Y_ROUND_WIND + 3: return {1, 1, "Yakuhai (round wind north)"};
    case Y_SANSHOKU: return {1, 2, "Sanshoku Doujun"};
    case Y_ITTSU: return {1, 2, "Ittsu"};
    case Y_CHANTAI: return {1, 2, "Chantai"};
    case Y_HONROTO: return {2, 2, "Honroutou"};
    case Y_TOITOI: return {2, 2, "Toitoi"};
    case Y_SANANKOU: return {2, 2, "San Ankou"};
    case Y_SANKANTSU: return {2, 2, "San Kantsu"};
    case Y_SANSHOKU_DOUKO: return {2, 2, "Sanshoku Doukou"};
    case Y_CHIITOITSU: return {0, 2, "Chiitoitsu"};
    case Y_SHOSANGEN: return {2, 2, "Shou Sangen"};
    case Y_HONITSU: return {2, 3, "Honitsu"};
    case Y_JUNCHAN: return {2, 3, "Junchan"};
    case Y_RYANPEIKO: return {0, 3, "Ryanpeikou"};
    case Y_CHINITSU: return {5, 6, "Chinitsu"};
    case Y_KOKUSHI: return {0, 13, "Kokushi Musou"};
    case Y_CHUUREN: return {0, 13, "Chuuren Poutou"};
    case Y_SUUANKOU: return {0, 13, "Suu Ankou"};
    case Y_DAISANGEN: return {13, 13, "Daisangen"};
    case Y_SHOSUUSHI: return {13, 13, "Shousuushii"};
    case Y_RYUISOU: return {13, 13, "Ryuuiisou"};
    case Y_SUUKANTSU: return {13, 13, "Suu Kantsu"};
    case Y_TSUISOU: return {13, 13, "Tsuu Iisou"};
    case Y_CHINROTO: return {13, 13, "Chinroutou"};
    case Y_DAISUUSHI: return {13, 13, "Dai Suushii"};
    case Y_DABURU_KOKUSHI: return {0, 13, "Kokushi Musou Juusanmen Matchi"};
    case Y_SUUANKOU_TANKI: return {0, 13, "Suu Ankou Tanki"};
    case Y_DABURU_CHUUREN: return {0, 13, "Daburu Chuuren Poutou"};
    case Y_TENHOU: return {0, 13, "Tenhou"};
    case Y_CHIIHOU: return {0, 13, "Chiihou"};
    case Y_RENHOU: return {0, 5, "Renhou"};
    case Y_RENHOU_YAKUMAN: return {0, 13, "Renhou (yakuman)"};
    default: return {0, 0, "?"};
  }
}
inline bool is_yakuman(int id) { return id >= 100 && id < 120; }

// --- blocks (the library's _Block: order = (tile, type)) ------------------------------
enum : uint8_t { QUAD = 0, TRI = 1, PAIR = 2, SEQ = 3 };
inline uint8_t blk(int t, int ty) { return uint8_t(t * 4 + ty); }
inline int bt(uint8_t b) { return b >> 2; }
inline int bty(uint8_t b) { return b & 3; }
inline int blast(uint8_t b) { return bty(b) == SEQ ? bt(b) + 2 : bt(b); }
inline bool bcontains(uint8_t b, int x) {
  return bty(b) == SEQ ? (x >= bt(b) && x <= bt(b) + 2) : x == bt(b);
}
inline bool is_pon_or_kan(uint8_t b) { return bty(b) == TRI || bty(b) == QUAD; }
inline bool is_terminal(int t) { return t < 27 && (t % 9 == 0 || t % 9 == 8); }
inline bool is_term_honor(int t) { return t >= 27 || t % 9 == 0 || t % 9 == 8; }

constexpr int MAXD = 64;  // decompositions per suit / per hand (real hands: < 10)

struct BlockList {
  uint8_t b[7];
  uint8_t n;
};
struct DecList {
  BlockList d[MAXD];
  int n = 0;
  void push(const uint8_t* b, int nb) {
    if (n == MAXD) throw std::runtime_error("scorer: too many decompositions");
    std::memcpy(d[n].b, b, nb);
    d[n].n = uint8_t(nb);
    n++;
  }
};

void dec_no_pair(uint8_t* h, int i, int base, int remaining, uint8_t* cur, int ncur,
                 DecList& out) {
  if (i == 9) {
    if (remaining == 0) out.push(cur, ncur);
    return;
  }
  if (h[i] == 0) return dec_no_pair(h, i + 1, base, remaining, cur, ncur, out);
  if (ncur >= 5) return;  // cannot finish: tiles left and no room (≤ 14 tiles anyway)
  if (i < 7 && h[i] && h[i + 1] && h[i + 2]) {
    h[i]--, h[i + 1]--, h[i + 2]--;
    cur[ncur] = blk(base + i, SEQ);
    dec_no_pair(h, i, base, remaining - 3, cur, ncur + 1, out);
    h[i]++, h[i + 1]++, h[i + 2]++;
  }
  if (h[i] >= 3) {
    h[i] -= 3;
    cur[ncur] = blk(base + i, TRI);
    dec_no_pair(h, i + 1, base, remaining - 3, cur, ncur + 1, out);
    h[i] += 3;
  }
}

void dec_suit(const uint8_t* c, int base, DecList& out) {
  uint8_t h[9];
  std::memcpy(h, c + base, 9);
  int remaining = 0;
  for (int i = 0; i < 9; i++) remaining += h[i];
  uint8_t cur[7];
  dec_no_pair(h, 0, base, remaining, cur, 0, out);
  if (out.n) return;
  for (int p = 0; p < 9; p++) {
    if (h[p] < 2) continue;
    h[p] -= 2;
    cur[0] = blk(base + p, PAIR);
    dec_no_pair(h, 0, base, remaining - 2, cur, 1, out);
    h[p] += 2;
  }
}

bool dec_honors(const uint8_t* c, BlockList& out) {
  bool has_pair = false;
  out.n = 0;
  for (int t = 27; t < 34; t++) {
    switch (c[t]) {
      case 0: break;
      case 2:
        if (has_pair) return false;
        has_pair = true;
        out.b[out.n++] = blk(t, PAIR);
        break;
      case 3: out.b[out.n++] = blk(t, TRI); break;
      default: return false;
    }
  }
  return true;
}

bool blocklist_less(const BlockList& a, const BlockList& b) {
  return std::lexicographical_compare(a.b, a.b + a.n, b.b, b.b + b.n);
}

// --- scores.py ------------------------------------------------------------------
struct Cost {
  int main, main_bonus, additional, additional_bonus, kyoutaku_bonus, total;
  const char* level;
};

Cost calculate_scores(int han, int fu, const ScoreInput& in, bool yakuman) {
  const char* level = "";
  bool dealer = in.seat_wind == 0;
  if (han >= 13 && !yakuman) han = 13;  // KAZOE_LIMITED (its label is overwritten below)
  int rounded, dbl, four, six;
  if (han >= 5) {
    if (han >= 78) level = "6x yakuman", rounded = 48000;  // limit_to_sextuple_yakuman
    else if (han >= 65) level = "5x yakuman", rounded = 40000;
    else if (han >= 52) level = "4x yakuman", rounded = 32000;
    else if (han >= 39) level = "3x yakuman", rounded = 24000;
    else if (han >= 26) level = "2x yakuman", rounded = 16000;
    else if (han >= 13) level = "yakuman", rounded = 8000;
    else if (han >= 11) level = "sanbaiman", rounded = 6000;
    else if (han >= 8) level = "baiman", rounded = 4000;
    else if (han >= 6) level = "haneman", rounded = 3000;
    else level = "mangan", rounded = 2000;
    dbl = rounded * 2, four = dbl * 2, six = dbl * 3;
  } else {
    long base = long(fu) << (2 + han);
    rounded = int((base + 99) / 100 * 100);
    dbl = int((2 * base + 99) / 100 * 100);
    four = int((4 * base + 99) / 100 * 100);
    six = int((6 * base + 99) / 100 * 100);
    bool kiriage = false;
    if (in.kiriage) {
      if ((han == 4 && fu == 30) || (han == 3 && fu == 60)) level = "kiriage mangan", kiriage = true;
    } else if (rounded > 2000) {
      level = "mangan";
    }
    if (rounded > 2000 || kiriage) rounded = 2000, dbl = 4000, four = 8000, six = 12000;
  }
  Cost c;
  if (in.is_tsumo) {
    c.main = dbl;
    c.main_bonus = 100 * in.honba;
    c.additional_bonus = c.main_bonus;
    c.additional = dealer ? c.main : rounded;
  } else {
    c.additional = 0;
    c.additional_bonus = 0;
    c.main_bonus = 300 * in.honba;
    c.main = dealer ? six : four;
  }
  c.kyoutaku_bonus = 1000 * in.sticks;
  c.total = c.main + c.main_bonus + 2 * (c.additional + c.additional_bonus) + c.kyoutaku_bonus;
  c.level = level;
  return c;
}

struct Candidate {
  bool error;
  int han, fu, raw_fu;
  bool has_yakuman;
  Cost cost;
  uint8_t yaku[24];
  int nyaku;
  int dora, aka, ura;  // shown as "Dora n" etc. (only on non-yakuman hands)
  int total() const { return error ? -1 : cost.total; }
};

// priority (total, has_yakuman, han, fu), ties broken by the larger raw fu, then order
bool better(const Candidate& a, const Candidate& b) {
  if (a.total() != b.total()) return a.total() > b.total();
  if (a.has_yakuman != b.has_yakuman) return a.has_yakuman;
  if (a.han != b.han) return a.han > b.han;
  if (a.fu != b.fu) return a.fu > b.fu;
  return a.raw_fu > b.raw_fu;
}

}  // namespace

std::vector<std::string> yaku_names(const ScoreOutput& out) {
  std::vector<std::string> v;
  v.reserve(out.nyaku);
  for (int i = 0; i < out.nyaku; i++) {
    int id = out.yaku_ids[i];
    if (id == Y_DORA) v.push_back("Dora " + std::to_string(out.dora));
    else if (id == Y_AKA_DORA) v.push_back("Aka Dora " + std::to_string(out.aka));
    else if (id == Y_URA_DORA) v.push_back("Ura Dora " + std::to_string(out.ura));
    else v.push_back(yinfo(id).name);
  }
  return v;
}

void native_score(const ScoreInput& in, ScoreOutput& out) {
  out.ok = false;
  out.nyaku = 0;
  const int win = in.win_type;
  const bool open = [&] {
    for (int i = 0; i < in.nmelds; i++)
      if (in.melds[i].kind != M_ANKAN) return true;
    return false;
  }();
  const bool riichi = in.riichi || in.double_riichi;

  // full 34-counts (closed + melds) and the declared meld blocks
  uint8_t tiles[34];
  std::memcpy(tiles, in.closed.data(), 34);
  uint8_t meld_blocks[4];
  bool meld_open[4];
  int aka = 0;
  for (int i = 0; i < in.nmelds; i++) {
    const Meld& m = in.melds[i];
    if (m.kind == M_CHI) {
      meld_blocks[i] = blk(m.t, SEQ);
      tiles[m.t]++, tiles[m.t + 1]++, tiles[m.t + 2]++;
    } else {
      meld_blocks[i] = blk(m.t, m.kind == M_PON ? TRI : QUAD);
      tiles[m.t] += m.kind == M_PON ? 3 : 4;
    }
    meld_open[i] = m.kind != M_ANKAN;
    if (in.aka_rule && m.red) {
      for (int s = 0; s < 3; s++)
        if (bcontains(meld_blocks[i], FIVES[s])) {
          aka++;
          break;
        }
    }
  }
  if (in.aka_rule)
    for (int s = 0; s < 3; s++)
      if ((in.closed_aka >> s & 1) && in.closed[FIVES[s]]) aka++;

  auto next_dora = [](int t) {
    if (t < 27) return t / 9 * 9 + (t % 9 + 1) % 9;
    if (t < 31) return 27 + (t - 27 + 1) % 4;
    return 31 + (t - 31 + 1) % 3;
  };
  int dora = 0, ura = 0;
  for (int i = 0; i < in.ndora; i++) {
    dora += tiles[next_dora(in.dora[i] >> 2)];
    if (riichi) ura += tiles[next_dora(in.ura[i] >> 2)];
  }

  // --- decompositions (HandDivider), in the library's sorted order --------------------
  static thread_local DecList hands;
  hands.n = 0;
  {
    const uint8_t* c = in.closed.data();
    if (in.nmelds == 0) {
      bool ok = true;
      int pairs = 0;
      for (int t = 0; t < 34 && ok; t++) {
        if (c[t] == 2) pairs++;
        else if (c[t] != 0) ok = false;
      }
      if (ok && pairs == 7) {
        uint8_t b[7];
        int n = 0;
        for (int t = 0; t < 34; t++)
          if (c[t] == 2) b[n++] = blk(t, PAIR);
        hands.push(b, 7);
      }
    }
    BlockList hon;
    if (dec_honors(c, hon)) {
      static thread_local DecList suits[3];
      for (int s = 0; s < 3; s++) {
        suits[s].n = 0;
        dec_suit(c, 9 * s, suits[s]);
      }
      for (int a = 0; a < suits[0].n; a++)
        for (int b = 0; b < suits[1].n; b++)
          for (int d = 0; d < suits[2].n; d++) {
            uint8_t all[12];
            int n = 0, pairs = 0;
            for (const BlockList* bl : {&suits[0].d[a], &suits[1].d[b], &suits[2].d[d], &hon})
              for (int k = 0; k < bl->n; k++) {
                all[n++] = bl->b[k];
                pairs += bty(bl->b[k]) == PAIR;
              }
            if (pairs != 1) continue;
            for (int k = 0; k < in.nmelds; k++) all[n++] = meld_blocks[k];
            if (n != 5) continue;
            std::sort(all, all + n);
            hands.push(all, n);
          }
    }
    std::stable_sort(hands.d, hands.d + hands.n, blocklist_less);
  }

  const int seat_t = 27 + in.seat_wind, round_t = 27 + in.round_wind;
  Candidate best{};
  bool have = false;
  Candidate cand;

  for (int hi = 0; hi < hands.n; hi++) {
    const uint8_t* h = hands.d[hi].b;
    const int nb = hands.d[hi].n;
    const bool chiitoi = nb == 7;
    int n_chi = 0, n_ponkan = 0, suit_mask = 0, honor_count = 0;
    bool tanyao_hand = true;
    for (int k = 0; k < nb; k++) {
      int t = bt(h[k]);
      if (bty(h[k]) == SEQ) n_chi++;
      else if (is_pon_or_kan(h[k])) n_ponkan++;
      if (t >= 27) honor_count++;
      else suit_mask |= t >= 18 ? 1 : t >= 9 ? 2 : 4;
      if (is_term_honor(t) || is_term_honor(blast(h[k]))) tanyao_hand = false;
    }
    const bool has_honors = honor_count > 0;

    // win groups: unique non-declared blocks containing the win tile, in block order
    uint8_t groups[7];
    int ngroups = 0;
    {
      bool consumed[4] = {false, false, false, false};
      for (int k = 0; k < nb; k++) {
        bool declared = false;
        for (int m = 0; m < in.nmelds; m++)
          if (!consumed[m] && h[k] == meld_blocks[m]) {
            consumed[m] = declared = true;
            break;
          }
        if (declared || !bcontains(h[k], win)) continue;
        bool seen = false;
        for (int g = 0; g < ngroups; g++) seen |= groups[g] == h[k];
        if (!seen) groups[ngroups++] = h[k];
      }
    }

    for (int gi = 0; gi < ngroups; gi++) {
      const uint8_t wg = groups[gi];
      // --- fu.py ---
      int fu_total = 0, ndetails = 0, fu;
      if (chiitoi) {
        fu_total = 25, ndetails = 1, fu = 25;
      } else {
        const bool wg_chi = bty(wg) == SEQ;
        int pair_tile = -1, chi_in_hand = 0, chi_open = 0;
        for (int k = 0; k < nb; k++) {
          if (bty(h[k]) == PAIR) pair_tile = bt(h[k]);
          else if (wg_chi && h[k] == wg) chi_in_hand++;
        }
        uint8_t meld_state[34] = {};  // bit0 opened, bit1 kan
        for (int m = 0; m < in.nmelds; m++) {
          const Meld& md = in.melds[m];
          if (md.kind == M_CHI) {
            if (wg_chi && meld_blocks[m] == wg) chi_open++;
          } else {
            meld_state[md.t] = uint8_t((meld_open[m] ? 1 : 0) |
                                       (md.kind != M_PON ? 2 : 0));
          }
        }
        if (wg_chi && chi_in_hand > chi_open) {
          int s = bt(wg) % 9;
          if ((s == 0 && win == bt(wg) + 2) || (s == 6 && win == bt(wg))) fu_total += 2, ndetails++;
          if (win == bt(wg) + 1) fu_total += 2, ndetails++;
        }
        if (pair_tile >= 0) {
          int vc = (pair_tile >= 31) + (pair_tile == seat_t) + (pair_tile == round_t);
          if (vc == 1) fu_total += 2, ndetails++;
          else if (vc >= 2) fu_total += 4, ndetails++;
        }
        if (bty(wg) == PAIR) fu_total += 2, ndetails++;
        for (int k = 0; k < nb; k++) {
          if (!is_pon_or_kan(h[k])) continue;
          int t = bt(h[k]);
          bool was_open = meld_state[t] & 1;
          bool kan = bty(h[k]) == QUAD || (meld_state[t] & 2);
          if (!in.is_tsumo && wg == h[k]) was_open = true;  // ron completing a pon
          int f = (kan ? 16 : 4) >> (was_open ? 1 : 0);
          if (is_term_honor(t)) f *= 2;
          fu_total += f, ndetails++;
        }
        if (in.is_tsumo && (open || fu_total > 0)) fu_total += 2, ndetails++;
        if (open && !in.is_tsumo && fu_total == 0) fu_total += 2, ndetails++;
        fu_total += (open || in.is_tsumo) ? 20 : 30;
        ndetails++;
        fu = (fu_total + 9) / 10 * 10;
      }

      // --- yaku, in the library's order ---
      cand.nyaku = 0;
      auto add = [&](int id) { cand.yaku[cand.nyaku++] = uint8_t(id); };
      auto has_ponkan_of = [&](int t) {
        for (int k = 0; k < nb; k++)
          if (bt(h[k]) == t && is_pon_or_kan(h[k])) return true;
        return false;
      };
      if (in.is_tsumo && !open) add(Y_TSUMO);
      if (ndetails == 1 && !chiitoi && !open) add(Y_PINFU);
      if (chiitoi) add(Y_CHIITOITSU);
      if ((!open || in.kuitan) && tanyao_hand) add(Y_TANYAO);
      if (in.riichi && !in.double_riichi) add(Y_RIICHI);
      if (in.double_riichi) add(Y_DABURU_RIICHI);
      if (in.ippatsu) add(Y_IPPATSU);
      if (in.rinshan) add(Y_RINSHAN);
      if (in.chankan) add(Y_CHANKAN);
      if (in.haitei) add(Y_HAITEI);
      if (in.houtei) add(Y_HOUTEI);
      if (in.renhou) add(in.renhou_yakuman ? Y_RENHOU_YAKUMAN : Y_RENHOU);
      if (in.tenhou) add(Y_TENHOU);
      if (in.chiihou) add(Y_CHIIHOU);
      bool one_suit = suit_mask == 1 || suit_mask == 2 || suit_mask == 4;
      if (one_suit && !honor_count) add(Y_CHINITSU);
      else if (one_suit && honor_count) add(Y_HONITSU);
      if (n_chi == 0) {
        if (has_honors) {
          bool all_h = true;
          for (int k = 0; k < nb; k++) all_h &= bt(h[k]) >= 27;
          if (all_h) add(Y_TSUISOU);
        }
        if (!tanyao_hand) {
          bool all_th = true, all_t = true;
          for (int k = 0; k < nb; k++) {
            all_th &= is_term_honor(bt(h[k]));  // no chi: every tile of a block is bt
            all_t &= is_terminal(bt(h[k]));
          }
          if (all_th) add(Y_HONROTO);
          if (!has_honors && all_t) add(Y_CHINROTO);
        }
      }
      {
        bool green = true;
        for (int k = 0; k < nb && green; k++) {
          int t = bt(h[k]), e = blast(h[k]);
          for (int x = t; x <= e; x++)
            green &= x == 19 || x == 20 || x == 21 || x == 23 || x == 25 || x == 32;
        }
        if (green) add(Y_RYUISOU);
      }
      if (n_chi) {
        if (!tanyao_hand) {
          int term_sets = 0, honor_sets = 0;
          for (int k = 0; k < nb; k++) {
            if (is_terminal(bt(h[k])) || is_terminal(blast(h[k]))) term_sets++;
            else if (bt(h[k]) >= 27) honor_sets++;
          }
          if (term_sets + honor_sets == 5 && term_sets && honor_sets) add(Y_CHANTAI);
          if (term_sets == 5) add(Y_JUNCHAN);
          int m[3] = {0, 0, 0};
          for (int k = 0; k < nb; k++) {
            if (bty(h[k]) != SEQ) continue;
            int t = bt(h[k]), r = t % 9;
            if (r == 0 || r == 3 || r == 6) m[t / 9] |= 1 << (r / 3);
          }
          if (m[0] == 7 || m[1] == 7 || m[2] == 7) add(Y_ITTSU);
        }
        if (!open) {
          uint8_t cnt[27] = {};
          for (int k = 0; k < nb; k++)
            if (bty(h[k]) == SEQ) cnt[bt(h[k])]++;
          int pairs = 0;
          bool any2 = false;
          for (int t = 0; t < 27; t++) pairs += cnt[t] / 2, any2 |= cnt[t] >= 2;
          if (pairs >= 2) add(Y_RYANPEIKO);
          else if (any2) add(Y_IIPEIKO);
        }
        if (suit_mask == 7) {
          int m[3] = {0, 0, 0};
          for (int k = 0; k < nb; k++)
            if (bty(h[k]) == SEQ) m[bt(h[k]) / 9] |= 1 << (bt(h[k]) % 9);
          if (m[0] & m[1] & m[2]) add(Y_SANSHOKU);
        }
      }
      if (n_ponkan) {
        if (n_ponkan == 4) add(Y_TOITOI);
        {  // sanankou
          int closed_pons = 0;
          bool chi_with_win = false;
          auto in_open = [&](uint8_t b) {
            for (int m = 0; m < in.nmelds; m++)
              if (meld_open[m] && meld_blocks[m] == b) return true;
            return false;
          };
          for (int k = 0; k < nb; k++) {
            if (is_pon_or_kan(h[k])) {
              if (!in_open(h[k])) closed_pons++;
            } else if (bty(h[k]) == SEQ && bcontains(h[k], win) && !in_open(h[k])) {
              chi_with_win = true;
            }
          }
          if (!in.is_tsumo && !chi_with_win)
            for (int k = 0; k < nb; k++)
              if (is_pon_or_kan(h[k]) && bt(h[k]) == win && !in_open(h[k])) {
                closed_pons--;
                break;
              }
          if (closed_pons == 3) add(Y_SANANKOU);
        }
        if (suit_mask == 7) {
          int m[3] = {0, 0, 0};
          for (int k = 0; k < nb; k++)
            if (bt(h[k]) < 27 && is_pon_or_kan(h[k])) m[bt(h[k]) / 9] |= 1 << (bt(h[k]) % 9);
          if (m[0] & m[1] & m[2]) add(Y_SANSHOKU_DOUKO);
        }
        if (has_honors) {
          int drag = 0, drag_pons = 0, wind_pons = 0, wind_pairs = 0;
          for (int k = 0; k < nb; k++) {
            int t = bt(h[k]);
            if (t >= 31) {
              if (bty(h[k]) != SEQ) drag++;
              if (is_pon_or_kan(h[k])) drag_pons++;
            } else if (t >= 27) {
              if (bty(h[k]) == PAIR) wind_pairs++;
              else if (is_pon_or_kan(h[k])) wind_pons++;
            }
          }
          if (drag == 3) add(Y_SHOSANGEN);
          if (has_ponkan_of(31)) add(Y_HAKU);
          if (has_ponkan_of(32)) add(Y_HATSU);
          if (has_ponkan_of(33)) add(Y_CHUN);
          if (has_ponkan_of(seat_t)) add(Y_SEAT_WIND + in.seat_wind);
          if (has_ponkan_of(round_t)) add(Y_ROUND_WIND + in.round_wind);
          if (drag_pons == 3) add(Y_DAISANGEN);
          if (wind_pons == 3 && wind_pairs == 1) add(Y_SHOSUUSHI);
          if (wind_pons == 4) add(Y_DAISUUSHI);
        }
        if (in.nmelds == 0 && !tanyao_hand && one_suit && !honor_count) {  // chuuren
          int cnt[9] = {};
          for (int k = 0; k < nb; k++) {
            int t = bt(h[k]);
            switch (bty(h[k])) {
              case QUAD: cnt[t % 9] += 4; break;
              case TRI: cnt[t % 9] += 3; break;
              case PAIR: cnt[t % 9] += 2; break;
              default: cnt[t % 9]++, cnt[t % 9 + 1]++, cnt[t % 9 + 2]++;
            }
          }
          bool ok = cnt[0] >= 3 && cnt[8] >= 3;
          if (ok) {
            cnt[0] -= 2, cnt[8] -= 2;
            bool two = false;
            for (int r = 0; r < 9 && ok; r++) {
              if (cnt[r] == 1) continue;
              if (cnt[r] == 2 && !two) two = true;
              else ok = false;
            }
            ok = ok && two;
          }
          if (ok) add(tiles[win] == 2 || tiles[win] == 4 ? Y_DABURU_CHUUREN : Y_CHUUREN);
        }
        if (!open) {  // suuankou
          int pons = 0;
          for (int k = 0; k < nb; k++)
            if (is_pon_or_kan(h[k]) && (in.is_tsumo || bt(h[k]) != win)) pons++;
          if (pons == 4) add(tiles[win] == 2 ? Y_SUUANKOU_TANKI : Y_SUUANKOU);
        }
        int kans = 0;
        for (int m = 0; m < in.nmelds; m++) kans += in.melds[m].kind >= M_DAIMINKAN;
        if (kans == 3) add(Y_SANKANTSU);
        if (kans == 4) add(Y_SUUKANTSU);
      }

      // yakuman keep only yakuman
      bool yakuman = false;
      for (int i = 0; i < cand.nyaku; i++) yakuman |= is_yakuman(cand.yaku[i]);
      if (yakuman) {
        int n = 0;
        for (int i = 0; i < cand.nyaku; i++)
          if (is_yakuman(cand.yaku[i])) cand.yaku[n++] = cand.yaku[i];
        cand.nyaku = n;
      }
      int han = 0;
      for (int i = 0; i < cand.nyaku; i++) {
        YakuInfo yi = yinfo(cand.yaku[i]);
        han += (open && yi.han_open) ? yi.han_open : yi.han_closed;
      }
      cand.error = han == 0;
      cand.dora = cand.aka = cand.ura = 0;
      if (!yakuman && !cand.error) {
        if (dora) add(Y_DORA), han += dora, cand.dora = dora;
        if (aka) add(Y_AKA_DORA), han += aka, cand.aka = aka;
        if (ura) add(Y_URA_DORA), han += ura, cand.ura = ura;
      }
      if (han > 78) han = 78;
      cand.han = han;
      cand.fu = fu;
      cand.raw_fu = fu_total;
      cand.has_yakuman = yakuman;
      if (!cand.error) cand.cost = calculate_scores(han, fu, in, yakuman);
      if (!have || better(cand, best)) best = cand, have = true;
    }
  }

  // kokushi
  if (in.nmelds == 0) {
    int sum = 0;
    long prod = 1;
    for (int t = 0; t < 34; t++) sum += tiles[t];
    for (int t : {0, 8, 9, 17, 18, 26, 27, 28, 29, 30, 31, 32, 33}) prod *= tiles[t];
    if (sum == 14 && prod == 2) {
      cand.nyaku = 0;
      cand.yaku[cand.nyaku++] = tiles[win] == 2 ? Y_DABURU_KOKUSHI : Y_KOKUSHI;
      if (in.renhou && in.renhou_yakuman) cand.yaku[cand.nyaku++] = Y_RENHOU_YAKUMAN;
      if (in.tenhou) cand.yaku[cand.nyaku++] = Y_TENHOU;
      if (in.chiihou) cand.yaku[cand.nyaku++] = Y_CHIIHOU;
      cand.han = 13 * cand.nyaku;
      cand.fu = cand.raw_fu = 0;
      cand.error = false;
      cand.has_yakuman = true;
      cand.dora = cand.aka = cand.ura = 0;
      cand.cost = calculate_scores(cand.han, 0, in, true);
      if (!have || better(cand, best)) best = cand, have = true;
    }
  }

  if (!have || best.error) return;
  out.ok = true;
  out.han = best.han;
  out.fu = best.fu;
  out.main = best.cost.main;
  out.main_bonus = best.cost.main_bonus;
  out.additional = best.cost.additional;
  out.additional_bonus = best.cost.additional_bonus;
  out.kyoutaku_bonus = best.cost.kyoutaku_bonus;
  out.total = best.cost.total;
  out.yaku_level = best.cost.level;
  out.yaku.clear();
  out.nyaku = best.nyaku;
  std::memcpy(out.yaku_ids, best.yaku, best.nyaku);
  std::sort(out.yaku_ids, out.yaku_ids + out.nyaku);  // HandResponse sorts by yaku_id
  out.dora = best.dora;
  out.aka = best.aka;
  out.ura = best.ura;
}

}  // namespace mj
