# BACKEND/suite_panel/rutas.py
# S6 — API de apoyo para CATDIC Suite v2 (estado por obra, paquete Campo v3 desde UI,
# reporte semanal real y catálogo opcional del Visor GPR Proceq).
# Compatible con SQLite y PostgreSQL 17 (S1). Respeta Regla de Oro #1 (nunca inventa datos)
# y Fundación F2 (todas las rutas registradas en identidad/guardia.py).
from __future__ import annotations

import ast
import base64
import hashlib
import io
import json
import os
import re
import struct
import uuid
import zipfile
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any, Dict, List, Optional

import httpx
from fastapi import APIRouter, File, HTTPException, Query, UploadFile
from fastapi.responses import FileResponse, Response
from pydantic import BaseModel, Field

import config
import informes_nube
from database import get_connection, usuario_auditoria
from generators import levantamiento as gen_levantamiento
from generators import stp_campo as gen_stp_campo
from identidad.guardia import obras_del_usuario
from plano.asistido import lector_api
from sync import paquete_visita

router = APIRouter(prefix="/api/suite", tags=["suite-v2"])

ENV_GPR_RAIZ = "CATDIC_GPR_RAIZ"
MAX_BYTES_PAQUETE = 60 * 1024 * 1024  # 60 MB (contrato v3 §5)
_GPR_NAME_RE = re.compile(
    r"^(?P<name>.*)_(?P<created>\d{8}T\d{6})_(?P<line>[^_]*)_(?P<sid>[0-9A-Fa-f]{8})$"
)

_DDL_ESTADO = """
CREATE TABLE IF NOT EXISTS suite_obra_estado (
    proyecto_id TEXT PRIMARY KEY,
    estado_json TEXT NOT NULL,
    actualizado TIMESTAMP DEFAULT CURRENT_TIMESTAMP
)
"""


def _asegurar_tabla(conn) -> None:
    conn.execute(_DDL_ESTADO)


def _inferir_tipo_obra(proyecto: Dict[str, Any]) -> str:
    txt = " ".join(
        str(proyecto.get(k) or "")
        for k in ("tipo_servicio", "servicio", "nombre")
    ).lower()
    if any(tok in txt for tok in ("levantamiento", "hv-", "evaluacion", "evaluación", "gpr")):
        return "levantamiento"
    return "supervision"


def _estado_defecto(proyecto: Dict[str, Any]) -> Dict[str, Any]:
    return {
        "tipo_obra": _inferir_tipo_obra(proyecto),
        "metrica_tipo": "torre",
        "pisos": [],
        "edificios": [],
        "alcance_lev": {
            "visual": "Pendiente",
            "dimensional": "Pendiente",
            "estructural": "Pendiente",
            "esclerometria": "Pendiente",
        },
        "insumos_lev": [
            {"clave": "planos", "nombre": "Planos existentes / vigentes", "ok": False},
            {"clave": "fotos", "nombre": "Fotos de campo (CATDIC Campo v3)", "ok": False},
            {"clave": "dimensional", "nombre": "Levantamiento visual y dimensional", "ok": False},
            {"clave": "escaner", "nombre": "Escáner GPR Proceq", "ok": False},
            {"clave": "esclerometria", "nombre": "Esclerometría (datos del equipo)", "ok": False},
            {"clave": "probetas", "nombre": "Probetas / núcleos del cliente", "ok": False},
        ],
        "esclerometria": {
            "criterio": "sin-descarte",
            "unidad": "kg/cm²",
            "desviacion": "muestral",
            "puntos": [],
        },
        "cierre": {
            "estado": "Abierto",
            "checklist": [
                {"id": "fmt-ck-inspecciones", "texto": "Todas las inspecciones realizadas y último nivel inspeccionado", "estado": "Pendiente"},
                {"id": "fmt-ck-aprobados", "texto": "Todos los elementos estructurales aprobados según planos sellados", "estado": "Pendiente"},
                {"id": "fmt-ck-licencia", "texto": "Proyecto terminado según licencia y planos sellados", "estado": "Pendiente"},
                {"id": "fmt-ck-homologacion", "texto": "Modificaciones listadas y planos homologados o pendientes", "estado": "Pendiente"},
                {"id": "fmt-ck-probetas", "texto": "Evidencias de probetas de últimos elementos entregadas", "estado": "Pendiente"},
                {"id": "fmt-ck-formularios", "texto": "Todos los formularios MIVED firmados por residente", "estado": "Pendiente"},
                {"id": "fmt-ck-ficha", "texto": "Ficha coincide con licencia y licencia anexa", "estado": "Pendiente"},
                {"id": "fmt-ck-ubicacion", "texto": "Ubicación con plano aprobado y coordenadas GPS", "estado": "Pendiente"},
                {"id": "fmt-ck-fotos", "texto": "Cada elemento aplicable con foto en obra frente a plano", "estado": "Pendiente"},
                {"id": "fmt-ck-firmas", "texto": "Supervisor y residente con CODIA (firmas en blanco, nunca fabricadas)", "estado": "Pendiente"},
            ],
            "secciones": [
                {"id": "fmt-portada", "titulo": "Portada e Índice", "estado": "Pendiente"},
                {"id": "fmt-ficha", "titulo": "Ficha de datos generales y Licencia", "estado": "Pendiente"},
                {"id": "fmt-ubicacion", "titulo": "Ubicación del proyecto (plano + GPS)", "estado": "Pendiente"},
                {"id": "fmt-conjunto", "titulo": "Planta de conjunto, séptico y cisterna", "estado": "Pendiente"},
                {"id": "fmt-elevaciones", "titulo": "Levantamiento fotográfico de elevaciones y núcleo", "estado": "Pendiente"},
                {"id": "fmt-observaciones", "titulo": "Observaciones, Conclusiones y Firmas", "estado": "Pendiente"},
            ],
            "notas": "",
        },
        "correcciones": [],
        "gpr_carpeta": "",
        "gpr_confirmados": [],
    }


class EstadoObraPayload(BaseModel):
    tipo_obra: Optional[str] = None
    metrica_tipo: Optional[str] = None
    pisos: Optional[List[Dict[str, Any]]] = None
    edificios: Optional[List[Dict[str, Any]]] = None
    alcance_lev: Optional[Dict[str, Any]] = None
    insumos_lev: Optional[List[Dict[str, Any]]] = None
    esclerometria: Optional[Dict[str, Any]] = None
    cierre: Optional[Dict[str, Any]] = None
    correcciones: Optional[List[Dict[str, Any]]] = None
    gpr_carpeta: Optional[str] = None
    gpr_confirmados: Optional[List[Dict[str, Any]]] = None


def _cargar_proyecto(conn, proyecto_id: str) -> Dict[str, Any]:
    fila = conn.execute("SELECT * FROM proyectos WHERE id = ?", (proyecto_id,)).fetchone()
    if fila is None:
        raise HTTPException(status_code=404, detail="Proyecto no encontrado.")
    return dict(fila)


@router.get("/proyectos/{proyecto_id}/estado")
def obtener_estado_obra(proyecto_id: str):
    conn = get_connection()
    try:
        _asegurar_tabla(conn)
        conn.commit()
        proyecto = _cargar_proyecto(conn, proyecto_id)
        base = _estado_defecto(proyecto)
        fila = conn.execute(
            "SELECT estado_json, actualizado FROM suite_obra_estado WHERE proyecto_id = ?",
            (proyecto_id,),
        ).fetchone()
        if fila and fila["estado_json"]:
            try:
                guardado = json.loads(fila["estado_json"])
                if isinstance(guardado, dict):
                    base.update(guardado)
            except ValueError:
                pass
        return {
            "proyecto_id": proyecto_id,
            "estado": base,
            "actualizado": str(fila["actualizado"]) if fila and fila["actualizado"] else None,
        }
    finally:
        conn.close()


@router.put("/proyectos/{proyecto_id}/estado")
def guardar_estado_obra(proyecto_id: str, payload: EstadoObraPayload):
    cambios = payload.model_dump(exclude_unset=True)
    if "tipo_obra" in cambios and cambios["tipo_obra"] not in ("supervision", "levantamiento"):
        raise HTTPException(status_code=422, detail="tipo_obra debe ser 'supervision' o 'levantamiento'.")
    if "metrica_tipo" in cambios and cambios["metrica_tipo"] not in ("torre", "edificios"):
        raise HTTPException(status_code=422, detail="metrica_tipo debe ser 'torre' o 'edificios'.")

    conn = get_connection()
    try:
        _asegurar_tabla(conn)
        proyecto = _cargar_proyecto(conn, proyecto_id)
        estado = _estado_defecto(proyecto)
        prev = conn.execute(
            "SELECT estado_json FROM suite_obra_estado WHERE proyecto_id = ?",
            (proyecto_id,),
        ).fetchone()
        if prev and prev["estado_json"]:
            try:
                estado.update(json.loads(prev["estado_json"]))
            except ValueError:
                pass
        estado.update(cambios)
        texto = json.dumps(estado, ensure_ascii=False)
        if prev is None:
            conn.execute(
                "INSERT INTO suite_obra_estado (proyecto_id, estado_json, actualizado) VALUES (?, ?, CURRENT_TIMESTAMP)",
                (proyecto_id, texto),
            )
        else:
            conn.execute(
                "UPDATE suite_obra_estado SET estado_json = ?, actualizado = CURRENT_TIMESTAMP WHERE proyecto_id = ?",
                (texto, proyecto_id),
            )
        conn.execute(
            """INSERT INTO auditoria (fecha_hora, usuario, modulo, accion, entidad_id, detalle_json)
               VALUES (?, ?, ?, ?, ?, ?)""",
            (
                datetime.now().isoformat(),
                usuario_auditoria(),
                "SUITE_PANEL",
                "ACTUALIZAR_ESTADO_OBRA",
                proyecto_id,
                json.dumps({"claves": sorted(cambios.keys())}, ensure_ascii=False),
            ),
        )
        conn.commit()
        return {"status": "ok", "proyecto_id": proyecto_id, "estado": estado}
    finally:
        conn.close()


