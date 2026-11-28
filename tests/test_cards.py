"""The card and unit tables, built from data/game_data.json."""

import ast
import inspect

import pytest

from clashroyalebuildabot.game import game_data
from clashroyalebuildabot.game.cards import Cards, _CardsNamespace
from clashroyalebuildabot.game.units import Target, Transport, Units
from clashroyalebuildabot.game.units import _UnitsNamespace as UnitsTable

Table = _CardsNamespace | UnitsTable


def _type_checking_attrs(cls: type) -> list[str]:
    """Attribute names declared inside ``if TYPE_CHECKING:`` on ``cls``."""
    tree = ast.parse(inspect.getsource(cls))
    class_def = tree.body[0]
    assert isinstance(class_def, ast.ClassDef)
    attrs: list[str] = []
    for stmt in class_def.body:
        if (
            isinstance(stmt, ast.If)
            and isinstance(stmt.test, ast.Name)
            and stmt.test.id == "TYPE_CHECKING"
        ):
            attrs.extend(
                node.target.id
                for node in stmt.body
                if isinstance(node, ast.AnnAssign)
                and isinstance(node.target, ast.Name)
            )
    return attrs


@pytest.mark.parametrize("table", [Cards, Units], ids=["cards", "units"])
def test_each_is_an_attribute_by_its_name(table: Table) -> None:
    for entry in table.all():
        assert getattr(table, entry.name.upper()) is entry
    for missing in ("NO_SUCH_THING", "knight"):
        with pytest.raises(AttributeError):
            getattr(table, missing)


@pytest.mark.parametrize(
    ("cls", "names"),
    [
        (_CardsNamespace, game_data.card_names()),
        (UnitsTable, game_data.unit_names()),
    ],
    ids=["cards", "units"],
)
def test_type_checking_annotations_match_game_data(
    cls: type, names: list[str]
) -> None:
    assert _type_checking_attrs(cls) == [name.upper() for name in names]


@pytest.mark.parametrize("table", [Cards, Units], ids=["cards", "units"])
def test_by_name(table: Table) -> None:
    for entry in table.all():
        assert table.by_name(entry.name) is entry
    with pytest.raises(KeyError):
        table.by_name("no_such_thing")


def test_a_card_has_the_units_its_summons_spawn() -> None:
    assert Cards.WITCH.units == (Units.WITCH, Units.SKELETON)
    assert Units.BOMB in Cards.BALLOON.units


def test_units_are_read_from_their_stats() -> None:
    assert Units.BABY_DRAGON.transport == Transport.AIR
    assert Units.GIANT.target == Target.BUILDINGS
    assert Units.CANNON.transport is None
    assert Units.GIANT_SNOWBALL.transport is None
