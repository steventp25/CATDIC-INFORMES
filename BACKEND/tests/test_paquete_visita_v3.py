# BACKEND/tests/test_paquete_visita_v3.py
# Suite S5: pruebas de soporte Paquete de Visita v3 en BACKEND/sync/paquete_visita.py (v1/v2 intactos).
import base64
import io
import json
from pathlib import Path

from PIL import Image
import pytest

import config
import database
from reglas_ingenieria import PENDIENTE
from sync import lector_visita, paquete_visita


def _foto_b64(color=(80, 120, 160)):
    buf = io.BytesIO()
    Image.new("RGB", (800, 600), color).save(buf, format="JPEG", quality=85)
    return base64.b64encode(buf.getvalue()).decode("ascii")


def _el_v3(
    orden=1,
    numeros=(1,),
    tipo="COLUMNA",
    ident="C2",
    caso="cruce_puntual",
    l1="A",
    l2="",
    n1="1",
    n2="",
    nivel="S-2",
    estado="Conforme",
    obra=None,
    dimensiones=None,
    scanner_num="",
    hallazgos=None,
):
    return {
        "orden": orden,
        "id_elemento_cliente": f"itm_{orden}",
        "tipo": tipo,
        "id": ident,
        "nivel": nivel,
        "ejes": {"caso": caso, "letra_1": l1, "letra_2": l2, "num_1": n1, "num_2": n2},
        "ejes_texto": "EJE A-1",
        "texto_libre": "",
        "mediciones": "",
        "estado": estado,
        "descripcion": "Armado verificado.",
        "obra": obra if obra is not None else {"fila_stp": "col", "textos": {"k": "12"}, "medidas_acero": {"c": 0.40, "d": "0.40"}},
        "scanner_num": scanner_num,
        "dimensiones": dimensiones or {},
        "hallazgos_visuales": hallazgos or [],
        "fotos": [
            {
                "id_foto": f"ph_{n}",
                "numero": n,
                "archivo": f"foto_{n:03d}.jpg",
                "tomada_en": f"2026-12-03T10:{n:02d}:00-04:00",
                "hora": f"10:{n:02d} a. m.",
                "mime": "image/jpeg",
                "base64": _foto_b64(),
            }
            for n in numeros
        ],
    }


def _paquete_v3(elementos, modo="supervision", id_cliente="rep_001", proyecto_suite_id="obra-v3", fecha="2026-12-03", clase="Parcial"):
    return {
        "formato": "catdic-paquete-visita",
        "version": 3,
        "generado_por": "CATDIC Campo (v11-suite-s5)",
        "generado_en": "2026-12-03T14:00:00Z",
        "obra": "OBRA V3",
        "proyecto_suite_id": proyecto_suite_id,
        "visita": {
            "id_cliente": id_cliente,
            "modo": modo,
            "nombre": "Verticales S-2",
            "fecha": fecha,
            "clase": clase,
            "nivel": "S-2",
            "supervisores": "Ing Steven",
            "ing_campo": "Residente",
            "fecha_vaciado": "",
            "autorizacion": "",
            "observaciones_bitacora": "",
        },
        "elementos": elementos,
    }


@pytest.fixture
def entorno_v3(tmp_path, monkeypatch):
    (tmp_path / "bd").mkdir()
    monkeypatch.delenv("CATDIC_DB_URL", raising=False)
    monkeypatch.setenv(config.ENV_DB_PATH, str(tmp_path / "bd" / "v3.db"))
    monkeypatch.setenv(config.ENV_DROPBOX_RAIZ, str(tmp_path / "dropbox"))
    monkeypatch.setenv(lector_visita.ENV_CACHE_RAIZ, str(tmp_path / "cache"))
    database.inicializar_bd()
    conn = database.get_connection()
    try:
        conn.execute(
            "INSERT INTO proyectos (id, nombre, tipo, formato_defecto, actualizado) "
            "VALUES ('obra-v3', 'OBRA V3', 'Supervisión', 'STP-MIVED', '2026-12-03T10:00:00')"
        )
        conn.commit()
    finally:
        conn.close()
    return tmp_path


def _guardar(tmp_path: Path, paquete: dict, nombre: str = "rep_001_v1.catdic-visita.json") -> Path:
    carpeta = tmp_path / "campo_v3"
    carpeta.mkdir(parents=True, exist_ok=True)
    ruta = carpeta / nombre
    ruta.write_text(json.dumps(paquete, ensure_ascii=False), encoding="utf-8")
    return ruta


