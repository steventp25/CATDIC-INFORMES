# BACKEND/tests/test_confirmacion_ia.py
# Verificación integral de confirmacion_ia.py y prueba E2E con procesador_cola + mapeo_stp.json real.
# Todo SINTÉTICO y contra BD/carpetas temporales; nunca toca la BD real ni Dropbox.
import json
from pathlib import Path

import httpx
import pymupdf
import pytest
from fastapi.testclient import TestClient
from PIL import Image

import config
import database
import main
import procesador_cola as pc
from f2_ayudas import preparar_entorno
from importadores.validador_diseno import CONFIRMADO, PENDIENTE_ESTADO
from obras import ErrorObra
from plano.asistido import confirmacion_ia as cia
from plano.asistido import importar as imp
from plano.asistido import lector_api
from plano.asistido import preparar as pr
from reglas_ingenieria import PENDIENTE
from sync import lector_visita


# ---------- Helpers sintéticos ----------

def _pdf_dos_hojas() -> bytes:
    """PDF sintético: pág. 1 = COLUMNA C1 (completa) + C2 (D11 sin ejes), pág. 2 = MURO H.A. MH2."""
    doc = pymupdf.open()

    p1 = doc.new_page(width=792, height=612)
    for x, y, txt, sz in [
        (40, 40, "CUADRO DE COLUMNAS", 12),
        (60, 80, "COLUMNA C1", 10),
        (60, 100, "SOTANO S-2", 9),
        (60, 120, "EJE D-4", 9),
        (60, 145, "0.60", 9),
        (120, 145, "150cm", 9),
        (60, 170, '36Ø1"', 9),
        (60, 195, '9 EST. Ø3/8"', 9),
        (160, 195, "@0.10", 9),
        (60, 220, "f'c=350 kg/cm2", 9),
        (60, 245, "CARAS X: 6", 9),
        (160, 245, "CARAS Y: 14", 9),
        (400, 80, "COLUMNA C2", 10),
        (400, 100, "FUNDACIONES @ E-3", 9),
        (400, 145, "0.50", 9),
        (720, 585, "13", 10),
        (736, 585, "/36", 10),
    ]:
        p1.insert_text((x, y), txt, fontsize=sz)

    p2 = doc.new_page(width=792, height=612)
    for x, y, txt, sz in [
        (40, 40, "DETALLE DE MUROS ESTRUCTURALES", 12),
        (60, 80, "MURO MH2", 10),
        (60, 100, "SOTANO S-2", 9),
        (60, 120, "EJE D-E,4", 9),
        (60, 145, "e=25cm", 9),
        (60, 170, "L=3.80 + 3.85", 9),
        (60, 195, 'ASV: Ø1/2" @0.15 A/C', 9),
        (60, 220, 'ASH: Ø3/8" @0.20 A/C', 9),
        (720, 585, "14", 10),
        (736, 585, "/36", 10),
    ]:
        p2.insert_text((x, y), txt, fontsize=sz)

    datos = doc.tobytes()
    doc.close()
    return datos


def _pdf_sellado() -> bytes:
    doc = pymupdf.open()
    doc.new_page(width=612, height=792).insert_text((72, 72), "SELLADO SINTETICO")
    datos = doc.tobytes()
    doc.close()
    return datos


def _sql(q: str, params=()):
    conn = database.get_connection()
    try:
        return [dict(r) for r in conn.execute(q, params)]
    finally:
        conn.close()


def _citas(pid: str, pagina: int) -> dict:
    t = json.loads((pr.carpeta_lectura(pid) / f"p{pagina:02d}" / "textos.json").read_text(encoding="utf-8"))
    return {x["texto"]: x["n"] for x in t["textos"]}


def _resp_gemini(obj: dict) -> httpx.Response:
    req = httpx.Request("POST", "https://generativelanguage.googleapis.com/v1beta/models/gemini-2.5-flash:generateContent")
    return httpx.Response(
        200,
        json={"candidates": [{"content": {"role": "model", "parts": [{"text": json.dumps(obj, ensure_ascii=False)}]}}]},
        request=req,
    )


