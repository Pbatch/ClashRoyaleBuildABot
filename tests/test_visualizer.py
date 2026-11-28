import os
from pathlib import Path
from typing import Never

import numpy as np
import pytest

from clashroyalebuildabot.bot.visualizer import Visualizer
from tests.conftest import StateFactory


@pytest.fixture
def dirs(tmp_path: Path) -> tuple[Path, Path]:
    labels = tmp_path / "labels"
    screenshots = tmp_path / "screenshots"
    return labels, screenshots


def make_visualizer(
    dirs: tuple[Path, Path], save_labels: bool = True, save_images: bool = True
) -> Visualizer:
    labels, screenshots = dirs
    return Visualizer(
        save_labels=save_labels,
        save_images=save_images,
        show_images=False,
        labels_dir=str(labels),
        screenshots_dir=str(screenshots),
    )


def saved(directory: Path) -> list[str]:
    return sorted(os.listdir(directory))


def test_creates_dirs_and_starts_at_one(dirs: tuple[Path, Path]) -> None:
    visualizer = make_visualizer(dirs)
    assert dirs[0].is_dir()
    assert dirs[1].is_dir()
    assert visualizer._next_index == 1


def test_continues_after_highest_existing_number(
    dirs: tuple[Path, Path],
) -> None:
    labels, screenshots = dirs
    labels.mkdir()
    screenshots.mkdir()
    # 3.png was deleted: counting files would reuse 3 and overwrite 4.txt.
    for name in ["1.txt", "2.txt", "4.txt"]:
        (labels / name).touch()
    (screenshots / "2.png").touch()
    (screenshots / "notes.md").touch()  # non-numbered files are ignored

    assert make_visualizer(dirs)._next_index == 5


def test_does_not_scan_dirs_per_frame(
    dirs: tuple[Path, Path],
    state_factory: StateFactory,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    visualizer = make_visualizer(dirs)

    def fail(*args: object) -> Never:
        raise AssertionError("os.listdir called during run()")

    monkeypatch.setattr(os, "listdir", fail)
    image = np.zeros((652, 368, 3), np.uint8)
    for _ in range(3):
        visualizer.run(image.copy(), state_factory())


def test_label_and_screenshot_share_a_number(
    dirs: tuple[Path, Path], state_factory: StateFactory
) -> None:
    visualizer = make_visualizer(dirs)
    image = np.zeros((652, 368, 3), np.uint8)
    for _ in range(2):
        visualizer.run(image.copy(), state_factory())

    assert saved(dirs[0]) == ["1.txt", "2.txt"]
    assert saved(dirs[1]) == ["1.png", "2.png"]


def test_counter_does_not_advance_when_not_saving(
    dirs: tuple[Path, Path], state_factory: StateFactory
) -> None:
    visualizer = make_visualizer(dirs, save_labels=False, save_images=False)
    visualizer.run(np.zeros((652, 368, 3), np.uint8), state_factory())
    assert visualizer._next_index == 1


def test_labels_every_number_at_its_box(state_factory: StateFactory) -> None:
    from dataclasses import replace

    from clashroyalebuildabot.constants.screenshot import (
        ELIXIR_BOX,
        KING_TOWER_BOXES,
        PRINCESS_TOWER_BOXES,
        TIMER_BOX,
    )
    from clashroyalebuildabot.game.timer import Timer
    from clashroyalebuildabot.game.towers import Tower, Towers

    state = replace(
        state_factory(elixir=7),
        towers=Towers(left_enemy_princess=Tower(hp=1918, level=8)),
        timer=Timer(time_left=42, overtime=True),
    )
    labels = dict(Visualizer._number_labels(state))
    assert labels[ELIXIR_BOX] == "7"
    assert labels[PRINCESS_TOWER_BOXES["left_enemy_princess"]] == "1918"
    assert labels[KING_TOWER_BOXES["ally_king"]] == "inf"
    assert labels[TIMER_BOX] == "42s OT"
    assert len(labels) == 8  # elixir, six towers and the timer
