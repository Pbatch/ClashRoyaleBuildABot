"""Tell which screen a frame shows.

A battle is recognised by its HUD, read with the models the bot reads it
with anyway: the timer shows a time, read for sure, and the elixir bar is
there (its number, or its pink fill). Both are needed. The timer stays on
screen, frozen, through the end-of-battle animation and onto the results
screen, after the card and elixir bars have gone; and menus have pink of
their own. Deciding from the frame itself means the bot plays as soon as a
battle starts and stops as soon as it ends.

Outside a battle, a lightweight OpenVINO YOLO26n model (ButtonDetector) finds
the UI buttons on screen—Battle, Play Again, OK, close X, Cancel, Continue,
Claim, Reload, Copy to Deck and the bottom nav tabs—wherever they appear.
From those, the screen detector classifies LOBBY, END_OF_GAME,
BYPASS_END_OF_GAME or UNKNOWN, and caches the detected buttons on
``last_buttons`` for the bot and API.
"""

from typing import TYPE_CHECKING

import numpy as np

from clashroyalebuildabot.constants.screenshot import (
    ELIXIR_NUMBER_BOX,
    TIMER_BOX,
)
from clashroyalebuildabot.detectors import (
    button_detector,
    digit_model,
    elixir_reader,
    timer_reader,
)
from clashroyalebuildabot.game import ScreenName
from clashroyalebuildabot.game.screens import ButtonDetection
from clashroyalebuildabot.utils.image import crop

if TYPE_CHECKING:
    from clashroyalebuildabot.game.timer import Timer

# How sure of the time the timer model must be to call it a battle. On
# battle frames it's 0.99 or more; on menus it reads nothing.
BATTLE_TIMER_CONFIDENCE = 0.95


class ScreenDetector:
    def __init__(
        self, button_model_path: str = button_detector.MODEL_PATH
    ) -> None:
        self.timer = digit_model.load(
            timer_reader.MODEL_PATH, timer_reader.CHARS
        )
        self.elixir = digit_model.load(elixir_reader.MODEL_PATH)
        self.buttons = button_detector.ButtonDetector(button_model_path)
        # Cached from the latest in_battle() / run() check so StateReader
        # doesn't run the same CNNs a second time on the same frame.
        self.last_timer: Timer | None = None
        self.last_elixir: int | None = None
        self.last_buttons: list[ButtonDetection] = []

    def in_battle(self, image: np.ndarray) -> bool:
        """The timer shows a time, read for sure, and the elixir bar is
        there."""
        self.last_timer = None
        self.last_elixir = None
        ((text, confidence),) = self.timer.read_scored(
            [crop(image, TIMER_BOX)]
        )
        timer = timer_reader.parse(text)
        if timer is None or confidence < BATTLE_TIMER_CONFIDENCE:
            return False
        (number,) = self.elixir.read([crop(image, ELIXIR_NUMBER_BOX)])
        if number is not None and number <= elixir_reader.MAX_ELIXIR:
            self.last_timer = timer
            self.last_elixir = number
            return True
        if elixir_reader.bar_shows(image):
            self.last_timer = timer
            self.last_elixir = elixir_reader.elixir_from_bar(image)
            return True
        return False

    @staticmethod
    def _screen_from_buttons(
        buttons: list[ButtonDetection],
    ) -> ScreenName | None:
        names = {b.name for b in buttons}
        if "battle" in names:
            return ScreenName.LOBBY
        if "play_again" in names and "ok" in names:
            return ScreenName.END_OF_GAME
        if (
            "ok" in names
            and "cancel" not in names
            and "close_x" not in names
            and any(
                b.name == "ok" and 0.42 <= b.x <= 0.58 and b.y > 0.78
                for b in buttons
            )
        ):
            return ScreenName.BYPASS_END_OF_GAME
        return None

    def detect(
        self, image: np.ndarray
    ) -> tuple[ScreenName, list[ButtonDetection]]:
        """Classify the screen and, outside a battle, return any detected
        UI buttons."""
        self.last_buttons = []
        if self.in_battle(image):
            return ScreenName.IN_GAME, []
        buttons = self.buttons.run(image)
        self.last_buttons = buttons
        screen = self._screen_from_buttons(buttons)
        return screen or ScreenName.UNKNOWN, buttons

    def run(self, image: np.ndarray) -> ScreenName:
        return self.detect(image)[0]
