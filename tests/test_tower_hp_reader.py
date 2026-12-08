import math
import os
from collections.abc import Iterable

import numpy as np

from clashroyalebuildabot.detectors.tower_hp_reader import (
    CONFIRM_SECONDS,
    RECOVER_SECONDS,
    RUBBLE_SECONDS,
    TOWER_BOXES,
    HPFilter,
    TowerHPReader,
)
from clashroyalebuildabot.game import game_data
from clashroyalebuildabot.game.towers import (
    UNKNOWN_HP,
    UNKNOWN_LEVEL,
    Towers,
)
from clashroyalebuildabot.utils.image import load

DATA = os.path.join(os.path.dirname(__file__), "data", "numbers")
# Real crops of each tower from one battle frame, and what they show.
BATTLE = {
    "left_enemy_princess": 2030,
    "right_enemy_princess": 1145,
    "left_ally_princess": 0,  # rubble
    "right_ally_princess": 1459,
    "enemy_king": UNKNOWN_HP,  # untouched: only its badge
    "ally_king": 3803,
}


def frame(**crops: str) -> np.ndarray:
    """A black frame, with real crops pasted into towers' boxes. Each
    keyword names a tower, its value the crop to paste there."""
    image = np.zeros((652, 368, 3), np.uint8)
    for tower, name in crops.items():
        left, top, _, _ = TOWER_BOXES[tower]
        crop = load(os.path.join(DATA, f"{name}.png"))
        h, w = crop.shape[:2]
        image[top : top + h, left : left + w] = crop
    return image


def battle_frame(**overrides: str) -> np.ndarray:
    crops = {name: f"tower_{name}" for name in TOWER_BOXES}
    return frame(**{**crops, **overrides})


class Clock:
    """A clock the test moves on by hand."""

    def __init__(self) -> None:
        self.now = 0.0

    def __call__(self) -> float:
        return self.now


def reader_and_clock() -> tuple[TowerHPReader, Clock]:
    clock = Clock()
    return TowerHPReader(clock=clock), clock


def hps(towers: Towers) -> dict[str, float]:
    return {name: tower.hp for name, tower in towers.items()}


def test_reads_every_towers_hp() -> None:
    reader, clock = reader_and_clock()
    reader.run(battle_frame())
    clock.now = RUBBLE_SECONDS  # long enough for the rubble to count
    assert hps(reader.run(battle_frame())) == BATTLE


def test_levels_stay_unknown_without_full_princess_towers() -> None:
    # This frame's princess towers are all hit already. The enemy's left
    # one shows 2030, a level 6 tower's full HP, but its right one doesn't.
    reader, _ = reader_and_clock()
    towers = reader.run(battle_frame())
    assert all(t.level == UNKNOWN_LEVEL for _, t in towers.items())
    assert towers.enemy_king.hp == UNKNOWN_HP


def full_at_start(reader: TowerHPReader) -> Towers:
    """Show both enemy princess towers at 2030 (level 6's full HP) first,
    then the battle frame: each twice, as a reading is only taken once the
    next backs it up."""
    image = battle_frame(right_enemy_princess="tower_left_enemy_princess")
    reader.run(image)
    reader.run(image)
    reader.run(battle_frame())  # backs up the right one's drop
    return reader.run(battle_frame())


def test_full_princess_towers_give_their_sides_level() -> None:
    reader, _ = reader_and_clock()
    towers = full_at_start(reader)
    for name in ("left_enemy_princess", "right_enemy_princess", "enemy_king"):
        assert getattr(towers, name).level == 6
    # The untouched king tower is at full HP for that level.
    assert towers.enemy_king.hp == game_data.king_hitpoints(6)
    # Hit since, the right one keeps its level.
    assert towers.right_enemy_princess.hp == 1145
    # The other side's towers didn't show a level's full HP.
    assert towers.ally_king.level == UNKNOWN_LEVEL
    assert towers.ally_king.hp == 3803


def test_level_comes_only_from_first_readings() -> None:
    reader, _ = reader_and_clock()
    reader.run(battle_frame())  # 2030 and 1145 first
    reader.run(battle_frame())
    image = battle_frame(right_enemy_princess="tower_left_enemy_princess")
    assert reader.run(image).enemy_king.level == UNKNOWN_LEVEL


def test_reset_forgets_levels() -> None:
    reader, _ = reader_and_clock()
    full_at_start(reader)
    reader.reset()
    assert reader.run(battle_frame()).enemy_king.level == UNKNOWN_LEVEL


def test_unknown_until_first_reading() -> None:
    reader, _ = reader_and_clock()
    assert all(math.isinf(hp) for hp in hps(reader.latest()).values())


def test_rubble_counts_only_after_a_while() -> None:
    # A missing bar might be a pop-up passing over; rubble stays missing.
    reader, clock = reader_and_clock()
    for t in np.arange(0, RUBBLE_SECONDS, 0.1):
        clock.now = t
        towers = reader.run(battle_frame())
        assert towers.left_ally_princess.hp == UNKNOWN_HP
    clock.now = RUBBLE_SECONDS
    assert reader.run(battle_frame()).left_ally_princess.hp == 0


def test_many_frames_dont_make_rubble_sooner() -> None:
    # However fast frames come, rubble takes RUBBLE_SECONDS.
    reader, clock = reader_and_clock()
    clock.now = 10.0
    for _ in range(100):
        towers = reader.run(battle_frame())
    assert towers.left_ally_princess.hp == UNKNOWN_HP


