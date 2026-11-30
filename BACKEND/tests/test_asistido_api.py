# BACKEND/tests/test_asistido_api.py
# Verificación integral de lector_api.py (Gemini REST mockeado) y los 6 endpoints /api/.../asistido/...
# Todo SINTÉTICO y contra BD/carpetas temporales; nunca usa la BD real, Dropbox ni llamadas reales a Gemini.
import json
from pathlib import Path

import httpx
import pymupdf
import pytest
from fastapi.testclient import TestClient

import config
import database
import main
from f2_ayudas import cliente as cliente_f2
from f2_ayudas import crear_persona, dar, preparar_entorno, subir_planos
from identidad import guardia
from importadores.validador_diseno import CONFIRMADO, PENDIENTE_ESTADO
from plano.asistido import lector_api
from plano.asistido import preparar as pr
from reglas_ingenieria import PENDIENTE


# ---------- Helpers sintéticos ----------

def _pdf_columnas_y_muro() -> bytes:
    """PDF sintético de 2 hojas: pág. 1 = COLUMNA C1, pág. 2 = MURO H.A. MH2."""
    doc = pymupdf.open()

    # Hoja 1 (13/36): COLUMNA C1 con sección, acero longitudinal, estribos en 2 textos, f'c, caras X/Y y ejes
    p1 = doc.new_page(width=792, height=612)
    textos_p1 = [
        (40, 40, "CUADRO DE COLUMNAS", 12),
        (60, 80, "COLUMNA C1", 10),
        (60, 100, "FUNDACIONES @ E-3", 9),
        (60, 120, "EJE D-4", 9),
        (60, 145, "0.60", 9),
        (120, 145, "1.50", 9),
        (60, 170, '36Ø1"', 9),
        (60, 195, '9 EST. Ø3/8"', 9),
        (160, 195, "@0.10", 9),
        (60, 220, "f'c=350 kg/cm2", 9),
        (60, 245, "CARAS X: 6", 9),
        (160, 245, "CARAS Y: 14", 9),
        (720, 585, "13", 10),
        (736, 585, "/36", 10),
    ]
    for x, y, txt, sz in textos_p1:
        p1.insert_text((x, y), txt, fontsize=sz)

    # Hoja 2 (14/36): MURO H.A. MH2 con espesor en cm (para conversion cm_a_m), longitud en alas, ASV, ASH y ejes
    p2 = doc.new_page(width=792, height=612)
    textos_p2 = [
        (40, 40, "DETALLE DE MUROS ESTRUCTURALES", 12),
        (60, 80, "MURO MH2", 10),
        (60, 100, "SOTANO S-2", 9),
        (60, 120, "EJE D-E,4", 9),
        (60, 145, "e=25cm", 9),
        (60, 170, "L=3.80 + 3.85", 9),
        (60, 195, 'ASV: Ø1/2" @0.15 A/C', 9),
        (60, 220, 'ASH: Ø3/8" @0.20 A/C', 9),
        (60, 245, "350", 9),
        (720, 585, "14", 10),
        (736, 585, "/36", 10),
    ]
    for x, y, txt, sz in textos_p2:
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


def _citas_de_pagina(proyecto_id: str, pagina: int) -> dict:
    """Devuelve {texto: n} leyendo textos.json ya preparado para esa página."""
    t = json.loads((pr.carpeta_lectura(proyecto_id) / f"p{pagina:02d}" / "textos.json").read_text(encoding="utf-8"))
    return {x["texto"]: x["n"] for x in t["textos"]}


def _resp_gemini(obj: dict, status_code: int = 200) -> httpx.Response:
    cuerpo = {
        "candidates": [
            {
                "content": {
                    "role": "model",
                    "parts": [
                        {"thought": True, "text": "razonamiento interno que debe ignorarse"},
                        {"text": json.dumps(obj, ensure_ascii=False)},
                    ],
                }
            }
        ]
    }
    req = httpx.Request("POST", "https://generativelanguage.googleapis.com/v1beta/models/gemini-2.5-flash:generateContent")
    return httpx.Response(status_code=status_code, json=cuerpo, request=req)


