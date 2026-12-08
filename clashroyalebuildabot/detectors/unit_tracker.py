"""Follow the units the detector finds from one frame to the next.

The detector reads each frame on its own, so a unit it misses for a frame
leaves the state, one it names wrongly for a frame changes name, and one it
puts on the wrong side for a frame changes sides. The tracker matches each
frame's detections, ours and the opponent's together, to the units it
already follows, and reports those instead: a unit stays through a short
dropout (moved on at its speed), and is reported once it's been seen twice,
or at once if the detector is sure of it.

Each track sums the model's scores for every unit, on both sides, on its
tile over the frames it was detected. Its side and name come from those
sums (Track.best_side and Track.best_unit), not from what one frame said.
"""

import math
from collections.abc import Collection, Iterable, Sequence
from dataclasses import InitVar, dataclass, field
from typing import TYPE_CHECKING

import numpy as np
from scipy.optimize import linear_sum_assignment

from clashroyalebuildabot.game import game_data
from clashroyalebuildabot.game.units import (
    Position,
    Unit,
    UnitCategory,
    UnitDetection,
)

if TYPE_CHECKING:
    from clashroyalebuildabot.detectors.opponent_deck import OpponentDeck
    from clashroyalebuildabot.game.cards import Card

COLS, ROWS = 18, 32
ALLY, ENEMY = 0, 1  # the rows of ScoredDetection.scores


@dataclass(frozen=True, eq=False)
class ScoredDetection(UnitDetection):
    """A detection with the model's scores for every unit, on both sides, on
    its tile, before it was named (UnitDetector.decode), so a track can
    weigh every unit it might be, not only the one each frame named.

    ``x`` and ``y`` are optional sub-tile foot coordinates in tile-centre
    space (tile ``k`` spans ``[k - 0.5, k + 0.5)`` in x and
    ``(k - 0.5, k + 0.5]`` in y), falling back to ``position.tile_x`` and
    ``position.tile_y`` when omitted."""

    scores: np.ndarray  # [2, len(units)]: ALLY and ENEMY rows, each 0 to 1
    units: Sequence[Unit]  # the unit each score is for
    x: float | None = None
    y: float | None = None

    @property
    def foot_x(self) -> float:
        return float(self.position.tile_x) if self.x is None else self.x

    @property
    def foot_y(self) -> float:
        return float(self.position.tile_y) if self.y is None else self.y


