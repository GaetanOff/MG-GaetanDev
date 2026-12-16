"""Chiffrement des secrets stockés en base (AES-256-GCM)."""

from __future__ import annotations

import base64
import hashlib
import os

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

_VERSION = b"\x01"
_NONCE_SIZE = 12


class SecretDecryptionError(Exception):
    """Le secret ne correspond pas à la clé maîtresse actuelle."""


class SecretBox:
    def __init__(self, key: bytes) -> None:
        self._aead = AESGCM(key)

    def encrypt(self, plaintext: str, *, context: str) -> str:
        """Chiffre une valeur. `context` l'attache à son usage : elle est illisible ailleurs."""
        nonce = os.urandom(_NONCE_SIZE)
        ciphertext = self._aead.encrypt(nonce, plaintext.encode(), context.encode())
        return base64.urlsafe_b64encode(_VERSION + nonce + ciphertext).decode()

    def decrypt(self, token: str, *, context: str) -> str:
        try:
            raw = base64.urlsafe_b64decode(token)
            if raw[:1] != _VERSION:
                raise SecretDecryptionError("version de chiffrement inconnue")
            nonce, ciphertext = raw[1 : 1 + _NONCE_SIZE], raw[1 + _NONCE_SIZE :]
            return self._aead.decrypt(nonce, ciphertext, context.encode()).decode()
        except (InvalidTag, ValueError) as exc:
            raise SecretDecryptionError("clé maîtresse incorrecte ou donnée altérée") from exc


def generate_master_key() -> str:
    return base64.urlsafe_b64encode(os.urandom(32)).decode()


def sha256_hex(value: str) -> str:
    return hashlib.sha256(value.encode()).hexdigest()
