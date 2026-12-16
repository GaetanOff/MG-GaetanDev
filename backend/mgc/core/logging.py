"""Journaux JSON, avec masquage des données sensibles."""

from __future__ import annotations

import json
import logging
import re
import sys
from datetime import UTC, datetime
from typing import Any

_STANDARD_ATTRS = frozenset(vars(logging.makeLogRecord({}))) | {"message", "asctime", "taskName"}
_SENSITIVE_KEYS = re.compile(
    r"pass|secret|token|authorization|cookie|blade|vin|endpoint|lat|lon|email|username", re.I
)
_PATTERNS: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"(?i)(?<![A-Z0-9])(?=[A-Z0-9]*\d)[A-HJ-NPR-Z0-9]{17}(?![A-Z0-9])"), "[vin]"),
    (re.compile(r"://[^\s/:@]+:[^\s/@]+@"), "://[masqué]@"),
    (re.compile(r"https://\S*(?:push|fcm|notify)\S*"), "[abonnement]"),
    (re.compile(r"(?i)\b(cookie|set-cookie)\s*:\s*.*"), r"\1: [masqué]"),
    (re.compile(r"""(?i)(["']?(?:lat|lon)\w*["']?\s*[:=]\s*)-?\d+(?:\.\d+)?"""), r"\1[masqué]"),
    (re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+"), "[email]"),
    (re.compile(r"\beyJ[\w-]+\.[\w-]+\.[\w-]+"), "[token]"),
    (
        re.compile(
            r"""(?ix)(["']?(?:access_token|refresh_token|blade-auth|\w*password\w*|authorization|\w*_key)["']?)
            \s*[:=]\s*["']?(?:bearer\s+|basic\s+)?[^"'\s,}]+"""
        ),
        r"\1=[masqué]",
    ),
)


def redact(text: str) -> str:
    for pattern, replacement in _PATTERNS:
        text = pattern.sub(replacement, text)
    return text


def _redact_value(value: Any) -> Any:
    if isinstance(value, str):
        return redact(value)
    if isinstance(value, dict):
        return {
            k: "[masqué]" if _SENSITIVE_KEYS.search(str(k)) else _redact_value(v)
            for k, v in value.items()
        }
    if isinstance(value, list | tuple | set):
        return [_redact_value(item) for item in value]
    return value


class JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        entry: dict[str, Any] = {
            "ts": datetime.fromtimestamp(record.created, tz=UTC).isoformat(timespec="milliseconds"),
            "level": record.levelname.lower(),
            "logger": record.name,
            "event": redact(record.getMessage()),
        }
        for key, value in vars(record).items():
            if key in _STANDARD_ATTRS or key.startswith("_"):
                continue
            if _SENSITIVE_KEYS.search(key):
                entry[key] = "[masqué]"
            else:
                entry[key] = _redact_value(value)
        if record.exc_info:
            entry["exception"] = redact(self.formatException(record.exc_info))
        return json.dumps(entry, ensure_ascii=False, default=str)


def configure_logging(level: str) -> None:
    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(JsonFormatter())
    root = logging.getLogger()
    root.handlers[:] = [handler]
    root.setLevel(level.upper())

    # Le client SAIC journalise des réponses complètes, jetons compris : on le coupe.
    saic = logging.getLogger("saic_ismart_client_ng")
    saic.setLevel(logging.CRITICAL + 1)
    saic.propagate = False
    for name in ("httpx", "httpcore", "tenacity", "urllib3"):
        logging.getLogger(name).setLevel(logging.WARNING)
    for name in ("uvicorn", "uvicorn.error"):
        logger = logging.getLogger(name)
        logger.handlers[:] = []
        logger.propagate = True
    logging.getLogger("uvicorn.access").disabled = True