@dataclass
class Track:
    """One unit followed over frames, in tile coordinates (the bot's: x from
    the left, y up from the bottom)."""

    id: int
    x: float
    y: float
    seen: float  # when it was last detected
    conf: float  # the detector's confidence, averaged over frames
    det: InitVar[ScoredDetection]  # its first detection
    # How sure the model was of each side, [ALLY, ENEMY], summed over every
    # frame without fading: a unit never changes sides.
    side_votes: list[float] = field(default_factory=lambda: [0.0, 0.0])
    vx: float = 0.0  # tiles per second
    vy: float = 0.0
    hits: int = 1
    born: float = 0.0  # when it was first detected
    # True once matched to a card we just played here, so it's reported at
    # once without waiting for CONFIRM_HITS.
    confirmed: bool = False
    # The model's [2, units] scores for every unit on both sides on the
    # track's tile (ScoredDetection), summed over the frames it was
    # detected: with each older frame counting SCORE_FADE times the one
    # after it, and in full.
    scores: np.ndarray = field(init=False)
    total_scores: np.ndarray = field(init=False)
    units: Sequence[Unit] = field(init=False)  # the unit each score is for

    # How much each older frame's scores count against the frame after it,
    # when newer frames count more.
    SCORE_FADE = 0.9

    def __post_init__(self, det: ScoredDetection) -> None:
        self.units = det.units
        self.scores = det.scores.astype(np.float64)
        self.total_scores = det.scores.astype(np.float64)
        self._count_sides(det.scores)

    @property
    def unit(self) -> Unit:
        """The unit it most likely is, lately, with no unit favoured."""
        return self.best_unit()

    @property
    def ally(self) -> bool:
        """Whether it's ours, as best_side says."""
        return self.best_side() == ALLY

    def record(self, det: ScoredDetection) -> None:
        """Count one more frame's detection in its scores."""
        self.scores = self.SCORE_FADE * self.scores + det.scores
        self.total_scores += det.scores
        self._count_sides(det.scores)

    def confirm_ally(
        self,
        units: Collection[Unit],
        side_boost: float,
        unit_boost: float,
    ) -> None:
        """Seed this track from a card we just played here: report it at
        once and bias its side and unit scores toward the card's units."""
        self.confirmed = True
        self.side_votes[ALLY] += side_boost
        for i, unit in enumerate(self.units):
            if unit in units:
                self.scores[ALLY, i] += unit_boost
                self.total_scores[ALLY, i] += unit_boost

    def _count_sides(self, scores: np.ndarray) -> None:
        # Both sides' evidence, not only the side this frame chose.
        self.side_votes[ALLY] += float(scores[ALLY].max())
        self.side_votes[ENEMY] += float(scores[ENEMY].max())

    def best_side(self) -> int:
        """ALLY or ENEMY: the side the model has rated it on most, over
        every frame, counting how sure it was of each side in each."""
        if self.side_votes[ALLY] >= self.side_votes[ENEMY]:
            return ALLY
        return ENEMY

    def best_unit(
        self,
        side: int | None = None,
        favoured: Collection[Unit] = (),
        others: float = 1.0,
        recent: bool = True,
        *,
        weight: np.ndarray | None = None,
    ) -> Unit:
        """The unit it most likely is, from the model's scores for side
        (best_side if None) over every frame it was detected: newer frames
        counting more if recent, else all alike.

        favoured units count in full, and the rest at others times their
        score (0: never chosen), as UnitDetector does for one frame.
        Without favoured units, or when nothing it could be has any
        score, every unit counts in full."""
        summed = self.scores if recent else self.total_scores
        if side is None:
            side = self.best_side()
        rated = summed[side]
        if weight is None and favoured:
            weight = np.array(
                [1.0 if u in favoured else others for u in self.units]
            )
        if weight is not None and (weight * rated).any():
            rated = rated * weight
        return self.units[int(np.argmax(rated))]

    def detection(self, unit: Unit) -> UnitDetection:
        """It as a detection, as unit."""
        position = Position(
            self.conf,
            min(max(math.floor(self.x + 0.5), 0), COLS - 1),
            min(max(math.ceil(self.y - 0.5), 0), ROWS - 1),
        )
        return UnitDetection(unit, position)


