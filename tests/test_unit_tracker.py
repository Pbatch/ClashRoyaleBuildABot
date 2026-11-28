from collections.abc import Iterable, Sequence

import numpy as np

from clashroyalebuildabot.detectors.opponent_deck import OpponentDeck
from clashroyalebuildabot.detectors.unit_tracker import (
    ALLY,
    ENEMY,
    ScoredDetection,
    UnitTracker,
)
from clashroyalebuildabot.game.cards import Cards
from clashroyalebuildabot.game.units import (
    Position,
    Unit,
    UnitDetection,
    Units,
)

ALL = Units.all()


def det(
    unit: Unit, x: int, y: int, conf: float = 0.5, side: int = ENEMY
) -> ScoredDetection:
    """A detection on side, scoring conf for unit and nothing else."""
    scores = np.zeros((2, len(ALL)), np.float32)
    scores[side, ALL.index(unit)] = conf
    return ScoredDetection(
        unit, Position(conf, x, y), scores=scores, units=ALL
    )


def follow(
    tracker: UnitTracker, detections: Sequence[ScoredDetection], now: float
) -> list[UnitDetection]:
    """The opponent's units tracker reports after detections of theirs."""
    _, enemies = tracker.update([], detections, now, OpponentDeck())
    return enemies


def names_at(
    detections: Iterable[UnitDetection],
) -> list[tuple[str, int, int]]:
    return sorted(
        (d.unit.name, d.position.tile_x, d.position.tile_y) for d in detections
    )


def test_unsure_detection_is_reported_once_seen_twice() -> None:
    tracker = UnitTracker(())
    assert follow(tracker, [det(Units.KNIGHT, 5, 10)], now=0.0) == []
    assert names_at(follow(tracker, [det(Units.KNIGHT, 5, 10)], now=0.2)) == [
        ("knight", 5, 10)
    ]


def test_sure_detection_is_reported_at_once() -> None:
    tracker = UnitTracker(())
    out = follow(tracker, [det(Units.KNIGHT, 5, 10, conf=0.9)], now=0.0)
    assert names_at(out) == [("knight", 5, 10)]


def test_one_off_false_positive_is_never_reported() -> None:
    tracker = UnitTracker(())
    follow(tracker, [det(Units.GOBLIN, 3, 3)], now=0.0)
    assert follow(tracker, [], now=0.2) == []
    assert follow(tracker, [], now=1.0) == []
    assert tracker.tracks == []


def test_unit_survives_a_missed_frame_then_is_dropped() -> None:
    tracker = UnitTracker(())
    follow(tracker, [det(Units.KNIGHT, 5, 10, conf=0.9)], now=0.0)
    assert len(follow(tracker, [], now=0.3)) == 1  # missed: still there
    assert follow(tracker, [], now=1.0) == []  # gone for good


def test_moving_unit_keeps_its_track_and_is_carried_on() -> None:
    tracker = UnitTracker(())
    for i in range(5):
        follow(
            tracker, [det(Units.HOG_RIDER, 8, 20 - i, conf=0.9)], now=i * 0.5
        )
    assert len(tracker.tracks) == 1
    assert tracker.tracks[0].vy < -1  # walking down, about 2 tiles/s
    # Missed for a frame: it's expected further on, not where it was seen.
    (out,) = follow(tracker, [], now=2.5)
    assert out.position.tile_y < 16


def test_wrong_name_for_a_frame_keeps_the_unit_and_its_name() -> None:
    tracker = UnitTracker(())
    for i in range(4):
        follow(tracker, [det(Units.MUSKETEER, 4, 8, conf=0.8)], now=i * 0.2)
    (out,) = follow(tracker, [det(Units.ARCHER, 4, 8, conf=0.5)], now=1.0)
    assert out.unit == Units.MUSKETEER
    assert len(tracker.tracks) == 1


def test_swarm_members_stay_apart() -> None:
    tracker = UnitTracker(())
    swarm = [det(Units.SKELETON, x, 12) for x in (4, 5, 6)]
    follow(tracker, swarm, now=0.0)
    out = follow(tracker, swarm, now=0.2)
    assert names_at(out) == [
        ("skeleton", 4, 12),
        ("skeleton", 5, 12),
        ("skeleton", 6, 12),
    ]
    assert len({t.id for t in tracker.tracks}) == 3


