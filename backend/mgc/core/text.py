"""Textes reçus de l'extérieur."""

from __future__ import annotations

from typing import Annotated

from pydantic import AfterValidator, SecretStr


def _storable(value: str) -> str:
    """Refuse ce que PostgreSQL ou Argon2 ne savent pas traiter, au lieu d'échouer plus loin."""
    if "\x00" in value or any("\ud800" <= char <= "\udfff" for char in value):
        raise ValueError("caractère interdit")
    return value


def _storable_secret(value: SecretStr) -> SecretStr:
    _storable(value.get_secret_value())
    return value


CleanText = Annotated[str, AfterValidator(_storable)]
CleanSecret = Annotated[SecretStr, AfterValidator(_storable_secret)]
