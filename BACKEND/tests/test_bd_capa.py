# Suite S1: la capa de base de datos doble (bd/).
# El traductor se prueba siempre (no necesita PostgreSQL). La comparación de esquemas solo corre si hay una base
# PostgreSQL de pruebas (CATDIC_PRUEBAS_PG): comprueba que esquema_postgres.sql sigue siendo copia fiel del SQLite.
import os
import sqlite3

import pytest

import bd
from bd import traductor


# ---------- Traductor ----------

def test_marcadores_y_porcentajes():
    assert traductor.traducir("SELECT * FROM t WHERE a = ? AND b = ?") == "SELECT * FROM t WHERE a = %s AND b = %s"
    assert traductor.traducir("SELECT 'IA:%' , x FROM t WHERE y = ?") == "SELECT 'IA:%%' , x FROM t WHERE y = %s"


def test_no_toca_cadenas_ni_comentarios():
    sql = "SELECT '¿qué?' AS p, \"col?\" FROM t -- ¿comentario?\nWHERE a = ?"
    salida = traductor.traducir(sql)
    assert "'¿qué?'" in salida and '"col?"' in salida and "-- ¿comentario?" in salida
    assert salida.endswith("a = %s")


def test_comilla_doblada_dentro_de_cadena():
    assert traductor.traducir("SELECT 'it''s ?' , ?") == "SELECT 'it''s ?' , %s"


def test_begin_immediate():
    assert traductor.traducir("BEGIN IMMEDIATE") == "BEGIN"


def test_insert_or_ignore():
    salida = traductor.traducir("INSERT OR IGNORE INTO proyectos (id) VALUES (?);")
    assert salida == "INSERT INTO proyectos (id) VALUES (%s) ON CONFLICT DO NOTHING"


def test_insert_devuelve_id():
    salida = traductor.traducir("INSERT INTO auditoria (a) VALUES (?)", devolver_id=True)
    assert salida == "INSERT INTO auditoria (a) VALUES (%s) RETURNING id"
    assert traductor.tabla_insertada("  INSERT INTO auditoria (a) VALUES (1)") == "auditoria"
    assert traductor.tabla_insertada("SELECT 1") is None


def test_json_extract():
    salida = traductor.traducir("SELECT 1 FROM e WHERE json_extract(e.datos_json, '$.visita_id') = ?")
    assert salida == "SELECT 1 FROM e WHERE ((e.datos_json)::jsonb ->> 'visita_id') = %s"


def test_current_timestamp_mismo_texto_que_sqlite():
    assert "to_char(now() AT TIME ZONE 'UTC', 'YYYY-MM-DD HH24:MI:SS')" in traductor.traducir(
        "UPDATE p SET actualizado = CURRENT_TIMESTAMP WHERE id = ?")


def test_like_sin_distinguir_mayusculas():
    assert traductor.traducir("SELECT 1 WHERE a LIKE 'x'") == "SELECT 1 WHERE a ILIKE 'x'"
    assert traductor.traducir("SELECT unlike_col FROM t") == "SELECT unlike_col FROM t"


def test_pragmas():
    assert traductor.traducir("PRAGMA foreign_keys = ON;") == traductor._SIN_EFECTO
    assert "information_schema.columns" in traductor.traducir("PRAGMA table_info(proyectos)")
    assert "'proyectos'" in traductor.traducir("PRAGMA table_info('proyectos')")


def test_sin_url_el_motor_es_sqlite(monkeypatch, tmp_path):
    monkeypatch.delenv(bd.ENV_DB_URL, raising=False)
    assert bd.motor() == bd.SQLITE
    conn = bd.conectar(tmp_path / "x.db", 1.0)
    try:
        assert isinstance(conn, sqlite3.Connection) and conn.row_factory is sqlite3.Row
    finally:
        conn.close()


# ---------- Con PostgreSQL ----------

pg = pytest.mark.skipif(not os.environ.get("CATDIC_PRUEBAS_PG"), reason="sin base PostgreSQL de pruebas")