def _ruta_sin_sobrescribir(carpeta: Path, nombre: str) -> Path:
    base = re.sub(r"[^A-Za-z0-9._-]+", "_", nombre or "paquete.catdic-visita.json").strip("._") or "paquete.json"
    destino = carpeta / base
    if not destino.exists():
        return destino
    stem = destino.stem
    suf = destino.suffix or ".json"
    n = 2
    while True:
        cand = carpeta / f"{stem}_v{n}{suf}"
        if not cand.exists():
            return cand
        n += 1


@router.post("/proyectos/{proyecto_id}/paquete-campo", status_code=201)
async def subir_paquete_campo(proyecto_id: str, archivo: UploadFile = File(...)):
    """Recibe un archivo .catdic-visita.json (v1, v2 o v3) desde la interfaz de Visitas
    y lo ingesta mediante el empalme S5 (`paquete_visita.ingestar_paquete_v3_supervision`)."""
    contenido = await archivo.read()
    if not contenido:
        raise HTTPException(status_code=400, detail="El archivo del paquete está vacío.")
    if len(contenido) > MAX_BYTES_PAQUETE:
        raise HTTPException(status_code=413, detail="El paquete supera el límite de 60 MB.")
    try:
        datos = json.loads(contenido.decode("utf-8"))
    except (UnicodeDecodeError, ValueError):
        raise HTTPException(status_code=400, detail="El archivo no es un JSON válido de CATDIC Campo.")
    if not isinstance(datos, dict) or datos.get("version") not in (1, 2, 3):
        raise HTTPException(status_code=422, detail="El paquete debe tener version 1, 2 o 3 de CATDIC Campo.")

    conn = get_connection()
    try:
        _cargar_proyecto(conn, proyecto_id)
    finally:
        conn.close()

    carpeta = Path(config.obtener_datos_raiz()) / proyecto_id / "campo_paquetes"
    carpeta.mkdir(parents=True, exist_ok=True)
    destino = _ruta_sin_sobrescribir(carpeta, archivo.filename or "paquete.catdic-visita.json")
    destino.write_bytes(contenido)
    sha256 = hashlib.sha256(contenido).hexdigest()

    try:
        resultado = paquete_visita.ingestar_paquete_v3_supervision(
            proyecto_id=proyecto_id,
            ruta_paquete=destino,
            usuario=usuario_auditoria(),
            respaldar=True,
        )
    except Exception as exc:
        raise HTTPException(status_code=422, detail=f"No se pudo ingestar el paquete: {exc}")

    return {
        "status": "ok",
        "sha256": sha256,
        "archivo": destino.name,
        "resultado": resultado,
    }


def _rango_semana(desde_str: Optional[str], hasta_str: Optional[str]) -> tuple[str, str]:
    hoy = date.today()
    lunes = hoy - timedelta(days=hoy.weekday())
    domingo = lunes + timedelta(days=6)
    return (desde_str or lunes.isoformat())[:10], (hasta_str or domingo.isoformat())[:10]


@router.get("/semanal")
def reporte_semanal(
    desde: Optional[str] = Query(None),
    hasta: Optional[str] = Query(None),
):
    """Reporte semanal basado únicamente en fechas reales registradas en BD (F2 filtrado)."""
    d_ini, d_fin = _rango_semana(desde, hasta)
    visibles = obras_del_usuario()
    conn = get_connection()
    try:
        proyectos = [
            dict(r) for r in conn.execute("SELECT * FROM proyectos ORDER BY nombre ASC").fetchall()
            if r["id"] in visibles
        ]
        visitas = [
            dict(r) for r in conn.execute("SELECT * FROM visitas ORDER BY fecha_visita DESC").fetchall()
            if r["proyecto_id"] in visibles
        ]
        dudas = [
            dict(r) for r in conn.execute("SELECT * FROM dudas_y_hallazgos WHERE resuelta = 0").fetchall()
            if r["proyecto_id"] in visibles
        ]
    finally:
        conn.close()

    def en_rango(f) -> bool:
        s = str(f or "")[:10]
        return len(s) == 10 and d_ini <= s <= d_fin

    visitas_sem = [v for v in visitas if en_rango(v.get("fecha_visita"))]
    por_obra = []
    for p in proyectos:
        pid = p["id"]
        v_obra = [v for v in visitas_sem if v["proyecto_id"] == pid]
        d_obra = [d for d in dudas if d["proyecto_id"] == pid]
        por_obra.append({
            "id": pid,
            "nombre": p["nombre"],
            "tipo_servicio": p.get("tipo_servicio") or "",
            "avance_obra": p.get("avance_obra") or 0,
            "visitas_semana": v_obra,
            "total_visitas_obra": sum(1 for v in visitas if v["proyecto_id"] == pid),
            "dudas_abiertas": len(d_obra),
        })

    return {
        "desde": d_ini,
        "hasta": d_fin,
        "resumen": {
            "obras_visibles": len(proyectos),
            "obras_con_movimiento": sum(1 for x in por_obra if x["visitas_semana"]),
            "visitas_semana": len(visitas_sem),
            "dudas_abiertas_total": len(dudas),
        },
        "obras": por_obra,
    }


@router.get("/gpr/catalogo")
def catalogo_gpr():
    """Lista los archivos CSV exportados del Proceq GP8000/GP8800 si CATDIC_GPR_RAIZ está configurada."""
    raiz_str = (os.environ.get(ENV_GPR_RAIZ) or "").strip()
    if not raiz_str:
        return {
            "disponible": False,
            "raiz": None,
            "proyectos": [],
            "mensaje": "Define CATDIC_GPR_RAIZ (ej. carpeta 02_backups_legibles) para listar escaneos Proceq automáticamente, o abre cualquier CSV local directo en el navegador.",
        }
    raiz = Path(raiz_str)
    if not raiz.exists() or not raiz.is_dir():
        return {
            "disponible": False,
            "raiz": str(raiz),
            "proyectos": [],
            "mensaje": f"La carpeta CATDIC_GPR_RAIZ no existe o no es accesible: {raiz}",
        }

    proyectos: Dict[str, Dict[str, Any]] = {}
    for csv_path in sorted(raiz.rglob("*.csv"))[:500]:
        rel = csv_path.relative_to(raiz).as_posix()
        parts = rel.split("/")
        if parts[0] == "_Papelera":
            continue
        proy = parts[0] if len(parts) > 1 else "(sin proyecto)"
        sid = csv_path.stem
        m = _GPR_NAME_RE.match(sid)
        created = ""
        name = sid
        line = ""
        if m:
            c = m.group("created")
            created = f"{c[0:4]}-{c[4:6]}-{c[6:8]} {c[9:11]}:{c[11:13]}"
            name = m.group("name")
            line = m.group("line")
        item = {
            "id": sid,
            "name": name,
            "line": line,
            "created": created,
            "rel": rel,
            "size_kb": round(csv_path.stat().st_size / 1024, 1),
        }
        proyectos.setdefault(proy, {"name": proy, "scans": []})["scans"].append(item)

    lista = sorted(proyectos.values(), key=lambda x: x["name"].lower())
    return {
        "disponible": True,
        "raiz": str(raiz),
        "proyectos": lista,
        "total_scans": sum(len(p["scans"]) for p in lista),
    }


def _parse_proceq_csv_bytes(raw: bytes, max_cols: int = 240, max_rows: int = 160) -> Dict[str, Any]:
    """Parser liviano sin dependencias extra para CSV exportados de Proceq GP8000/GP8800."""
    m = re.search(rb"t(\\)?_ns,z(\\)?_m", raw)
    if not m:
        raise ValueError("No se encontró la cabecera t_ns,z_m del archivo Proceq.")
    text = raw[m.start():].decode("utf-8", "ignore").replace("\\_", "_")
    lines = text.splitlines()
    header = [h.strip() for h in lines[0].split(",")]
    ncol = len(header)
    if ncol < 3:
        raise ValueError("El CSV Proceq no contiene trazas B-scan suficientes.")

    x_vals: List[float] = []
    for i, h in enumerate(header[2:]):
        xm = re.search(r"[-+]?\d+(?:\.\d+)?", h)
        x_vals.append(float(xm.group(0)) if xm else i * 0.01)

    t_vals: List[float] = []
    rows: List[List[float]] = []
    for ln in lines[1:]:
        ln = ln.strip()
        if not ln:
            continue
        parts = ln.split(",")
        if len(parts) != ncol:
            continue
        try:
            vals = [float(p) for p in parts]
        except ValueError:
            continue
        t_vals.append(vals[0])
        rows.append(vals[2:])

    if not rows:
        raise ValueError("El CSV Proceq no tiene filas numéricas válidas.")

    r_step = max(1, len(rows) // max_rows)
    c_step = max(1, len(x_vals) // max_cols)
    t_sub = t_vals[::r_step]
    x_sub = x_vals[::c_step]
    mat = [[round(row[j], 4) for j in range(0, len(row), c_step)] for row in rows[::r_step]]
    return {
        "t_ns": [round(v, 4) for v in t_sub],
        "x_m": [round(v, 4) for v in x_sub],
        "matriz": mat,
        "filas_original": len(rows),
        "trazas_original": len(x_vals),
    }


@router.get("/gpr/scan")
def leer_scan_gpr(rel: str = Query(..., min_length=1)):
    """Lee y devuelve la matriz B-scan reducida de un CSV Proceq dentro de CATDIC_GPR_RAIZ."""
    raiz_str = (os.environ.get(ENV_GPR_RAIZ) or "").strip()
    if not raiz_str:
        raise HTTPException(status_code=404, detail="CATDIC_GPR_RAIZ no está configurada.")
    raiz = Path(raiz_str).resolve()
    objetivo = (raiz / rel).resolve()
    if not str(objetivo).startswith(str(raiz)) or not objetivo.is_file() or objetivo.suffix.lower() != ".csv":
        raise HTTPException(status_code=404, detail="Escaneo GPR no encontrado.")
    try:
        datos = _parse_proceq_csv_bytes(objetivo.read_bytes())
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc))
    return {"id": objetivo.stem, "rel": rel, **datos}


