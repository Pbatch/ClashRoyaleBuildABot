from collections.abc import Iterable, Sequence

import numpy as np
import pytest

from clashroyalebuildabot.detectors.opponent_deck import OpponentDeck
from clashroyalebuildabot.detectors.unit_tracker import (
    ALLY,
    ENEMY,
    ScoredDetection,
    Tracker,
)
from clashroyalebuildabot.game.cards import Card, Cards
from clashroyalebuildabot.game.units import Position, Units


def names(cards: Iterable[Card]) -> list[str]:
    return [card.name for card in cards]


def test_a_unit_one_card_makes_names_the_card() -> None:
    deck = OpponentDeck()
    deck.saw(Units.HOG_RIDER)
    deck.saw(Units.HOG_RIDER)
    deck.saw(Units.GOLEMITE)
    assert names(deck.cards) == ["hog_rider", "golem"]
    assert deck.unresolved == set()


def test_a_unit_several_cards_make_waits_for_one_of_them() -> None:
    deck = OpponentDeck()
    deck.saw(Units.SKELETON)  # skeletons, skeleton army, witch, ...
    assert deck.cards == []
    assert deck.unresolved == {Units.SKELETON}
    deck.saw(Units.WITCH)
    assert names(deck.cards) == ["witch"]
    assert deck.unresolved == set()
    # Their witch makes skeletons: more skeletons say nothing new.
    deck.saw(Units.SKELETON)
    assert deck.unresolved == set()


def test_possible_units_are_their_cards_units_and_the_unresolved() -> None:
    deck = OpponentDeck()
    deck.saw(Units.GOLEM)
    deck.saw(Units.GOBLIN)
    assert deck.possible_units() == {Units.GOLEM, Units.GOLEMITE, Units.GOBLIN}
    assert not deck.complete


def test_deck_is_complete_once_its_cards_and_unresolved_fill_it() -> None:
    deck = OpponentDeck()
    for unit in (
        Units.GOLEM,
        Units.BABY_DRAGON,
        Units.MEGA_MINION,
        Units.LUMBERJACK,
        Units.NIGHT_WITCH,
        Units.ELECTRO_DRAGON,
    ):
        deck.saw(unit)
    # Goblins and spear goblins could both be one Goblin Gang: a slot left.
    deck.saw(Units.GOBLIN)
    deck.saw(Units.SPEAR_GOBLIN)
    assert not deck.complete
    deck.saw(Units.TOMBSTONE)
    assert deck.complete
    possible = deck.possible_units()
    # Whichever cards made the goblins, their units are possible.
    assert {Units.GOBLIN_DRILL, Units.GOBLIN_GIANT} <= possible
    assert Units.PEKKA not in possible


def test_more_cards_than_a_deck_drops_the_least_seen() -> None:
    deck = OpponentDeck()
    for unit in 2 * (
        Units.GOLEM,
        Units.BABY_DRAGON,
        Units.MEGA_MINION,
        Units.LUMBERJACK,
        Units.NIGHT_WITCH,
        Units.ELECTRO_DRAGON,
        Units.TOMBSTONE,
        Units.PEKKA,
    ):
        deck.saw(unit)
    assert len(deck.cards) == 8
    deck.saw(Units.HOG_RIDER)  # one misnamed unit
    assert len(deck.cards) == 8
    assert Cards.HOG_RIDER not in deck.cards


def test_bombs_and_spawned_units_from_known_cards_are_ignored() -> None:
    deck = OpponentDeck()
    deck.saw(Units.BALLOON)
    deck.saw(Units.BOMB)
    assert names(deck.cards) == ["balloon"]
    assert deck.unresolved == set()


UNITS = (Units.RASCAL_BOY, Units.DARK_PRINCE, Units.PEKKA)


def play(
    tracker: Tracker,
    frames: Iterable[Sequence[float]],
    start: float = 0.0,
    side: int = ENEMY,
    dt: float = 0.1,
) -> Tracker:
    """Have tracker follow one unit from time start, scored over UNITS as
    each frame in frames says, on side."""
    for i, scores in enumerate(frames):
        both = np.zeros((2, len(UNITS)), np.float32)
        both[side] = scores
        unit = UNITS[int(np.argmax(scores))]
        det = ScoredDetection(
            unit, Position(0.9, 5, 20), scores=both, units=UNITS
        )
        tracker.step([det], [side], now=start + i * dt)
    return tracker


