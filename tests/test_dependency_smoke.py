"""
Exercise the parts of the bot that lean hardest on third-party libraries
(OpenVINO, OpenCV), so dependency upgrades that break them fail here.
"""

from collections.abc import Iterable

import numpy as np
import pytest

from clashroyalebuildabot.constants.device_screen import (
    DISPLAY_HEIGHT,
    DISPLAY_WIDTH,
    TILE_HEIGHT,
    TILE_INIT_X,
    TILE_INIT_Y,
    TILE_WIDTH,
    tile_box,
)
from clashroyalebuildabot.constants.screenshot import (
    SCREENSHOT_HEIGHT,
    SCREENSHOT_WIDTH,
)
from clashroyalebuildabot.detectors.elixir_reader import ElixirReader
from clashroyalebuildabot.detectors.opponent_deck import OpponentDeck
from clashroyalebuildabot.detectors.unit_detector import (
    DETECTOR_UNITS,
    UnitDetector,
)
from clashroyalebuildabot.game.cards import Cards
from clashroyalebuildabot.game.towers import Tower, Towers
from clashroyalebuildabot.game.units import Unit, UnitDetection, Units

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


def blank_screenshot() -> np.ndarray:
    return np.zeros((SCREENSHOT_HEIGHT, SCREENSHOT_WIDTH, 3), np.uint8)


def unit_detector() -> UnitDetector:
    return UnitDetector(DECK)


def test_unit_detector_model_runs() -> None:
    allies, enemies = unit_detector().run(blank_screenshot())
    assert allies == []
    assert enemies == []


def test_unit_detector_reads_the_tile_grid() -> None:
    detector = unit_detector()
    view = np.random.default_rng(0).integers(
        0, 256, (1, *detector.model.input_size, 3), np.uint8
    )
    outputs = detector.model.run_all(view)
    probs = outputs[detector.model.output_name]
    offsets = outputs[detector.OFFSETS]
    rows, cols = 32 * detector.sub, 18 * detector.sub
    assert probs.shape == (1, 2 * len(detector.units), rows, cols)
    assert offsets.shape == (1, 2, rows, cols)
    assert detector.units == DETECTOR_UNITS[: len(detector.units)]
    assert ((probs >= 0) & (probs <= 1)).all()
    left, top, right, bottom = detector.view_box()
    assert (bottom - top, right - left) == detector.model.input_size


def _probs(detector: UnitDetector) -> tuple[np.ndarray, np.ndarray]:
    probs = np.zeros((2 * len(detector.units), 32, 18), np.float32)
    offsets = np.zeros((2, 32, 18), np.float32)
    return probs, offsets


def _channel(detector: UnitDetector, unit: Unit, side: str) -> int:
    return 2 * detector.units.index(unit) + (side == "enemy")


def _found(
    detections: Iterable[UnitDetection],
) -> list[tuple[str, int, int, float]]:
    return sorted(
        (d.unit.name, d.position.tile_x, d.position.tile_y, d.position.conf)
        for d in detections
    )


def test_unit_detector_names_allies_from_the_deck() -> None:
    detector = unit_detector()
    probs, offsets = _probs(detector)
    # One of ours the model takes for a golem, which isn't in the deck, but
    # rates a little as a knight: it's our knight, as sure as the golem was.
    probs[_channel(detector, Units.GOLEM, "ally"), 25, 6] = 0.9
    probs[_channel(detector, Units.KNIGHT, "ally"), 25, 6] = 0.2
    # Enemies can be anything.
    probs[_channel(detector, Units.GOLEM, "enemy"), 5, 6] = 0.9
    allies, enemies = detector.decode(probs, offsets)
    assert _found(allies) == [("knight", 6, 6, pytest.approx(0.9))]
    assert _found(enemies) == [("golem", 6, 26, pytest.approx(0.9))]


