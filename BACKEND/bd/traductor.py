# backend/bd/traductor.py
# Suite S1: traduce el SQL que escribe el programa (dialecto SQLite, marcadores `?`) al de PostgreSQL.
#
# Solo se traduce lo que el programa usa de verdad (inventario del 26/11/2026). Todo lo que no está en esta lista
# pasa tal cual: si PostgreSQL no lo entiende, falla con su error, nunca se "adivina" otra consulta.
#   ?                         -> %s   (y todo % literal -> %%, porque psycopg lo interpreta)
#   BEGIN IMMEDIATE           -> BEGIN
#   INSERT OR IGNORE INTO ... -> INSERT INTO ... ON CONFLICT DO NOTHING
#   json_extract(x, '$.k')    -> (x)::jsonb ->> 'k'
#   CURRENT_TIMESTAMP         -> el mismo texto que da SQLite: 'AAAA-MM-DD HH:MM:SS' en UTC
#   LIKE                      -> ILIKE (en SQLite LIKE no distingue mayúsculas en ASCII)
#   PRAGMA foreign_keys ...   -> nada (en PostgreSQL las claves foráneas siempre se comprueban)
#   PRAGMA foreign_key_check  -> ninguna fila (PostgreSQL no deja guardar una clave foránea rota)
#   PRAGMA integrity_check    -> 'ok' (PostgreSQL no tiene esta comprobación de archivo: su diario WAL
#                                garantiza que una caída no deja páginas a medias)
#   PRAGMA table_info(t)      -> consulta a information_schema con las mismas columnas (cid, name, type, ...)
#   sqlite_master             -> la misma lista (type, name, tbl_name, sql) leída del catálogo de PostgreSQL
#   main.tabla                -> tabla
#   CREATE TABLE/INDEX/TRIGGER IF NOT EXISTS -> nada: en PostgreSQL el esquema nace completo
#                                (bd/esquema_postgres.sql; test_bd_esquema_igual comprueba que no falta nada)
# Las cadenas '...', los identificadores "..." y los comentarios -- no se tocan.
import re
from typing import List, Optional, Tuple

_SIN_EFECTO = "SELECT 1 WHERE FALSE"

_RE_TABLE_INFO = re.compile(r"^\s*PRAGMA\s+table_info\s*\(\s*'?([A-Za-z_][A-Za-z0-9_]*)'?\s*\)\s*;?\s*$", re.I)
_RE_PRAGMA_FK = re.compile(r"^\s*PRAGMA\s+(foreign_keys|foreign_key_check)\b.*$", re.I | re.S)
_RE_PRAGMA_INTEGRIDAD = re.compile(r"^\s*PRAGMA\s+(integrity_check|quick_check)\s*;?\s*$", re.I)
_RE_JSON_EXTRACT = re.compile(r"json_extract\(\s*([A-Za-z_][A-Za-z0-9_.]*)\s*,\s*'\$\.([A-Za-z_][A-Za-z0-9_]*)'\s*\)",
                              re.I)
_RE_INSERT_IGNORE = re.compile(r"\bINSERT\s+OR\s+IGNORE\s+INTO\b", re.I)
_RE_INSERT_TABLA = re.compile(r"^\s*INSERT\s+(?:OR\s+\w+\s+)?INTO\s+([A-Za-z_][A-Za-z0-9_]*)", re.I)
_RE_BEGIN = re.compile(r"^\s*BEGIN\s+(IMMEDIATE|EXCLUSIVE|DEFERRED)\b", re.I)
_RE_CURRENT_TS = re.compile(r"\bCURRENT_TIMESTAMP\b", re.I)
_RE_LIKE = re.compile(r"(?<![A-Za-z_])LIKE(?![A-Za-z_])", re.I)
_RE_RETURNING = re.compile(r"\bRETURNING\b", re.I)
_RE_CREATE_SI_NO_EXISTE = re.compile(r"^\s*CREATE\s+(?:UNIQUE\s+)?(?:TEMP\s+|TEMPORARY\s+)?(TABLE|INDEX|TRIGGER)\s+"
                                     r"IF\s+NOT\s+EXISTS\b", re.I)
_RE_MAIN = re.compile(r"(?<![A-Za-z0-9_.])main\.(?=[A-Za-z_])")  # main.tabla: el esquema principal de SQLite
_RE_SQLITE_MASTER = re.compile(r"\bsqlite_master\b", re.I)

_SQLITE_MASTER = """(
    SELECT 'table'::text AS type, table_name::text AS name, table_name::text AS tbl_name, NULL::text AS sql
    FROM information_schema.tables WHERE table_schema = current_schema() AND table_type = 'BASE TABLE'
    UNION ALL
    SELECT 'index', indexname::text, tablename::text, indexdef::text FROM pg_indexes WHERE schemaname = current_schema()
    UNION ALL
    SELECT DISTINCT 'trigger', trigger_name::text, event_object_table::text, NULL
    FROM information_schema.triggers WHERE trigger_schema = current_schema()
) AS sqlite_master"""