class Tracker:
    """Tracks units across frames, ours and the opponent's together."""

    # Furthest a detection can be from where a unit is expected, in tiles.
    # The fastest units walk about 2 tiles a second.
    GATE = 2.5
    # The extra cost, in tiles, of matching a detection to a unit seen as
    # another one: a wrong name for a frame stays the same unit.
    RENAME_COST = 1.0
    # The extra cost of matching a detection to a unit seen on the other
    # side: a wrong side for a frame stays the same unit, but only when
    # it's close, so two units fighting each other aren't swapped.
    SIDE_COST = 2.0
    # How long a unit is kept, moved on at its speed, once it's no longer
    # detected, in seconds. Short, as a unit that died must not stay.
    MAX_COAST = 0.6
    # How much of the newest frame goes into the position, speed and
    # confidence (the rest is what came before).
    POSITION_WEIGHT = 0.7
    SPEED_WEIGHT = 0.4
    CONF_WEIGHT = 0.5
    # No unit is faster than this, in tiles per second.
    MAX_SPEED = 3.0

    def __init__(self) -> None:
        self.tracks: list[Track] = []
        self._next_id = 0
        self._last: float | None = None

    def reset(self) -> None:
        self.tracks = []
        self._next_id = 0
        self._last = None

    def step(
        self,
        detections: Sequence[ScoredDetection],
        sides: Sequence[int],
        now: float,
    ) -> list[tuple[Track, int]]:
        """Follow this frame's detections, each on the side (ALLY or
        ENEMY) at its index in sides, at time now (seconds). Returns the
        newly created ``(track, side)`` pairs."""
        dt = 0.0 if self._last is None else max(now - self._last, 0.0)
        self._last = now
        if dt > self.MAX_COAST:
            # No frames for longer than a unit is kept for (a pause): what
            # comes up where a unit was is a new one.
            self.tracks = []
        for track in self.tracks:
            track.x += track.vx * dt
            track.y += track.vy * dt

        matched_tracks: set[int] = set()
        matched_dets: set[int] = set()
        if self.tracks and detections:
            cost = self._costs(detections, sides)
            for t, d in zip(*linear_sum_assignment(cost), strict=True):
                if cost[t, d] < self.GATE + self.RENAME_COST:
                    self._match(self.tracks[t], detections[d], now)
                    matched_tracks.add(t)
                    matched_dets.add(d)

        self.tracks = [
            track
            for i, track in enumerate(self.tracks)
            if i in matched_tracks or now - track.seen <= self.MAX_COAST
        ]
        created: list[tuple[Track, int]] = []
        for i, det in enumerate(detections):
            if i not in matched_dets:
                track = self._new_track(det, now)
                self.tracks.append(track)
                created.append((track, sides[i]))
        return created

    def _costs(
        self, detections: Sequence[ScoredDetection], sides: Sequence[int]
    ) -> np.ndarray:
        """Each unit's cost of each detection: how far it is from where the
        unit is expected, more if named another unit or on the other side;
        an impossible match (out of reach) costs a lot."""
        impossible = 1e6
        cost = np.full((len(self.tracks), len(detections)), impossible)
        for t, track in enumerate(self.tracks):
            unit, side = track.unit, track.best_side()
            for d, det in enumerate(detections):
                distance = math.hypot(
                    det.foot_x - track.x,
                    det.foot_y - track.y,
                )
                if distance > self.GATE:
                    continue
                cost[t, d] = (
                    distance
                    + self.RENAME_COST * (det.unit != unit)
                    + self.SIDE_COST * (sides[d] != side)
                )
        return cost

    def _match(self, track: Track, det: ScoredDetection, now: float) -> None:
        x, y = det.foot_x, det.foot_y
        old_x, old_y = track.x, track.y
        track.x += self.POSITION_WEIGHT * (x - track.x)
        track.y += self.POSITION_WEIGHT * (y - track.y)
        since_seen = now - track.seen
        if since_seen > 0:
            # The speed from where it was expected to where it's seen,
            # added to the speed it was moving at.
            track.vx = self._clamp(
                track.vx + self.SPEED_WEIGHT * (x - old_x) / since_seen
            )
            track.vy = self._clamp(
                track.vy + self.SPEED_WEIGHT * (y - old_y) / since_seen
            )
        track.record(det)
        if track.unit.category == UnitCategory.BUILDING:
            track.vx = track.vy = 0.0
        track.conf += self.CONF_WEIGHT * (det.position.conf - track.conf)
        track.seen = now
        track.hits += 1

    def _clamp(self, speed: float) -> float:
        return min(max(speed, -self.MAX_SPEED), self.MAX_SPEED)

    def _new_track(self, det: ScoredDetection, now: float) -> Track:
        self._next_id += 1
        return Track(
            id=self._next_id,
            x=det.foot_x,
            y=det.foot_y,
            seen=now,
            born=now,
            conf=det.position.conf,
            det=det,
        )


@dataclass
class _ExpectedPlay:
    """A card of ours that just landed, waiting for its unit(s) to appear."""

    units: frozenset[Unit]
    tile_x: float
    tile_y: float
    expires: float
    remaining: int


