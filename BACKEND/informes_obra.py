# BACKEND/informes_obra.py
# Etapa 5 · B3g — Informes de una obra, de SOLO LECTURA. No hay una tabla de informes: cada PDF que publica el
# procesador de la cola queda en un evento `pdf_generado` de `trabajo_eventos` con
# {visita_id, formato, ruta, con_dudas, bytes}; `creado` es la fecha del evento.
# - informes_de_obra(proyecto_id): los PDF de las visitas de esa obra, del más nuevo al más viejo. Un archivo que ya no
#   está en disco se marca (`existe: false`) y NO se oculta.
# - ruta_registrada(ruta): True solo si `ruta` aparece TAL CUAL en un evento `pdf_generado`. La ruta del archivo que
#   se abre en el navegador solo se sirve si pasa por aquí: no hay rutas libres ni `..`.
# Nunca mueve, borra ni escribe nada (ni en disco ni en la BD).
import json
import re
from pathlib import Path
from typing import Dict, List, Optional

from database import get_connection
import informes_nube

RE_VERSION = re.compile(r"\s+v(\d+)\.pdf$", re.IGNORECASE)


class ObraNoEncontrada(LookupError):
    """La obra no existe (el endpoint la responde con 404)."""


def version_del_nombre(nombre: str) -> int:
    """La N del sufijo final ' vN' (CLAUDE.md §5.2). Sin sufijo es la primera versión."""
    m = RE_VERSION.search(nombre or "")
    return int(m.group(1)) if m else 1


def _datos(txt) -> Dict:
    try:
        d = json.loads(txt or "{}")
    except (TypeError, ValueError):
        return {}
    return d if isinstance(d, dict) else {}


def _nombre_de(ruta) -> str:
    # El nombre del archivo, sea cual sea el separador que haya quedado en la ruta registrada.
    return str(ruta or "").replace("\\", "/").rstrip("/").split("/")[-1]


def _existe(ruta) -> bool:
    try:
        return bool(ruta) and Path(ruta).is_file()
    except (OSError, ValueError):
        return False


def informes_de_obra(proyecto_id: str) -> List[Dict]:
    conn = get_connection()
    try:
        if conn.execute("SELECT 1 FROM proyectos WHERE id = ?", (proyecto_id,)).fetchone() is None:
            raise ObraNoEncontrada("Proyecto no encontrado.")
        filas = conn.execute("""
            SELECT e.trabajo_id, e.n, e.datos_json, e.creado, v.id AS visita_id, v.numero, v.nombre_carpeta
            FROM trabajo_eventos e JOIN visitas v ON v.id = json_extract(e.datos_json, '$.visita_id')
            WHERE e.tipo = 'pdf_generado' AND v.proyecto_id = ?
            ORDER BY e.creado DESC, e.trabajo_id DESC, e.n DESC""", (proyecto_id,)).fetchall()
        nube_rows = informes_nube.listar_informes_nube(conn, proyecto_id)
    finally:
        conn.close()

    # Índice de espejos en informes_nube por ruta_local (guardada en storage_path_docx cuando es .pdf)
    nube_por_ruta = {}
    nube_usados = set()
    for nr in nube_rows:
        rloc = str(nr.get("storage_path_docx") or "").strip()
        if rloc:
            nube_por_ruta[rloc] = nr

    informes = []
    for f in filas:
        d = _datos(f["datos_json"])
        ruta = d.get("ruta")
        nombre = _nombre_de(ruta)
        bytes_ = d.get("bytes")
        espejo = nube_por_ruta.get(str(ruta or ""))
        if espejo:
            nube_usados.add(espejo["id"])
        sp_pdf = str((espejo or {}).get("storage_path_pdf") or "")
        existe_real = _existe(ruta) or bool(sp_pdf)
        item = {
            "formato": d.get("formato"),
            "visita": {"id": f["visita_id"], "numero": f["numero"], "nombre_carpeta": f["nombre_carpeta"]},
            "trabajo_id": f["trabajo_id"],
            "fecha": f["creado"],
            "nombre": nombre or None,
            "version": version_del_nombre(nombre),
            "bytes": bytes_ if isinstance(bytes_, int) and not isinstance(bytes_, bool) else None,
            "con_dudas": bool(d.get("con_dudas")),
            "existe": existe_real,
            "ruta": ruta,
        }
        if espejo:
            item["informe_nube_id"] = espejo["id"]
            item["storage_path_pdf"] = sp_pdf
        informes.append(item)

    # Informes emitidos directamente en la nube (Levantamiento PDF, STP desde Campo Nube, etc.)
    for nr in nube_rows:
        if nr["id"] in nube_usados:
            continue
        rloc = str(nr.get("storage_path_docx") or "").strip()
        sp_pdf = str(nr.get("storage_path_pdf") or "").strip()
        nombre = _nombre_de(rloc) or _nombre_de(sp_pdf) or f"{nr.get('codigo_informe') or nr.get('tipo_informe')}.pdf"
        est = str(nr.get("estado") or "Generado")
        informes.append({
            "id": nr["id"],
            "informe_nube_id": nr["id"],
            "formato": nr.get("tipo_informe") or "PDF",
            "tipo": nr.get("tipo_informe") or "PDF",
            "codigo_informe": nr.get("codigo_informe") or "",
            "estado": est,
            "visita": {"id": nr.get("visita_id"), "numero": None, "nombre_carpeta": nr.get("codigo_informe") or ""},
            "trabajo_id": None,
            "fecha": nr.get("generado_en"),
            "nombre": nombre,
            "version": int(nr.get("version_informe") or 1),
            "bytes": None,
            "con_dudas": "duda" in est.lower() or "preliminar" in est.lower(),
            "existe": _existe(rloc) or bool(sp_pdf),
            "ruta": None,
            "storage_path_pdf": sp_pdf,
            "origen": "nube",
        })

    if nube_rows:
        informes.sort(key=lambda x: str(x.get("fecha") or ""), reverse=True)
    return informes


def buscar_nube_por_ruta(ruta: Optional[str]) -> Optional[Dict]:
    """Busca en informes_nube el respaldo en Storage de un PDF generado por el procesador."""
    if not ruta:
        return None
    conn = get_connection()
    try:
        row = conn.execute(
            """SELECT id, proyecto_id, visita_id, tipo_informe, codigo_informe,
                      version_informe, estado, storage_path_docx, storage_path_pdf, generado_en
               FROM informes_nube
               WHERE storage_path_docx = ?
               ORDER BY generado_en DESC LIMIT 1""",
            (ruta,),
        ).fetchone()
        if row is None:
            return None
        return {k: row[k] for k in row.keys()}
    except Exception:
        return None
    finally:
        conn.close()


def ruta_registrada(ruta: Optional[str]) -> bool:
    """True si `ruta` aparece, igual carácter por carácter, en algún evento `pdf_generado`."""
    if not ruta:
        return False
    conn = get_connection()
    try:
        filas = conn.execute("SELECT datos_json FROM trabajo_eventos WHERE tipo = 'pdf_generado'").fetchall()
    finally:
        conn.close()
    return any(_datos(f["datos_json"]).get("ruta") == ruta for f in filas)
