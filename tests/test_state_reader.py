import time
from collections.abc import Sequence
from typing import Protocol, cast

import numpy as np
import pytest
from loguru import logger

import clashroyalebuildabot.detectors.state_reader as state_reader_module
from clashroyalebuildabot.game import ScreenName, State
from clashroyalebuildabot.game.cards import Card, Cards
from clashroyalebuildabot.game.timer import Timer
from clashroyalebuildabot.game.towers import Tower, Towers

DECK = [
    Cards.ARCHERS,
    Cards.BABY_DRAGON,
    Cards.CANNON,
    Cards.GOBLIN_BARREL,
    Cards.KNIGHT,
    Cards.MINIPEKKA,
    Cards.MUSKETEER,
    Cards.WITCH,
]


class FakePart:
    def __init__(
        self, *args: object, result: object = None, **kwargs: object
    ) -> None:
        self.result = result
        self.calls = 0
        self.error: Exception | None = None

    def run(self, image: np.ndarray | None, *args: object) -> object:
        self.calls += 1
        if self.error is not None:
            raise self.error
        return self.result

    def close(self) -> None:
        pass


READ_TOWERS = Towers(left_enemy_princess=Tower(hp=1918, level=8))


class FakeTowerHPReader(FakePart):
    def __init__(self, *args: object, **kwargs: object) -> None:
        super().__init__(result=READ_TOWERS)
        self.resets = 0

    def latest(self) -> Towers:
        return Towers()

    def reset(self) -> None:
        self.resets += 1


READ_TIMER = Timer(time_left=117)


class FakeTimerReader(FakePart):
    def __init__(self, *args: object, **kwargs: object) -> None:
        super().__init__(result=READ_TIMER)
        self.resets = 0
        self.recorded: list[Timer] = []

    def record(self, timer: Timer) -> Timer:
        self.recorded.append(timer)
        return timer

    def latest(self) -> Timer:
        return Timer()

    def reset(self) -> None:
        self.resets += 1


class FakeCardDetector(FakePart):
    def __init__(self, cards: Sequence[Card]) -> None:
        super().__init__(result=(list(cards[:5]), [0, 1]))
        self.resets = 0

    def reset(self) -> None:
        self.resets += 1


class FakedReader(Protocol):
    """A StateReader as these tests make it: on the fakes above, so it reads
    no image."""

    cards: Sequence[Card]
    card_detector: FakeCardDetector
    unit_detector: FakePart
    elixir_reader: FakePart
    screen_detector: FakePart
    tower_hp_reader: FakeTowerHPReader
    timer_reader: FakeTimerReader

    def run(self, image: None) -> State | None: ...


@pytest.fixture
def reader(monkeypatch: pytest.MonkeyPatch) -> FakedReader:
    monkeypatch.setattr(state_reader_module, "CardDetector", FakeCardDetector)
    monkeypatch.setattr(
        state_reader_module,
        "UnitDetector",
        lambda cards: FakePart(result=([], [])),
    )
    monkeypatch.setattr(
        state_reader_module,
        "ElixirReader",
        lambda: FakePart(result=7),
    )
    monkeypatch.setattr(
        state_reader_module,
        "ScreenDetector",
        lambda: FakePart(result=ScreenName.LOBBY),
    )
    monkeypatch.setattr(
        state_reader_module, "TowerHPReader", FakeTowerHPReader
    )
    monkeypatch.setattr(state_reader_module, "TimerReader", FakeTimerReader)
    return cast("FakedReader", state_reader_module.StateReader(DECK))


def read(reader: FakedReader) -> State:
    """The state read from a frame, which there must be."""
    state = reader.run(image=None)
    assert state is not None
    return state


def in_battle(reader: FakedReader) -> None:
    """The frame shows a battle."""
    reader.screen_detector.result = ScreenName.IN_GAME


def test_returns_state_in_game(reader: FakedReader) -> None:
    in_battle(reader)
    state = read(reader)
    assert state.screen == ScreenName.IN_GAME
    assert state.cards == DECK[:5]
    assert state.ready == [0, 1]


def battle_detectors(reader: FakedReader) -> tuple[FakePart, ...]:
    return (
        reader.card_detector,
        reader.unit_detector,
        reader.elixir_reader,
    )


def test_skips_battle_detectors_outside_a_battle(reader: FakedReader) -> None:
    state = read(reader)  # lobby
    assert state.screen == ScreenName.LOBBY
    assert [d.calls for d in battle_detectors(reader)] == [0, 0, 0]
    assert (state.allies, state.enemies) == ([], [])
    assert (state.cards, state.ready) == ([], [])
    assert state.elixir == 0


