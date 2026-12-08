import os
from collections.abc import Sequence

import numpy as np

from clashroyalebuildabot.constants.device_screen import (
    N_HEIGHT_TILES,
    N_WIDE_TILES,
    TOWER_TILES,
)
from clashroyalebuildabot.constants.paths import MODELS_DIR
from clashroyalebuildabot.constants.screenshot import (
    SCREENSHOT_HEIGHT,
    SCREENSHOT_WIDTH,
    UNIT_VIEW_BOX,
)
from clashroyalebuildabot.detectors import openvino_model
from clashroyalebuildabot.detectors.opponent_deck import OpponentDeck
from clashroyalebuildabot.detectors.unit_tracker import ScoredDetection
from clashroyalebuildabot.game.cards import Card
from clashroyalebuildabot.game.towers import Towers
from clashroyalebuildabot.game.units import (
    Position,
    Transport,
    Unit,
    UnitCategory,
    Units,
)

MODEL_PATH = os.path.join(MODELS_DIR, "units_tiles.xml")

# The units the model knows, in the order of its channels: unit i is
# channels 2 * i (ours) and 2 * i + 1 (the enemy's). Only ever append, so
# a model trained on a shorter list still reads as the units it knows.
DETECTOR_UNITS = [
    Units.ARCHER,
    Units.ARCHER_QUEEN,
    Units.BALLOON,
    Units.BANDIT,
    Units.BARBARIAN,
    Units.BARBARIAN_HUT,
    Units.BAT,
    Units.BATTLE_HEALER,
    Units.BATTLE_RAM,
    Units.BOMB_TOWER,
    Units.BOMBER,
    Units.BOWLER,
    Units.BRAWLER,
    Units.CANNON,
    Units.CANNON_CART,
    Units.DARK_PRINCE,
    Units.DART_GOBLIN,
    Units.ELECTRO_DRAGON,
    Units.ELECTRO_GIANT,
    Units.ELECTRO_SPIRIT,
    Units.ELECTRO_WIZARD,
    Units.ELITE_BARBARIAN,
    Units.ELIXIR_COLLECTOR,
    Units.ELIXIR_GOLEM_LARGE,
    Units.ELIXIR_GOLEM_MEDIUM,
    Units.ELIXIR_GOLEM_SMALL,
    Units.EXECUTIONER,
    Units.FIRE_SPIRIT,
    Units.FIRECRACKER,
    Units.FISHERMAN,
    Units.FLYING_MACHINE,
    Units.FURNACE,
    Units.GIANT,
    Units.GIANT_SKELETON,
    Units.GIANT_SNOWBALL,
    Units.GOBLIN,
    Units.GOBLIN_CAGE,
    Units.GOBLIN_DRILL,
    Units.GOBLIN_HUT,
    Units.GOLDEN_KNIGHT,
    Units.GOLEM,
    Units.GOLEMITE,
    Units.GUARD,
    Units.HEAL_SPIRIT,
    Units.HOG,
    Units.HOG_RIDER,
    Units.BABY_DRAGON,
    Units.HUNTER,
    Units.ICE_GOLEM,
    Units.ICE_SPIRIT,
    Units.ICE_WIZARD,
    Units.INFERNO_DRAGON,
    Units.INFERNO_TOWER,
    Units.KNIGHT,
    Units.LAVA_HOUND,
    Units.LAVA_PUP,
    Units.LITTLE_PRINCE,
    Units.LUMBERJACK,
    Units.MAGIC_ARCHER,
    Units.MEGA_KNIGHT,
    Units.MEGA_MINION,
    Units.MIGHTY_MINER,
    Units.MINER,
    Units.MINION,
    Units.MINIPEKKA,
    Units.MONK,
    Units.MORTAR,
    Units.MOTHER_WITCH,
    Units.MUSKETEER,
    Units.NIGHT_WITCH,
    Units.PEKKA,
    Units.PHOENIX_EGG,
    Units.PHOENIX_LARGE,
    Units.PHOENIX_SMALL,
    Units.PRINCE,
    Units.PRINCESS,
    Units.RAM_RIDER,
    Units.RASCAL_BOY,
    Units.RASCAL_GIRL,
    Units.ROYAL_GHOST,
    Units.ROYAL_GIANT,
    Units.ROYAL_GUARDIAN,
    Units.ROYAL_HOG,
    Units.ROYAL_RECRUIT,
    Units.SKELETON,
    Units.SKELETON_DRAGON,
    Units.SKELETON_KING,
    Units.SPARKY,
    Units.SPEAR_GOBLIN,
    Units.TESLA,
    Units.TOMBSTONE,
    Units.VALKYRIE,
    Units.WALL_BREAKER,
    Units.WITCH,
    Units.WIZARD,
    Units.X_BOW,
    Units.ZAPPY,
    # Added 2026-11-25.
    Units.BERSERKER,
    Units.BOSS_BANDIT,
    Units.GOBLIN_DEMOLISHER,
    Units.GOBLIN_GIANT,
    Units.GOBLIN_MACHINE,
    Units.GOBLINSTEIN,
    Units.GOBLINSTEIN_DOCTOR,
    Units.RUNE_GIANT,
    Units.SKELETON_BARREL,
    Units.SPIRIT_EMPRESS,
    Units.SPIRIT_EMPRESS_MOUNTED,
    Units.SUSPICIOUS_BUSH,
    Units.BOMB,
]