# ---------- Contexto de documento y tabla editable para Mesa de Dudas ----------

def _parse_json_seguro(texto, defecto):
    try:
        val = json.loads(texto or "")
        return val if isinstance(val, type(defecto)) else defecto
    except (TypeError, ValueError):
        return defecto


def _archivos_de_visita(visita_row: Dict[str, Any]) -> List[Dict[str, Any]]:
    raw = _parse_json_seguro(visita_row.get("archivos_json"), [])
    out = []
    for idx, item in enumerate(raw):
        if isinstance(item, dict):
            ruta = str(item.get("ruta") or "")
            nombre = str(item.get("nombre") or (Path(ruta).name if ruta else f"Archivo {idx + 1}"))
        else:
            ruta = str(item or "")
            nombre = Path(ruta).name if ruta else f"Archivo {idx + 1}"
        p = Path(ruta) if ruta else None
        existe = bool(p and p.is_file())
        out.append({
            "idx": idx,
            "nombre": nombre,
            "ruta": ruta,
            "existe": existe,
            "es_pdf": nombre.lower().endswith(".pdf"),
            "es_imagen": nombre.lower().endswith((".jpg", ".jpeg", ".png", ".webp")),
        })
    return out


@router.get("/visitas/{visita_id}/contexto")
def contexto_visita(visita_id: str):
    """Devuelve visita, archivos (para visor PDF inline), STP candidatos y tabla editable elementos_visita."""
    conn = get_connection()
    try:
        v = conn.execute("SELECT * FROM visitas WHERE id = ?", (visita_id,)).fetchone()
        if v is None:
            raise HTTPException(status_code=404, detail="Visita no encontrada.")
        vd = dict(v)
        origen = _parse_json_seguro(vd.get("origen_datos_json"), {})
        elementos = [
            dict(r) for r in conn.execute(
                """SELECT uid, visita_id, orden_en_log, etiqueta_original, id_elemento,
                          tipo_elemento, nivel, ejes, fotos_json, medidas_acero_campo_json,
                          elemento_diseno_uid
                   FROM elementos_visita WHERE visita_id = ? ORDER BY orden_en_log ASC, uid ASC""",
                (visita_id,),
            ).fetchall()
        ]
        for el in elementos:
            el["fotos_count"] = len(_parse_json_seguro(el.get("fotos_json"), []))
            el["medidas_acero"] = _parse_json_seguro(el.get("medidas_acero_campo_json"), {})
        return {
            "visita": {
                "id": vd["id"],
                "proyecto_id": vd["proyecto_id"],
                "numero": vd.get("numero"),
                "nombre_carpeta": vd.get("nombre_carpeta"),
                "fecha_visita": vd.get("fecha_visita"),
                "clase": vd.get("clase"),
                "estado": vd.get("estado"),
            },
            "archivos": _archivos_de_visita(vd),
            "stp_candidatos": origen.get("stp_candidatos") if isinstance(origen.get("stp_candidatos"), list) else [],
            "elementos": elementos,
        }
    finally:
        conn.close()


@router.get("/visitas/{visita_id}/archivo")
def abrir_archivo_visita(visita_id: str, idx: int = Query(0, ge=0)):
    """Sirve en modo solo lectura (inline) únicamente un archivo registrado en visitas.archivos_json."""
    conn = get_connection()
    try:
        v = conn.execute("SELECT archivos_json FROM visitas WHERE id = ?", (visita_id,)).fetchone()
        if v is None:
            raise HTTPException(status_code=404, detail="Visita no encontrada.")
        archivos = _archivos_de_visita(dict(v))
    finally:
        conn.close()
    if idx >= len(archivos):
        raise HTTPException(status_code=404, detail="Archivo de visita no encontrado.")
    item = archivos[idx]
    p = Path(item["ruta"])
    if not item["existe"] or not p.is_file():
        raise HTTPException(status_code=404, detail="El archivo ya no está accesible en la carpeta local/Dropbox.")
    media = "application/pdf" if item["es_pdf"] else ("image/jpeg" if p.suffix.lower() in (".jpg", ".jpeg") else "application/octet-stream")
    if p.suffix.lower() == ".png":
        media = "image/png"
    return FileResponse(p, media_type=media, filename=p.name, content_disposition_type="inline")


class ElementoVisitaUpdate(BaseModel):
    etiqueta_original: Optional[str] = None
    id_elemento: Optional[str] = None
    tipo_elemento: Optional[str] = None
    nivel: Optional[str] = None
    ejes: Optional[str] = None


@router.patch("/visitas/{visita_id}/elementos/{uid}")
def editar_elemento_visita(visita_id: str, uid: str, cuerpo: ElementoVisitaUpdate):
    """Permite editar en vivo una fila de elementos_visita desde la Mesa de Dudas (con auditoría)."""
    cambios = {k: str(v).strip() for k, v in cuerpo.model_dump(exclude_unset=True).items() if v is not None}
    if not cambios:
        raise HTTPException(status_code=400, detail="No hay campos para actualizar.")
    conn = get_connection()
    try:
        prev = conn.execute(
            "SELECT * FROM elementos_visita WHERE uid = ? AND visita_id = ?",
            (uid, visita_id),
        ).fetchone()
        if prev is None:
            raise HTTPException(status_code=404, detail="Elemento de visita no encontrado.")
        sets = ", ".join(f"{k} = ?" for k in cambios)
        conn.execute(
            f"UPDATE elementos_visita SET {sets} WHERE uid = ? AND visita_id = ?",
            (*cambios.values(), uid, visita_id),
        )
        detalle = {k: {"anterior": prev[k], "nuevo": v} for k, v in cambios.items()}
        conn.execute(
            """INSERT INTO auditoria (fecha_hora, usuario, modulo, accion, entidad_id, detalle_json)
               VALUES (?, ?, ?, ?, ?, ?)""",
            (
                datetime.now().isoformat(),
                usuario_auditoria(),
                "MESA_DUDAS",
                "EDITAR_ELEMENTO_VISITA",
                uid,
                json.dumps({"visita_id": visita_id, "cambios": detalle}, ensure_ascii=False),
            ),
        )
        conn.commit()
        nuevo = dict(conn.execute("SELECT * FROM elementos_visita WHERE uid = ?", (uid,)).fetchone())
        return {"status": "ok", "elemento": nuevo}
    finally:
        conn.close()


class ElementoDisenoUpdate(BaseModel):
    id_elemento: Optional[str] = None
    tipo_elemento: Optional[str] = None
    nivel_rango: Optional[str] = None
    ejes: Optional[str] = None
    datos_diseno: Optional[Dict[str, Any]] = None


@router.patch("/proyectos/{proyecto_id}/elementos-diseno/{uid}")
def editar_elemento_diseno(proyecto_id: str, uid: str, cuerpo: ElementoDisenoUpdate):
    """Permite editar y confirmar campos de la tabla elementos_diseno directamente junto al plano."""
    conn = get_connection()
    try:
        prev = conn.execute(
            "SELECT * FROM elementos_diseno WHERE uid = ? AND proyecto_id = ?",
            (uid, proyecto_id),
        ).fetchone()
        if prev is None:
            raise HTTPException(status_code=404, detail="Elemento de diseño no encontrado.")
        datos_act = _parse_json_seguro(prev["datos_diseno_json"], {})
        estados_act = _parse_json_seguro(prev["estado_campos_json"], {})
        cambios_col = {}
        for col in ("id_elemento", "tipo_elemento", "nivel_rango", "ejes"):
            val = getattr(cuerpo, col)
            if val is not None:
                cambios_col[col] = str(val).strip()
        if cuerpo.datos_diseno:
            for k, v in cuerpo.datos_diseno.items():
                datos_act[k] = v
                estados_act[k] = "confirmado"
            cambios_col["datos_diseno_json"] = json.dumps(datos_act, ensure_ascii=False)
            cambios_col["estado_campos_json"] = json.dumps(estados_act, ensure_ascii=False)
        if not cambios_col:
            raise HTTPException(status_code=400, detail="No hay campos para actualizar.")
        sets = ", ".join(f"{k} = ?" for k in cambios_col)
        conn.execute(
            f"UPDATE elementos_diseno SET {sets}, actualizado = CURRENT_TIMESTAMP WHERE uid = ? AND proyecto_id = ?",
            (*cambios_col.values(), uid, proyecto_id),
        )
        conn.execute(
            """INSERT INTO auditoria (fecha_hora, usuario, modulo, accion, entidad_id, detalle_json)
               VALUES (?, ?, ?, ?, ?, ?)""",
            (
                datetime.now().isoformat(),
                usuario_auditoria(),
                "PLANO_DISENO",
                "EDITAR_ELEMENTO_DISENO",
                uid,
                json.dumps({"proyecto_id": proyecto_id, "campos": sorted(cambios_col.keys())}, ensure_ascii=False),
            ),
        )
        conn.commit()
        return {"status": "ok", "uid": uid}
    finally:
        conn.close()


