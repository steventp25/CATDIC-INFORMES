# BACKEND/tests/test_informes_nube_y_generadores.py
# Pruebas completas (100% sintéticas y offline) de:
#   - Persistencia en `informes_nube` y fallback desde Supabase Storage cuando falta disco local (Render)
#   - Generador PDF de Levantamiento Estructural (HV) con planta, fotos, GPR y esclerometría
#   - Generador PDF de Supervisión STP-MIVED desde Campo Nube con cruce a `elementos_diseno`
#   - Puente 1-clic de ingesta Campo Nube -> `visitas` + `elementos_visita`
from __future__ import annotations

import io
import json
import sqlite3
import uuid

import pymupdf
import pytest
from fastapi.testclient import TestClient
from PIL import Image

import bd
import config
import database
import informes_nube
import main
from generators import levantamiento as gen_lev
from generators import stp_campo as gen_stp

PID = "obra-informes-test"
H_MUT = {"X-CATDIC-Peticion": "1", "Origin": "http://testserver"}


def _jpeg_sintetico(color=(40, 120, 70), size=(640, 420)) -> bytes:
    img = Image.new("RGB", size, color)
    buf = io.BytesIO()
    img.save(buf, format="JPEG", quality=80)
    return buf.getvalue()


def _bd():
    conn = bd.conectar(config.obtener_db_path(), 15.0)
    conn.row_factory = sqlite3.Row
    return conn


def _crear_tablas_campo_sqlite(conn) -> None:
    conn.executescript(
        """
        CREATE TABLE IF NOT EXISTS campo_paquetes_v3 (
            id TEXT PRIMARY KEY,
            id_cliente TEXT NOT NULL,
            version_paquete INTEGER NOT NULL DEFAULT 1,
            proyecto_id TEXT,
            obra TEXT,
            modo TEXT NOT NULL,
            fecha_visita TEXT,
            nombre_visita TEXT,
            estado_bandeja TEXT DEFAULT 'sin_procesar',
            total_elementos INTEGER DEFAULT 0,
            total_fotos INTEGER DEFAULT 0,
            ruta_archivo TEXT DEFAULT '',
            recibido_en TEXT DEFAULT CURRENT_TIMESTAMP
        );
        CREATE TABLE IF NOT EXISTS plantas (
            id TEXT PRIMARY KEY,
            proyecto_id TEXT NOT NULL,
            visita_id TEXT,
            paquete_v3_id TEXT,
            nivel TEXT DEFAULT '',
            nombre TEXT DEFAULT '',
            storage_path_original TEXT DEFAULT '',
            storage_path_marcada TEXT DEFAULT '',
            mostrar_linea INTEGER DEFAULT 1,
            ancho_px INTEGER,
            alto_px INTEGER
        );
        CREATE TABLE IF NOT EXISTS ruta_puntos (
            id TEXT PRIMARY KEY,
            proyecto_id TEXT NOT NULL,
            visita_id TEXT,
            paquete_v3_id TEXT,
            planta_id TEXT,
            elemento_id TEXT,
            id_punto_cliente TEXT DEFAULT '',
            orden INTEGER DEFAULT 1,
            coord_x REAL DEFAULT 0.5,
            coord_y REAL DEFAULT 0.5,
            tipo TEXT DEFAULT '',
            codigo TEXT DEFAULT '',
            ejes TEXT DEFAULT '',
            nivel TEXT DEFAULT ''
        );
        CREATE TABLE IF NOT EXISTS elementos_campo (
            id TEXT PRIMARY KEY,
            proyecto_id TEXT NOT NULL,
            visita_id TEXT,
            paquete_v3_id TEXT,
            orden INTEGER DEFAULT 1,
            tipo TEXT NOT NULL,
            codigo TEXT DEFAULT '',
            nivel TEXT DEFAULT '',
            ejes_texto TEXT DEFAULT '',
            ejes_json TEXT DEFAULT '{}',
            scanner_num TEXT DEFAULT '',
            estado TEXT DEFAULT '',
            mediciones TEXT DEFAULT '',
            dimensiones_json TEXT DEFAULT '{}',
            armado_obra_json TEXT DEFAULT '{}',
            hallazgos_visuales TEXT DEFAULT '[]',
            descripcion TEXT DEFAULT ''
        );
        CREATE TABLE IF NOT EXISTS fotos_elemento (
            id TEXT PRIMARY KEY,
            elemento_id TEXT NOT NULL,
            numero_global INTEGER DEFAULT 1,
            orden_en_elemento INTEGER DEFAULT 1,
            nombre_archivo TEXT DEFAULT '',
            storage_path TEXT DEFAULT '',
            hora_toma TEXT DEFAULT ''
        );
        CREATE TABLE IF NOT EXISTS escaneos_gpr (
            id TEXT PRIMARY KEY,
            proyecto_id TEXT NOT NULL,
            elemento_id TEXT,
            scanner_num TEXT DEFAULT '',
            cara_escaneada TEXT DEFAULT '',
            direccion TEXT DEFAULT '',
            archivo_gpr_path TEXT DEFAULT '',
            radargrama_img_path TEXT DEFAULT '',
            cantidad_varillas INTEGER,
            espaciamiento_cm REAL,
            recubrimiento_cm REAL,
            diametro_est_mm REAL,
            profundidad_max_cm REAL,
            notas_tecnicas TEXT DEFAULT ''
        );
        """
    )


