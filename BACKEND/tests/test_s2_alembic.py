# BACKEND/tests/test_s2_alembic.py
# Suite S2: pruebas de migraciones versionadas con Alembic (SQLite + validación URL PostgreSQL 17).
import sqlite3
from pathlib import Path

import pytest
from alembic import command

import bd
from bd import migraciones
import config
import database


def _tablas_y_columnas(ruta_db: Path):
    conn = sqlite3.connect(ruta_db)
    try:
        tablas = sorted(
            r[0]
            for r in conn.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table' "
                "AND name NOT LIKE 'sqlite_%' AND name != 'alembic_version'"
            )
        )
        return {t: [r[1] for r in conn.execute(f"PRAGMA table_info({t})")] for t in tablas}
    finally:
        conn.close()


def _triggers(ruta_db: Path):
    conn = sqlite3.connect(ruta_db)
    try:
        return sorted(r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type = 'trigger'"))
    finally:
        conn.close()


def test_url_sqlalchemy_sqlite_y_postgres(tmp_path, monkeypatch):
    monkeypatch.delenv(bd.ENV_DB_URL, raising=False)
    ruta = tmp_path / "prueba.db"
    monkeypatch.setenv(config.ENV_DB_PATH, str(ruta))
    assert migraciones.url_sqlalchemy() == f"sqlite:///{ruta.resolve().as_posix()}"

    assert migraciones.url_sqlalchemy(db_url="postgresql://u:p@localhost:5432/catdic") == (
        "postgresql+psycopg://u:p@localhost:5432/catdic"
    )
    assert migraciones.url_sqlalchemy(db_url="postgres://u:p@localhost:5432/catdic") == (
        "postgresql+psycopg://u:p@localhost:5432/catdic"
    )
    assert migraciones.url_sqlalchemy(db_url="postgresql+psycopg://u:p@localhost:5432/catdic") == (
        "postgresql+psycopg://u:p@localhost:5432/catdic"
    )


def test_alembic_base_nueva_es_copia_fiel_de_inicializar_bd(tmp_path, monkeypatch):
    monkeypatch.delenv(bd.ENV_DB_URL, raising=False)
    db_legacy = tmp_path / "legacy.db"
    db_alembic = tmp_path / "alembic.db"

    monkeypatch.setenv(config.ENV_DB_PATH, str(db_legacy))
    database.inicializar_bd()
    esquema_legacy = _tablas_y_columnas(db_legacy)
    triggers_legacy = _triggers(db_legacy)

    monkeypatch.setenv(config.ENV_DB_PATH, str(db_alembic))
    res = migraciones.aplicar_migraciones(respaldar=True, usuario="prueba_s2")
    assert res["migrada"] is True
    assert res["accion"] == "UPGRADE_ALEMBIC"
    assert res["revision_nueva"] == migraciones.REVISION_INICIAL
    assert migraciones.estado()["al_dia"] is True

    assert _tablas_y_columnas(db_alembic) == esquema_legacy
    assert _triggers(db_alembic) == triggers_legacy

    # Auditoría registrada
    conn = sqlite3.connect(db_alembic)
    try:
        fila = conn.execute(
            "SELECT modulo, accion, usuario, entidad_id FROM auditoria WHERE accion = 'UPGRADE_ALEMBIC'"
        ).fetchone()
        assert fila == ("SISTEMA", "UPGRADE_ALEMBIC", "prueba_s2", migraciones.REVISION_INICIAL)
    finally:
        conn.close()


def test_alembic_base_existente_conserva_ids_respalda_y_es_idempotente(tmp_path, monkeypatch):
    monkeypatch.delenv(bd.ENV_DB_URL, raising=False)
    db_path = tmp_path / "existente.db"
    monkeypatch.setenv(config.ENV_DB_PATH, str(db_path))

    database.inicializar_bd()
    conn = database.get_connection()
    try:
        conn.execute(
            "INSERT INTO proyectos (id, nombre, tipo, formato_defecto, actualizado) "
            "VALUES ('terra-living', 'TERRA LIVING', 'Supervisión', 'STP-MIVED', '2026-12-03T10:00:00')"
        )
        conn.execute(
            "INSERT INTO visitas (id, proyecto_id, numero, nombre_carpeta, ruta_carpeta, fecha_visita, "
            "clase, estado, formatos_solicitados, actualizado) "
            "VALUES ('vis-001', 'terra-living', 1, '1. COL S-2', '/tmp/v1', '2026-12-03', "
            "'Parcial', 'Sin procesar', '[\"STP-MIVED\"]', '2026-12-03T10:00:00')"
        )
        conn.commit()
    finally:
        conn.close()

    # Primera llamada: respalda, sella 0001_esquema_inicial_f2 y registra auditoría
    res1 = migraciones.aplicar_migraciones(respaldar=True, usuario="steven")
    assert res1["migrada"] is True
    assert res1["accion"] == "STAMP_ALEMBIC"
    assert res1["revision_nueva"] == migraciones.REVISION_INICIAL
    assert res1["respaldo"] is not None and Path(res1["respaldo"]).exists()

    # Conserva IDs existentes intactos
    conn = database.get_connection()
    try:
        assert conn.execute("SELECT id, nombre FROM proyectos WHERE id = 'terra-living'").fetchone()["nombre"] == "TERRA LIVING"
        assert conn.execute("SELECT id FROM visitas WHERE id = 'vis-001'").fetchone()["id"] == "vis-001"
        aud = conn.execute("SELECT COUNT(*) FROM auditoria WHERE accion = 'STAMP_ALEMBIC'").fetchone()[0]
        assert aud == 1
    finally:
        conn.close()

    respaldos_antes = list(tmp_path.glob("existente.backup-*.db"))
    assert len(respaldos_antes) == 1

    # Segunda llamada: 100% idempotente (sin nuevo respaldo ni nueva auditoría)
    res2 = migraciones.aplicar_migraciones(respaldar=True, usuario="steven")
    assert res2["migrada"] is False
    assert res2["accion"] == "al_dia"
    assert res2["respaldo"] is None
    assert len(list(tmp_path.glob("existente.backup-*.db"))) == 1


def test_alembic_downgrade_conservador_bloquea_borrado(tmp_path, monkeypatch):
    monkeypatch.delenv(bd.ENV_DB_URL, raising=False)
    db_path = tmp_path / "conservador.db"
    monkeypatch.setenv(config.ENV_DB_PATH, str(db_path))
    migraciones.aplicar_migraciones(respaldar=False)

    cfg = migraciones._alembic_config()
    with pytest.raises(NotImplementedError, match="conservadoras"):
        command.downgrade(cfg, "base")