@pytest.fixture
def env(tmp_path, monkeypatch):
    preparar_entorno(tmp_path, monkeypatch, nombre_bd="confirmacion_ia.db")
    monkeypatch.setenv(lector_visita.ENV_CACHE_RAIZ, str(tmp_path / "cache"))
    monkeypatch.delenv(lector_api.ENV_API_KEY, raising=False)
    monkeypatch.setattr(lector_api, "_ruta_key_local", lambda: tmp_path / "no-existe" / "gemini_api_key.txt")

    with TestClient(main.app) as client:
        r = client.post("/api/proyectos", json={"nombre": "Obra Confirmacion IA"})
        assert r.status_code == 201, r.text
        pid = r.json()["proyecto"]["id"]
        rp = client.post(
            f"/api/proyectos/{pid}/planos",
            files={
                "vectorial": ("vec-ia.pdf", _pdf_dos_hojas(), "application/pdf"),
                "sellado": ("sel-ia.pdf", _pdf_sellado(), "application/pdf"),
            },
            data={"certifico": "true"},
        )
        assert rp.status_code == 201, rp.text
        plano = _sql("SELECT * FROM planos WHERE proyecto_id = ? AND estado = 'vigente'", (pid,))[0]
        yield {"client": client, "pid": pid, "plano": plano, "tmp": tmp_path}


def _importar_manual(pid: str, plano: dict, pagina: int, hoja: str, elementos: list) -> dict:
    carpeta = pr.carpeta_lectura(pid)
    pr.preparar_hojas(Path(plano["vectorial_ruta"]), carpeta, [pagina])
    carpeta_p = carpeta / f"p{pagina:02d}"
    prop = {
        "version": 1,
        "archivo": plano["vectorial_archivo"],
        "sha256": plano["vectorial_sha256"],
        "pagina": pagina,
        "hoja": hoja,
        "lector": "google:gemini-2.5-flash",
        "skill": "extraer-plano@1",
        "elementos": elementos,
        "dudas_hoja": [],
        "comprobaciones": [],
    }
    (carpeta_p / "propuesta.json").write_text(json.dumps(prop, ensure_ascii=False), encoding="utf-8")
    res = imp.importar_hoja(pid, carpeta_p, usuario="verifier")
    assert res["estado"] == "importada", res
    return res


# ---------- 1. Reglas de confirmación por lote IA ----------