def test_v3_supervision_ingesta_a_visitas_elementos_y_medidas_numericas(entorno_v3):
    ruta = _guardar(entorno_v3, _paquete_v3([_el_v3()]))
    res = paquete_visita.ingestar_paquete_v3_supervision("obra-v3", ruta, usuario="steven", respaldar=False)

    assert res["estado_bandeja"] == "ingestado"
    assert res["modo"] == "supervision"
    assert res["cargado"] is True
    assert res["visita_id"]
    assert res["carga"]["version"] == 3
    assert res["carga"]["filas_nuevas"] == 1
    assert res["carga"]["dudas_nuevas"] == 0

    conn = database.get_connection()
    try:
        el = conn.execute("SELECT * FROM elementos_visita WHERE visita_id = ?", (res["visita_id"],)).fetchone()
        assert el["tipo_elemento"] == "COLUMNA"
        assert el["id_elemento"] == "C2"
        assert el["ejes"] == "EJE A-1"
        assert el["nivel"] == "S-2"
        fotos = json.loads(el["fotos_json"])
        assert fotos[0]["tomada_en"] == "2026-12-03T10:01:00-04:00"
        assert fotos[0]["hora"] == "10:01 a. m."
        med = json.loads(el["medidas_acero_campo_json"])
        assert med["c"] == 0.40 and med["d"] == 0.40
        assert med["obra"] == {"k": "12"}
        assert med["origen"] == "paquete_v3"
    finally:
        conn.close()

    # Reingestar el mismo archivo es idempotente (no crea otra visita ni duplica filas)
    res2 = paquete_visita.ingestar_paquete_v3_supervision("obra-v3", ruta, usuario="steven", respaldar=False)
    assert res2["visita_id"] == res["visita_id"]
    assert res2["carga"]["sin_cambios"] == 1


def test_v3_supervision_altura_entrepiso_va_a_pendiente_nunca_otro(entorno_v3):
    el_alt = _el_v3(tipo="ALTURA_ENTREPISO", ident="AE1", obra={"fila_stp": "", "textos": {}, "medidas_acero": {}})
    ruta = _guardar(entorno_v3, _paquete_v3([el_alt]), nombre="rep_alt_v1.catdic-visita.json")
    res = paquete_visita.ingestar_paquete_v3_supervision("obra-v3", ruta, usuario="steven", respaldar=False)

    conn = database.get_connection()
    try:
        el = conn.execute("SELECT tipo_elemento FROM elementos_visita WHERE visita_id = ?", (res["visita_id"],)).fetchone()
        assert el["tipo_elemento"] == PENDIENTE  # Regla de Oro: nunca se mapea a OTRO
        dudas = conn.execute(
            "SELECT campo_afectado, descripcion_pregunta FROM dudas_y_hallazgos WHERE visita_id = ? AND resuelta = 0",
            (res["visita_id"],),
        ).fetchall()
        assert any("ALTURA_ENTREPISO" in d["descripcion_pregunta"] for d in dudas)
    finally:
        conn.close()


@pytest.mark.parametrize("modo", ["levantamiento", "visual_dimensional"])
def test_v3_levantamiento_y_visual_quedan_en_bandeja_sin_procesar(entorno_v3, modo):
    el = _el_v3(obra={}, dimensiones={"cara_frontal": 0.40}, scanner_num="1001" if modo == "levantamiento" else "")
    ruta = _guardar(entorno_v3, _paquete_v3([el], modo=modo), nombre=f"rep_{modo}_v1.catdic-visita.json")
    res = paquete_visita.ingestar_paquete_v3_supervision("obra-v3", ruta, usuario="steven", respaldar=False)

    assert res["estado_bandeja"] == "sin_procesar"
    assert res["modo"] == modo
    assert res["visita_id"] is None
    assert res["cargado"] is False

    conn = database.get_connection()
    try:
        assert conn.execute("SELECT COUNT(*) FROM visitas").fetchone()[0] == 0
        assert conn.execute("SELECT COUNT(*) FROM elementos_visita").fetchone()[0] == 0
        aud = conn.execute(
            "SELECT accion FROM auditoria WHERE modulo = 'PAQUETE_VISITA' AND accion = 'ARCHIVAR_PAQUETE_V3_SIN_PROCESAR'"
        ).fetchall()
        assert len(aud) == 1
    finally:
        conn.close()


def test_v3_rechaza_firmas_efimeras_y_proyecto_id_numerico(entorno_v3):
    con_firma = _paquete_v3([_el_v3()])
    con_firma["visita"]["firma_supervisor"] = "data:image/png;base64,AAA"
    with pytest.raises(ValueError, match="firma"):
        paquete_visita.leer_paquete(_guardar(entorno_v3, con_firma, "con_firma.catdic-visita.json"))

    con_int = _paquete_v3([_el_v3()], proyecto_suite_id=123)
    with pytest.raises(ValueError, match="proyecto_suite_id"):
        paquete_visita.leer_paquete(_guardar(entorno_v3, con_int, "con_int.catdic-visita.json"))


def test_v3_nueva_version_no_sobrescribe_visita_anterior(entorno_v3):
    r1 = _guardar(entorno_v3, _paquete_v3([_el_v3()]), "rep_001_v1.catdic-visita.json")
    r2 = _guardar(entorno_v3, _paquete_v3([_el_v3(ident="C3")]), "rep_001_v2.catdic-visita.json")

    res1 = paquete_visita.ingestar_paquete_v3_supervision("obra-v3", r1, usuario="steven", respaldar=False)
    res2 = paquete_visita.ingestar_paquete_v3_supervision("obra-v3", r2, usuario="steven", respaldar=False)

    assert res1["visita_id"] != res2["visita_id"]
    conn = database.get_connection()
    try:
        assert conn.execute("SELECT COUNT(*) FROM visitas WHERE proyecto_id = 'obra-v3'").fetchone()[0] == 2
    finally:
        conn.close()