class ElementoDisenoManualItem(BaseModel):
    id_elemento: str = Field(..., min_length=1)
    tipo_elemento: str = "COLUMNA"
    nivel_rango: str = "pendiente de verificar"
    ejes: str = "—"
    hoja_plano_origen: str = "Manual"
    datos_diseno: Dict[str, Any] = Field(default_factory=dict)


class CargaDisenoManualPayload(BaseModel):
    origen: str = "MANUAL"  # MANUAL | EXCEL | PROMPT_JSON
    archivo_origen: str = ""
    elementos: List[ElementoDisenoManualItem] = Field(default_factory=list)
    propuesta_json: Optional[Any] = None


def _extraer_items_desde_propuesta(raw: Any) -> List[ElementoDisenoManualItem]:
    """Acepta tanto `propuesta.json` (extraer-plano@1) como un arreglo simple JSON de elementos."""
    lista = []
    if isinstance(raw, list):
        lista = raw
    elif isinstance(raw, dict):
        if isinstance(raw.get("elementos"), list):
            lista = raw["elementos"]
        elif raw.get("id_elemento") or raw.get("id"):
            lista = [raw]
    out: List[ElementoDisenoManualItem] = []
    for item in lista:
        if not isinstance(item, dict):
            continue
        id_el = str(item.get("id_elemento") or item.get("id") or item.get("etiqueta") or "").strip()
        if not id_el:
            continue
        tipo = str(item.get("tipo_elemento") or item.get("tipo") or "COLUMNA").strip().upper()
        nivel = str(item.get("nivel_rango") or item.get("nivel") or item.get("rango") or "pendiente de verificar").strip()
        ejes = str(item.get("ejes") or "—").strip() or "—"
        hoja = str(item.get("hoja_plano_origen") or item.get("hoja") or "Prompt JSON").strip()
        datos: Dict[str, Any] = {}
        # 1) Formato extraer-plano@1: campos: { clave: { valor: ..., ... } }
        if isinstance(item.get("campos"), dict):
            for k, v in item["campos"].items():
                val = v.get("valor") if isinstance(v, dict) else v
                if val is not None and str(val).strip() != "":
                    datos[str(k)] = val
        # 2) Formato datos_diseno directo
        if isinstance(item.get("datos_diseno"), dict):
            for k, v in item["datos_diseno"].items():
                if v is not None and str(v).strip() != "":
                    datos[str(k)] = v
        # 3) Claves planas comunes (b_m, h_m, espesor_m, fc, acero_longitudinal, estribos, etc.)
        reservadas = {"id_elemento", "id", "etiqueta", "tipo_elemento", "tipo", "nivel_rango", "nivel", "rango", "ejes", "hoja_plano_origen", "hoja", "campos", "datos_diseno", "dudas", "pendientes", "bbox"}
        for k, v in item.items():
            if k in reservadas or v is None or str(v).strip() == "":
                continue
            if not isinstance(v, (dict, list)):
                datos[str(k)] = v
        out.append(
            ElementoDisenoManualItem(
                id_elemento=id_el,
                tipo_elemento=tipo,
                nivel_rango=nivel,
                ejes=ejes,
                hoja_plano_origen=hoja,
                datos_diseno=datos,
            )
        )
    return out


@router.post("/proyectos/{proyecto_id}/elementos-diseno/manual")
def cargar_elementos_diseno_manual(proyecto_id: str, cuerpo: CargaDisenoManualPayload):
    """Permite llenar la tabla elementos_diseno a mano, pegando desde Excel o pegando JSON de un prompt establecido."""
    items = list(cuerpo.elementos)
    if cuerpo.propuesta_json is not None:
        items.extend(_extraer_items_desde_propuesta(cuerpo.propuesta_json))
    if not items:
        raise HTTPException(status_code=422, detail="No se detectaron elementos válidos para guardar.")
    origen_tag = (cuerpo.origen or "MANUAL").strip().upper()
    if origen_tag not in ("MANUAL", "EXCEL", "PROMPT_JSON"):
        origen_tag = "MANUAL"
    archivo_tag = (cuerpo.archivo_origen or f"{origen_tag}:carga-directa").strip()
    conn = get_connection()
    try:
        if conn.execute("SELECT 1 FROM proyectos WHERE id = ?", (proyecto_id,)).fetchone() is None:
            raise HTTPException(status_code=404, detail="Obra no encontrada.")
        plano = conn.execute(
            "SELECT id FROM planos WHERE proyecto_id = ? AND estado = 'vigente' ORDER BY revision DESC LIMIT 1",
            (proyecto_id,),
        ).fetchone()
        plano_id = plano["id"] if plano else None
        insertados = 0
        actualizados = 0
        ahora = datetime.now().isoformat()
        for it in items:
            id_el = it.id_elemento.strip()
            tipo = (it.tipo_elemento or "COLUMNA").strip().upper()
            nivel = (it.nivel_rango or "pendiente de verificar").strip()
            ejes = (it.ejes or "—").strip() or "—"
            datos_limpios = {
                str(k): v for k, v in (it.datos_diseno or {}).items()
                if v is not None and str(v).strip() != ""
            }
            estados = {k: "confirmado" for k in datos_limpios}
            fuente = {"origen": origen_tag, "hoja": it.hoja_plano_origen, "por": usuario_auditoria(), "en": ahora}
            prev = conn.execute(
                """SELECT uid, datos_diseno_json, estado_campos_json FROM elementos_diseno
                   WHERE proyecto_id = ? AND UPPER(id_elemento) = UPPER(?)
                     AND UPPER(tipo_elemento) = UPPER(?) AND UPPER(nivel_rango) = UPPER(?)
                   LIMIT 1""",
                (proyecto_id, id_el, tipo, nivel),
            ).fetchone()
            if prev is not None:
                d_prev = _parse_json_seguro(prev["datos_diseno_json"], {})
                e_prev = _parse_json_seguro(prev["estado_campos_json"], {})
                d_prev.update(datos_limpios)
                e_prev.update(estados)
                conn.execute(
                    """UPDATE elementos_diseno
                       SET ejes = ?, datos_diseno_json = ?, estado_campos_json = ?,
                           hoja_plano_origen = ?, archivo_plano_origen = ?, fuente_json = ?,
                           plano_id = COALESCE(?, plano_id), actualizado = CURRENT_TIMESTAMP
                       WHERE uid = ?""",
                    (
                        ejes,
                        json.dumps(d_prev, ensure_ascii=False),
                        json.dumps(e_prev, ensure_ascii=False),
                        it.hoja_plano_origen,
                        archivo_tag,
                        json.dumps(fuente, ensure_ascii=False),
                        plano_id,
                        prev["uid"],
                    ),
                )
                actualizados += 1
            else:
                uid = f"ed-man-{uuid.uuid4().hex[:10]}"
                conn.execute(
                    """INSERT INTO elementos_diseno
                       (uid, proyecto_id, id_elemento, tipo_elemento, nivel_rango, ejes,
                        hoja_plano_origen, archivo_plano_origen, datos_diseno_json,
                        estado_campos_json, recorte_planta_json, recorte_detalle_json,
                        fuente_json, pendientes_json, plano_id, revisar_motivo)
                       VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, '{}', '{}', ?, '[]', ?, '')""",
                    (
                        uid,
                        proyecto_id,
                        id_el,
                        tipo,
                        nivel,
                        ejes,
                        it.hoja_plano_origen,
                        archivo_tag,
                        json.dumps(datos_limpios, ensure_ascii=False),
                        json.dumps(estados, ensure_ascii=False),
                        json.dumps(fuente, ensure_ascii=False),
                        plano_id,
                    ),
                )
                insertados += 1
        conn.execute(
            """INSERT INTO auditoria (fecha_hora, usuario, modulo, accion, entidad_id, detalle_json)
               VALUES (?, ?, ?, ?, ?, ?)""",
            (
                ahora,
                usuario_auditoria(),
                "PLANO_DISENO",
                f"CARGA_{origen_tag}",
                proyecto_id,
                json.dumps({"insertados": insertados, "actualizados": actualizados, "total": len(items)}, ensure_ascii=False),
            ),
        )
        conn.commit()
        return {"status": "ok", "insertados": insertados, "actualizados": actualizados, "total": len(items)}
    finally:
        conn.close()


@router.delete("/proyectos/{proyecto_id}/elementos-diseno/{uid}")
def eliminar_elemento_diseno(proyecto_id: str, uid: str):
    """Elimina una fila de elementos_diseno (ej. carga manual errónea) dejando rastro en auditoría."""
    conn = get_connection()
    try:
        prev = conn.execute(
            "SELECT id_elemento, tipo_elemento, nivel_rango FROM elementos_diseno WHERE uid = ? AND proyecto_id = ?",
            (uid, proyecto_id),
        ).fetchone()
        if prev is None:
            raise HTTPException(status_code=404, detail="Elemento de diseño no encontrado.")
        conn.execute("DELETE FROM elementos_diseno WHERE uid = ? AND proyecto_id = ?", (uid, proyecto_id))
        conn.execute(
            """INSERT INTO auditoria (fecha_hora, usuario, modulo, accion, entidad_id, detalle_json)
               VALUES (?, ?, ?, ?, ?, ?)""",
            (
                datetime.now().isoformat(),
                usuario_auditoria(),
                "PLANO_DISENO",
                "ELIMINAR_ELEMENTO_DISENO",
                uid,
                json.dumps(dict(prev), ensure_ascii=False),
            ),
        )
        conn.commit()
        return {"status": "ok", "uid": uid}
    finally:
        conn.close()


class ClaveIAPayload(BaseModel):
    clave: str = Field(..., min_length=10)