def test_a_bar_seen_again_restarts_the_wait() -> None:
    reader, clock = reader_and_clock()
    reader.run(battle_frame())  # rubble from t = 0
    clock.now = RUBBLE_SECONDS - 0.1
    # Its number shows again, for a moment.
    reader.run(battle_frame(left_ally_princess="tower_right_ally_princess"))
    reader.run(battle_frame(left_ally_princess="tower_right_ally_princess"))
    clock.now = RUBBLE_SECONDS
    reader.run(battle_frame())  # gone again, but only just
    assert reader.latest().left_ally_princess.hp == 1459
    clock.now = 2 * RUBBLE_SECONDS
    assert reader.run(battle_frame()).left_ally_princess.hp == 0


def test_destroyed_tower_stays_destroyed() -> None:
    reader, clock = reader_and_clock()
    reader.run(battle_frame())
    clock.now = RUBBLE_SECONDS
    reader.run(battle_frame())
    # A number seen over its rubble later (a spell, a damage number) doesn't
    # bring it back.
    image = battle_frame(left_ally_princess="tower_right_ally_princess")
    assert reader.run(image).left_ally_princess.hp == 0


def test_covered_number_keeps_the_previous_reading() -> None:
    # "Not enough elixir" covers the number, but the bar's still there.
    reader, clock = reader_and_clock()
    reader.run(battle_frame())
    reader.run(battle_frame())
    image = battle_frame(right_ally_princess="tower_covered_bar")
    for t in range(1, 5):
        clock.now = float(t)
        towers = reader.run(image)
    assert towers.right_ally_princess.hp == 1459


def test_untouched_king_tower_never_reads_as_destroyed() -> None:
    reader, clock = reader_and_clock()
    for t in range(5):
        clock.now = float(t)
        towers = reader.run(frame())
    assert towers.enemy_king.hp == UNKNOWN_HP
    assert towers.ally_king.hp == UNKNOWN_HP


def test_king_tower_keeps_its_last_reading() -> None:
    reader, _ = reader_and_clock()
    reader.run(battle_frame())
    reader.run(battle_frame())
    assert reader.run(frame()).ally_king.hp == 3803


def test_king_tower_number_without_a_bar_is_ignored() -> None:
    # Before it's hit, a king tower shows no bar, so a number there is its
    # badge, a troop's badge or a damage number: not its HP.
    reader, _ = reader_and_clock()
    image = battle_frame()
    left, top, right, bottom = TOWER_BOXES["ally_king"]
    grey = image[top:bottom, left:right].mean(axis=-1, keepdims=True)
    image[top:bottom, left:right] = grey.astype(np.uint8)
    assert reader.run(image).ally_king.hp == UNKNOWN_HP


def test_reset_forgets_readings() -> None:
    reader, clock = reader_and_clock()
    reader.run(battle_frame())
    clock.now = RUBBLE_SECONDS
    reader.run(battle_frame())
    reader.reset()
    assert all(math.isinf(hp) for hp in hps(reader.latest()).values())
    # And the wait for rubble starts again.
    assert reader.run(battle_frame()).left_ally_princess.hp == UNKNOWN_HP


def test_every_tower_has_a_box() -> None:
    assert set(TOWER_BOXES) == {name for name, _ in Towers().items()}


def filtered(
    readings: Iterable[float],
    cap: float = 4032.0,
    start: float = UNKNOWN_HP,
    step: float = 0.1,
) -> list[float]:
    """The HP an HPFilter gives after each reading, one every step
    seconds."""
    hp_filter, hp, out = HPFilter(), start, []
    for i, reading in enumerate(readings):
        hp = hp_filter.update(hp, reading, i * step, cap)
        out.append(hp)
    return out


def test_filter_takes_a_reading_once_the_next_backs_it_up() -> None:
    assert filtered([2030, 2030, 1900, 1850, 1850]) == [
        UNKNOWN_HP,
        2030,
        2030,
        1900,
        1850,
    ]


def test_filter_ignores_one_stray_low_reading() -> None:
    # A digit lost for one frame.
    assert filtered([2030, 2030, 203, 2030, 2030])[-1] == 2030
    assert filtered([2030, 2030, 1500, 2000, 2000])[-1] == 2000


def test_filter_never_goes_up() -> None:
    assert filtered([1459, 1459, 1489, 1459, 1499])[-1] == 1459


def test_filter_ignores_readings_above_full_hp() -> None:
    assert filtered([20300, 20300, 2030, 2030]) == [
        UNKNOWN_HP,
        UNKNOWN_HP,
        UNKNOWN_HP,
        2030,
    ]


def test_filter_waits_for_a_big_drop_to_hold() -> None:
    # 3000 to 300 could be a lost digit, even over a few frames.
    steps = round(CONFIRM_SECONDS / 0.1)
    out = filtered([3000, 3000] + [300] * (steps + 2))
    assert out[: steps + 2] == [UNKNOWN_HP] + [3000] * (steps + 1)
    assert out[-1] == 300


def test_filter_recovers_from_a_misread_it_took() -> None:
    steps = round(RECOVER_SECONDS / 0.1)
    out = filtered([1459, 1459, 1159, 1159] + [1459] * (steps + 1))
    assert out[3] == 1159
    assert out[-2] == 1159
    assert out[-1] == 1459


def test_filter_reset_prevents_stray_frame_after_occlusion() -> None:
    hp_filter = HPFilter()
    hp = hp_filter.update(UNKNOWN_HP, 2000, 0.0, 4032.0)
    hp = hp_filter.update(hp, 2000, 0.1, 4032.0)
    assert hp == 2000
    # A single stray big-drop reading before an occlusion...
    hp = hp_filter.update(hp, 200, 0.2, 4032.0)
    assert hp == 2000
    hp_filter.reset()
    # ...must not let a single stray reading after the occlusion commit.
    hp = hp_filter.update(hp, 200, 0.2 + CONFIRM_SECONDS + 1.0, 4032.0)
    assert hp == 2000
