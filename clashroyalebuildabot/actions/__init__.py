import functools
from collections.abc import Sequence
from typing import cast

from clashroyalebuildabot.actions.generic.action import Action
from clashroyalebuildabot.actions.generic.bridge_action import BridgeAction
from clashroyalebuildabot.actions.generic.defense_action import DefenseAction
from clashroyalebuildabot.actions.generic.spell_action import SpellAction
from clashroyalebuildabot.game import game_data
from clashroyalebuildabot.game.cards import Card, Cards

from .archers_action import ArchersAction
from .arrows_action import ArrowsAction
from .baby_dragon_action import BabyDragonAction
from .bats_action import BatsAction
from .cannon_action import CannonAction
from .fireball_action import FireballAction
from .giant_action import GiantAction
from .goblin_barrel_action import GoblinBarrelAction
from .knight_action import KnightAction
from .minions_action import MinionsAction
from .minipekka_action import MinipekkaAction
from .musketeer_action import MusketeerAction
from .witch_action import WitchAction
from .zap_action import ZapAction

_BUNDLED: tuple[type[Action], ...] = (
    ArchersAction,
    ArrowsAction,
    BabyDragonAction,
    BatsAction,
    CannonAction,
    FireballAction,
    GiantAction,
    GoblinBarrelAction,
    KnightAction,
    MinionsAction,
    MinipekkaAction,
    MusketeerAction,
    WitchAction,
    ZapAction,
)

BUNDLED_ACTIONS: dict[Card, type[Action]] = {
    action.CARD: action for action in _BUNDLED
}


@functools.cache
def action_for(card: Card) -> type[Action]:
    """Return the bundled Action for ``card``, or a generic fallback chosen
    from its card type in game_data.json."""
    bundled = BUNDLED_ACTIONS.get(card)
    if bundled is not None:
        return bundled

    info = game_data.data()["cards"][card.name]
    card_type = info["type"]
    attrs: dict[str, object] = {"CARD": card}
    spell = info.get("spell")
    base: type[Action]
    if (
        card_type == "spell"
        and spell
        and spell.get("radius")
        and card.name not in {"clone", "rage"}
    ):
        base = SpellAction
        attrs["RADIUS"] = float(spell["radius"])
    elif card_type == "building":
        base = DefenseAction
    else:
        base = BridgeAction

    class_name = "".join(part.title() for part in card.name.split("_"))
    return cast("type[Action]", type(f"{class_name}Action", (base,), attrs))


def actions_for_deck(deck: Sequence[str]) -> list[type[Action]]:
    """Resolve card names (e.g. ``["knight", ...]``) to Action classes."""
    return [action_for(Cards.by_name(name)) for name in deck]


__all__ = [
    "BUNDLED_ACTIONS",
    "ArchersAction",
    "ArrowsAction",
    "BabyDragonAction",
    "BatsAction",
    "CannonAction",
    "FireballAction",
    "GiantAction",
    "GoblinBarrelAction",
    "KnightAction",
    "MinionsAction",
    "MinipekkaAction",
    "MusketeerAction",
    "WitchAction",
    "ZapAction",
    "action_for",
    "actions_for_deck",
]
