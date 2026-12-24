"""Service de l'interface, en-têtes de sécurité et limite de taille des requêtes.

L'application sert elle-même ses fichiers : il suffit de placer un reverse proxy devant.
"""

from __future__ import annotations

import mimetypes
from pathlib import Path
from urllib.parse import urlsplit

from fastapi import FastAPI, Request, Response
from fastapi.responses import FileResponse, JSONResponse
from starlette.middleware.base import RequestResponseEndpoint
from starlette.middleware.gzip import GZipMiddleware
from starlette.staticfiles import StaticFiles
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from mgc.core.config import Settings
from mgc.core.errors import NotFound

MAX_BODY_BYTES = 64 * 1024
_TURNSTILE = "https://challenges.cloudflare.com"
# Mesure d'audience, chargée par index.html : le script, puis l'adresse où il envoie ses mesures.
ANALYTICS_SCRIPT = "https://static.cloudflareinsights.com"
_ANALYTICS_API = "https://cloudflareinsights.com"
_IMMUTABLE = "public, max-age=31536000, immutable"

# Python lit ces types dans le système, qui se trompe parfois (Windows) ou les ignore (Linux).
# Un script mal typé est refusé par le navigateur.
for _type, _suffix in (
    ("text/javascript", ".js"),
    ("text/javascript", ".mjs"),
    ("font/woff2", ".woff2"),
    ("image/webp", ".webp"),
    ("application/manifest+json", ".webmanifest"),
):
    mimetypes.add_type(_type, _suffix)


def _origin(url: str) -> str:
    parts = urlsplit(url)
    return f"{parts.scheme}://{parts.netloc}"


def security_headers(settings: Settings) -> dict[str, str]:
    tiles = _origin(settings.map_style_url)
    turnstile = settings.turnstile_site_key is not None
    policy = {
        "default-src": "'self'",
        # Turnstile ne se charge que sur la page de connexion, et s'il est activé.
        "script-src": f"'self' {ANALYTICS_SCRIPT}" + (f" {_TURNSTILE}" if turnstile else ""),
        "frame-src": _TURNSTILE if turnstile else "'none'",
        # Les animations et les graphiques posent des styles en ligne.
        "style-src": "'self' 'unsafe-inline'",
        "img-src": f"'self' data: blob: {tiles}",
        "connect-src": f"'self' {tiles} {_ANALYTICS_API}",
        "worker-src": "'self' blob:",
        "object-src": "'none'",
        "base-uri": "'none'",
        "form-action": "'self'",
        "frame-ancestors": "'none'",
    }
    headers = {
        "Content-Security-Policy": "; ".join(f"{k} {v}" for k, v in policy.items()),
        "X-Content-Type-Options": "nosniff",
        "Referrer-Policy": "no-referrer",
        "Permissions-Policy": "camera=(), microphone=(), geolocation=(), payment=(), usb=()",
        "Cross-Origin-Opener-Policy": "same-origin",
        "X-Robots-Tag": "noindex, nofollow",
    }
    if settings.cookie_secure:
        headers["Strict-Transport-Security"] = "max-age=31536000"
    return headers


def _cache_control(path: str, status_code: int) -> str:
    if path.startswith("/api/"):
        return "no-store"
    # Les noms de fichiers compilés changent à chaque version.
    if path.startswith("/assets/") and status_code == 200:
        return _IMMUTABLE
    return "no-cache"


class BodyLimit:
    """Compte les octets réellement reçus : l'en-tête annoncé peut mentir."""

    def __init__(self, app: ASGIApp, headers: dict[str, str]) -> None:
        self._app = app
        self._headers = headers

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self._app(scope, receive, send)
            return
        received = 0

        async def counted() -> Message:
            nonlocal received
            message = await receive()
            received += len(message.get("body", b""))
            # Le reste n'est pas lu : la demande s'arrête là, comme si le client était parti.
            return {"type": "http.disconnect"} if received > MAX_BODY_BYTES else message

        async def guarded(message: Message) -> None:
            if received <= MAX_BODY_BYTES:
                await send(message)

        try:
            await self._app(scope, counted, guarded)
        except Exception:
            if received <= MAX_BODY_BYTES:
                raise
        if received > MAX_BODY_BYTES:
            response = _too_large()
            response.headers.update(self._headers)
            await response(scope, receive, send)


def _too_large() -> JSONResponse:
    return JSONResponse(
        {"error": {"code": "too_large", "message": "La demande est trop volumineuse."}},
        status_code=413,
        headers={"Cache-Control": "no-store"},
    )


def _is_too_large(request: Request) -> bool:
    length = request.headers.get("content-length")
    if length is None:
        return "transfer-encoding" in request.headers
    return not length.isdigit() or int(length) > MAX_BODY_BYTES


def install_web(app: FastAPI, settings: Settings) -> None:
    """À appeler après l'enregistrement des routes de l'API : la dernière route capte le reste."""
    headers = security_headers(settings)

    @app.middleware("http")
    async def protect(request: Request, call_next: RequestResponseEndpoint) -> Response:
        if _is_too_large(request):
            response: Response = _too_large()
        else:
            response = await call_next(request)
        response.headers.update(headers)
        response.headers["Cache-Control"] = _cache_control(request.url.path, response.status_code)
        return response

    app.add_middleware(BodyLimit, headers=headers)
    app.add_middleware(GZipMiddleware, minimum_size=1024)
    if settings.static_dir is not None:
        _serve_interface(app, settings.static_dir)


def _serve_interface(app: FastAPI, root: Path) -> None:
    index = root / "index.html"
    if not index.is_file():
        raise RuntimeError(f"Interface introuvable dans {root}")
    # Liste figée au démarrage : aucun chemin reçu n'est jamais ouvert sur le disque.
    root_files = {file.name: file for file in root.iterdir() if file.is_file()}
    for folder in ("assets", "icons"):
        app.mount(f"/{folder}", StaticFiles(directory=root / folder), name=folder)

    @app.api_route("/{path:path}", methods=["GET", "HEAD"], include_in_schema=False)
    async def interface(path: str) -> FileResponse:
        if path.startswith("api/"):
            raise NotFound
        return FileResponse(root_files.get(path, index))
