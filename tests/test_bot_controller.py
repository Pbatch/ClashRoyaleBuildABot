"""Tests for BotController lifecycle, config updates and play requests."""

import threading
import time
from collections.abc import Callable, Iterator, Sequence
from typing import ClassVar, Never

import numpy as np
import pytest
from pydantic import ValidationError

import clashroyalebuildabot.bot.controller as controller_module
from clashroyalebuildabot.actions.generic.action import Action
from clashroyalebuildabot.bot.bot import ObservationCallback
from clashroyalebuildabot.bot.controller import BotController, BotStatus
from clashroyalebuildabot.bot.policy import Policy
from clashroyalebuildabot.bot.visualizer import FrameCallback
from clashroyalebuildabot.config import Config
from tests.conftest import default_config


class FakeBot:
    """Runs until stopped. `gate` holds the bot mid-construction."""

    instances: ClassVar[list["FakeBot"]] = []
    gate: ClassVar[threading.Event | None] = None
    # When set, run() keeps going after stop() until it's released.
    hold: ClassVar[threading.Event | None] = None

    def __init__(
        self,
        actions: Sequence[type[Action]],
        config: Config,
        on_frame: FrameCallback | None = None,
        on_observation: ObservationCallback | None = None,
        policy: Policy | None = None,
    ) -> None:
        if FakeBot.gate is not None:
            FakeBot.gate.wait(timeout=5)
        self.actions = actions
        self.on_frame = on_frame
        self.config = config
        self.stopped = threading.Event()
        self.is_paused = False
        self.finished = False
        FakeBot.instances.append(self)

    def run(self) -> None:
        self.stopped.wait(timeout=5)
        if FakeBot.hold is not None:
            FakeBot.hold.wait(timeout=5)
        self.finished = True

    def stop(self) -> None:
        self.stopped.set()

    def pause(self) -> None:
        self.is_paused = True

    def resume(self) -> None:
        self.is_paused = False


def wait_until(condition: Callable[[], object], timeout: float = 3.0) -> None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if condition():
            return
        time.sleep(0.01)
    raise AssertionError("condition not met in time")


@pytest.fixture
def controller(monkeypatch: pytest.MonkeyPatch) -> Iterator[BotController]:
    FakeBot.instances = []
    FakeBot.gate = None
    FakeBot.hold = None
    monkeypatch.setattr(controller_module, "Bot", FakeBot)
    ctrl = BotController(default_config(), [])
    yield ctrl
    ctrl.close(timeout=5)


def test_start_pause_stop(controller: BotController) -> None:
    statuses = []
    controller.add_status_listener(statuses.append)

    assert controller.start()
    wait_until(lambda: controller._bot is not None)
    assert controller.status == BotStatus.RUNNING

    assert controller.toggle_pause() is True
    assert controller.status == BotStatus.PAUSED
    assert controller.toggle_pause() is False

    FakeBot.hold = threading.Event()
    assert controller.stop()
    FakeBot.hold.set()
    wait_until(lambda: not controller.is_running)
    wait_until(lambda: statuses[-1] == BotStatus.STOPPED)
    assert statuses == [
        BotStatus.RUNNING,
        BotStatus.PAUSED,
        BotStatus.RUNNING,
        BotStatus.STOPPING,
        BotStatus.STOPPED,
    ]
    assert FakeBot.instances[0].finished


def test_second_start_is_refused_until_the_first_bot_finishes(
    controller: BotController,
) -> None:
    FakeBot.hold = threading.Event()
    controller.start()
    wait_until(lambda: controller._bot is not None)
    controller.stop()
    assert controller.status == BotStatus.STOPPING
    assert not controller.start()
    FakeBot.hold.set()

    wait_until(lambda: not controller.is_running)
    assert controller.start()
    wait_until(lambda: len(FakeBot.instances) == 2)


def test_stop_while_bot_is_being_created(controller: BotController) -> None:
    FakeBot.gate = threading.Event()
    controller.start()
    controller.stop()  # nothing to call stop() on yet

    FakeBot.gate.set()
    wait_until(lambda: not controller.is_running)
    assert FakeBot.instances[0].stopped.is_set()


def test_frames_reach_listeners(controller: BotController) -> None:
    frames = []
    controller.add_frame_listener(frames.append)
    controller.start()
    wait_until(lambda: len(FakeBot.instances) == 1)

    frame = np.zeros((4, 4, 3), np.uint8)
    on_frame = FakeBot.instances[0].on_frame
    assert on_frame is not None
    on_frame(frame)
    assert frames == [frame]


def test_crash_is_logged_and_listeners_still_run(
    controller: BotController, monkeypatch: pytest.MonkeyPatch
) -> None:
    def failing_run(self: FakeBot) -> Never:
        raise RuntimeError("boom")

    monkeypatch.setattr(FakeBot, "run", failing_run)
    statuses = []
    controller.add_status_listener(statuses.append)
    controller.start()
    wait_until(lambda: statuses[-1] == BotStatus.STOPPED)
    assert controller.status == BotStatus.STOPPED