def _propuesta_columna_mock(textos_por_texto: dict, incluir_alucinacion: bool = True) -> dict:
    c = textos_por_texto
    campos = {
        "b_m": {"valor": "0.60", "citas": [c["0.60"]]},
        "h_m": {"valor": "1.50", "citas": [c["1.50"]]},
        "acero_longitudinal": {"valor": '36∅1"', "citas": [c['36Ø1"']]},
        "estribos": {
            "evidencia": "partes",
            "valor": '9 EST. ∅3/8" @0.10',
            "partes": [
                {"valor": '9 EST. ∅3/8"', "citas": [c['9 EST. Ø3/8"']]},
                {"valor": "@0.10", "citas": [c["@0.10"]]},
            ],
        },
        "fc": {"valor": "350", "citas": [c["f'c=350 kg/cm2"]]},
        "barras_cara_x": {"valor": "6", "citas": [c["CARAS X: 6"]]},
        "barras_cara_y": {"valor": "14", "citas": [c["CARAS Y: 14"]]},
    }
    if incluir_alucinacion:
        # Número alucinado: propone '2.95' citando el texto '0.60' -> esquema.py debe rechazarlo a duda IA:
        campos["altura_m"] = {"valor": "2.95", "citas": [c["0.60"]]}
    return {
        "version": 1,
        "archivo": "ignorado-se-normaliza.pdf",
        "sha256": "0" * 64,
        "pagina": 99,
        "hoja": "99",
        "lector": "otro",
        "skill": "extraer-plano@1",
        "elementos": [
            {
                "tipo_elemento": "COLUMNA",
                "zona": [50, 65, 260, 260],
                "id_elemento": {"valor": "C1", "citas": [c["COLUMNA C1"]]},
                "nivel_rango": {"valor": "FUNDACIONES @ E-3", "citas": [c["FUNDACIONES @ E-3"]]},
                "ejes": {"valor": "EJE D-4", "citas": [c["EJE D-4"]]},
                "campos": campos,
                "enlaces": [],
                "dudas": [],
            }
        ],
        "dudas_hoja": [],
        "comprobaciones": [{"descripcion": "2*(6+14)-4 = 36", "resultado": "cuadra", "citas": [c['36Ø1"']]}],
    }


def _propuesta_muro_mock(textos_por_texto: dict, incluir_alucinacion: bool = True) -> dict:
    c = textos_por_texto
    campos = {
        "espesor": {
            "evidencia": "conversion",
            "valor": "0.25",
            "conversion": {"regla": "cm_a_m", "entradas": [{"valor": "25cm", "citas": [c["e=25cm"]]}]},
        },
        "longitud": {"valor": "3.80 + 3.85", "citas": [c["L=3.80 + 3.85"]]},
        "alma.ASV": {"valor": 'Ø1/2" @0.15 A/C', "citas": [c['ASV: Ø1/2" @0.15 A/C']]},
        "alma.ASH": {"valor": 'Ø3/8" @0.20 A/C', "citas": [c['ASH: Ø3/8" @0.20 A/C']]},
    }
    if incluir_alucinacion:
        # Número alucinado: propone '420' citando el texto '350'
        campos["fc"] = {"valor": "420", "citas": [c["350"]]}
    return {
        "version": 1,
        "archivo": "ignorado.pdf",
        "sha256": "0" * 64,
        "pagina": 99,
        "hoja": "99",
        "lector": "gemini",
        "skill": "extraer-plano@1",
        "elementos": [
            {
                "tipo_elemento": "MURO H.A.",
                "zona": [50, 65, 280, 260],
                "id_elemento": {"valor": "MH2", "citas": [c["MURO MH2"]]},
                "nivel_rango": {"valor": "SOTANO S-2", "citas": [c["SOTANO S-2"]]},
                "ejes": {"valor": "EJE D-E,4", "citas": [c["EJE D-E,4"]]},
                "campos": campos,
                "enlaces": [],
                "dudas": [],
            }
        ],
        "dudas_hoja": [],
        "comprobaciones": [],
    }