def test_confirmar_lote_ia_confirma_anclados_y_excluye_zona_dudas_y_pendientes(env):
    pid, plano = env["pid"], env["plano"]
    pr.preparar_hojas(Path(plano["vectorial_ruta"]), pr.carpeta_lectura(pid), [1])
    c = _citas(pid, 1)

    el_c1 = {
        "tipo_elemento": "COLUMNA",
        "zona": [50, 65, 260, 260],
        "id_elemento": {"valor": "C1", "citas": [c["COLUMNA C1"]]},
        "nivel_rango": {"valor": "SOTANO S-2", "citas": [c["SOTANO S-2"]]},
        "ejes": {"valor": "EJE D-4", "citas": [c["EJE D-4"]]},
        "campos": {
            # literal
            "b_m": {"valor": "0.60", "citas": [c["0.60"]]},
            # conversion
            "h_m": {
                "evidencia": "conversion",
                "valor": "1.50",
                "conversion": {"regla": "cm_a_m", "entradas": [{"valor": "150cm", "citas": [c["150cm"]]}]},
            },
            # partes
            "estribos": {
                "evidencia": "partes",
                "valor": '9 EST. ∅3/8" @0.10',
                "partes": [
                    {"valor": '9 EST. ∅3/8"', "citas": [c['9 EST. Ø3/8"']]},
                    {"valor": "@0.10", "citas": [c["@0.10"]]},
                ],
            },
            # literal al que le abriremos una duda IA: explícita para verificar exclusión
            "fc": {"valor": "350", "citas": [c["f'c=350 kg/cm2"]]},
            # zona (lectura visual) -> DEBE quedar sin confirmar
            "barras_cara_x": {"evidencia": "zona", "valor": "6", "zona": [55, 235, 130, 255], "citas": []},
            # número alucinado -> queda PENDIENTE + duda IA: -> DEBE quedar sin confirmar
            "barras_cara_y": {"valor": "99", "citas": [c["CARAS Y: 14"]]},
        },
        "enlaces": [],
        "dudas": [],
    }
    # C2 sin ejes (D11): ejes queda PENDIENTE y NO debe confirmarse
    el_c2 = {
        "tipo_elemento": "COLUMNA",
        "zona": [390, 65, 560, 170],
        "id_elemento": {"valor": "C2", "citas": [c["COLUMNA C2"]]},
        "nivel_rango": {"valor": "FUNDACIONES @ E-3", "citas": [c["FUNDACIONES @ E-3"]]},
        "ejes": {"valor": None, "duda": "El cuadro de columnas no da ejes (D11)."},
        "campos": {"b_m": {"valor": "0.50", "citas": [c["0.50"]]}},
        "enlaces": [],
        "dudas": [],
    }
    _importar_manual(pid, plano, 1, "13", [el_c1, el_c2])

    # Abrir una duda IA: adicional sobre un campo anclado (`fc`) de C1 para comprobar que se bloquea en el lote
    conn = database.get_connection()
    try:
        conn.execute(
            """INSERT INTO dudas_y_hallazgos (proyecto_id, visita_id, id_elemento, categoria, campo_afectado,
               descripcion_pregunta, resuelta, creado)
               VALUES (?, NULL, 'C1', 'DUDA_BLOQUEANTE', 'IA:p01.elementos[0].campos.fc',
                       'IA: duda abierta sobre fc para prueba', 0, 'x')""",
            (pid,),
        )
        conn.commit()
    finally:
        conn.close()

    # Pre-chequeo con listar_elementos_ia()
    listado = cia.listar_elementos_ia(pid, pagina=1)["elementos"]
    por_id = {e["id_elemento"]: e for e in listado}
    campos_c1 = {x["campo"]: x for x in por_id["C1"]["campos"]}
    assert campos_c1["b_m"]["confirmable_lote"] is True and campos_c1["b_m"]["evidencia"] == "literal"
    assert campos_c1["h_m"]["confirmable_lote"] is True and campos_c1["h_m"]["evidencia"] == "conversion"
    assert campos_c1["estribos"]["confirmable_lote"] is True and campos_c1["estribos"]["evidencia"] == "partes"
    assert campos_c1["barras_cara_x"]["confirmable_lote"] is False and campos_c1["barras_cara_x"]["evidencia"] == "zona"
    assert campos_c1["barras_cara_y"]["confirmable_lote"] is False
    assert campos_c1["fc"]["confirmable_lote"] is False and "duda" in (campos_c1["fc"]["motivo_no_confirmable"] or "").lower()
    assert "ejes" not in por_id["C2"]["identidad_pendiente"]
    assert "tipo_elemento" in por_id["C1"]["identidad_pendiente"]

    # Confirmar lote IA
    res = cia.confirmar_lote_ia(pid, pagina=1, usuario="ing-prueba")
    assert res["elementos_confirmados"] == 2
    assert res["campos_confirmados"] == 4  # C1: b_m, h_m, estribos + C2: b_m
    assert res["identidad_confirmada"] == 11  # C1: 6 identidad + C2: 5 identidad (sin ejes pendiente)
    assert res["omitidos_por_duda_o_zona"] == 3  # C1: barras_cara_x (zona), barras_cara_y (pendiente), fc (duda)

    # Verificar estado en BD para C1
    f_c1 = _sql("SELECT * FROM elementos_diseno WHERE proyecto_id = ? AND id_elemento = 'C1'", (pid,))[0]
    est_c1 = json.loads(f_c1["estado_campos_json"])
    fuente_c1 = json.loads(f_c1["fuente_json"])
    for k in ("id_elemento", "tipo_elemento", "nivel_rango", "ejes", "hoja_plano_origen", "archivo_plano_origen",
              "datos_diseno.b_m", "datos_diseno.h_m", "datos_diseno.estribos"):
        assert est_c1[k] == CONFIRMADO, f"Esperado confirmado en {k}"
    for k in ("datos_diseno.barras_cara_x", "datos_diseno.barras_cara_y", "datos_diseno.fc"):
        assert est_c1[k] == PENDIENTE_ESTADO, f"Debió quedar SIN confirmar: {k}"
    assert set(json.loads(f_c1["pendientes_json"])) == {
        "datos_diseno.barras_cara_x", "datos_diseno.barras_cara_y", "datos_diseno.fc"
    }
    for campo in ("b_m", "h_m", "estribos"):
        assert fuente_c1["valores"][campo]["confirmado"]["lote"] == res["lote"]
        assert fuente_c1["valores"][campo]["confirmado"]["por"]
    assert "confirmado" not in fuente_c1["valores"]["barras_cara_x"]
    assert "confirmado" not in fuente_c1["valores"]["fc"]

    # Verificar estado en BD para C2 (ejes sigue sin confirmar)
    f_c2 = _sql("SELECT * FROM elementos_diseno WHERE proyecto_id = ? AND id_elemento = 'C2'", (pid,))[0]
    est_c2 = json.loads(f_c2["estado_campos_json"])
    assert est_c2["datos_diseno.b_m"] == CONFIRMADO
    assert est_c2["tipo_elemento"] == CONFIRMADO
    assert est_c2["ejes"] == PENDIENTE_ESTADO

    # Verificar auditoría CONFIRMAR_CAMPO y CONFIRMAR_LOTE
    aud_campos = _sql("SELECT * FROM auditoria WHERE modulo = 'CONFIRMACION' AND accion = 'CONFIRMAR_CAMPO' ORDER BY id")
    assert len(aud_campos) == 15  # 4 campos + 11 identidad
    assert {json.loads(a["detalle_json"])["lote"] for a in aud_campos} == {res["lote"]}
    assert all(a["usuario"] == "ing-prueba" for a in aud_campos)
    aud_lotes = _sql("SELECT * FROM auditoria WHERE modulo = 'CONFIRMACION' AND accion = 'CONFIRMAR_LOTE'")
    assert len(aud_lotes) == 1 and json.loads(aud_lotes[0]["detalle_json"])["lote"] == res["lote"]

    # Segunda confirmación del mismo lote -> 409 (solo quedan zona/duda/pendiente)
    with pytest.raises(ErrorObra) as exc_rep:
        cia.confirmar_lote_ia(pid, pagina=1, usuario="ing-prueba")
    assert exc_rep.value.status == 409


