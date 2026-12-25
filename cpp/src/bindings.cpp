// nanobind bindings for the C++ core (#57). Python-facing names mirror the Python engine;
// mahjong_playground/native.py wraps them into drop-in classes.
#include <nanobind/nanobind.h>
#include <nanobind/ndarray.h>
#include <nanobind/stl/function.h>
#include <nanobind/stl/optional.h>
#include <nanobind/stl/pair.h>
#include <nanobind/stl/string.h>
#include <nanobind/stl/tuple.h>
#include <nanobind/stl/vector.h>

#include "mj.hpp"
#include "odds.hpp"

namespace nb = nanobind;
using namespace nb::literals;
using mj::Mask;

static nb::object mask_to_int(Mask m) {
  nb::object lo = nb::steal(PyLong_FromUnsignedLongLong((unsigned long long)(uint64_t)m));
  nb::object hi = nb::steal(PyLong_FromUnsignedLongLong((unsigned long long)(uint64_t)(m >> 64)));
  nb::object shift = nb::steal(PyLong_FromLong(64));
  nb::object hs = nb::steal(PyNumber_Lshift(hi.ptr(), shift.ptr()));
  return nb::steal(PyNumber_Or(hs.ptr(), lo.ptr()));
}

static nb::list ints(const int* v, int n) {
  nb::list l;
  for (int i = 0; i < n; i++) l.append(v[i]);
  return l;
}

static nb::dict result_dict(const mj::RoundResult& r) {
  nb::dict d;
  d["kind"] = mj::RESULT_NAMES[r.kind];
  d["winners"] = nb::tuple(ints(r.winners, r.nwinners));
  d["loser"] = r.loser;
  d["win_tile"] = r.win_tile;
  d["deltas"] = nb::tuple(ints(r.deltas, 4));
  nb::list tenpai;
  for (int p = 0; p < 4; p++)
    if ((r.tenpai_mask >> p) & 1) tenpai.append(p);
  d["tenpai"] = nb::tuple(tenpai);
  d["renchan"] = r.renchan;
  nb::list hands;
  for (const auto& h : r.hands) {
    nb::dict hd, cost;
    hd["han"] = h.han;
    hd["fu"] = h.fu;
    nb::list yaku;
    for (const auto& y : h.yaku) yaku.append(y);
    hd["yaku"] = yaku;
    cost["main"] = h.main;
    cost["main_bonus"] = h.main_bonus;
    cost["additional"] = h.additional;
    cost["additional_bonus"] = h.additional_bonus;
    cost["kyoutaku_bonus"] = h.kyoutaku_bonus;
    cost["total"] = h.total;
    cost["yaku_level"] = h.yaku_level;
    hd["cost"] = cost;
    hd["yaku_level"] = h.yaku_level;
    hands.append(hd);
  }
  d["hands"] = hands;
  return d;
}

static std::vector<uint8_t> to_wall(const std::vector<int>& w) {
  if (w.size() != 136) throw std::invalid_argument("wall must be a permutation of 0..135");
  std::vector<uint8_t> out(136);
  for (int i = 0; i < 136; i++) {
    if (w[i] < 0 || w[i] > 135) throw std::invalid_argument("wall must be a permutation of 0..135");
    out[i] = (uint8_t)w[i];
  }
  return out;
}

static void load_counts(const std::vector<int>& c, uint8_t* cc, int* keys) {
  if (c.size() != 34) throw std::invalid_argument("need 34 counts");
  for (int t = 0; t < 34; t++) {
    if (c[t] < 0 || c[t] > 4) throw std::invalid_argument("counts must be in 0..4");
    cc[t] = (uint8_t)c[t];
  }
  mj::suit_keys(cc, keys);
}

static nb::list state_counts(const mj::GameState& s) {
  nb::list l;
  for (int p = 0; p < 4; p++) {
    nb::list c;
    for (int t = 0; t < 34; t++) c.append((int)s.counts[p][t]);
    l.append(c);
  }
  return l;
}

