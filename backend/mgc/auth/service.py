from __future__ import annotations

import asyncio
import secrets
import uuid
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timedelta
from weakref import WeakKeyDictionary

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError
from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from mgc.auth.models import User, UserSession
from mgc.core.config import Settings
from mgc.core.crypto import sha256_hex
from mgc.core.errors import AppError, TooManyRequests
from mgc.notifications.models import PushSubscription
from mgc.shortcuts.models import ShortcutKey

MIN_PASSWORD_LENGTH = 12
_TOUCH_INTERVAL = timedelta(minutes=10)
# Attente avant d'annoncer une adresse ou un mot de passe faux, tirée au sort entre ces bornes.
FAILURE_DELAY_SECONDS = (3.0, 5.0)
_random = secrets.SystemRandom()

_hasher = PasswordHasher()
# Chaque calcul occupe un cœur et 64 Mo : deux à la fois, hors de la boucle d'événements.
_CONCURRENT_HASHES = 2
_MAX_WAITING = 20
_waiting = 0
_slots: WeakKeyDictionary[asyncio.AbstractEventLoop, asyncio.Semaphore] = WeakKeyDictionary()
# Vérifié quand le compte n'existe pas, pour que la réponse prenne le même temps.
_DUMMY_HASH = _hasher.hash(secrets.token_hex(16))


class WrongCredentials(AppError):
    status_code = 401
    code = "wrong_credentials"
    message = "Adresse ou mot de passe incorrect."


class WrongPassword(AppError):
    """La session reste valable : ce n'est pas un 401, qui renverrait à la connexion."""

    status_code = 422
    code = "wrong_password"
    message = "Le mot de passe est incorrect."


class WeakPassword(AppError):
    status_code = 422
    code = "weak_password"
    message = f"Le mot de passe doit faire au moins {MIN_PASSWORD_LENGTH} caractères."


def normalize_email(email: str) -> str:
    return email.strip().lower()


# Bases des mots de passe longs les plus courants dans les fuites publiques.
_COMMON = (
    "password",
    "motdepasse",
    "azerty",
    "qwerty",
    "qwertz",
    "123456",
    "abcdef",
    "iloveyou",
    "jetaime",
    "administrateur",
    "administrator",
    "bienvenue",
    "welcome",
    "soleil",
    "doudou",
    "mgcompanion",
)


def _is_guessable(password: str) -> bool:
    """Trop peu de caractères différents, ou un mot courant à peine allongé."""
    plain = "".join(char for char in password.lower() if char.isalnum())
    if len(set(plain)) < 6:
        return True
    for word in _COMMON:
        plain = plain.replace(word, "")
    return len(set(plain)) < 5


def hash_password(password: str) -> str:
    if len(password) < MIN_PASSWORD_LENGTH:
        raise WeakPassword
    if _is_guessable(password):
        raise WeakPassword("Ce mot de passe est trop facile à deviner.")
    return _hasher.hash(password)


def verify_password(password_hash: str | None, password: str) -> bool:
    try:
        _hasher.verify(password_hash or _DUMMY_HASH, password)
    except (VerificationError, InvalidHashError):
        return False
    return password_hash is not None


async def _compute[T](function: Callable[..., T], *args: object) -> T:
    """Exécute un calcul Argon2 sans figer le reste de l'application."""
    global _waiting
    if _waiting >= _MAX_WAITING:
        raise TooManyRequests(5)
    slots = _slots.setdefault(asyncio.get_running_loop(), asyncio.Semaphore(_CONCURRENT_HASHES))
    _waiting += 1
    try:
        async with slots:
            return await asyncio.to_thread(function, *args)
    finally:
        _waiting -= 1


async def authenticate(db: AsyncSession, email: str, password: str) -> User:
    user = await db.scalar(select(User).where(User.email == normalize_email(email)))
    stored = user.password_hash if user else None
    if not await _compute(verify_password, stored, password) or user is None:
        # Rend d'abord la connexion à la base : quelques échecs simultanés les prendraient toutes.
        await db.close()
        await asyncio.sleep(_random.uniform(*FAILURE_DELAY_SECONDS))
        raise WrongCredentials
    if user.password_hash and _hasher.check_needs_rehash(user.password_hash):
        user.password_hash = await _compute(_hasher.hash, password)
    return user


async def has_user(db: AsyncSession) -> bool:
    return bool(await db.scalar(select(func.count()).select_from(User)))


_DEVICES = (
    ("iphone", "iPhone"),
    ("ipad", "iPad"),
    ("android", "Android"),
    ("windows", "Windows"),
    ("macintosh", "Mac"),
    ("linux", "Linux"),
)