def test_far_detection_is_a_new_unit() -> None:
    tracker = UnitTracker(())
    follow(tracker, [det(Units.KNIGHT, 2, 5, conf=0.9)], now=0.0)
    follow(tracker, [det(Units.KNIGHT, 14, 25, conf=0.9)], now=0.2)
    assert len(tracker.tracks) == 2


def test_building_does_not_drift() -> None:
    tracker = UnitTracker(())
    follow(tracker, [det(Units.CANNON, 8, 12, conf=0.9)], now=0.0)
    follow(tracker, [det(Units.CANNON, 9, 12, conf=0.9)], now=0.5)
    (out,) = follow(tracker, [], now=0.9)
    assert out.position.tile_x in (8, 9)
    assert tracker.tracks[0].vx == 0


def test_sides_are_tracked_apart_and_reset() -> None:
    tracker = UnitTracker(())
    allies, enemies = tracker.update(
        [det(Units.KNIGHT, 5, 5, conf=0.9, side=ALLY)],
        [det(Units.KNIGHT, 5, 5, conf=0.9)],
        now=0.0,
        opponent=OpponentDeck(),
    )
    assert len(allies) == len(enemies) == 1
    tracker.reset()
    assert tracker.tracks == []


UNITS = (Units.ARCHER, Units.MUSKETEER, Units.WIZARD)


def scored(
    scores: Sequence[float], x: int = 4, y: int = 8, side: int = ENEMY
) -> ScoredDetection:
    """A detection on side scored scores, the other side scoring nothing."""
    both = np.zeros((2, len(UNITS)), np.float32)
    both[side] = scores
    unit = UNITS[int(np.argmax(both[side]))]
    return ScoredDetection(
        unit,
        Position(float(both[side].max()), x, y),
        scores=both,
        units=UNITS,
    )


def test_track_sums_every_frames_scores() -> None:
    tracker = UnitTracker(())
    for i in range(3):
        follow(tracker, [scored([0.6, 0.5, 0.0])], now=i * 0.1)
    (track,) = tracker.tracks
    np.testing.assert_allclose(track.total_scores[ENEMY], [1.8, 1.5, 0.0])
    assert track.units == UNITS


def test_best_unit_weighs_every_unit_over_every_frame() -> None:
    # Named an archer every frame by a hair, but a musketeer by far once.
    tracker = UnitTracker(())
    frames = [[0.55, 0.5, 0.0]] * 3 + [[0.1, 0.9, 0.0]]
    for i, scores in enumerate(frames):
        follow(tracker, [scored(scores)], now=i * 0.1)
    (track,) = tracker.tracks
    assert track.unit == Units.MUSKETEER
    assert track.best_unit(recent=False) == Units.MUSKETEER


def test_best_unit_favours_units_as_asked() -> None:
    tracker = UnitTracker(())
    follow(tracker, [scored([0.8, 0.5, 0.3])], now=0.0)
    (track,) = tracker.tracks
    assert track.best_unit() == Units.ARCHER
    favoured = {Units.MUSKETEER, Units.WIZARD}
    assert track.best_unit(ENEMY, favoured, 0.5) == Units.MUSKETEER
    assert track.best_unit(ENEMY, {Units.WIZARD}, 0.0) == Units.WIZARD


def test_unit_on_the_wrong_side_for_a_frame_stays_on_its_side() -> None:
    tracker = UnitTracker(())
    for i in range(4):
        tracker.update(
            [scored([0.9, 0, 0], side=ALLY)],
            [],
            now=i * 0.1,
            opponent=OpponentDeck(),
        )
    # Taken for theirs this frame, a little.
    flipped = scored([0.5, 0, 0], side=ENEMY)
    both = flipped.scores.copy()
    both[ALLY, 0] = 0.4
    flipped = ScoredDetection(
        flipped.unit, flipped.position, scores=both, units=UNITS
    )
    allies, enemies = tracker.update(
        [], [flipped], now=0.4, opponent=OpponentDeck()
    )
    assert len(tracker.tracks) == 1
    assert [d.unit for d in allies] == [Units.ARCHER]
    assert enemies == []


