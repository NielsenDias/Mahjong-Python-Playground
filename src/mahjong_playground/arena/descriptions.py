"""Long descriptions of how each Elo World bot plays, for the GUI.

Each text is written from the bot's code and covers, in order: how it picks discards,
when it calls (chi / pon / kan), its riichi policy, its defence, when it takes or refuses
wins, and any quirks. Paragraphs are separated by a blank line. New bots need an entry
here (``tests/test_descriptions.py`` checks every registered bot).
"""

from .registry import BOTS

# Shared behaviour of the "simple" bots (arena/bots/base.py SimpleBot), quoted by many.
_SIMPLE = (
    "Unless said otherwise it never calls chi, pon or kan, declares riichi the moment it "
    "is closed and tenpai, never declares kyuushu, and always takes a win (ron or tsumo) "
    "when one is offered. It has no defence at all: riichi from other players changes "
    "nothing."
)

# The stock heuristic (agents.HeuristicAgent), which most tier 2-4 bots modify.
_HEUR = (
    "Its base is the stock heuristic: discard whatever keeps the hand closest to tenpai "
    "(lowest shanten); among equal choices keep the most tile acceptance (the most "
    "unseen tiles that would improve the hand), and among those throw lone non-value "
    "honors first, then terminals, then value honors, keeping middle tiles, red fives "
    "and dora longest. Riichi as soon as a closed hand is tenpai, choosing the discard "
    "that leaves the most winning tiles. Pon a value honor (dragon, seat or round wind) "
    "it holds a pair of; once it has such a set, chi or pon anything that brings it "
    "closer to tenpai. Closed or added kans only when they don't slow the hand; never "
    "an open kan. Kyuushu whenever allowed. Always takes a win."
)
_HEUR_FOLD = (
    "Default defence: when an opponent is in riichi and its own hand is not tenpai, it "
    "folds, throwing the safest tile: tiles that opponent already threw (genbutsu), then "
    "honors with few copies left, then suji tiles, then the rest; it also passes every "
    "call while anyone is in riichi."
)

# The single-yaku obsessions (arena/bots/tier3.py Obsessed).
_OBSESSED = (
    "How it discards: first any tile that doesn't belong to its goal (singles before "
    "pairs), then the tile that keeps it closest to the goal, preferring to keep dora "
    "and red fives among equal choices. It never kans, declares riichi whenever it is "
    "closed and tenpai, never declares kyuushu, and always takes a win when one is "
    "legal. It has no defence: riichi from other players changes nothing."
)

