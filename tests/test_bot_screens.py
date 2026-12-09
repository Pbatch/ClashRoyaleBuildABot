import pytest

import clashroyalebuildabot.bot.bot as bot_module
from clashroyalebuildabot.bot.bot import END_OF_GAME_RETRY_DELAY, Bot
from clashroyalebuildabot.game import ScreenName, Screens
from clashroyalebuildabot.game.screens import ButtonDetection
from clashroyalebuildabot.game.state import State
from tests.conftest import make_state
from tests.test_bot_lifecycle import make_bot as make_test_bot
from tests.test_bot_lifecycle import make_config


class TapRecorder:
    def click(self, x: float, y: float) -> None:
        pass

    def close(self) -> None:
        pass


class Record:
    """What the bot did: cards played, waits, and taps."""

    def __init__(self) -> None:
        self.played = 0
        self.waits: list[str] = []
        self.taps: list[tuple[float, float]] = []


def make_bot(
    monkeypatch: pytest.MonkeyPatch, auto_start: bool = False
) -> tuple[Bot, Record]:
    config = make_config()
    config.bot.auto_start_game = auto_start
    bot = make_test_bot(TapRecorder(), config)
    record = Record()

    def play(state: State) -> None:
        record.played += 1

    def wait(prefix: str, delay: float) -> None:
        record.waits.append(prefix)

    def tap(x: float, y: float) -> None:
        record.taps.append((x, y))

    monkeypatch.setattr(bot, "_handle_game_step", play)
    monkeypatch.setattr(bot, "_log_and_wait", wait)
    monkeypatch.setattr(bot.emulator, "click", tap)
    return bot, record


def show(
    bot: Bot, monkeypatch: pytest.MonkeyPatch, screen: ScreenName
) -> State | None:
    monkeypatch.setattr(
        bot, "compute_state", lambda: make_state(screen=screen)
    )
    return bot.step(None)


def test_plays_cards_in_battle(monkeypatch: pytest.MonkeyPatch) -> None:
    bot, record = make_bot(monkeypatch)
    show(bot, monkeypatch, ScreenName.IN_GAME)
    assert record.played == 1


def test_waits_on_unknown_screens(monkeypatch: pytest.MonkeyPatch) -> None:
    # Searching for an opponent, loading, popups and the like.
    bot, record = make_bot(monkeypatch)
    show(bot, monkeypatch, ScreenName.UNKNOWN)
    assert record.played == 0
    assert record.taps == []
    assert record.waits == ["Waiting on the unknown screen"]


def test_never_plays_cards_in_the_lobby(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    bot, record = make_bot(monkeypatch, auto_start=False)
    show(bot, monkeypatch, ScreenName.LOBBY)
    assert record.played == 0
    assert record.taps == []


def test_starts_a_battle_from_the_lobby_when_asked(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    bot, record = make_bot(monkeypatch, auto_start=True)
    show(bot, monkeypatch, ScreenName.LOBBY)
    assert record.taps == [Screens.get(ScreenName.LOBBY).click_xy]
    assert record.played == 0


def test_taps_ok_once_even_if_the_screen_flickers(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    bot, record = make_bot(monkeypatch)
    for screen in (
        ScreenName.END_OF_GAME,
        ScreenName.UNKNOWN,
        ScreenName.END_OF_GAME,
    ):
        show(bot, monkeypatch, screen)
    assert record.taps == [Screens.get(ScreenName.END_OF_GAME).click_xy]


def test_taps_detected_button_coordinates_when_available(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    bot, record = make_bot(monkeypatch, auto_start=True)
    state = make_state(screen=ScreenName.LOBBY)
    state.buttons = [ButtonDetection("battle", 0.5, 0.75, 0.35, 0.08, 0.95)]
    monkeypatch.setattr(bot, "compute_state", lambda: state)
    bot.step(None)
    assert record.taps == [(360.0, 960.0)]


def test_recovers_from_unknown_screen_when_auto_start_is_on(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    bot, record = make_bot(monkeypatch, auto_start=True)
    state = make_state(screen=ScreenName.UNKNOWN)
    state.buttons = [
        ButtonDetection("battle_tab", 0.5, 0.95, 0.2, 0.09, 0.93),
        ButtonDetection("close_x", 0.9, 0.1, 0.08, 0.05, 0.91),
    ]
    monkeypatch.setattr(bot, "compute_state", lambda: state)
    bot.step(None)
    # close_x has higher recovery priority than battle_tab
    assert record.taps == [(648.0, 128.0)]
    assert record.waits == ["Tapped close_x on the unknown screen"]


def test_end_of_game_waits_then_retries_if_stuck(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    now = 100.0
    monkeypatch.setattr(bot_module.time, "monotonic", lambda: now)
    bot, record = make_bot(monkeypatch)

    show(bot, monkeypatch, ScreenName.END_OF_GAME)
    now += 1.0
    show(bot, monkeypatch, ScreenName.END_OF_GAME)
    assert len(record.taps) == 1
    assert record.waits[-1] == "Waiting on the end_of_game screen"

    now += END_OF_GAME_RETRY_DELAY
    show(bot, monkeypatch, ScreenName.END_OF_GAME)
    assert len(record.taps) == 2
