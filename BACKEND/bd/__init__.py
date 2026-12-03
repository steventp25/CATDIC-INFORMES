# backend/bd/__init__.py
# Suite S1: capa de base de datos que funciona con SQLite (hoy) y con PostgreSQL (backend definitivo).
#
# Elección del motor (se lee en cada conexión, como CATDIC_DB_PATH):
#   CATDIC_DB_URL vacío o sin definir -> SQLite en config.obtener_db_path() (lo de siempre, sin ningún cambio).
#   CATDIC_DB_URL=postgresql://...    -> PostgreSQL. El esquema se crea con bd/esquema_postgres.sql.
#
# Con SQLite, conectar() devuelve la conexión sqlite3 de siempre: el comportamiento actual no cambia en nada.
# Con PostgreSQL devuelve ConexionPG, que imita la parte de sqlite3.Connection que usa el programa (execute,
# cursor, commit, rollback, close, isolation_level, in_transaction, lastrowid, filas por nombre y por posición)
# y convierte los errores de psycopg en los de sqlite3, para que los `except sqlite3.IntegrityError` sigan valiendo.
import os
import sqlite3
from pathlib import Path
from typing import Any, Iterable, Optional

from bd import traductor

ENV_DB_URL = "CATDIC_DB_URL"
SQLITE = "sqlite"
POSTGRES = "postgres"

ESQUEMA_POSTGRES = Path(__file__).parent / "esquema_postgres.sql"
CANDADO_ESCRITURA = 0x0CA7D1C  # número fijo del candado consultivo «un escritor a la vez» (ConexionPG)

# Tablas cuyo `id` lo pone la base (INTEGER PRIMARY KEY AUTOINCREMENT en SQLite, IDENTITY en PostgreSQL):
# un INSERT en ellas devuelve el id, que se ofrece como cursor.lastrowid igual que en sqlite3.
TABLAS_CON_ID = frozenset({
    "auditoria", "certificaciones_tabla", "dudas_y_hallazgos", "equivalencias_nivel", "intentos_entrada",
    "membresias", "obra_datos_usuario", "obra_servicios", "pedido_fuentes", "pedidos", "planos",
    "propuestas_proyecto", "sesiones", "tablas_extraidas", "usuarios", "zonas_planta",
})


def url() -> str:
    return os.environ.get(ENV_DB_URL, "").strip()


def motor() -> str:
    u = url()
    return POSTGRES if u.startswith(("postgresql://", "postgres://")) else SQLITE


def es_postgres() -> bool:
    return motor() == POSTGRES


# ---------- PostgreSQL ----------

class Fila(tuple):
    """Fila que se lee por posición y por nombre, como sqlite3.Row (dict(fila) también funciona)."""

    def __new__(cls, nombres, valores):
        fila = super().__new__(cls, valores)
        fila._nombres = nombres
        return fila

    def keys(self):
        return list(self._nombres)

    def __getitem__(self, clave):
        if isinstance(clave, str):
            try:
                return tuple.__getitem__(self, self._nombres.index(clave))
            except ValueError:
                raise IndexError(f"No item with that key: {clave!r}") from None
        return tuple.__getitem__(self, clave)


def _convertir_error(exc):
    """El error de psycopg como el de sqlite3 que esperaría el programa (se conserva el original como causa)."""
    import psycopg
    e = psycopg.errors
    if isinstance(exc, (e.IntegrityError, e.RaiseException, e.DataError)):
        return sqlite3.IntegrityError(str(exc))
    if isinstance(exc, (e.LockNotAvailable, e.DeadlockDetected, e.SerializationFailure)):
        return sqlite3.OperationalError(f"database is locked ({exc})")
    if isinstance(exc, psycopg.ProgrammingError) or isinstance(exc, psycopg.OperationalError):
        return sqlite3.OperationalError(str(exc))
    return sqlite3.DatabaseError(str(exc))