PEKKA = [0, 0, 0.9]
LATER = 2 * OpponentDeck.REPLAY_GAP  # a later play


def test_a_card_counts_once_its_unit_is_seen_in_two_plays() -> None:
    deck = OpponentDeck()
    tracker = play(Tracker(), [PEKKA] * OpponentDeck.MIN_FRAMES)
    deck.update(tracker.tracks)
    assert deck.cards == []  # one play could be a misread
    play(tracker, [PEKKA] * OpponentDeck.MIN_FRAMES, start=LATER)
    deck.update(tracker.tracks)
    deck.update(tracker.tracks)
    assert names(deck.cards) == ["pekka"]


def test_a_track_seen_briefly_doesnt_count() -> None:
    deck = OpponentDeck()
    tracker = Tracker()
    for start in (0, LATER):
        play(tracker, [PEKKA] * (OpponentDeck.MIN_FRAMES - 1), start)
        deck.update(tracker.tracks)
    assert deck.cards == []


def test_a_unit_whose_track_breaks_in_a_fight_is_one_play() -> None:
    deck = OpponentDeck()
    tracker = Tracker()
    for start in (0, OpponentDeck.REPLAY_GAP / 2):
        play(tracker, [PEKKA] * OpponentDeck.MIN_FRAMES, start)
        deck.update(tracker.tracks)
    assert deck.cards == []


def test_a_card_counted_too_soon_is_dropped_once_seen_better() -> None:
    # As on a recorded battle: a Dark Prince taken for a Rascal Boy as it's
    # deployed, then seen as a Dark Prince.
    deck = OpponentDeck()
    rascal, prince = [0.8, 0.3, 0], [0.2, 0.9, 0]
    tracker = play(Tracker(), [rascal] * OpponentDeck.MIN_FRAMES, start=0.0)
    deck.update(tracker.tracks)
    assert deck.cards == []
    # A second play starts misread as Rascal Boy, naming Rascals...
    play(tracker, [rascal] * OpponentDeck.MIN_FRAMES, start=LATER)
    deck.update(tracker.tracks)
    assert names(deck.cards) == ["rascals"]
    # ...then is seen clearly as Dark Prince: Rascals is dropped.
    deck.saw(Units.DARK_PRINCE)
    play(tracker, [prince] * 10, start=LATER + 0.5)
    deck.update(tracker.tracks)
    assert names(deck.cards) == ["dark_prince"]


def test_track_that_flips_to_ally_is_evicted() -> None:
    deck = OpponentDeck()
    tracker = play(Tracker(), [PEKKA] * OpponentDeck.MIN_FRAMES, start=0.0)
    deck.update(tracker.tracks)
    # Second play initially misread as enemy, naming Pekka.
    play(tracker, [PEKKA] * OpponentDeck.MIN_FRAMES, start=LATER, side=ENEMY)
    deck.update(tracker.tracks)
    assert names(deck.cards) == ["pekka"]
    # Subsequent frames strongly vote ALLY on the same track: it flips side
    # and is evicted, dropping Pekka.
    play(
        tracker,
        [PEKKA] * (OpponentDeck.MIN_FRAMES + 2),
        start=LATER + 0.5,
        side=ALLY,
    )
    deck.update(tracker.tracks)
    assert deck.cards == []


def test_saw_does_not_collide_after_eviction() -> None:
    deck = OpponentDeck()
    deck.saw(Units.GOLEM)
    tracker = play(Tracker(), [PEKKA] * OpponentDeck.MIN_FRAMES, start=0.0)
    deck.update(tracker.tracks)
    # Flip the tracked unit to ally so its entry is evicted from _seen.
    play(
        tracker,
        [PEKKA] * (OpponentDeck.MIN_FRAMES + 2),
        start=0.5,
        side=ALLY,
    )
    deck.update(tracker.tracks)
    deck.saw(Units.HOG_RIDER)
    assert names(deck.cards) == ["golem", "hog_rider"]