def test_close_stops_the_bot(controller: BotController) -> None:
    controller.start()
    wait_until(lambda: len(FakeBot.instances) == 1)
    controller.close()
    assert FakeBot.instances[0].finished


def test_last_status_reported_is_the_current_one(
    controller: BotController,
) -> None:
    """The bot may finish while stop() is still reporting STOPPING. The
    listener must still end up with STOPPED."""
    for _ in range(20):
        statuses = []
        controller._status_listeners = [statuses.append]
        controller.start()
        wait_until(lambda: controller._bot is not None)
        controller.stop()  # FakeBot.run returns at once
        wait_until(lambda: not controller.is_running)
        assert statuses[-1] == BotStatus.STOPPED


def test_config_changes_reach_listeners(controller: BotController) -> None:
    seen = []
    controller.add_config_listener(
        lambda config: seen.append(config.bot.load_deck)
    )
    controller.update_config({"bot": {"load_deck": True}})
    assert controller.config.bot.load_deck is True
    assert seen == [True]


def test_invalid_config_changes_nothing_and_tells_no_one(
    controller: BotController,
) -> None:
    seen = []
    controller.add_config_listener(seen.append)
    before = controller.config.model_dump()
    with pytest.raises(ValidationError):
        controller.update_config(
            {"bot": {"load_deck": True}, "ingame": {"play_action": 0}}
        )
    assert controller.config.model_dump() == before
    assert seen == []


def test_a_running_bot_keeps_the_config_it_started_with(
    controller: BotController,
) -> None:
    controller.update_config({"adb": {"device_serial": "first"}})
    controller.start()
    wait_until(lambda: len(FakeBot.instances) == 1)
    controller.update_config({"adb": {"device_serial": "second"}})

    assert FakeBot.instances[0].config.adb.device_serial == "first"
    assert controller.config.adb.device_serial == "second"


def test_bot_that_starts_paused_reports_paused(
    controller: BotController, monkeypatch: pytest.MonkeyPatch
) -> None:
    class PausedBot(FakeBot):
        def __init__(
            self,
            actions: Sequence[type[Action]],
            config: Config,
            on_frame: FrameCallback | None = None,
            on_observation: ObservationCallback | None = None,
            policy: Policy | None = None,
        ) -> None:
            super().__init__(actions, config, on_frame, on_observation, policy)
            self.pause()

    monkeypatch.setattr(controller_module, "Bot", PausedBot)
    statuses = []
    controller.add_status_listener(statuses.append)
    controller.start()
    wait_until(lambda: controller.status == BotStatus.PAUSED)
    assert statuses[-1] == BotStatus.PAUSED


def test_controller_resolves_deck_from_config_when_actions_omitted(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    FakeBot.instances = []
    monkeypatch.setattr(controller_module, "Bot", FakeBot)
    config = default_config()
    ctrl = BotController(config)

    assert [a.CARD.name for a in ctrl.actions] == config.bot.deck

    custom_deck = [
        "hog_rider",
        "musketeer",
        "ice_spirit",
        "skeletons",
        "cannon",
        "fireball",
        "the_log",
        "ice_golem",
    ]
    ctrl.update_config({"bot": {"deck": custom_deck}})
    assert [a.CARD.name for a in ctrl.actions] == custom_deck

    ctrl.start()
    wait_until(lambda: len(FakeBot.instances) == 1)
    assert [a.CARD.name for a in FakeBot.instances[0].actions] == custom_deck
    ctrl.close()


def test_listeners_can_be_removed(controller: BotController) -> None:
    seen_config: list[bool] = []
    seen_status: list[BotStatus] = []

    def on_config(config: Config) -> None:
        seen_config.append(config.bot.load_deck)

    def on_status(status: BotStatus) -> None:
        seen_status.append(status)

    controller.add_config_listener(on_config)
    controller.add_status_listener(on_status)

    controller.update_config({"bot": {"load_deck": True}})
    controller.remove_config_listener(on_config)
    controller.remove_config_listener(on_config)  # idempotent
    controller.update_config({"bot": {"load_deck": False}})
    assert seen_config == [True]

    controller.remove_status_listener(on_status)
    controller.start()
    wait_until(lambda: controller.status == BotStatus.RUNNING)
    controller.close()
    assert seen_status == []


def test_failing_listener_does_not_break_other_listeners(
    controller: BotController,
) -> None:
    seen_frames: list[np.ndarray] = []
    seen_statuses: list[BotStatus] = []

    def broken(_arg: object) -> Never:
        raise RuntimeError("listener boom")

    controller.add_frame_listener(broken)
    controller.add_frame_listener(seen_frames.append)
    controller.add_status_listener(broken)
    controller.add_status_listener(seen_statuses.append)

    frame = np.zeros((4, 4, 3), np.uint8)
    controller._emit_frame(frame)
    controller._emit_status()

    assert seen_frames == [frame]
    assert seen_statuses == [BotStatus.STOPPED]