def test_unit_detector_keeps_neighbouring_allies_apart() -> None:
    detector = unit_detector()
    probs, offsets = _probs(detector)
    probs[_channel(detector, Units.KNIGHT, "ally"), 25, 9] = 0.9
    probs[_channel(detector, Units.MUSKETEER, "ally"), 25, 10] = 0.6
    allies, _ = detector.decode(probs, offsets)
    assert [(n, x) for n, x, _, _ in _found(allies)] == [
        ("knight", 9),
        ("musketeer", 10),
    ]


def test_unit_detector_counts_spawned_units_as_the_decks() -> None:
    # The witch in DECK brings skeletons.
    detector = unit_detector()
    probs, offsets = _probs(detector)
    probs[_channel(detector, Units.SKELETON, "ally"), 20, 4] = 0.9
    allies, _ = detector.decode(probs, offsets)
    assert [d.unit.name for d in allies] == ["skeleton"]


def test_unit_detector_scores_every_unit_on_the_tile() -> None:
    detector = unit_detector()
    probs, offsets = _probs(detector)
    archer = _channel(detector, Units.ARCHER, "enemy")
    musketeer = _channel(detector, Units.MUSKETEER, "enemy")
    probs[archer, 5, 6] = 0.8
    probs[musketeer, 5, 6] = 0.5
    probs[_channel(detector, Units.ARCHER, "ally"), 5, 6] = 0.2
    # Named as their musketeer, but scored as the model saw it.
    _, (enemy,) = detector.decode(probs, offsets, _opponent(Units.MUSKETEER))
    assert enemy.unit == Units.MUSKETEER
    assert enemy.units == detector.units
    expected = np.zeros((2, len(detector.units)), np.float32)
    expected[1, archer // 2] = 0.8
    expected[1, musketeer // 2] = 0.5
    expected[0, archer // 2] = 0.2
    np.testing.assert_array_equal(enemy.scores, expected)


def _opponent(*units: Unit) -> OpponentDeck:
    deck = OpponentDeck()
    for unit in units:
        deck.saw(unit)
    return deck


def test_unit_detector_names_enemies_from_their_cards() -> None:
    detector = unit_detector()
    probs, offsets = _probs(detector)
    # They play a musketeer. The model rates it a little higher as an
    # archer, which they haven't been seen to play: it's their musketeer.
    probs[_channel(detector, Units.ARCHER, "enemy"), 5, 6] = 0.8
    probs[_channel(detector, Units.MUSKETEER, "enemy"), 5, 6] = 0.6
    # And a golem the model is sure of: a card they hadn't played yet.
    probs[_channel(detector, Units.GOLEM, "enemy"), 10, 8] = 0.9
    probs[_channel(detector, Units.MUSKETEER, "enemy"), 10, 8] = 0.1
    _, enemies = detector.decode(probs, offsets, _opponent(Units.MUSKETEER))
    assert _found(enemies) == [
        ("golem", 8, 21, pytest.approx(0.9)),
        ("musketeer", 6, 26, pytest.approx(0.8)),
    ]
    # Knowing nothing of their deck, the stronger class wins on that foot
    # rather than emitting both an archer and a musketeer for one unit.
    _, enemies = detector.decode(probs, offsets)
    assert sorted(d.unit.name for d in enemies) == ["archer", "golem"]


def test_unit_detector_names_enemies_only_from_a_complete_deck() -> None:
    detector = unit_detector()
    opponent = _opponent(
        Units.GOLEM,
        Units.BABY_DRAGON,
        Units.MEGA_MINION,
        Units.LUMBERJACK,
        Units.NIGHT_WITCH,
        Units.ELECTRO_DRAGON,
        Units.TOMBSTONE,
        Units.MUSKETEER,
    )
    assert opponent.complete
    probs, offsets = _probs(detector)
    # Sure it's a pekka, barely a musketeer: still a card of theirs.
    probs[_channel(detector, Units.PEKKA, "enemy"), 5, 6] = 0.9
    probs[_channel(detector, Units.MUSKETEER, "enemy"), 5, 6] = 0.05
    # A spurious out-of-deck activation with no support from any of their
    # cards is dropped rather than promoted onto an arbitrary deck unit.
    probs[_channel(detector, Units.HOG_RIDER, "enemy"), 10, 8] = 0.9
    _, enemies = detector.decode(probs, offsets, opponent)
    assert _found(enemies) == [("musketeer", 6, 26, pytest.approx(0.9))]


def test_unit_detector_drops_unsupported_out_of_deck_ally_fp() -> None:
    detector = unit_detector()
    probs, offsets = _probs(detector)
    # Out-of-deck golem fires strongly while every deck unit is at noise
    # floor (< RENAME_FLOOR): must not be promoted into a deck unit.
    probs[_channel(detector, Units.GOLEM, "ally"), 25, 6] = 0.9
    probs[_channel(detector, Units.KNIGHT, "ally"), 25, 6] = 0.01
    allies, _ = detector.decode(probs, offsets)
    assert allies == []


@pytest.mark.parametrize(
    ("tile_x", "tile_y"), [(0, 0), (17, 0), (0, 31), (9, 15)]
)
def test_tile_box_is_its_tile(tile_x: int, tile_y: int) -> None:
    left, top, right, bottom = tile_box(tile_x, tile_y)
    assert 0 <= left < right <= SCREENSHOT_WIDTH
    assert 0 <= top < bottom <= SCREENSHOT_HEIGHT
    # The box's centre, back in display pixels, is on the same tile.
    x = (left + right) / 2 * DISPLAY_WIDTH / SCREENSHOT_WIDTH
    y = (top + bottom) / 2 * DISPLAY_HEIGHT / SCREENSHOT_HEIGHT
    assert int((x - TILE_INIT_X) // TILE_WIDTH) == tile_x
    assert int((DISPLAY_HEIGHT - TILE_INIT_Y - y) // TILE_HEIGHT) == tile_y


def test_elixir_reader_runs() -> None:
    elixir = ElixirReader().run(blank_screenshot())
    assert 0 <= elixir <= 10


def test_unit_detector_keeps_ground_units_off_standing_towers() -> None:
    detector = unit_detector()
    probs, offsets = _probs(detector)
    # TOWER_TILES puts the left enemy princess on x 2-4, y 24-26: model
    # rows 5-7. An X-Bow seen in its sprite, and a baby dragon over it.
    probs[_channel(detector, Units.X_BOW, "enemy"), 6, 3] = 0.9
    probs[_channel(detector, Units.BABY_DRAGON, "enemy"), 5, 2] = 0.9
    # Our knight beside the tower, not on it.
    probs[_channel(detector, Units.KNIGHT, "ally"), 6, 5] = 0.9
    allies, enemies = detector.decode(probs, offsets)
    assert [d.unit.name for d in enemies] == ["baby_dragon"]
    assert [d.unit.name for d in allies] == ["knight"]
    # Once the tower falls, units can walk over its ruins.
    fallen = Towers(left_enemy_princess=Tower(hp=0))
    _, enemies = detector.decode(probs, offsets, towers=fallen)
    assert sorted(d.unit.name for d in enemies) == ["baby_dragon", "x_bow"]


def test_unit_detector_doesnt_rename_a_unit_on_a_tower() -> None:
    # A ground unit on our king tower isn't renamed as our baby dragon.
    detector = unit_detector()
    probs, offsets = _probs(detector)
    probs[_channel(detector, Units.GOLEM, "ally"), 29, 8] = 0.9
    probs[_channel(detector, Units.BABY_DRAGON, "ally"), 29, 8] = 0.1
    allies, _ = detector.decode(probs, offsets)
    assert allies == []


def test_unit_detector_keeps_ground_units_out_of_the_river() -> None:
    detector = unit_detector()
    probs, offsets = _probs(detector)
    # The river is rows 15 and 16 (model rows 16 and 15). A skeleton in
    # the water, one on the left bridge, a hog rider jumping it and a bat
    # flying over it.
    probs[_channel(detector, Units.SKELETON, "enemy"), 16, 8] = 0.9
    probs[_channel(detector, Units.SKELETON, "enemy"), 15, 3] = 0.9
    probs[_channel(detector, Units.HOG_RIDER, "enemy"), 15, 11] = 0.9
    probs[_channel(detector, Units.BAT, "enemy"), 16, 0] = 0.9
    _, enemies = detector.decode(probs, offsets)
    assert _found(enemies) == [
        ("bat", 0, 15, pytest.approx(0.9)),
        ("hog_rider", 11, 16, pytest.approx(0.9)),
        ("skeleton", 3, 16, pytest.approx(0.9)),
    ]


# Foot decoding, for a model with offsets on a half-tile grid. Feet are
# given in model tiles: (row from the top, column), as floats.
SUB = 2


def _cells(detector: UnitDetector) -> tuple[np.ndarray, np.ndarray]:
    channels = 2 * len(detector.units)
    probs = np.zeros((channels, 32 * SUB, 18 * SUB), np.float32)
    offsets = np.zeros((2, 32 * SUB, 18 * SUB), np.float32)
    return probs, offsets


def _point(
    probs: np.ndarray,
    offsets: np.ndarray,
    channel: int,
    cell: tuple[int, int],
    foot: tuple[float, float],
    p: float,
) -> None:
    """Cell (row, col) rates channel at p, pointing at foot (tiles)."""
    row, col = cell
    probs[channel, row, col] = p
    offsets[:, row, col] = (foot[0] * SUB - row, foot[1] * SUB - col)


def test_unit_detector_merges_cells_that_point_at_one_foot() -> None:
    detector = unit_detector()
    probs, offsets = _cells(detector)
    knight = _channel(detector, Units.KNIGHT, "enemy")
    # A knight with its foot near a cell edge: two cells, both confident,
    # point at the same foot, in tile (20, 8).
    _point(probs, offsets, knight, (40, 16), (20.45, 8.5), 0.9)
    _point(probs, offsets, knight, (41, 16), (20.5, 8.5), 0.8)
    _, enemies = detector.decode(probs, offsets)
    assert _found(enemies) == [("knight", 8, 11, pytest.approx(0.9))]


def test_unit_detector_keeps_two_feet_on_one_tile_apart() -> None:
    detector = unit_detector()
    probs, offsets = _cells(detector)
    skeleton = _channel(detector, Units.SKELETON, "enemy")
    # Two skeletons on tile (10, 4), 0.8 tiles apart: two units.
    _point(probs, offsets, skeleton, (20, 8), (10.1, 4.1), 0.9)
    _point(probs, offsets, skeleton, (21, 9), (10.9, 4.9), 0.85)
    _, enemies = detector.decode(probs, offsets)
    assert [(d.position.tile_x, d.position.tile_y) for d in enemies] == [
        (4, 21),
        (4, 21),
    ]


def test_unit_detector_reports_a_unit_on_its_foots_tile() -> None:
    detector = unit_detector()
    probs, offsets = _cells(detector)
    # The cell that sees the musketeer is a tile above its foot: the
    # sprite stands up from its foot.
    musketeer = _channel(detector, Units.MUSKETEER, "ally")
    _point(probs, offsets, musketeer, (48, 20), (25.3, 10.6), 0.9)
    allies, _ = detector.decode(probs, offsets)
    # Model tile (25, 10): the bot's (10, 6).
    assert _found(allies) == [("musketeer", 10, 6, pytest.approx(0.9))]
    # Scored on the cell that saw it.
    assert allies[0].scores[0, musketeer // 2] == pytest.approx(0.9)


def test_unit_detector_drops_a_foot_on_a_standing_tower() -> None:
    detector = unit_detector()
    probs, offsets = _cells(detector)
    # The left enemy princess covers model rows 5-7, columns 2-4. A knight
    # seen just right of it, whose foot lands on it, and a baby dragon
    # whose foot is over it.
    _point(
        probs, offsets, _channel(detector, Units.KNIGHT, "enemy"),
        (12, 10), (6.5, 4.5), 0.9,
    )  # fmt: skip
    _point(
        probs, offsets, _channel(detector, Units.BABY_DRAGON, "enemy"),
        (12, 11), (6.5, 3.5), 0.9,
    )  # fmt: skip
    _, enemies = detector.decode(probs, offsets)
    assert [d.unit.name for d in enemies] == ["baby_dragon"]
    fallen = Towers(left_enemy_princess=Tower(hp=0))
    _, enemies = detector.decode(probs, offsets, towers=fallen)
    assert sorted(d.unit.name for d in enemies) == ["baby_dragon", "knight"]


def test_unit_detector_names_allies_by_their_feet_too() -> None:
    detector = unit_detector()
    probs, offsets = _cells(detector)
    # A golem, not in the deck, that rates a little as a knight.
    _point(
        probs, offsets, _channel(detector, Units.GOLEM, "ally"),
        (50, 12), (25.5, 6.5), 0.9,
    )  # fmt: skip
    probs[_channel(detector, Units.KNIGHT, "ally"), 50, 12] = 0.2
    allies, _ = detector.decode(probs, offsets)
    assert _found(allies) == [("knight", 6, 6, pytest.approx(0.9))]


def test_unit_detector_preserves_sub_tile_feet() -> None:
    detector = unit_detector()
    probs, offsets = _cells(detector)
    skeleton = _channel(detector, Units.SKELETON, "enemy")
    _point(probs, offsets, skeleton, (20, 8), (10.1, 4.1), 0.9)
    _point(probs, offsets, skeleton, (21, 9), (10.9, 4.9), 0.85)
    _, enemies = detector.decode(probs, offsets)
    assert [(d.x, d.y) for d in enemies] == [
        (pytest.approx(3.6), pytest.approx(21.4)),
        (pytest.approx(4.4), pytest.approx(20.6)),
    ]


def test_unit_detector_merges_ambiguous_classes_on_same_foot() -> None:
    detector = unit_detector()
    probs, offsets = _cells(detector)
    # Two ally ground units in our deck both fire on the same foot: keep
    # only the stronger one, while preserving both raw scores for tracking.
    knight = _channel(detector, Units.KNIGHT, "ally")
    minipekka = _channel(detector, Units.MINIPEKKA, "ally")
    _point(probs, offsets, knight, (40, 16), (20.4, 8.5), 0.85)
    _point(probs, offsets, minipekka, (41, 16), (20.5, 8.5), 0.55)
    allies, _ = detector.decode(probs, offsets)
    assert _found(allies) == [("knight", 8, 11, pytest.approx(0.85))]


def test_unit_detector_keeps_air_over_ground_and_bomb_on_same_foot() -> None:
    detector = unit_detector()
    probs, offsets = _cells(detector)
    # A baby dragon flying directly over our knight, and an enemy bomb on
    # top of an enemy giant: different layers stay apart.
    _point(
        probs,
        offsets,
        _channel(detector, Units.KNIGHT, "ally"),
        (40, 16),
        (20.5, 8.5),
        0.8,
    )
    _point(
        probs,
        offsets,
        _channel(detector, Units.BABY_DRAGON, "ally"),
        (40, 16),
        (20.5, 8.5),
        0.9,
    )
    _point(
        probs,
        offsets,
        _channel(detector, Units.GIANT, "enemy"),
        (20, 16),
        (10.5, 8.5),
        0.8,
    )
    _point(
        probs,
        offsets,
        _channel(detector, Units.BOMB, "enemy"),
        (20, 16),
        (10.5, 8.5),
        0.9,
    )
    allies, enemies = detector.decode(probs, offsets)
    assert sorted(d.unit.name for d in allies) == ["baby_dragon", "knight"]
    assert sorted(d.unit.name for d in enemies) == ["bomb", "giant"]
