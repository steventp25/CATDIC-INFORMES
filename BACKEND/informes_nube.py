# BACKEND/informes_nube.py
# Persistencia de informes PDF en Supabase Storage (`suite-informes`) + tabla `informes_nube`.
# Compatible con SQLite local y PostgreSQL 17 (Supabase / Render). Nunca sobrescribe archivos.
from __future__ import annotations

import json
import os
import re
import unicodedata
import uuid
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional

import httpx

import config
from database import get_connection, usuario_auditoria
from reglas_ingenieria import obtener_ruta_salida_sin_sobrescribir

BUCKET_INFORMES = "suite-informes"
BUCKET_CAMPO = "campo-imagenes"
BUCKET_GPR = "gpr-escaneos"

_DDL_INFORMES_NUBE_SQLITE = """
CREATE TABLE IF NOT EXISTS informes_nube (
    id TEXT PRIMARY KEY,
    proyecto_id TEXT NOT NULL,
    visita_id TEXT,
    tipo_informe TEXT NOT NULL DEFAULT 'STP-MIVED',
    codigo_informe TEXT NOT NULL DEFAULT '',
    version_informe INTEGER NOT NULL DEFAULT 1,
    estado TEXT NOT NULL DEFAULT 'Generado',
    storage_path_docx TEXT NOT NULL DEFAULT '',
    storage_path_pdf TEXT NOT NULL DEFAULT '',
    generado_en TIMESTAMP DEFAULT CURRENT_TIMESTAMP
)
"""


def cargar_config_supabase() -> Dict[str, str]:
    """Lee SUPABASE_URL y CATDIC_CAMPO_TOKEN desde env o ~/.gemini/config/supabase_catdic_prueba.env."""
    cfg = {
        "url": os.environ.get("SUPABASE_URL", "").strip().rstrip("/"),
        "token": os.environ.get("CATDIC_CAMPO_TOKEN", "").strip(),
    }
    if cfg["url"] and cfg["token"]:
        return cfg
    env_local = Path.home() / ".gemini" / "config" / "supabase_catdic_prueba.env"
    if env_local.is_file():
        try:
            for linea in env_local.read_text(encoding="utf-8").splitlines():
                linea = linea.strip()
                if not linea or linea.startswith("#") or "=" not in linea:
                    continue
                k, v = linea.split("=", 1)
                k = k.strip()
                v = v.strip().strip('"').strip("'")
                if k == "SUPABASE_URL" and not cfg["url"]:
                    cfg["url"] = v.rstrip("/")
                elif k == "CATDIC_CAMPO_TOKEN" and not cfg["token"]:
                    cfg["token"] = v
        except OSError:
            pass
    return cfg


def asegurar_tabla(conn) -> None:
    """En PostgreSQL la tabla ya existe vía migración; en SQLite local la crea si falta."""
    try:
        conn.execute("SELECT 1 FROM informes_nube LIMIT 1")
    except Exception:
        try:
            conn.rollback()
        except Exception:
            pass
        conn.execute(_DDL_INFORMES_NUBE_SQLITE)


def _slug_seguro(texto: str, max_len: int = 80) -> str:
    norm = unicodedata.normalize("NFKD", str(texto or ""))
    ascii_txt = "".join(c for c in norm if not unicodedata.combining(c))
    limpio = re.sub(r"[^A-Za-z0-9._-]+", "_", ascii_txt).strip("._-")
    return (limpio or "informe")[:max_len]


def _serializar(val: Any) -> Any:
    if hasattr(val, "isoformat"):
        return val.isoformat()
    if isinstance(val, (dict, list, int, float, bool)) or val is None:
        return val
    return str(val)


def subir_pdf_a_storage(storage_path: str, pdf_bytes: bytes, timeout: float = 60.0) -> Dict[str, Any]:
    """Sube un PDF al bucket privado `suite-informes` vía Edge Function `subir-informe-suite`."""
    cfg = cargar_config_supabase()
    if not cfg["url"] or not cfg["token"]:
        return {"subido": False, "motivo": "sin_config_supabase", "storage_path": ""}
    url = f"{cfg['url']}/functions/v1/subir-informe-suite"
    try:
        r = httpx.post(
            url,
            params={"bucket": BUCKET_INFORMES, "path": storage_path.lstrip("/")},
            headers={
                "X-CATDIC-Campo-Token": cfg["token"],
                "Content-Type": "application/pdf",
            },
            content=pdf_bytes,
            timeout=timeout,
        )
    except httpx.HTTPError as exc:
        return {"subido": False, "motivo": f"http_error: {exc}", "storage_path": ""}
    if r.status_code in (200, 201):
        return {"subido": True, "storage_path": storage_path.lstrip("/"), "bytes": len(pdf_bytes)}
    return {
        "subido": False,
        "status": r.status_code,
        "motivo": r.text[:240],
        "storage_path": "",
    }


