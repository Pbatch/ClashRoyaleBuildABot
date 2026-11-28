import itertools
import threading
import time
from collections.abc import Sequence
from typing import cast

import numpy as np
import pytest

import clashroyalebuildabot.bot.bot as bot_module
from clashroyalebuildabot.actions import (
    ArchersAction,
    BabyDragonAction,
    CannonAction,
    GoblinBarrelAction,
    KnightAction,
    MinipekkaAction,
    MusketeerAction,
    WitchAction,
)
from clashroyalebuildabot.bot.bot import Bot, Device, FrameViewer, StateSource
from clashroyalebuildabot.config import Config
from clashroyalebuildabot.game.cards import Card
from clashroyalebuildabot.game.state import State
from clashroyalebuildabot.utils.error_handling import WikifiedError
from tests.conftest import default_config

ACTIONS = [
    ArchersAction,
    BabyDragonAction,
    CannonAction,
    GoblinBarrelAction,
    KnightAction,
    MinipekkaAction,
    MusketeerAction,
    WitchAction,
]


class FakeEmulator:
    def __init__(self, *, fail_load_deck: bool = False) -> None:
        self.closed = False
        self.fail_load_deck = fail_load_deck
        self.loaded_decks: list[list[Card]] = []

    def take_screenshot(self) -> None:
        time.sleep(0.01)
        return

    def load_deck(self, cards: Sequence[Card]) -> None:
        if self.fail_load_deck:
            raise RuntimeError("deck link failed")
        self.loaded_decks.append(list(cards))

    def close(self) -> None:
        self.closed = True


class FakeStateReader:
    def __init__(self) -> None:
        self.plays: list[tuple[Card, int, int, float]] = []

    def run(self, image: np.ndarray) -> None:
        return None

    def record_play(
        self, card: Card, tile_x: int, tile_y: int, now: float
    ) -> None:
        self.plays.append((card, tile_x, tile_y, now))

    def close(self) -> None:
        pass


class FakeVisualizer:
    def run(self, image: np.ndarray, state: State) -> None:
        pass


def make_config(load_deck: bool = False) -> Config:
    config = default_config()
    config.bot.auto_start_game = False
    config.bot.load_deck = load_deck
    config.adb.device_serial = "test-device"
    config.ingame.play_action = 1
    return config


def make_bot(
    device: object,
    config: Config | None = None,
    state_reader: StateSource | None = None,
    visualizer: FrameViewer | None = None,
) -> Bot:
    """A bot on ``device``, with a fake state reader and visualizer unless
    others are given. device is a fake with only what the test needs."""
    return bot_module.Bot(
        ACTIONS,
        config or make_config(),
        device=cast("Device", device),
        state_reader=state_reader or FakeStateReader(),
        visualizer=visualizer or FakeVisualizer(),
    )


def run_in_thread(bot: Bot) -> threading.Thread:
    thread = threading.Thread(target=bot.run, daemon=True)
    thread.start()
    return thread


def test_stop_ends_run_and_closes_emulator() -> None:
    emulator = FakeEmulator()
    bot = make_bot(emulator)
    thread = run_in_thread(bot)

    bot.stop()
    thread.join(timeout=2)

    assert not thread.is_alive()
    assert emulator.closed


def test_stop_interrupts_a_long_wait() -> None:
    bot = make_bot(FakeEmulator())
    thread = threading.Thread(
        target=bot._log_and_wait, args=("Waiting", 30), daemon=True
    )
    thread.start()

    bot.stop()
    thread.join(timeout=2)

    assert not thread.is_alive()


def test_paused_bot_does_not_step(monkeypatch: pytest.MonkeyPatch) -> None:
    bot = make_bot(FakeEmulator())
    steps = []
    monkeypatch.setattr(bot, "step", lambda state: steps.append(state))

    bot.pause()
    thread = run_in_thread(bot)
    time.sleep(0.3)
    assert steps == []

    bot.resume()
    time.sleep(0.1)
    bot.stop()
    thread.join(timeout=2)
    assert steps


def test_toggle_pause() -> None:
    bot = make_bot(FakeEmulator())
    assert not bot.is_paused
    bot.toggle_pause()
    assert bot.is_paused
    bot.toggle_pause()
    assert not bot.is_paused


def test_failed_setup_closes_emulator() -> None:
    emulator = FakeEmulator(fail_load_deck=True)
    with pytest.raises(RuntimeError, match="deck link failed"):
        make_bot(emulator, make_config(load_deck=True))

    assert emulator.closed


def test_load_deck_pauses_bot_until_resumed() -> None:
    emulator = FakeEmulator()
    bot = make_bot(emulator, make_config(load_deck=True))

    assert emulator.loaded_decks == [[action.CARD for action in ACTIONS]]
    assert bot.is_paused
    bot.resume()
    assert not bot.is_paused


def test_wrong_deck_size_fails_before_creating_the_emulator(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # The bot's own StateReader owns the deck-size check, and must fail before
    # the bot makes its own emulator.
    created = []
    monkeypatch.setattr(
        bot_module, "Emulator", lambda **kwargs: created.append(kwargs)
    )

    with pytest.raises(WikifiedError, match="E005"):
        bot_module.Bot(ACTIONS[:7], make_config(), visualizer=FakeVisualizer())

    assert created == []


def _step_times(
    bot: Bot,
    monkeypatch: pytest.MonkeyPatch,
    seconds: float,
    slow_step: int | None = None,
) -> list[float]:
    """When each step starts, over seconds of simulated time. slow_step: the
    index of one step that takes 0.35 s."""
    clock = [0.0]
    times: list[float] = []

    def wait(timeout: float | None = None) -> bool:
        if timeout is not None and timeout > 0:
            clock[0] += timeout
        if clock[0] >= seconds:
            bot.stop()
            return True
        return bot._stop_event.is_set()

    def step(state: State) -> None:
        times.append(clock[0])
        if len(times) - 1 == slow_step:
            clock[0] += 0.35

    monkeypatch.setattr(bot_module.time, "monotonic", lambda: clock[0])
    monkeypatch.setattr(bot._stop_event, "wait", wait)
    monkeypatch.setattr(bot, "step", step)
    bot.run()
    return times


def test_steps_are_capped_at_max_fps(monkeypatch: pytest.MonkeyPatch) -> None:
    times = _step_times(make_bot(FakeEmulator()), monkeypatch, 1.0)
    # Frames are always ready, so only the cap holds the bot back.
    assert len(times) <= bot_module.MAX_FPS + 1
    gaps = [b - a for a, b in itertools.pairwise(times)]
    assert min(gaps) >= bot_module.STEP_PERIOD * 0.9


def test_a_slow_step_isnt_followed_by_catch_up_steps(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    times = _step_times(
        make_bot(FakeEmulator()), monkeypatch, 1.0, slow_step=1
    )
    gaps = [b - a for a, b in itertools.pairwise(times)]
    # Every step after the slow one still waits a whole tick.
    assert min(gaps[2:]) >= bot_module.STEP_PERIOD * 0.9
