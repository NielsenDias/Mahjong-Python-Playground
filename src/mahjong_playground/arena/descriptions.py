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
    "Default defence: when an opponent is in riichi and its own hand is two or more "
    "tiles from tenpai, it folds (from one away it keeps pushing), throwing the safest "
    "tile: tiles that opponent already threw (genbutsu), then "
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
        "Defence: if an opponent is in riichi and it is two or more tiles from tenpai, "
        "it folds, throwing "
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
        "calling. It respects only big open hands: it folds (when two or more from "
        "tenpai) against an "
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
        "Before its 6th discard it only folds against a riichi when it is 4 or more "
        "tiles from tenpai, and it keeps calling. From the 6th to the 8th discard it "
        "plays the stock heuristic: folds against riichi from two away, passes calls "
        "when threatened. From its 9th discard it also treats anyone with three or more "
        "melds as a threat and folds against them from two away. It never folds once in "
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
    # tier 5: cheaters, a reference for cheat flagging (#92)
    "cheat-houou": (
        "A cheater: the Houou behaviour-cloning network with every hidden tile in view. "
        "It always takes a win it is offered. When it discards, it first removes every "
        "tile that would deal into an opponent's hand; it looks ahead through riichi and "
        "closed kans, so it never throws itself into a forced deal-in later. Among the "
        "remaining tiles that the honest network rates at least a fifth as highly as its "
        "favourite, it picks the one whose next six own draws (read off the wall, assuming "
        "nobody calls) lower its shanten soonest. It also skips a chi, pon or open kan when one of "
        "its next two draws would win the hand anyway.\n\n"
        "Everything else (riichi, calls, kans) follows the honest Houou network, so its "
        "style looks like Houou's; the edge shows up as a deal-in rate of zero and "
        "suspiciously lucky discards. It is here to measure how far an undetected cheater "
        "climbs, and as the reference for cheat flagging."
    ),
    "cheat-houou-sometimes": (
        "The occasional cheater: the same rules as cheat-houou, but it only cheats on "
        "about a quarter of its decisions, picked by a seeded roll each time it has a "
        "real choice. The rest of the time it plays the honest Houou network move for "
        "move. It still always takes a win it is offered, as any honest player would.\n\n"
        "Cheating now and then is the harder case for detection: most of its moves are "
        "indistinguishable from an honest strong player, and the dodged deal-ins and "
        "well-timed discards are spread thinly over a game. Comparing it with "
        "cheat-houou shows how much of the edge survives when a cheater holds back."
    ),
    # tier 5: search bots (#89, arena/bots/search.py)
    "ukeire-max": (
        "Pure tile efficiency. It discards to get closest to tenpai, and among the "
        "discards that are equally fast it keeps the one with the most unseen tiles that "
        "improve the hand, looking two draws ahead: for each improving draw it counts how "
        "wide the next step would be. It riichis as soon as it is tenpai with the widest "
        "wait and pons value honours, like the stock heuristic.\n\n"
        "It never folds and never passes a call for safety: a riichi or a big open hand "
        "across the table changes nothing. It shows what efficiency alone is worth, and "
        "what ignoring defence costs."
    ),
    "ev-bot": (
        "A search bot. At every real choice (which tile to discard, riichi or not, call or "
        "pass) it lists a few candidates: heuristic-plus's own choice, the two most "
        "efficient discards and, when someone threatens, the safest tile. It plays each "
        "candidate out to the end of the hand 64 times with the C++ core and keeps the one "
        "with the best average points this hand, which weighs win chance and hand value "
        "against deal-in chance and loss in one number.\n\n"
        "The playouts are fair: it knows only its own hand and what is on the table; the "
        "other hands and the wall are dealt anew for every playout, and every candidate "
        "gets the same deals, so they are compared like for like. It leaves "
        "heuristic-plus's choice only when another move is better beyond the playout "
        "noise. The playouts are played by the plain heuristic, so it can't find plans "
        "the heuristic would not follow up."
    ),
    "monte-carlo": (
        "A search bot like ev-bot, with the same candidates and fair playouts to the end "
        "of the hand, but it judges a move by placement, not points: the scores at the "
        "end of each playout become expected Tenhou rank points. In the last hand of the "
        "game the placement is exact; earlier, it averages over sampled score swings for "
        "the hands still to come, so a lead is worth more the closer the end is.\n\n"
        "So it can fold a winnable hand when the win would barely change its placement and "
        "push a cheap hand when those points decide the game. It leaves heuristic-plus's "
        "choice only when another move is better beyond the playout noise."
    ),
}