# Ground units that can still end up on a tower's tiles: a balloon's bomb
# falls where it dies, and so does a phoenix's egg.
CAN_LAND_ON_TOWERS = frozenset({Units.BOMB.name, Units.PHOENIX_EGG.name})


def blocked_by_towers(unit: Unit) -> bool:
    """Whether a standing tower keeps this unit off its tiles: ground
    troops walk around it and buildings can't be placed on it. Flyers and
    projectiles pass over."""
    if unit.name in CAN_LAND_ON_TOWERS:
        return False
    return (
        unit.transport == Transport.GROUND
        or unit.category == UnitCategory.BUILDING
    )


# The river's rows, and the tiles of the two bridges across it (the game's
# bridges span x 2.5-4.5 and 13.5-15.5, so a unit on one stands on these).
RIVER_ROWS = (N_HEIGHT_TILES, N_HEIGHT_TILES + 1)
BRIDGE_COLS = frozenset({2, 3, 4, 13, 14, 15})
# The units that jump the river (JumpEnabled in the game's logic files),
# seen over the water mid-jump. "hog" is the Mother Witch's cursed hog.
JUMPS_RIVER = frozenset(
    unit.name
    for unit in (
        Units.DARK_PRINCE,
        Units.HOG,
        Units.HOG_RIDER,
        Units.PRINCE,
        Units.RAM_RIDER,
        Units.ROYAL_HOG,
    )
)


def blocked_by_river(unit: Unit) -> bool:
    """Whether the river keeps this unit off its water: what a tower keeps
    off its tiles (see blocked_by_towers), but the units that jump it."""
    return blocked_by_towers(unit) and unit.name not in JUMPS_RIVER