def _columnas_sqlite(ruta):
    conn = sqlite3.connect(ruta)
    try:
        tablas = [r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table' "
                                             "AND name NOT LIKE 'sqlite_%'")]
        return {t: [r[1] for r in conn.execute(f"PRAGMA table_info({t})")] for t in tablas}
    finally:
        conn.close()


@pg
def test_bd_esquema_igual(monkeypatch, tmp_path):
    """Mismas tablas y mismas columnas, en el mismo orden, en los dos motores."""
    import database
    monkeypatch.setenv("CATDIC_DB_PATH", str(tmp_path / "esquema.db"))
    url = os.environ[bd.ENV_DB_URL]
    monkeypatch.delenv(bd.ENV_DB_URL)
    database.inicializar_bd()
    esperado = _columnas_sqlite(tmp_path / "esquema.db")
    monkeypatch.setenv(bd.ENV_DB_URL, url)
    database.inicializar_bd()
    conn = database.get_connection()
    try:
        tablas = [r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'")]
        obtenido = {t: [r[1] for r in conn.execute(f"PRAGMA table_info({t})")] for t in tablas}
    finally:
        conn.close()
    assert obtenido == esperado


@pg
def test_fila_por_nombre_y_posicion_y_lastrowid(monkeypatch):
    import database
    database.inicializar_bd()
    conn = database.get_connection()
    try:
        cur = conn.execute("INSERT INTO auditoria (fecha_hora, modulo, accion, entidad_id, detalle_json) "
                           "VALUES (?, ?, ?, ?, ?)", ("2026-11-26T00:00:00", "M", "A", "1", "{}"))
        assert isinstance(cur.lastrowid, int) and cur.lastrowid > 0
        conn.commit()
        fila = conn.execute("SELECT id, usuario FROM auditoria WHERE id = ?", (cur.lastrowid,)).fetchone()
        assert fila["id"] == fila[0] == cur.lastrowid and fila["usuario"] == "steven"
        assert dict(zip(fila.keys(), fila)) == {"id": cur.lastrowid, "usuario": "steven"}
    finally:
        conn.close()


@pg
def test_error_deshace_solo_la_sentencia(monkeypatch):
    """Como en SQLite: un INSERT que viola UNIQUE falla con IntegrityError y la transacción sigue viva."""
    import database
    database.inicializar_bd()
    conn = database.get_connection()
    try:
        conn.isolation_level = None
        conn.execute("BEGIN IMMEDIATE")
        conn.execute("INSERT INTO proyectos (id, nombre, tipo, formato_defecto, actualizado) VALUES (?,?,?,?,?)",
                     ("P1", "Uno", "Supervisión", "STP-MIVED", "x"))
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute("INSERT INTO proyectos (id, nombre, tipo, formato_defecto, actualizado) VALUES (?,?,?,?,?)",
                         ("P1", "Otra vez", "Supervisión", "STP-MIVED", "x"))
        conn.execute("COMMIT")
        assert conn.execute("SELECT COUNT(*) FROM proyectos").fetchone()[0] == 1
        # el disparador proyectos_servicio_inicial creó el servicio principal
        assert conn.execute("SELECT servicio FROM obra_servicios WHERE obra_id = 'P1'").fetchone()[0] == "Supervisión"
    finally:
        conn.close()


@pg
def test_funcion_de_obra_no_permitida(monkeypatch):
    import database
    database.inicializar_bd()
    conn = database.get_connection()
    try:
        conn.execute("INSERT INTO proyectos (id, nombre, tipo, formato_defecto, actualizado) VALUES ('P1','U','Supervisión','S','x')")
        conn.execute("INSERT INTO usuarios (usuario, nombre_visible, hash_contrasena, creado_en, actualizado) "
                     "VALUES ('Ana','Ana','h','x','x')")
        conn.commit()
        uid = conn.execute("SELECT id FROM usuarios WHERE usuario = 'ana'").fetchone()[0]  # CITEXT = NOCASE
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute("INSERT INTO membresias (usuario_id, obra_id, funciones, creada, actualizada) "
                         "VALUES (?, 'P1', '[\"inventada\"]', 'x', 'x')", (uid,))
    finally:
        conn.close()
