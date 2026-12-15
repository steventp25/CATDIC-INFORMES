"""Esquema inicial completo CATDIC Informes + Fundación F2 (SQLite y PostgreSQL 17).

Revision ID: 0001_esquema_inicial_f2
Revises:
Create Date: 2026-12-03 10:50:00
"""
from pathlib import Path
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

import bd
import database
import migracion_fundacion

revision: str = "0001_esquema_inicial_f2"
down_revision: Union[str, Sequence[str], None] = None
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_SQL_TABLAS_BASE_SQLITE = (
    """
    CREATE TABLE IF NOT EXISTS proyectos (
        id TEXT PRIMARY KEY,
        nombre TEXT NOT NULL,
        tipo TEXT NOT NULL CHECK(tipo IN ('Supervisión', 'Levantamiento')),
        formato_defecto TEXT NOT NULL,
        cliente TEXT DEFAULT '',
        supervisor TEXT DEFAULT '',
        residente_obra TEXT DEFAULT '',
        no_solicitud TEXT DEFAULT '',
        no_licencia TEXT DEFAULT '',
        estado_obra TEXT DEFAULT '',
        avance_obra INTEGER DEFAULT 0,
        estado_informe TEXT DEFAULT '',
        avance_informe INTEGER DEFAULT 0,
        fecha_comprometida TEXT DEFAULT '',
        fecha_real TEXT DEFAULT '',
        prioridad TEXT DEFAULT 'Media' CHECK(prioridad IN ('Alta', 'Media', 'Baja')),
        proxima_accion TEXT DEFAULT '',
        observaciones TEXT DEFAULT '',
        carpeta_dropbox TEXT DEFAULT '',
        planos_sellados TEXT DEFAULT '',
        carpeta_salida TEXT DEFAULT 'INFORMES/2.DATA PROCESADA',
        version INTEGER DEFAULT 1,
        actualizado TEXT NOT NULL,
        direccion_obra TEXT DEFAULT '',
        provincia TEXT DEFAULT '',
        sector TEXT DEFAULT '',
        inicio_obra TEXT DEFAULT '',
        codia_residente TEXT DEFAULT ''
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS elementos_diseno (
        uid TEXT PRIMARY KEY,
        proyecto_id TEXT NOT NULL REFERENCES proyectos(id) ON DELETE CASCADE,
        id_elemento TEXT NOT NULL,
        tipo_elemento TEXT NOT NULL,
        nivel_rango TEXT NOT NULL,
        ejes TEXT NOT NULL,
        hoja_plano_origen TEXT NOT NULL,
        archivo_plano_origen TEXT NOT NULL,
        datos_diseno_json TEXT NOT NULL,
        estado_campos_json TEXT NOT NULL,
        recorte_planta_json TEXT DEFAULT '{}',
        recorte_detalle_json TEXT DEFAULT '{}',
        actualizado TEXT NOT NULL,
        fuente_json TEXT DEFAULT '{}',
        pendientes_json TEXT DEFAULT '[]',
        plano_id INTEGER,
        revisar_motivo TEXT DEFAULT '',
        UNIQUE(proyecto_id, id_elemento, nivel_rango, ejes)
    )
    """,
    database._sql_tabla_visitas("visitas"),
    """
    CREATE TABLE IF NOT EXISTS elementos_visita (
        uid TEXT PRIMARY KEY,
        visita_id TEXT NOT NULL REFERENCES visitas(id) ON DELETE CASCADE,
        orden_en_log INTEGER NOT NULL,
        etiqueta_original TEXT NOT NULL,
        id_elemento TEXT NOT NULL,
        tipo_elemento TEXT NOT NULL,
        nivel TEXT NOT NULL,
        ejes TEXT NOT NULL,
        fotos_json TEXT NOT NULL,
        medidas_acero_campo_json TEXT DEFAULT '{}',
        escaneos_json TEXT DEFAULT '[]',
        elemento_diseno_uid TEXT REFERENCES elementos_diseno(uid)
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS dudas_y_hallazgos (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        proyecto_id TEXT NOT NULL REFERENCES proyectos(id) ON DELETE CASCADE,
        visita_id TEXT REFERENCES visitas(id) ON DELETE CASCADE,
        id_elemento TEXT NOT NULL,
        categoria TEXT NOT NULL CHECK(categoria IN ('DUDA_BLOQUEANTE', 'HALLAZGO_INTERNO')),
        campo_afectado TEXT NOT NULL,
        descripcion_pregunta TEXT NOT NULL,
        respuesta_usuario TEXT DEFAULT '',
        resuelta INTEGER DEFAULT 0,
        creado TEXT NOT NULL,
        resuelto_en TEXT DEFAULT '',
        origen TEXT CHECK(origen IS NULL OR origen IN ('programa', 'ia', 'persona')),
        autor_id INTEGER,
        pedido_id INTEGER
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS ordenes_trabajo (
        doc_id TEXT PRIMARY KEY,
        tipo TEXT NOT NULL CHECK(tipo IN ('Supervisión', 'Levantamiento')),
        proyecto_id TEXT NOT NULL REFERENCES proyectos(id) ON DELETE CASCADE,
        seccion TEXT NOT NULL,
        formato TEXT NOT NULL,
        entregable TEXT NOT NULL,
        estado TEXT NOT NULL CHECK(estado IN (
            'Pendiente', 'Asignada', 'En proceso', 'Bloqueada', 'En revisión', 'Entregada'
        )),
        depende_de TEXT DEFAULT '',
        prioridad TEXT DEFAULT 'Media',
        fecha_comprometida TEXT DEFAULT '',
        nota TEXT DEFAULT '',
        version INTEGER DEFAULT 1,
        actualizado TEXT NOT NULL
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS auditoria (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        fecha_hora TEXT NOT NULL,
        usuario TEXT NOT NULL DEFAULT 'steven',
        modulo TEXT NOT NULL,
        accion TEXT NOT NULL,
        entidad_id TEXT NOT NULL,
        detalle_json TEXT NOT NULL,
        usuario_id INTEGER
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS planos (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        proyecto_id TEXT NOT NULL REFERENCES proyectos(id) ON DELETE CASCADE,
        revision INTEGER NOT NULL,
        etiqueta_revision TEXT DEFAULT '',
        fecha_plano TEXT DEFAULT '',
        estado TEXT NOT NULL CHECK(estado IN ('vigente', 'historico')),
        vectorial_archivo TEXT NOT NULL,
        vectorial_ruta TEXT NOT NULL,
        vectorial_sha256 TEXT NOT NULL,
        vectorial_bytes INTEGER NOT NULL,
        vectorial_paginas INTEGER NOT NULL,
        sellado_archivo TEXT NOT NULL,
        sellado_ruta TEXT NOT NULL,
        sellado_sha256 TEXT NOT NULL,
        sellado_bytes INTEGER NOT NULL,
        sellado_paginas INTEGER NOT NULL,
        certificado_por TEXT NOT NULL,
        certificado_en TEXT NOT NULL,
        certificacion_texto TEXT NOT NULL,
        notas TEXT DEFAULT '',
        subido_en TEXT NOT NULL,
        UNIQUE(proyecto_id, revision)
    )
    """,
    "CREATE UNIQUE INDEX IF NOT EXISTS ux_planos_vigente ON planos(proyecto_id) WHERE estado = 'vigente'",
    """
    CREATE TABLE IF NOT EXISTS obra_datos_usuario (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        proyecto_id TEXT NOT NULL REFERENCES proyectos(id) ON DELETE CASCADE,
        tipo TEXT NOT NULL CHECK(tipo IN ('equivalencia_nivel', 'losa_tipo', 'hoja_par', 'techo')),
        clave TEXT NOT NULL,
        valor TEXT NOT NULL,
        estado TEXT NOT NULL CHECK(estado IN ('confirmado', 'pendiente de verificar')),
        fuente TEXT NOT NULL DEFAULT 'usuario',
        actualizado_por TEXT NOT NULL,
        actualizado TEXT NOT NULL,
        UNIQUE(proyecto_id, tipo, clave)
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS tablas_extraidas (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        proyecto_id TEXT NOT NULL REFERENCES proyectos(id) ON DELETE CASCADE,
        plano_id INTEGER NOT NULL REFERENCES planos(id) ON DELETE CASCADE,
        clave TEXT NOT NULL,
        tabla TEXT NOT NULL,
        pagina INTEGER NOT NULL,
        hoja TEXT NOT NULL,
        nivel_rango TEXT NOT NULL,
        resultado TEXT NOT NULL CHECK(resultado IN ('verde', 'rojo')),
        comprobaciones_json TEXT NOT NULL,
        filas_json TEXT NOT NULL,
        elementos_json TEXT NOT NULL DEFAULT '[]',
        fuente_json TEXT NOT NULL,
        extraido_por TEXT NOT NULL,
        extraido_en TEXT NOT NULL,
        UNIQUE(plano_id, clave)
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS certificaciones_tabla (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        proyecto_id TEXT NOT NULL REFERENCES proyectos(id) ON DELETE CASCADE,
        plano_id INTEGER NOT NULL REFERENCES planos(id) ON DELETE CASCADE,
        clave TEXT NOT NULL,
        sha256 TEXT NOT NULL,
        notas_json TEXT NOT NULL,
        certificado_por TEXT NOT NULL,
        certificado_en TEXT NOT NULL,
        UNIQUE(plano_id, clave, sha256)
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS trabajos (
        id TEXT PRIMARY KEY,
        tipo TEXT NOT NULL CHECK(tipo IN ('visita', 'cola')),
        visitas_json TEXT NOT NULL,
        estado TEXT NOT NULL CHECK(estado IN ('corriendo', 'terminado', 'fallido')),
        usuario TEXT NOT NULL,
        creado TEXT NOT NULL,
        terminado TEXT DEFAULT '',
        resumen_json TEXT DEFAULT '{}',
        error TEXT DEFAULT '',
        usuario_id INTEGER
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS trabajo_eventos (
        trabajo_id TEXT NOT NULL REFERENCES trabajos(id) ON DELETE CASCADE,
        n INTEGER NOT NULL,
        tipo TEXT NOT NULL,
        datos_json TEXT NOT NULL,
        creado TEXT NOT NULL,
        PRIMARY KEY (trabajo_id, n)
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS equivalencias_nivel (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        proyecto_id TEXT NOT NULL REFERENCES proyectos(id) ON DELETE CASCADE,
        nivel_visita TEXT NOT NULL,
        rango_impreso TEXT NOT NULL,
        actualizado_por TEXT NOT NULL,
        actualizado TEXT NOT NULL,
        UNIQUE(proyecto_id, nivel_visita, rango_impreso)
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS propuestas_proyecto (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        proyecto_id TEXT NOT NULL REFERENCES proyectos(id) ON DELETE CASCADE,
        campo TEXT NOT NULL,
        valor TEXT NOT NULL,
        situacion TEXT NOT NULL CHECK(situacion IN ('coincide', 'discrepa', 'pendiente')),
        fuente_json TEXT NOT NULL,
        estado TEXT NOT NULL DEFAULT 'propuesta',
        creado TEXT NOT NULL,
        UNIQUE(proyecto_id, campo)
    )
    """,
    database.ESQUEMA_ZONAS_PLANTA,
)