@pytest.fixture
def entorno(tmp_path, monkeypatch):
    (tmp_path / "bd").mkdir()
    (tmp_path / "datos").mkdir()
    (tmp_path / "cache").mkdir()
    (tmp_path / "salida").mkdir()
    monkeypatch.setenv(config.ENV_DB_PATH, str(tmp_path / "bd" / "prueba.db"))
    monkeypatch.setenv(config.ENV_DATOS_RAIZ, str(tmp_path / "datos"))
    monkeypatch.setenv(config.ENV_CACHE_RAIZ, str(tmp_path / "cache"))
    monkeypatch.setenv(config.ENV_SALIDA_PRUEBAS, str(tmp_path / "salida"))
    monkeypatch.setenv(config.ENV_DROPBOX_RAIZ, str(tmp_path / "dropbox"))
    monkeypatch.setenv("SUPABASE_URL", "")
    monkeypatch.setenv("CATDIC_CAMPO_TOKEN", "")
    # Evitar leer archivo ~/.gemini/config/supabase_catdic_prueba.env durante pruebas unitarias
    monkeypatch.setattr(informes_nube, "cargar_config_supabase", lambda: {"url": "", "token": ""})

    database.inicializar_bd()
    with _bd() as conn:
        _crear_tablas_campo_sqlite(conn)
        informes_nube.asegurar_tabla(conn)
        conn.execute(
            """INSERT INTO proyectos
               (id, nombre, tipo, formato_defecto, cliente, provincia, sector, direccion_obra,
                residente_obra, no_licencia, no_solicitud, actualizado)
               VALUES (?, ?, 'Levantamiento', 'STP-MIVED', 'Cliente Prueba', 'Samaná', 'Las Terrenas',
                       'Calle Principal #10', 'Ing. Residente Test', 'LIC-001', 'SOL-001', '2026-12-15')""",
            (PID, "Proyecto Piloto CATDIC"),
        )
        # Diseño sintético para cruce STP
        conn.execute(
            """INSERT INTO elementos_diseno
               (uid, proyecto_id, id_elemento, tipo_elemento, nivel_rango, ejes,
                hoja_plano_origen, archivo_plano_origen, datos_diseno_json,
                estado_campos_json, recorte_planta_json, recorte_detalle_json,
                fuente_json, pendientes_json, actualizado)
               VALUES ('ed-c1', ?, 'C1', 'COLUMNA', 'N1', 'A-1', 'E-01', 'MANUAL', ?, '{}', '{}', '{}', '{}', '[]', '2026-12-15')""",
            (PID, json.dumps({"b_m": "0.40", "h_m": "0.40", "fc": "280 kg/cm2", "acero_longitudinal": "8Ø3/4\"", "estribos": "Ø3/8\" @ 0.15"})),
        )
        # Paquete de Levantamiento
        conn.execute(
            """INSERT INTO campo_paquetes_v3
               (id, id_cliente, version_paquete, proyecto_id, obra, modo, fecha_visita, nombre_visita, total_elementos, total_fotos)
               VALUES ('pv3_lev_1', 'cli_lev_1', 1, ?, 'Piloto', 'levantamiento', '2026-12-14', 'Horizontal G111-112', 2, 2)""",
            (PID,),
        )
        conn.execute(
            """INSERT INTO plantas (id, proyecto_id, paquete_v3_id, nivel, nombre, storage_path_marcada, ancho_px, alto_px)
               VALUES ('pl_1', ?, 'pv3_lev_1', 'N1', 'Planta Techo', 'PILOTO/planta_marcada.jpg', 800, 600)""",
            (PID,),
        )
        conn.execute(
            """INSERT INTO elementos_campo
               (id, proyecto_id, paquete_v3_id, orden, tipo, codigo, nivel, ejes_texto, scanner_num,
                mediciones, dimensiones_json, hallazgos_visuales, descripcion)
               VALUES
               ('el_l1', ?, 'pv3_lev_1', 1, 'VIGA', 'VP7', 'N1', 'A-1/2', '1001', 'b=0.30 m · h=0.50 m', '{"b":0.3,"h":0.5}', '["Fisura capilar"]', 'Barras longitudinales verificadas'),
               ('el_l2', ?, 'pv3_lev_1', 2, 'LOSA', 'L6', 'N1', 'A-B/1-2', '1002', 'e=0.18 m', '{"espesor":0.18}', '[]', '')""",
            (PID, PID),
        )
        conn.execute(
            """INSERT INTO fotos_elemento (id, elemento_id, numero_global, orden_en_elemento, nombre_archivo, storage_path, hora_toma)
               VALUES
               ('f_l1', 'el_l1', 1, 1, '01.jpg', 'PILOTO/f1.jpg', '10:05'),
               ('f_l2', 'el_l2', 2, 1, '02.jpg', 'PILOTO/f2.jpg', '10:12')""",
        )
        conn.execute(
            """INSERT INTO escaneos_gpr
               (id, proyecto_id, elemento_id, scanner_num, cantidad_varillas, espaciamiento_cm, recubrimiento_cm, notas_tecnicas)
               VALUES ('gpr_1', ?, 'el_l1', '1001', 4, 15.0, 3.8, 'Acero inferior continuo')""",
            (PID,),
        )

        # Paquete de Supervisión
        conn.execute(
            """INSERT INTO campo_paquetes_v3
               (id, id_cliente, version_paquete, proyecto_id, obra, modo, fecha_visita, nombre_visita, total_elementos, total_fotos)
               VALUES ('pv3_stp_1', 'cli_stp_1', 1, ?, 'Piloto', 'supervision', '2026-12-14', 'Columnas N1', 2, 2)""",
            (PID,),
        )
        conn.execute(
            """INSERT INTO elementos_campo
               (id, proyecto_id, paquete_v3_id, orden, tipo, codigo, nivel, ejes_texto, ejes_json,
                estado, mediciones, armado_obra_json, descripcion)
               VALUES
               ('el_s1', ?, 'pv3_stp_1', 1, 'COLUMNA', 'C1', 'N1', 'A-1', '{"caso":"cruce","letra_1":"A","num_1":"1"}',
                'Conforme', '0.32 x 0.32 m sobre acero', '{"fila_stp":"col","textos":{"f":"0.15"},"medidas_acero":{"c":0.32,"d":0.32}}', 'Armado conforme'),
               ('el_s2', ?, 'pv3_stp_1', 2, 'VIGA', 'VE', 'N1', 'A-1/2', '{"caso":"tramo","letra_1":"A","num_1":"1","num_2":"2"}',
                'Pendiente', '', '{"fila_stp":"viga","textos":{},"medidas_acero":{}}', 'Inf. Falta 2-1/2"')""",
            (PID, PID),
        )
        conn.execute(
            """INSERT INTO fotos_elemento (id, elemento_id, numero_global, orden_en_elemento, nombre_archivo, storage_path, hora_toma)
               VALUES
               ('f_s1', 'el_s1', 1, 1, '01_c1.jpg', 'PILOTO/s1.jpg', '11:00'),
               ('f_s2', 'el_s2', 2, 1, '02_ve.jpg', 'PILOTO/s2.jpg', '11:10')""",
        )
        conn.commit()
    return tmp_path


