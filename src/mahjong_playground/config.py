"""Ruleset configuration (#28)."""

from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class RuleConfig:
    """Immutable rules. Defaults follow common online (Tenhou-style) rules."""

    aka: bool = True  # one red five per suit (tile ids 16, 52, 88)
    kuitan: bool = True  # open tanyao
    game_length: str = "hanchan"  # "tonpuusen" (East only) | "hanchan" (East + South)
    start_points: int = 25000
    return_points: int = 30000  # oka = 4 * (return - start) to first place
    uma: tuple[int, int, int, int] = (20, 10, -10, -20)  # in thousands
    multiple_ron: str = "double"  # "double" (3 rons = abort) | "all" | "atamahane"
    abortive_draws: bool = True  # kyuushu, suufon renda, suucha riichi, suukaikan, sanchahou
    nagashi_mangan: bool = True
    kiriage_mangan: bool = False
    agari_yame: bool = True  # all-last dealer who leads with >= target may end (also tenpai-yame)
    kokushi_chankan_ankan: bool = False  # Tenhou: kokushi may not rob a closed kan
    bust_ends_game: bool = True
    pao: bool = True  # liability for feeding the last daisangen / daisuushii set (Tenhou)
    renhou: str = "off"  # ron before your first draw: "off" (Tenhou) | "mangan" | "yakuman"

    def __post_init__(self) -> None:
        if self.game_length not in ("tonpuusen", "hanchan"):
            raise ValueError(f"game_length: {self.game_length!r}")
        if self.multiple_ron not in ("double", "all", "atamahane"):
            raise ValueError(f"multiple_ron: {self.multiple_ron!r}")
        if self.renhou not in ("off", "mangan", "yakuman"):
            raise ValueError(f"renhou: {self.renhou!r}")
        if len(self.uma) != 4:
            raise ValueError("uma needs 4 values")


DEFAULT_RULES = RuleConfig()
