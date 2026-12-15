# BACKEND/bd/migraciones.py
# Suite S2: gestor de migraciones versionadas con Alembic (SQLite y PostgreSQL 17).
#
# Reglas del contrato:
# - Solo añadir tablas/columnas; los ID existentes (proyectos.id, planos.id, visitas.id, elementos_diseno.uid) no cambian.
# - Antes de migrar o sellar una base existente, siempre respalda con database._respaldar_bd() (SQLite .db o PG .dump).
# - Registra auditoría (modulo='SISTEMA', accion='STAMP_ALEMBIC' | 'UPGRADE_ALEMBIC') cada vez que cambia versión.
# - 100 % idempotente: si la base ya está en la cabeza (head), no respalda ni escribe auditoría duplicada.
import argparse
import json
import sqlite3
import sys
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, Optional

from alembic import command
from alembic.config import Config
from alembic.script import ScriptDirectory

import bd
import config
import database

RUTA_BACKEND = Path(__file__).resolve().parent.parent
RUTA_ALEMBIC_INI = RUTA_BACKEND / "alembic.ini"
REVISION_INICIAL = "0001_esquema_inicial_f2"
MODULO_AUDITORIA = "SISTEMA"


def url_sqlalchemy(db_url: Optional[str] = None, db_path: Optional[Path] = None) -> str:
    """Convierte la configuración actual (CATDIC_DB_URL o CATDIC_DB_PATH) a URL de SQLAlchemy."""
    cruda = (db_url if db_url is not None else bd.url()).strip()
    if cruda:
        if cruda.startswith("postgresql+psycopg://"):
            return cruda
        if cruda.startswith("postgresql://"):
            return "postgresql+psycopg://" + cruda[len("postgresql://"):]
        if cruda.startswith("postgres://"):
            return "postgresql+psycopg://" + cruda[len("postgres://"):]
        return cruda
    ruta = Path(db_path if db_path is not None else config.obtener_db_path()).resolve()
    return f"sqlite:///{ruta.as_posix()}"


def _alembic_config(db_url: Optional[str] = None, db_path: Optional[Path] = None) -> Config:
    cfg = Config(str(RUTA_ALEMBIC_INI))
    cfg.set_main_option("script_location", str(RUTA_BACKEND / "alembic"))
    cfg.set_main_option("sqlalchemy.url", url_sqlalchemy(db_url=db_url, db_path=db_path))
    return cfg


def version_cabeza() -> str:
    script = ScriptDirectory.from_config(_alembic_config())
    heads = script.get_heads()
    if len(heads) != 1:
        raise RuntimeError(f"Se esperaba exactamente 1 cabeza en Alembic, encontradas: {heads}")
    return heads[0]


def _tabla_existe(conn, nombre: str) -> bool:
    if bd.es_postgres():
        fila = conn.execute(
            "SELECT 1 FROM information_schema.tables "
            "WHERE table_schema = current_schema() AND table_name = ?",
            (nombre,),
        ).fetchone()
        return fila is not None
    fila = conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = ?",
        (nombre,),
    ).fetchone()
    return fila is not None


def version_actual() -> Optional[str]:
    """Devuelve la revisión registrada en `alembic_version`, o None si aún no está versionada."""
    if not bd.es_postgres() and not Path(config.obtener_db_path()).exists():
        return None
    conn = database.get_connection()
    try:
        if not _tabla_existe(conn, "alembic_version"):
            return None
        fila = conn.execute("SELECT version_num FROM alembic_version LIMIT 1").fetchone()
        return fila[0] if fila else None
    finally:
        conn.close()


def _tiene_esquema_catdic() -> bool:
    if not bd.es_postgres() and not Path(config.obtener_db_path()).exists():
        return False
    conn = database.get_connection()
    try:
        return _tabla_existe(conn, "proyectos")
    finally:
        conn.close()


def estado() -> Dict[str, Any]:
    cabeza = version_cabeza()
    actual = version_actual()
    return {
        "motor": bd.motor(),
        "tiene_tablas": _tiene_esquema_catdic(),
        "actual": actual,
        "cabeza": cabeza,
        "al_dia": actual == cabeza,
    }