@pytest.fixture
def obra_con_plano(tmp_path, monkeypatch):
    """Entorno aislado con BD temporal, obra creada y plano sintético de 2 hojas (Columna + Muro) subido."""
    preparar_entorno(tmp_path, monkeypatch, nombre_bd="asistido_api.db")
    monkeypatch.delenv(lector_api.ENV_API_KEY, raising=False)
    monkeypatch.delenv(lector_api.ENV_MODELO, raising=False)
    monkeypatch.setattr(lector_api, "_ruta_key_local", lambda: tmp_path / "no-existe" / "gemini_api_key.txt")

    with TestClient(main.app) as client:
        r = client.post("/api/proyectos", json={"nombre": "Obra Asistido Sintetica"})
        assert r.status_code == 201, r.text
        pid = r.json()["proyecto"]["id"]
        rp = client.post(
            f"/api/proyectos/{pid}/planos",
            files={
                "vectorial": ("planos-sint.pdf", _pdf_columnas_y_muro(), "application/pdf"),
                "sellado": ("sellado-sint.pdf", _pdf_sellado(), "application/pdf"),
            },
            data={"certifico": "true"},
        )
        assert rp.status_code == 201, rp.text
        plano = _sql("SELECT * FROM planos WHERE proyecto_id = ? AND estado = 'vigente'", (pid,))[0]
        yield {"client": client, "pid": pid, "plano": plano, "tmp": tmp_path}


# ---------- 1. estado_api() con y sin GEMINI_API_KEY (sin fugas) ----------

def test_estado_api_sin_y_con_clave_nunca_filtra_secreto(tmp_path, monkeypatch):
    clave_env = "AIzaSy-SECRETO-ENV-NO-FILTRAR-12345"
    clave_archivo = "AIzaSy-SECRETO-FILE-NO-FILTRAR-67890"
    ruta_key = tmp_path / "cfg" / "gemini_api_key.txt"

    monkeypatch.delenv(lector_api.ENV_API_KEY, raising=False)
    monkeypatch.delenv(lector_api.ENV_MODELO, raising=False)
    monkeypatch.setattr(lector_api, "_ruta_key_local", lambda: ruta_key)

    sin_clave = lector_api.estado_api()
    assert sin_clave == {
        "configurada": False,
        "proveedor": "google",
        "modelo": "gemini-2.5-flash",
        "modelos_disponibles": ["gemini-2.5-flash", "gemini-2.5-pro"],
    }

    # Con variable de entorno
    monkeypatch.setenv(lector_api.ENV_API_KEY, clave_env)
    monkeypatch.setenv(lector_api.ENV_MODELO, "gemini-2.5-pro")
    con_env = lector_api.estado_api()
    assert con_env["configurada"] is True
    assert con_env["modelo"] == "gemini-2.5-pro"
    assert clave_env not in json.dumps(con_env)

    # Con fallback a archivo local cuando env está vacía
    monkeypatch.delenv(lector_api.ENV_API_KEY, raising=False)
    ruta_key.parent.mkdir(parents=True, exist_ok=True)
    ruta_key.write_text(f"  {clave_archivo}  \n", encoding="utf-8")
    con_archivo = lector_api.estado_api()
    assert con_archivo["configurada"] is True
    assert clave_archivo not in json.dumps(con_archivo)


# ---------- 2. extraer_paginas_con_gemini() con httpx mockeado (COLUMNA + MURO H.A.) ----------