@router.post("/ia/clave")
def guardar_clave_gemini_local(cuerpo: ClaveIAPayload):
    """Guarda GEMINI_API_KEY únicamente en el perfil local (~/.gemini/config/gemini_api_key.txt),
    nunca en el repositorio ni en carpetas sincronizadas (Regla de Oro #3)."""
    clave = cuerpo.clave.strip()
    if not clave or " " in clave:
        raise HTTPException(status_code=422, detail="Formato de clave API no válido.")
    ruta = lector_api._ruta_key_local()
    ruta.parent.mkdir(parents=True, exist_ok=True)
    ruta.write_text(clave + "\n", encoding="utf-8")
    return {"status": "ok", "estado": lector_api.estado_api()}


# =============================================================================
# Visitas en la nube desde CATDIC-CAMPO v3 (Supabase PostgreSQL + Storage)
# =============================================================================

def _cargar_config_supabase() -> Dict[str, str]:
    """Lee SUPABASE_URL y CATDIC_CAMPO_TOKEN desde variables de entorno o perfil local (~/.gemini/config/)."""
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


def _tabla_existe(conn, nombre: str) -> bool:
    try:
        conn.execute(f"SELECT 1 FROM {nombre} LIMIT 1")
        return True
    except Exception:
        try:
            conn.rollback()
        except Exception:
            pass
        return False


def _serializar_campo(val: Any) -> Any:
    if hasattr(val, "isoformat"):
        return val.isoformat()
    if isinstance(val, (dict, list, int, float, bool)) or val is None:
        return val
    return str(val)


@router.get("/proyectos/{proyecto_id}/campo-nube")
def listar_visitas_campo_nube(proyecto_id: str):
    """Lista las visitas enviadas desde CATDIC-CAMPO v3 (última versión por id_cliente) con su planta marcada."""
    conn = get_connection()
    try:
        if not _tabla_existe(conn, "campo_paquetes_v3"):
            return {"disponible": False, "paquetes": [], "total_visitas": 0}
        filas = conn.execute(
            """SELECT id, id_cliente, version_paquete, proyecto_id, obra, modo,
                      fecha_visita, nombre_visita, estado_bandeja,
                      total_elementos, total_fotos, ruta_archivo, recibido_en
               FROM campo_paquetes_v3
               WHERE proyecto_id = ?
               ORDER BY version_paquete DESC, recibido_en DESC""",
            (proyecto_id,),
        ).fetchall()
        por_cliente: Dict[str, Dict[str, Any]] = {}
        conteo_ver: Dict[str, int] = {}
        for r in filas:
            d = {k: _serializar_campo(r[k]) for k in r.keys()}
            cid = d.get("id_cliente") or d["id"]
            conteo_ver[cid] = conteo_ver.get(cid, 0) + 1
            if cid not in por_cliente:
                por_cliente[cid] = d
        paquetes = list(por_cliente.values())
        tiene_plantas = _tabla_existe(conn, "plantas")
        for p in paquetes:
            cid = p.get("id_cliente") or p["id"]
            p["versiones_total"] = conteo_ver.get(cid, 1)
            p["planta_marcada"] = ""
            p["planta_nombre"] = ""
            if tiene_plantas:
                pl = conn.execute(
                    """SELECT nombre, storage_path_marcada, storage_path_original
                       FROM plantas WHERE paquete_v3_id = ? LIMIT 1""",
                    (p["id"],),
                ).fetchone()
                if pl is not None:
                    p["planta_nombre"] = str(pl["nombre"] or "")
                    p["planta_marcada"] = str(pl["storage_path_marcada"] or pl["storage_path_original"] or "")
        paquetes.sort(key=lambda x: (x.get("fecha_visita") or "", x.get("recibido_en") or ""), reverse=True)
        return {"disponible": True, "paquetes": paquetes, "total_visitas": len(paquetes)}
    finally:
        conn.close()


@router.get("/proyectos/{proyecto_id}/campo-nube/archivo")
def leer_archivo_campo_nube(
    proyecto_id: str,
    path: str = Query(..., min_length=3),
    bucket: str = Query("campo-imagenes"),
):
    """Proxy autenticado (F2) hacia la Edge Function `leer-archivo-campo` para ver fotos y plantas privadas."""
    if bucket not in ("campo-imagenes", "gpr-escaneos", "suite-informes") or ".." in path:
        raise HTTPException(status_code=400, detail="Ruta o bucket no permitidos.")
    cfg = _cargar_config_supabase()
    if not cfg["url"] or not cfg["token"]:
        raise HTTPException(
            status_code=503,
            detail="Faltan SUPABASE_URL o CATDIC_CAMPO_TOKEN en el entorno para leer fotos privadas.",
        )
    url = f"{cfg['url']}/functions/v1/leer-archivo-campo"
    try:
        r = httpx.get(
            url,
            params={"bucket": bucket, "path": path.lstrip("/")},
            headers={"X-CATDIC-Campo-Token": cfg["token"]},
            timeout=30.0,
        )
    except httpx.HTTPError as exc:
        raise HTTPException(status_code=502, detail=f"No se pudo descargar el archivo desde Supabase: {exc}")
    if r.status_code != 200:
        raise HTTPException(status_code=r.status_code, detail="Archivo no disponible en Supabase Storage.")
    media = r.headers.get("content-type", "application/octet-stream")
    return Response(content=r.content, media_type=media, headers={"Cache-Control": "private, max-age=300"})


def _resumen_gpr_para_ui(g: Dict[str, Any]) -> Dict[str, Any]:
    """Prepara las rutas de radargrama (original / editado / ficha) sin inventar conteos de barras."""
    img_path = str(g.get("radargrama_img_path") or "").strip().lstrip("/")
    ficha_path = str(g.get("archivo_gpr_path") or "").strip().lstrip("/")
    tiene_editado = img_path.lower().endswith("/editado.png")
    ruta_editado = img_path if tiene_editado else ""
    if tiene_editado:
        ruta_original = img_path[:-len("editado.png")] + "original.png"
    else:
        ruta_original = img_path
    return {
        "id": g.get("id"),
        "scanner_num": g.get("scanner_num") or "",
        "radargrama_img_path": img_path,
        "ruta_original": ruta_original,
        "ruta_editado": ruta_editado,
        "tiene_editado": tiene_editado,
        "ruta_ficha": ficha_path,
        "cara_escaneada": g.get("cara_escaneada") or "",
        "direccion": g.get("direccion") or "",
        "profundidad_max_cm": g.get("profundidad_max_cm"),
        "notas_tecnicas": g.get("notas_tecnicas") or "",
    }


@router.get("/proyectos/{proyecto_id}/campo-nube/{uid}")
def detalle_visita_campo_nube(proyecto_id: str, uid: str):
    """Devuelve planta marcada, puntos de ruta, elementos, fotos y radargramas GPR de una visita de CATDIC-CAMPO."""
    paquete_id = uid
    conn = get_connection()
    try:
        if not _tabla_existe(conn, "campo_paquetes_v3"):
            raise HTTPException(status_code=404, detail="Tabla campo_paquetes_v3 no disponible.")
        paq = conn.execute(
            """SELECT id, id_cliente, version_paquete, proyecto_id, obra, modo,
                      fecha_visita, nombre_visita, estado_bandeja,
                      total_elementos, total_fotos, ruta_archivo, recibido_en
               FROM campo_paquetes_v3
               WHERE id = ? AND proyecto_id = ?""",
            (paquete_id, proyecto_id),
        ).fetchone()
        if paq is None:
            raise HTTPException(status_code=404, detail="Paquete de campo no encontrado.")
        paq_dict = {k: _serializar_campo(paq[k]) for k in paq.keys()}

        plantas: List[Dict[str, Any]] = []
        if _tabla_existe(conn, "plantas"):
            for r in conn.execute(
                """SELECT id, nivel, nombre, storage_path_original, storage_path_marcada,
                          mostrar_linea, ancho_px, alto_px
                   FROM plantas WHERE paquete_v3_id = ?""",
                (paquete_id,),
            ).fetchall():
                plantas.append({k: _serializar_campo(r[k]) for k in r.keys()})

        ruta_puntos: List[Dict[str, Any]] = []
        if _tabla_existe(conn, "ruta_puntos"):
            for r in conn.execute(
                """SELECT id, id_punto_cliente, orden, coord_x, coord_y, tipo, codigo, ejes, nivel
                   FROM ruta_puntos WHERE paquete_v3_id = ? ORDER BY orden ASC""",
                (paquete_id,),
            ).fetchall():
                ruta_puntos.append({k: _serializar_campo(r[k]) for k in r.keys()})

        gpr_por_elem: Dict[str, List[Dict[str, Any]]] = {}
        gpr_por_scanner: Dict[str, List[Dict[str, Any]]] = {}
        if _tabla_existe(conn, "escaneos_gpr"):
            for gr in conn.execute(
                """SELECT id, elemento_id, scanner_num, cara_escaneada, direccion,
                          archivo_gpr_path, radargrama_img_path, profundidad_max_cm, notas_tecnicas
                   FROM escaneos_gpr WHERE proyecto_id = ?""",
                (proyecto_id,),
            ).fetchall():
                gd = {k: _serializar_campo(gr[k]) for k in gr.keys()}
                sc = str(gd.get("scanner_num") or "").strip()
                if sc:
                    gpr_por_scanner.setdefault(sc, []).append(gd)
                if gd.get("elemento_id"):
                    gpr_por_elem.setdefault(str(gd["elemento_id"]), []).append(gd)

        prefijo_visita = gen_levantamiento.prefijo_ruta_gpr_visita(
            proyecto_id, paq_dict.get("nombre_visita")
        )

        elementos: List[Dict[str, Any]] = []
        fotos_por_elem: Dict[str, List[Dict[str, Any]]] = {}
        if _tabla_existe(conn, "elementos_campo"):
            rows_el = conn.execute(
                """SELECT id, orden, tipo, codigo, nivel, ejes_texto, scanner_num,
                          estado, mediciones, dimensiones_json, armado_obra_json,
                          hallazgos_visuales, descripcion
                   FROM elementos_campo
                   WHERE paquete_v3_id = ?
                   ORDER BY orden ASC""",
                (paquete_id,),
            ).fetchall()
            if rows_el and _tabla_existe(conn, "fotos_elemento"):
                for fr in conn.execute(
                    """SELECT f.id, f.elemento_id, f.numero_global, f.orden_en_elemento,
                              f.nombre_archivo, f.storage_path, f.hora_toma
                       FROM fotos_elemento f
                       JOIN elementos_campo e ON e.id = f.elemento_id
                       WHERE e.paquete_v3_id = ?
                       ORDER BY f.numero_global ASC, f.orden_en_elemento ASC""",
                    (paquete_id,),
                ).fetchall():
                    fd = {k: _serializar_campo(fr[k]) for k in fr.keys()}
                    fotos_por_elem.setdefault(str(fd["elemento_id"]), []).append(fd)
            for r in rows_el:
                ed = {k: _serializar_campo(r[k]) for k in r.keys()}
                for jk in ("dimensiones_json", "armado_obra_json", "hallazgos_visuales"):
                    if isinstance(ed.get(jk), str):
                        ed[jk] = _parse_json_seguro(ed[jk], {} if jk != "hallazgos_visuales" else [])
                ed["fotos"] = fotos_por_elem.get(str(ed["id"]), [])
                coinc = gen_levantamiento.resolver_escaneos_gpr_elemento(
                    str(ed["id"]),
                    ed.get("scanner_num"),
                    prefijo_visita,
                    gpr_por_elem,
                    gpr_por_scanner,
                )
                elegido = next((c for c in coinc if str(c.get("radargrama_img_path") or "").strip()), None) or (coinc[0] if coinc else None)
                ed["gpr"] = _resumen_gpr_para_ui(elegido) if elegido else None
                elementos.append(ed)

        return {
            "paquete": paq_dict,
            "plantas": plantas,
            "ruta_puntos": ruta_puntos,
            "elementos": elementos,
        }
    finally:
        conn.close()


