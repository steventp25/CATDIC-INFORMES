# BACKEND/bd/migrar_a_postgres.py
# Suite S3: migración segura de SQLite (catdic_local.db) -> PostgreSQL 17 con respaldo verificado previo,
# carga completa preservando IDs, verificación automática de conteos por tabla + checksums por fila,
# y generación opcional de respaldo .dump + .sha256 en carpeta Synology NAS.
#
# Reglas de seguridad (D4 / GUIA-MIGRACION-SYNOLOGY.md):
# - Nunca modifica la BD SQLite origen: primero crea una copia consistente (sqlite3.backup), comprueba
#   PRAGMA integrity_check == 'ok' y lee únicamente desde la copia verificada en modo solo lectura.
# - Nunca sobrescribe respaldos ni archivos .dump (añade sufijo v2, v3…).
# - Nunca toca un PostgreSQL destino que ya tenga filas (salvo bandera explícita), y aborta si difiere
#   un solo conteo o un solo checksum de fila.
# - Uso CLI:
#     python -m bd.migrar_a_postgres --origen <copia.db> --respaldos <dir> --solo-ensayo
#     python -m bd.migrar_a_postgres --origen <copia.db> --respaldos <dir> --pg-url postgresql://... --synology-backups Z:\CATDIC-SUITE-BACKUPS
import argparse
from contextlib import contextmanager
from datetime import datetime
import hashlib
import json
import os
from pathlib import Path
import sqlite3
import sys
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple

import bd
from bd import migraciones
import database

# Orden topológico de las 23 tablas de CATDIC Informes + Fundación F2 (padres antes que hijos).
ORDEN_TABLAS: Tuple[str, ...] = (
    "usuarios",
    "proyectos",
    "planos",
    "visitas",
    "elementos_diseno",
    "elementos_visita",
    "pedidos",
    "dudas_y_hallazgos",
    "auditoria",
    "ordenes_trabajo",
    "obra_datos_usuario",
    "tablas_extraidas",
    "certificaciones_tabla",
    "trabajos",
    "trabajo_eventos",
    "propuestas_proyecto",
    "equivalencias_nivel",
    "zonas_planta",
    "sesiones",
    "intentos_entrada",
    "membresias",
    "obra_servicios",
    "pedido_fuentes",
)

# Tablas con disparadores de usuario en PostgreSQL que deben pausarse durante la carga bruta para no duplicar
# filas (ej. proyectos_servicio_inicial) ni alterar usuario_id/origen ya migrados.
TABLAS_CON_DISPARADORES_PG: Tuple[str, ...] = (
    "proyectos",
    "dudas_y_hallazgos",
    "auditoria",
    "trabajos",
    "membresias",
)

CLAVE_ORDEN_POR_TABLA: Dict[str, Tuple[str, ...]] = {
    "proyectos": ("id",),
    "visitas": ("id",),
    "elementos_diseno": ("uid",),
    "elementos_visita": ("uid",),
    "ordenes_trabajo": ("doc_id",),
    "trabajos": ("id",),
    "trabajo_eventos": ("trabajo_id", "n"),
}


class ErrorMigracionS3(RuntimeError):
    """Error controlado en cualquier paso de la migración S3."""


class ErrorVerificacionMigracion(ErrorMigracionS3):
    """Los conteos o checksums de fila del destino no coinciden 100 % con el origen."""

    def __init__(self, mensaje: str, comparacion: Dict[str, Any]):
        super().__init__(mensaje)
        self.comparacion = comparacion


def sha256_archivo(ruta: Path) -> str:
    h = hashlib.sha256()
    with open(ruta, "rb") as f:
        for trozo in iter(lambda: f.read(1 << 20), b""):
            h.update(trozo)
    return h.hexdigest()


def _ruta_sin_sobrescribir(carpeta: Path, nombre_base: str, extension: str) -> Path:
    carpeta.mkdir(parents=True, exist_ok=True)
    destino = carpeta / f"{nombre_base}{extension}"
    n = 2
    while destino.exists():
        destino = carpeta / f"{nombre_base}_v{n}{extension}"
        n += 1
    return destino