def descargar_de_storage(bucket: str, storage_path: str, timeout: float = 45.0) -> Optional[bytes]:
    """Descarga bytes de un bucket privado de Supabase vía Edge Function `leer-archivo-campo`."""
    if bucket not in (BUCKET_CAMPO, BUCKET_GPR, BUCKET_INFORMES) or not storage_path or ".." in storage_path:
        return None
    cfg = cargar_config_supabase()
    if not cfg["url"] or not cfg["token"]:
        return None
    url = f"{cfg['url']}/functions/v1/leer-archivo-campo"
    try:
        r = httpx.get(
            url,
            params={"bucket": bucket, "path": storage_path.lstrip("/")},
            headers={"X-CATDIC-Campo-Token": cfg["token"]},
            timeout=timeout,
        )
    except httpx.HTTPError:
        return None
    if r.status_code != 200:
        return None
    return r.content


def siguiente_version(conn, proyecto_id: str, codigo_informe: str) -> int:
    asegurar_tabla(conn)
    row = conn.execute(
        """SELECT MAX(version_informe) AS max_v
           FROM informes_nube
           WHERE proyecto_id = ? AND codigo_informe = ?""",
        (proyecto_id, codigo_informe),
    ).fetchone()
    actual = row["max_v"] if row and row["max_v"] is not None else 0
    return int(actual) + 1


