# CATDIC Suite — Imagen de producción (FastAPI + Frontend v2 + Playwright Chromium + pg_dump 17)
# Lista para Render, Railway, Dokploy y Synology Container Manager (con Supabase PostgreSQL 17).
FROM python:3.14-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PLAYWRIGHT_BROWSERS_PATH=/ms-playwright

WORKDIR /app

# 1. Cliente PostgreSQL 17 (pg_dump 17 para respaldos automáticos S1)
RUN apt-get update && apt-get install -y --no-install-recommends curl ca-certificates gnupg \
    && install -d /usr/share/postgresql-common/pgdg \
    && curl -fsSL -o /usr/share/postgresql-common/pgdg/apt.postgresql.org.asc \
         https://www.postgresql.org/media/keys/ACCC4CF8.asc \
    && . /etc/os-release \
    && echo "deb [signed-by=/usr/share/postgresql-common/pgdg/apt.postgresql.org.asc] https://apt.postgresql.org/pub/repos/apt ${VERSION_CODENAME}-pgdg main" \
         > /etc/apt/sources.list.d/pgdg.list \
    && apt-get update && apt-get install -y --no-install-recommends postgresql-client-17 \
    && rm -rf /var/lib/apt/lists/*

# 2. Dependencias Python (capa cacheable)
COPY BACKEND/requirements.txt /app/BACKEND/requirements.txt
RUN python -m pip install --upgrade pip \
    && python -m pip install -r /app/BACKEND/requirements.txt

# 3. Chromium para Playwright (fábrica HTML -> PDF offline)
RUN python -m playwright install --with-deps chromium \
    && rm -rf /var/lib/apt/lists/*

# 4. Código de la aplicación (BACKEND y FRONTEND servidos desde el mismo origen)
COPY BACKEND /app/BACKEND
COPY FRONTEND /app/FRONTEND

# 5. Usuario sin privilegios y carpetas de datos FUERA de /app y Dropbox (config.py)
RUN adduser --disabled-password --gecos "" catdic \
    && mkdir -p /data/db /data/datos /data/cache /data/salida /mnt/dropbox \
    && chown -R catdic:catdic /app /data /ms-playwright

ENV CATDIC_DB_PATH=/data/db/catdic_local.db \
    CATDIC_DB_URL="" \
    CATDIC_PG_DUMP=/usr/bin/pg_dump \
    CATDIC_DROPBOX_RAIZ=/mnt/dropbox \
    CATDIC_DATOS_RAIZ=/data/datos \
    CATDIC_CACHE_RAIZ=/data/cache \
    CATDIC_SALIDA_PRUEBAS=/data/salida \
    PORT=8000

WORKDIR /app/BACKEND
USER catdic

EXPOSE 8000

HEALTHCHECK --interval=30s --timeout=5s --start-period=20s --retries=3 \
    CMD python -c "import os, urllib.request; urllib.request.urlopen(f'http://127.0.0.1:{os.environ.get(\"PORT\", \"8000\")}/entrar.html', timeout=4)"

# Escucha el puerto dinámico de Render/Railway ($PORT) y respeta X-Forwarded-Proto (HTTPS)
CMD ["sh", "-c", "python -m uvicorn main:app --host 0.0.0.0 --port ${PORT:-8000} --proxy-headers --forwarded-allow-ips='*'"]