def respaldar_sqlite_verificado(origen: Path, carpeta_respaldos: Path) -> Dict[str, Any]:
    """
    Crea una copia consistente del SQLite origen (API sqlite3.backup) en `carpeta_respaldos`,
    verifica PRAGMA integrity_check == 'ok' y devuelve ruta + sha256 + tamaño.
    """
    origen = Path(origen).resolve()
    if not origen.is_file():
        raise ErrorMigracionS3(f"La base SQLite de origen no existe: {origen}")

    ahora = datetime.now().strftime("%Y%m%d-%H%M%S")
    destino = _ruta_sin_sobrescribir(Path(carpeta_respaldos).resolve(), f"{origen.stem}.pre-s3-{ahora}", ".db")

    src = sqlite3.connect(f"file:{origen.as_posix()}?mode=ro", uri=True)
    dst = sqlite3.connect(destino)
    try:
        src.backup(dst)
    finally:
        dst.close()
        src.close()

    chk_conn = sqlite3.connect(f"file:{destino.as_posix()}?mode=ro", uri=True)
    try:
        estado_int = chk_conn.execute("PRAGMA integrity_check").fetchall()
        if estado_int != [("ok",)]:
            raise ErrorMigracionS3(f"El respaldo falló PRAGMA integrity_check: {estado_int}")
    finally:
        chk_conn.close()

    digest = sha256_archivo(destino)
    sidecar = destino.with_suffix(destino.suffix + ".sha256")
    sidecar.write_text(f"{digest}  {destino.name}\n", encoding="utf-8")

    return {
        "ruta": str(destino),
        "sha256": digest,
        "sidecar_sha256": str(sidecar),
        "bytes": destino.stat().st_size,
        "integrity_check": "ok",
    }


def _normalizar_valor(v: Any) -> Any:
    if v is None:
        return None
    if isinstance(v, bytes):
        return {"__bytes__": v.hex()}
    if isinstance(v, (int, float, bool, str)):
        return v
    return str(v)


def hash_fila(valores: Sequence[Any]) -> str:
    canon = json.dumps([_normalizar_valor(v) for v in valores], ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(canon.encode("utf-8")).hexdigest()


def _columnas_orden_tabla(tabla: str, columnas: Sequence[str]) -> Tuple[str, ...]:
    preferidas = CLAVE_ORDEN_POR_TABLA.get(tabla)
    if preferidas and all(c in columnas for c in preferidas):
        return preferidas
    if "id" in columnas:
        return ("id",)
    return tuple(columnas)


def _tablas_sqlite(conn: sqlite3.Connection) -> List[str]:
    return [
        r[0]
        for r in conn.execute(
            "SELECT name FROM sqlite_master WHERE type = 'table' "
            "AND name NOT LIKE 'sqlite_%' AND name != 'alembic_version' ORDER BY name"
        ).fetchall()
    ]


def _columnas_sqlite(conn: sqlite3.Connection, tabla: str) -> List[str]:
    return [r[1] for r in conn.execute(f'PRAGMA table_info("{tabla}")').fetchall()]


def _leer_tabla_sqlite(conn: sqlite3.Connection, tabla: str) -> Tuple[List[str], List[Tuple[Any, ...]]]:
    cols = _columnas_sqlite(conn, tabla)
    orden = _columnas_orden_tabla(tabla, cols)
    col_sql = ", ".join(f'"{c}"' for c in cols)
    ord_sql = ", ".join(f'"{c}"' for c in orden)
    filas = [tuple(r) for r in conn.execute(f'SELECT {col_sql} FROM "{tabla}" ORDER BY {ord_sql}').fetchall()]
    return cols, filas


def _resumen_tabla(cols: Sequence[str], filas: Sequence[Tuple[Any, ...]]) -> Dict[str, Any]:
    hashes = sorted(hash_fila(f) for f in filas)
    h_tabla = hashlib.sha256("\n".join(hashes).encode("utf-8")).hexdigest()
    return {
        "columnas": list(cols),
        "conteo": len(filas),
        "checksum_tabla": h_tabla,
        "hashes_filas": hashes,
    }


def calcular_resumen_sqlite(ruta_sqlite: Path, tablas: Sequence[str] = ORDEN_TABLAS) -> Dict[str, Any]:
    """Calcula conteos y checksums deterministas por fila de todas las tablas de una BD SQLite (solo lectura)."""
    ruta_sqlite = Path(ruta_sqlite).resolve()
    conn = sqlite3.connect(f"file:{ruta_sqlite.as_posix()}?mode=ro", uri=True)
    try:
        existentes = set(_tablas_sqlite(conn))
        tablas_objetivo = [t for t in tablas if t in existentes]
        extras = sorted(existentes - set(tablas))
        detalle: Dict[str, Dict[str, Any]] = {}
        total_filas = 0
        for t in tablas_objetivo:
            cols, filas = _leer_tabla_sqlite(conn, t)
            info = _resumen_tabla(cols, filas)
            detalle[t] = info
            total_filas += info["conteo"]
        return {
            "motor": "sqlite",
            "ruta": str(ruta_sqlite),
            "tablas": detalle,
            "tablas_extra_no_migradas": extras,
            "total_tablas": len(detalle),
            "total_filas": total_filas,
        }
    finally:
        conn.close()


def calcular_resumen_postgres(pg_url: str, tablas: Sequence[str] = ORDEN_TABLAS) -> Dict[str, Any]:
    """Calcula conteos y checksums deterministas por fila de todas las tablas de PostgreSQL 17."""
    import psycopg

    with psycopg.connect(pg_url) as conn:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT table_name FROM information_schema.tables "
                "WHERE table_schema = current_schema() AND table_type = 'BASE TABLE'"
            )
            existentes = {r[0] for r in cur.fetchall()}
            detalle: Dict[str, Dict[str, Any]] = {}
            total_filas = 0
            for t in tablas:
                if t not in existentes:
                    continue
                cur.execute(
                    "SELECT column_name FROM information_schema.columns "
                    "WHERE table_schema = current_schema() AND table_name = %s ORDER BY ordinal_position",
                    (t,),
                )
                cols = [r[0] for r in cur.fetchall()]
                orden = _columnas_orden_tabla(t, cols)
                col_sql = ", ".join(f'"{c}"' for c in cols)
                ord_sql = ", ".join(f'"{c}"' for c in orden)
                cur.execute(f'SELECT {col_sql} FROM "{t}" ORDER BY {ord_sql}')
                filas = [tuple(r) for r in cur.fetchall()]
                info = _resumen_tabla(cols, filas)
                detalle[t] = info
                total_filas += info["conteo"]
    return {
        "motor": "postgres",
        "tablas": detalle,
        "total_tablas": len(detalle),
        "total_filas": total_filas,
    }


