"""Administration : `mgc migrate`, `create-user`, `disable-2fa`, `gen-keys` et `saic-probe`."""

from __future__ import annotations

import argparse
import asyncio
import base64
import getpass
import json
import secrets
import sys
from dataclasses import asdict, is_dataclass
from pathlib import Path
from typing import Any

from alembic import command as alembic
from alembic.config import Config
from sqlalchemy import delete, select, text
from sqlalchemy.engine import make_url

from mgc.core.config import get_settings
from mgc.core.crypto import generate_master_key
from mgc.core.db import build_engine, build_session_factory

_PRIVATE_FIELDS = frozenset(
    {"vin", "wayPoint", "name", "subAccountList", "bindTime", "userAccount", "userName"}
)


def alembic_config() -> Config:
    root = Path(__file__).resolve().parent
    config = Config()
    config.set_main_option("script_location", str(root / "migrations"))
    return config


async def _ensure_database() -> None:
    """Crée la base du mode courant si elle n'existe pas encore."""
    url = make_url(get_settings().database_url)
    engine = build_engine(url.set(database="postgres").render_as_string(hide_password=False))
    try:
        async with engine.connect() as connection:
            await connection.execution_options(isolation_level="AUTOCOMMIT")
            exists = await connection.scalar(
                text("SELECT 1 FROM pg_database WHERE datname = :name"), {"name": url.database}
            )
            if not exists:
                quoted = engine.dialect.identifier_preparer.quote(url.database or "")
                await connection.execute(text(f"CREATE DATABASE {quoted}"))
                print(f"Base {url.database} créée.")
    finally:
        await engine.dispose()


def migrate() -> None:
    asyncio.run(_ensure_database())
    alembic.upgrade(alembic_config(), "head")


async def _create_user(email: str, password: str) -> None:
    from mgc.auth.models import User, UserSession
    from mgc.auth.service import hash_password, normalize_email
    from mgc.notifications.models import PushSubscription

    engine = build_engine(get_settings().database_url)
    try:
        async with build_session_factory(engine)() as db:
            email = normalize_email(email)
            user = await db.scalar(select(User).where(User.email == email))
            created = user is None
            if user is None:
                user = User(email=email)
                db.add(user)
            user.password_hash = hash_password(password)
            if not created:
                # Un appareil perdu ne doit plus rien recevoir non plus.
                await db.execute(delete(UserSession).where(UserSession.user_id == user.id))
                await db.execute(
                    delete(PushSubscription).where(PushSubscription.user_id == user.id)
                )
            await db.commit()
            print(
                "Compte créé."
                if created
                else "Mot de passe remplacé, appareils déconnectés, notifications coupées."
            )
    finally:
        await engine.dispose()


def create_user(email: str) -> None:
    from mgc.core.errors import AppError

    password = getpass.getpass("Mot de passe (12 caractères minimum) : ")
    if password != getpass.getpass("Confirmez le mot de passe : "):
        sys.exit("Les deux saisies sont différentes.")
    try:
        asyncio.run(_create_user(email, password))
    except AppError as exc:
        sys.exit(exc.message)


async def _disable_2fa(email: str) -> None:
    from mgc.auth.models import User
    from mgc.auth.service import normalize_email
    from mgc.auth.twofactor import clear

    engine = build_engine(get_settings().database_url)
    try:
        async with build_session_factory(engine)() as db:
            user = await db.scalar(select(User).where(User.email == normalize_email(email)))
            if user is None:
                sys.exit("Aucun compte avec cette adresse.")
            clear(user)
            await db.commit()
            print("Validation en deux étapes désactivée. Réactivez-la depuis les réglages.")
    finally:
        await engine.dispose()