@pytest.fixture
def cliente(entorno):
    with TestClient(main.app) as c:
        yield c


def _mock_descargar_imgs(rutas, **kwargs):
    jpg = _jpeg_sintetico()
    return {str(r): (jpg, 640, 420) for r in rutas if r}


def test_generar_levantamiento_pdf_y_abrir_en_suite(cliente, monkeypatch):
    monkeypatch.setattr(gen_lev, "descargar_imagenes_storage", _mock_descargar_imgs)
    r = cliente.post(f"/api/suite/proyectos/{PID}/informes/levantamiento", json={}, headers=H_MUT)
    assert r.status_code == 201, r.text
    body = r.json()
    assert body["ok"] is True
    assert body["resumen"]["visitas"] == 1
    assert body["resumen"]["elementos"] == 2
    assert body["resumen"]["escaneos_gpr_vinculados"] == 1
    assert body["resumen"]["paginas"] >= 4
    inf = body["informe"]
    assert inf["version"] == 1
    assert inf["tipo_informe"] == "LEVANTAMIENTO-HV"

    # Debe aparecer en el listado de informes de la obra
    lista = cliente.get(f"/api/proyectos/{PID}/informes").json()["informes"]
    assert any(i.get("informe_nube_id") == inf["id"] and i["existe"] is True for i in lista)

    # Debe descargarse como PDF válido y contener texto real + firma en blanco
    pdf_resp = cliente.get(f"/api/suite/proyectos/{PID}/informes-nube/{inf['id']}/pdf")
    assert pdf_resp.status_code == 200
    assert pdf_resp.headers["content-type"].startswith("application/pdf")
    assert pdf_resp.content.startswith(b"%PDF-")

    doc = pymupdf.open(stream=pdf_resp.content, filetype="pdf")
    texto = " ".join("\n".join(p.get_text() for p in doc).split())
    doc.close()
    assert "Proyecto Piloto CATDIC" in texto
    assert "VP7" in texto
    assert "Acero inferior continuo" in texto
    assert "pendiente de verificar" in texto  # escáner 1002 sin resultado GPR
    assert "firma en blanco" in texto.lower()

    # Segunda generación incrementa versión sin sobrescribir
    r2 = cliente.post(f"/api/suite/proyectos/{PID}/informes/levantamiento", json={}, headers=H_MUT)
    assert r2.status_code == 201
    assert r2.json()["informe"]["version"] == 2