def comparar_resumenes(origen: Dict[str, Any], destino: Dict[str, Any]) -> Dict[str, Any]:
    """Compara tabla por tabla los conteos y checksums de fila entre origen y destino."""
    diferencias: List[Dict[str, Any]] = []
    tablas_iguales = 0
    todas = list(dict.fromkeys([*origen["tablas"].keys(), *destino["tablas"].keys()]))

    for t in todas:
        a = origen["tablas"].get(t)
        b = destino["tablas"].get(t)
        if a is None or b is None:
            diferencias.append({
                "tabla": t,
                "motivo": "tabla_faltante",
                "en_origen": a is not None,
                "en_destino": b is not None,
            })
            continue
        if a["conteo"] == b["conteo"] and a["checksum_tabla"] == b["checksum_tabla"]:
            tablas_iguales += 1
            continue
        faltan = sorted(set(a["hashes_filas"]) - set(b["hashes_filas"]))[:10]
        sobran = sorted(set(b["hashes_filas"]) - set(a["hashes_filas"]))[:10]
        diferencias.append({
            "tabla": t,
            "motivo": "conteo_o_checksum_distinto",
            "conteo_origen": a["conteo"],
            "conteo_destino": b["conteo"],
            "checksum_origen": a["checksum_tabla"],
            "checksum_destino": b["checksum_tabla"],
            "muestra_hashes_faltantes": faltan,
            "muestra_hashes_sobrantes": sobran,
        })

    return {
        "ok": len(diferencias) == 0,
        "tablas_comparadas": len(todas),
        "tablas_iguales": tablas_iguales,
        "diferencias": diferencias,
    }


def _resumen_compacto(resumen: Dict[str, Any]) -> Dict[str, Any]:
    """Elimina la lista completa de hashes individuales para dejar el reporte JSON legible."""
    return {
        "motor": resumen["motor"],
        "total_tablas": resumen["total_tablas"],
        "total_filas": resumen["total_filas"],
        "tablas": {
            t: {"conteo": info["conteo"], "checksum_tabla": info["checksum_tabla"]}
            for t, info in resumen["tablas"].items()
        },
        **({"tablas_extra_no_migradas": resumen["tablas_extra_no_migradas"]}
           if "tablas_extra_no_migradas" in resumen else {}),
    }