def gen_keys() -> None:
    from cryptography.hazmat.primitives.asymmetric import ec
    from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat

    def b64(raw: bytes) -> str:
        return base64.urlsafe_b64encode(raw).rstrip(b"=").decode()

    private = ec.generate_private_key(ec.SECP256R1())
    public = private.public_key().public_bytes(Encoding.X962, PublicFormat.UncompressedPoint)
    print(f"POSTGRES_PASSWORD={secrets.token_hex(24)}")
    print(f"MASTER_KEY={generate_master_key()}")
    print(f"VAPID_PUBLIC_KEY={b64(public)}")
    print(f"VAPID_PRIVATE_KEY={b64(private.private_numbers().private_value.to_bytes(32, 'big'))}")


# Copie brute de la réponse, avec des champs que le client ne connaît pas : rien ne dit s'ils sont
# personnels, et ceux qu'il connaît sont déjà affichés.
_UNCHECKED_FIELDS = frozenset({"raw_data"})


def _redacted(value: Any) -> Any:
    if is_dataclass(value) and not isinstance(value, type):
        value = asdict(value)
    if isinstance(value, dict):
        return {
            k: "[masqué]" if k in _PRIVATE_FIELDS and v else _redacted(v)
            for k, v in value.items()
            if v is not None and k not in _UNCHECKED_FIELDS
        }
    if isinstance(value, list):
        return [_redacted(item) for item in value]
    return value


async def _saic_probe(*, live: bool) -> None:
    from mgc.core.crypto import SecretBox
    from mgc.providers.base import ProviderError
    from mgc.providers.saic.session import SaicSession
    from mgc.settings.saic import load_credentials

    settings = get_settings()
    if settings.is_demo:
        sys.exit("Disponible en mode live seulement.")
    engine = build_engine(settings.database_url)
    async with build_session_factory(engine)() as db:
        credentials = await load_credentials(db, SecretBox(settings.master_key_bytes))
    await engine.dispose()
    if credentials is None:
        sys.exit("Configurez d'abord le compte MG dans les paramètres de l'application.")

    session = SaicSession(credentials, base_uri=settings.saic_base_uri)
    try:
        vehicles = await session.call(lambda api: api.vehicle_list(), user_initiated=True)
        _print_section("Véhicules", vehicles.vinList)
        vin = next((v.vin for v in vehicles.vinList if v.vin), None)
        if vin is None:
            return
        cached = await session.call(
            lambda api: api.get_vehicle_status_cached(vin), user_initiated=True
        )
        _print_section("État en cache", cached)
        if live:
            status = await session.call(
                lambda api: api.get_vehicle_status(vin), user_initiated=True
            )
            _print_section("Lecture directe", status)
    except ProviderError as exc:
        sys.exit(f"Échec : {exc.message}")
    finally:
        await session.close()


def _print_section(title: str, value: Any) -> None:
    print(f"\n## {title}")
    print(json.dumps(_redacted(value), ensure_ascii=False, indent=2, default=str))


def main() -> None:
    parser = argparse.ArgumentParser(prog="mgc", description="Administration de MG Companion")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("migrate", help="crée ou met à jour la base")
    user = commands.add_parser("create-user", help="crée un compte ou remplace son mot de passe")
    user.add_argument("email")
    two_factor = commands.add_parser(
        "disable-2fa", help="retire la validation en deux étapes d'un compte (téléphone perdu)"
    )
    two_factor.add_argument("email")
    commands.add_parser("gen-keys", help="génère les secrets du fichier .env")
    probe = commands.add_parser(
        "saic-probe", help="affiche les données brutes de MG, sans commande"
    )
    probe.add_argument("--live", action="store_true", help="réveille la voiture")
    args = parser.parse_args()
    match args.command:
        case "migrate":
            migrate()
        case "create-user":
            create_user(args.email)
        case "disable-2fa":
            asyncio.run(_disable_2fa(args.email))
        case "gen-keys":
            gen_keys()
        case "saic-probe":
            asyncio.run(_saic_probe(live=args.live))


if __name__ == "__main__":
    main()