@router.get("/gpr/visor-estado")
def estado_visor_gpr_externo():
    """Detecta si el Visor GPR completo de Steven (app_proceq_visor.py) está activo para embeberlo."""
    url = os.environ.get("CATDIC_VISOR_GPR_URL", "http://127.0.0.1:8765").strip().rstrip("/")
    disponible = False
    version = ""
    if url:
        try:
            r = httpx.get(f"{url}/api/version", timeout=1.5)
            if r.status_code == 200:
                disponible = True
                try:
                    j = r.json()
                    version = str(j.get("version") or j.get("app") or "Proceq Visor")
                except Exception:
                    version = "Proceq Visor"
        except Exception:
            disponible = False
    return {"disponible": disponible, "url": url, "version": version}


# =============================================================================
# Visor y Editor GPR en la Nube (Supabase Storage `gpr-escaneos` + `escaneos_gpr`)
# =============================================================================

_RUTA_BASE_GPR_RE = re.compile(r"^([a-z0-9-]+/[a-z0-9-]+/[a-z0-9-]+)/[^/]+$")
_PNG_MAGIC = b"\x89PNG\r\n\x1a\n"
_MAX_PNG_EDICION_BYTES = 10 * 1024 * 1024


def _ruta_base_gpr(radargrama_img_path: str, archivo_gpr_path: str = "") -> str:
    for p in (radargrama_img_path, archivo_gpr_path):
        limpio = str(p or "").strip().lstrip("/")
        m = _RUTA_BASE_GPR_RE.match(limpio)
        if m:
            return m.group(1)
    return ""


def _leer_npy_bytes(raw: bytes) -> tuple[tuple[int, ...], list[float]]:
    """Lector liviano en Python puro para arreglos numéricos .npy (sin requerir numpy en Render)."""
    if len(raw) < 10 or raw[:6] != b"\x93NUMPY":
        raise ValueError("Archivo .npy inválido.")
    major, _minor = raw[6], raw[7]
    if major == 1:
        hlen = struct.unpack("<H", raw[8:10])[0]
        off = 10
    else:
        hlen = struct.unpack("<I", raw[8:12])[0]
        off = 12
    hdr = ast.literal_eval(raw[off:off + hlen].decode("latin-1").strip())
    descr = str(hdr["descr"])
    shape = tuple(int(x) for x in hdr["shape"])
    fortran = bool(hdr.get("fortran_order", False))
    endian = ">" if descr.startswith(">") else "<"
    code_map = {"f4": ("f", 4), "f8": ("d", 8), "i2": ("h", 2), "i4": ("i", 4), "u2": ("H", 2), "u4": ("I", 4)}
    tipo = descr[1:] if descr[:1] in ("<", ">", "|", "=") else descr
    if tipo not in code_map:
        raise ValueError(f"Tipo de dato .npy no soportado: {descr}")
    fmt_char, itemsize = code_map[tipo]
    total = 1
    for dim in shape:
        total *= dim
    data_start = off + hlen
    vals = list(struct.unpack(f"{endian}{total}{fmt_char}", raw[data_start:data_start + total * itemsize]))
    if fortran and len(shape) == 2:
        n_rows, n_cols = shape
        trans = [0.0] * total
        for r in range(n_rows):
            for c in range(n_cols):
                trans[r * n_cols + c] = vals[c * n_rows + r]
        vals = trans
    return shape, vals