_TS_SQLITE = "to_char(now() AT TIME ZONE 'UTC', 'YYYY-MM-DD HH24:MI:SS')"

_SQL_TABLE_INFO = """
SELECT c.ordinal_position - 1 AS cid, c.column_name AS name, c.data_type AS type,
       CASE WHEN c.is_nullable = 'NO' THEN 1 ELSE 0 END AS notnull, c.column_default AS dflt_value,
       CASE WHEN EXISTS (SELECT 1 FROM information_schema.table_constraints t
                         JOIN information_schema.key_column_usage k
                           ON k.constraint_name = t.constraint_name AND k.table_schema = t.table_schema
                         WHERE t.constraint_type = 'PRIMARY KEY' AND t.table_schema = c.table_schema
                           AND t.table_name = c.table_name AND k.column_name = c.column_name) THEN 1 ELSE 0 END AS pk
FROM information_schema.columns c
WHERE c.table_schema = current_schema() AND c.table_name = '{tabla}'
ORDER BY c.ordinal_position
"""


def _trozos(sql: str) -> List[Tuple[bool, str]]:
    """Parte el SQL en (es_codigo, texto): las cadenas, identificadores entre comillas y comentarios van aparte."""
    trozos: List[Tuple[bool, str]] = []
    i, n, inicio = 0, len(sql), 0
    while i < n:
        c = sql[i]
        if c in ("'", '"'):
            if i > inicio:
                trozos.append((True, sql[inicio:i]))
            j = i + 1
            while j < n:
                if sql[j] == c:
                    if j + 1 < n and sql[j + 1] == c:  # comilla doblada = comilla literal
                        j += 2
                        continue
                    break
                j += 1
            trozos.append((False, sql[i:j + 1]))
            i = inicio = j + 1
        elif c == "-" and sql.startswith("--", i):
            if i > inicio:
                trozos.append((True, sql[inicio:i]))
            j = sql.find("\n", i)
            j = n if j < 0 else j
            trozos.append((False, sql[i:j]))
            i = inicio = j
        else:
            i += 1
    if inicio < n:
        trozos.append((True, sql[inicio:]))
    return trozos


def tabla_insertada(sql: str) -> Optional[str]:
    """La tabla de un INSERT (para devolver su id como `lastrowid`), o None si no es un INSERT."""
    m = _RE_INSERT_TABLA.match(sql)
    return m.group(1).lower() if m else None


def traducir(sql: str, devolver_id: bool = False) -> str:
    """El SQL listo para psycopg. Con devolver_id, un INSERT termina en RETURNING id."""
    m = _RE_TABLE_INFO.match(sql)
    if m:
        return _SQL_TABLE_INFO.format(tabla=m.group(1).lower())
    m = _RE_PRAGMA_INTEGRIDAD.match(sql)
    if m:
        return f"SELECT 'ok' AS {m.group(1).lower()}"
    if _RE_PRAGMA_FK.match(sql) or _RE_CREATE_SI_NO_EXISTE.match(sql):
        return _SIN_EFECTO
    ignorar = bool(_RE_INSERT_IGNORE.search(sql))
    partes = []
    for es_codigo, texto in _trozos(sql):
        if not es_codigo:
            partes.append(texto.replace("%", "%%"))
            continue
        texto = texto.replace("%", "%%")
        texto = _RE_BEGIN.sub("BEGIN", texto)
        texto = _RE_INSERT_IGNORE.sub("INSERT INTO", texto)
        texto = _RE_CURRENT_TS.sub(_TS_SQLITE, texto)
        texto = _RE_LIKE.sub("ILIKE", texto)
        texto = texto.replace("?", "%s")
        texto = _RE_SQLITE_MASTER.sub(lambda _m: _SQLITE_MASTER, texto)
        texto = _RE_MAIN.sub("", texto)
        partes.append(texto)
    salida = "".join(partes)
    # json_extract se aplica sobre el texto completo: su argumento '$.k' es una cadena y ya quedó como trozo aparte
    salida = _RE_JSON_EXTRACT.sub(lambda mm: f"(({mm.group(1)})::jsonb ->> '{mm.group(2)}')", salida)
    if ignorar or (devolver_id and not _RE_RETURNING.search(salida)):
        salida = salida.rstrip().rstrip(";").rstrip()
        if ignorar:
            salida += " ON CONFLICT DO NOTHING"
        if devolver_id and not _RE_RETURNING.search(salida):
            salida += " RETURNING id"
    return salida