def test_generar_stp_campo_pdf_y_cruce_diseno(cliente, monkeypatch):
    monkeypatch.setattr(gen_stp, "descargar_imagenes_storage", _mock_descargar_imgs)
    r = cliente.post(
        f"/api/suite/proyectos/{PID}/informes/stp",
        json={"paquete_v3_id": "pv3_stp_1"},
        headers=H_MUT,
    )
    assert r.status_code == 201, r.text
    body = r.json()
    assert body["ok"] is True
    assert body["resumen"]["elementos"] == 2
    assert body["resumen"]["conformes"] == 1
    assert body["resumen"]["con_diseno"] == 1
    assert body["resumen"]["preliminar"] is True  # VE sin diseño y Pendiente
    inf = body["informe"]

    pdf_resp = cliente.get(f"/api/suite/proyectos/{PID}/informes-nube/{inf['id']}/pdf")
    assert pdf_resp.status_code == 200 and pdf_resp.content.startswith(b"%PDF-")
    doc = pymupdf.open(stream=pdf_resp.content, filetype="pdf")
    texto = "\n".join(p.get_text() for p in doc)
    doc.close()
    assert "STP-MIVED" in texto
    assert "280 kg/cm2" in texto
    assert 'Inf. Falta 2-1/2"' in texto
    assert "pendiente de verificar" in texto


def test_fallback_storage_cuando_disco_efimero_se_borra(cliente, monkeypatch):
    pdf_mock = b"%PDF-1.4\n% nube-storage\n"
    almacen = {}

    def fake_subir(path, data, timeout=60.0):
        almacen[path] = data
        return {"subido": True, "storage_path": path, "bytes": len(data)}

    def fake_descargar(bucket, path, timeout=45.0):
        return almacen.get(path)

    monkeypatch.setattr(informes_nube, "subir_pdf_a_storage", fake_subir)
    monkeypatch.setattr(informes_nube, "descargar_de_storage", fake_descargar)

    reg = informes_nube.registrar_informe_nube(
        proyecto_id=PID,
        tipo_informe="STP-MIVED",
        codigo_informe="STP-FALLBACK",
        pdf_bytes=pdf_mock,
        nombre_archivo="Piloto - STP - Prueba.pdf",
        subir_nube=True,
    )
    assert reg["subido_storage"] is True
    # Simular reinicio de Render: borrar copia local del disco
    from pathlib import Path
    Path(reg["ruta_local"]).unlink()
    assert not Path(reg["ruta_local"]).exists()

    # La API debe seguir sirviendo el PDF desde Supabase Storage
    resp = cliente.get(f"/api/suite/proyectos/{PID}/informes-nube/{reg['id']}/pdf")
    assert resp.status_code == 200
    assert resp.content == pdf_mock


