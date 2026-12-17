from __future__ import annotations

import base64
import binascii
from enum import StrEnum
from functools import lru_cache
from pathlib import Path
from typing import Self
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from pydantic import Field, SecretStr, ValidationError, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict
from sqlalchemy.engine import make_url


class AppMode(StrEnum):
    DEMO = "demo"
    LIVE = "live"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        # Secrets Docker : un fichier par variable, invisible de `docker inspect`.
        secrets_dir="/run/secrets" if Path("/run/secrets").is_dir() else None,
        extra="ignore",
        env_ignore_empty=True,
        # Sans cela, une erreur de configuration recopie des secrets dans les journaux.
        hide_input_in_errors=True,
    )

    app_mode: AppMode = AppMode.DEMO
    # Contient un mot de passe : jamais dans une représentation de l'objet.
    database_url: str = Field(
        default="postgresql+asyncpg://mgc:mgc@localhost:5432/mgc_demo", repr=False
    )
    # Remplace le mot de passe de DATABASE_URL, s'il est fourni à part.
    database_password: SecretStr | None = None
    public_origin: str = "http://localhost:8080"
    master_key: SecretStr | None = None
    timezone: str = "Europe/Paris"
    log_level: str = "INFO"

    session_idle_days: int = Field(default=30, ge=1, le=90)
    session_max_days: int = Field(default=90, ge=1, le=365)

    # Rythme de synchronisation. Les valeurs basses usent la batterie 12 V : voir docs/01.
    saic_poll_minutes: int = Field(default=15, ge=5, le=1440)
    saic_wake_hours: int = Field(default=24, ge=0, le=720)
    saic_refresh_cooldown_seconds: int = Field(default=120, ge=30)
    saic_takeover_pause_seconds: int = Field(default=900, ge=60)
    # Boîte de messages MG (démarrages, alertes). Ne réveille pas la voiture. 0 : désactivé.
    saic_message_poll_seconds: int = Field(default=60, ge=0, le=3600)
    saic_min_wake_voltage: float = 12.2
    saic_base_uri: str | None = None

    tank_capacity_l: float = Field(default=36.0, gt=0)
    # 0,04 selon trois projets sur quatre, 0,0345 (PSI x 2) selon le quatrième : voir docs/01.
    tyre_bar_per_unit: float = Field(default=0.04, ge=0.03, le=0.05)
    unlocked_alert_minutes: int = Field(default=15, ge=5)
    stale_after_hours: int = Field(default=48, ge=1)

    map_style_url: str = "https://tiles.openfreemap.org/styles/dark"
    # Prévision de température du chauffage programmé : la MG3 ne mesure pas l'extérieur.
    weather_url: str = "https://api.open-meteo.com/v1/forecast"
    # Interface compilée. Absente en développement, où Vite la sert.
    static_dir: Path | None = None

    # Anti-robot de la page de connexion. Actif si les deux clés sont présentes.
    turnstile_site_key: str | None = None
    turnstile_secret_key: SecretStr | None = None
    turnstile_verify_url: str = "https://challenges.cloudflare.com/turnstile/v0/siteverify"

    vapid_public_key: str | None = None
    vapid_private_key: SecretStr | None = None
    vapid_subject: str | None = None

    @field_validator("public_origin")
    @classmethod
    def _normalize_origin(cls, value: str) -> str:
        """Écrit l'adresse comme le navigateur l'enverra, sinon toute action serait refusée."""
        parts = urlsplit(value.strip())
        if parts.scheme not in ("http", "https") or not parts.hostname or parts.username:
            raise ValueError("adresse attendue sous la forme https://mg.exemple.fr")
        if parts.path.strip("/") or parts.query or parts.fragment:
            raise ValueError("adresse attendue sans chemin, par exemple https://mg.exemple.fr")
        default = {"http": 80, "https": 443}[parts.scheme]
        port = "" if parts.port in (None, default) else f":{parts.port}"
        host = f"[{parts.hostname}]" if ":" in parts.hostname else parts.hostname
        return f"{parts.scheme}://{host}{port}"

    @field_validator("saic_message_poll_seconds")
    @classmethod
    def _reasonable_pace(cls, value: int) -> int:
        if 0 < value < 30:
            raise ValueError("au moins 30 secondes, ou 0 pour désactiver")
        return value

    @field_validator("timezone")
    @classmethod
    def _known_timezone(cls, value: str) -> str:
        try:
            ZoneInfo(value)
        except (ZoneInfoNotFoundError, ValueError) as exc:
            raise ValueError("fuseau inconnu, par exemple Europe/Paris") from exc
        return value

    @model_validator(mode="after")
    def _apply_database_password(self) -> Self:
        if self.database_password is not None:
            url = make_url(self.database_url).set(
                password=self.database_password.get_secret_value().strip()
            )
            self.database_url = url.render_as_string(hide_password=False)
            self.database_password = None
        return self

    @field_validator("saic_base_uri")
    @classmethod
    def _encrypted_gateway(cls, value: str | None) -> str | None:
        if value is None or value.startswith("https://"):
            return value
        if urlsplit(value).hostname in ("localhost", "127.0.0.1"):
            return value
        raise ValueError("adresse https attendue : vos identifiants MG y sont envoyés")

    @model_validator(mode="after")
    def _check_live_requirements(self) -> Self:
        if self.app_mode is AppMode.LIVE:
            if self.master_key is None:
                raise ValueError("MASTER_KEY est obligatoire en mode live (mgc gen-keys)")
            if not self.cookie_secure and not self.is_local:
                raise ValueError("PUBLIC_ORIGIN doit être en https en mode live")
        if self.master_key is not None:
            _ = self.master_key_bytes
        return self

    @model_validator(mode="after")
    def _check_turnstile(self) -> Self:
        # Une seule clé : la page afficherait un contrôle que personne ne vérifie, ou l'inverse.
        if bool(self.turnstile_site_key) != bool(self.turnstile_secret_key):
            raise ValueError("TURNSTILE_SITE_KEY et TURNSTILE_SECRET_KEY vont ensemble")
        return self

    @property
    def master_key_bytes(self) -> bytes:
        if self.master_key is None:
            raise ValueError("MASTER_KEY absente")
        try:
            # Le « = » final se perd facilement au copier-coller : il est rétabli.
            encoded = self.master_key.get_secret_value().rstrip("=")
            raw = base64.urlsafe_b64decode(encoded + "=" * (-len(encoded) % 4))
        except (binascii.Error, ValueError) as exc:
            raise ValueError("MASTER_KEY n'est pas en base64") from exc
        if len(raw) != 32:
            raise ValueError("MASTER_KEY doit faire 32 octets")
        return raw

    @property
    def cookie_secure(self) -> bool:
        return self.public_origin.startswith("https://")

    @property
    def is_local(self) -> bool:
        return urlsplit(self.public_origin).hostname in ("localhost", "127.0.0.1", "::1")

    @property
    def is_demo(self) -> bool:
        return self.app_mode is AppMode.DEMO

    @property
    def push_enabled(self) -> bool:
        return bool(self.vapid_public_key and self.vapid_private_key and self.vapid_subject)

    @property
    def tz(self) -> ZoneInfo:
        return ZoneInfo(self.timezone)


@lru_cache
def get_settings() -> Settings:
    """Configuration du processus. Une erreur l'arrête avec un message lisible."""
    try:
        return Settings()
    except ValidationError as exc:
        reasons = [
            " ".join([*(str(part).upper() for part in error["loc"]), error["msg"]])
            for error in exc.errors(include_input=False, include_context=False)
        ]
        raise SystemExit("Configuration invalide : " + " ; ".join(reasons)) from None
