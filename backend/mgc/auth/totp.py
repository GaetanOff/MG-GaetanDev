"""Codes à usage unique (TOTP, RFC 6238), ceux des applications d'authentification.

Microsoft Authenticator, Google Authenticator, Bitwarden et les autres appliquent tous ce
standard : un code de 6 chiffres, renouvelé toutes les 30 secondes, tiré d'un secret partagé.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import secrets
import struct
from datetime import datetime
from urllib.parse import quote, urlencode

import segno

from mgc.core.crypto import sha256_hex

PERIOD_SECONDS = 30
DIGITS = 6
ISSUER = "MG Companion"
# Une période avant ou après : l'horloge du téléphone n'est jamais tout à fait à l'heure.
_DRIFT_STEPS = 1
_SECRET_BYTES = 20
# Sans 0/o, 1/l/i : un code noté à la main se relit sans hésiter.
_RECOVERY_ALPHABET = "23456789abcdefghjkmnpqrstuvwxyz"
RECOVERY_CODE_COUNT = 10


def new_secret() -> str:
    return base64.b32encode(secrets.token_bytes(_SECRET_BYTES)).decode().rstrip("=")


def _code(secret: str, step: int) -> str:
    key = base64.b32decode(secret + "=" * (-len(secret) % 8))
    digest = hmac.new(key, struct.pack(">Q", step), hashlib.sha1).digest()
    offset = digest[-1] & 0x0F
    number = struct.unpack(">I", digest[offset : offset + 4])[0] & 0x7FFFFFFF
    return str(number % 10**DIGITS).zfill(DIGITS)


def current_step(now: datetime) -> int:
    return int(now.timestamp()) // PERIOD_SECONDS


def matching_step(secret: str, code: str, now: datetime, *, after: int | None) -> int | None:
    """Période du code s'il est valable maintenant. Un code déjà accepté ne l'est plus."""
    code = "".join(code.split())
    if len(code) != DIGITS or not code.isdigit():
        return None
    step = current_step(now)
    for candidate in (step, step - _DRIFT_STEPS, step + _DRIFT_STEPS):
        if (after is None or candidate > after) and hmac.compare_digest(
            _code(secret, candidate), code
        ):
            return candidate
    return None


def provisioning_uri(secret: str, account: str) -> str:
    """Adresse lue par l'application dans le QR code."""
    label = quote(f"{ISSUER}:{account}", safe=":@")
    parameters = {
        "secret": secret,
        "issuer": ISSUER,
        "algorithm": "SHA1",
        "digits": DIGITS,
        "period": PERIOD_SECONDS,
    }
    query = urlencode(parameters)
    return f"otpauth://totp/{label}?{query}"


def qr_code(uri: str) -> str:
    """QR code en SVG, prêt pour un attribut src. Fait ici : le secret ne passe par aucun tiers."""
    return str(segno.make(uri, error="m").svg_data_uri(scale=6, border=2))


def new_recovery_codes() -> list[str]:
    codes = [
        "".join(secrets.choice(_RECOVERY_ALPHABET) for _ in range(10))
        for _ in range(RECOVERY_CODE_COUNT)
    ]
    return [f"{code[:5]}-{code[5:]}" for code in codes]


def recovery_hash(code: str) -> str:
    """Empreinte d'un code de secours, tolérante aux tirets, espaces et majuscules."""
    return sha256_hex("".join(char for char in code.lower() if char.isalnum()))