def test_ingestar_campo_nube_a_stp(cliente, monkeypatch):
    monkeypatch.setattr(gen_stp, "descargar_imagenes_storage", _mock_descargar_imgs)
    r = cliente.post(f"/api/suite/proyectos/{PID}/campo-nube/pv3_stp_1/ingestar-stp", json={}, headers=H_MUT)
    assert r.status_code == 201, r.text
    body = r.json()
    assert body["status"] == "ok"
    assert body["resultado"].get("visita_id")
    # Verificar que se creó la visita y sus elementos en BD
    with _bd() as conn:
        vis = conn.execute("SELECT COUNT(*) FROM visitas WHERE proyecto_id = ?", (PID,)).fetchone()[0]
        els = conn.execute("SELECT COUNT(*) FROM elementos_visita").fetchone()[0]
    assert vis == 1 and els == 2


def test_levantamiento_no_cruza_escaner_entre_visitas_ni_edificios(cliente, monkeypatch):
    """Con el mismo número de escáner (#1001) en dos edificios/visitas de la misma obra,
    levantamiento.py y campo-nube/{uid} solo vinculan por elemento_id o por prefijo '<obra>/<visita>/'."""
    slug_pid = gen_lev.slug_gpr(PID)
    with _bd() as conn:
        # Limpiar gpr_1 del fixture para aislar este escenario
        conn.execute("DELETE FROM escaneos_gpr")
        # Segunda visita en la MISMA obra con el MISMO scanner_num '1001'
        conn.execute(
            """INSERT INTO campo_paquetes_v3
               (id, id_cliente, version_paquete, proyecto_id, obra, modo, fecha_visita, nombre_visita, total_elementos, total_fotos)
               VALUES ('pv3_lev_2', 'cli_lev_2', 1, ?, 'Piloto', 'levantamiento', '2026-12-15', 'Vertical G105-106', 1, 0)""",
            (PID,),
        )
        conn.execute(
            """INSERT INTO elementos_campo
               (id, proyecto_id, paquete_v3_id, orden, tipo, codigo, nivel, ejes_texto, scanner_num)
               VALUES ('el_g105_1', ?, 'pv3_lev_2', 1, 'COLUMNA', 'C105', 'N1', 'B-2', '1001')""",
            (PID,),
        )
        # Escaneo 1001 de G111-112 cuyo elemento_id apunta a una versión vieja (reenvío de Campo)
        conn.execute(
            """INSERT INTO escaneos_gpr
               (id, proyecto_id, elemento_id, scanner_num, archivo_gpr_path, radargrama_img_path, profundidad_max_cm, notas_tecnicas)
               VALUES
               ('gpr_g111_1001', ?, 'el_version_vieja', '1001', ?, ?, 45.0, 'Solo pertenece a G111-112'),
               ('gpr_sin_ruta_1002', ?, NULL, '1002', '', '', 40.0, 'Sin carpeta de visita no debe enlazar')""",
            (
                PID,
                f"{slug_pid}/horizontal-g111-112/1001/ficha.json",
                f"{slug_pid}/horizontal-g111-112/1001/editado.png",
                PID,
            ),
        )
        conn.commit()

    datos = gen_lev._cargar_datos_levantamiento(PID)
    visitas_por_id = {v["paquete"]["id"]: v for v in datos["visitas"]}

    # Horizontal G111-112: el_l1 (1001) sí enlaza por prefijo de visita; el_l2 (1002) sin ruta NO enlaza
    els_g111 = {e["id"]: e for e in visitas_por_id["pv3_lev_1"]["elementos"]}
    assert len(els_g111["el_l1"]["gpr"]) == 1
    assert els_g111["el_l1"]["gpr"][0]["id"] == "gpr_g111_1001"
    assert els_g111["el_l2"]["gpr"] == []

    # Vertical G105-106: el_g105_1 (1001) JAMÁS debe recibir el radargrama de G111-112
    els_g105 = {e["id"]: e for e in visitas_por_id["pv3_lev_2"]["elementos"]}
    assert els_g105["el_g105_1"]["gpr"] == []

    # Endpoint detalle campo-nube/{uid} devuelve rutas editado/original/ficha sin cruzar edificios ni inventar conteos
    r_g111 = cliente.get(f"/api/suite/proyectos/{PID}/campo-nube/pv3_lev_1")
    assert r_g111.status_code == 200
    mapa_g111 = {e["id"]: e for e in r_g111.json()["elementos"]}
    gpr_ui = mapa_g111["el_l1"]["gpr"]
    assert gpr_ui is not None
    assert gpr_ui["tiene_editado"] is True
    assert gpr_ui["ruta_editado"] == f"{slug_pid}/horizontal-g111-112/1001/editado.png"
    assert gpr_ui["ruta_original"] == f"{slug_pid}/horizontal-g111-112/1001/original.png"
    assert gpr_ui["ruta_ficha"] == f"{slug_pid}/horizontal-g111-112/1001/ficha.json"
    assert "cantidad_varillas" not in gpr_ui
    assert "diametro_est_mm" not in gpr_ui
    assert mapa_g111["el_l2"]["gpr"] is None

    r_g105 = cliente.get(f"/api/suite/proyectos/{PID}/campo-nube/pv3_lev_2")
    assert r_g105.status_code == 200
    assert r_g105.json()["elementos"][0]["gpr"] is None


