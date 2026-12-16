"""Alertes tirées de l'état du véhicule, avec un seuil de retour pour ne pas les répéter."""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from typing import Any

_TYRES = {
    "tyre_front_left_bar": "avant gauche",
    "tyre_front_right_bar": "avant droit",
    "tyre_rear_left_bar": "arrière gauche",
    "tyre_rear_right_bar": "arrière droit",
}


@dataclass(frozen=True)
class Rule:
    key: str
    field: str
    raise_at: float
    clear_at: float
    title: str
    body: str


def _number(value: float) -> str:
    return f"{value:g}".replace(".", ",")


RULES = (
    Rule("fuel_low", "fuel_pct", 10, 15, "Carburant bas", "Il reste {value} % dans le réservoir."),
    Rule(
        "aux_battery_low",
        "aux_battery_v",
        12.0,
        12.3,
        "Batterie 12 V faible",
        "La tension est de {value} V. Roulez un moment pour la recharger.",
    ),
    *(
        Rule(
            f"{field}_low",
            field,
            1.9,
            2.1,
            "Pression de pneu basse",
            f"Le pneu {label} est à {{value}} bar.",
        )
        for field, label in _TYRES.items()
    ),
)


def evaluate(
    values: Mapping[str, Any], active: Iterable[str]
) -> tuple[list[tuple[str, str]], list[str]]:
    """Renvoie les nouvelles alertes (titre, texte) et la liste des alertes actives."""
    still_active = set(active)
    raised = []
    for rule in RULES:
        value = values.get(rule.field)
        if value is None:
            continue
        if value >= rule.clear_at:
            still_active.discard(rule.key)
        elif value <= rule.raise_at and rule.key not in still_active:
            still_active.add(rule.key)
            raised.append((rule.title, rule.body.format(value=_number(value))))
    return raised, sorted(still_active)