@contextmanager
def _entorno_pg(pg_url: str):
    anterior = os.environ.get(bd.ENV_DB_URL)
    os.environ[bd.ENV_DB_URL] = pg_url
    try:
        yield
    finally:
        if anterior is None:
            os.environ.pop(bd.ENV_DB_URL, None)
        else:
            os.environ[bd.ENV_DB_URL] = anterior


def migrar_sqlite_a_sqlite_ensayo(
    origen_sqlite: Path,
    destino_sqlite: Path,
    carpeta_respaldos: Path,
) -> Dict[str, Any]:
    """
    Ensayo completo de carga tabla-por-tabla + verificación de conteos y checksums sobre una BD SQLite destino
    (útil en PCs sin PostgreSQL levantado todavía para probar la integridad del pipeline S3).
    """
    respaldo = respaldar_sqlite_verificado(origen_sqlite, carpeta_respaldos)
    copia_verificada = Path(respaldo["ruta"])
    resumen_origen = calcular_resumen_sqlite(copia_verificada)

    destino_sqlite = Path(destino_sqlite).resolve()
    if destino_sqlite.exists():
        raise ErrorMigracionS3(f"El destino de ensayo ya existe (no se pisa): {destino_sqlite}")

    anterior_db = os.environ.get("CATDIC_DB_PATH")
    anterior_url = os.environ.get(bd.ENV_DB_URL)
    try:
        os.environ["CATDIC_DB_PATH"] = str(destino_sqlite)
        os.environ.pop(bd.ENV_DB_URL, None)
        migraciones.aplicar_migraciones(respaldar=False, usuario="migracion_s3")
    finally:
        if anterior_db is None:
            os.environ.pop("CATDIC_DB_PATH", None)
        else:
            os.environ["CATDIC_DB_PATH"] = anterior_db
        if anterior_url is not None:
            os.environ[bd.ENV_DB_URL] = anterior_url

    src = sqlite3.connect(f"file:{copia_verificada.as_posix()}?mode=ro", uri=True)
    dst = sqlite3.connect(destino_sqlite)
    try:
        dst.execute("PRAGMA foreign_keys = OFF;")
        # Limpiar fila de auditoría creada por aplicar_migraciones antes de copiar datos exactos del origen
        dst.execute("DELETE FROM auditoria")
        # Deshabilitar temporalmente el disparador de proyectos para no duplicar obra_servicios
        dst.execute("DROP TRIGGER IF EXISTS proyectos_servicio_inicial")
        for tabla in resumen_origen["tablas"]:
            cols, filas = _leer_tabla_sqlite(src, tabla)
            if not filas:
                continue
            col_sql = ", ".join(f'"{c}"' for c in cols)
            marcas = ", ".join("?" * len(cols))
            dst.executemany(f'INSERT INTO "{tabla}" ({col_sql}) VALUES ({marcas})', filas)
        # Restaurar disparador de F2 y verificar FKs
        import migracion_fundacion
        dst.execute(migracion_fundacion.DISPARADORES["proyectos_servicio_inicial"])
        dst.commit()
        dst.execute("PRAGMA foreign_keys = ON;")
        violaciones = dst.execute("PRAGMA foreign_key_check").fetchall()
        if violaciones:
            raise ErrorMigracionS3(f"La copia de ensayo falló PRAGMA foreign_key_check: {len(violaciones)} violaciones")
    finally:
        src.close()
        dst.close()

    resumen_destino = calcular_resumen_sqlite(destino_sqlite)
    comparacion = comparar_resumenes(resumen_origen, resumen_destino)
    if not comparacion["ok"]:
        raise ErrorVerificacionMigracion("La verificación S3 detectó diferencias entre origen y destino.", comparacion)

    return {
        "estado": "ok",
        "modo": "ensayo_sqlite",
        "respaldo_origen": respaldo,
        "origen": _resumen_compacto(resumen_origen),
        "destino": _resumen_compacto(resumen_destino),
        "comparacion": comparacion,
    }