class CursorPG:
    def __init__(self, conexion: "ConexionPG"):
        self._conexion = conexion
        self._cur = conexion._pg.cursor()
        self.lastrowid: Optional[int] = None
        self.rowcount = -1
        self._nombres: Optional[list] = None
        self._previa: Optional[tuple] = None  # la fila del RETURNING id, que el programa no pidió

    def execute(self, sql: str, parametros: Iterable[Any] = ()):
        tabla = traductor.tabla_insertada(sql)
        devolver_id = tabla in TABLAS_CON_ID and not traductor._RE_RETURNING.search(sql)
        consulta = traductor.traducir(sql, devolver_id=devolver_id)
        self._conexion._ejecutar(self._cur, consulta, tuple(parametros) if parametros is not None else ())
        self.rowcount = self._cur.rowcount
        self._nombres = [d.name for d in self._cur.description] if self._cur.description else None
        self.lastrowid = None
        if devolver_id and self._nombres:
            fila = self._cur.fetchone()
            self.lastrowid = fila[0] if fila else None
            self._nombres = None
        return self

    def _fila(self, valores):
        return None if valores is None else Fila(self._nombres, valores)

    def fetchone(self):
        if not self._nombres:
            return None
        return self._fila(self._cur.fetchone())

    def fetchall(self):
        if not self._nombres:
            return []
        return [Fila(self._nombres, v) for v in self._cur.fetchall()]

    def fetchmany(self, n: int = 1):
        if not self._nombres:
            return []
        return [Fila(self._nombres, v) for v in self._cur.fetchmany(n)]

    def __iter__(self):
        while True:
            fila = self.fetchone()
            if fila is None:
                return
            yield fila

    @property
    def description(self):
        return self._cur.description

    def close(self):
        self._cur.close()


class ConexionPG:
    """La parte de sqlite3.Connection que usa CATDIC Informes, sobre psycopg."""

    def __init__(self, dsn: str, espera_segundos: float):
        import psycopg
        self._pg = psycopg.connect(dsn, autocommit=True)
        # lock_timeout: la misma espera que SQLite ante otro escritor (ESPERA_BD_SEGUNDOS)
        self._pg.execute(f"SET lock_timeout = '{int(espera_segundos * 1000)}ms'")
        self._autocommit = False  # sqlite3 por defecto: abre transacción sola antes de escribir
        self._en_transaccion = False
        self.row_factory = None   # se acepta y se ignora: las filas ya se leen por nombre

    # isolation_level=None en sqlite3 = sin transacciones implícitas (el programa escribe BEGIN IMMEDIATE él mismo)
    @property
    def isolation_level(self):
        return None if self._autocommit else ""

    @isolation_level.setter
    def isolation_level(self, valor):
        self._autocommit = valor is None

    @property
    def in_transaction(self) -> bool:
        return self._en_transaccion

    def _ejecutar(self, cur, consulta: str, parametros: tuple):
        import psycopg
        palabra = consulta.lstrip().split(None, 1)[0].upper() if consulta.strip() else ""
        if palabra == "BEGIN":
            cur.execute("BEGIN")
            self._en_transaccion = True
            self._tomar_candado_escritura(cur)
            return
        if palabra in ("COMMIT", "END"):
            cur.execute("COMMIT")
            self._en_transaccion = False
            return
        if palabra == "ROLLBACK" and "TO" not in consulta.upper().split():
            cur.execute("ROLLBACK")
            self._en_transaccion = False
            return
        # Como sqlite3 sin isolation_level=None: una escritura abre la transacción si no la hay
        if not self._autocommit and not self._en_transaccion and palabra in ("INSERT", "UPDATE", "DELETE", "REPLACE"):
            cur.execute("BEGIN")
            self._en_transaccion = True
            self._tomar_candado_escritura(cur)
        try:
            if self._en_transaccion:
                # En SQLite un error deshace solo esa sentencia; en PostgreSQL anularía toda la transacción.
                cur.execute("SAVEPOINT catdic_sentencia")
                try:
                    cur.execute(consulta, parametros)
                except psycopg.Error:
                    cur.execute("ROLLBACK TO SAVEPOINT catdic_sentencia")
                    raise
                # RETURNING con resultados pendientes: RELEASE en un cursor aparte para no perderlos
                with self._pg.cursor() as otro:
                    otro.execute("RELEASE SAVEPOINT catdic_sentencia")
            else:
                cur.execute(consulta, parametros)
        except psycopg.Error as exc:
            raise _convertir_error(exc) from exc

    def _tomar_candado_escritura(self, cur):
        """
        El mismo orden que SQLite: un solo escritor a la vez en toda la base. En SQLite, BEGIN IMMEDIATE (o la primera
        escritura) toma el candado de escritura de todo el archivo, y el programa cuenta con eso para leer-y-actualizar
        sin pisarse (versiones, números de visita, ids). Aquí lo da un candado consultivo de la transacción, que se
        suelta solo con COMMIT o ROLLBACK. Los lectores no esperan, igual que en SQLite. La espera máxima es
        lock_timeout (ESPERA_BD_SEGUNDOS); si se agota, sale 'database is locked' como en SQLite.
        """
        import psycopg
        try:
            cur.execute("SELECT pg_advisory_xact_lock(%s)", (CANDADO_ESCRITURA,))
        except psycopg.Error as exc:
            cur.execute("ROLLBACK")
            self._en_transaccion = False
            raise _convertir_error(exc) from exc

    def cursor(self) -> CursorPG:
        return CursorPG(self)

    def execute(self, sql: str, parametros: Iterable[Any] = ()) -> CursorPG:
        return self.cursor().execute(sql, parametros)

    def executescript(self, sql: str):
        import psycopg
        try:
            self._pg.execute(sql)
        except psycopg.Error as exc:
            raise _convertir_error(exc) from exc

    def create_function(self, *args, **kwargs):
        """Sin efecto: en PostgreSQL la identidad va en variables de sesión (fijar_identidad)."""

    def commit(self):
        if self._en_transaccion:
            self._pg.execute("COMMIT")
            self._en_transaccion = False

    def rollback(self):
        if self._en_transaccion:
            self._pg.execute("ROLLBACK")
            self._en_transaccion = False

    def close(self):
        try:
            self.rollback()  # como sqlite3: lo no confirmado se pierde al cerrar
        finally:
            self._pg.close()

    def __enter__(self):
        return self

    def __exit__(self, tipo, valor, traza):
        # Igual que sqlite3: el bloque `with` confirma o deshace, pero NO cierra
        if tipo is None:
            self.commit()
        else:
            self.rollback()
        return False

    def fijar_identidad(self, usuario_id: Optional[int], login: Optional[str]):
        """Lo que en SQLite hacen los disparadores TEMP: el usuario de la petición, para los disparadores fijos."""
        self._pg.execute("SELECT set_config('catdic.usuario_id', %s, false), set_config('catdic.usuario_login', %s, false)",
                         ("" if usuario_id is None else str(usuario_id), login or ""))


