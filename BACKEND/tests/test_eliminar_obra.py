# BACKEND/tests/test_eliminar_obra.py
# Verifica DELETE /api/proyectos/{proyecto_id}: permisos F2, borrado atómico en cascada y auditoría.
import pytest
from fastapi.testclient import TestClient

import config
import main
from database import get_connection
from identidad import contrasenas

pytestmark = pytest.mark.seguridad_real

CAB = {"X-CATDIC-Peticion": "1", "Origin": "http://testserver"}


def _alta_usuario(usuario: str, clave: str, es_admin: int) -> int:
    conn = get_connection()
    try:
        cur = conn.execute(
            """INSERT INTO usuarios (usuario, nombre_visible, hash_contrasena, activo, es_admin, creado_en, actualizado, version)
               VALUES (?, ?, ?, 1, ?, '2026-12-15T00:00:00', '2026-12-15T00:00:00', 1)""",
            (usuario, usuario.upper(), contrasenas.generar_hash(clave), es_admin),
        )
        conn.commit()
        return int(cur.lastrowid)
    finally:
        conn.close()


def _entrar(cliente: TestClient, usuario: str, clave: str) -> None:
    r = cliente.post("/api/sesion", json={"usuario": usuario, "contrasena": clave}, headers=CAB)
    assert r.status_code == 200, r.text


def test_eliminar_proyecto_requiere_administrar_obra(tmp_path, monkeypatch):
    monkeypatch.setenv(config.ENV_DB_PATH, str(tmp_path / "del_obra.db"))
    monkeypatch.delenv("CATDIC_DB_URL", raising=False)
    monkeypatch.setenv(config.ENV_DATOS_RAIZ, str(tmp_path / "datos"))
    monkeypatch.setenv(config.ENV_DROPBOX_RAIZ, str(tmp_path / "dropbox"))
    monkeypatch.setenv("CATDIC_HOSTS_PERMITIDOS", "testserver")

    main.inicializar_bd()
    _alta_usuario("admin-del", "ClaveAdmin123!", es_admin=1)
    lector_id = _alta_usuario("lector-del", "ClaveLector123!", es_admin=0)

    cliente_admin = TestClient(main.app)
    _entrar(cliente_admin, "admin-del", "ClaveAdmin123!")

    r_crea = cliente_admin.post("/api/proyectos", json={"nombre": "Obra Prueba Borrar"}, headers=CAB)
    assert r_crea.status_code == 201, r_crea.text
    pid = r_crea.json()["proyecto"]["id"]

    # Dar al lector solo permiso 'consultar' en la obra
    conn = get_connection()
    try:
        conn.execute(
            "INSERT INTO membresias (usuario_id, obra_id, funciones, version, creada, actualizada) VALUES (?, ?, ?, 1, '2026-12-15', '2026-12-15')",
            (lector_id, pid, '["consultar"]'),
        )
        conn.commit()
    finally:
        conn.close()

    # Lector recibe 403 al intentar borrar
    cliente_lector = TestClient(main.app)
    _entrar(cliente_lector, "lector-del", "ClaveLector123!")
    r_forbid = cliente_lector.delete(f"/api/proyectos/{pid}", headers=CAB)
    assert r_forbid.status_code == 403

    # Admin con administrar_obra borra limpiamente
    r_del = cliente_admin.delete(f"/api/proyectos/{pid}", headers=CAB)
    assert r_del.status_code == 200, r_del.text
    assert r_del.json()["eliminado"] is True

    # Ya no existe en proyectos y quedó auditado
    conn = get_connection()
    try:
        assert conn.execute("SELECT 1 FROM proyectos WHERE id = ?", (pid,)).fetchone() is None
        aud = conn.execute(
            "SELECT accion FROM auditoria WHERE modulo = 'OBRAS' AND accion = 'ELIMINAR_PROYECTO' AND entidad_id = ?",
            (pid,),
        ).fetchone()
        assert aud is not None
    finally:
        conn.close()

    # Volver a borrar devuelve 404
    r_404 = cliente_admin.delete(f"/api/proyectos/{pid}", headers=CAB)
    assert r_404.status_code == 404
