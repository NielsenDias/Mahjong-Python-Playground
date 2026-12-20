"""One-paragraph strategy notes for the profile PDF: (idea, why it could work, why not)."""

BLURBS: dict[str, tuple[str, str, str]] = {
    # tier 1
    "abort-enjoyer": (
        "Tries to end hands early through abortive draws instead of winning them.",
        "Every aborted hand is one nobody else scores; a calm way to protect a lead.",
        "Aborts are rare and it gives up its own good hands chasing them.",
    ),
    "alphabetical": (
        "Discards whichever tile's English name comes first in the alphabet.",
        "Fully deterministic, so it is a clean control: anything beating it is learning.",
        "Alphabetical order has nothing to do with hand value or safety.",
    ),
    "caller": (
        "Calls every chi and pon it is offered and throws random non-honors.",
        "Open melds move a hand forward fast, and it sometimes lucks into yakuhai.",
        "Most open hands have no yaku, so it can rarely actually win them.",
    ),
    "contrarian": (
        "Throws the tile type that has shown up least in the ponds.",
        "Rare tiles are often live, so this keeps an odd kind of balance.",
        "Unseen tiles are the most dangerous ones to throw into a riichi.",
    ),
    "copycat": (
        "Throws the same tile the player before it just threw, when it can.",
        "Matching the previous discard is often genbutsu for one opponent.",
        "It ignores its own hand completely, so it almost never gets tenpai.",
    ),
    "dora-hoarder": (
        "Never discards dora or red fives; otherwise random.",
        "If it ever wins, the hand is worth a lot.",
        "Random play rarely wins, and holding dora alone builds nothing.",
    ),
    "honor-dumper": (
        "The textbook beginner: honors first, then terminals, then anything.",
        "Early honor dumps are cheap and a common first step for real players.",
        "It throws away yakuhai pairs and never shapes the rest of the hand.",
    ),
    "honor-hoarder": (
        "Keeps every honor tile as long as it has anything else to throw.",
        "Holding honors late is safe-ish, and pairs of dragons give yaku.",
        "A hand clogged with honors almost never becomes tenpai.",
    ),
    "kan-addict": (
        "Declares every kan it legally can; random otherwise.",
        "Each kan flips a new dora and draws a replacement tile.",
        "The new dora help everyone, and open kans wreck its own defense.",
    ),
    "leftmost": (
        "Discards the lowest tile in its sorted hand (manzu 1 first).",
        "Deterministic baseline with a fixed suit bias.",
        "It shreds the manzu suit and keeps honors that do nothing.",
    ),
    "never-win": (
        "Refuses every win; otherwise random.",
        "A control: plays like random, so the gap to random is the value of winning.",
        "Without wins the only possible result is losing points slowly.",
    ),
    "random": (
        "Any legal action, uniformly at random, but always takes a win.",
        "The zero point of the ladder: everything is measured from here.",
        "No plan, no defense, no hand building.",
    ),
    "rightmost": (
        "Discards the highest tile in its sorted hand, which means honors first.",
        "Throwing honors early is accidentally decent beginner strategy.",
        "Once the honors are gone it cuts the souzu top-down with no plan.",
    ),
    "trend-follower": (
        "Throws the tile type that is most common across all the ponds.",
        "Tiles everyone has discarded are usually safe; it is a crude defense.",
        "Safe tiles are rarely the ones its own hand wants gone.",
    ),
    "tsumogiri": (
        "Throws whatever tile it just drew.",
        "Its hand never changes, so it can't deal into anything it built.",
        "Its 13 starting tiles are all it will ever have.",
    ),
    "yes-man": (
        "Says yes to every win, call, kan, riichi and abort.",
        "Never misses a win it is offered.",
        "Calls kill its hand value and kans feed everyone dora.",
    ),
    # tier 2
    "bad-wait-lover": (
        "Strong player that only riichis on single-tile waits.",
        "Single waits on honors or edge tiles can be surprisingly hard to read.",
        "Two-sided waits win roughly twice as often; this throws that away.",
    ),
    "baseline": (
        "The reference: fast for six turns, careful after nine, folds without tenpai.",
        "Pushes when the risk is low and gets out of the way when hands are ready.",
        "Folding every non-tenpai hand late gives up some winnable ones.",
    ),
    "riichi-book-one": (
        "Plays by Riichi Book 1: efficient discards, riichi by default, push/fold by wait "
        "and value.",
        "Folds two-away hands, pushes good waits and big hands, and opens only for a yaku: the "
        "standard advice for a reason.",
        "Rules of thumb ignore scores and placement, and its hand reading is only dora counts and "
        "wait sizes.",
    ),
    "betaori-wall": (
        "Always throws its safest tile, never riichis, never calls.",
        "Deals in almost never.",
        "It also almost never wins, so tsumo payments slowly drain it.",
    ),
    "coward": (
        "Folds the moment anyone calls or declares riichi.",
        "Very low deal-in rate.",
        "Someone calls in almost every hand, so it gives up winnable hands constantly.",
    ),
    "dama-only": (
        "The heuristic bot, but it never declares riichi.",
        "Keeps flexibility and doesn't announce its tenpai to the table.",
        "Riichi is often the only yaku; closed hands without it can't ron.",
    ),
    "early-bird": (
        "Plays for speed for six turns, then folds the rest of the hand.",
        "Early discards are safe and early tenpai is the most valuable.",
        "Most hands aren't ready by turn six, so it quits a lot of good starts.",
    ),
    "full-push": (
        "The heuristic bot with defense removed: never folds.",
        "Maximum win rate and every riichi gets played out.",
        "Pushing two-shanten hands into a riichi is how points disappear.",
    ),
    "furiten-fan": (
        "Never folds and likes riichi waits on tiles it already discarded.",
        "Furiten waits still win by tsumo, and opponents read them as safe.",
        "It can't ron at all, which roughly halves its winning chances.",
    ),
    "genbutsu-purist": (
        "Throws a tile every opponent has already discarded, whenever it has one.",
        "A 100%-safe tile against everyone never deals in.",
        "Safe tiles are often the ones its own hand needs, so it slows down.",
    ),
    "greedy-shanten": (
        "Picks the discard with the lowest shanten, random among ties; no defense.",
        "Pure efficiency gets to tenpai quickly.",
        "Without ukeire it picks bad shapes, and without defense it deals in a lot.",
    ),
    "heuristic": (
        "Shanten plus tile-acceptance efficiency, folding against riichi.",
        "Solid, simple fundamentals: the yardstick the zoo is built on.",
        "No reading of open hands, no hand value planning, no placement sense.",
    ),
    "keishiki-tenpai": (
        "Builds tenpai for the exhaustive draw; only wins on the last four tiles.",
        "Tenpai payments at the draw are free points without risk.",
        "Skipping wins earlier in the hand costs far more than draw payments.",
    ),
    "late-bloomer": (
        "Plays dead safe for six turns, then pushes everything.",
        "Early safety costs little; late pushing catches up on value.",
        "It saves its pushing for exactly when opponents are most dangerous.",
    ),
    "riichi-hater": (
        "Ignores every riichi and pushes, but folds to open hands with three melds.",
        "Fighting back stops riichi players from getting free tsumo.",
        "Riichi hands are the most dangerous ones to push into.",
    ),
    "riichi-spammer": (
        "Riichi on any tenpai with any wait, then never folds.",
        "Riichi adds a han and ura dora, and pressure makes others fold.",
        "Bad waits under riichi can't fold or improve; dealing in still happens.",
    ),
    "speed-demon": (
        "Calls anything that lowers shanten, whether the hand has a yaku or not.",
        "Reaches tenpai very fast.",
        "Many open tenpai hands have no yaku and can't win at all.",
    ),
    # tier 3
    "chanta-child": (
        "Every block must contain a terminal or an honor.",
        "Chanta is worth 2 han closed and combines with yakuhai.",
        "It throws away middle tiles that make most hands fast.",
    ),
    "chiitoitsu-only": (
        "Collects seven pairs and nothing else.",
        "Pairs are easy to see and tanki waits can pick safe-looking tiles.",
        "Many starting hands are far from seven pairs, and it can't call.",
    ),
    "chinitsu-or-bust": (
        "One suit, no honors, ever.",
        "Chinitsu is 6 han closed: a won hand is a big swing.",
        "Most hands never get there, and a one-suit pond is easy to read.",
    ),
    "dora-maximizer": (
        "Builds around dora and red fives and never throws them.",
        "Dora add han to every win without changing the hand shape.",
        "Holding a dora that doesn't fit slows the hand and can't be folded.",
    ),
    "honitsu-fanatic": (
        "Keeps its longest suit plus honors and dumps the rest.",
        "Honitsu is reachable often and stacks with yakuhai.",
        "A one-suit pond warns everyone, and some hands are too split to fit.",
    ),
    "ittsu-seeker": (
        "Wants a 1-9 straight in a single suit.",
        "Ittsu is 2 han closed and can be called openly.",
        "It needs nine specific tiles in a row, so it is often stuck.",
    ),
    "kokushi-only": (
        "Chases thirteen orphans every single hand.",
        "When it hits, it is a yakuman.",
        "Kokushi needs 13 specific tiles and is achieved maybe once in hundreds of hands.",
    ),
    "pinfu-purist": (
        "Closed, no honors, sequences only.",
        "Pinfu hands have the best waits and combine with riichi and tanyao.",
        "Refusing pairs of honors and calls slows down many hands.",
    ),
    "sanshoku-seeker": (
        "Locks onto the best mixed triple sequence (same run in all three suits).",
        "Sanshoku is 2 han closed and fits naturally with pinfu.",
        "It needs three exact runs, so it rarely all comes together.",
    ),
    "tanyao-only": (
        "All simples: dumps terminals and honors, calls open tanyao.",
        "Open tanyao is a quick, cheap way to always have a yaku.",
        "Cheap wins don't add up much, and simples are the most dangerous discards.",
    ),
    "toitoi-hunter": (
        "Pons everything and keeps pairs.",
        "Toitoi is 2 han and pons are easy to get from three opponents.",
        "Four open triplets make a very obvious, very slow hand.",
    ),
    "yakuhai-only": (
        "Hoards dragons and value winds and pons them on sight.",
        "One yakuhai pon gives an instant yaku and a quick hand.",
        "Hoarding honors without pairs wastes tiles, and the wins are cheap.",
    ),
    "yakuman-or-bust": (
        "Picks the nearest yakuman and never settles for less.",
        "Each win is a 32,000+ point swing.",
        "Yakuman come along roughly once in thousands of hands.",
    ),
    # tier 4
    "bully": (
        "Targets whoever has the fewest points: only rons them, pushes against them.",
        "The weakest player is often the most likely to push recklessly.",
        "Turning down rons from everyone else throws away real points.",
    ),
    "chatterbox": (
        "Pons everything it can, just to keep the game moving.",
        "Pons skip turns and break other players' rhythm.",
        "Most of those pons have no yaku and wreck its own hand.",
    ),
    "dealer-hater": (
        "Targets the dealer, and pons to skip their turns.",
        "Dealer wins pay 1.5x, so stopping the dealer protects everyone.",
        "Skipping rons from non-dealers and making spite calls cost it points.",
    ),
    "grandma": (
        "Keeps the pretty tiles (dragons, red fives), only pons dragons, never riichis.",
        "Dragon pons give an easy yaku, and red fives add value.",
        "No riichi and no flexibility means a lot of closed hands without a yaku.",
    ),
    "grudge-holder": (
        "Targets whoever last took points off it.",
        "Revenge pressure on one opponent can stop a hot streak.",
        "Passing on rons from everyone else throws away points.",
    ),
    "hitman": (
        "Only rons the player across, and never folds to their riichi.",
        "Concentrating losses on one player can decide placements.",
        "Refusing to fold to riichi gives it the worst deal-in rate in the zoo.",
    ),
    "kamicha-grudge": (
        "Calls anything useful, but only from the player on its left.",
        "Chi only comes from the left anyway, so it barely loses calls.",
        "Ignoring pons from the other two seats slows its hands a little.",
    ),
    "kingmaker": (
        "Feeds the next player whenever they look ready.",
        "Nothing, really: it is a model of a player helping a friend.",
        "Dealing in on purpose is the most expensive habit there is.",
    ),
    "overthinker": (
        "The heuristic bot that second-guesses into a random tile 20% of the time.",
        "Four times in five it is still the solid heuristic.",
        "Random discards break good shapes and sometimes deal in.",
    ),
    "placement-sitter": (
        "Folds everything in first place and pushes everything in last.",
        "Placement is what scores, so changing risk by standing makes sense.",
        "Total folding and total pushing are both far too extreme.",
    ),
    "red-five-kid": (
        "Worships red fives: keeps every five and breaks any hand for them.",
        "Each red five is a free han.",
        "Holding every five ruins hand shapes and makes it easy to read.",
    ),
    "robin-hood": (
        "Targets whoever is leading.",
        "Knocking the leader down keeps the race open.",
        "Passing on rons from the other players throws away points.",
    ),
    "superstitious": (
        "Throws 4s first (unlucky) and never lets go of 7s and 8s (lucky).",
        "Mostly plays normally; the bias only touches a few tiles.",
        "Throwing 4s breaks good middle shapes, and 7s and 8s can be dead weight.",
    ),
    "terminal-phobe": (
        "Hates 1s and 9s: throws them on sight.",
        "Throwing terminals early is common sense and leans toward tanyao.",
        "Throwing them on sight also breaks penchan shapes and late safety.",
    ),
    "tilt": (
        "Solid until it deals in, then reckless for the next three hands.",
        "Most of the time it is the heuristic bot.",
        "Each deal-in triggers more random play, which leads to more deal-ins.",
    ),
}