def device_name(user_agent: str | None) -> str:
    """Type d'appareil. Le reste de l'en-tête n'est pas conservé."""
    agent = (user_agent or "").lower()
    return next((name for mark, name in _DEVICES if mark in agent), "Appareil inconnu")


async def open_session(
    db: AsyncSession, user: User, settings: Settings, now: datetime, *, user_agent: str | None
) -> str:
    """Crée une session et renvoie son jeton. Seule son empreinte est stockée."""
    await db.execute(delete(UserSession).where(UserSession.expires_at <= now))
    token = secrets.token_urlsafe(32)
    db.add(
        UserSession(
            user_id=user.id,
            token_hash=sha256_hex(token),
            created_at=now,
            last_seen_at=now,
            expires_at=now + timedelta(days=settings.session_idle_days),
            device=device_name(user_agent),
        )
    )
    await db.commit()
    return token


async def resolve_session(
    db: AsyncSession, token: str, settings: Settings, now: datetime
) -> tuple[User, UserSession] | None:
    row = (
        await db.execute(
            select(User, UserSession)
            .join(UserSession, UserSession.user_id == User.id)
            .where(UserSession.token_hash == sha256_hex(token))
        )
    ).first()
    if row is None:
        return None
    user, session = row
    if session.expires_at <= now:
        return None
    if now - session.last_seen_at > _TOUCH_INTERVAL:
        limit = session.created_at + timedelta(days=settings.session_max_days)
        session.last_seen_at = now
        session.expires_at = min(now + timedelta(days=settings.session_idle_days), limit)
        await db.commit()
    return user, session


async def close_session(db: AsyncSession, token: str) -> None:
    await db.execute(delete(UserSession).where(UserSession.token_hash == sha256_hex(token)))
    await db.commit()


async def check_password(user: User, password: str) -> None:
    if not await _compute(verify_password, user.password_hash, password):
        raise WrongPassword


async def change_password(
    db: AsyncSession, user: User, session: UserSession, current: str, new: str
) -> None:
    """Change le mot de passe, ferme les autres sessions et retire les clés de raccourci.

    Un mot de passe volé a pu servir à créer une clé : elle tombe avec lui.
    """
    await check_password(user, current)
    user.password_hash = await _compute(hash_password, new)
    await db.execute(delete(ShortcutKey).where(ShortcutKey.user_id == user.id))
    await close_other_sessions(db, session)


async def close_other_sessions(db: AsyncSession, session: UserSession) -> None:
    """Déconnecte les autres appareils, et coupe leurs notifications."""
    await db.execute(
        delete(UserSession).where(
            UserSession.user_id == session.user_id, UserSession.id != session.id
        )
    )
    # Abonnements d'avant leur rattachement à une session : l'appareil se réabonne à l'ouverture.
    await db.execute(
        delete(PushSubscription).where(
            PushSubscription.user_id == session.user_id, PushSubscription.session_id.is_(None)
        )
    )
    await db.commit()


@dataclass
class _Challenge:
    user_id: uuid.UUID
    expires_at: datetime
    attempts: int = 0


class LoginChallenges:
    """Connexions dont le mot de passe est bon et qui attendent le code de l'application.

    En mémoire : l'API tourne dans un seul processus, et un redémarrage ne coûte qu'une nouvelle
    saisie du mot de passe.
    """

    _TTL = timedelta(minutes=5)
    _ATTEMPTS = 5
    _MAX = 200

    def __init__(self) -> None:
        self._pending: dict[str, _Challenge] = {}

    def open(self, user_id: uuid.UUID, now: datetime) -> str:
        self._pending = {k: v for k, v in self._pending.items() if v.expires_at > now}
        if len(self._pending) >= self._MAX:
            raise TooManyRequests(60)
        token = secrets.token_urlsafe(32)
        self._pending[sha256_hex(token)] = _Challenge(user_id, now + self._TTL)
        return token

    def attempt(self, token: str, now: datetime) -> uuid.UUID | None:
        """Compte un essai de code. None : connexion expirée, ou trop d'essais."""
        key = sha256_hex(token)
        challenge = self._pending.get(key)
        if challenge is None or challenge.expires_at <= now:
            self._pending.pop(key, None)
            return None
        challenge.attempts += 1
        if challenge.attempts > self._ATTEMPTS:
            del self._pending[key]
            return None
        return challenge.user_id

    def close(self, token: str) -> None:
        self._pending.pop(sha256_hex(token), None)
