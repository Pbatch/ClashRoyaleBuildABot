import os
from collections.abc import Callable, Iterable

import pytest

from clashroyalebuildabot.config import Config, load_config
from clashroyalebuildabot.game import ScreenName, State
from clashroyalebuildabot.game.cards import Card
from clashroyalebuildabot.game.timer import Timer
from clashroyalebuildabot.game.towers import Tower, Towers
from clashroyalebuildabot.game.units import (
    Position,
    Unit,
    UnitDetection,
    Units,
)

type StateFactory = Callable[..., State]
type UnitFactory = Callable[..., UnitDetection]


def make_unit(
    tile_x: int, tile_y: int, unit: Unit = Units.KNIGHT
) -> UnitDetection:
    return UnitDetection(unit, Position(1.0, tile_x, tile_y))


def make_state(
    *,
    allies: Iterable[UnitDetection] = (),
    enemies: Iterable[UnitDetection] = (),
    elixir: int = 5,
    left_enemy_hp: float = 1.0,
    right_enemy_hp: float = 1.0,
    left_ally_hp: float = 1.0,
    right_ally_hp: float = 1.0,
    cards: Iterable[Card | None] = (),
    ready: Iterable[int] = (),
    screen: ScreenName = ScreenName.IN_GAME,
) -> State:
    towers = Towers(
        left_enemy_princess=Tower(hp=left_enemy_hp),
        right_enemy_princess=Tower(hp=right_enemy_hp),
        left_ally_princess=Tower(hp=left_ally_hp),
        right_ally_princess=Tower(hp=right_ally_hp),
    )
    return State(
        allies=list(allies),
        enemies=list(enemies),
        elixir=elixir,
        towers=towers,
        timer=Timer(),
        cards=list(cards),
        ready=list(ready),
        screen=screen,
    )


@pytest.fixture
def state_factory() -> StateFactory:
    return make_state


@pytest.fixture
def unit_factory() -> UnitFactory:
    return make_unit


def default_config() -> Config:
    """The shipped default settings, ignoring any local config.yaml."""
    return load_config(user_config_path=os.devnull + ".missing")