def test_cover_is_cached_between_rebuilds(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    deck = OpponentDeck()
    calls = 0
    orig_cover = deck._cover

    def counting_cover() -> tuple[Card, ...]:
        nonlocal calls
        calls += 1
        return orig_cover()

    monkeypatch.setattr(deck, "_cover", counting_cover)
    deck.saw(Units.GOBLIN)
    assert calls == 1
    _ = deck.complete
    _ = deck.possible_units()
    _ = deck.favour()
    _ = deck.favour()
    assert calls == 1


def test_long_clear_single_track_confirms_without_replay() -> None:
    deck = OpponentDeck()
    dt = OpponentDeck.SURE_DURATION / (OpponentDeck.SURE_FRAMES - 1)
    tracker = play(Tracker(), [PEKKA] * OpponentDeck.SURE_FRAMES, dt=dt)
    deck.update(tracker.tracks)
    assert names(deck.cards) == ["pekka"]


def test_single_track_needs_both_frames_and_duration() -> None:
    # Enough frames, too short in duration.
    deck = OpponentDeck()
    tracker = play(Tracker(), [PEKKA] * OpponentDeck.SURE_FRAMES, dt=0.1)
    deck.update(tracker.tracks)
    assert deck.cards == []

    # Long enough in duration, too few frames.
    deck = OpponentDeck()
    few = OpponentDeck.SURE_FRAMES - 1
    dt = (OpponentDeck.SURE_DURATION + 1.0) / (few - 1)
    tracker = play(Tracker(), [PEKKA] * few, dt=dt)
    deck.update(tracker.tracks)
    assert deck.cards == []


def test_contested_side_single_track_does_not_confirm() -> None:
    deck = OpponentDeck()
    tracker = Tracker()
    dt = OpponentDeck.SURE_DURATION / (OpponentDeck.SURE_FRAMES - 1)
    # Enemy score 0.9 vs ally score 0.5 -> ratio 1.8 < SURE_SIDE_RATIO (3.0)
    both = np.array([[0.0, 0.0, 0.5], [0.0, 0.0, 0.9]], dtype=np.float32)
    for i in range(OpponentDeck.SURE_FRAMES):
        det = ScoredDetection(
            Units.PEKKA, Position(0.9, 5, 20), scores=both, units=UNITS
        )
        tracker.step([det], [ENEMY], now=i * dt)
    deck.update(tracker.tracks)
    assert deck.cards == []


def test_our_units_are_not_theirs() -> None:
    deck = OpponentDeck()
    tracker = Tracker()
    for start in (0, LATER):
        play(tracker, [PEKKA] * 6, start, side=ALLY)
        deck.update(tracker.tracks)
    assert deck.cards == []


def test_favours_their_cards_units_until_the_deck_is_complete() -> None:
    deck = OpponentDeck()
    assert deck.favour() == (set(), 1.0)
    deck.saw(Units.GOLEM)
    assert deck.favour() == (
        {Units.GOLEM, Units.GOLEMITE},
        OpponentDeck.NEW_CARD_WEIGHT,
    )


def test_reset_forgets_the_battle() -> None:
    deck = OpponentDeck()
    deck.saw(Units.PEKKA)
    deck.saw(Units.GOBLIN)
    deck.reset()
    assert deck.cards == []
    assert deck.unresolved == set()
    assert Cards.PEKKA not in deck.cards


def test_cover_handles_many_unresolved_units() -> None:
    deck = OpponentDeck()
    ambiguous = [
        Units.GOBLIN,
        Units.SKELETON,
        Units.BOMB,
        Units.BARBARIAN,
        Units.SPEAR_GOBLIN,
        Units.BAT,
        Units.FIRE_SPIRIT,
        Units.MINION,
        Units.MUSKETEER,
        Units.ROYAL_RECRUIT,
    ]
    for unit in ambiguous:
        deck.saw(unit)
    cover = deck._cover()
    # Goblin and Spear Goblin share a single card (e.g. Goblin Gang); the
    # remaining eight ambiguous units each need their own card -> 9 total.
    assert len(cover) == len(ambiguous) - 1
    assert deck.unresolved <= {u for card in cover for u in card.units}
    assert deck.complete