def _registrar_auditoria_migracion(accion: str, detalle: Dict[str, Any], usuario: str) -> None:
    conn = database.get_connection()
    try:
        if not _tabla_existe(conn, "auditoria"):
            return
        conn.execute(
            """
            INSERT INTO auditoria (fecha_hora, usuario, modulo, accion, entidad_id, detalle_json)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (
                datetime.now().isoformat(),
                usuario,
                MODULO_AUDITORIA,
                accion,
                detalle.get("revision_nueva") or detalle.get("cabeza") or "alembic",
                json.dumps(detalle, ensure_ascii=False),
            ),
        )
        conn.commit()
    finally:
        conn.close()


def _respaldar_si_corresponde(respaldar: bool) -> Optional[Path]:
    if not respaldar:
        return None
    db_path = Path(config.obtener_db_path())
    if not bd.es_postgres() and not db_path.exists():
        return None
    conn = database.get_connection()
    try:
        return database._respaldar_bd(conn, db_path)
    finally:
        conn.close()


def _verificar_integridad_fk() -> None:
    if bd.es_postgres():
        return
    conn = database.get_connection()
    try:
        violaciones = conn.execute("PRAGMA foreign_key_check").fetchall()
        if violaciones:
            raise sqlite3.IntegrityError(f"Migración Alembic detectó {len(violaciones)} violaciones de FK.")
    finally:
        conn.close()


def aplicar_migraciones(respaldar: bool = True, usuario: Optional[str] = None) -> Dict[str, Any]:
    """
    Aplica las migraciones de Alembic de forma conservadora e idempotente:
    - Base al día -> no-op (ni respaldo ni auditoría).
    - Base existente sin `alembic_version` -> aplica migraciones legacy pendientes (SQLite),
      respalda, sella `0001_esquema_inicial_f2`, sube hasta `head` si hay nuevas revisiones y audita.
    - Base vacía -> crea esquema vía `alembic upgrade head` y audita.
    - Base en revisión anterior -> respalda, sube hasta `head`, verifica FKs y audita.
    """
    usuario = usuario or database.usuario_auditoria()
    cabeza = version_cabeza()
    actual = version_actual()

    if actual == cabeza:
        return {
            "migrada": False,
            "accion": "al_dia",
            "motor": bd.motor(),
            "revision_anterior": actual,
            "revision_nueva": actual,
            "respaldo": None,
        }

    cfg = _alembic_config()
    tiene_tablas = _tiene_esquema_catdic()
    respaldo: Optional[Path] = None

    if not bd.es_postgres():
        Path(config.obtener_db_path()).parent.mkdir(parents=True, exist_ok=True)

    if tiene_tablas and actual is None:
        # Base legada ya creada con database.inicializar_bd(): primero completamos cualquier migración legacy
        # pendiente (sin cambiar IDs existentes) y luego sellamos la revisión inicial en Alembic.
        if not bd.es_postgres():
            database.inicializar_bd()
        respaldo = _respaldar_si_corresponde(respaldar)
        command.stamp(cfg, REVISION_INICIAL)
        accion = "STAMP_ALEMBIC"
        if cabeza != REVISION_INICIAL:
            command.upgrade(cfg, "head")
            accion = "UPGRADE_ALEMBIC"
        _verificar_integridad_fk()
        nueva = version_actual()
        detalle = {
            "motor": bd.motor(),
            "revision_anterior": None,
            "revision_nueva": nueva,
            "respaldo": respaldo.name if respaldo else None,
            "base_existente": True,
        }
        _registrar_auditoria_migracion(accion, detalle, usuario)
        return {
            "migrada": True,
            "accion": accion,
            "motor": bd.motor(),
            "revision_anterior": None,
            "revision_nueva": nueva,
            "respaldo": str(respaldo) if respaldo else None,
        }

    # Base vacía o base en una revisión Alembic previa
    if tiene_tablas:
        respaldo = _respaldar_si_corresponde(respaldar)
    command.upgrade(cfg, "head")
    _verificar_integridad_fk()
    nueva = version_actual()
    accion = "UPGRADE_ALEMBIC"
    detalle = {
        "motor": bd.motor(),
        "revision_anterior": actual,
        "revision_nueva": nueva,
        "respaldo": respaldo.name if respaldo else None,
        "base_existente": tiene_tablas,
    }
    _registrar_auditoria_migracion(accion, detalle, usuario)
    return {
        "migrada": True,
        "accion": accion,
        "motor": bd.motor(),
        "revision_anterior": actual,
        "revision_nueva": nueva,
        "respaldo": str(respaldo) if respaldo else None,
    }


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Migraciones versionadas Alembic de CATDIC Suite (S2).")
    parser.add_argument("orden", nargs="?", default="estado", choices=("estado", "upgrade", "stamp"))
    parser.add_argument("--sin-respaldo", action="store_true", help="Omitir respaldo previo (solo pruebas)")
    args = parser.parse_args(argv)

    if args.orden == "estado":
        print(json.dumps(estado(), ensure_ascii=False, indent=2))
        return 0
    if args.orden == "stamp":
        cfg = _alembic_config()
        command.stamp(cfg, REVISION_INICIAL)
        print(json.dumps(estado(), ensure_ascii=False, indent=2))
        return 0

    res = aplicar_migraciones(respaldar=not args.sin_respaldo)
    print(json.dumps(res, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
