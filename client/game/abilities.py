from dataclasses import dataclass
import random


@dataclass(frozen=True)
class Ability:
    id: str
    name: str
    desc: str
    color: tuple[float, float, float, float]
    tag: str


class AbilitySystem:

    CATALOG: dict[str, Ability] = {
        "nitro": Ability(
            id="nitro",
            name="НИТРО",
            desc="Резкий разгон на любой передаче,\nбыстро нагревает мотор",
            color=(0.15, 0.65, 1.0, 1.0),
            tag="N2O",
        ),
        "coolant": Ability(
            id="coolant",
            name="ОХЛАЖДЕНИЕ",
            desc="Сбрасывает нагрев в 0\nи защищает от нагрева 3 сек",
            color=(0.35, 0.95, 0.90, 1.0),
            tag="ICE",
        ),
        "pitstop": Ability(
            id="pitstop",
            name="ПИТСТОП",
            desc="Мгновенный возврат на трассу\nпосле вылета",
            color=(0.25, 0.90, 0.35, 1.0),
            tag="PIT",
        ),
        "spikes": Ability(
            id="spikes",
            name="ШИПОВАННАЯ РЕЗИНА",
            desc="Защита от выталкивания\nи нейтрализация масла",
            color=(0.95, 0.80, 0.15, 1.0),
            tag="SPK",
        ),
        "oil": Ability(
            id="oil",
            name="БОЧКА С МАСЛОМ",
            desc="Разливает масло на 5 сек,\nлишая врага управления",
            color=(0.75, 0.30, 0.95, 1.0),
            tag="OIL",
        ),
        "jump": Ability(
            id="jump",
            name="ПРЫЖОК",
            desc="Подбрасывает машину вверх\nбез потери скорости",
            color=(1.0, 0.50, 0.15, 1.0),
            tag="JMP",
        ),
    }

    def __init__(self) -> None:
        self.current_choices: list[Ability] = []
        self.equipped: Ability | None = None
        self.is_used: bool = False
        self.last_offered_lap: int = -1

    def roll_choices_for_lap(self, lap: int) -> list[Ability]:
        if lap == self.last_offered_lap:
            return self.current_choices
        self.last_offered_lap = lap
        self.current_choices = random.sample(list(self.CATALOG.values()), 2)
        return self.current_choices

    def equip_by_index(self, index: int) -> Ability | None:
        if not (0 <= index < len(self.current_choices)):
            return None
        self.equipped = self.current_choices[index]
        self.is_used = False
        self.current_choices = []
        return self.equipped

    def consume(self) -> Ability | None:
        if self.equipped is None or self.is_used:
            return None
        self.is_used = True
        return self.equipped

    def reset(self) -> None:
        self.current_choices = []
        self.equipped = None
        self.is_used = False
        self.last_offered_lap = -1