def migrar_sqlite_a_postgres(
    origen_sqlite: Path,
    carpeta_respaldos: Path,
    pg_url: Optional[str] = None,
    carpeta_synology_backups: Optional[Path] = None,
    solo_ensayo: bool = False,
    permitir_destino_no_vacio: bool = False,
    usuario: str = "steven",
) -> Dict[str, Any]:
    """
    Pipeline oficial S3:
    1. Respaldo consistente y verificado (integrity_check + sha256) de la BD SQLite origen.
    2. Conteos por tabla y checksums por fila del origen (solo lectura sobre la copia verificada).
    3. Si `solo_ensayo=True`, devuelve el inventario verificado sin requerir PostgreSQL activo.
    4. Aplica Alembic head en PostgreSQL 17, carga todas las tablas en orden FK preservando IDs exactos,
       ajusta secuencias IDENTITY y verifica conteos + checksums 1:1.
    5. Registra auditoría `MIGRACION_S3_POSTGRES` y, si se indica `carpeta_synology_backups`,
       genera el respaldo inicial `.dump` + `.sha256` en el Synology NAS.
    """
    respaldo = respaldar_sqlite_verificado(origen_sqlite, carpeta_respaldos)
    copia_verificada = Path(respaldo["ruta"])
    resumen_origen = calcular_resumen_sqlite(copia_verificada)

    if solo_ensayo:
        return {
            "estado": "ok",
            "modo": "solo_ensayo",
            "fecha": datetime.now().isoformat(),
            "respaldo_origen": respaldo,
            "origen": _resumen_compacto(resumen_origen),
            "destino": None,
            "comparacion": None,
            "dump_synology": None,
        }

    url_destino = (pg_url or bd.url()).strip()
    if not url_destino.startswith(("postgresql://", "postgres://")):
        raise ErrorMigracionS3("Define --pg-url (o CATDIC_DB_URL) apuntando a PostgreSQL 17.")

    import psycopg

    # 1. Asegurar esquema Alembic en PostgreSQL 17
    with _entorno_pg(url_destino):
        migraciones.aplicar_migraciones(respaldar=False, usuario=usuario)

    # 2. Carga transaccional preservando IDs exactos
    src = sqlite3.connect(f"file:{copia_verificada.as_posix()}?mode=ro", uri=True)
    try:
        with psycopg.connect(url_destino) as pg_conn:
            with pg_conn.cursor() as cur:
                # Limpiar fila de auditoría generada durante el arranque del esquema vacío antes de comprobar vacío
                cur.execute("DELETE FROM auditoria WHERE accion = 'UPGRADE_ALEMBIC'")
                if not permitir_destino_no_vacio:
                    for tabla in resumen_origen["tablas"]:
                        cur.execute(f'SELECT COUNT(*) FROM "{tabla}"')
                        n = cur.fetchone()[0]
                        if n > 0:
                            raise ErrorMigracionS3(
                                f"El destino PostgreSQL ya tiene {n} fila(s) en '{tabla}'. "
                                "Usa una base vacía para S3 para evitar colisiones o sobrescritura."
                            )

                for t_trig in TABLAS_CON_DISPARADORES_PG:
                    cur.execute(f'ALTER TABLE "{t_trig}" DISABLE TRIGGER USER')
                try:
                    for tabla in resumen_origen["tablas"]:
                        cols, filas = _leer_tabla_sqlite(src, tabla)
                        if not filas:
                            continue
                        col_sql = ", ".join(f'"{c}"' for c in cols)
                        marcas = ", ".join(["%s"] * len(cols))
                        cur.executemany(
                            f'INSERT INTO "{tabla}" ({col_sql}) VALUES ({marcas})',
                            filas,
                        )
                finally:
                    for t_trig in TABLAS_CON_DISPARADORES_PG:
                        cur.execute(f'ALTER TABLE "{t_trig}" ENABLE TRIGGER USER')

                # Ajustar secuencias IDENTITY para que los próximos INSERT continúen después del MAX(id)
                for tabla in sorted(bd.TABLAS_CON_ID):
                    if tabla not in resumen_origen["tablas"]:
                        continue
                    cur.execute(f'SELECT MAX(id) FROM "{tabla}"')
                    max_id = cur.fetchone()[0]
                    if max_id is not None:
                        cur.execute(
                            "SELECT setval(pg_get_serial_sequence(%s, 'id'), %s, true)",
                            (tabla, int(max_id)),
                        )
            pg_conn.commit()
    finally:
        src.close()

    # 3. Verificación 1:1 de conteos y checksums por fila (antes de insertar la fila final de auditoría)
    resumen_destino = calcular_resumen_postgres(url_destino, tablas=tuple(resumen_origen["tablas"].keys()))
    comparacion = comparar_resumenes(resumen_origen, resumen_destino)
    if not comparacion["ok"]:
        raise ErrorVerificacionMigracion(
            f"Verificación S3 fallida en {len(comparacion['diferencias'])} tabla(s).",
            comparacion,
        )

    # 4. Registrar fila de auditoría en PostgreSQL
    ahora_iso = datetime.now().isoformat()
    detalle_aud = {
        "origen_sqlite": Path(origen_sqlite).name,
        "respaldo_pre_s3": Path(respaldo["ruta"]).name,
        "respaldo_sha256": respaldo["sha256"],
        "tablas_verificadas": comparacion["tablas_iguales"],
        "total_filas": resumen_origen["total_filas"],
    }
    with psycopg.connect(url_destino) as pg_conn:
        with pg_conn.cursor() as cur:
            cur.execute(
                """
                INSERT INTO auditoria (fecha_hora, usuario, modulo, accion, entidad_id, detalle_json)
                VALUES (%s, %s, 'SISTEMA', 'MIGRACION_S3_POSTGRES', 'postgres17', %s)
                """,
                (ahora_iso, usuario, json.dumps(detalle_aud, ensure_ascii=False)),
            )
        pg_conn.commit()

    # 5. Respaldo .dump verificado en Synology NAS (si se indicó la carpeta)
    dump_info: Optional[Dict[str, Any]] = None
    if carpeta_synology_backups is not None:
        carpeta_syn = Path(carpeta_synology_backups).resolve()
        marca = datetime.now().strftime("%Y%m%d-%H%M%S")
        destino_dump = _ruta_sin_sobrescribir(carpeta_syn, f"catdic_s3_{marca}", ".dump")
        with _entorno_pg(url_destino):
            bd.respaldar_postgres(destino_dump)
        dump_sha = sha256_archivo(destino_dump)
        dump_sidecar = destino_dump.with_suffix(".dump.sha256")
        dump_sidecar.write_text(f"{dump_sha}  {destino_dump.name}\n", encoding="utf-8")
        dump_info = {
            "ruta": str(destino_dump),
            "sha256": dump_sha,
            "sidecar_sha256": str(dump_sidecar),
            "bytes": destino_dump.stat().st_size,
        }

    return {
        "estado": "ok",
        "modo": "postgres",
        "fecha": ahora_iso,
        "respaldo_origen": respaldo,
        "origen": _resumen_compacto(resumen_origen),
        "destino": _resumen_compacto(resumen_destino),
        "comparacion": comparacion,
        "dump_synology": dump_info,
    }


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(
        description="Suite S3: migra una copia de catdic_local.db a PostgreSQL 17 con verificación de conteos y checksums."
    )
    parser.add_argument("--origen", required=True, help="Ruta a la BD SQLite origen (o copia de ensayo).")
    parser.add_argument("--respaldos", required=True, help="Carpeta donde guardar el respaldo verificado pre-S3.")
    parser.add_argument("--pg-url", default=None, help="URL PostgreSQL 17 destino (por defecto CATDIC_DB_URL).")
    parser.add_argument("--synology-backups", default=None, help="Carpeta en Synology NAS para guardar el .dump final.")
    parser.add_argument("--solo-ensayo", action="store_true", help="Solo respalda, verifica integrity_check y calcula checksums.")
    parser.add_argument("--destino-sqlite", default=None, help="Modo ensayo local: copia y verifica en otra BD SQLite.")
    parser.add_argument("--reporte", default=None, help="Ruta opcional para guardar el reporte JSON de verificación.")
    parser.add_argument("--usuario", default="steven", help="Usuario para la fila de auditoría.")
    args = parser.parse_args(argv)

    try:
        if args.destino_sqlite:
            resultado = migrar_sqlite_a_sqlite_ensayo(
                Path(args.origen),
                Path(args.destino_sqlite),
                Path(args.respaldos),
            )
        else:
            resultado = migrar_sqlite_a_postgres(
                origen_sqlite=Path(args.origen),
                carpeta_respaldos=Path(args.respaldos),
                pg_url=args.pg_url,
                carpeta_synology_backups=Path(args.synology_backups) if args.synology_backups else None,
                solo_ensayo=args.solo_ensayo,
                usuario=args.usuario,
            )
    except ErrorMigracionS3 as exc:
        print(json.dumps({"estado": "error", "detalle": str(exc)}, ensure_ascii=False, indent=2), file=sys.stderr)
        return 1

    texto = json.dumps(resultado, ensure_ascii=False, indent=2)
    if args.reporte:
        ruta_rep = Path(args.reporte)
        ruta_rep.parent.mkdir(parents=True, exist_ok=True)
        ruta_rep.write_text(texto + "\n", encoding="utf-8")
    print(texto)
    return 0


if __name__ == "__main__":
    sys.exit(main())
