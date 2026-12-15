# BACKEND/tests/test_s3_migracion.py
# Suite S3: pruebas de respaldo verificado, conteos por tabla, checksums por fila y detección de discrepancias.
import json
from pathlib import Path
import sqlite3

import pytest

from bd import migrar_a_postgres as s3
import config
import database


def _crear_bd_ejemplo(ruta: Path, monkeypatch) -> Path:
    monkeypatch.delenv("CATDIC_DB_URL", raising=False)
    monkeypatch.setenv(config.ENV_DB_PATH, str(ruta))
    database.inicializar_bd()
    conn = database.get_connection()
    try:
        conn.execute(
            "INSERT INTO usuarios (id, usuario, nombre_visible, hash_contrasena, activo, es_admin, creado_en, actualizado) "
            "VALUES (7, 'steven', 'Steven T', 'scrypt$1$1$1$a$b', 1, 1, '2026-12-01T10:00:00', '2026-12-01T10:00:00')"
        )
        conn.execute(
            "INSERT INTO proyectos (id, nombre, tipo, formato_defecto, cliente, actualizado) "
            "VALUES ('terra-living', 'TERRA LIVING', 'Supervisión', 'STP-MIVED', 'Cliente Sint', '2026-12-01T10:00:00')"
        )
        conn.execute(
            "INSERT INTO visitas (id, proyecto_id, numero, nombre_carpeta, ruta_carpeta, fecha_visita, "
            "clase, estado, formatos_solicitados, actualizado) "
            "VALUES ('v-terra-1', 'terra-living', 1, '1. COL S-2', '/nas/v1', '2026-12-01', "
            "'Parcial', 'Sin procesar', '[\"STP-MIVED\"]', '2026-12-01T10:00:00')"
        )
        conn.execute(
            "INSERT INTO elementos_diseno (uid, proyecto_id, id_elemento, tipo_elemento, nivel_rango, ejes, "
            "hoja_plano_origen, archivo_plano_origen, datos_diseno_json, estado_campos_json, actualizado) "
            "VALUES ('ed-c1', 'terra-living', 'C1', 'COLUMNA', 'S-2', 'EJE A-1', 'E-01', 'plano.pdf', "
            "'{\"b_m\":\"0.40\"}', '{\"b_m\":\"confirmado\"}', '2026-12-01T10:00:00')"
        )
        conn.execute(
            "INSERT INTO membresias (id, usuario_id, obra_id, funciones, version, creada, actualizada) "
            "VALUES (11, 7, 'terra-living', '[\"administrar_obra\",\"preparar\"]', 1, "
            "'2026-12-01T10:00:00', '2026-12-01T10:00:00')"
        )
        conn.commit()
    finally:
        conn.close()
    return ruta


def test_respaldo_verificado_crea_copia_sin_sobrescribir_y_sha256(tmp_path, monkeypatch):
    origen = _crear_bd_ejemplo(tmp_path / "catdic_local.db", monkeypatch)
    respaldos = tmp_path / "respaldos"

    r1 = s3.respaldar_sqlite_verificado(origen, respaldos)
    assert Path(r1["ruta"]).exists()
    assert Path(r1["sidecar_sha256"]).exists()
    assert r1["integrity_check"] == "ok"
    assert r1["sha256"] == s3.sha256_archivo(Path(r1["ruta"]))

    # Segunda llamada no sobrescribe nunca
    r2 = s3.respaldar_sqlite_verificado(origen, respaldos)
    assert r2["ruta"] != r1["ruta"]
    assert Path(r1["ruta"]).exists() and Path(r2["ruta"]).exists()


def test_solo_ensayo_calcula_conteos_y_checksums_sin_tocar_origen(tmp_path, monkeypatch):
    origen = _crear_bd_ejemplo(tmp_path / "copia.db", monkeypatch)
    sha_antes = s3.sha256_archivo(origen)
    respaldos = tmp_path / "respaldos"

    res = s3.migrar_sqlite_a_postgres(origen, respaldos, solo_ensayo=True)
    assert res["estado"] == "ok"
    assert res["modo"] == "solo_ensayo"
    assert res["origen"]["tablas"]["usuarios"]["conteo"] == 1
    assert res["origen"]["tablas"]["proyectos"]["conteo"] == 1
    assert res["origen"]["tablas"]["visitas"]["conteo"] == 1
    assert res["origen"]["tablas"]["elementos_diseno"]["conteo"] == 1
    assert res["origen"]["tablas"]["obra_servicios"]["conteo"] == 1
    # El origen no se tocó ni un byte
    assert s3.sha256_archivo(origen) == sha_antes


def test_ensayo_completo_conserva_ids_conteos_y_checksums_identicos(tmp_path, monkeypatch):
    origen = _crear_bd_ejemplo(tmp_path / "origen.db", monkeypatch)
    destino = tmp_path / "destino_ensayo.db"
    respaldos = tmp_path / "respaldos"

    res = s3.migrar_sqlite_a_sqlite_ensayo(origen, destino, respaldos)
    assert res["estado"] == "ok"
    assert res["comparacion"]["ok"] is True
    assert res["comparacion"]["diferencias"] == []
    assert res["comparacion"]["tablas_iguales"] == len(s3.ORDEN_TABLAS)

    # Verificar preservación exacta de IDs (usuarios.id=7, membresias.id=11, proyectos.id='terra-living')
    conn = sqlite3.connect(destino)
    try:
        assert conn.execute("SELECT id, usuario FROM usuarios").fetchone() == (7, "steven")
        assert conn.execute("SELECT id, obra_id FROM membresias").fetchone() == (11, "terra-living")
        assert conn.execute("SELECT uid FROM elementos_diseno").fetchone() == ("ed-c1",)
    finally:
        conn.close()


def test_comparar_resumenes_detecta_diferencia_de_un_caracter(tmp_path, monkeypatch):
    origen = _crear_bd_ejemplo(tmp_path / "origen.db", monkeypatch)
    destino = tmp_path / "destino.db"
    s3.migrar_sqlite_a_sqlite_ensayo(origen, destino, tmp_path / "respaldos")

    # Alterar un solo carácter en destino
    conn = sqlite3.connect(destino)
    try:
        conn.execute("UPDATE proyectos SET cliente = 'Cliente Alterado' WHERE id = 'terra-living'")
        conn.commit()
    finally:
        conn.close()

    comp = s3.comparar_resumenes(s3.calcular_resumen_sqlite(origen), s3.calcular_resumen_sqlite(destino))
    assert comp["ok"] is False
    assert len(comp["diferencias"]) == 1
    assert comp["diferencias"][0]["tabla"] == "proyectos"
    assert comp["diferencias"][0]["motivo"] == "conteo_o_checksum_distinto"


def test_cli_genera_reporte_json(tmp_path, monkeypatch):
    origen = _crear_bd_ejemplo(tmp_path / "origen.db", monkeypatch)
    reporte = tmp_path / "out" / "reporte_s3.json"
    codigo = s3.main([
        "--origen", str(origen),
        "--respaldos", str(tmp_path / "respaldos"),
        "--solo-ensayo",
        "--reporte", str(reporte),
    ])
    assert codigo == 0
    datos = json.loads(reporte.read_text(encoding="utf-8"))
    assert datos["estado"] == "ok" and datos["origen"]["total_tablas"] == len(s3.ORDEN_TABLAS)
