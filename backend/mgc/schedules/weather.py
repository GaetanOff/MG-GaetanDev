"""Prévision de température à l'heure d'un chauffage programmé.

La MG3 ne mesure pas la température extérieure. La prévision vient d'Open-Meteo, service
gratuit et sans compte, qui ne reçoit qu'une position arrondie au centième de degré (environ 1 km).
"""

from __future__ import annotations

import logging
import math
from datetime import UTC, datetime, timedelta
from typing import Protocol

import httpx

logger = logging.getLogger(__name__)

_TIMEOUT_SECONDS = 10


class WeatherSource(Protocol):
    async def temperature_at(self, latitude: float, longitude: float, at: datetime) -> float | None:
        """Température prévue à 2 m, en °C. None si la prévision n'est pas disponible."""


class OpenMeteo:
    def __init__(self, url: str, *, transport: httpx.AsyncBaseTransport | None = None) -> None:
        self._url = url
        self._transport = transport

    async def temperature_at(self, latitude: float, longitude: float, at: datetime) -> float | None:
        start = at.astimezone(UTC).replace(minute=0, second=0, microsecond=0)
        hours = [start, start + timedelta(hours=1)]
        params: dict[str, str | int] = {
            "latitude": f"{latitude:.2f}",
            "longitude": f"{longitude:.2f}",
            "hourly": "temperature_2m",
            "timezone": "GMT",
            "start_hour": f"{hours[0]:%Y-%m-%dT%H:%M}",
            "end_hour": f"{hours[1]:%Y-%m-%dT%H:%M}",
        }
        try:
            async with httpx.AsyncClient(
                timeout=_TIMEOUT_SECONDS, transport=self._transport
            ) as client:
                response = await client.get(self._url, params=params)
            response.raise_for_status()
            hourly = response.json()["hourly"]
            values = dict(zip(hourly["time"], hourly["temperature_2m"], strict=True))
            before, after = (values[f"{hour:%Y-%m-%dT%H:%M}"] for hour in hours)
        except (httpx.HTTPError, ValueError, KeyError, TypeError) as exc:
            # Ni l'adresse ni la réponse : elles contiennent la position.
            logger.warning("weather_unavailable", extra={"reason": type(exc).__name__})
            return None
        if not all(isinstance(v, int | float) and math.isfinite(v) for v in (before, after)):
            logger.warning("weather_unavailable", extra={"reason": "missing_value"})
            return None
        share = (at - start).total_seconds() / 3600
        return float(before + (after - before) * share)


class DemoWeather:
    """La démonstration ne contacte aucun service : un matin d'hiver, toujours."""

    async def temperature_at(self, latitude: float, longitude: float, at: datetime) -> float | None:
        return 1.0