def test_extraer_paginas_con_gemini_columna_y_muro_ancla_y_rechaza_alucinaciones(obra_con_plano, monkeypatch):
    pid = obra_con_plano["pid"]
    plano = obra_con_plano["plano"]
    clave = "AIzaSy-TEST-KEY-OCULTA"
    monkeypatch.setenv(lector_api.ENV_API_KEY, clave)

    llamadas = []

    def fake_post(url, headers=None, json=None, timeout=None):
        llamadas.append({"url": url, "headers": headers, "payload": json, "timeout": timeout})
        # Determinar qué página se está consultando a partir del texto del prompt
        texto_prompt = " ".join(p.get("text", "") for p in json["contents"][0]["parts"] if "text" in p)
        if "p01-textos.txt" in texto_prompt:
            citas = _citas_de_pagina(pid, 1)
            return _resp_gemini(_propuesta_columna_mock(citas, incluir_alucinacion=True))
        if "p02-textos.txt" in texto_prompt:
            citas = _citas_de_pagina(pid, 2)
            return _resp_gemini(_propuesta_muro_mock(citas, incluir_alucinacion=True))
        raise AssertionError("Página inesperada en prompt")

    monkeypatch.setattr(httpx, "post", fake_post)

    res = lector_api.extraer_paginas_con_gemini(
        pid, Path(plano["vectorial_ruta"]), [1, 2], modelo="gemini-2.5-flash", usuario="verifier"
    )
    assert res["modelo"] == "gemini-2.5-flash"
    assert res["resumen"]["paginas"] == 2
    assert res["resumen"]["importadas"] == 2
    assert res["resumen"]["rechazadas"] == 0
    assert res["resumen"]["nuevos"] == 2
    assert res["resumen"]["dudas_abiertas"] >= 2

    # Comprobar que httpx.post envió el contrato esperado (sin clave en URL, temperature=0, JSON, PNG inlineData)
    assert len(llamadas) == 2
    for ll in llamadas:
        assert "gemini-2.5-flash:generateContent" in ll["url"]
        assert clave not in ll["url"]
        assert ll["headers"]["x-goog-api-key"] == clave
        assert ll["payload"]["generationConfig"] == {"temperature": 0, "responseMimeType": "application/json"}
        partes_img = [p for p in ll["payload"]["contents"][0]["parts"] if "inlineData" in p]
        assert len(partes_img) >= 2  # hoja.png + recortes 150dpi
        assert all(p["inlineData"]["mimeType"] == "image/png" for p in partes_img)

    # Verificar COLUMNA C1 en BD
    col = _sql("SELECT * FROM elementos_diseno WHERE proyecto_id = ? AND id_elemento = 'C1'", (pid,))[0]
    datos_col = json.loads(col["datos_diseno_json"])
    estado_col = json.loads(col["estado_campos_json"])
    fuente_col = json.loads(col["fuente_json"])
    assert col["tipo_elemento"] == "COLUMNA"
    assert fuente_col["extractor"] == "IA:google:gemini-2.5-flash"
    assert datos_col["b_m"] == "0.60"
    assert datos_col["h_m"] == "1.50"
    assert datos_col["acero_longitudinal"] == '36Ø1"'
    assert datos_col["estribos"] == '9 EST. Ø3/8" @0.10'
    assert datos_col["fc"] == "350"
    assert datos_col["barras_cara_x"] == "6"
    assert datos_col["barras_cara_y"] == "14"
    # Número alucinado rechazado -> pendiente de verificar + duda IA:
    assert datos_col["altura_m"] == PENDIENTE
    assert CONFIRMADO not in estado_col.values()

    # Verificar MURO H.A. MH2 en BD
    muro = _sql("SELECT * FROM elementos_diseno WHERE proyecto_id = ? AND id_elemento = 'MH2'", (pid,))[0]
    datos_muro = json.loads(muro["datos_diseno_json"])
    estado_muro = json.loads(muro["estado_campos_json"])
    fuente_muro = json.loads(muro["fuente_json"])
    assert muro["tipo_elemento"] == "MURO H.A."
    assert fuente_muro["extractor"] == "IA:google:gemini-2.5-flash"
    assert datos_muro["espesor"] == "0.25"
    assert fuente_muro["valores"]["espesor"]["evidencia"] == "conversion"
    assert datos_muro["longitud"] == "3.80 + 3.85"
    assert datos_muro["alma.ASV"] == 'Ø1/2" @0.15 A/C'
    assert datos_muro["alma.ASH"] == 'Ø3/8" @0.20 A/C'
    # Número alucinado en fc rechazado -> pendiente de verificar + duda IA:
    assert datos_muro["fc"] == PENDIENTE
    assert CONFIRMADO not in estado_muro.values()

    # Verificar dudas IA: abiertas para las dos alucinaciones
    dudas = _sql(
        "SELECT id_elemento, campo_afectado, descripcion_pregunta FROM dudas_y_hallazgos "
        "WHERE proyecto_id = ? AND campo_afectado LIKE 'IA:%' AND resuelta = 0",
        (pid,),
    )
    assert any(d["id_elemento"] == "C1" and "altura_m" in d["campo_afectado"] and "2.95" in d["descripcion_pregunta"] for d in dudas)
    assert any(d["id_elemento"] == "MH2" and "fc" in d["campo_afectado"] and "420" in d["descripcion_pregunta"] for d in dudas)


