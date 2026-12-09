"""Unit tests for the YOLO26n ButtonDetector decoding and screen mapping."""

import numpy as np

from clashroyalebuildabot.api.schemas import StateOut
from clashroyalebuildabot.bot.bot import Observation
from clashroyalebuildabot.detectors.button_detector import (
    BUTTON_CLASSES,
    decode,
)
from clashroyalebuildabot.detectors.screen_detector import ScreenDetector
from clashroyalebuildabot.game import ScreenName
from clashroyalebuildabot.game.screens import ButtonDetection
from tests.conftest import make_state


def _yolo_output(
    detections: list[tuple[str, float, float, float, float, float]],
    input_size: tuple[int, int] = (384, 224),
) -> np.ndarray:
    """Build a synthetic (4 + nc, N) YOLO output array."""
    h, w = input_size
    n = max(1, len(detections))
    raw = np.zeros((4 + len(BUTTON_CLASSES), n), dtype=np.float32)
    for i, (name, cx, cy, bw, bh, conf) in enumerate(detections):
        raw[0, i] = cx * w
        raw[1, i] = cy * h
        raw[2, i] = bw * w
        raw[3, i] = bh * h
        raw[4 + BUTTON_CLASSES.index(name), i] = conf
    return raw


def test_decode_filters_sorts_and_deduplicates() -> None:
    raw = _yolo_output(
        [
            ("ok", 0.65, 0.92, 0.25, 0.06, 0.85),
            # Overlapping duplicate of ok with lower confidence
            ("ok", 0.655, 0.92, 0.25, 0.06, 0.60),
            # Below threshold
            ("close_x", 0.90, 0.10, 0.08, 0.05, 0.20),
            ("battle", 0.50, 0.79, 0.35, 0.09, 0.95),
        ]
    )
    dets = decode(raw, (384, 224), threshold=0.5)
    assert [d.name for d in dets] == ["battle", "ok"]
    assert abs(dets[0].x - 0.50) < 1e-4
    assert abs(dets[0].y - 0.79) < 1e-4
    assert abs(dets[1].conf - 0.85) < 1e-4


def test_screen_from_buttons_distinguishes_results_from_modals() -> None:
    def btn(name: str, y: float = 0.8) -> ButtonDetection:
        return ButtonDetection(name, 0.5, y, 0.25, 0.07, 0.9)

    assert ScreenDetector._screen_from_buttons([btn("battle")]) == (
        ScreenName.LOBBY
    )
    assert (
        ScreenDetector._screen_from_buttons(
            [btn("play_again", 0.92), btn("ok", 0.92)]
        )
        == ScreenName.END_OF_GAME
    )
    assert (
        ScreenDetector._screen_from_buttons([btn("ok", 0.92)])
        == ScreenName.BYPASS_END_OF_GAME
    )
    # Modal OK + Cancel (like "Exit Clash Royale?") is NOT bypass end-of-game.
    assert (
        ScreenDetector._screen_from_buttons(
            [btn("ok", 0.64), btn("cancel", 0.64), btn("close_x", 0.36)]
        )
        is None
    )
    # Modal OK in the middle of the screen is NOT bypass end-of-game.
    assert ScreenDetector._screen_from_buttons([btn("ok", 0.55)]) is None


def test_state_out_exposes_detected_buttons() -> None:
    button = ButtonDetection("close_x", 0.88, 0.36, 0.08, 0.05, 0.94)
    state = make_state(screen=ScreenName.UNKNOWN)
    state.buttons = [button]
    obs = Observation(
        frame=1, time=1.0, monotonic=1.0, state=state, pending=None
    )
    out = StateOut.of(obs)
    assert out.screen == "unknown"
    assert out.battle is None
    assert len(out.buttons) == 1
    assert out.buttons[0].name == "close_x"
    assert out.buttons[0].x == 0.88
    assert out.buttons[0].y == 0.36