def _parse_matriz_npz_bytes(raw: bytes, max_cols: int = 240, max_rows: int = 160) -> Dict[str, Any]:
    """Lee un archivo matriz.npz (t_ns, x_m opcional, A) y devuelve la matriz reducida para visor-gpr.js."""
    with zipfile.ZipFile(io.BytesIO(raw)) as zf:
        nombres = {n.lower(): n for n in zf.namelist()}
        if "a.npy" not in nombres or "t_ns.npy" not in nombres:
            raise ValueError("El archivo matriz.npz debe contener A.npy y t_ns.npy.")
        shape_a, vals_a = _leer_npy_bytes(zf.read(nombres["a.npy"]))
        if len(shape_a) != 2 or shape_a[0] < 2 or shape_a[1] < 2:
            raise ValueError("La matriz A en matriz.npz no es bidimensional válida.")
        n_rows, n_cols = shape_a
        _, t_vals = _leer_npy_bytes(zf.read(nombres["t_ns.npy"]))
        if "x_m.npy" in nombres:
            _, x_vals = _leer_npy_bytes(zf.read(nombres["x_m.npy"]))
        else:
            x_vals = [c * 0.01 for c in range(n_cols)]

    r_step = max(1, n_rows // max_rows)
    c_step = max(1, n_cols // max_cols)
    t_sub = [round(float(t_vals[r]), 4) for r in range(0, min(n_rows, len(t_vals)), r_step)]
    x_sub = [round(float(x_vals[c]), 4) for c in range(0, min(n_cols, len(x_vals)), c_step)]
    mat = [
        [round(float(vals_a[r * n_cols + c]), 4) for c in range(0, n_cols, c_step)]
        for r in range(0, n_rows, r_step)
    ]
    return {
        "t_ns": t_sub,
        "x_m": x_sub,
        "matriz": mat,
        "filas_original": n_rows,
        "trazas_original": n_cols,
    }


def _enviar_edicion_gpr_edge(
    scan_id: str,
    proyecto_id: str,
    ruta_base: str,
    png_bytes: bytes,
    edicion_doc: Dict[str, Any],
) -> Dict[str, Any]:
    """Envía editado.png + edicion.json a la Edge Function `guardar-edicion-gpr`."""
    cfg = _cargar_config_supabase()
    if not cfg["url"] or not cfg["token"]:
        raise HTTPException(
            status_code=503,
            detail="Faltan SUPABASE_URL o CATDIC_CAMPO_TOKEN en el entorno para guardar ediciones GPR.",
        )
    url = f"{cfg['url']}/functions/v1/guardar-edicion-gpr"
    datos_json = json.dumps(
        {"id": scan_id, "proyecto_id": proyecto_id, "ruta": ruta_base, "edicion": edicion_doc},
        ensure_ascii=False,
    )
    try:
        r = httpx.post(
            url,
            headers={"X-CATDIC-Campo-Token": cfg["token"]},
            data={"datos": datos_json},
            files={"editado": ("editado.png", png_bytes, "image/png")},
            timeout=60.0,
        )
    except httpx.HTTPError as exc:
        raise HTTPException(status_code=502, detail=f"No se pudo guardar la edición en Supabase: {exc}")
    if r.status_code != 200:
        detalle = r.text[:240]
        try:
            detalle = r.json().get("detail", detalle)
        except Exception:
            pass
        raise HTTPException(status_code=r.status_code, detail=f"Error guardando edición GPR: {detalle}")
    return r.json()


class GuardarEdicionGprPayload(BaseModel):
    png_base64: str = Field(..., min_length=20)
    barras: List[Dict[str, Any]] = Field(default_factory=list)
    params: Dict[str, Any] = Field(default_factory=dict)
    resumen: Dict[str, Any] = Field(default_factory=dict)


@router.get("/proyectos/{proyecto_id}/gpr-nube")
def listar_escaneos_gpr_nube(proyecto_id: str):
    """Lista los radargramas publicados en `escaneos_gpr` de una obra, agrupados por visita y con datos del elemento."""
    conn = get_connection()
    try:
        _cargar_proyecto(conn, proyecto_id)
        if not _tabla_existe(conn, "escaneos_gpr"):
            return {"disponible": False, "escaneos": [], "visitas": []}

        # Mapa slug_visita -> nombre_visita real desde campo_paquetes_v3
        visitas_por_slug: Dict[str, str] = {}
        if _tabla_existe(conn, "campo_paquetes_v3"):
            for pr in conn.execute(
                "SELECT DISTINCT nombre_visita FROM campo_paquetes_v3 WHERE proyecto_id = ?",
                (proyecto_id,),
            ).fetchall():
                nv = str(pr["nombre_visita"] or "").strip()
                if nv:
                    visitas_por_slug[gen_levantamiento.slug_gpr(nv)] = nv

        # Última versión de elementos_campo para mostrar código/tipo/nivel/ejes en la lista
        elems_por_id: Dict[str, Dict[str, Any]] = {}
        elems_por_visita_sc: Dict[tuple[str, str], Dict[str, Any]] = {}
        if _tabla_existe(conn, "elementos_campo") and _tabla_existe(conn, "campo_paquetes_v3"):
            paq_rows = conn.execute(
                """SELECT id, id_cliente, nombre_visita FROM campo_paquetes_v3
                   WHERE proyecto_id = ? ORDER BY version_paquete DESC, recibido_en DESC""",
                (proyecto_id,),
            ).fetchall()
            ultimos_paq: Dict[str, tuple[str, str]] = {}
            for pr in paq_rows:
                cid = str(pr["id_cliente"] or pr["id"])
                if cid not in ultimos_paq:
                    ultimos_paq[cid] = (str(pr["id"]), str(pr["nombre_visita"] or ""))
            for pid_v3, nv in ultimos_paq.values():
                vslug = gen_levantamiento.slug_gpr(nv)
                for er in conn.execute(
                    """SELECT id, orden, tipo, codigo, nivel, ejes_texto, scanner_num
                       FROM elementos_campo WHERE paquete_v3_id = ?""",
                    (pid_v3,),
                ).fetchall():
                    ed = {k: _serializar_campo(er[k]) for k in er.keys()}
                    ed["visita_nombre"] = nv
                    elems_por_id[str(ed["id"])] = ed
                    sc = str(ed.get("scanner_num") or "").strip()
                    if sc and vslug:
                        elems_por_visita_sc[(vslug, sc)] = ed

        rows = conn.execute(
            """SELECT id, elemento_id, scanner_num, cara_escaneada, direccion,
                      archivo_gpr_path, radargrama_img_path, profundidad_max_cm, notas_tecnicas
               FROM escaneos_gpr WHERE proyecto_id = ?
               ORDER BY radargrama_img_path ASC, scanner_num ASC""",
            (proyecto_id,),
        ).fetchall()

        escaneos: List[Dict[str, Any]] = []
        visitas_set: Dict[str, int] = {}
        for r in rows:
            gd = {k: _serializar_campo(r[k]) for k in r.keys()}
            ui = _resumen_gpr_para_ui(gd)
            ruta_base = _ruta_base_gpr(ui["radargrama_img_path"], ui["ruta_ficha"])
            partes = ruta_base.split("/") if ruta_base else []
            vslug = partes[1] if len(partes) >= 2 else ""
            visita_nom = visitas_por_slug.get(vslug) or (vslug.replace("-", " ").title() if vslug else "Sin visita")
            sc = str(ui["scanner_num"] or "").strip()
            el_info = elems_por_id.get(str(gd.get("elemento_id") or "")) or elems_por_visita_sc.get((vslug, sc))
            if el_info and el_info.get("visita_nombre"):
                visita_nom = el_info["visita_nombre"]
            visitas_set[visita_nom] = visitas_set.get(visita_nom, 0) + 1
            escaneos.append({
                **ui,
                "ruta_base": ruta_base,
                "ruta_edicion": f"{ruta_base}/edicion.json" if ruta_base else "",
                "ruta_matriz": f"{ruta_base}/matriz.npz" if ruta_base else "",
                "visita_slug": vslug,
                "visita_nombre": visita_nom,
                "elemento": {
                    "id": el_info["id"],
                    "orden": el_info.get("orden"),
                    "tipo": el_info.get("tipo") or "",
                    "codigo": el_info.get("codigo") or "",
                    "nivel": el_info.get("nivel") or "",
                    "ejes_texto": el_info.get("ejes_texto") or "",
                } if el_info else None,
            })

        visitas_res = [{"nombre": k, "total": v} for k, v in sorted(visitas_set.items())]
        return {"disponible": True, "escaneos": escaneos, "visitas": visitas_res, "total": len(escaneos)}
    finally:
        conn.close()


@router.get("/proyectos/{proyecto_id}/gpr-nube/{uid}/matriz")
def leer_matriz_gpr_nube(proyecto_id: str, uid: str):
    """Descarga y decodifica matriz.npz (si existe en gpr-escaneos) para recalcular εr/Gain/TGC en el navegador."""
    scan_id = uid
    conn = get_connection()
    try:
        _cargar_proyecto(conn, proyecto_id)
        if not _tabla_existe(conn, "escaneos_gpr"):
            raise HTTPException(status_code=404, detail="Tabla escaneos_gpr no disponible.")
        row = conn.execute(
            """SELECT id, scanner_num, archivo_gpr_path, radargrama_img_path
               FROM escaneos_gpr WHERE id = ? AND proyecto_id = ?""",
            (scan_id, proyecto_id),
        ).fetchone()
        if row is None:
            raise HTTPException(status_code=404, detail="Escaneo GPR no encontrado en esta obra.")
        ruta_base = _ruta_base_gpr(row["radargrama_img_path"], row["archivo_gpr_path"])
        scanner_num = str(row["scanner_num"] or scan_id)
    finally:
        conn.close()

    if not ruta_base:
        return {"disponible": False, "id": scan_id, "motivo": "sin_ruta_base"}

    raw = informes_nube.descargar_de_storage(informes_nube.BUCKET_GPR, f"{ruta_base}/matriz.npz", timeout=35.0)
    if not raw:
        return {"disponible": False, "id": scan_id, "motivo": "sin_matriz_subida"}
    try:
        datos = _parse_matriz_npz_bytes(raw)
    except Exception as exc:
        raise HTTPException(status_code=422, detail=f"No se pudo leer matriz.npz: {exc}")
    return {"disponible": True, "id": scanner_num, "scan_id": scan_id, **datos}


@router.post("/proyectos/{proyecto_id}/gpr-nube/{uid}/edicion")
def guardar_edicion_gpr_nube(proyecto_id: str, uid: str, cuerpo: GuardarEdicionGprPayload):
    """Guarda editado.png + edicion.json hechos desde la pestaña Visor GPR de CATDIC Suite hacia Supabase."""
    scan_id = uid
    raw_b64 = cuerpo.png_base64.strip()
    if "," in raw_b64 and raw_b64.lower().startswith("data:image/png"):
        raw_b64 = raw_b64.split(",", 1)[1]
    try:
        png_bytes = base64.b64decode(raw_b64, validate=True)
    except Exception:
        raise HTTPException(status_code=400, detail="Imagen PNG base64 no válida.")
    if not png_bytes.startswith(_PNG_MAGIC) or len(png_bytes) > _MAX_PNG_EDICION_BYTES:
        raise HTTPException(status_code=400, detail="La imagen debe ser un PNG válido menor de 10 MB.")

    conn = get_connection()
    try:
        _cargar_proyecto(conn, proyecto_id)
        if not _tabla_existe(conn, "escaneos_gpr"):
            raise HTTPException(status_code=404, detail="Tabla escaneos_gpr no disponible.")
        row = conn.execute(
            """SELECT id, scanner_num, archivo_gpr_path, radargrama_img_path
               FROM escaneos_gpr WHERE id = ? AND proyecto_id = ?""",
            (scan_id, proyecto_id),
        ).fetchone()
        if row is None:
            raise HTTPException(status_code=404, detail="Escaneo GPR no encontrado en esta obra.")
        ruta_base = _ruta_base_gpr(row["radargrama_img_path"], row["archivo_gpr_path"])
        scanner_num = str(row["scanner_num"] or "")
        if not ruta_base:
            raise HTTPException(status_code=422, detail="El escaneo no tiene una carpeta de Storage válida.")
    finally:
        conn.close()

    edicion_doc = {
        "autor": usuario_auditoria() or "Ingeniero",
        "guardado": datetime.now().isoformat(timespec="seconds"),
        "scanner_num": scanner_num,
        "params": cuerpo.params or {},
        "barras": cuerpo.barras or [],
        "resumen": cuerpo.resumen or {},
        "origen": "catdic-suite-web",
    }
    res_edge = _enviar_edicion_gpr_edge(scan_id, proyecto_id, ruta_base, png_bytes, edicion_doc)
    editado_path = str(res_edge.get("radargrama_img_path") or f"{ruta_base}/editado.png")
    edicion_path = str(res_edge.get("edicion_path") or f"{ruta_base}/edicion.json")

    conn = get_connection()
    try:
        conn.execute(
            "UPDATE escaneos_gpr SET radargrama_img_path = ? WHERE id = ? AND proyecto_id = ?",
            (editado_path, scan_id, proyecto_id),
        )
        conn.execute(
            """INSERT INTO auditoria (fecha_hora, usuario, modulo, accion, entidad_id, detalle_json)
               VALUES (?, ?, ?, ?, ?, ?)""",
            (
                datetime.now().isoformat(),
                usuario_auditoria(),
                "VISOR_GPR_NUBE",
                "GUARDAR_EDICION_GPR",
                scan_id,
                json.dumps(
                    {
                        "proyecto_id": proyecto_id,
                        "scanner_num": scanner_num,
                        "ruta_editado": editado_path,
                        "barras": len(cuerpo.barras or []),
                    },
                    ensure_ascii=False,
                ),
            ),
        )
        conn.commit()
    finally:
        conn.close()

    return {
        "ok": True,
        "scan_id": scan_id,
        "ruta_editado": editado_path,
        "ruta_edicion": edicion_path,
        "bytes": len(png_bytes),
    }


# =============================================================================
# Generación y descarga de informes PDF en la nube (STP-MIVED y Levantamiento)
# =============================================================================

class GenerarLevantamientoPayload(BaseModel):
    paquete_ids: Optional[List[str]] = None
    titulo: Optional[str] = None


class GenerarStpPayload(BaseModel):
    paquete_v3_id: Optional[str] = None
    visita_id: Optional[str] = None


@router.get("/proyectos/{proyecto_id}/informes-nube/{uid}/pdf")
def descargar_informe_nube_pdf(proyecto_id: str, uid: str):
    """Abre inline (o descarga) un informe PDF registrado en `informes_nube` (disco local o Supabase Storage)."""
    conn = get_connection()
    try:
        reg = informes_nube.obtener_informe_nube(conn, uid, proyecto_id=proyecto_id)
    finally:
        conn.close()
    if reg is None:
        raise HTTPException(status_code=404, detail="Informe no encontrado en esta obra.")
    pdf_bytes = informes_nube.leer_bytes_informe_nube(reg)
    if not pdf_bytes:
        raise HTTPException(status_code=404, detail="El archivo PDF no está disponible en Storage ni en disco.")
    sp = str(reg.get("storage_path_docx") or reg.get("storage_path_pdf") or "").replace("\\", "/")
    nombre = sp.split("/")[-1] if sp else f"{reg.get('codigo_informe') or 'informe'}.pdf"
    if not nombre.lower().endswith(".pdf"):
        nombre = f"{nombre}.pdf"
    nombre_seg = re.sub(r'["\r\n]+', "", nombre)
    return Response(
        content=pdf_bytes,
        media_type="application/pdf",
        headers={
            "Content-Disposition": f'inline; filename="{nombre_seg}"',
            "Cache-Control": "private, max-age=120",
        },
    )


@router.post("/proyectos/{proyecto_id}/informes/levantamiento", status_code=201)
def generar_informe_levantamiento(proyecto_id: str, cuerpo: GenerarLevantamientoPayload):
    """Genera el Informe PDF de Levantamiento Estructural (HV) desde los datos reales en BD/Supabase."""
    try:
        res = gen_levantamiento.generar_informe_levantamiento_pdf(
            proyecto_id=proyecto_id,
            paquete_ids=cuerpo.paquete_ids,
            titulo=cuerpo.titulo,
            usuario=usuario_auditoria(),
            subir_nube=True,
        )
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc))
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Error generando informe de levantamiento: {exc}")
    return {"status": "ok", **res}