# Shared text for the plus variants (arena/bots/plus.py, #125).
_KABE = (
    "Kabe: it judges danger per ryanmen side. A middle tile can be the wait of two "
    "two-sided shapes; each side is ruled out by suji (the tile three away already in "
    "that player's pond) or by kabe (all copies of a tile the shape needs are visible). "
    "With both sides ruled out only kanchan, tanki or shanpon can hit it; a side with "
    "only one copy left (one-chance) counts a little safer. Honors are judged by copies "
    "left, and dora are counted as more dangerous."
)
_MAWASHI = (
    "Mawashi (side-stepping): when its push/fold says fold, any tile about as safe as a "
    "suji terminal or a mostly visible honor counts as safe, so among those it keeps "
    "the hand moving toward tenpai instead of breaking it up for the very safest tile."
)
_LOOKAHEAD = (
    "Lookahead: when several discards keep the hand equally close to tenpai, it "
    "compares the four with the most acceptance by what comes next: for every draw "
    "that would improve the hand, how wide the best next shape would be, weighted by "
    "copies unseen (two-step acceptance). It only changes the base choice when "
    "another discard is strictly better by that measure. It does this only while not "
    "folding and not yet tenpai."
)
_PLACEMENT = (
    "Placement: in the last hand of the game (South 4, or East 4 in an East-only "
    "game, and any extra West hands) a leader 4000 or more points ahead treats any "
    "riichi or two-meld hand as a threat, folds to it even when tenpai and skips "
    "calls; whoever is in last place never folds and never skips calls there. Every "
    "other hand plays as usual."
)
_BOOK = (
    "Base: riichi-book-one. Discards for the most tile acceptance; riichi as soon as a "
    "closed hand is tenpai unless the wait is dead or a yaku plus three dora make dama "
    "worth it; pons value honors and opens for tanyao; folds against riichi or big "
    "open hands from two away, pushes at one away only with three dora, and when "
    "tenpai pushes with a good wait or an expensive hand."
)