def test_extraer_paginas_validaciones_y_enmascaramiento_de_clave(obra_con_plano, monkeypatch):
    pid = obra_con_plano["pid"]
    ruta = Path(obra_con_plano["plano"]["vectorial_ruta"])

    # Lista vacía -> 422
    with pytest.raises(lector_api.ErrorApiIA) as exc_vacia:
        lector_api.extraer_paginas_con_gemini(pid, ruta, [])
    assert exc_vacia.value.codigo == 422

    # Más de 10 páginas -> 422
    with pytest.raises(lector_api.ErrorApiIA) as exc_muchas:
        lector_api.extraer_paginas_con_gemini(pid, ruta, list(range(1, 12)))
    assert exc_muchas.value.codigo == 422

    # Modelo no soportado -> 422
    with pytest.raises(lector_api.ErrorApiIA) as exc_mod:
        lector_api.extraer_paginas_con_gemini(pid, ruta, [1], modelo="modelo-inexistente")
    assert exc_mod.value.codigo == 422

    # Sin API key -> 503
    with pytest.raises(lector_api.ErrorApiIA) as exc_key:
        lector_api.extraer_paginas_con_gemini(pid, ruta, [1])
    assert exc_key.value.codigo == 503

    # Error HTTP de Gemini que contenga la clave -> 502 con clave enmascarada
    clave = "AIzaSy-NO-DEBE-APARECER-EN-ERROR"
    monkeypatch.setenv(lector_api.ENV_API_KEY, clave)

    def fake_error(*args, **kwargs):
        req = httpx.Request("POST", "https://generativelanguage.googleapis.com/v1beta/models/gemini-2.5-flash:generateContent")
        return httpx.Response(500, json={"error": {"message": f"Fallo interno con {clave}"}}, request=req)

    monkeypatch.setattr(httpx, "post", fake_error)
    with pytest.raises(lector_api.ErrorApiIA) as exc_http:
        lector_api.extraer_paginas_con_gemini(pid, ruta, [1])
    assert exc_http.value.codigo == 502
    assert clave not in str(exc_http.value)


# ---------- 3. Los 6 endpoints REST (incluyendo 503 sin API key) ----------