def _upgrade_postgres(bind) -> None:
    existe = bind.execute(
        sa.text(
            "SELECT 1 FROM information_schema.tables "
            "WHERE table_schema = current_schema() AND table_name = 'proyectos'"
        )
    ).fetchone()
    if existe is not None:
        return
    sql = Path(bd.ESQUEMA_POSTGRES).read_text(encoding="utf-8")
    raw = bind.connection.driver_connection
    with raw.cursor() as cur:
        cur.execute(sql)


def _upgrade_sqlite(bind) -> None:
    bind.execute(sa.text("PRAGMA foreign_keys = ON"))
    for stmt in _SQL_TABLAS_BASE_SQLITE:
        bind.execute(sa.text(stmt))

    # Tablas, índices y disparadores de Fundación F2 (idempotentes; sin alterar IDs existentes)
    for nombre, ddl in migracion_fundacion.TABLAS.items():
        existe = bind.execute(
            sa.text("SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = :n"),
            {"n": nombre},
        ).fetchone()
        if existe is None:
            bind.execute(sa.text(ddl))

    for nombre, ddl in migracion_fundacion.INDICES.items():
        existe = bind.execute(
            sa.text("SELECT 1 FROM sqlite_master WHERE type = 'index' AND name = :n"),
            {"n": nombre},
        ).fetchone()
        if existe is None:
            bind.execute(sa.text(ddl))

    for nombre, ddl in migracion_fundacion.DISPARADORES.items():
        existe = bind.execute(
            sa.text("SELECT 1 FROM sqlite_master WHERE type = 'trigger' AND name = :n"),
            {"n": nombre},
        ).fetchone()
        if existe is None:
            bind.execute(sa.text(ddl))


def upgrade() -> None:
    bind = op.get_bind()
    if bind.dialect.name == "postgresql":
        _upgrade_postgres(bind)
    elif bind.dialect.name == "sqlite":
        _upgrade_sqlite(bind)
    else:
        raise RuntimeError(f"Motor de base de datos no soportado por CATDIC: {bind.dialect.name!r}")


def downgrade() -> None:
    raise NotImplementedError(
        "Regla del contrato CATDIC: las migraciones son conservadoras (no borran tablas ni IDs). "
        "Para volver atrás restaura el respaldo verificado."
    )