def registrar_informe_nube(
    proyecto_id: str,
    tipo_informe: str,
    codigo_informe: str,
    pdf_bytes: bytes,
    nombre_archivo: str,
    *,
    visita_id: Optional[str] = None,
    estado: str = "Generado",
    ruta_local: Optional[Path] = None,
    usuario: Optional[str] = None,
    subir_nube: bool = True,
) -> Dict[str, Any]:
    """
    Guarda copia local (sin sobrescribir), sube a Supabase Storage (`suite-informes`) y registra
    la fila versionada en `informes_nube`. Nunca sobrescribe versiones anteriores.
    """
    if not pdf_bytes or not pdf_bytes.startswith(b"%PDF-"):
        raise ValueError("El contenido no es un PDF válido.")

    usuario_reg = usuario or usuario_auditoria()
    conn = get_connection()
    try:
        asegurar_tabla(conn)
        version = siguiente_version(conn, proyecto_id, codigo_informe)

        # Nombre versionado único para Storage y disco
        nombre_base = re.sub(r"\.pdf$", "", nombre_archivo or codigo_informe, flags=re.IGNORECASE).strip()
        nombre_base = re.sub(r'[<>:"/\\|?*]', " ", nombre_base)
        nombre_base = " ".join(nombre_base.split()) or codigo_informe
        if version > 1 and not re.search(r"\sv\d+$", nombre_base, re.IGNORECASE):
            nombre_final = f"{nombre_base} v{version}.pdf"
        else:
            nombre_final = f"{nombre_base}.pdf"

        if ruta_local is None:
            carpeta_local = config.obtener_salida_pruebas() / _slug_seguro(proyecto_id, 60)
            carpeta_local.mkdir(parents=True, exist_ok=True)
            destino_local = obtener_ruta_salida_sin_sobrescribir(carpeta_local, nombre_final)
            destino_local.write_bytes(pdf_bytes)
        else:
            destino_local = Path(ruta_local)

        ts_tag = datetime.now().strftime("%Y%m%d_%H%M%S")
        slug_proj = _slug_seguro(proyecto_id, 50)
        slug_file = _slug_seguro(re.sub(r"\.pdf$", "", nombre_final, flags=re.IGNORECASE), 90)
        storage_rel = f"{slug_proj}/{slug_file}_v{version}_{ts_tag}.pdf"

        res_subida: Dict[str, Any] = {"subido": False, "storage_path": ""}
        if subir_nube:
            res_subida = subir_pdf_a_storage(storage_rel, pdf_bytes)
            if not res_subida.get("subido") and res_subida.get("status") == 409:
                storage_rel = f"{slug_proj}/{slug_file}_v{version}_{ts_tag}_{uuid.uuid4().hex[:4]}.pdf"
                res_subida = subir_pdf_a_storage(storage_rel, pdf_bytes)

        storage_path_guardado = res_subida.get("storage_path") or ""
        informe_id = str(uuid.uuid4())
        ahora_iso = datetime.now().isoformat()

        # Verificar si visita_id existe en visitas (para respetar FK ON DELETE SET NULL en PG)
        visita_fk = None
        if visita_id:
            v_ok = conn.execute("SELECT 1 FROM visitas WHERE id = ?", (visita_id,)).fetchone()
            if v_ok is not None:
                visita_fk = visita_id

        conn.execute(
            """INSERT INTO informes_nube
               (id, proyecto_id, visita_id, tipo_informe, codigo_informe,
                version_informe, estado, storage_path_docx, storage_path_pdf)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                informe_id,
                proyecto_id,
                visita_fk,
                tipo_informe,
                codigo_informe,
                version,
                estado,
                str(destino_local),  # guardamos ruta local de respaldo en campo auxiliar si aplica
                storage_path_guardado,
            ),
        )
        conn.execute(
            """INSERT INTO auditoria (fecha_hora, usuario, modulo, accion, entidad_id, detalle_json)
               VALUES (?, ?, ?, ?, ?, ?)""",
            (
                ahora_iso,
                usuario_reg,
                "INFORMES_NUBE",
                "PUBLICAR_INFORME_NUBE",
                informe_id,
                json.dumps(
                    {
                        "proyecto_id": proyecto_id,
                        "visita_id": visita_fk,
                        "tipo_informe": tipo_informe,
                        "codigo_informe": codigo_informe,
                        "version": version,
                        "estado": estado,
                        "nombre": destino_local.name,
                        "bytes": len(pdf_bytes),
                        "storage_path_pdf": storage_path_guardado,
                        "subido_storage": bool(res_subida.get("subido")),
                    },
                    ensure_ascii=False,
                ),
            ),
        )
        conn.commit()
    finally:
        conn.close()

    return {
        "id": informe_id,
        "proyecto_id": proyecto_id,
        "visita_id": visita_fk,
        "tipo_informe": tipo_informe,
        "codigo_informe": codigo_informe,
        "version": version,
        "estado": estado,
        "nombre": destino_local.name,
        "ruta_local": str(destino_local),
        "storage_path_pdf": storage_path_guardado,
        "subido_storage": bool(res_subida.get("subido")),
        "bytes": len(pdf_bytes),
        "fecha": ahora_iso,
    }


def listar_informes_nube(conn, proyecto_id: str) -> List[Dict[str, Any]]:
    try:
        rows = conn.execute(
            """SELECT id, proyecto_id, visita_id, tipo_informe, codigo_informe,
                      version_informe, estado, storage_path_docx, storage_path_pdf, generado_en
               FROM informes_nube
               WHERE proyecto_id = ?
               ORDER BY generado_en DESC, version_informe DESC""",
            (proyecto_id,),
        ).fetchall()
    except Exception:
        try:
            conn.rollback()
        except Exception:
            pass
        return []
    out: List[Dict[str, Any]] = []
    for r in rows:
        d = {k: _serializar(r[k]) for k in r.keys()}
        out.append(d)
    return out


def obtener_informe_nube(conn, informe_id: str, proyecto_id: Optional[str] = None) -> Optional[Dict[str, Any]]:
    try:
        if proyecto_id:
            row = conn.execute(
                """SELECT id, proyecto_id, visita_id, tipo_informe, codigo_informe,
                          version_informe, estado, storage_path_docx, storage_path_pdf, generado_en
                   FROM informes_nube
                   WHERE id = ? AND proyecto_id = ?""",
                (informe_id, proyecto_id),
            ).fetchone()
        else:
            row = conn.execute(
                """SELECT id, proyecto_id, visita_id, tipo_informe, codigo_informe,
                          version_informe, estado, storage_path_docx, storage_path_pdf, generado_en
                   FROM informes_nube
                   WHERE id = ?""",
                (informe_id,),
            ).fetchone()
    except Exception:
        try:
            conn.rollback()
        except Exception:
            pass
        return None
    if row is None:
        return None
    return {k: _serializar(row[k]) for k in row.keys()}


def leer_bytes_informe_nube(registro: Dict[str, Any]) -> Optional[bytes]:
    """Obtiene los bytes del PDF desde disco local si existe o desde Supabase Storage (`suite-informes`)."""
    ruta_loc = str(registro.get("storage_path_docx") or "").strip()
    if ruta_loc and ruta_loc.lower().endswith(".pdf"):
        p = Path(ruta_loc)
        try:
            if p.is_file():
                return p.read_bytes()
        except OSError:
            pass
    sp = str(registro.get("storage_path_pdf") or "").strip()
    if sp:
        return descargar_de_storage(BUCKET_INFORMES, sp)
    return None