def test_seis_endpoints_asistido_flujo_completo(obra_con_plano, monkeypatch):
    client = obra_con_plano["client"]
    pid = obra_con_plano["pid"]
    plano = obra_con_plano["plano"]

    # 1) GET /api/asistido/estado (sin API key)
    r_est = client.get("/api/asistido/estado")
    assert r_est.status_code == 200
    assert r_est.json()["configurada"] is False
    assert r_est.json()["proveedor"] == "google"

    # 2) GET /api/proyectos/{pid}/asistido/hojas
    r_hojas = client.get(f"/api/proyectos/{pid}/asistido/hojas")
    assert r_hojas.status_code == 200
    hojas = r_hojas.json()["hojas"]
    assert len(hojas) == 2
    assert hojas[0]["pagina"] == 1 and hojas[0]["hoja"] == "13" and hojas[0]["elementos_ia"] == 0
    assert hojas[1]["pagina"] == 2 and hojas[1]["hoja"] == "14" and hojas[1]["elementos_ia"] == 0

    # 3) POST /api/proyectos/{pid}/asistido/extraer-ia -> 503 cuando no hay API key
    r_503 = client.post(f"/api/proyectos/{pid}/asistido/extraer-ia", json={"paginas": [1]})
    assert r_503.status_code == 503

    # Activar clave + mock Gemini para página 1 (COLUMNA C1)
    monkeypatch.setenv(lector_api.ENV_API_KEY, "AIzaSy-ENDPOINT-TEST")
    monkeypatch.setattr(
        httpx,
        "post",
        lambda url, headers=None, json=None, timeout=None: _resp_gemini(
            _propuesta_columna_mock(_citas_de_pagina(pid, 1), incluir_alucinacion=False)
        ),
    )
    r_ext = client.post(
        f"/api/proyectos/{pid}/asistido/extraer-ia",
        json={"paginas": [1], "modelo": "gemini-2.5-pro"},
    )
    assert r_ext.status_code == 200, r_ext.text
    assert r_ext.json()["modelo"] == "gemini-2.5-pro"
    assert r_ext.json()["resumen"]["nuevos"] == 1

    # 4) POST /api/proyectos/{pid}/asistido/hojas/{pagina}/propuesta (Modo B manual en página 2 = MURO H.A.)
    # Preparar página 2 primero para conocer los números de citas exactos de textos.json
    pr.preparar_hojas(Path(plano["vectorial_ruta"]), pr.carpeta_lectura(pid), [2])
    citas_p2 = _citas_de_pagina(pid, 2)
    prop_p2 = _propuesta_muro_mock(citas_p2, incluir_alucinacion=False)
    prop_p2.update(
        archivo=plano["vectorial_archivo"],
        sha256=plano["vectorial_sha256"],
        pagina=2,
        hoja="14",
        lector="manual:steven",
    )
    r_man = client.post(f"/api/proyectos/{pid}/asistido/hojas/2/propuesta", json=prop_p2)
    assert r_man.status_code == 200, r_man.text
    assert r_man.json()["estado"] == "importada" and r_man.json()["nuevo"] == 1

    # Página fuera de rango en Modo B -> 404
    assert client.post(f"/api/proyectos/{pid}/asistido/hojas/99/propuesta", json=prop_p2).status_code == 404

    # 5) GET /api/proyectos/{pid}/asistido/elementos (global y filtrado por pagina)
    r_els = client.get(f"/api/proyectos/{pid}/asistido/elementos")
    assert r_els.status_code == 200
    els = r_els.json()["elementos"]
    assert {e["id_elemento"] for e in els} == {"C1", "MH2"}
    assert all(e["confirmable_lote"] is True for e in els)

    r_els_p2 = client.get(f"/api/proyectos/{pid}/asistido/elementos", params={"pagina": 2})
    assert r_els_p2.status_code == 200
    assert [e["id_elemento"] for e in r_els_p2.json()["elementos"]] == ["MH2"]

    # 6) POST /api/proyectos/{pid}/asistido/confirmar-lote
    r_conf = client.post(f"/api/proyectos/{pid}/asistido/confirmar-lote", json={"pagina": 1})
    assert r_conf.status_code == 200, r_conf.text
    body_conf = r_conf.json()
    assert body_conf["elementos_confirmados"] == 1
    assert body_conf["campos_confirmados"] == 7
    assert body_conf["omitidos_por_duda_o_zona"] == 0

    # Re-confirmar página 1 ya confirmada -> 409
    assert client.post(f"/api/proyectos/{pid}/asistido/confirmar-lote", json={"pagina": 1}).status_code == 409

    # Verificar que /asistido/hojas refleja página 1 confirmada y página 2 pendiente
    hojas2 = {h["pagina"]: h for h in client.get(f"/api/proyectos/{pid}/asistido/hojas").json()["hojas"]}
    assert hojas2[1]["elementos_ia"] == 1 and hojas2[1]["confirmados"] == 1 and hojas2[1]["pendientes"] == 0
    assert hojas2[2]["elementos_ia"] == 1 and hojas2[2]["confirmados"] == 0 and hojas2[2]["pendientes"] == 1


# ---------- 4. Permisos F2 reales en los 6 endpoints ----------

