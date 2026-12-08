import pytest

from clashroyalebuildabot.actions import (
    BUNDLED_ACTIONS,
    ArchersAction,
    BabyDragonAction,
    BatsAction,
    FireballAction,
    GiantAction,
    GoblinBarrelAction,
    KnightAction,
    MinipekkaAction,
    MusketeerAction,
    WitchAction,
    action_for,
    actions_for_deck,
)
from clashroyalebuildabot.actions.generic.bridge_action import (
    LEFT_BRIDGE,
    RIGHT_BRIDGE,
    BridgeAction,
)
from clashroyalebuildabot.actions.generic.defense_action import DefenseAction
from clashroyalebuildabot.actions.generic.spell_action import SpellAction
from clashroyalebuildabot.bot.policy import ScoringPolicy
from clashroyalebuildabot.constants.device_screen import ALLY_TILES
from clashroyalebuildabot.game.cards import Cards
from tests.conftest import StateFactory, UnitFactory


class TestDefenseAction:
    def test_no_enemies_scores_zero(self, state_factory: StateFactory) -> None:
        state = state_factory()
        assert KnightAction(0, 8, 9).calculate_score(state) == [0]

    def test_enemies_on_their_side_are_ignored(
        self, state_factory: StateFactory, unit_factory: UnitFactory
    ) -> None:
        state = state_factory(enemies=[unit_factory(4, 20)])
        assert KnightAction(0, 8, 9).calculate_score(state) == [0]

    def test_non_defensive_tile_scores_zero(
        self, state_factory: StateFactory, unit_factory: UnitFactory
    ) -> None:
        state = state_factory(enemies=[unit_factory(4, 10)])
        assert KnightAction(0, 3, 3).calculate_score(state) == [0]

    @pytest.mark.parametrize(
        ("enemy_x", "good_x", "bad_x"),
        [(4, 8, 9), (13, 9, 8)],
        ids=["threat-left", "threat-right"],
    )
    def test_defends_on_threatened_side(
        self,
        state_factory: StateFactory,
        unit_factory: UnitFactory,
        enemy_x: int,
        good_x: int,
        bad_x: int,
    ) -> None:
        state = state_factory(enemies=[unit_factory(enemy_x, 10)])
        assert KnightAction(0, good_x, 9).calculate_score(state) == [1]
        assert KnightAction(0, bad_x, 9).calculate_score(state) == [0]


class TestBridgeAction:
    def test_requires_full_elixir(self, state_factory: StateFactory) -> None:
        state = state_factory(elixir=9)
        assert MinipekkaAction(0, *LEFT_BRIDGE).calculate_score(state) == [0]

    def test_prefers_weaker_tower(self, state_factory: StateFactory) -> None:
        state = state_factory(elixir=10, left_enemy_hp=0.3, right_enemy_hp=0.8)
        left = MinipekkaAction(0, *LEFT_BRIDGE).calculate_score(state)
        right = MinipekkaAction(0, *RIGHT_BRIDGE).calculate_score(state)
        assert left > right

    @pytest.mark.parametrize("tile", [LEFT_BRIDGE, RIGHT_BRIDGE])
    def test_bridge_tiles_are_always_offered(
        self, tile: tuple[int, int]
    ) -> None:
        # The bot only scores tiles it offers, and the bridge itself isn't
        # offered while the enemy princess tower stands.
        assert list(tile) in ALLY_TILES

    def test_giant_plays_at_bridge(self, state_factory: StateFactory) -> None:
        state = state_factory(elixir=10)
        assert GiantAction(0, *LEFT_BRIDGE).calculate_score(state)[0] == 1


class TestSpellAction:
    def test_no_enemies_does_not_fire(
        self, state_factory: StateFactory
    ) -> None:
        state = state_factory()
        assert FireballAction(0, 9, 20).calculate_score(state)[0] == 0

    def test_fires_on_cluster(
        self, state_factory: StateFactory, unit_factory: UnitFactory
    ) -> None:
        # Spell hits are offset two tiles down from the target tile.
        enemies = [unit_factory(9, 22) for _ in range(3)]
        state = state_factory(enemies=enemies)
        assert FireballAction(0, 9, 20).calculate_score(state)[0] == 1


