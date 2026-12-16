FROM node:25-alpine@sha256:bdf2cca6fe3dabd014ea60163eca3f0f7015fbd5c7ee1b0e9ccb4ced6eb02ef4 AS interface
WORKDIR /src
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci --no-fund --no-audit
COPY frontend ./
RUN npm run build

FROM python:3.15-slim@sha256:b70a7fb3e60ceaf202ec9643be7d05cfddd334840ec58c54cda64242d743e41d AS api
COPY --from=ghcr.io/astral-sh/uv:0.10@sha256:72ab0aeb448090480ccabb99fb5f52b0dc3c71923bffb5e2e26517a1c27b7fec /uv /usr/local/bin/uv
ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy UV_PYTHON_DOWNLOADS=never UV_PROJECT_ENVIRONMENT=/venv
WORKDIR /src
COPY backend/pyproject.toml backend/uv.lock ./
RUN uv sync --frozen --no-dev --no-install-project
COPY backend/mgc ./mgc
RUN uv sync --frozen --no-dev --no-editable

FROM python:3.15-slim@sha256:b70a7fb3e60ceaf202ec9643be7d05cfddd334840ec58c54cda64242d743e41d
# Les correctifs de Debian paraissent avant que l'image officielle soit reconstruite avec eux.
RUN apt-get update && apt-get upgrade -y && rm -rf /var/lib/apt/lists/*
RUN useradd --system --uid 10001 --no-create-home mgc
COPY --from=api /venv /venv
COPY --from=interface /src/dist /srv/web
ENV PATH=/venv/bin:$PATH PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 STATIC_DIR=/srv/web
USER mgc
EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=5s --start-period=40s --start-interval=2s \
  CMD ["python", "-c", "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/api/health', timeout=4)"]
# Un seul processus : il détient l'unique session MG. Voir docs/02-architecture.md.
# FORWARDED_ALLOW_IPS (lu par uvicorn) désigne les proxys dont on croit l'en-tête X-Forwarded-For.
CMD ["sh", "-c", "mgc migrate && exec uvicorn --factory mgc.main:create_app --host 0.0.0.0 --port 8000 --workers 1 --no-server-header --limit-concurrency 200 --timeout-keep-alive 10"]
