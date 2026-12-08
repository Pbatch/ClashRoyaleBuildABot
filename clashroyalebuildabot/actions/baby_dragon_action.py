import math

from clashroyalebuildabot.actions.generic.action import Action
from clashroyalebuildabot.game.cards import Cards
from clashroyalebuildabot.game.state import State


class BabyDragonAction(Action):
    CARD = Cards.BABY_DRAGON

    def calculate_score(self, state: State) -> list[float]:
        in_range = False
        for det in state.enemies:
            distance = math.hypot(
                det.position.tile_x - self.tile_x,
                det.position.tile_y - self.tile_y,
            )
            if distance < 5:
                return [0]
            if 5 < distance < 6:
                in_range = True
        return [1] if in_range else [0]
