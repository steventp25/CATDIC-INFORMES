# BACKEND/tests/test_suite_panel_v2.py
# Pruebas S6: endpoints de suite_panel (estado de obra, paquete Campo v3, semanal, Visor GPR)
# y verificación de los archivos servidos del Frontend v2.
import base64
import io
import json

from fastapi.testclient import TestClient
from PIL import Image

import config
import main


def _cliente(tmp_path, monkeypatch):
    monkeypatch.setenv(config.ENV_DB_PATH, str(tmp_path / "catdic_s6_test.db"))
    monkeypatch.setenv(config.ENV_DROPBOX_RAIZ, str(tmp_path / "dropbox"))
    monkeypatch.setenv(config.ENV_DATOS_RAIZ, str(tmp_path / "datos"))
    return TestClient(main.app)


def test_frontend_v2_activos_servidos(tmp_path, monkeypatch):
    with _cliente(tmp_path, monkeypatch) as c:
        r = c.get("/")
        assert r.status_code == 200
        assert "css/suite-v2.css" in r.text
        assert "js/v2/app-v2.js" in r.text
        assert "js/v2/visor-gpr.js" in r.text
        assert "js/v2/esclerometria.js" in r.text
        assert "vendor/vue/vue.global.prod.min.js" in r.text
        for ruta in ("/css/suite-v2.css", "/js/v2/app-v2.js", "/js/v2/visor-gpr.js", "/js/v2/esclerometria.js"):
            assert c.get(ruta).status_code == 200, ruta


def test_estado_obra_persistencia_y_validacion(tmp_path, monkeypatch):
    with _cliente(tmp_path, monkeypatch) as c:
        dash = c.get("/api/dashboard").json()
        pid = dash["proyectos"][0]["id"]

        r0 = c.get(f"/api/suite/proyectos/{pid}/estado")
        assert r0.status_code == 200
        assert r0.json()["estado"]["metrica_tipo"] == "torre"

        # Validación 422 si metrica_tipo es inválido
        bad = c.put(f"/api/suite/proyectos/{pid}/estado", json={"metrica_tipo": "otra"})
        assert bad.status_code == 422

        # Guardar métrica por edificios + punto de esclerometría
        payload = {
            "tipo_obra": "levantamiento",
            "metrica_tipo": "edificios",
            "edificios": [{"codigo": "H2", "nombre": "Bloque H2", "avance": 80, "pisosListos": "3/4", "estado": "En curso"}],
            "esclerometria": {
                "criterio": "sin-descarte",
                "unidad": "kg/cm²",
                "desviacion": "muestral",
                "puntos": [{"id": "p1", "elemento": "C4", "nivel": "N2", "fcEquipo": 295, "fcDiseno": 280, "lecturas": [46, 47, 48]}],
            },
        }
        put_r = c.put(f"/api/suite/proyectos/{pid}/estado", json=payload)
        assert put_r.status_code == 200
        assert put_r.json()["estado"]["metrica_tipo"] == "edificios"

        r1 = c.get(f"/api/suite/proyectos/{pid}/estado")
        assert r1.status_code == 200
        est = r1.json()["estado"]
        assert est["tipo_obra"] == "levantamiento"
        assert est["edificios"][0]["codigo"] == "H2"
        assert est["esclerometria"]["puntos"][0]["fcEquipo"] == 295


def test_semanal_y_paquete_campo_v3_desde_ui(tmp_path, monkeypatch):
    with _cliente(tmp_path, monkeypatch) as c:
        dash = c.get("/api/dashboard").json()
        pid = dash["proyectos"][0]["id"]

        sem = c.get("/api/suite/semanal?desde=2026-12-01&hasta=2026-12-31")
        assert sem.status_code == 200
        data_sem = sem.json()
        assert data_sem["desde"] == "2026-12-01"
        assert data_sem["resumen"]["obras_visibles"] >= 1

        buf = io.BytesIO()
        Image.new("RGB", (64, 48), (90, 120, 150)).save(buf, format="JPEG")
        foto_b64 = base64.b64encode(buf.getvalue()).decode("ascii")
        paquete_lev = {
            "formato": "catdic-paquete-visita",
            "version": 3,
            "generado_por": "CATDIC Campo (v31)",
            "generado_en": "2026-12-09T14:00:00Z",
            "obra": "Obra Prueba",
            "proyecto_suite_id": pid,
            "visita": {
                "id_cliente": "vis-ui-lev-1",
                "modo": "levantamiento",
                "nombre": "Levantamiento N2",
                "fecha": "2026-12-09",
                "clase": "Parcial",
                "nivel": "Nivel 2",
            },
            "elementos": [
                {
                    "orden": 1,
                    "id_elemento_cliente": "itm_1",
                    "tipo": "COLUMNA",
                    "id": "C4",
                    "nivel": "Nivel 2",
                    "ejes": {"caso": "cruce_puntual", "letra_1": "B", "letra_2": "", "num_1": "2", "num_2": ""},
                    "estado": "Conforme",
                    "obra": {},
                    "dimensiones": {"cara_frontal": 0.45, "cara_lateral": 0.45},
                    "fotos": [{"numero": 1, "mime": "image/jpeg", "tomada_en": "2026-12-09T14:00:00Z", "base64": foto_b64}],
                }
            ],
        }
        files = {"archivo": ("lev_prueba.catdic-visita.json", json.dumps(paquete_lev).encode("utf-8"), "application/json")}
        up = c.post(f"/api/suite/proyectos/{pid}/paquete-campo", files=files)
        assert up.status_code == 201, up.text
        assert up.json()["resultado"]["estado_bandeja"] == "sin_procesar"


def test_gpr_catalogo_y_scan_csv_proceq(tmp_path, monkeypatch):
    gpr_dir = tmp_path / "gpr_root"
    proy_dir = gpr_dir / "TORRE_P16"
    proy_dir.mkdir(parents=True)
    csv_file = proy_dir / "COL_C4_20261207T101400_L01_1A2B3C4D.csv"
    csv_file.write_text(
        "PREFIJO_PROCEQ\n"
        "t_ns,z_m,x_0.00,x_0.10,x_0.20,x_0.30\n"
        "0.0,0.0,0.1,0.2,0.1,0.0\n"
        "1.0,0.05,0.5,1.2,0.4,0.1\n"
        "2.0,0.10,-0.3,0.8,-0.2,0.0\n",
        encoding="utf-8",
    )
    monkeypatch.setenv("CATDIC_GPR_RAIZ", str(gpr_dir))

    with _cliente(tmp_path, monkeypatch) as c:
        cat = c.get("/api/suite/gpr/catalogo")
        assert cat.status_code == 200
        body = cat.json()
        assert body["disponible"] is True
        assert body["total_scans"] == 1
        rel = body["proyectos"][0]["scans"][0]["rel"]

        sc = c.get("/api/suite/gpr/scan", params={"rel": rel})
        assert sc.status_code == 200
        sdata = sc.json()
        assert len(sdata["t_ns"]) == 3
        assert len(sdata["x_m"]) == 4
        assert len(sdata["matriz"]) == 3

        # Bloqueo de path traversal
        trav = c.get("/api/suite/gpr/scan", params={"rel": "../otra_cosa.csv"})
        assert trav.status_code == 404
