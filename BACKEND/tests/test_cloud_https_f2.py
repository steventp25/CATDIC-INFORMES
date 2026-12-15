# BACKEND/tests/test_cloud_https_f2.py
# Verifica que el soporte de nube (Render/Railway + HTTPS proxy) preserve intactas todas las garantías de F2.
import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import main
from identidad import guardia

pytestmark = pytest.mark.seguridad_real


def test_hosts_permitidos_incluye_render_y_rechaza_ajeno(monkeypatch):
    monkeypatch.setenv("RENDER_EXTERNAL_HOSTNAME", "catdic-suite.onrender.com")
    permitidos = guardia.hosts_permitidos()
    assert "catdic-suite.onrender.com" in permitidos
    assert "127.0.0.1" in permitidos
    assert "atacante.evil.com" not in permitidos


def test_cookie_secure_bajo_https_proxy_y_host_render(tmp_path, monkeypatch):
    monkeypatch.setenv("CATDIC_DB_PATH", str(tmp_path / "cloud_f2.db"))
    monkeypatch.delenv("CATDIC_DB_URL", raising=False)
    monkeypatch.setenv("RENDER_EXTERNAL_HOSTNAME", "catdic-suite.onrender.com")
    monkeypatch.delenv("CATDIC_COOKIE_SEGURA", raising=False)

    main.inicializar_bd()
    from database import get_connection
    from identidad import contrasenas

    conn = get_connection()
    try:
        conn.execute(
            """INSERT INTO usuarios (usuario, nombre_visible, hash_contrasena, activo, es_admin, creado_en, actualizado, version)
               VALUES (?, ?, ?, 1, 1, '2026-12-15T00:00:00', '2026-12-15T00:00:00', 1)""",
            ("admin-nube", "Admin Nube", contrasenas.generar_hash("ClaveSegura2026!")),
        )
        conn.commit()
    finally:
        conn.close()

    with TestClient(main.app, base_url="https://catdic-suite.onrender.com") as client:
        # 1) Origen ajeno debe seguir siendo rechazado con 403
        r_bad = client.post(
            "/api/sesion",
            headers={
                "Host": "catdic-suite.onrender.com",
                "Origin": "https://atacante.evil.com",
                "X-CATDIC-Peticion": "1",
                "X-Forwarded-Proto": "https",
            },
            json={"usuario": "admin-nube", "contrasena": "ClaveSegura2026!"},
        )
        assert r_bad.status_code == 403

        # 2) Mismo origen Render HTTPS -> 200 OK y cookie con Secure + HttpOnly + SameSite=strict
        r_ok = client.post(
            "/api/sesion",
            headers={
                "Host": "catdic-suite.onrender.com",
                "Origin": "https://catdic-suite.onrender.com",
                "X-CATDIC-Peticion": "1",
                "X-Forwarded-Proto": "https",
            },
            json={"usuario": "admin-nube", "contrasena": "ClaveSegura2026!"},
        )
        assert r_ok.status_code == 200
        set_cookie = r_ok.headers.get("set-cookie", "").lower()
        assert "httponly" in set_cookie
        assert "samesite=strict" in set_cookie
        assert "secure" in set_cookie

        # 3) Health check de Render (/entrar.html) responde 200 sin sesión
        r_hc = client.get("/entrar.html")
        assert r_hc.status_code == 200