def test_confirmar_lote_ia_es_atomico_y_rechaza_si_cambia_el_plano(env, monkeypatch):
    pid, plano, client = env["pid"], env["plano"], env["client"]
    pr.preparar_hojas(Path(plano["vectorial_ruta"]), pr.carpeta_lectura(pid), [1])
    c = _citas(pid, 1)
    el = {
        "tipo_elemento": "COLUMNA",
        "zona": [50, 65, 260, 260],
        "id_elemento": {"valor": "C1", "citas": [c["COLUMNA C1"]]},
        "nivel_rango": {"valor": "SOTANO S-2", "citas": [c["SOTANO S-2"]]},
        "ejes": {"valor": "EJE D-4", "citas": [c["EJE D-4"]]},
        "campos": {"b_m": {"valor": "0.60", "citas": [c["0.60"]]}},
        "enlaces": [],
        "dudas": [],
    }
    _importar_manual(pid, plano, 1, "13", [el])
    uid = _sql("SELECT uid FROM elementos_diseno WHERE proyecto_id = ? AND id_elemento = 'C1'", (pid,))[0]["uid"]

    # 1) Atomicidad: fallo simulado en la 3ra llamada a _auditar_campo -> rollback total
    original = cia._auditar_campo
    n_llamadas = {"n": 0}

    def falla_tercera(*args, **kwargs):
        n_llamadas["n"] += 1
        if n_llamadas["n"] == 3:
            raise RuntimeError("fallo atomico simulado")
        return original(*args, **kwargs)

    monkeypatch.setattr(cia, "_auditar_campo", falla_tercera)
    with pytest.raises(RuntimeError, match="fallo atomico simulado"):
        cia.confirmar_lote_ia(pid, uids=[uid], usuario="ing-prueba")
    monkeypatch.setattr(cia, "_auditar_campo", original)

    est = json.loads(_sql("SELECT estado_campos_json FROM elementos_diseno WHERE uid = ?", (uid,))[0]["estado_campos_json"])
    assert CONFIRMADO not in est.values()
    assert _sql("SELECT * FROM auditoria WHERE modulo = 'CONFIRMACION'") == []

    # 2) Cambio de plano vigente -> 409 al intentar confirmar el UID del plano viejo
    rp2 = client.post(
        f"/api/proyectos/{pid}/planos",
        files={
            "vectorial": ("vec-ia-r2.pdf", _pdf_dos_hojas(), "application/pdf"),
            "sellado": ("sel-ia-r2.pdf", _pdf_sellado(), "application/pdf"),
        },
        data={"certifico": "true"},
    )
    assert rp2.status_code == 201, rp2.text
    with pytest.raises(ErrorObra) as exc_plano:
        cia.confirmar_lote_ia(pid, uids=[uid], usuario="ing-prueba")
    assert exc_plano.value.status == 409