def test_levantamiento_pdf_inserta_radargramas_editado_y_original_y_mantiene_preliminar(cliente, monkeypatch):
    """El PDF descarga radargramas desde gpr-escaneos (editado si existe; original si no),
    dibuja 1 elemento por página cuando hay radargrama, no dice 'resultados GPR publicados'
    y mantiene estado Preliminar mientras falten resultados numéricos o campos de cabecera/elemento."""
    from generators.pdf_base import preparar_imagen_jpeg

    slug_pid = gen_lev.slug_gpr(PID)
    ruta_edit = f"{slug_pid}/horizontal-g111-112/1001/editado.png"
    ruta_orig = f"{slug_pid}/horizontal-g111-112/1002/original.png"

    with _bd() as conn:
        conn.execute("DELETE FROM escaneos_gpr")
        # Sin resultados numéricos ni notas técnicas (como los 72 escaneos reales de Portofino)
        conn.execute(
            """INSERT INTO escaneos_gpr
               (id, proyecto_id, elemento_id, scanner_num, archivo_gpr_path, radargrama_img_path, profundidad_max_cm)
               VALUES
               ('gpr_e1', ?, 'el_l1', '1001', ?, ?, 99.7),
               ('gpr_e2', ?, 'el_l2', '1002', ?, ?, 99.8)""",
            (
                PID, f"{slug_pid}/horizontal-g111-112/1001/ficha.json", ruta_edit,
                PID, f"{slug_pid}/horizontal-g111-112/1002/ficha.json", ruta_orig,
            ),
        )
        conn.commit()

    llamadas = []

    def fake_fetch(rutas, bucket=informes_nube.BUCKET_CAMPO, max_lado=1000, calidad=72, **kwargs):
        llamadas.append((bucket, list(rutas), max_lado, calidad))
        if bucket == informes_nube.BUCKET_GPR:
            # Simular PNG RGBA (como original.png de A117-118) pasado por preparar_imagen_jpeg
            im = Image.new("RGBA", (1600, 960), (20, 40, 60, 128))
            buf = io.BytesIO()
            im.save(buf, format="PNG")
            prep = preparar_imagen_jpeg(buf.getvalue(), max_lado=max_lado, calidad=calidad)
            assert prep is not None
            return {str(r): prep for r in rutas if r}
        jpg = _jpeg_sintetico()
        return {str(r): (jpg, 640, 420) for r in rutas if r}

    monkeypatch.setattr(gen_lev, "descargar_imagenes_storage", fake_fetch)

    r = cliente.post(f"/api/suite/proyectos/{PID}/informes/levantamiento", json={}, headers=H_MUT)
    assert r.status_code == 201, r.text
    body = r.json()
    inf = body["informe"]
    res = body["resumen"]

    # Debe haber descargado desde ambos buckets (campo-imagenes y gpr-escaneos)
    buckets = {b for b, _, _, _ in llamadas}
    assert informes_nube.BUCKET_CAMPO in buckets
    assert informes_nube.BUCKET_GPR in buckets

    # Ambos elementos tienen radargrama, ninguno tiene resultados numéricos en BD -> estado sigue Preliminar
    assert res["escaneos_gpr_campo"] == 2
    assert res["escaneos_gpr_radargramas"] == 2
    assert res["escaneos_gpr_resultados"] == 0
    assert inf["estado"] == "Preliminar"

    pdf_resp = cliente.get(f"/api/suite/proyectos/{PID}/informes-nube/{inf['id']}/pdf")
    assert pdf_resp.status_code == 200
    doc = pymupdf.open(stream=pdf_resp.content, filetype="pdf")
    try:
        textos_pags = [p.get_text() for p in doc]
        texto_portada = textos_pags[0]
        assert "2 con radargrama disponible" in texto_portada
        assert "resultados GPR publicados" not in texto_portada
        assert "ENTREGA PRELIMINAR" in texto_portada

        # Cada elemento con radargrama va en su propia página con etiqueta IMAGEN EDITADA / IMAGEN ORIGINAL + imagen embebida
        pags_ficha_1 = [i for i, t in enumerate(textos_pags) if "FICHA #1" in t]
        pags_ficha_2 = [i for i, t in enumerate(textos_pags) if "FICHA #2" in t]
        assert len(pags_ficha_1) == 1 and len(pags_ficha_2) == 1
        assert pags_ficha_1[0] != pags_ficha_2[0]  # 1 elemento por página cuando hay radargrama

        p1_txt = textos_pags[pags_ficha_1[0]]
        p2_txt = textos_pags[pags_ficha_2[0]]
        assert "RADARGRAMA GPR" in p1_txt and "IMAGEN EDITADA" in p1_txt
        assert "RADARGRAMA GPR" in p2_txt and "IMAGEN ORIGINAL" in p2_txt

        # Cada página de ficha con radargrama debe tener al menos: logo + foto de campo + radargrama (>= 3 imágenes)
        assert len(doc[pags_ficha_1[0]].get_images()) >= 3
        assert len(doc[pags_ficha_2[0]].get_images()) >= 3
    finally:
        doc.close()