@pytest.mark.seguridad_real
def test_permisos_f2_en_los_seis_endpoints_asistido(tmp_path, monkeypatch):
    preparar_entorno(tmp_path, monkeypatch, nombre_bd="asistido_f2.db")
    monkeypatch.delenv(lector_api.ENV_API_KEY, raising=False)
    monkeypatch.setattr(lector_api, "_ruta_key_local", lambda: tmp_path / "no-existe" / "gemini_api_key.txt")

    obra_x, obra_y = "terra-living", "torre-p16"
    p_consultar = crear_persona("ia-consultar")
    p_preparar = crear_persona("ia-preparar")
    p_revisar = crear_persona("ia-revisar")
    p_ajeno = crear_persona("ia-ajeno")
    p_steven = crear_persona("ia-steven", es_admin=True)

    dar(p_consultar, obra_x, "consultar")
    dar(p_preparar, obra_x, "preparar")
    dar(p_revisar, obra_x, "revisar_autorizar")
    dar(p_ajeno, obra_y, "preparar", "revisar_autorizar")
    dar(p_steven, obra_x, "preparar", "revisar_autorizar")

    # Confirmar que las 6 rutas están declaradas en guardia.POLITICAS
    esperadas = [
        ("GET", "/api/asistido/estado"),
        ("GET", "/api/proyectos/{proyecto_id}/asistido/hojas"),
        ("POST", "/api/proyectos/{proyecto_id}/asistido/extraer-ia"),
        ("POST", "/api/proyectos/{proyecto_id}/asistido/hojas/{pagina}/propuesta"),
        ("GET", "/api/proyectos/{proyecto_id}/asistido/elementos"),
        ("POST", "/api/proyectos/{proyecto_id}/asistido/confirmar-lote"),
    ]
    for ruta in esperadas:
        assert ruta in guardia.POLITICAS, f"Falta política F2 para {ruta}"

    with cliente_f2(main.app, p_steven) as s:
        assert subir_planos(s, obra_x).status_code == 201

    # Solo consultar: puede leer estado/hojas/elementos; 403 en mutaciones
    with cliente_f2(main.app, p_consultar) as c:
        assert c.get("/api/asistido/estado").status_code == 200
        assert c.get(f"/api/proyectos/{obra_x}/asistido/hojas").status_code == 200
        assert c.get(f"/api/proyectos/{obra_x}/asistido/elementos").status_code == 200
        assert c.post(f"/api/proyectos/{obra_x}/asistido/extraer-ia", json={"paginas": [1]}).status_code == 403
        assert c.post(f"/api/proyectos/{obra_x}/asistido/hojas/1/propuesta", json={}).status_code == 403
        assert c.post(f"/api/proyectos/{obra_x}/asistido/confirmar-lote", json={}).status_code == 403

    # Solo preparar: entra a extraer-ia (503 sin key) y propuesta (200 rechazada por JSON vacío); 403 en confirmar-lote
    with cliente_f2(main.app, p_preparar) as c:
        assert c.post(f"/api/proyectos/{obra_x}/asistido/extraer-ia", json={"paginas": [1]}).status_code == 503
        assert c.post(f"/api/proyectos/{obra_x}/asistido/hojas/1/propuesta", json={}).status_code == 200
        assert c.post(f"/api/proyectos/{obra_x}/asistido/confirmar-lote", json={}).status_code == 403

    # Solo revisar_autorizar: 403 en extraer-ia y propuesta; entra a confirmar-lote (409 sin elementos)
    with cliente_f2(main.app, p_revisar) as c:
        assert c.post(f"/api/proyectos/{obra_x}/asistido/extraer-ia", json={"paginas": [1]}).status_code == 403
        assert c.post(f"/api/proyectos/{obra_x}/asistido/hojas/1/propuesta", json={}).status_code == 403
        assert c.post(f"/api/proyectos/{obra_x}/asistido/confirmar-lote", json={}).status_code == 409

    # Obra ajena -> 404 en todas las rutas con {proyecto_id}
    with cliente_f2(main.app, p_ajeno) as c:
        assert c.get("/api/asistido/estado").status_code == 200
        assert c.get(f"/api/proyectos/{obra_x}/asistido/hojas").status_code == 404
        assert c.get(f"/api/proyectos/{obra_x}/asistido/elementos").status_code == 404
        assert c.post(f"/api/proyectos/{obra_x}/asistido/extraer-ia", json={"paginas": [1]}).status_code == 404
        assert c.post(f"/api/proyectos/{obra_x}/asistido/hojas/1/propuesta", json={}).status_code == 404
        assert c.post(f"/api/proyectos/{obra_x}/asistido/confirmar-lote", json={}).status_code == 404
