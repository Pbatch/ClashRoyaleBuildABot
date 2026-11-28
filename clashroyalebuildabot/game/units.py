from dataclasses import dataclass
from enum import StrEnum, auto
from typing import TYPE_CHECKING, Any

from clashroyalebuildabot.game import game_data


class UnitCategory(StrEnum):
    TROOP = auto()
    BUILDING = auto()


class Target(StrEnum):
    AIR = auto()
    GROUND = auto()
    BUILDINGS = auto()
    ALL = auto()


class Transport(StrEnum):
    AIR = auto()
    GROUND = auto()


@dataclass(frozen=True)
class Unit:
    name: str
    category: UnitCategory
    target: Target | None = None
    transport: Transport | None = None


@dataclass(frozen=True)
class Position:
    conf: float
    tile_x: int
    tile_y: int


@dataclass(frozen=True)
class UnitDetection:
    unit: Unit
    position: Position


def _target(stats: dict[str, Any]) -> Target | None:
    if stats["targets_only_buildings"]:
        return Target.BUILDINGS
    if stats["attacks_air"] and stats["attacks_ground"]:
        return Target.ALL
    if stats["attacks_ground"]:
        return Target.GROUND
    if stats["attacks_air"]:
        return Target.AIR
    return None


def _transport(stats: dict[str, Any]) -> Transport | None:
    if stats["building"] or stats["projectile"]:
        return None
    return Transport.AIR if stats["flying"] else Transport.GROUND


class _UnitsNamespace:
    """Every unit, from the game's own files (see game_data), each an
    attribute named in capitals: Units.BABY_DRAGON."""

    if TYPE_CHECKING:
        ARCHER: Unit
        ARCHER_QUEEN: Unit
        BABY_DRAGON: Unit
        BALLOON: Unit
        BANDIT: Unit
        BARBARIAN: Unit
        BARBARIAN_HUT: Unit
        BAT: Unit
        BATTLE_HEALER: Unit
        BATTLE_RAM: Unit
        BERSERKER: Unit
        BOMB: Unit
        BOMB_TOWER: Unit
        BOMBER: Unit
        BOSS_BANDIT: Unit
        BOWLER: Unit
        BRAWLER: Unit
        CANNON: Unit
        CANNON_CART: Unit
        DARK_PRINCE: Unit
        DART_GOBLIN: Unit
        ELECTRO_DRAGON: Unit
        ELECTRO_GIANT: Unit
        ELECTRO_SPIRIT: Unit
        ELECTRO_WIZARD: Unit
        ELITE_BARBARIAN: Unit
        ELIXIR_COLLECTOR: Unit
        ELIXIR_GOLEM_LARGE: Unit
        ELIXIR_GOLEM_MEDIUM: Unit
        ELIXIR_GOLEM_SMALL: Unit
        EXECUTIONER: Unit
        FIRE_SPIRIT: Unit
        FIRECRACKER: Unit
        FISHERMAN: Unit
        FLYING_MACHINE: Unit
        FURNACE: Unit
        GIANT: Unit
        GIANT_SKELETON: Unit
        GIANT_SNOWBALL: Unit
        GOBLIN: Unit
        GOBLIN_CAGE: Unit
        GOBLIN_DEMOLISHER: Unit
        GOBLIN_DRILL: Unit
        GOBLIN_GIANT: Unit
        GOBLIN_HUT: Unit
        GOBLIN_MACHINE: Unit
        GOBLINSTEIN: Unit
        GOBLINSTEIN_DOCTOR: Unit
        GOLDEN_KNIGHT: Unit
        GOLEM: Unit
        GOLEMITE: Unit
        GUARD: Unit
        HEAL_SPIRIT: Unit
        HOG: Unit
        HOG_RIDER: Unit
        HUNTER: Unit
        ICE_GOLEM: Unit
        ICE_SPIRIT: Unit
        ICE_WIZARD: Unit
        INFERNO_DRAGON: Unit
        INFERNO_TOWER: Unit
        KNIGHT: Unit
        LAVA_HOUND: Unit
        LAVA_PUP: Unit
        LITTLE_PRINCE: Unit
        LUMBERJACK: Unit
        MAGIC_ARCHER: Unit
        MEGA_KNIGHT: Unit
        MEGA_MINION: Unit
        MIGHTY_MINER: Unit
        MINER: Unit
        MINION: Unit
        MINIPEKKA: Unit
        MONK: Unit
        MORTAR: Unit
        MOTHER_WITCH: Unit
        MUSKETEER: Unit
        NIGHT_WITCH: Unit
        PEKKA: Unit
        PHOENIX_EGG: Unit
        PHOENIX_LARGE: Unit
        PHOENIX_SMALL: Unit
        PRINCE: Unit
        PRINCESS: Unit
        RAM_RIDER: Unit
        RASCAL_BOY: Unit
        RASCAL_GIRL: Unit
        ROYAL_GHOST: Unit
        ROYAL_GIANT: Unit
        ROYAL_GUARDIAN: Unit
        ROYAL_HOG: Unit
        ROYAL_RECRUIT: Unit
        RUNE_GIANT: Unit
        SKELETON: Unit
        SKELETON_BARREL: Unit
        SKELETON_DRAGON: Unit
        SKELETON_KING: Unit
        SPARKY: Unit
        SPEAR_GOBLIN: Unit
        SPIRIT_EMPRESS: Unit
        SPIRIT_EMPRESS_MOUNTED: Unit
        SUSPICIOUS_BUSH: Unit
        TESLA: Unit
        TOMBSTONE: Unit
        VALKYRIE: Unit
        WALL_BREAKER: Unit
        WITCH: Unit
        WIZARD: Unit
        X_BOW: Unit
        ZAPPY: Unit

    def __init__(self) -> None:
        self._by_name = {
            name: Unit(
                name,
                category=(
                    UnitCategory.BUILDING
                    if stats["building"]
                    else UnitCategory.TROOP
                ),
                target=_target(stats),
                transport=_transport(stats),
            )
            for name, stats in sorted(game_data.data()["units"].items())
        }
        for name, unit in self._by_name.items():
            setattr(self, name.upper(), unit)

    def all(self) -> tuple[Unit, ...]:
        """Every unit, by name."""
        return tuple(self._by_name.values())

    def by_name(self, name: str) -> Unit:
        """The unit called name (``"baby_dragon"``). Raises KeyError if
        there's none."""
        try:
            return self._by_name[name]
        except KeyError:
            raise KeyError(f"No unit named {name!r}") from None


Units = _UnitsNamespace()
