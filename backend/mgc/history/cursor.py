"""Position dans le journal.

Deux entrées peuvent porter la même date, comme un plein et le trajet où il est détecté. La date
seule ne suffit donc pas à reprendre la lecture sans en perdre une.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Any, Literal

from sqlalchemy import ColumnElement, and_, or_

from mgc.core.errors import AppError

Kind = Literal["trip", "command", "event"]
# À date égale, ordre d'affichage.
RANKS: dict[str, int] = {"trip": 0, "command": 1, "event": 2}


class InvalidCursor(AppError):
    status_code = 422
    code = "invalid_input"
    message = "Cette page de l'historique n'existe pas."


@dataclass(frozen=True)
class Cursor:
    at: datetime
    kind: str
    key: str

    def __str__(self) -> str:
        return f"{self.at.isoformat()}~{self.kind}~{self.key}"

    @classmethod
    def parse(cls, text: str) -> Cursor:
        try:
            at, kind, key = text.split("~")
            moment = datetime.fromisoformat(at)
            if kind not in RANKS or moment.tzinfo is None or not key:
                raise ValueError
            if kind != "command" and not (key.isdecimal() and int(key) < 2**63):
                raise ValueError
        except ValueError as exc:
            raise InvalidCursor from exc
        return cls(moment, kind, key)

    def older(self, kind: Kind, at: Any, key: Any, cast: type) -> ColumnElement[bool]:
        """Condition SQL : les entrées de ce type qui viennent après le curseur."""
        if RANKS[kind] < RANKS[self.kind]:
            return at < self.at  # type: ignore[no-any-return]
        if RANKS[kind] > RANKS[self.kind]:
            return at <= self.at  # type: ignore[no-any-return]
        try:
            value = cast(self.key)
        except ValueError as exc:
            raise InvalidCursor from exc
        return or_(at < self.at, and_(at == self.at, key < value))