DESCRIPTIONS.update(
    {
        # --- more tier 1 (#124) -------------------------------------------------------------
        "pair-breaker": (
            "Splits up its pairs before anything else: if it holds two or more copies of "
            "any tile it throws one of those, picked at random; only when it has no pairs "
            "does it throw a random tile.\n\n" + _SIMPLE + "\n\nPairs are where a hand's "
            "head and its triplets come from, so it keeps tearing down exactly the shapes "
            "a winning hand needs; tenpai happens mostly by accident."
        ),
        "loner-dumper": (
            "Throws isolated tiles first: an honor it holds only one of, or a number tile "
            "with no other tile of its suit within two ranks (nothing it could form a "
            "sequence with). It picks at random among those; when nothing is isolated it "
            "throws a random tile.\n\n" + _SIMPLE + "\n\nCutting loners first is the first "
            "rule every beginner learns, so it builds shapes far better than random, but "
            "it has no idea of shanten or tile acceptance once the loners are gone."
        ),
        "suit-roulette": (
            "At the start of every hand it spins a wheel and picks one of the three suits "
            "(man, pin or sou) to get rid of. It throws a random tile of that suit while "
            "it has one; after that it throws a random tile of anything.\n\n"
            + _SIMPLE
            + "\n\nDumping one suit drifts it toward a two-suit hand, but with random "
            "discards it rarely gets anywhere near tenpai."
        ),
        "middle-child": (
            "Sorts the tile types it can discard (man 1-9, pin 1-9, sou 1-9, then the "
            "honors) and always throws the one in the middle of that list, whatever it "
            "is.\n\n" + _SIMPLE + "\n\nThrowing the middle of the hand means it keeps "
            "losing its most flexible number tiles and keeps its edge tiles and honors, "
            "the opposite of good shape building. It is fully deterministic."
        ),
        "dora-dumper": (
            "Thinks dora bring bad luck: it throws a red five whenever it can, then any "
            "dora tile it holds, and only then a random tile.\n\n" + _SIMPLE + "\n\nDora "
            "are worth a han each, so it throws away its own value, and a dora discarded "
            "early also tells the table its hand is cheap. The mirror image of "
            "dora-hoarder."
        ),
        # --- more tier 2 (#124) -------------------------------------------------------------
        "menzen-purist": (
            "The stock heuristic that never opens its hand: it passes every chi, pon and "
            "open kan, even a pon of a dragon pair. Closed and added kans stay as in the "
            "stock heuristic, and so does everything else.\n\n"
            + _HEUR
            + " "
            + _HEUR_FOLD
            + "\n\nStaying closed keeps riichi and the closed-hand bonuses, but it gives up "
            "the cheap, fast yakuhai hands that win many races."
        ),
        "kan-hater": (
            "The stock heuristic with no kans at all: it never declares a closed or an "
            "added kan, even when the kan would cost it nothing (it never declares open "
            "kans either way).\n\n" + _HEUR + " " + _HEUR_FOLD + "\n\nKans flip a new dora "
            "for everyone and give a replacement draw; skipping them is a small, almost "
            "neutral change that measures what the stock kan rule is worth."
        ),
        "two-shanten-pusher": (
            "The stock heuristic with braver defence: against a riichi it keeps pushing "
            "when it is up to two tiles away from tenpai and folds only from three or more "
            "away (the stock bot folds from two away).\n\n" + _HEUR + "\n\nWhen it "
            "does fold it throws the safest tile (genbutsu, then visible honors, then suji) "
            "and passes calls while anyone is in riichi. Pushing at two away wins more "
            "races and deals in more often."
        ),
        "tenpai-folder": (
            "The stock heuristic with the most timid defence: when an opponent is in "
            "riichi it folds even from tenpai, unless it is already in riichi itself (then "
            "it can't change its hand). It throws the safest tile: genbutsu, then visible "
            "honors, then suji, then the rest, and passes every call while anyone is in "
            "riichi.\n\n" + _HEUR + "\n\nGiving up tenpai hands saves deal-ins but throws "
            "away many hands that would have won the race."
        ),
        "dealer-pusher": (
            "As dealer it never folds and never skips calls because of a riichi: the "
            "dealer gets 1.5 times the points and keeps the seat when it wins or is "
            "tenpai, so it fights every dealer hand. As a non-dealer it plays the stock "
            "heuristic, folding against riichi from two or more away.\n\n"
            + _HEUR
            + " "
            + _HEUR_FOLD
        ),
        "late-dama": (
            "The stock heuristic with a riichi deadline: it declares riichi only before "
            "its 10th discard. Tenpai later than that it stays silent (dama), keeping the "
            "freedom to change its wait and to fold, and leaving nothing on the table if "
            "the hand ends in a draw.\n\n" + _HEUR + " " + _HEUR_FOLD + "\n\nSilent tenpai "
            "can still win only with a yaku; a closed hand with no other yaku can't ron "
            "without riichi, so many of its late tenpai hands are only good for tsumo."
        ),
        "first-riichi-only": (
            "Declares riichi only when nobody else is in riichi yet; if someone already "
            "declared, it stays silent (dama) when tenpai. Otherwise the stock "
            "heuristic.\n\n" + _HEUR + " " + _HEUR_FOLD + "\n\nThe idea is to be the one "
            "applying pressure rather than joining a riichi war; the cost is losing the "
            "riichi yaku when it does end up pushing against someone."
        ),
        "riichi-follower": (
            "Never starts a riichi: tenpai it stays silent (dama) by default and declares "
            "riichi only to answer someone else's riichi (a chasing riichi, oikake). "
            "Otherwise the stock heuristic.\n\n" + _HEUR + " " + _HEUR_FOLD + "\n\nSilent "
            "tenpai with no other yaku can only win by tsumo, so its quiet hands are much "
            "weaker than they look; its loud ones come late and against a threat."
        ),
        "mangan-or-fold": (
            "Against a riichi it only plays on with an expensive hand: if it holds fewer "
            "than two dora (counting red fives and dora in its melds) it folds even from "
            "tenpai, unless it is already in riichi. With two or more dora it follows the "
            "stock rule (fold from two or more away).\n\n" + _HEUR + "\n\nWhen it folds it throws "
            "genbutsu, then visible honors, then suji, and passes every call while anyone "
            "is in riichi."
        ),
        "sakigiri": (
            "Ahead-of-time cutting (sakigiri): among discards that are equally good for "
            "speed and acceptance, it throws middle tiles first and keeps terminals and "
            "honors for later, the reverse of the stock order. A middle tile thrown before "
            "anyone declares riichi can't deal in, while kept edges and honors become safe "
            "tiles to fold with later. Dora and red fives are still kept, and once anyone "
            "is in riichi it uses the stock order again.\n\n" + _HEUR + " " + _HEUR_FOLD
        ),
        "trap-setter": (
            "Chooses its riichi wait to look safe: among the discards that keep it tenpai "
            "it picks the one whose winning tiles include the most honors and the most "
            "suji traps (a tile three away from one of its own discards, which opponents "
            "read as safe). Ties go to the wider wait. It always declares riichi when "
            "tenpai and never folds.\n\n" + _HEUR + "\n\nTraps catch players who fold by "
            "suji, but its waits are often narrower than the widest available."
        ),
        # --- more tier 3 (#124) -------------------------------------------------------------
        "honroutou-dreamer": (
            "Dreams of honroutou: a hand made only of terminals (1s and 9s) and honors, in "
            "triplets and a pair. It keeps only those tiles and throws every 2-8 first; "
            "among the rest it throws whatever keeps it closest to four triplets and a "
            "pair. It pons any terminal or honor that helps and never chis.\n\n"
            + _OBSESSED
            + " Honroutou always comes with toitoi, so a win is at least a mangan, but the "
            "hand is rare and its discards scream what it wants."
        ),
        "wind-collector": (
            "Collects winds. It never throws an East, South, West or North while it has "
            "anything else, and pons every wind it is offered, value wind or not. Its other "
            "discards keep the hand as close to tenpai as possible.\n\n"
            + _OBSESSED
            + " Seat and round winds are yaku, but guest winds held in pairs and triplets "
            "are just dead weight, and calling them leaves hands with no yaku."
        ),
        "junchan-seeker": (
            "Wants junchan: every set and the pair must contain a 1 or a 9, with no honors "
            "at all. It throws honors and 4s, 5s and 6s first (they can't be in a junchan "
            "block), then whatever keeps it closest to tenpai within those tiles, and calls "
            "chi or pon only with them.\n\n" + _OBSESSED + " Junchan is worth three han "
            "closed (two open) but needs a very particular hand."
        ),
        "sanankou-seeker": (
            "Keeps pairs and triplets and never calls: it measures its hand by how close "
            "it is to four triplets and a pair, all concealed, so it chases concealed "
            "triplets (sanankou, and suuankou if the tiles allow). It throws the tile that "
            "keeps that count lowest and declares riichi when tenpai.\n\n"
            + _OBSESSED
            + " Concealed triplets are valuable but rare; most hands never get there."
        ),
        # --- more tier 4 (#124) -------------------------------------------------------------
        "pacifist": (
            "Never takes points directly from another player: it refuses every ron and "
            "only wins by drawing its own winning tile (tsumo). Everything else is the "
            "stock heuristic.\n\n" + _HEUR + " " + _HEUR_FOLD + "\n\nA tsumo spreads the "
            "cost over everyone, so it hurts nobody in particular, but turning down rons "
            "throws away most of its wins and leaves its winning tiles in other ponds "
            "(furiten until it draws)."
        ),
        "mood-swing": (
            "Flips a coin at the start of every hand. Heads: an all-out push hand, the "
            "stock heuristic that never folds and never skips calls. Tails: a dead-safe "
            "hand, where it treats every opponent as a threat from the first discard, "
            "always throws its safest tile, never declares riichi and passes every "
            "call.\n\n" + _HEUR + "\n\nAn impression of a player whose game depends on "
            "how they feel today."
        ),
        "sore-winner": (
            "After winning a hand it protects the gain: the next hand it plays dead safe, "
            "treating every opponent as a threat, throwing its safest tile, skipping calls "
            "and never declaring riichi unless it is already in. After any hand it didn't "
            "win it plays the stock heuristic again.\n\n" + _HEUR + " " + _HEUR_FOLD
        ),
        "nervous-wreck": (
            "Gets nervous when low on points: below 15000 it treats any riichi and any "
            "opponent with a call as a threat and folds to it even from tenpai (unless it "
            "is in riichi), throwing its safest tile and passing calls. With 15000 or more "
            "it plays the stock heuristic.\n\n" + _HEUR + " " + _HEUR_FOLD + "\n\nFolding "
            "protects against busting out, but a player in trouble needs wins to climb."
        ),
        "night-owl": (
            "Half asleep for the East round: on its own turns it throws a random tile and "
            "never declares riichi or kyuushu (it still takes any win and makes the stock "
            "heuristic's calls). From "
            "the South round on it wakes up and plays the stock heuristic in full.\n\n"
            + _HEUR
            + " "
            + _HEUR_FOLD
            + "\n\nIn an East-only game it never wakes up."
        ),
        "procrastinator": (
            "Puts off decisions: it keeps whatever tile it just drew unless throwing that "
            "tile is strictly better for speed and acceptance. Among equally good discards "
            "it throws an older tile, so it rarely throws the drawn tile straight away "
            "(tsumogiri).\n\n" + _HEUR + " " + _HEUR_FOLD + "\n\nThis changes only the "
            "last tie-break, so it plays almost exactly like the stock heuristic, but its "
            "pond reads differently."
        ),
        "sniper": (
            "Hunts the leader: it only takes a ron from whoever has the most points "
            "(among the other three), never folds against the leader's riichi, and pons "
            "when that skips the leader's turn without slowing its own hand. Against "
            "everyone else it plays the stock heuristic, and it always takes a tsumo.\n\n"
            + _HEUR
            + " "
            + _HEUR_FOLD
        ),
        # --- plus variants (#125) -----------------------------------------------------------
        "book-kabe": "riichi-book-one with one extra rule.\n\n" + _KABE + "\n\n" + _BOOK,
        "book-mawashi": "riichi-book-one with one extra rule.\n\n" + _MAWASHI + "\n\n" + _BOOK,
        "book-lookahead": (
            "riichi-book-one with one extra rule.\n\n" + _LOOKAHEAD + "\n\n" + _BOOK
        ),
        "book-placement": (
            "riichi-book-one with one extra rule.\n\n" + _PLACEMENT + "\n\n" + _BOOK
        ),
        "book-plus": (
            "riichi-book-one with all four extra rules.\n\n"
            + _KABE
            + "\n\n"
            + _MAWASHI
            + "\n\n"
            + _LOOKAHEAD
            + "\n\n"
            + _PLACEMENT
            + "\n\n"
            + _BOOK
        ),
        "heuristic-kabe": (
            "The stock heuristic with one extra rule.\n\n"
            + _KABE
            + "\n\n"
            + _HEUR
            + " "
            + _HEUR_FOLD
        ),
        "heuristic-mawashi": (
            "The stock heuristic with one extra rule.\n\n"
            + _MAWASHI
            + "\n\n"
            + _HEUR
            + " "
            + _HEUR_FOLD
        ),
        "heuristic-lookahead": (
            "The stock heuristic with one extra rule.\n\n"
            + _LOOKAHEAD
            + "\n\n"
            + _HEUR
            + " "
            + _HEUR_FOLD
        ),
        "heuristic-placement": (
            "The stock heuristic with one extra rule.\n\n"
            + _PLACEMENT
            + "\n\n"
            + _HEUR
            + " "
            + _HEUR_FOLD
        ),
        "heuristic-plus": (
            "The stock heuristic with all four extra rules.\n\n"
            + _KABE
            + "\n\n"
            + _MAWASHI
            + "\n\n"
            + _LOOKAHEAD
            + "\n\n"
            + _PLACEMENT
            + "\n\n"
            + _HEUR
            + " "
            + _HEUR_FOLD
        ),
    }
)


def describe(name: str) -> str:
    """The long description of a registry bot (its one-liner if none is written)."""
    if name in DESCRIPTIONS:
        return DESCRIPTIONS[name]
    spec = BOTS.get(name)
    return spec.desc if spec else ""