def test_gpr_nube_listar_leer_matriz_npz_y_guardar_edicion(cliente, monkeypatch):
    """Verifica el flujo completo de Opción A en backend:
    1. GET /gpr-nube lista escaneos con visita y elemento asociado.
    2. GET /gpr-nube/{id}/matriz decodifica matriz.npz en Python puro (sin numpy en producción) y devuelve disponible=False si falta.
    3. POST /gpr-nube/{id}/edicion valida PNG, llama a guardar-edicion-gpr, actualiza radargrama_img_path y no inventa conteos."""
    import base64
    import struct
    import zipfile
    from suite_panel import rutas as suite_rutas

    slug_pid = gen_lev.slug_gpr(PID)
    scan_id = "b70efca0-f0c5-48dd-a27d-c3a0d496160f"
    ruta_base = f"{slug_pid}/horizontal-g111-112/1001"
    with _bd() as conn:
        conn.execute("DELETE FROM escaneos_gpr")
        conn.execute(
            """INSERT INTO escaneos_gpr
               (id, proyecto_id, elemento_id, scanner_num, archivo_gpr_path, radargrama_img_path, profundidad_max_cm)
               VALUES (?, ?, 'el_l1', '1001', ?, ?, 99.7)""",
            (scan_id, PID, f"{ruta_base}/ficha.json", f"{ruta_base}/original.png"),
        )
        conn.commit()

    # 1. Listado gpr-nube
    r_list = cliente.get(f"/api/suite/proyectos/{PID}/gpr-nube")
    assert r_list.status_code == 200, r_list.text
    body_list = r_list.json()
    assert body_list["total"] == 1
    sc = body_list["escaneos"][0]
    assert sc["id"] == scan_id
    assert sc["tiene_editado"] is False
    assert sc["ruta_base"] == ruta_base
    assert sc["visita_nombre"] == "Horizontal G111-112"
    assert sc["elemento"]["codigo"] == "VP7"

    # 2a. Matriz aún no subida -> disponible=False limpio
    monkeypatch.setattr(informes_nube, "descargar_de_storage", lambda b, p, timeout=35.0: None)
    r_m0 = cliente.get(f"/api/suite/proyectos/{PID}/gpr-nube/{scan_id}/matriz")
    assert r_m0.status_code == 200
    assert r_m0.json()["disponible"] is False

    # 2b. Construir un .npz válido con arreglos .npy v1.0 float32 (sin depender de numpy)
    def _npy_f32(shape, vals):
        hdr = f"{{'descr': '<f4', 'fortran_order': False, 'shape': {shape}, }}".encode("latin-1")
        pad = (16 - ((10 + len(hdr) + 1) % 16)) % 16
        hdr_full = hdr + b" " * pad + b"\n"
        return b"\x93NUMPY\x01\x00" + struct.pack("<H", len(hdr_full)) + hdr_full + struct.pack(f"<{len(vals)}f", *vals)

    npz_buf = io.BytesIO()
    with zipfile.ZipFile(npz_buf, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("t_ns.npy", _npy_f32((4,), [0.0, 4.0, 8.0, 12.0]))
        zf.writestr("x_m.npy", _npy_f32((3,), [0.0, 0.2, 0.4]))
        zf.writestr("A.npy", _npy_f32((4, 3), [0.1 * i for i in range(12)]))

    monkeypatch.setattr(informes_nube, "descargar_de_storage", lambda b, p, timeout=35.0: npz_buf.getvalue())
    r_m1 = cliente.get(f"/api/suite/proyectos/{PID}/gpr-nube/{scan_id}/matriz")
    assert r_m1.status_code == 200, r_m1.text
    jm = r_m1.json()
    assert jm["disponible"] is True
    assert jm["filas_original"] == 4 and jm["trazas_original"] == 3
    assert len(jm["matriz"]) == 4 and len(jm["matriz"][0]) == 3

    # 3. Guardar edición (PNG válido -> actualiza radargrama_img_path, deja conteos en NULL)
    im = Image.new("RGB", (64, 48), (12, 20, 18))
    pbuf = io.BytesIO()
    im.save(pbuf, format="PNG")
    png_b64 = "data:image/png;base64," + base64.b64encode(pbuf.getvalue()).decode("ascii")

    enviados = []

    def fake_edge(sid, pid, rbase, png_b, ed_doc):
        enviados.append((sid, pid, rbase, len(png_b), ed_doc))
        return {"ok": True, "radargrama_img_path": f"{rbase}/editado.png", "edicion_path": f"{rbase}/edicion.json"}

    monkeypatch.setattr(suite_rutas, "_enviar_edicion_gpr_edge", fake_edge)

    r_bad = cliente.post(
        f"/api/suite/proyectos/{PID}/gpr-nube/{scan_id}/edicion",
        json={"png_base64": base64.b64encode(b"no-es-png-1234567890").decode("ascii")},
        headers=H_MUT,
    )
    assert r_bad.status_code == 400

    r_ok = cliente.post(
        f"/api/suite/proyectos/{PID}/gpr-nube/{scan_id}/edicion",
        json={
            "png_base64": png_b64,
            "barras": [{"x_m": 0.155, "z_cm": 9.4, "manual": True}],
            "params": {"er": 7.2, "gain_db": 0.0},
            "resumen": {"n": 1, "z_mean": 9.4},
        },
        headers=H_MUT,
    )
    assert r_ok.status_code == 200, r_ok.text
    assert r_ok.json()["ok"] is True
    assert r_ok.json()["ruta_editado"] == f"{ruta_base}/editado.png"
    assert len(enviados) == 1
    assert enviados[0][4]["origen"] == "catdic-suite-web"

    with _bd() as conn:
        row = conn.execute(
            "SELECT radargrama_img_path, cantidad_varillas, diametro_est_mm FROM escaneos_gpr WHERE id = ?",
            (scan_id,),
        ).fetchone()
    assert row["radargrama_img_path"] == f"{ruta_base}/editado.png"
    assert row["cantidad_varillas"] is None
    assert row["diametro_est_mm"] is None