DESCRIPTIONS: dict[str, str] = {
    # --- tier 1: no-brain bots -------------------------------------------------------
    "random": (
        "Picks uniformly at random among every legal action at every decision: any "
        "discard, any call (chi, pon, open or closed kan), riichi, kyuushu or pass. The "
        "one exception is winning: whenever ron or tsumo is legal it takes it.\n\n"
        "Because calls are just more random options, it opens its hand often and usually "
        "ends up with no yaku, so most of its wins come from riichi hands it stumbles "
        "into. It never looks at other players' discards, so it has no defence. It is "
        "the floor of the ladder: a bot that cannot beat random is not playing mahjong."
    ),
    "tsumogiri": (
        "Throws away whatever tile it just drew, every turn, so its starting 13 tiles "
        "never change unless a call or a kan forces it to. When the drawn tile cannot be "
        "discarded (for example right after a call) it throws a random tile instead.\n\n"
        "It never calls chi or pon and never kans. If its untouched starting hand happens "
        "to be tenpai it declares riichi, and it always takes a win when it can. It has "
        "no defence. It is a control for 'how often does the starting deal win on its "
        "own': it wins almost never."
    ),
    "caller": (
        "Calls everything it is offered: pon first, otherwise the first available chi. "
        "It never kans and never declares kyuushu. Its discards are random, but it keeps "
        "honor tiles for as long as it has anything else to throw, so it sometimes "
        "builds a pair or set of dragons or winds.\n\n"
        "Riichi is declared whenever possible, which almost never happens because the "
        "hand is open after its first call. It always takes a win, but open hands with no "
        "yakuhai have no yaku and cannot win, so most of its hands are dead. It has no "
        "defence. It shows how much calling without a plan costs."
    ),
    "leftmost": (
        "Sorts its hand the usual way (characters 1-9, circles 1-9, bamboo 1-9, then "
        "east, south, west, north, white, green, red) and always throws the first tile, "
        "the lowest one. That means it dumps low characters first and keeps honors to "
        "the very end.\n\n"
        + _SIMPLE
        + " It is a deterministic control: any bot that loses to it is doing something "
        "worse than a fixed sort order."
    ),
    "rightmost": (
        "Sorts its hand the usual way (characters, circles, bamboo, then winds and "
        "dragons) and always throws the last tile, the highest one. It therefore throws "
        "dragons and winds first, then high bamboo, and keeps low characters longest, "
        "which by accident looks a little like a beginner's honor-first opening.\n\n"
        + _SIMPLE
        + " It is a deterministic control, the mirror image of leftmost."
    ),
    "alphabetical": (
        "Names every tile in English ('eight of bamboo', 'east wind', 'five of circles', "
        "...) and always throws the tile whose name comes first in alphabetical order. "
        "Eights go before east wind, which goes before fives and fours, and so on. The "
        "order has nothing to do with the hand's shape or value.\n\n"
        + _SIMPLE
        + " It is a fully deterministic control: anything that beats it is learning "
        "something about mahjong rather than about the alphabet."
    ),
    "never-win": (
        "Plays random discards and refuses every win: it passes on every ron and never "
        "declares tsumo, and it never declares riichi either. It never calls or kans.\n\n"
        "Because it never wins and never pays riichi sticks, its only income is tenpai "
        "payments at an exhaustive draw, and it loses points every time someone else "
        "wins. Its random discards also deal in often, since it has no defence. It "
        "measures the cost of never scoring: the bottom of the ladder."
    ),
    "yes-man": (
        "Says yes to everything it is offered. In a call window it takes, in this order "
        "of preference, an open kan, a pon or the first chi. On its own turn it declares "
        "any closed or added kan, declares kyuushu (nine-terminal abort) whenever it "
        "can, declares riichi whenever it is closed and tenpai, and always takes a "
        "win.\n\n"
        "Its discards are random. Calling everything leaves it with open hands that "
        "rarely have a yaku, so it wins very little, and it has no defence. It shows "
        "what happens when a player never turns anything down."
    ),
    "kan-addict": (
        "Declares a kan every time one is legal: an open kan on someone else's discard, "
        "a closed kan with four of a tile, or an added kan on its own pon. It never calls "
        "chi or pon, so its open kans are its only calls.\n\n"
        "Otherwise it is a random discarder: riichi whenever closed and tenpai, always "
        "takes a win, never declares kyuushu and has no defence. Kans add dora "
        "indicators for everyone and open its hand, so the extra dora mostly help its "
        "opponents."
    ),
    "abort-enjoyer": (
        "Tries to end hands early through abortive draws rather than winning them. On "
        "its first turn it declares kyuushu (nine different terminals and honors) "
        "whenever the rules allow. If nobody has discarded or called yet and it is first "
        "to throw, it throws a wind; if the first discard of the round was a wind and it "
        "still holds that wind on its first turn, it throws the same one, hoping all "
        "four players throw the same wind (suufon renda abort).\n\n"
        "After the first go-around it keeps honors and terminals and throws a random "
        "simple tile (2-8), which keeps future kyuushu chances alive but builds nothing. " + _SIMPLE
    ),
    "copycat": (
        "Throws the same tile type the player on its left (the previous player) just "
        "threw, whenever it holds one. If it doesn't hold that tile it throws a random "
        "one.\n\n"
        "Copying the previous discard is accidentally decent defence against that one "
        "player, because a tile they just threw is safe against them (genbutsu). But it "
        "ignores its own hand completely, so it rarely gets tenpai. " + _SIMPLE
    ),
    "trend-follower": (
        "Counts every discard in all four ponds and throws the tile type that has been "
        "discarded the most so far, breaking ties at random. Tiles everyone is throwing "
        "are often safe, so it plays a crowd-following kind of passive defence without "
        "knowing it.\n\n"
        "It never looks at its own hand's shape, so it builds nothing and rarely gets "
        "tenpai. " + _SIMPLE
    ),
    "contrarian": (
        "Counts every discard in all four ponds and throws the tile type that has been "
        "discarded the least (often a tile nobody has shown yet), breaking ties at "
        "random.\n\n"
        "Unseen tiles are exactly the ones most likely to be someone's wait, so it deals "
        "in a lot, especially against riichi. It also ignores its own hand's shape. " + _SIMPLE
    ),
    "dora-hoarder": (
        "Never discards a dora (the tile after each dora indicator) or a red five while "
        "it has anything else to throw; everything else is discarded at random. Over a "
        "hand it accumulates every dora it draws.\n\n"
        "If it ever wins, the hand is worth a lot, but random discards almost never "
        "build a winning shape around the dora. " + _SIMPLE
    ),
    "honor-dumper": (
        "The textbook beginner's opening, applied for the whole hand: it throws honor "
        "tiles (winds and dragons) first, then terminals (1s and 9s), and only when it "
        "has neither does it throw a random simple tile. Within a group the choice is "
        "random.\n\n"
        "It throws away yakuhai pairs that could have been its yaku, and once only "
        "simples remain it discards randomly instead of shaping the hand. " + _SIMPLE
    ),
    "honor-hoarder": (
        "Never discards an honor tile (wind or dragon) while it holds any number tile; "
        "among number tiles it throws at random. Its hand fills up with winds and "
        "dragons as the round goes on.\n\n"
        "Holding honors makes some yakuhai or honor-pair shapes possible, but without "
        "calling pon it can only complete them closed, and random number discards keep "
        "the rest of the hand from ever forming. " + _SIMPLE
    ),
    # --- tier 2: speed and push/fold personalities -------------------------------------
    "heuristic": (
        "The stock efficiency bot the other personalities are built from. Every discard "
        "minimises shanten (how many tiles away from tenpai the hand is). Ties are broken "
        "by acceptance: the number of unseen tiles that would improve the hand. Remaining "
        "ties throw the least valuable tile: lone non-value honors, then terminals, then "
        "value honors, then 2s and 8s, keeping middle tiles, red fives and dora.\n\n"
        "Calls: pon a dragon, its seat wind or the round wind when it holds a pair; once "
        "it has such a value set it chi/pons anything that lowers shanten. Closed and "
        "added kans only when they don't slow the hand; never an open kan. Riichi the "
        "moment a closed hand is tenpai, with the discard that leaves the most winning "
        "tiles. Declares kyuushu whenever allowed.\n\n"
        "Defence: if an opponent is in riichi and it is not tenpai, it folds, throwing "
        "tiles that player discarded (genbutsu) first, then honors with at most one copy "
        "unseen, then suji (terminals, then 2/3/7/8, then middle tiles), then everything "
        "else, and it passes all calls while anyone is in riichi. Always takes a win."
    ),
    "greedy-shanten": (
        "Throws a tile that keeps its hand at the lowest possible shanten (the fewest "
        "tiles from tenpai) and picks at random among the tiles that tie. Unlike the "
        "heuristic it does not count how many tiles would improve the hand, so it often "
        "keeps narrow shapes when a wider one was available.\n\n"
        + _SIMPLE
        + " It shows how much of the heuristic's strength comes from counting tile "
        "acceptance and from defence."
    ),
    "full-push": (
        "The stock heuristic with all defence removed: it never folds and keeps calling "
        "through other players' riichi.\n\n"
        + _HEUR
        + "\n\nAgainst a riichi it keeps discarding purely for speed, so it wins more "
        "hands than the heuristic but deals in far more often. It measures what defence "
        "is worth."
    ),
    "betaori-wall": (
        "Treats all three opponents as threats from the very first turn and always "
        "throws its safest tile: tiles every threat already threw (genbutsu), then honors "
        "with few copies left, then suji, then the rest; among equally safe tiles it "
        "keeps the hand as fast as it can.\n\n"
        "It never declares riichi and never calls chi, pon or kan, but it still takes a "
        "win if one falls into its lap, and it declares kyuushu when allowed. It deals "
        "in very rarely but almost never wins, so it lives on other players' mistakes "
        "and on draws."
    ),
    "speed-demon": (
        "Calls any chi or pon that brings its hand closer to tenpai, whether or not the "
        "hand will have a yaku, even while someone is in riichi.\n\n"
        + _HEUR
        + " "
        + _HEUR_FOLD
        + "\n\nIts calls make it reach tenpai fast, but many of its open hands have no "
        "yaku and cannot win, so the speed mostly buys tenpai payments at the draw."
    ),
    "dama-only": (
        "The stock heuristic, except it never declares riichi: a tenpai hand stays "
        "silent (dama) and waits for a win with whatever yaku it has. A closed hand "
        "can still win by tsumo (menzen tsumo is a yaku); ron needs another yaku such as "
        "tanyao, pinfu or yakuhai.\n\n"
        + _HEUR
        + " "
        + _HEUR_FOLD
        + "\n\nIt never pays the 1,000-point riichi stick and gives no warning, but its "
        "hands are cheaper and many tenpai hands can't win by ron at all."
    ),
    "riichi-spammer": (
        "Declares riichi on any tenpai, and for the riichi discard picks at random among "
        "the tiles that keep it tenpai instead of choosing the widest wait, so it often "
        "riichis on poor or even dead waits. Like full-push it never folds and keeps "
        "calling through other players' riichi.\n\n"
        + _HEUR
        + "\n\nIt riichis more than anyone and pays for it with deal-ins and riichi "
        "sticks on hands that rarely win."
    ),
    "early-bird": (
        "Plays the stock heuristic for its first 6 discards, then gives up the hand: "
        "from its 6th discard on (unless it already declared riichi) it folds for the "
        "rest of the round, treating all three opponents as threats, throwing only safe "
        "tiles and passing every call.\n\n"
        + _HEUR
        + " "
        + _HEUR_FOLD
        + "\n\nIt wins only hands that come together very fast, and almost never deals "
        "in late."
    ),
    "late-bloomer": (
        "The mirror of early-bird: for its first 6 discards it plays dead safe, "
        "treating all three opponents as threats, throwing its safest tile and passing "
        "every call. From then on it plays the stock heuristic.\n\n"
        + _HEUR
        + " "
        + _HEUR_FOLD
        + "\n\nThrowing safe tiles early wastes its fastest turns, so its hands start "
        "late and it reaches tenpai behind everyone."
    ),
    "keishiki-tenpai": (
        "Plays for tenpai at the exhaustive draw rather than for wins. It builds the hand "
        "like the stock heuristic but never declares riichi, passes every call, and "
        "refuses ron and tsumo until 4 or fewer tiles are left in the wall; only then "
        "does it take a win.\n\n"
        + _HEUR
        + " "
        + _HEUR_FOLD
        + "\n\nIt collects tenpai payments (noten bappu) at draws but gives up nearly "
        "every win it could have had."
    ),
    "coward": (
        "Folds the moment any opponent declares riichi or makes any call (chi, pon or "
        "kan), whatever its own hand looks like, unless it is already in riichi itself. "
        "While folding it throws tiles in the stock safety order against every opponent "
        "who has called or riichied.\n\n"
        + _HEUR
        + "\n\nSomeone calls in almost every hand, so it spends most rounds folding: very "
        "few deal-ins, very few wins."
    ),
    "genbutsu-purist": (
        "Whenever it holds a tile that all three opponents have already thrown, it "
        "throws one of those (chosen at random), because such a tile cannot be ron'd by "
        "anyone. Only when it has none does it play the stock heuristic. It does this "
        "from the first turn, whether or not anyone is threatening, except after its own "
        "riichi.\n\n"
        + _HEUR
        + " "
        + _HEUR_FOLD
        + "\n\nThe constant safe discards slow its hand but keep its deal-in rate low."
    ),
    "riichi-hater": (
        "Ignores riichi completely: a riichi is a bluff to it, so it keeps pushing and "
        "calling. It respects only big open hands: it folds (when not tenpai) against an "
        "opponent who has three or more melds and is not in riichi.\n\n"
        + _HEUR
        + "\n\nAgainst a riichi it keeps discarding for speed and deals in often; it is "
        "the heuristic with its defence pointed at the wrong threat."
    ),
    "bad-wait-lover": (
        "Declares riichi only when it can wait on a single tile type: a closed wait "
        "(kanchan, e.g. 4-6 waiting on 5), an edge wait (penchan, 1-2 waiting on 3) or a "
        "pair wait (tanki). If no discard gives such a wait it stays silent and keeps "
        "building, and with a choice it riichis on the single-tile wait.\n\n"
        + _HEUR
        + " "
        + _HEUR_FOLD
        + "\n\nSingle-tile waits are hard to read but have few winning tiles, so its "
        "riichi hands win less often than the heuristic's."
    ),
    "furiten-fan": (
        "Never folds, and when it declares riichi it prefers the discard whose wait "
        "includes tiles it has already discarded itself (which makes it furiten: it can "
        "then only win by tsumo). With no such option it picks the widest wait.\n\n"
        + _HEUR
        + "\n\nIt still passes calls while someone is in riichi. Its furiten riichi hands "
        "can't ron, so it gives away most of its wins."
    ),
    "baseline": (
        "The reference player that bot profiles are measured against: a middle-of-the-"
        "road push/fold policy on top of the stock heuristic.\n\n"
        "Before its 6th discard it only folds against a riichi when it is 3 or more "
        "tiles from tenpai, and it keeps calling. From the 6th to the 8th discard it "
        "plays the stock heuristic: folds against riichi unless tenpai, passes calls "
        "when threatened. From its 9th discard it also treats anyone with three or more "
        "melds as a threat and folds against them unless tenpai. It never folds once in "
        "riichi.\n\n" + _HEUR
    ),
    "riichi-book-one": (
        "Plays by the main rules of thumb in Daina Chiba's Riichi Book 1. Discards for "
        "the most tile acceptance; among equal tiles it cuts lone guest winds first, "
        "then terminals, and keeps dora and red fives.\n\n"
        "Riichi as soon as a closed hand is tenpai, unless every winning tile is already "
        "visible (dead wait), and stays silent (dama) only when the hand already has a "
        "yaku (tanyao shape or a value set) and three or more dora. Pons value honors. "
        "Opens the hand for tanyao when it is all simples but at most one tile and the "
        "call lowers shanten (not with a cheap closed 1-shanten hand, which prefers "
        "riichi, and not from 3+ shanten). Never calls into a hand with no yaku.\n\n"
        "Threats: any riichi, any three-meld hand, and late in the hand (from its 9th "
        "discard) a two-meld dealer or a two-meld hand with a value set. Against them it "
        "folds from 2+ shanten; at 1-shanten pushes only with 3+ dora before its 10th "
        "discard and never against the dealer; when tenpai pushes with a good wait (6+ "
        "unseen winning tiles) or an expensive hand (2+ dora, or dora plus a value "
        "set), otherwise pushes early and folds from its 12th discard (9th against the "
        "dealer). Safe tiles in the stock order; always takes a win."
    ),
    # --- tier 3: single-yaku obsessions ------------------------------------------------
    "chiitoitsu-only": (
        "Builds seven pairs (chiitoitsu) every hand and nothing else. It measures its "
        "hand only by how many distinct pairs it has, throws the tile that keeps it "
        "closest to seven pairs, and never calls, since seven pairs must stay closed.\n\n"
        + _OBSESSED
        + " Seven pairs is a real yaku with a good tanki wait, but committing to it "
        "every hand throws away all the faster sequence-based hands."
    ),
    "kokushi-only": (
        "Chases thirteen orphans (kokushi musou, a yakuman) every single hand: one of "
        "each terminal and honor plus a pair. Every simple tile (2-8) is junk and goes "
        "first; among terminals and honors it keeps the shape closest to kokushi. It "
        "never calls.\n\n"
        + _OBSESSED
        + " When it wins it scores a yakuman, but most starting hands are far from "
        "kokushi, so it wins very rarely."
    ),
    "tanyao-only": (
        "Plays all simples (tanyao): terminals (1s and 9s) and honors are junk and are "
        "thrown first. Among simples it keeps the fastest shape. It calls chi or pon on "
        "a simple tile when the meld uses only simples and brings the hand closer to "
        "tenpai, since open tanyao is allowed.\n\n"
        + _OBSESSED
        + " Tanyao is the fastest common yaku, which makes this one of the stronger "
        "obsessions."
    ),
    "honitsu-fanatic": (
        "Plays half flush (honitsu): it keeps the suit it holds most of plus all honors, "
        "and throws every tile of the other two suits first. It recomputes its main "
        "suit every turn. It calls chi or pon on its suit or on honors when the call "
        "brings the hand closer to tenpai.\n\n"
        + _OBSESSED
        + " Half flush is worth 2-3 han, but dumping two suits makes the hand slow and "
        "its discards make its plan obvious."
    ),
    "chinitsu-or-bust": (
        "Plays full flush (chinitsu): it keeps only the suit it holds most of, and throws "
        "everything else, honors included, first. It calls chi or pon in that suit when "
        "the call brings the hand closer to tenpai.\n\n"
        + _OBSESSED
        + " A full flush is worth 5-6 han, but it needs nearly every tile from one suit, "
        "so the hand rarely gets there."
    ),
    "toitoi-hunter": (
        "Plays all triplets (toitoi): it measures its hand by triplets and pairs, keeps "
        "pairs, throws singles, and pons any tile that brings it closer to four "
        "triplets. It never calls chi.\n\n"
        + _OBSESSED
        + " Toitoi is a 2-han yaku that is easy to read, and pons on random tiles leave "
        "it without a yaku if the hand doesn't complete as all triplets."
    ),
    "yakuhai-only": (
        "Hoards value honors (dragons, its seat wind and the round wind): it never "
        "throws them and pons any of them on sight. Non-value winds are junk and go "
        "first. Once it has a value-honor meld it calls chi or pon on anything that "
        "brings the hand closer to tenpai; before that it calls nothing else.\n\n"
        + _OBSESSED
        + " A value-honor pon gives a guaranteed yaku and fast hands, so it is one of the "
        "better obsessions when the honors come."
    ),
    "pinfu-purist": (
        "Plays a closed hand of number tiles only, aiming at pinfu (all sequences): every "
        "honor is junk and goes first, and it never calls. Among number tiles it keeps "
        "the fastest shape.\n\n"
        + _OBSESSED
        + " Note it doesn't check pinfu's exact conditions (a two-sided wait, no value "
        "pair); it simply relies on riichi as its yaku."
    ),
    "chanta-child": (
        "Plays chanta: every block must contain a terminal or an honor. Tiles 4, 5 and 6 "
        "are junk and go first; it keeps 1-2-3 and 7-8-9 shapes and honors. It calls chi "
        "or pon on allowed tiles when the meld uses only allowed tiles and brings the "
        "hand closer to tenpai.\n\n"
        + _OBSESSED
        + " Its tile filter is looser than the real yaku (a 2-3-4 can still slip in), so "
        "some of its hands end up with no yaku."
    ),
    "sanshoku-seeker": (
        "Locks onto the mixed triple sequence (sanshoku: the same sequence in all three "
        "suits) it is closest to: every turn it picks the run, say 3-4-5, that it holds "
        "the most tiles of across the three suits, and never throws those nine tiles. "
        "Everything else is thrown to keep the hand fast. It calls chi or pon whenever "
        "that brings the hand closer to tenpai.\n\n"
        + _OBSESSED
        + " Sanshoku is a rare 2-han yaku; protecting nine tiles makes the rest of the "
        "hand clumsy."
    ),
    "ittsu-seeker": (
        "Chases the pure straight (ittsu: 1-9 in one suit): every turn it picks the suit "
        "in which it holds the most distinct numbers and never throws tiles of that "
        "suit. Everything else is thrown to keep the hand fast, and it calls chi or pon "
        "whenever that brings the hand closer to tenpai.\n\n"
        + _OBSESSED
        + " Protecting a whole suit keeps many useless tiles, so its hands are slow."
    ),
    "dora-maximizer": (
        "Builds around dora: it never throws a dora tile or a red five while it has "
        "anything else to throw, and otherwise keeps the fastest shape. It calls chi or "
        "pon whenever that brings the hand closer to tenpai, without checking for a "
        "yaku.\n\n"
        + _OBSESSED
        + " Its winning hands are expensive, but holding dora regardless of shape slows "
        "it down, and open hands without a yaku can't win."
    ),
    "yakuman-or-bust": (
        "Picks the yakuman it is closest to each turn and never settles for less. "
        "Closed with 9+ different terminals/honors: thirteen orphans (only terminals and "
        "honors allowed, no calls). Otherwise 8+ honor tiles: all honors (tsuuiisou, "
        "keeps honors only, pons honors). Otherwise 5+ dragon tiles: big three dragons "
        "(daisangen, never throws a dragon, pons dragons). Otherwise four concealed "
        "triplets (suuankou: keeps pairs and triplets, no calls).\n\n"
        + _OBSESSED
        + " When it wins the hand is huge, but it almost never wins."
    ),
    # --- tier 4: table politics and impressions ------------------------------------------
    "hitman": (
        "Has one target: the player sitting across from it. It only takes a ron off that "
        "player (it refuses ron from the other two, though it still wins by tsumo), never "
        "folds against the target's riichi because it wants that fight, and pons a "
        "discard whenever the call skips the target's turn without slowing its own "
        "hand.\n\n"
        + _HEUR
        + " "
        + _HEUR_FOLD
        + " Its defence ignores the target.\n\nTurning down most rons costs it a lot of "
        "wins."
    ),
    "bully": (
        "Targets whichever opponent currently has the fewest points. It never folds "
        "against that player's riichi, and pons a discard whenever the call skips the "
        "target's turn without slowing its own hand. Unlike hitman it takes a ron from "
        "anyone.\n\n" + _HEUR + " " + _HEUR_FOLD + " Its defence ignores the target."
    ),
    "robin-hood": (
        "Targets whichever opponent is leading on points. It never folds against the "
        "leader's riichi, and pons a discard whenever the call skips the leader's turn "
        "without slowing its own hand. It takes a ron from anyone.\n\n"
        + _HEUR
        + " "
        + _HEUR_FOLD
        + " Its defence ignores the target."
    ),
    "dealer-hater": (
        "Targets the dealer (when it isn't the dealer itself): it never folds against "
        "the dealer's riichi, and pons a discard whenever the call skips the dealer's "
        "turn without slowing its own hand, trying to end the dealership. It takes a ron "
        "from anyone.\n\n"
        + _HEUR
        + " "
        + _HEUR_FOLD
        + " Its defence ignores the dealer, the player whose wins cost the most."
    ),
    "grudge-holder": (
        "Holds a grudge against the last player who took points off it: whoever won by "
        "ron off it, or by tsumo, at the end of a hand it didn't win. Against that "
        "player it never folds to riichi and it pons to skip their turns when the call "
        "doesn't slow its own hand. With no grudge yet it plays the plain heuristic. It "
        "takes a ron from anyone.\n\n" + _HEUR + " " + _HEUR_FOLD
    ),
    "kingmaker": (
        "Helps the player on its right (who plays after it). Whenever that player is in "
        "riichi or shows two or more melds, it throws the tile most dangerous against "
        "them, deliberately feeding a ron, unless it is in riichi itself or can win. It "
        "never calls chi or pon (it won't steal its protégé's tiles).\n\n"
        + _HEUR
        + " "
        + _HEUR_FOLD
        + "\n\nIt hands points to one opponent at its own expense."
    ),
    "placement-sitter": (
        "Plays by its current placement. In 1st place it folds every hand from the first "
        "turn (treating all opponents as threats, passing every call) to protect the "
        "lead. In 4th place it never folds and keeps calling. In 2nd or 3rd it plays the "
        "stock heuristic.\n\n"
        + _HEUR
        + " "
        + _HEUR_FOLD
        + "\n\nIt very rarely deals in, but sitting on a lead gives up a lot of wins."
    ),
    "tilt": (
        "Plays the solid stock heuristic until it deals in. After dealing in it tilts "
        "for the next three hands: it never folds, never stops calling, and 30% of the "
        "time throws a completely random tile.\n\n"
        + _HEUR
        + " "
        + _HEUR_FOLD
        + "\n\nAn impression of a real player: one deal-in often leads to the next."
    ),
    "superstitious": (
        "Throws any 4 (of any suit) first, because four sounds like death in Japanese "
        "and Chinese. It never throws 7s or 8s, its lucky numbers, while it has anything "
        "else. Otherwise it throws whatever keeps the hand closest to tenpai, picking at "
        "random among ties.\n\n" + _SIMPLE + " Throwing away all its 4s wrecks most sequences."
    ),
    "grandma": (
        "Keeps the pretty tiles: it never throws a dragon and never throws a red five "
        "while it has anything else, and otherwise keeps the fastest shape. It pons "
        "dragons and calls nothing else. It never declares riichi; a closed tenpai hand "
        "waits silently.\n\n"
        "It never kans, never declares kyuushu, has no defence, and always takes a win "
        "when one is legal (a dragon pon gives it a yaku). Among equal tiles it keeps "
        "dora longest."
    ),
    "red-five-kid": (
        "Worships red fives: it never throws a five of any suit, and never throws a red "
        "five while it has anything else, even when keeping them breaks the hand. "
        "Otherwise it keeps the fastest shape and calls chi or pon whenever that brings "
        "the hand closer to tenpai, without checking for a yaku.\n\n" + _OBSESSED
    ),
    "terminal-phobe": (
        "Hates 1s and 9s: it throws terminals on sight, before anything else, and won't "
        "call with them. Honors and simples are kept to build the fastest shape. It calls "
        "chi or pon when the meld has no terminal and brings the hand closer to "
        "tenpai.\n\n"
        + _OBSESSED
        + " Dumping terminals is often fine for speed, but it throws away chanta and "
        "pinfu shapes too."
    ),
    "kamicha-grudge": (
        "Only calls tiles from the player on its left (its kamicha, the only player it "
        "can chi from anyway): from that player it calls any chi or pon that brings the "
        "hand closer to tenpai, yaku or not, even during a riichi. It never pons from the "
        "other two players.\n\n" + _HEUR + " " + _HEUR_FOLD
    ),
    "chatterbox": (
        "Pons every tile it can, at any time, to keep the game moving, even while "
        "someone is in riichi. Its other calls follow the stock heuristic.\n\n"
        + _HEUR
        + " "
        + _HEUR_FOLD
        + "\n\nRandom pons usually leave it with an open hand and no yaku."
    ),
    "overthinker": (
        "The stock heuristic with second thoughts: on 20% of its own-turn decisions "
        "(when it has discards to choose from and can't win) it throws a random tile "
        "instead of the best one, which can also skip a riichi or a kan it would have "
        "declared.\n\n" + _HEUR + " " + _HEUR_FOLD
    ),
}


def describe(name: str) -> str:
    """The long description of a registry bot (its one-liner if none is written)."""
    if name in DESCRIPTIONS:
        return DESCRIPTIONS[name]
    spec = BOTS.get(name)
    return spec.desc if spec else ""