class UnitDetector:
    """Finds the units on the battlefield, as the tiles they stand on.

    One model reads the arena as a grid of cells over its 18 x 32 tiles:
    1 per tile, or SUB x SUB (half tiles at 2), going by its output's size.
    For each cell it gives the chance that a unit of each kind and side
    stands there: a [2 * len(DETECTOR_UNITS), 32 * SUB, 18 * SUB] map,
    rows from the top ("tile_probs").

    It also gives foot offsets ("foot_offsets", [2, rows, cols]: where
    each cell's unit stands, as row and column from the cell's top-left
    corner, in cells). Decoding moves every cell above OFFSET_CONF to its
    foot, and within each side and transport layer (ground/buildings vs
    air), best first, a foot within MERGE_RADIUS tiles of one already kept
    is the same unit. The unit is reported on its foot's tile. So the cell
    beside a unit whose foot is near a cell edge—or a second class firing
    on the same ambiguous unit—merges into it, while a swarm's members
    (each on its own foot) and an air unit flying over a ground unit stay
    apart.

    Our units can only come from our deck, so an ally is named from the
    deck's units alone (see name_allies): the model only has to see that
    one of ours is there, not which. The opponent's units are named the
    same way from the cards of theirs seen so far (see name_enemies and
    OpponentDeck), favoured until their deck is complete, then only those.

    Nothing that walks or is built can stand on a standing tower, so the
    cells under each tower (TOWER_TILES) are cleared on those units'
    channels until it falls (see clear_blocked): an X-Bow the model sees
    in a tower's sprite isn't reported. The river's water, off the
    bridges, is cleared the same way, but for the units that jump it (see
    blocked_by_river). A foot that lands on a cleared tile is dropped too.

    There's no box: a detection is a unit on a tile.
    """

    # Foot decoding: both chosen on synthetic val (Nov 2026).
    OFFSET_CONF = 0.4
    MERGE_RADIUS = 0.6  # tiles
    # Minimum score a favoured unit must have on a cell before an out-of-deck
    # channel's higher score is promoted onto it: keeps spurious out-of-deck
    # activations from turning into high-confidence deck detections.
    RENAME_FLOOR = 0.05
    # Crop (left, top, right, bottom) of the 368x652 screenshot fed to the
    # model: 480x352 (15x11 stride-32 cells).
    VIEW_BOX = UNIT_VIEW_BOX
    ROWS, COLS = 32, 18
    OFFSETS = "foot_offsets"

    def __init__(
        self, cards: Sequence[Card], model_path: str = MODEL_PATH
    ) -> None:
        self.model = openvino_model.load(model_path)
        left, top, right, bottom = self.view_box()
        if self.model.input_size != (bottom - top, right - left):
            raise ValueError(
                f"{model_path} takes {self.model.input_size} images, not "
                f"the {(bottom - top, right - left)} unit view"
            )
        # The units this model knows: the first n of DETECTOR_UNITS, as
        # one trained before units were appended knows fewer.
        _, channels, rows, cols = self.model.output_shape
        if (
            not isinstance(channels, int)
            or channels % 2
            or not (0 < channels <= 2 * len(DETECTOR_UNITS))
        ):
            raise ValueError(
                f"{model_path} gives {channels} channels, not an ally and "
                f"an enemy channel for up to {len(DETECTOR_UNITS)} units"
            )
        if (
            not isinstance(rows, int)
            or rows % self.ROWS
            or cols != rows // self.ROWS * self.COLS
        ):
            raise ValueError(
                f"{model_path} gives a {rows} x {cols} grid, not cells "
                f"over the {self.ROWS} x {self.COLS} tiles"
            )
        # Cells per tile along each axis.
        self.sub = rows // self.ROWS
        offsets_shape = self.model.output_shapes.get(self.OFFSETS)
        if offsets_shape is None or offsets_shape[1:] != (2, rows, cols):
            raise ValueError(
                f"{model_path} doesn't give [N, 2, {rows}, {cols}] "
                f"{self.OFFSETS!r} outputs"
            )
        self.units = DETECTOR_UNITS[: channels // 2]
        self._unit_index = {unit: i for i, unit in enumerate(self.units)}
        self._blocked_cache: dict[tuple[str, ...], np.ndarray] = {}
        self._blocked_sub_cache: dict[
            tuple[tuple[str, ...], int], np.ndarray
        ] = {}
        # The indices of the units our cards can put on the battlefield,
        # spawned units included (a witch's skeletons).
        deck = {unit.name for card in cards for unit in card.units}
        self.deck_units = np.array(
            [i for i, unit in enumerate(self.units) if unit.name in deck],
            dtype=np.int64,
        )
        # Per tower, the [C, ROWS, COLS] tiles a standing tower clears: its
        # tiles, on both sides' channels of every unit it blocks.
        blocked = np.repeat(
            [blocked_by_towers(unit) for unit in self.units], 2
        )
        self.tower_masks: dict[str, np.ndarray] = {}
        for name, (x0, y0, x1, y1) in TOWER_TILES.items():
            mask = np.zeros((channels, self.ROWS, self.COLS), dtype=bool)
            rows_ = slice(self.ROWS - 1 - y1, self.ROWS - y0)  # model rows
            mask[blocked, rows_, x0 : x1 + 1] = True
            self.tower_masks[name] = mask
        # The water: the river's rows off the bridges, on the channels of
        # every unit that can't cross it but by a bridge.
        swims = np.repeat([blocked_by_river(unit) for unit in self.units], 2)
        water = np.zeros((self.ROWS, self.COLS), dtype=bool)
        for y in RIVER_ROWS:
            water[self.ROWS - 1 - y] = [
                x not in BRIDGE_COLS for x in range(N_WIDE_TILES)
            ]
        self.river_mask = swims[:, None, None] & water
        # Which detections compete for the same foot in _feet(): same side
        # and transport layer (ground/building vs air). Non-colliding
        # entities (bombs, phoenix eggs, projectiles) only merge with
        # themselves so they don't suppress units underneath them.
        foot_groups: list[int] = []
        for i, unit in enumerate(self.units):
            for side in (0, 1):
                if blocked_by_towers(unit):
                    foot_groups.append(side)
                elif unit.transport == Transport.AIR:
                    foot_groups.append(2 + side)
                else:
                    foot_groups.append(4 + 2 * i + side)
        self._foot_groups = np.array(foot_groups, dtype=np.int64)

    @classmethod
    def view_box(cls) -> tuple[int, int, int, int]:
        """The screenshot crop (left, top, right, bottom) the model reads."""
        return cls.VIEW_BOX

    @staticmethod
    def _name_from(
        side: np.ndarray,
        favoured: np.ndarray,
        others: float,
        min_score: float = 0.0,
    ) -> np.ndarray:
        """One side's [units, rows, cols] probabilities, renamed in favour
        of the units at indices favoured.

        On each cell, the strongest channel, whatever unit it's for, is the
        chance that a unit of this side stands there. Which unit it is goes
        by the model's ratings, with every unit that isn't favoured rated
        at others times its own (0: never named). The winner gets that
        chance, if it's more than its own and its own rating is at least
        min_score (so a spurious out-of-deck activation isn't promoted onto
        an unrelated deck unit), and the other units' channels that aren't
        favoured are cleared there. Each favoured unit keeps its own
        channel, so two different units on neighbouring cells stay apart."""
        weight = np.full(len(side), others, dtype=side.dtype)
        weight[favoured] = 1
        if others > 0:
            best = np.argmax(side * weight[:, None, None], axis=0)
        else:  # only the favoured can win
            best = favoured[np.argmax(side[favoured], axis=0)]
        named = np.zeros_like(side)
        named[favoured] = side[favoured]
        rows, cols = np.indices(best.shape)
        best_scores = side[best, rows, cols]
        named[best, rows, cols] = np.where(
            best_scores >= min_score,
            np.maximum(best_scores, side.max(axis=0)),
            best_scores,
        )
        return named

    def name_allies(self, probs: np.ndarray) -> np.ndarray:
        """The model's probabilities with every ally named from our deck
        (see _name_from). With no deck units the model knows, nothing
        changes."""
        if not self.deck_units.size:
            return probs
        out = probs.copy()
        out[0::2] = self._name_from(
            probs[0::2], self.deck_units, 0.0, self.RENAME_FLOOR
        )
        return out

    def name_enemies(
        self, probs: np.ndarray, opponent: OpponentDeck | None
    ) -> np.ndarray:
        """The model's probabilities with enemies named in favour of the
        opponent's known cards (see _name_from and OpponentDeck.favour):
        a unit from a card of theirs not seen yet has to rate twice as
        high as every unit their known cards make. Once their deck is
        complete, enemies are named only from it. The tracker names them
        again from their scores over every frame (UnitTracker)."""
        if opponent is None:
            return probs
        possible, others = opponent.favour()
        known = np.array(
            [
                self._unit_index[unit]
                for unit in possible
                if unit in self._unit_index
            ],
            dtype=np.int64,
        )
        if not known.size:
            return probs
        out = probs.copy()
        out[1::2] = self._name_from(
            probs[1::2], known, others, self.RENAME_FLOOR
        )
        return out

    def blocked_tiles(self, towers: Towers | None) -> np.ndarray:
        """[C, ROWS, COLS]: where each channel's unit can't be, on tiles:
        on a standing tower's tiles (see blocked_by_towers), or in the
        river off the bridges (see blocked_by_river). A tower not read yet
        counts as standing; once destroyed, units can walk over its ruins.
        With no towers given, all six stand."""
        standing = tuple(
            name
            for name, tower in (towers or Towers()).items()
            if tower.hp != 0
        )
        cached = self._blocked_cache.get(standing)
        if cached is None:
            cached = np.logical_or.reduce(
                [self.river_mask, *(self.tower_masks[n] for n in standing)]
            )
            self._blocked_cache[standing] = cached
        return cached

    def clear_blocked(
        self, probs: np.ndarray, towers: Towers | None
    ) -> np.ndarray:
        """The model's probabilities, on a grid of any number of cells per
        tile, with the units that can't be where they're seen cleared
        there (see blocked_tiles)."""
        sub = probs.shape[1] // self.ROWS
        standing = tuple(
            name
            for name, tower in (towers or Towers()).items()
            if tower.hp != 0
        )
        key = (standing, sub)
        mask = self._blocked_sub_cache.get(key)
        if mask is None:
            mask = self.blocked_tiles(towers)
            if sub > 1:
                mask = mask.repeat(sub, axis=1).repeat(sub, axis=2)
            self._blocked_sub_cache[key] = mask
        return np.where(mask, 0, probs).astype(probs.dtype, copy=False)

    def _feet(
        self,
        probs: np.ndarray,
        offsets: np.ndarray,
        blocked: np.ndarray | None = None,
    ) -> list[tuple[int, int, int, int, int, float, float]]:
        """(channel, cell row, cell column, tile row, tile column, foot row,
        foot column) of every unit found by its foot (see the class
        docstring): the cell is the best scoring one that pointed at it, the
        tile is its foot's, and (foot row, foot column) are continuous tile
        coordinates from the grid's top-left."""
        sub = probs.shape[1] // self.ROWS
        channels, rows, cols = np.nonzero(probs >= self.OFFSET_CONF)
        scores = probs[channels, rows, cols]
        groups = self._foot_groups[channels]
        # Feet in tiles, as (row, column) from the grid's top-left.
        feet = (
            np.stack([rows, cols], axis=1)
            + offsets[:, rows, cols].T.astype(np.float64)
        ) / sub
        found = []
        kept: list[np.ndarray] = []
        current_group = -1
        for k in np.lexsort((-scores, groups)):
            g = int(groups[k])
            if g != current_group:
                current_group, kept = g, []
            foot = feet[k]
            tile_row = int(np.clip(np.floor(foot[0]), 0, self.ROWS - 1))
            tile_col = int(np.clip(np.floor(foot[1]), 0, self.COLS - 1))
            channel = int(channels[k])
            if blocked is not None and blocked[channel, tile_row, tile_col]:
                continue
            if any(
                np.hypot(*(foot - other)) < self.MERGE_RADIUS for other in kept
            ):
                continue
            kept.append(foot)
            found.append(
                (
                    channel,
                    int(rows[k]),
                    int(cols[k]),
                    tile_row,
                    tile_col,
                    float(foot[0]),
                    float(foot[1]),
                )
            )
        return found

    def decode(
        self,
        probs: np.ndarray,
        offsets: np.ndarray,
        opponent: OpponentDeck | None = None,
        towers: Towers | None = None,
    ) -> tuple[list[ScoredDetection], list[ScoredDetection]]:
        """Detections from the model's [C, rows, cols] probabilities and
        [2, rows, cols] foot offsets: (allies, enemies) lists of
        ScoredDetection, with nothing that walks or is built on a standing
        tower or in the river (see clear_blocked), enemies named in favour
        of the opponent's cards seen so far, if given, each with the
        model's scores for every unit on both sides on its cell, before
        naming."""
        # Cleared before naming, so an X-Bow on a tower isn't renamed as
        # one of the deck's units either.
        probs = raw = self.clear_blocked(probs, towers)
        probs = self.name_enemies(self.name_allies(probs), opponent)
        blocked = self.blocked_tiles(towers)
        found = self._feet(probs, offsets, blocked)
        allies: list[ScoredDetection] = []
        enemies: list[ScoredDetection] = []
        for channel, row, col, tile_row, tile_col, foot_row, foot_col in found:
            position = Position(
                float(probs[channel, row, col]),
                tile_col,
                self.ROWS - 1 - tile_row,  # the bot counts up from the bottom
            )
            detection = ScoredDetection(
                self.units[channel // 2],
                position,
                scores=np.stack((raw[0::2, row, col], raw[1::2, row, col])),
                units=self.units,
                x=foot_col - 0.5,
                y=self.ROWS - 0.5 - foot_row,
            )
            (enemies if channel % 2 else allies).append(detection)
        return allies, enemies

    def run(
        self,
        image: np.ndarray,
        opponent: OpponentDeck | None = None,
        towers: Towers | None = None,
    ) -> tuple[list[ScoredDetection], list[ScoredDetection]]:
        if image.shape[:2] != (SCREENSHOT_HEIGHT, SCREENSHOT_WIDTH):
            raise ValueError(
                f"Expected a {SCREENSHOT_WIDTH}x{SCREENSHOT_HEIGHT} "
                f"screenshot, got {image.shape[1]}x{image.shape[0]}"
            )
        left, top, right, bottom = self.view_box()
        view = np.ascontiguousarray(image[None, top:bottom, left:right])
        outputs = self.model.run_all(view)
        probs = outputs[self.model.output_name][0]
        offsets = outputs[self.OFFSETS][0]
        return self.decode(probs, offsets, opponent, towers)