# ---------- 2. Prueba E2E: IA -> confirmar_lote_ia() -> procesador_cola + mapeo_stp.json real ----------

def test_e2e_columna_y_muro_confirmados_por_ia_pasan_procesador_cola_con_mapeo_stp_real(env, monkeypatch):
    pid, plano, tmp = env["pid"], env["plano"], env["tmp"]

    # Cargar mapeo_stp.json REAL (no mockeado)
    mapeo_real, mapeo_conf = pc.cargar_mapeo_stp()
    assert mapeo_conf is True and "col" in mapeo_real and "muro" in mapeo_real
    monkeypatch.setattr(pc, "MAPEO_DISENO_A_STP", mapeo_real)
    monkeypatch.setattr(pc, "MAPEO_CONFIRMADO", mapeo_conf)
    monkeypatch.setattr(pc, "_evento", lambda *a, **k: 0)

    # Extraer página 1 (COLUMNA C1) y página 2 (MURO H.A. MH2) vía extraer_paginas_con_gemini mockeado
    monkeypatch.setenv(lector_api.ENV_API_KEY, "AIzaSy-E2E-TEST")

    def fake_post(url, headers=None, json=None, timeout=None):
        texto = " ".join(p.get("text", "") for p in json["contents"][0]["parts"] if "text" in p)
        if "p01-textos.txt" in texto:
            c = _citas(pid, 1)
            return _resp_gemini({
                "version": 1, "archivo": "x.pdf", "sha256": "0" * 64, "pagina": 1, "hoja": "13",
                "lector": "google:gemini-2.5-flash", "skill": "extraer-plano@1",
                "elementos": [{
                    "tipo_elemento": "COLUMNA", "zona": [50, 65, 260, 260],
                    "id_elemento": {"valor": "C1", "citas": [c["COLUMNA C1"]]},
                    "nivel_rango": {"valor": "SOTANO S-2", "citas": [c["SOTANO S-2"]]},
                    "ejes": {"valor": "EJE D-4", "citas": [c["EJE D-4"]]},
                    "campos": {
                        "b_m": {"valor": "0.60", "citas": [c["0.60"]]},
                        "h_m": {
                            "evidencia": "conversion", "valor": "1.50",
                            "conversion": {"regla": "cm_a_m", "entradas": [{"valor": "150cm", "citas": [c["150cm"]]}]},
                        },
                        "acero_longitudinal": {"valor": '36∅1"', "citas": [c['36Ø1"']]},
                        "estribos": {
                            "evidencia": "partes", "valor": '9 EST. ∅3/8" @0.10',
                            "partes": [
                                {"valor": '9 EST. ∅3/8"', "citas": [c['9 EST. Ø3/8"']]},
                                {"valor": "@0.10", "citas": [c["@0.10"]]},
                            ],
                        },
                        "fc": {"valor": "350", "citas": [c["f'c=350 kg/cm2"]]},
                        "barras_cara_x": {"valor": "6", "citas": [c["CARAS X: 6"]]},
                        "barras_cara_y": {"valor": "14", "citas": [c["CARAS Y: 14"]]},
                    },
                    "enlaces": [], "dudas": [],
                }],
                "dudas_hoja": [], "comprobaciones": [],
            })
        if "p02-textos.txt" in texto:
            c = _citas(pid, 2)
            return _resp_gemini({
                "version": 1, "archivo": "x.pdf", "sha256": "0" * 64, "pagina": 2, "hoja": "14",
                "lector": "google:gemini-2.5-flash", "skill": "extraer-plano@1",
                "elementos": [{
                    "tipo_elemento": "MURO H.A.", "zona": [50, 65, 280, 260],
                    "id_elemento": {"valor": "MH2", "citas": [c["MURO MH2"]]},
                    "nivel_rango": {"valor": "SOTANO S-2", "citas": [c["SOTANO S-2"]]},
                    "ejes": {"valor": "EJE D-E,4", "citas": [c["EJE D-E,4"]]},
                    "campos": {
                        "espesor": {
                            "evidencia": "conversion", "valor": "0.25",
                            "conversion": {"regla": "cm_a_m", "entradas": [{"valor": "25cm", "citas": [c["e=25cm"]]}]},
                        },
                        "longitud": {"valor": "3.80 + 3.85", "citas": [c["L=3.80 + 3.85"]]},
                        "alma.ASV": {"valor": 'Ø1/2" @0.15 A/C', "citas": [c['ASV: Ø1/2" @0.15 A/C']]},
                        "alma.ASH": {"valor": 'Ø3/8" @0.20 A/C', "citas": [c['ASH: Ø3/8" @0.20 A/C']]},
                    },
                    "enlaces": [], "dudas": [],
                }],
                "dudas_hoja": [], "comprobaciones": [],
            })
        raise AssertionError("Página inesperada")

    monkeypatch.setattr(httpx, "post", fake_post)
    res_ext = lector_api.extraer_paginas_con_gemini(pid, Path(plano["vectorial_ruta"]), [1, 2], usuario="verifier")
    assert res_ext["resumen"]["nuevos"] == 2

    # Preparar visita sintética + fotos en caché + recuadros/zona confirmados (SIN tocar estado_campos_json)
    vid = f"{pid}-01-col-muro-s2"
    cache = tmp / "cache"
    for orden in (1, 2):
        rel = f"{pid}/{vid}/p{orden:03d}.jpg"
        (cache / rel).parent.mkdir(parents=True, exist_ok=True)
        Image.new("RGB", (400, 300), (180, 70, 70)).save(cache / rel, format="JPEG")

    conn = database.get_connection()
    try:
        conn.execute(
            """INSERT INTO visitas (id, proyecto_id, numero, nombre_carpeta, ruta_carpeta, fecha_visita, clase,
               estado, formatos_solicitados, archivos_json, actualizado)
               VALUES (?, ?, 1, '01. COL Y MURO S-2 PARCIAL 02-10-2026', ?, '2026-10-02', 'Parcial',
                       'Sin procesar', '["STP-MIVED"]', '[]', 'x')""",
            (vid, pid, str(tmp / "dropbox" / "visita")),
        )
        conn.execute(
            """INSERT INTO elementos_visita (uid, visita_id, orden_en_log, etiqueta_original, id_elemento,
               tipo_elemento, nivel, ejes, fotos_json, medidas_acero_campo_json)
               VALUES (?, ?, 1, 'C1 D-4', 'C1', 'COLUMNA', 'S-2', 'EJE D-4', ?, '{}'),
                      (?, ?, 2, 'MH2 D-E,4', 'MH2', 'MURO H.A.', 'S-2', 'EJE D-E,4', ?, '{}')""",
            (
                f"{vid}-001", vid, json.dumps([{"pagina": 1, "etiqueta": "C1 D-4", "cache": f"{pid}/{vid}/p001.jpg"}]),
                f"{vid}-002", vid, json.dumps([{"pagina": 2, "etiqueta": "MH2 D-E,4", "cache": f"{pid}/{vid}/p002.jpg"}]),
            ),
        )
        for pag, id_el in ((1, "C1"), (2, "MH2")):
            conn.execute(
                """INSERT OR REPLACE INTO zonas_planta (proyecto_id, plano_id, pagina, rect_json, estado, origen,
                   fuente_json, motivo, actualizado_por, actualizado)
                   VALUES (?, ?, ?, '[0, 0, 792, 612]', 'confirmado', 'manual', '{}', NULL, 'verifier', 'x')""",
                (pid, plano["id"], pag),
            )
            loc = json.dumps({"plano_id": plano["id"], "pagina": pag, "rect": [50, 65, 260, 260], "estado": "confirmado"})
            det = json.dumps({"plano_id": plano["id"], "pagina": pag, "rect": [50, 65, 260, 260], "estado": "confirmado"})
            conn.execute(
                """UPDATE elementos_diseno SET recorte_planta_json = ?, recorte_detalle_json = ?
                   WHERE proyecto_id = ? AND id_elemento = ?""",
                (loc, det, pid, id_el),
            )
        conn.commit()
    finally:
        conn.close()

    def _correr_elemento(orden: int):
        proceso = pc.ProcesoVisita("trab-ia-e2e", vid, "verifier")
        proceso.pdf_visita = None
        proceso.contexto = proceso._contexto(proceso._visita())
        ev = _sql("SELECT * FROM elementos_visita WHERE visita_id = ? AND orden_en_log = ?", (vid, orden))[0]
        return proceso._elemento(ev)

    # ANTES de confirmar_lote_ia(): procesador_cola DEBE rechazar ambos elementos por datos sin confirmar
    r_col_antes = _correr_elemento(1)
    r_muro_antes = _correr_elemento(2)
    assert r_col_antes["estado"] == "espera"
    assert r_muro_antes["estado"] == "espera"
    dudas_antes = _sql("SELECT campo_afectado, descripcion_pregunta FROM dudas_y_hallazgos WHERE visita_id = ? AND resuelta = 0", (vid,))
    assert any(d["campo_afectado"] == "diseno:p001" and "sin confirmar" in d["descripcion_pregunta"] for d in dudas_antes)
    assert any(d["campo_afectado"] == "diseno:p002" and "sin confirmar" in d["descripcion_pregunta"] for d in dudas_antes)

    # AHORA confirmar con confirmar_lote_ia() (sin ningún parche manual a estado_campos_json)
    res_lote = cia.confirmar_lote_ia(pid, usuario="steven")
    assert res_lote["elementos_confirmados"] == 2
    assert res_lote["omitidos_por_duda_o_zona"] == 0

    # DESPUÉS de confirmar_lote_ia(): procesador_cola + mapeo_stp.json REAL aceptan C1 y MH2 sin fallar confirmación
    r_col = _correr_elemento(1)
    assert r_col["estado"] == "listo", r_col
    f_col = r_col["ficha"]
    assert f_col["fila_stp"] == "col"
    assert f_col["titulo"] == "COLUMNA-C1-EJE D-4"
    assert f_col["medidas"]["c"]["valor_plano_m"] == 0.60
    assert f_col["medidas"]["d"]["valor_plano_m"] == 1.50
    assert f_col["barras"] == [(36, '1"')]
    assert f_col["plano"]["b"] == "350"
    assert f_col["plano"]["h"] == '9 EST. Ø3/8"'
    assert f_col["plano"]["f"] == 'Ø3/8"@0.10'
    assert f_col["plano"]["g"] == 'Ø3/8"@0.10'
    assert f_col["plano"]["i"] == '6-Ø1"'
    assert f_col["plano"]["j"] == '14-Ø1"'
    assert f_col["plano"]["k"] == "36"
    assert f_col["plano"]["m"] == 'Ø1"'
    assert f_col["plano"]["n"] == 'Ø1"'

    r_muro = _correr_elemento(2)
    assert r_muro["estado"] == "listo", r_muro
    f_muro = r_muro["ficha"]
    assert f_muro["fila_stp"] == "muro"
    assert f_muro["titulo"] == "MURO H.A.-MH2-EJE D-E,4"
    assert f_muro["medidas"]["b"]["valor_plano_m"] == 0.25
    assert f_muro["plano"]["c"] == "7.65"  # longitud_muro_suma_alas("3.80 + 3.85")
    assert f_muro["plano"]["h"] == 'Ø1/2" @0.15 A/C'
    assert f_muro["plano"]["i"] == 'Ø1/2" @0.15 A/C'
    assert f_muro["plano"]["j"] == 'Ø3/8" @0.20 A/C'
    assert f_muro["plano"]["k"] == 'Ø3/8" @0.20 A/C'

    # Las dudas de confirmación anteriores se cerraron automáticamente al quedar listos
    dudas_despues = _sql(
        "SELECT campo_afectado FROM dudas_y_hallazgos WHERE visita_id = ? AND resuelta = 0 AND campo_afectado LIKE 'diseno:%'",
        (vid,),
    )
    assert dudas_despues == []
