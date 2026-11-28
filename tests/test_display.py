"""The emulator sets the device's screen to the size the bot reads it at,
and puts back what was there when it closes."""

from typing import Never

import pytest

from clashroyalebuildabot.emulator import Emulator, parse_wm_size
from clashroyalebuildabot.utils.error_handling import WikifiedError


class FakeWm:
    """`adb shell wm size [value|reset]` on a fake device."""

    def __init__(
        self,
        size: str | None = None,
        fail_on_set: bool = False,
    ) -> None:
        self.physical = "1080x2400"
        self.override: str | None = size
        self.sets: list[str] = []
        self.fail_on_set = fail_on_set

    def __call__(self, command: list[str]) -> str:
        assert command[:3] == ["shell", "wm", "size"]
        value = command[3:]
        if not value:
            out = f"Physical size: {self.physical}\n"
            if self.override:
                out += f"Override size: {self.override}\n"
            return out
        if self.fail_on_set:
            raise WikifiedError("007", "ADB command failed.")
        self.sets.append(value[0])
        self.override = None if value[0] == "reset" else value[0]
        return ""


def make(wm: FakeWm) -> Emulator:
    emulator = Emulator.__new__(Emulator)
    emulator._display_restore = None
    emulator._run_command = wm
    return emulator


def test_parse_wm_size() -> None:
    assert parse_wm_size("Physical size: 1080x2400\n") == (
        None,
        "1080x2400",
    )
    output = "Physical size: 1080x2400\nOverride size: 720x1280\n"
    assert parse_wm_size(output) == ("720x1280", "1080x2400")
    with pytest.raises(ValueError, match="size"):
        parse_wm_size("error: closed")


def test_sets_the_bots_screen_and_resets_it_after() -> None:
    wm = FakeWm()
    emulator = make(wm)

    emulator._set_display()
    assert wm.override == "720x1280"

    emulator._restore_display()
    assert wm.override is None
    assert wm.sets == ["720x1280", "reset"]


def test_puts_back_the_users_own_override() -> None:
    wm = FakeWm(size="1080x1920")
    emulator = make(wm)
    emulator._set_display()
    emulator._restore_display()
    assert wm.override == "1080x1920"


def test_leaves_a_screen_thats_already_right_alone() -> None:
    # Changing it makes the game reload, so it's only done when needed.
    wm = FakeWm(size="720x1280")
    emulator = make(wm)
    emulator._set_display()
    emulator._restore_display()
    assert wm.sets == []


def test_restoring_twice_does_nothing_the_second_time() -> None:
    wm = FakeWm()
    emulator = make(wm)
    emulator._set_display()
    emulator._restore_display()
    emulator._restore_display()
    assert len(wm.sets) == 2


def test_a_failed_restore_doesnt_raise() -> None:
    wm = FakeWm()
    emulator = make(wm)
    emulator._set_display()
    wm.fail_on_set = True  # e.g. the device has gone
    emulator._restore_display()


def test_a_failed_start_puts_the_display_back(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    wm = FakeWm()
    monkeypatch.setattr(Emulator, "_check_adb", lambda self: None)
    monkeypatch.setattr(Emulator, "_restart_server", lambda self: None)
    monkeypatch.setattr(
        Emulator, "_get_valid_device_serial", lambda self: self.device_serial
    )
    monkeypatch.setattr(Emulator, "_run_command", lambda self, c: wm(c))
    monkeypatch.setattr(Emulator, "_check_android_version", lambda self: None)

    def broken(self: Emulator) -> Never:
        raise RuntimeError("no screen")

    monkeypatch.setattr(Emulator, "_start_screen", broken)
    with pytest.raises(RuntimeError):
        Emulator(device_serial="test-device")
    assert wm.override is None
