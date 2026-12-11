# BACKEND/alembic/env.py
# Suite S2: entorno Alembic para SQLite (por defecto) y PostgreSQL 17 (CATDIC_DB_URL).
from logging.config import fileConfig
from pathlib import Path
import sys

from alembic import context
from sqlalchemy import engine_from_config, pool

_BACKEND = Path(__file__).resolve().parent.parent
if str(_BACKEND) not in sys.path:
    sys.path.insert(0, str(_BACKEND))

from bd.migraciones import url_sqlalchemy

config = context.config
if config.config_file_name is not None:
    try:
        fileConfig(config.config_file_name, disable_existing_loggers=False)
    except Exception:
        pass

target_metadata = None


def _resolver_url() -> str:
    configurada = (config.get_main_option("sqlalchemy.url") or "").strip()
    return configurada if configurada else url_sqlalchemy()


def run_migrations_offline() -> None:
    url = _resolver_url()
    context.configure(
        url=url,
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
    )
    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    seccion = dict(config.get_section(config.config_ini_section, {}))
    seccion["sqlalchemy.url"] = _resolver_url()
    connectable = engine_from_config(
        seccion,
        prefix="sqlalchemy.",
        poolclass=pool.NullPool,
    )
    try:
        with connectable.connect() as connection:
            context.configure(connection=connection, target_metadata=target_metadata)
            with context.begin_transaction():
                context.run_migrations()
    finally:
        connectable.dispose()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