@router.post("/proyectos/{proyecto_id}/informes/stp", status_code=201)
def generar_informe_stp(proyecto_id: str, cuerpo: GenerarStpPayload):
    """Genera el Informe PDF de Supervisión STP-MIVED desde una visita de Campo Nube o Visita BD."""
    try:
        res = gen_stp_campo.generar_informe_stp_campo_pdf(
            proyecto_id=proyecto_id,
            paquete_v3_id=cuerpo.paquete_v3_id,
            visita_id=cuerpo.visita_id,
            usuario=usuario_auditoria(),
            subir_nube=True,
        )
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc))
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Error generando informe STP-MIVED: {exc}")
    return {"status": "ok", **res}


@router.post("/proyectos/{proyecto_id}/campo-nube/{uid}/ingestar-stp", status_code=201)
def ingestar_campo_nube_a_stp(proyecto_id: str, uid: str):
    """Descarga las fotos de un paquete de `CATDIC Campo (Nube)` y lo ingesta en `visitas` + `elementos_visita`
    mediante `paquete_visita.ingestar_paquete_v3_supervision` para usar el motor oficial STP-MIVED + Mesa de Dudas."""
    conn = get_connection()
    try:
        _cargar_proyecto(conn, proyecto_id)
        if not _tabla_existe(conn, "campo_paquetes_v3"):
            raise HTTPException(status_code=404, detail="Tabla campo_paquetes_v3 no disponible.")
        paq = conn.execute(
            """SELECT id, id_cliente, version_paquete, proyecto_id, obra, modo,
                      fecha_visita, nombre_visita
               FROM campo_paquetes_v3 WHERE id = ? AND proyecto_id = ?""",
            (uid, proyecto_id),
        ).fetchone()
        if paq is None:
            raise HTTPException(status_code=404, detail="Paquete de campo no encontrado en esta obra.")
        paq_d = {k: _serializar_campo(paq[k]) for k in paq.keys()}
        el_rows = conn.execute(
            """SELECT id, orden, tipo, codigo, nivel, ejes_texto, ejes_json, scanner_num,
                      estado, mediciones, dimensiones_json, armado_obra_json, hallazgos_visuales, descripcion
               FROM elementos_campo WHERE paquete_v3_id = ? ORDER BY orden ASC""",
            (uid,),
        ).fetchall() if _tabla_existe(conn, "elementos_campo") else []
        fotos_por_el: Dict[str, List[Dict[str, Any]]] = {}
        if el_rows and _tabla_existe(conn, "fotos_elemento"):
            for fr in conn.execute(
                """SELECT f.elemento_id, f.numero_global, f.orden_en_elemento, f.storage_path, f.hora_toma
                   FROM fotos_elemento f
                   JOIN elementos_campo e ON e.id = f.elemento_id
                   WHERE e.paquete_v3_id = ?
                   ORDER BY f.numero_global ASC, f.orden_en_elemento ASC""",
                (uid,),
            ).fetchall():
                fotos_por_el.setdefault(str(fr["elemento_id"]), []).append({k: _serializar_campo(fr[k]) for k in fr.keys()})
    finally:
        conn.close()

    if not el_rows:
        raise HTTPException(status_code=422, detail="El paquete no tiene elementos registrados para ingestar.")

    rutas_storage = [
        str(f.get("storage_path") or "").strip()
        for lista in fotos_por_el.values()
        for f in lista
        if f.get("storage_path")
    ]
    imgs_b = gen_stp_campo.descargar_imagenes_storage(
        rutas_storage, bucket=informes_nube.BUCKET_CAMPO, max_lado=1200, calidad=78
    )

    elementos_json = []
    num_auto = 1
    for er in el_rows:
        ed = {k: _serializar_campo(er[k]) for k in er.keys()}
        ejes_j = _parse_json_seguro(ed.get("ejes_json"), {}) if isinstance(ed.get("ejes_json"), str) else (ed.get("ejes_json") or {})
        armado_j = _parse_json_seguro(ed.get("armado_obra_json"), {}) if isinstance(ed.get("armado_obra_json"), str) else (ed.get("armado_obra_json") or {})
        dims_j = _parse_json_seguro(ed.get("dimensiones_json"), {}) if isinstance(ed.get("dimensiones_json"), str) else (ed.get("dimensiones_json") or {})
        fotos_el = []
        for f in fotos_por_el.get(str(ed["id"]), []):
            sp = str(f.get("storage_path") or "").strip()
            prep = imgs_b.get(sp)
            if prep is None:
                continue
            b64 = base64.b64encode(prep[0]).decode("ascii")
            fotos_el.append({
                "numero": num_auto,
                "hora": str(f.get("hora_toma") or ""),
                "base64": b64,
            })
            num_auto += 1
        if not fotos_el:
            continue
        elementos_json.append({
            "orden": int(ed.get("orden") or len(elementos_json) + 1),
            "tipo": str(ed.get("tipo") or ""),
            "id": str(ed.get("codigo") or ""),
            "nivel": str(ed.get("nivel") or ""),
            "ejes": ejes_j if isinstance(ejes_j, dict) else {},
            "ejes_texto": str(ed.get("ejes_texto") or ""),
            "estado": str(ed.get("estado") or "Observación"),
            "mediciones": str(ed.get("mediciones") or ""),
            "dimensiones": dims_j if isinstance(dims_j, dict) else {},
            "obra": armado_j if isinstance(armado_j, dict) else {},
            "descripcion": str(ed.get("descripcion") or ""),
            "fotos": fotos_el,
        })

    if not elementos_json:
        raise HTTPException(status_code=422, detail="No se pudieron descargar fotografías del paquete desde Supabase Storage.")

    paquete_reconstruido = {
        "formato": paquete_visita.FORMATO,
        "version": 3,
        "proyecto_suite_id": proyecto_id,
        "obra": str(paq_d.get("obra") or proyecto_id),
        "visita": {
            "id_cliente": str(paq_d.get("id_cliente") or uid),
            "modo": "supervision",
            "nombre": str(paq_d.get("nombre_visita") or f"Visita {uid}"),
            "fecha": str(paq_d.get("fecha_visita") or date.today().isoformat())[:10],
            "clase": "Parcial",
        },
        "elementos": elementos_json,
    }

    carpeta = Path(config.obtener_datos_raiz()) / proyecto_id / "campo_paquetes"
    carpeta.mkdir(parents=True, exist_ok=True)
    destino = _ruta_sin_sobrescribir(carpeta, f"nube_{uid}.catdic-visita.json")
    destino.write_text(json.dumps(paquete_reconstruido, ensure_ascii=False), encoding="utf-8")

    try:
        resultado = paquete_visita.ingestar_paquete_v3_supervision(
            proyecto_id=proyecto_id,
            ruta_paquete=destino,
            usuario=usuario_auditoria(),
            respaldar=True,
        )
    except Exception as exc:
        raise HTTPException(status_code=422, detail=f"No se pudo ingestar la visita a STP: {exc}")

    return {"status": "ok", "paquete_id": uid, "resultado": resultado}