def test_side_is_what_most_frames_say() -> None:
    # Taken for ours as it appears, then seen as theirs from then on.
    tracker = UnitTracker(())
    tracker.update(
        [scored([0.6, 0, 0], side=ALLY)], [], now=0.0, opponent=OpponentDeck()
    )
    for i in range(1, 5):
        tracker.update(
            [], [scored([0.9, 0, 0])], now=i * 0.1, opponent=OpponentDeck()
        )
    allies, enemies = tracker.update(
        [], [scored([0.9, 0, 0])], now=0.5, opponent=OpponentDeck()
    )
    assert len(tracker.tracks) == 1
    assert allies == []
    assert [d.unit for d in enemies] == [Units.ARCHER]


def test_two_units_fighting_on_neighbouring_tiles_keep_their_sides() -> None:
    tracker = UnitTracker(())
    for i in range(4):
        tracker.update(
            [scored([0.9, 0, 0], x=5, y=10, side=ALLY)],
            [scored([0, 0.9, 0], x=5, y=11)],
            now=i * 0.1,
            opponent=OpponentDeck(),
        )
    allies, enemies = tracker.update(
        [scored([0.9, 0, 0], x=5, y=10, side=ALLY)],
        [scored([0, 0.9, 0], x=5, y=11)],
        now=0.4,
        opponent=OpponentDeck(),
    )
    assert [d.unit for d in allies] == [Units.ARCHER]
    assert [d.unit for d in enemies] == [Units.MUSKETEER]
    assert len(tracker.tracks) == 2


def test_allies_are_named_from_our_deck() -> None:
    # The model rates one of ours higher as a wizard, which we don't have.
    tracker = UnitTracker([Units.ARCHER, Units.MUSKETEER])
    for i in range(2):
        allies, _ = tracker.update(
            [scored([0.2, 0.4, 0.9], side=ALLY)],
            [],
            now=i * 0.1,
            opponent=OpponentDeck(),
        )
    assert [d.unit for d in allies] == [Units.MUSKETEER]


def test_enemies_are_named_in_favour_of_their_cards() -> None:
    opponent = OpponentDeck()
    opponent.saw(Units.MUSKETEER)
    tracker = UnitTracker(())
    for i in range(2):
        _, enemies = tracker.update(
            [], [scored([0.7, 0.4, 0.0])], now=i * 0.1, opponent=opponent
        )
    assert [d.unit for d in enemies] == [Units.MUSKETEER]
    # Sure it's an archer: a card they hadn't played yet.
    tracker.reset()
    for i in range(2):
        _, enemies = tracker.update(
            [], [scored([0.9, 0.3, 0.0])], now=i * 0.1, opponent=opponent
        )
    assert [d.unit for d in enemies] == [Units.ARCHER]


def test_unit_gone_too_long_is_not_matched_to_a_new_one() -> None:
    tracker = UnitTracker(())
    follow(tracker, [det(Units.KNIGHT, 5, 10, conf=0.9)], now=0.0)
    follow(tracker, [det(Units.KNIGHT, 5, 10, conf=0.9)], now=5.0)
    (track,) = tracker.tracks
    assert track.born == 5.0


def _sub_det(
    unit: Unit,
    tile_x: int,
    tile_y: int,
    x: float,
    y: float,
    conf: float = 0.9,
    side: int = ENEMY,
) -> ScoredDetection:
    scores = np.zeros((2, len(ALL)), np.float32)
    scores[side, ALL.index(unit)] = conf
    return ScoredDetection(
        unit,
        Position(conf, tile_x, tile_y),
        scores=scores,
        units=ALL,
        x=x,
        y=y,
    )


def test_sub_tile_movement_tracks_velocity_within_one_tile() -> None:
    tracker = UnitTracker(())
    # Moves down 0.25 tiles every 0.2s (1.25 tiles/s) without leaving tile y=10.
    for i in range(4):
        y = 10.4 - i * 0.25
        follow(tracker, [_sub_det(Units.KNIGHT, 5, 10, 5.0, y)], now=i * 0.2)
    (track,) = tracker.tracks
    assert track.vy < -0.8
    assert abs(track.y - 9.65) < 0.15