static nb::list state_discards(const mj::GameState& s) {
  nb::list l;
  for (int p = 0; p < 4; p++) {
    nb::list d;
    for (int i = 0; i < s.ndiscards[p]; i++) d.append((int)s.discards[p][i]);
    l.append(d);
  }
  return l;
}

static nb::list state_melds(const mj::GameState& s) {
  nb::list l;
  for (int p = 0; p < 4; p++) {
    nb::list ms;
    for (int i = 0; i < s.nmelds[p]; i++) {
      const auto& m = s.melds[p][i];
      ms.append(nb::make_tuple((int)m.kind, (int)m.t, (int)m.rel, m.red));
    }
    l.append(ms);
  }
  return l;
}

template <class T>
static nb::list bools(const T* v) {
  nb::list l;
  for (int i = 0; i < 4; i++) l.append((bool)v[i]);
  return l;
}

NB_MODULE(mahjong_core, m) {
  m.doc() = "C++ core of the mahjong playground engine";
  m.attr("NUM_ACTIONS") = mj::NUM_ACTIONS;

  nb::class_<mj::Rules>(m, "Rules")
      .def(nb::init<>())
      .def_rw("aka", &mj::Rules::aka)
      .def_rw("kuitan", &mj::Rules::kuitan)
      .def_rw("hanchan", &mj::Rules::hanchan)
      .def_rw("start_points", &mj::Rules::start_points)
      .def_rw("return_points", &mj::Rules::return_points)
      .def_prop_rw(
          "uma", [](const mj::Rules& r) { return ints(r.uma, 4); },
          [](mj::Rules& r, const std::vector<int>& v) {
            if (v.size() != 4) throw std::invalid_argument("uma needs 4 values");
            for (int i = 0; i < 4; i++) r.uma[i] = v[i];
          })
      .def_rw("multiple_ron", &mj::Rules::multiple_ron)
      .def_rw("abortive_draws", &mj::Rules::abortive_draws)
      .def_rw("nagashi_mangan", &mj::Rules::nagashi_mangan)
      .def_rw("kiriage_mangan", &mj::Rules::kiriage_mangan)
      .def_rw("agari_yame", &mj::Rules::agari_yame)
      .def_rw("kokushi_chankan_ankan", &mj::Rules::kokushi_chankan_ankan)
      .def_rw("bust_ends_game", &mj::Rules::bust_ends_game)
      .def_rw("pao", &mj::Rules::pao)
      .def_rw("renhou", &mj::Rules::renhou);

  m.def("set_scorer", [](nb::object fn) {
    // None restores the native scorer (#59, the default).
    // The callable is kept alive by a deliberately leaked reference: a std::function
    // owning an nb::object would decref it during static destruction, after the
    // interpreter has shut down. Replacing the scorer releases the previous one.
    static PyObject* current = nullptr;
    if (fn.is_none()) {
      mj::set_scorer({});
      Py_XDECREF(current);
      current = nullptr;
      return;
    }
    if (!PyCallable_Check(fn.ptr())) throw nb::type_error("scorer must be callable or None");
    PyObject* raw = fn.ptr();
    Py_INCREF(raw);
    PyObject* old = current;
    current = raw;
    mj::set_scorer([raw](const mj::ScoreInput& in, mj::ScoreOutput& out) {
      nb::handle fn(raw);
      nb::gil_scoped_acquire gil;
      nb::list closed;
      for (int t = 0; t < 34; t++) closed.append((int)in.closed[t]);
      nb::list melds;
      for (int i = 0; i < in.nmelds; i++) {
        const auto& mm = in.melds[i];
        melds.append(nb::make_tuple((int)mm.kind, (int)mm.t, (int)mm.rel, mm.red));
      }
      nb::object res =
          fn(closed, in.closed_aka, melds, in.win_type, in.win_red, in.is_tsumo, in.seat_wind,
             in.round_wind, ints(in.dora, in.ndora), ints(in.ura, in.ndora), in.honba,
             in.sticks, in.riichi, in.double_riichi, in.ippatsu, in.rinshan, in.chankan,
             in.haitei, in.houtei, in.tenhou, in.chiihou, in.aka_rule, in.kuitan, in.kiriage,
             in.renhou, in.renhou_yakuman);
      if (res.is_none()) {
        out.ok = false;
        return;
      }
      nb::tuple t = nb::cast<nb::tuple>(res);
      if (t.size() != 10) throw std::runtime_error("scorer must return None or a 10-tuple");
      out.ok = true;
      out.han = nb::cast<int>(t[0]);
      out.fu = nb::cast<int>(t[1]);
      out.main = nb::cast<int>(t[2]);
      out.main_bonus = nb::cast<int>(t[3]);
      out.additional = nb::cast<int>(t[4]);
      out.additional_bonus = nb::cast<int>(t[5]);
      out.kyoutaku_bonus = nb::cast<int>(t[6]);
      out.total = nb::cast<int>(t[7]);
      out.yaku_level = nb::cast<std::string>(t[8]);
      out.yaku = nb::cast<std::vector<std::string>>(t[9]);
    });
    Py_XDECREF(old);
  }, nb::arg("fn").none());

  // Native scorer with the Python scorer-callback signature (differential tests, tools).
  m.def(
      "score_hand",
      [](const std::vector<int>& closed, int closed_aka, const std::vector<std::tuple<int, int, int, bool>>& melds,
         int win_type, bool win_red, bool is_tsumo, int seat_wind, int round_wind,
         const std::vector<int>& dora, const std::vector<int>& ura, int honba, int sticks,
         bool riichi, bool double_riichi, bool ippatsu, bool rinshan, bool chankan, bool haitei,
         bool houtei, bool tenhou, bool chiihou, bool aka, bool kuitan,
         bool kiriage, bool renhou, bool renhou_yakuman) -> nb::object {
        if (closed.size() != 34) throw std::invalid_argument("closed: 34 counts");
        if (melds.size() > 4) throw std::invalid_argument("at most 4 melds");
        if (dora.size() > 5 || ura.size() > dora.size())
          throw std::invalid_argument("dora: at most 5 indicators, ura no more than dora");
        if (win_type < 0 || win_type > 33 || seat_wind < 0 || seat_wind > 3 || round_wind < 0 ||
            round_wind > 3)
          throw std::invalid_argument("win_type / wind out of range");
        mj::ScoreInput in{};
        int total = 0;
        for (int t = 0; t < 34; t++) {
          if (closed[t] < 0 || closed[t] > 4) throw std::invalid_argument("closed counts: 0..4");
          in.closed[t] = (uint8_t)closed[t];
          total += closed[t];
        }
        mj::Meld ms[4];
        for (size_t i = 0; i < melds.size(); i++) {
          auto [k, t, rel, red] = melds[i];
          if (k < 0 || k > 4 || t < 0 || t > 33 || (k == mj::M_CHI && (t >= 27 || t % 9 > 6)))
            throw std::invalid_argument("bad meld");
          ms[i] = mj::Meld{(uint8_t)k, (uint8_t)t, (uint8_t)rel, red};
        }
        if (total + 3 * (int)melds.size() != 14 || !in.closed[win_type])
          throw std::invalid_argument("closed part must hold 14 - 3*melds tiles incl. the win tile");
        in.closed_aka = closed_aka;
        in.melds = ms;
        in.nmelds = (int)melds.size();
        in.win_type = win_type;
        in.win_red = win_red;
        in.is_tsumo = is_tsumo;
        in.seat_wind = seat_wind;
        in.round_wind = round_wind;
        in.ndora = (int)dora.size();
        for (size_t i = 0; i < dora.size(); i++) {
          in.dora[i] = dora[i];
          in.ura[i] = i < ura.size() ? ura[i] : dora[i];
        }
        if (ura.size() < dora.size() && (riichi || double_riichi))
          throw std::invalid_argument("riichi needs one ura indicator per dora indicator");
        in.honba = honba;
        in.sticks = sticks;
        in.riichi = riichi;
        in.double_riichi = double_riichi;
        in.ippatsu = ippatsu;
        in.rinshan = rinshan;
        in.chankan = chankan;
        in.haitei = haitei;
        in.houtei = houtei;
        in.tenhou = tenhou;
        in.chiihou = chiihou;
        in.aka_rule = aka;
        in.kuitan = kuitan;
        in.kiriage = kiriage;
        in.renhou = renhou;
        in.renhou_yakuman = renhou_yakuman;
        mj::ScoreOutput out;
        mj::native_score(in, out);
        if (!out.ok) return nb::none();
        nb::list yaku;
        for (auto& y : mj::yaku_names(out)) yaku.append(y);
        return nb::make_tuple(out.han, out.fu, out.main, out.main_bonus, out.additional,
                              out.additional_bonus, out.kyoutaku_bonus, out.total,
                              out.yaku_level, yaku);
      },
      nb::arg("closed"), nb::arg("closed_aka"), nb::arg("melds"), nb::arg("win_type"),
      nb::arg("win_red"), nb::arg("is_tsumo"), nb::arg("seat_wind"), nb::arg("round_wind"),
      nb::arg("dora"), nb::arg("ura"), nb::arg("honba"), nb::arg("sticks"), nb::arg("riichi"),
      nb::arg("double_riichi"), nb::arg("ippatsu"), nb::arg("rinshan"), nb::arg("chankan"),
      nb::arg("haitei"), nb::arg("houtei"), nb::arg("tenhou"), nb::arg("chiihou"),
      nb::arg("aka"), nb::arg("kuitan"), nb::arg("kiriage"), nb::arg("renhou") = false,
      nb::arg("renhou_yakuman") = false);

  m.def("init_tables", &mj::init_tables);
  m.def("shanten", [](const std::vector<int>& c, int melds_needed) {
    mj::init_tables();
    if (melds_needed < 0 || melds_needed > 4) throw std::invalid_argument("melds_needed: 0..4");
    uint8_t cc[34];
    int keys[4];
    load_counts(c, cc, keys);
    return mj::shanten(cc, keys, melds_needed);
  });
  m.def(
      "discard_eval",
      [](const std::vector<int>& c, int melds_needed, const std::vector<int>& unseen,
         bool closed, int64_t want) {
        // For every held type t: shanten after discarding t, and the ukeire of that hand
        // (unseen tiles of the neighbour/yaochuu candidates that lower it; 0 if complete).
        // Mirrors HeuristicAgent._ukeire exactly. Returns (shanten[34], ukeire[34]),
        // 99 / -1 for types not held. ``want``: bit t = compute ukeire after discarding t;
        // -1 = for the types with the lowest shanten (others stay -1).
        mj::init_tables();
        if (melds_needed < 0 || melds_needed > 4) throw std::invalid_argument("melds_needed");
        if (unseen.size() != 34) throw std::invalid_argument("need 34 unseen counts");
        uint8_t cc[34];
        int keys[4];
        load_counts(c, cc, keys);
        std::vector<int> sh(34, 99), uk(34, -1);
        int lo = 99;
        for (int t = 0; t < 34; t++) {
          if (!cc[t]) continue;
          const int st = mj::TYPE_SUIT[t], wt = mj::TYPE_WEIGHT[t];
          cc[t]--;
          keys[st] -= wt;
          sh[t] = mj::shanten(cc, keys, melds_needed);
          if (sh[t] < lo) lo = sh[t];
          cc[t]++;
          keys[st] += wt;
        }
        for (int t = 0; t < 34; t++) {
          if (!cc[t] || (want >= 0 ? !((want >> t) & 1) : sh[t] != lo)) continue;
          const int st = mj::TYPE_SUIT[t], wt = mj::TYPE_WEIGHT[t];
          cc[t]--;
          keys[st] -= wt;
          const int s0 = sh[t];
          const int n = mj::ukeire_after(cc, keys, melds_needed, unseen.data(), closed, s0);
          uk[t] = n;
          cc[t]++;
          keys[st] += wt;
        }
        return std::make_pair(sh, uk);
      },
      nb::arg("counts"), nb::arg("melds_needed"), nb::arg("unseen"), nb::arg("closed"),
      nb::arg("want") = -1);
  m.def(
      "heuristic_act",
      [](mj::GameState& s, int p) {
        mj::init_tables();
        return mj::heuristic_act(s, p, s.legal_actions(p));
      },
      "state"_a, "player"_a);
  m.def("is_agari", [](const std::vector<int>& c, bool closed) {
    mj::init_tables();
    uint8_t cc[34];
    int keys[4];
    load_counts(c, cc, keys);
    return mj::is_agari(cc, keys, closed);
  });
  m.def("waits", [](const std::vector<int>& c, bool closed) {
    mj::init_tables();
    uint8_t cc[34];
    int keys[4];
    load_counts(c, cc, keys);
    uint64_t w = mj::waits(cc, keys, closed);
    nb::list l;
    for (int t = 0; t < 34; t++)
      if ((w >> t) & 1) l.append(t);
    return l;
  });
  m.def("shuffle_wall", [](uint64_t seed) {
    mj::SplitMix64 r(seed);
    uint8_t w[136];
    for (int i = 0; i < 136; i++) w[i] = (uint8_t)i;
    r.shuffle(w, 136);
    nb::list l;
    for (int i = 0; i < 136; i++) l.append((int)w[i]);
    return l;
  });
  m.def("obs_size", &mj::obs_size, "oracle"_a = false);
  m.def(
      "odds",
      [](const mj::Rules& r, const std::vector<int>& wall, int round_wind, int dealer,
         const std::vector<int>& scores, int honba, int sticks, const std::vector<int>& actions,
         int n, uint64_t seed, bool reshuffle, double eps, bool full_game, int threads,
         int viewer, int ranks_of, bool want_scores) {
        if (scores.size() != 4) throw std::invalid_argument("scores needs 4 values");
        if (viewer < -1 || viewer > 4) throw std::invalid_argument("viewer must be -1..4");
        if (ranks_of < -1 || ranks_of > 3) throw std::invalid_argument("ranks_of must be -1..3");
        std::vector<uint8_t> w = to_wall(wall);
        std::vector<uint8_t> ranks;
        std::vector<int> finals;
        mj::OddsResult o;
        {
          nb::gil_scoped_release release;
          o = mj::odds(r, w.data(), round_wind, dealer, scores.data(), honba, sticks,
                       actions.data(), (int)actions.size(), n, seed, reshuffle, eps, full_game,
                       threads, viewer, ranks_of, ranks_of >= 0 ? &ranks : nullptr,
                       want_scores ? &finals : nullptr);
        }
        auto lst = [](const double* v) {
          nb::list l;
          for (int i = 0; i < 4; i++) l.append(v[i]);
          return l;
        };
        nb::dict d;
        d["n"] = o.n;
        d["draw"] = o.draw;
        d["win"] = lst(o.win);
        d["deal_in"] = lst(o.deal_in);
        d["delta"] = lst(o.delta);
        d["first"] = lst(o.first);
        d["avg_rank"] = lst(o.avg_rank);
        d["final_score"] = lst(o.final_score);
        if (ranks_of >= 0 && full_game) {
          nb::list l;
          for (uint8_t x : ranks) l.append((int)x);
          d["ranks"] = l;
        }
        if (want_scores) {  // per playout: the 4 scores at its end
          nb::list l;
          for (size_t i = 0; i + 3 < finals.size(); i += 4)
            l.append(nb::make_tuple(finals[i], finals[i + 1], finals[i + 2], finals[i + 3]));
          d["scores"] = l;
        }
        return d;
      },
      "rules"_a, "wall"_a, "round_wind"_a, "dealer"_a, "scores"_a, "honba"_a, "sticks"_a,
      "actions"_a, "n"_a = 256, "seed"_a = 0, "reshuffle"_a = true, "eps"_a = 0.0,
      "full_game"_a = true, "threads"_a = 4, "viewer"_a = -1, "ranks_of"_a = -1,
      "want_scores"_a = false);
  m.def(
      "redraw_sample",
      [](const mj::Rules& r, const std::vector<int>& wall, int round_wind, int dealer,
         const std::vector<int>& scores, int honba, int sticks, const std::vector<int>& actions,
         int viewer, uint64_t seed) {
        // one viewer-mode redraw of a position (tests of the move review's playouts)
        if (scores.size() != 4) throw std::invalid_argument("scores needs 4 values");
        std::vector<uint8_t> w = to_wall(wall);
        mj::Game g(r, 0, w.data());
        g.round_wind = round_wind;
        g.kyoku = dealer;
        g.honba = honba;
        g.sticks = sticks;
        for (int q = 0; q < 4; q++) g.scores[q] = scores[q];
        g.state.new_round(w.data(), dealer, round_wind, scores.data(), honba, sticks);
        for (int x : actions) g.step(x >> 7, x & 127, true);
        mj::SplitMix64 rng(seed);
        g.state.redraw_hidden(viewer, rng);
        nb::list counts, melds, wl;
        for (int q = 0; q < 4; q++) {
          nb::list c, ml;
          for (int t = 0; t < 34; t++) c.append((int)g.state.counts[q][t]);
          for (int i = 0; i < g.state.nmelds[q]; i++) ml.append(i);
          counts.append(c);
          melds.append(ml);
        }
        for (int i = 0; i < 136; i++) wl.append((int)g.state.wall[i]);
        nb::dict d;
        d["counts"] = counts;
        d["melds"] = melds;
        d["wall"] = wl;
        return d;
      },
      "rules"_a, "wall"_a, "round_wind"_a, "dealer"_a, "scores"_a, "honba"_a, "sticks"_a,
      "actions"_a, "viewer"_a, "seed"_a);

  nb::class_<mj::GameState>(m, "GameState")
      .def(nb::init<const mj::Rules&, uint64_t>(), "rules"_a, "seed"_a = 0)
      .def(
          "new_round",
          [](mj::GameState& s, std::optional<std::vector<int>> wall, int dealer, int round_wind,
             std::optional<std::vector<int>> scores, int honba, int sticks) {
            std::vector<uint8_t> w;
            if (wall) w = to_wall(*wall);
            int sc[4];
            if (scores) {
              if (scores->size() != 4) throw std::invalid_argument("scores needs 4 values");
              for (int i = 0; i < 4; i++) sc[i] = (*scores)[i];
            }
            s.new_round(wall ? w.data() : nullptr, dealer, round_wind, scores ? sc : nullptr,
                        honba, sticks);
          },
          "wall"_a = nb::none(), "dealer"_a = 0, "round_wind"_a = 0, "scores"_a = nb::none(),
          "honba"_a = 0, "sticks"_a = 0)
      .def("to_act",
           [](const mj::GameState& s) {
             int buf[4];
             int n = s.to_act(buf);
             return ints(buf, n);
           })
      .def("legal_actions", [](mj::GameState& s, int p) { return mask_to_int(s.legal_actions(p)); })
      .def("step", &mj::GameState::step, "p"_a, "action"_a, "validate"_a = true)
      .def("clone", [](const mj::GameState& s) { return mj::GameState(s); })
      .def(
          "encode",
          [](const mj::GameState& s, int p,
             nb::ndarray<float, nb::ndim<1>, nb::c_contig, nb::device::cpu> out, bool oracle) {
            if ((int)out.shape(0) != mj::obs_size(oracle))
              throw std::invalid_argument("output buffer has the wrong size");
            mj::encode(s, p, oracle, out.data());
          },
          "p"_a, "out"_a.noconvert(), "oracle"_a = false)
      .def_prop_ro("phase", [](const mj::GameState& s) { return s.phase; })
      .def_prop_ro("turn", [](const mj::GameState& s) { return s.turn; })
      .def_prop_ro("dealer", [](const mj::GameState& s) { return s.dealer; })
      .def_prop_ro("round_wind", [](const mj::GameState& s) { return s.round_wind; })
      .def_prop_ro("honba", [](const mj::GameState& s) { return s.honba; })
      .def_prop_ro("sticks", [](const mj::GameState& s) { return s.sticks; })
      .def_prop_ro("scores", [](const mj::GameState& s) { return ints(s.scores, 4); })
      .def_prop_ro("tiles_left", [](const mj::GameState& s) { return s.tiles_left(); })
      .def_prop_ro("kans", [](const mj::GameState& s) { return s.kans; })
      .def_prop_ro("num_dora", [](const mj::GameState& s) { return s.num_dora; })
      .def_prop_ro("live_pos", [](const mj::GameState& s) { return s.live_pos; })
      .def_prop_ro("live_end", [](const mj::GameState& s) { return s.live_end; })
      .def_prop_ro("wall",
                   [](const mj::GameState& s) {
                     nb::list l;
                     for (int i = 0; i < 136; i++) l.append((int)s.wall[i]);
                     return l;
                   })
      .def_prop_ro("counts", &state_counts)
      .def_prop_ro("aka", [](const mj::GameState& s) { return ints(s.aka, 4); })
      .def_prop_ro("drawn", [](const mj::GameState& s) { return ints(s.drawn, 4); })
      .def_prop_ro("discards", &state_discards)
      .def_prop_ro("melds", &state_melds)
      .def_prop_ro("pao", [](const mj::GameState& s) { return ints(s.pao, 4); })
      .def_prop_ro("riichi", [](const mj::GameState& s) { return bools(s.riichi); })
      .def_prop_ro("ippatsu", [](const mj::GameState& s) { return bools(s.ippatsu); })
      .def_prop_ro("temp_furiten", [](const mj::GameState& s) { return bools(s.temp_furiten); })
      .def_prop_ro("riichi_furiten",
                   [](const mj::GameState& s) { return bools(s.riichi_furiten); })
      .def_prop_ro("window_tile", [](const mj::GameState& s) { return s.window_tile; })
      .def_prop_ro("window_red", [](const mj::GameState& s) { return s.window_red; })
      .def_prop_ro("last_discarder", [](const mj::GameState& s) { return s.last_discarder; })
      .def_prop_ro("pending", [](const mj::GameState& s) { return s.pending; })
      .def_prop_ro("riichi_declaring", [](const mj::GameState& s) { return s.riichi_declaring; })
      .def_prop_ro("result", [](const mj::GameState& s) -> nb::object {
        if (!s.has_result) return nb::none();
        return result_dict(s.result);
      });

  nb::class_<mj::Game>(m, "Game")
      .def(
          "__init__",
          [](mj::Game* g, const mj::Rules& r, uint64_t seed,
             std::optional<std::vector<int>> first_wall) {
            std::vector<uint8_t> w;
            if (first_wall) w = to_wall(*first_wall);
            new (g) mj::Game(r, seed, first_wall ? w.data() : nullptr);
          },
          "rules"_a, "seed"_a = 0, "first_wall"_a = nb::none())
      .def("step", &mj::Game::step, "p"_a, "action"_a, "validate"_a = true)
      .def("to_act",
           [](const mj::Game& g) {
             if (g.over) return nb::list();
             int buf[4];
             int n = g.state.to_act(buf);
             return ints(buf, n);
           })
      .def("legal_actions",
           [](mj::Game& g, int p) { return mask_to_int(g.over ? 0 : g.state.legal_actions(p)); })
      .def_prop_ro("state", [](mj::Game& g) -> mj::GameState& { return g.state; },
                   nb::rv_policy::reference_internal)
      .def_prop_ro("last_result",
                   [](const mj::Game& g) -> nb::object {
                     if (g.history.empty()) return nb::none();
                     return result_dict(g.history.back().result);
                   })
      .def_prop_ro("over", [](const mj::Game& g) { return g.over; })
      .def_prop_ro("scores", [](const mj::Game& g) { return ints(g.scores, 4); })
      .def_prop_ro("round_wind", [](const mj::Game& g) { return g.round_wind; })
      .def_prop_ro("kyoku", [](const mj::Game& g) { return g.kyoku; })
      .def_prop_ro("honba", [](const mj::Game& g) { return g.honba; })
      .def_prop_ro("sticks", [](const mj::Game& g) { return g.sticks; })
      .def_prop_ro("ranking",
                   [](const mj::Game& g) { return g.over ? ints(g.ranking, 4) : nb::list(); })
      .def_prop_ro("final_points",
                   [](const mj::Game& g) {
                     nb::list l;
                     if (g.over)
                       for (int i = 0; i < 4; i++) l.append(g.final_points[i]);
                     return l;
                   })
      .def_prop_ro("history", [](const mj::Game& g) {
        nb::list l;
        for (const auto& h : g.history)
          l.append(nb::make_tuple(h.round_wind, h.kyoku, h.honba, result_dict(h.result)));
        return l;
      });

  nb::class_<mj::VecEnv>(m, "VecEnv")
      .def(
          "__init__",
          [](mj::VecEnv* v, int num_envs, const mj::Rules& r, uint64_t seed, bool oracle,
             bool round_episode, double round_delta, double final_points,
             std::optional<std::vector<double>> placement, int bots) {
            mj::RewardConfig rc;
            rc.round_delta = round_delta;
            rc.final_points = final_points;
            rc.use_placement = placement.has_value();
            if (placement) {
              if (placement->size() != 4) throw std::invalid_argument("placement needs 4");
              for (int i = 0; i < 4; i++) rc.placement[i] = (*placement)[i];
            }
            new (v) mj::VecEnv(num_envs, r, rc, seed, oracle, round_episode, bots);
          },
          "num_envs"_a, "rules"_a, "seed"_a = 0, "oracle"_a = false, "round_episode"_a = false,
          "round_delta"_a = 0.0, "final_points"_a = 0.0, "placement"_a = nb::none(),
          "bots"_a = 0)
      .def("reset", &mj::VecEnv::reset)
      .def("step",
           [](mj::VecEnv& v,
              nb::ndarray<const int64_t, nb::ndim<1>, nb::c_contig, nb::device::cpu> actions) {
             if ((int)actions.shape(0) != v.num_envs)
               throw std::invalid_argument("need one action per env");
             v.step(actions.data());
           })
      .def_prop_ro("obs",
                   [](mj::VecEnv& v) {
                     return nb::ndarray<nb::numpy, float, nb::ndim<2>>(
                         v.obs.data(), {(size_t)v.num_envs, (size_t)v.size}, nb::handle());
                   },
                   nb::rv_policy::reference_internal)
      .def_prop_ro("mask",
                   [](mj::VecEnv& v) {
                     return nb::ndarray<nb::numpy, const bool, nb::ndim<2>>(
                         (const bool*)v.mask.data(), {(size_t)v.num_envs, (size_t)mj::NUM_ACTIONS},
                         nb::handle());
                   },
                   nb::rv_policy::reference_internal)
      .def_prop_ro("seat",
                   [](mj::VecEnv& v) {
                     return nb::ndarray<nb::numpy, int64_t, nb::ndim<1>>(
                         v.seat.data(), {(size_t)v.num_envs}, nb::handle());
                   },
                   nb::rv_policy::reference_internal)
      .def_prop_ro("rewards",
                   [](mj::VecEnv& v) {
                     return nb::ndarray<nb::numpy, float, nb::ndim<2>>(
                         v.rewards.data(), {(size_t)v.num_envs, (size_t)4}, nb::handle());
                   },
                   nb::rv_policy::reference_internal)
      .def_prop_ro("done",
                   [](mj::VecEnv& v) {
                     return nb::ndarray<nb::numpy, bool, nb::ndim<1>>(
                         (bool*)v.done.data(), {(size_t)v.num_envs}, nb::handle());
                   },
                   nb::rv_policy::reference_internal)
      .def_prop_ro("bot_mask",
                   [](mj::VecEnv& v) {
                     return nb::ndarray<nb::numpy, const bool, nb::ndim<2>>(
                         (const bool*)v.bot_mask.data(), {(size_t)v.num_envs, (size_t)4},
                         nb::handle());
                   },
                   nb::rv_policy::reference_internal)
      .def_prop_ro("episodes", [](const mj::VecEnv& v) { return v.episodes; })
      .def_prop_ro("obs_size", [](const mj::VecEnv& v) { return v.size; });
}
