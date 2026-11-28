from dataclasses import dataclass
from typing import TYPE_CHECKING

from clashroyalebuildabot.game import game_data
from clashroyalebuildabot.game.units import Unit, Units

# Cards in a Clash Royale deck
DECK_SIZE = 8


@dataclass(frozen=True)
class Card:
    name: str
    # Elixir. Mirror's is what it adds to the cost of the card it copies.
    cost: int
    # The game's id, as in a deck link.
    id_: int
    # Playable on the opponent's side of the arena too.
    target_anywhere: bool = False
    # Every unit it can put in the arena: what it summons, and what those
    # spawn, drop or turn into.
    units: tuple[Unit, ...] = ()


class _CardsNamespace:
    """Every card, from the game's own files (see game_data), each an
    attribute named in capitals: Cards.BABY_DRAGON."""

    if TYPE_CHECKING:
        ARCHER_QUEEN: Card
        ARCHERS: Card
        ARROWS: Card
        BABY_DRAGON: Card
        BALLOON: Card
        BANDIT: Card
        BARBARIAN_BARREL: Card
        BARBARIAN_HUT: Card
        BARBARIANS: Card
        BATS: Card
        BATTLE_HEALER: Card
        BATTLE_RAM: Card
        BERSERKER: Card
        BOMB_TOWER: Card
        BOMBER: Card
        BOSS_BANDIT: Card
        BOWLER: Card
        CANNON: Card
        CANNON_CART: Card
        CLONE: Card
        DARK_PRINCE: Card
        DART_GOBLIN: Card
        EARTHQUAKE: Card
        ELECTRO_DRAGON: Card
        ELECTRO_GIANT: Card
        ELECTRO_SPIRIT: Card
        ELECTRO_WIZARD: Card
        ELITE_BARBARIANS: Card
        ELIXIR_COLLECTOR: Card
        ELIXIR_GOLEM: Card
        EXECUTIONER: Card
        FIRE_SPIRIT: Card
        FIREBALL: Card
        FIRECRACKER: Card
        FISHERMAN: Card
        FLYING_MACHINE: Card
        FREEZE: Card
        FURNACE: Card
        GIANT: Card
        GIANT_SKELETON: Card
        GIANT_SNOWBALL: Card
        GOBLIN_BARREL: Card
        GOBLIN_CAGE: Card
        GOBLIN_CURSE: Card
        GOBLIN_DEMOLISHER: Card
        GOBLIN_DRILL: Card
        GOBLIN_GANG: Card
        GOBLIN_GIANT: Card
        GOBLIN_HUT: Card
        GOBLIN_MACHINE: Card
        GOBLINS: Card
        GOBLINSTEIN: Card
        GOLDEN_KNIGHT: Card
        GOLEM: Card
        GRAVEYARD: Card
        GUARDS: Card
        HEAL_SPIRIT: Card
        HOG_RIDER: Card
        HUNTER: Card
        ICE_GOLEM: Card
        ICE_SPIRIT: Card
        ICE_WIZARD: Card
        INFERNO_DRAGON: Card
        INFERNO_TOWER: Card
        KNIGHT: Card
        LAVA_HOUND: Card
        LIGHTNING: Card
        LITTLE_PRINCE: Card
        LUMBERJACK: Card
        MAGIC_ARCHER: Card
        MEGA_KNIGHT: Card
        MEGA_MINION: Card
        MIGHTY_MINER: Card
        MINER: Card
        MINION_HORDE: Card
        MINIONS: Card
        MINIPEKKA: Card
        MIRROR: Card
        MONK: Card
        MORTAR: Card
        MOTHER_WITCH: Card
        MUSKETEER: Card
        NIGHT_WITCH: Card
        PEKKA: Card
        PHOENIX: Card
        POISON: Card
        PRINCE: Card
        PRINCESS: Card
        RAGE: Card
        RAM_RIDER: Card
        RASCALS: Card
        ROCKET: Card
        ROYAL_DELIVERY: Card
        ROYAL_GHOST: Card
        ROYAL_GIANT: Card
        ROYAL_HOGS: Card
        ROYAL_RECRUITS: Card
        RUNE_GIANT: Card
        SKELETON_ARMY: Card
        SKELETON_BARREL: Card
        SKELETON_DRAGONS: Card
        SKELETON_KING: Card
        SKELETONS: Card
        SPARKY: Card
        SPEAR_GOBLINS: Card
        SPIRIT_EMPRESS: Card
        SUSPICIOUS_BUSH: Card
        TESLA: Card
        THE_LOG: Card
        THREE_MUSKETEERS: Card
        TOMBSTONE: Card
        TORNADO: Card
        VALKYRIE: Card
        VINES: Card
        VOID: Card
        WALL_BREAKERS: Card
        WITCH: Card
        WIZARD: Card
        X_BOW: Card
        ZAP: Card
        ZAPPIES: Card

    def __init__(self) -> None:
        self._by_name = {
            name: Card(
                name,
                cost=card["cost"],
                id_=card["id"],
                target_anywhere=card["target_anywhere"],
                units=tuple(Units.by_name(unit) for unit in card["units"]),
            )
            for name, card in sorted(game_data.data()["cards"].items())
        }
        for name, card in self._by_name.items():
            setattr(self, name.upper(), card)

    def all(self) -> tuple[Card, ...]:
        """Every card, by name."""
        return tuple(self._by_name.values())

    def by_name(self, name: str) -> Card:
        """The card called name (``"baby_dragon"``). Raises KeyError if
        there's none."""
        try:
            return self._by_name[name]
        except KeyError:
            raise KeyError(f"No card named {name!r}") from None


Cards = _CardsNamespace()