class UnitTracker:
    """Tracks our units and the opponent's, and names them. Call ``reset``
    between battles.

    A unit is reported on the side it's been rated on most, and
    named from its scores over its frames (Track.best_unit): ours only from
    our deck's units, the opponent's in favour of their known cards'
    units (OpponentDeck.favour)."""

    # A unit is reported once it's been detected this many times, or at
    # once if detected this sure.
    CONFIRM_HITS = 2
    INSTANT_CONF = 0.7
    # How far from the tapped tile a newly detected ally can be and still
    # be attributed to a recent play (covers swarm spread and foot offset).
    PLAY_RADIUS = 3.0
    # Extra seconds past a unit's deploy_time that a landed play stays active
    # (longer for target_anywhere cards like Goblin Barrel and Miner that
    # travel before deploying).
    PLAY_WINDOW_MARGIN = 2.0
    TRAVEL_WINDOW_MARGIN = 3.5
    # Prior added to a newly detected ally matched to a recent play.
    PLAY_SIDE_BOOST = 1.5
    PLAY_UNIT_BOOST = 1.0

    def __init__(self, ally_units: Iterable[Unit]) -> None:
        self.ally_units = frozenset(ally_units)
        self.tracker = Tracker()
        self._plays: list[_ExpectedPlay] = []

    @property
    def tracks(self) -> list[Track]:
        return self.tracker.tracks

    def reset(self) -> None:
        self.tracker.reset()
        self._plays.clear()

    def record_play(
        self, card: "Card", tile_x: int, tile_y: int, now: float
    ) -> None:
        """Record that ``card`` just landed on ``(tile_x, tile_y)`` at time
        ``now`` (seconds), so newly detected allies nearby are confirmed
        immediately and biased toward the card's units."""
        if not card.units:
            return
        cards_data = game_data.data()["cards"]
        units_data = game_data.data()["units"]
        card_info = cards_data.get(card.name, {})
        summon_count = sum(
            summon["count"]
            for summon in card_info.get("summons", ())
            if summon.get("unit") in units_data
        )
        deploy_time = max(
            (
                units_data[unit.name].get("deploy_time") or 0.0
                for unit in card.units
                if unit.name in units_data
            ),
            default=1.0,
        )
        margin = (
            self.TRAVEL_WINDOW_MARGIN
            if card.target_anywhere
            else self.PLAY_WINDOW_MARGIN
        )
        self._plays.append(
            _ExpectedPlay(
                units=frozenset(card.units),
                tile_x=float(tile_x),
                tile_y=float(tile_y),
                expires=now + deploy_time + margin,
                remaining=summon_count or 1,
            )
        )

    def _apply_plays(
        self, created: Sequence[tuple[Track, int]], now: float
    ) -> None:
        self._plays = [
            play
            for play in self._plays
            if now <= play.expires and play.remaining > 0
        ]
        if not self._plays:
            return
        for track, side in created:
            if side != ALLY:
                continue
            best_play: _ExpectedPlay | None = None
            best_dist = self.PLAY_RADIUS
            for play in self._plays:
                if play.remaining <= 0:
                    continue
                dist = math.hypot(track.x - play.tile_x, track.y - play.tile_y)
                if dist <= best_dist:
                    best_dist = dist
                    best_play = play
            if best_play is not None:
                track.confirm_ally(
                    best_play.units,
                    self.PLAY_SIDE_BOOST,
                    self.PLAY_UNIT_BOOST,
                )
                best_play.remaining -= 1
        self._plays = [play for play in self._plays if play.remaining > 0]

    def update(
        self,
        allies: Sequence[ScoredDetection],
        enemies: Sequence[ScoredDetection],
        now: float,
        opponent: "OpponentDeck",
    ) -> tuple[list[UnitDetection], list[UnitDetection]]:
        """(allies, enemies) followed after this frame's detections at time
        now (seconds), the opponent's named in favour of their cards seen
        so far."""
        created = self.tracker.step(
            [*allies, *enemies],
            [ALLY] * len(allies) + [ENEMY] * len(enemies),
            now,
        )
        self._apply_plays(created, now)
        favoured, others = opponent.favour()
        weights: dict[tuple[int, int], np.ndarray | None] = {}
        out_allies: list[UnitDetection] = []
        out_enemies: list[UnitDetection] = []
        for track in self.tracks:
            if not self._reported(track):
                continue
            side = ALLY if track.ally else ENEMY
            key = (side, id(track.units))
            if key not in weights:
                wanted = self.ally_units if track.ally else favoured
                scale = 0.0 if track.ally else others
                weights[key] = (
                    np.array(
                        [1.0 if u in wanted else scale for u in track.units]
                    )
                    if wanted
                    else None
                )
            unit = track.best_unit(side, weight=weights[key])
            (out_allies if track.ally else out_enemies).append(
                track.detection(unit)
            )
        return out_allies, out_enemies

    def _reported(self, track: Track) -> bool:
        # Until it's matched, a track's conf is its first detection's.
        return (
            track.confirmed
            or track.hits >= self.CONFIRM_HITS
            or track.conf >= self.INSTANT_CONF
        )