def test_sub_tile_boundary_round_trips_to_exact_tile() -> None:
    tracker = UnitTracker(())
    for tile_x, tile_y in ((4, 6), (5, 7), (0, 0), (17, 31)):
        tracker.reset()
        # Top-left corner of the tile in model coords -> (tile_x - 0.5, tile_y + 0.5).
        out = follow(
            tracker,
            [
                _sub_det(
                    Units.KNIGHT,
                    tile_x,
                    tile_y,
                    tile_x - 0.5,
                    tile_y + 0.5,
                )
            ],
            now=0.0,
        )
        assert names_at(out) == [("knight", tile_x, tile_y)]


def test_two_swarm_units_on_one_tile_keep_their_own_tracks() -> None:
    tracker = UnitTracker(())
    follow(
        tracker,
        [
            _sub_det(Units.SKELETON, 4, 21, 3.6, 21.4),
            _sub_det(Units.SKELETON, 4, 21, 4.4, 20.6),
        ],
        now=0.0,
    )
    ids_before = sorted((t.x, t.id) for t in tracker.tracks)
    follow(
        tracker,
        [
            _sub_det(Units.SKELETON, 4, 21, 3.65, 21.35),
            _sub_det(Units.SKELETON, 4, 21, 4.35, 20.55),
        ],
        now=0.2,
    )
    ids_after = sorted((t.x, t.id) for t in tracker.tracks)
    assert [tid for _, tid in ids_before] == [tid for _, tid in ids_after]


def test_recorded_play_confirms_and_names_nearby_ally() -> None:
    tracker = UnitTracker([Units.KNIGHT, Units.MINIPEKKA])
    tracker.record_play(Cards.KNIGHT, 9, 5, now=1.0)
    # Unsure detection misnamed as minipekka on frame 1 near (9, 5).
    allies, enemies = tracker.update(
        [det(Units.MINIPEKKA, 9, 6, conf=0.45, side=ALLY)],
        [],
        now=2.1,
        opponent=OpponentDeck(),
    )
    assert names_at(allies) == [("knight", 9, 6)]
    assert enemies == []


def test_recorded_play_respects_summon_count() -> None:
    tracker = UnitTracker([Units.ARCHER, Units.KNIGHT])
    tracker.record_play(Cards.ARCHERS, 8, 5, now=0.0)
    allies, _ = tracker.update(
        [
            det(Units.ARCHER, 7, 5, conf=0.45, side=ALLY),
            det(Units.ARCHER, 9, 5, conf=0.45, side=ALLY),
            # Third unsure unit nearby should not be confirmed by a 2-unit play.
            det(Units.KNIGHT, 8, 6, conf=0.45, side=ALLY),
        ],
        [],
        now=1.1,
        opponent=OpponentDeck(),
    )
    assert names_at(allies) == [("archer", 7, 5), ("archer", 9, 5)]


def test_recorded_play_ignores_enemies_spells_far_and_expired() -> None:
    tracker = UnitTracker([Units.KNIGHT])
    # Spells don't register expected plays.
    tracker.record_play(Cards.FIREBALL, 9, 5, now=0.0)
    allies, _ = tracker.update(
        [det(Units.KNIGHT, 9, 5, conf=0.45, side=ALLY)],
        [],
        now=0.5,
        opponent=OpponentDeck(),
    )
    assert allies == []

    # Enemy at the same tile isn't hijacked or confirmed.
    tracker.reset()
    tracker.record_play(Cards.KNIGHT, 9, 5, now=0.0)
    allies, enemies = tracker.update(
        [],
        [det(Units.GOBLIN, 9, 5, conf=0.45, side=ENEMY)],
        now=1.0,
        opponent=OpponentDeck(),
    )
    assert allies == []
    assert enemies == []

    # Far ally isn't matched, and expired play is dropped.
    allies, _ = tracker.update(
        [det(Units.KNIGHT, 2, 20, conf=0.45, side=ALLY)],
        [],
        now=1.2,
        opponent=OpponentDeck(),
    )
    assert allies == []
    allies, _ = tracker.update(
        [det(Units.KNIGHT, 9, 5, conf=0.45, side=ALLY)],
        [],
        now=5.0,
        opponent=OpponentDeck(),
    )
    assert allies == []

    # Reset clears pending plays.
    tracker.record_play(Cards.KNIGHT, 9, 5, now=5.0)
    tracker.reset()
    allies, _ = tracker.update(
        [det(Units.KNIGHT, 9, 5, conf=0.45, side=ALLY)],
        [],
        now=5.5,
        opponent=OpponentDeck(),
    )
    assert allies == []