class TestActionFactory:
    def test_bundled_cards_return_their_dedicated_action(self) -> None:
        assert action_for(Cards.KNIGHT) is KnightAction
        assert action_for(Cards.FIREBALL) is FireballAction
        assert len(BUNDLED_ACTIONS) == 14

    def test_unbundled_cards_fall_back_by_type(
        self, state_factory: StateFactory
    ) -> None:
        hog = action_for(Cards.HOG_RIDER)
        assert issubclass(hog, BridgeAction)
        assert hog.CARD == Cards.HOG_RIDER
        assert (
            hog(0, *LEFT_BRIDGE).calculate_score(state_factory(elixir=10))[0]
            == 1
        )

        tesla = action_for(Cards.TESLA)
        assert issubclass(tesla, DefenseAction)
        assert tesla.CARD == Cards.TESLA

        poison = action_for(Cards.POISON)
        assert issubclass(poison, SpellAction)
        assert poison.CARD == Cards.POISON
        assert poison.RADIUS == 3.5

        for card in (
            Cards.HEAL_SPIRIT,
            Cards.SPIRIT_EMPRESS,
            Cards.MIRROR,
            Cards.CLONE,
            Cards.RAGE,
        ):
            assert issubclass(action_for(card), BridgeAction)

    def test_every_card_in_game_data_resolves_an_action(self) -> None:
        for card in Cards.all():
            cls = action_for(card)
            assert card == cls.CARD

    def test_actions_for_deck_preserves_order(self) -> None:
        deck = ["knight", "hog_rider", "tesla", "poison"]
        actions = actions_for_deck(deck)
        assert [a.CARD.name for a in actions] == deck


class TestOrderIndependentScoring:
    @pytest.mark.parametrize("cls", [BabyDragonAction, MusketeerAction])
    def test_ranged_avoids_too_close_enemy_regardless_of_order(
        self,
        cls: type[BabyDragonAction | MusketeerAction],
        state_factory: StateFactory,
        unit_factory: UnitFactory,
    ) -> None:
        # One enemy at ideal range (hypot(2, 5) ~= 5.39) and one too close.
        ideal = unit_factory(11, 14)
        too_close = unit_factory(9, 11)
        assert cls(0, 9, 9).calculate_score(
            state_factory(enemies=[ideal])
        ) == [1]
        state_a = state_factory(enemies=[ideal, too_close])
        state_b = state_factory(enemies=[too_close, ideal])
        assert cls(0, 9, 9).calculate_score(state_a) == [0]
        assert cls(0, 9, 9).calculate_score(state_b) == [0]

    def test_overhead_keeps_best_score_regardless_of_order(
        self,
        state_factory: StateFactory,
        unit_factory: UnitFactory,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        closer = unit_factory(9, 9)
        farther = unit_factory(9, 10)
        action = BatsAction(0, 9, 9)
        monkeypatch.setattr(action, "tile_y", 9.2)
        score_a = action.calculate_score(
            state_factory(enemies=[closer, farther])
        )
        score_b = action.calculate_score(
            state_factory(enemies=[farther, closer])
        )
        assert score_a == score_b
        assert score_a[0] == 1
        assert score_a[1] == pytest.approx(-0.2)

    def test_archers_keeps_best_score_regardless_of_order(
        self, state_factory: StateFactory, unit_factory: UnitFactory
    ) -> None:
        close = unit_factory(5, 11)
        farther = unit_factory(5, 14)
        score_a = ArchersAction(0, 7, 10).calculate_score(
            state_factory(enemies=[close, farther])
        )
        score_b = ArchersAction(0, 7, 10).calculate_score(
            state_factory(enemies=[farther, close])
        )
        assert score_a == score_b == [1, -1]


def test_scoring_policy_limits_fixed_tile_actions(
    state_factory: StateFactory,
) -> None:
    policy = ScoringPolicy(
        [KnightAction, MinipekkaAction, WitchAction, GoblinBarrelAction]
    )
    state = state_factory(
        elixir=10,
        cards=[
            Cards.ARCHERS,
            Cards.KNIGHT,
            Cards.MINIPEKKA,
            Cards.WITCH,
            Cards.GOBLIN_BARREL,
        ],
        ready=[0, 1, 2, 3],
    )
    # 2 (Defense) + 2 (Bridge) + 2 (King) + 6 (GoblinBarrel) = 12 candidates.
    assert len(policy.get_actions(state)) == 12
