"""Serveur des tests de bout en bout du frontend : `python -m tests.serve_e2e demo|live`.

L'application sert l'interface compilée, comme en production. En live, elle parle à la passerelle
MG simulée, jamais aux vrais serveurs.
"""

from __future__ import annotations

import asyncio
import sys
from pathlib import Path

import uvicorn

from mgc import cli, services
from mgc.core import web
from mgc.core.config import AppMode, Settings
from mgc.core.crypto import generate_master_key
from mgc.main import create_app
from tests.conftest import fresh_database
from tests.fake_gateway import TURNSTILE_SECRET, FakeGateway

PORTS = {AppMode.DEMO: 4173, AppMode.LIVE: 4174}
INTERFACE = Path(__file__).resolve().parents[2] / "frontend" / "dist"
OWNER = ("proprietaire@example.com", "un-mot-de-passe-solide")


def main() -> None:
    # Chaque test se connecte : la limite par adresse bloquerait la suite. Elle est testée à part.
    services.LOGINS_PER_IP = 1000
    # Les visites de test ne comptent pas dans l'audience : le navigateur refuse alors le script.
    web.ANALYTICS_SCRIPT = ""
    mode = AppMode(sys.argv[1])
    port = PORTS[mode]
    url = asyncio.run(fresh_database(f"mgc_e2e_{mode}"))
    options: dict[str, object] = {}
    if mode is AppMode.LIVE:
        gateway = FakeGateway()
        gateway.start()
        options = {
            "master_key": generate_master_key(),
            "saic_base_uri": gateway.base_uri,
            "turnstile_site_key": "cle-publique-de-test",
            "turnstile_secret_key": TURNSTILE_SECRET,
            "turnstile_verify_url": gateway.turnstile_url,
        }
    settings = Settings(
        _env_file=None,
        app_mode=mode,
        database_url=url,
        public_origin=f"http://localhost:{port}",
        static_dir=INTERFACE,
        **options,  # type: ignore[arg-type]
    )
    if mode is AppMode.LIVE:
        cli.get_settings = lambda: settings  # type: ignore[assignment]
        asyncio.run(cli._create_user(*OWNER))
    uvicorn.run(create_app(settings), port=port, log_level="warning")


if __name__ == "__main__":
    main()
