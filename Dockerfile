FROM python:3.12-slim
# Mac: ohne Zusätze. Server (deploy/docker-compose.prod.yml): EXTRAS=server (Postgres, FastAPI, Login)
ARG EXTRAS=""

ENV PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    TZ=Europe/Berlin \
    MALLOC_ARENA_MAX=2 \
    FIND_STOCKS_HOME=/data

WORKDIR /app
COPY pyproject.toml README.md ./
COPY find_stocks ./find_stocks
RUN pip install ".${EXTRAS:+[$EXTRAS]}" && mkdir -p /data \
    && useradd --create-home --uid 1000 --shell /usr/sbin/nologin findstocks \
    && chown findstocks /data
# Ohne Root-Rechte: eine Lücke in der App bekommt so keinen Admin-Zugriff auf den Container.
USER findstocks

EXPOSE 8765
# --lan bindet im Container auf 0.0.0.0; nach außen begrenzt das Port-Mapping in
# docker-compose.yml den Zugriff auf 127.0.0.1 (nur dieser Mac).
CMD ["find-stocks", "web", "--lan", "--kein-browser"]