# ---------- Comunes ----------

def conectar(ruta_sqlite: Path, espera_segundos: float):
    """Conexión al motor configurado. Con SQLite es exactamente la de siempre."""
    if es_postgres():
        return ConexionPG(url(), espera_segundos)
    conn = sqlite3.connect(ruta_sqlite, timeout=espera_segundos)
    conn.row_factory = sqlite3.Row
    return conn


ENV_PG_DUMP = "CATDIC_PG_DUMP"


def respaldar_postgres(destino: Path) -> Path:
    """Respaldo completo con pg_dump (formato propio, se restaura con pg_restore). Sin pg_dump no se sigue."""
    import shutil
    import subprocess
    ejecutable = os.environ.get(ENV_PG_DUMP, "").strip() or shutil.which("pg_dump")
    if not ejecutable:
        raise sqlite3.OperationalError("No se encontró pg_dump para respaldar la base antes del cambio: "
                                       f"instálalo o indica su ruta en {ENV_PG_DUMP}. No se cambió nada.")
    destino = Path(destino)
    if destino.exists():
        raise sqlite3.OperationalError(f"El respaldo {destino.name} ya existe: no se pisa.")
    r = subprocess.run([ejecutable, "--format=custom", f"--file={destino}", f"--dbname={url()}"],
                       capture_output=True, text=True)
    if r.returncode != 0 or not destino.exists():
        raise sqlite3.OperationalError(f"pg_dump falló ({r.returncode}): {r.stderr.strip()[:300]}. No se cambió nada.")
    return destino


def crear_esquema_postgres(conn: ConexionPG) -> bool:
    """Crea el esquema completo si la base está vacía. Devuelve True si lo creó."""
    existe = conn.execute("SELECT 1 FROM information_schema.tables WHERE table_schema = current_schema() "
                          "AND table_name = 'proyectos'").fetchone()
    if existe:
        return False
    conn.executescript(ESQUEMA_POSTGRES.read_text(encoding="utf-8"))
    return True