def test_unknown_screen_keeps_the_readings(reader: FakedReader) -> None:
    # No elixir bar and no known screen: a screen the bot waits through, or
    # the elixir bar hidden for a moment mid-battle.
    reader.screen_detector.result = ScreenName.UNKNOWN
    state = read(reader)
    assert state.screen == ScreenName.UNKNOWN
    assert state.ready == []
    assert [d.calls for d in battle_detectors(reader)] == [0, 0, 0]
    assert reader.tower_hp_reader.calls == 0
    assert reader.timer_reader.calls == 0
    # A flicker mid-battle mustn't lose the tower and timer readings, or
    # the remembered hand.
    assert reader.tower_hp_reader.resets == 0
    assert reader.timer_reader.resets == 0
    assert reader.card_detector.resets == 0


@pytest.mark.parametrize(
    "screen",
    [
        ScreenName.LOBBY,
        ScreenName.END_OF_GAME,
        ScreenName.BYPASS_END_OF_GAME,
    ],
)
def test_readings_reset_on_screens_between_battles(
    reader: FakedReader, screen: ScreenName
) -> None:
    reader.screen_detector.result = screen
    assert read(reader).screen == screen
    assert reader.tower_hp_reader.resets == 1
    assert reader.timer_reader.resets == 1
    assert reader.card_detector.resets == 1


def test_forgets_the_hand_between_battles(reader: FakedReader) -> None:
    reader.run(image=None)  # lobby
    assert reader.card_detector.resets == 1


def test_reads_tower_hp_in_game(reader: FakedReader) -> None:
    in_battle(reader)
    state = read(reader)
    assert state.towers.left_enemy_princess.hp == 1918
    assert state.towers.left_enemy_princess.level == 8
    assert state.elixir == 7
    assert reader.tower_hp_reader.calls == 1


def test_reads_timer_in_game(reader: FakedReader) -> None:
    in_battle(reader)
    state = read(reader)
    assert state.timer.time_left == 117
    assert state.timer.overtime is False
    assert reader.timer_reader.calls == 1


def test_resets_timer_between_battles(reader: FakedReader) -> None:
    state = read(reader)  # lobby
    assert reader.timer_reader.calls == 0
    assert reader.timer_reader.resets == 1
    assert state.timer.time_left == float("inf")


def test_resets_tower_hp_between_battles(reader: FakedReader) -> None:
    state = read(reader)  # lobby
    assert reader.tower_hp_reader.calls == 0
    assert reader.tower_hp_reader.resets == 1
    assert state.towers.left_enemy_princess.hp == float("inf")
    assert state.towers.left_enemy_princess.level == 0


def test_failure_returns_none_after_one_attempt(reader: FakedReader) -> None:
    in_battle(reader)
    reader.unit_detector.error = RuntimeError("model failed")
    messages = []
    sink = logger.add(lambda m: messages.append(m.record["message"]))
    try:
        start = time.monotonic()
        assert reader.run(image=None) is None
        elapsed = time.monotonic() - start
    finally:
        logger.remove(sink)

    assert reader.unit_detector.calls == 1  # no retries
    assert elapsed < 0.5  # no sleeping between attempts
    assert any("Detection failed" in m for m in messages)


def test_keeps_the_given_cards_without_copying(reader: FakedReader) -> None:
    assert reader.cards is DECK


def test_rejects_wrong_deck_size(monkeypatch: pytest.MonkeyPatch) -> None:
    with pytest.raises(
        state_reader_module.WikifiedError, match="must have 8 cards, but 7"
    ):
        state_reader_module.StateReader(DECK[:7])


def test_reuses_cached_timer_and_elixir_from_screen_detector(
    reader: FakedReader, monkeypatch: pytest.MonkeyPatch
) -> None:
    in_battle(reader)
    cached_timer = Timer(time_left=95, overtime=True)
    monkeypatch.setattr(
        reader.screen_detector, "last_timer", cached_timer, raising=False
    )
    monkeypatch.setattr(
        reader.screen_detector, "last_elixir", 4, raising=False
    )

    state = read(reader)
    assert state.timer == cached_timer
    assert state.elixir == 4
    assert reader.timer_reader.calls == 0
    assert reader.timer_reader.recorded == [cached_timer]
    assert reader.elixir_reader.calls == 0
