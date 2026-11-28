"""The bot only pauses after playing a card. Taps are tested in
test_input_shell.py."""

from collections.abc import Iterable, Sequence
from typing import cast

import pytest

import clashroyalebuildabot.bot.bot as bot_module
import clashroyalebuildabot.bot.policy as policy_module
from clashroyalebuildabot.bot.bot import Bot
from clashroyalebuildabot.game.cards import Card, Cards
from clashroyalebuildabot.game.state import State
from tests.conftest import make_state
from tests.test_bot_lifecycle import ACTIONS, make_bot


class TapEmulator:
    def __init__(self) -> None:
        self.sequences: list[list[tuple[float, float]]] = []

    def tap_sequence(self, points: Sequence[tuple[float, float]]) -> None:
        self.sequences.append(list(points))

    def close(self) -> None:
        pass


def taps(bot: Bot) -> list[list[tuple[float, float]]]:
    """The tap sequences the bot sent its TapEmulator."""
    return cast("TapEmulator", bot.emulator).sequences


@pytest.fixture
def bot_and_waits(monkeypatch: pytest.MonkeyPatch) -> tuple[Bot, list[float]]:
    bot = make_bot(TapEmulator())
    waits: list[float] = []
    monkeypatch.setattr(
        bot, "_log_and_wait", lambda prefix, delay: waits.append(delay)
    )
    return bot, waits


def test_no_wait_without_affordable_cards(
    bot_and_waits: tuple[Bot, list[float]],
) -> None:
    bot, waits = bot_and_waits
    bot._handle_game_step(make_state(elixir=0))
    assert waits == []
    assert taps(bot) == []


def test_no_wait_without_a_good_action(
    bot_and_waits: tuple[Bot, list[float]], monkeypatch: pytest.MonkeyPatch
) -> None:
    bot, waits = bot_and_waits
    monkeypatch.setattr(policy_module.random, "shuffle", lambda actions: None)
    for action in ACTIONS:
        monkeypatch.setattr(action, "calculate_score", lambda self, s: [0])
    state = make_state(elixir=10, cards=[Cards.KNIGHT] * 5, ready=[0, 1, 2, 3])
    bot._handle_game_step(state)
    assert waits == []


# The next card, then the hand. Hand position 0 holds the knight.
HAND = [
    Cards.ARCHERS,
    Cards.KNIGHT,
    Cards.CANNON,
    Cards.WITCH,
    Cards.MUSKETEER,
]


@pytest.fixture
def playing(
    bot_and_waits: tuple[Bot, list[float]], monkeypatch: pytest.MonkeyPatch
) -> tuple[Bot, list[float], list[float]]:
    """Every action scores well, the bot can only play hand position 0,
    and the clock is under the test's control."""
    bot, waits = bot_and_waits
    for action in ACTIONS:
        monkeypatch.setattr(action, "calculate_score", lambda self, s: [1])
    clock = [100.0]
    monkeypatch.setattr(bot_module.time, "monotonic", lambda: clock[0])
    return bot, waits, clock


def battle_frame(cards: Iterable[Card] = HAND, elixir: int = 10) -> State:
    return make_state(elixir=elixir, cards=list(cards), ready=[0])


def test_plays_a_card_without_sleeping(
    playing: tuple[Bot, list[float], list[float]],
) -> None:
    bot, waits, _ = playing
    bot._handle_game_step(battle_frame())
    assert waits == []
    # The card, then the tile, in one go.
    assert len(taps(bot)) == 1
    assert len(taps(bot)[0]) == 2
    assert bot.pending_play is not None
    assert bot.pending_play.card == Cards.KNIGHT


def test_does_not_play_again_until_the_card_shows_played(
    playing: tuple[Bot, list[float], list[float]],
) -> None:
    bot, _, clock = playing
    bot._handle_game_step(battle_frame())
    clock[0] += 0.5
    # The frame still shows the knight in hand and the elixir unspent.
    bot._handle_game_step(battle_frame())
    assert len(taps(bot)) == 1


def test_plays_again_once_the_card_leaves_the_hand(
    playing: tuple[Bot, list[float], list[float]],
) -> None:
    bot, _, clock = playing
    bot._handle_game_step(battle_frame())
    clock[0] += 0.2
    # The next card, archers, has taken the knight's place.
    bot._handle_game_step(
        battle_frame(cards=[Cards.WITCH, *HAND[0:1], *HAND[2:]])
    )
    assert len(taps(bot)) == 2
    assert bot.pending_play is not None
    assert bot.pending_play.card == Cards.ARCHERS


def test_plays_again_once_elixir_drops(
    playing: tuple[Bot, list[float], list[float]],
) -> None:
    bot, _, clock = playing
    bot._handle_game_step(battle_frame(elixir=10))
    clock[0] += 0.2
    bot._handle_game_step(battle_frame(elixir=7))
    assert len(taps(bot)) == 2


def test_stops_waiting_after_the_delay(
    playing: tuple[Bot, list[float], list[float]],
) -> None:
    # E.g. the tap missed, so the card never leaves the hand.
    bot, _, clock = playing
    bot._handle_game_step(battle_frame())
    clock[0] += bot.play_action_delay
    bot._handle_game_step(battle_frame())
    assert len(taps(bot)) == 2
