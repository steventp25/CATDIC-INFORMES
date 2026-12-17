# BACKEND/generators/levantamiento.py
# Generador de Informe de Levantamiento Estructural (HV-LEVEST / HV-LEVEVAL) en PDF con PyMuPDF.
# Lee los datos reales desde PostgreSQL/SQLite (proyectos, campo_paquetes_v3, plantas, ruta_puntos,
# elementos_campo, fotos_elemento, escaneos_gpr, suite_obra_estado) y descarga fotos/plantas desde
# Supabase Storage (`campo-imagenes` / `gpr-escaneos`).
# Cumple Regla de Oro #1: cero datos inventados ("pendiente de verificar"), firmas siempre en blanco,
# fechas DD/MM/AAAA, fotos comprimidas <=1000 px JPG 72 y versionado sin sobrescribir en `informes_nube`.
from __future__ import annotations

import json
import math
import re
import unicodedata
from collections import Counter
from typing import Any, Callable, Dict, List, Optional, Tuple

import pymupdf

import informes_nube
from database import get_connection, usuario_auditoria
from generators.pdf_base import (
    PAGE_H,
    PAGE_W,
    PENDIENTE,
    cargar_logo_bytes,
    descargar_imagenes_storage,
    dibujar_bloque_firmas,
    enumerar_paginas,
    escribir_texto_ajustado,
    fecha_hoy_ddmmaaaa,
    fmt_fecha_ddmmaaaa,
    insertar_imagen_ajustada,
    limpiar_opcional,
    limpiar_texto,
    wrap_lineas,
)

# Paleta institucional HV / CATDIC para Levantamiento (nunca mezclada con STP-MIVED)
VERDE_OSCURO = (0.0, 0.20, 0.0)       # #003300 marco HV
VERDE_BARRA = (0.0, 0.69, 0.31)       # #00B050 barra acento HV
VERDE_SUAVE = (0.93, 0.97, 0.94)
GRIS_TEXTO = (0.14, 0.16, 0.19)
GRIS_SUAVE = (0.40, 0.44, 0.48)
GRIS_BORDE = (0.78, 0.82, 0.80)
GRIS_FONDO = (0.96, 0.97, 0.97)
AMBAR_FONDO = (1.0, 0.97, 0.88)
AMBAR_TEXTO = (0.58, 0.36, 0.02)
BLANCO = (1.0, 1.0, 1.0)

MODOS_LEVANTAMIENTO = ("levantamiento", "visual_dimensional")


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


def _json_seguro(val: Any, defecto: Any) -> Any:
    if isinstance(val, type(defecto)):
        return val
    if isinstance(val, str):
        try:
            out = json.loads(val)
            if isinstance(out, type(defecto)):
                return out
        except ValueError:
            pass
    return defecto


def slug_gpr(texto: Any) -> str:
    """Slug idéntico a gpr/subir_nube.py: minúsculas, sin tildes, separado por guiones."""
    norm = "".join(
        c for c in unicodedata.normalize("NFKD", str(texto or ""))
        if not unicodedata.combining(c)
    ).lower()
    return re.sub(r"[^a-z0-9]+", "-", norm).strip("-")


def prefijo_ruta_gpr_visita(proyecto_id: str, nombre_visita: Optional[str]) -> str:
    """Devuelve '<obra>/<visita>/' en formato slug de gpr-escaneos, o '' si falta alguno."""
    s_proy = slug_gpr(proyecto_id)
    s_vis = slug_gpr(nombre_visita)
    if not s_proy or not s_vis:
        return ""
    return f"{s_proy}/{s_vis}/"


def resolver_escaneos_gpr_elemento(
    elemento_id: str,
    scanner_num: Optional[str],
    prefijo_visita: str,
    gpr_por_elem: Dict[str, List[Dict[str, Any]]],
    gpr_por_scanner: Dict[str, List[Dict[str, Any]]],
) -> List[Dict[str, Any]]:
    """
    Vincula `escaneos_gpr` a un elemento sin cruzar edificios con el mismo número de escáner:
      1. Primero por `elemento_id` exacto.
      2. Si falta (p. ej. tras reenvío de Campo que genera una nueva versión de `elementos_campo`),
         solo acepta filas con igual `scanner_num` cuya `radargrama_img_path` comience por
         la carpeta de ESA visita (`<obra>/<visita>/`).
    """
    por_id = gpr_por_elem.get(str(elemento_id))
    if por_id:
        return list(por_id)
    sc = str(scanner_num or "").strip()
    if not sc or not prefijo_visita:
        return []
    pref_low = prefijo_visita.lower()
    return [
        g for g in gpr_por_scanner.get(sc, [])
        if str(g.get("radargrama_img_path") or "").strip().lstrip("/").lower().startswith(pref_low)
    ]


def _dibujar_marco_hv(page: pymupdf.Page, logo_bytes: Optional[bytes], proyecto_nombre: str, subtitulo: str = "LEVANTAMIENTO ESTRUCTURAL") -> None:
    """Marco verde institucional HV (offset 22 pt) + encabezado compacto con logo."""
    m = 22.0
    page.draw_rect(pymupdf.Rect(m, m, PAGE_W - m, PAGE_H - m), color=VERDE_OSCURO, width=1.2)
    page.draw_rect(pymupdf.Rect(m, PAGE_H - m - 6, PAGE_W - m, PAGE_H - m), fill=VERDE_BARRA, color=None)
    # Encabezado superior
    header_rect = pymupdf.Rect(32, 30, PAGE_W - 32, 62)
    page.draw_rect(header_rect, fill=VERDE_SUAVE, color=VERDE_OSCURO, width=0.6)
    if logo_bytes:
        page.insert_image(pymupdf.Rect(38, 33, 98, 59), stream=logo_bytes, keep_proportion=True)
        x_txt = 106
    else:
        x_txt = 40
    escribir_texto_ajustado(
        page,
        pymupdf.Rect(x_txt, 34, PAGE_W - 180, 48),
        limpiar_texto(proyecto_nombre),
        fontsize=9.5,
        bold=True,
        color=VERDE_OSCURO,
    )
    escribir_texto_ajustado(
        page,
        pymupdf.Rect(x_txt, 47, PAGE_W - 180, 60),
        subtitulo,
        fontsize=7.5,
        color=GRIS_SUAVE,
    )
    escribir_texto_ajustado(
        page,
        pymupdf.Rect(PAGE_W - 178, 39, PAGE_W - 38, 55),
        f"Emisión: {fecha_hoy_ddmmaaaa()}",
        fontsize=7.5,
        bold=True,
        color=VERDE_OSCURO,
        align=pymupdf.TEXT_ALIGN_RIGHT,
    )


def _cargar_datos_levantamiento(
    proyecto_id: str,
    paquete_ids: Optional[List[str]] = None,
    incluir_supervision: bool = False,
) -> Dict[str, Any]:
    """Recopila toda la información real de BD para el informe de levantamiento."""
    conn = get_connection()
    try:
        proy_row = conn.execute("SELECT * FROM proyectos WHERE id = ?", (proyecto_id,)).fetchone()
        if proy_row is None:
            raise LookupError(f"Proyecto '{proyecto_id}' no encontrado.")
        proyecto = {k: proy_row[k] for k in proy_row.keys()}

        estado_obra: Dict[str, Any] = {}
        if _tabla_existe(conn, "suite_obra_estado"):
            st_row = conn.execute(
                "SELECT estado_json FROM suite_obra_estado WHERE proyecto_id = ?",
                (proyecto_id,),
            ).fetchone()
            if st_row and st_row["estado_json"]:
                estado_obra = _json_seguro(st_row["estado_json"], {})

        if not _tabla_existe(conn, "campo_paquetes_v3"):
            raise ValueError("No hay paquetes de CATDIC Campo registrados para esta obra.")

        filas_paq = conn.execute(
            """SELECT id, id_cliente, version_paquete, proyecto_id, obra, modo,
                      fecha_visita, nombre_visita, estado_bandeja,
                      total_elementos, total_fotos, recibido_en
               FROM campo_paquetes_v3
               WHERE proyecto_id = ?
               ORDER BY version_paquete DESC, recibido_en DESC""",
            (proyecto_id,),
        ).fetchall()

        # Quedarse con la última versión por id_cliente (o los paquete_ids explícitos)
        sel_ids = {str(x).strip() for x in (paquete_ids or []) if str(x).strip()}
        por_cliente: Dict[str, Dict[str, Any]] = {}
        paquetes_filtrados: List[Dict[str, Any]] = []
        for r in filas_paq:
            d = {k: (r[k].isoformat() if hasattr(r[k], "isoformat") else r[k]) for k in r.keys()}
            if sel_ids:
                if d["id"] in sel_ids:
                    paquetes_filtrados.append(d)
                continue
            cid = str(d.get("id_cliente") or d["id"])
            if cid not in por_cliente:
                por_cliente[cid] = d

        if not sel_ids:
            for p in por_cliente.values():
                modo = str(p.get("modo") or "").strip().lower()
                if incluir_supervision or modo in MODOS_LEVANTAMIENTO:
                    paquetes_filtrados.append(p)

        paquetes_filtrados.sort(key=lambda x: (str(x.get("fecha_visita") or ""), str(x.get("nombre_visita") or "")))
        if not paquetes_filtrados:
            raise ValueError(
                "Esta obra no tiene visitas de levantamiento o visual/dimensional cargadas en CATDIC Campo (Nube)."
            )

        tiene_plantas = _tabla_existe(conn, "plantas")
        tiene_ruta = _tabla_existe(conn, "ruta_puntos")
        tiene_elementos = _tabla_existe(conn, "elementos_campo")
        tiene_fotos = _tabla_existe(conn, "fotos_elemento")
        tiene_gpr = _tabla_existe(conn, "escaneos_gpr")

        gpr_por_scanner: Dict[str, List[Dict[str, Any]]] = {}
        gpr_por_elem: Dict[str, List[Dict[str, Any]]] = {}
        if tiene_gpr:
            for gr in conn.execute(
                """SELECT id, elemento_id, scanner_num, cara_escaneada, direccion,
                          archivo_gpr_path, radargrama_img_path, cantidad_varillas, espaciamiento_cm,
                          recubrimiento_cm, diametro_est_mm, profundidad_max_cm, notas_tecnicas
                   FROM escaneos_gpr WHERE proyecto_id = ?""",
                (proyecto_id,),
            ).fetchall():
                gd = {k: (str(gr[k]) if k in ("id", "elemento_id") and gr[k] is not None else gr[k]) for k in gr.keys()}
                sc = str(gd.get("scanner_num") or "").strip()
                if sc:
                    gpr_por_scanner.setdefault(sc, []).append(gd)
                if gd.get("elemento_id"):
                    gpr_por_elem.setdefault(str(gd["elemento_id"]), []).append(gd)

        visitas_det: List[Dict[str, Any]] = []
        for paq in paquetes_filtrados:
            pid_v3 = paq["id"]
            plantas = []
            if tiene_plantas:
                for pr in conn.execute(
                    """SELECT id, nivel, nombre, storage_path_original, storage_path_marcada, ancho_px, alto_px
                       FROM plantas WHERE paquete_v3_id = ?""",
                    (pid_v3,),
                ).fetchall():
                    plantas.append({k: (str(pr[k]) if k == "id" else pr[k]) for k in pr.keys()})

            ruta_puntos = []
            if tiene_ruta:
                for rr in conn.execute(
                    """SELECT orden, tipo, codigo, ejes, nivel
                       FROM ruta_puntos WHERE paquete_v3_id = ? ORDER BY orden ASC""",
                    (pid_v3,),
                ).fetchall():
                    ruta_puntos.append({k: rr[k] for k in rr.keys()})

            prefijo_visita = prefijo_ruta_gpr_visita(proyecto_id, paq.get("nombre_visita"))
            elementos = []
            fotos_por_el: Dict[str, List[Dict[str, Any]]] = {}
            if tiene_elementos:
                el_rows = conn.execute(
                    """SELECT id, orden, tipo, codigo, nivel, ejes_texto, scanner_num,
                              estado, mediciones, dimensiones_json, hallazgos_visuales, descripcion
                       FROM elementos_campo WHERE paquete_v3_id = ? ORDER BY orden ASC""",
                    (pid_v3,),
                ).fetchall()
                if el_rows and tiene_fotos:
                    for fr in conn.execute(
                        """SELECT f.elemento_id, f.numero_global, f.orden_en_elemento,
                                  f.nombre_archivo, f.storage_path, f.hora_toma
                           FROM fotos_elemento f
                           JOIN elementos_campo e ON e.id = f.elemento_id
                           WHERE e.paquete_v3_id = ?
                           ORDER BY f.numero_global ASC, f.orden_en_elemento ASC""",
                        (pid_v3,),
                    ).fetchall():
                        eid = str(fr["elemento_id"])
                        fotos_por_el.setdefault(eid, []).append({k: fr[k] for k in fr.keys()})
                for er in el_rows:
                    ed = {k: (str(er[k]) if k == "id" else er[k]) for k in er.keys()}
                    ed["dimensiones_json"] = _json_seguro(ed.get("dimensiones_json"), {})
                    ed["hallazgos_visuales"] = _json_seguro(ed.get("hallazgos_visuales"), [])
                    ed["fotos"] = fotos_por_el.get(ed["id"], [])
                    ed["gpr"] = resolver_escaneos_gpr_elemento(
                        ed["id"],
                        ed.get("scanner_num"),
                        prefijo_visita,
                        gpr_por_elem,
                        gpr_por_scanner,
                    )
                    elementos.append(ed)

            visitas_det.append({
                "paquete": paq,
                "plantas": plantas,
                "ruta_puntos": ruta_puntos,
                "elementos": elementos,
            })

        return {
            "proyecto": proyecto,
            "estado_obra": estado_obra,
            "visitas": visitas_det,
        }
    finally:
        conn.close()


def _formatear_dimensiones(el: Dict[str, Any]) -> str:
    partes: List[str] = []
    med = limpiar_opcional(el.get("mediciones"))
    if med:
        partes.append(med)
    dims = el.get("dimensiones_json") if isinstance(el.get("dimensiones_json"), dict) else {}
    if dims and not med:
        for k, v in dims.items():
            if v is not None and str(v).strip() != "":
                etiqueta = str(k).replace("_", " ").capitalize()
                partes.append(f"{etiqueta}: {v}")
    return " | ".join(partes) if partes else PENDIENTE


def _formatear_hallazgos(el: Dict[str, Any]) -> str:
    hall = el.get("hallazgos_visuales") if isinstance(el.get("hallazgos_visuales"), list) else []
    limpios = [limpiar_opcional(x) for x in hall if limpiar_opcional(x)]
    return ", ".join(limpios) if limpios else "Sin hallazgos registrados"


def _etiqueta_modo(modo: str) -> str:
    m = str(modo or "").strip().lower()
    if m == "levantamiento":
        return "Levantamiento / GPR"
    if m == "visual_dimensional":
        return "Visual y Dimensional"
    if m == "supervision":
        return "Supervisión"
    return limpiar_texto(modo)


def _ruta_radargrama_elemento(el: Dict[str, Any]) -> Tuple[str, bool]:
    """Devuelve (radargrama_img_path, es_editado) prefiriendo editado.png y usando original.png si no hay."""
    gpr_list = el.get("gpr") or []
    primera_ruta = ""
    for g in gpr_list:
        ruta = str(g.get("radargrama_img_path") or "").strip().lstrip("/")
        if not ruta:
            continue
        if ruta.lower().endswith("/editado.png"):
            return ruta, True
        if not primera_ruta:
            primera_ruta = ruta
    return primera_ruta, False


def _gpr_tiene_resultados_humanos(g: Dict[str, Any]) -> bool:
    """True solo si existen resultados técnicos/numéricos cargados en BD (no solo la fila o imagen)."""
    if any(
        g.get(k) is not None
        for k in ("cantidad_varillas", "espaciamiento_cm", "recubrimiento_cm", "diametro_est_mm")
    ):
        return True
    return bool(limpiar_opcional(g.get("notas_tecnicas")))


def _evaluar_pendientes_levantamiento(
    proyecto: Dict[str, Any],
    visitas: List[Dict[str, Any]],
    total_scanners: int,
    total_gpr_radargrama: int,
    total_gpr_resultados: int,
) -> List[str]:
    """Lista real de datos faltantes para decidir estado Preliminar vs Generado y avisos del PDF."""
    pendientes: List[str] = []
    for campo, eti in (
        ("cliente", "Cliente"),
        ("direccion_obra", "Dirección"),
        ("no_licencia", "No. Licencia"),
        ("residente_obra", "Ingeniero Residente"),
    ):
        if not limpiar_opcional(proyecto.get(campo)):
            pendientes.append(f"Dato de cabecera '{eti}': {PENDIENTE}.")

    if total_scanners > total_gpr_radargrama:
        pendientes.append(
            f"Radargramas GPR: {total_scanners - total_gpr_radargrama} de {total_scanners} escaneo(s) sin imagen de radargrama disponible ({PENDIENTE})."
        )
    if total_scanners > total_gpr_resultados:
        pendientes.append(
            f"Resultados GPR en ficha técnica: {total_scanners - total_gpr_resultados} de {total_scanners} escaneo(s) sin resultados numéricos registrados en BD ({PENDIENTE})."
        )

    sin_nivel = 0
    sin_ejes = 0
    sin_dim = 0
    for v in visitas:
        for el in v["elementos"]:
            if not limpiar_opcional(el.get("nivel")):
                sin_nivel += 1
            if not limpiar_opcional(el.get("ejes_texto")):
                sin_ejes += 1
            if _formatear_dimensiones(el) == PENDIENTE:
                sin_dim += 1
    partes_el = []
    if sin_nivel:
        partes_el.append(f"{sin_nivel} sin nivel")
    if sin_ejes:
        partes_el.append(f"{sin_ejes} sin ejes")
    if sin_dim:
        partes_el.append(f"{sin_dim} sin dimensiones")
    if partes_el:
        pendientes.append(f"Datos de elementos ({PENDIENTE}): {', '.join(partes_el)}.")
    return pendientes


def _resumen_gpr_portada(total_scanners: int, total_gpr_radargrama: int, total_gpr_resultados: int) -> str:
    if total_scanners <= 0:
        return "0 escaneos GPR referenciados en campo"
    partes = [f"{total_scanners} en campo", f"{total_gpr_radargrama} con radargrama disponible"]
    if total_gpr_resultados > 0:
        partes.append(f"{total_gpr_resultados} con resultados registrados")
    return " · ".join(partes)


def _renderizar_portada(
    doc: pymupdf.Document,
    proyecto: Dict[str, Any],
    visitas: List[Dict[str, Any]],
    logo_bytes: Optional[bytes],
    img_portada: Optional[Tuple[bytes, int, int]],
    total_el: int,
    total_fotos: int,
    total_scanners: int,
    total_gpr_radargrama: int,
    total_gpr_resultados: int,
    es_preliminar: bool,
    titulo_doc: str,
) -> None:
    page = doc.new_page(width=PAGE_W, height=PAGE_H)
    m = 22.0
    page.draw_rect(pymupdf.Rect(m, m, PAGE_W - m, PAGE_H - m), color=VERDE_OSCURO, width=1.6)
    page.draw_rect(pymupdf.Rect(m, m, PAGE_W - m, m + 12), fill=VERDE_OSCURO, color=None)
    page.draw_rect(pymupdf.Rect(m, PAGE_H - m - 10, PAGE_W - m, PAGE_H - m), fill=VERDE_BARRA, color=None)

    # Logo corporativo centrado arriba
    y = 54.0
    if logo_bytes:
        page.insert_image(pymupdf.Rect(216, y, 396, y + 64), stream=logo_bytes, keep_proportion=True)
        y += 74.0
    else:
        escribir_texto_ajustado(
            page, pymupdf.Rect(48, y, PAGE_W - 48, y + 24),
            "CATDIC · INGENIERÍA ESTRUCTURAL", fontsize=14, bold=True, color=VERDE_OSCURO, align=pymupdf.TEXT_ALIGN_CENTER
        )
        y += 32.0

    # Cinta de categoría
    badge = pymupdf.Rect(96, y, PAGE_W - 96, y + 24)
    page.draw_rect(badge, fill=VERDE_SUAVE, color=VERDE_BARRA, width=0.9)
    escribir_texto_ajustado(
        page, pymupdf.Rect(102, y + 6, PAGE_W - 102, y + 22),
        limpiar_texto(titulo_doc).upper(),
        fontsize=10.5, bold=True, color=VERDE_OSCURO, align=pymupdf.TEXT_ALIGN_CENTER,
    )
    y += 38.0

    # Título de obra
    escribir_texto_ajustado(
        page, pymupdf.Rect(48, y, PAGE_W - 48, y + 54),
        limpiar_texto(proyecto.get("nombre")),
        fontsize=20.0, bold=True, color=VERDE_OSCURO, align=pymupdf.TEXT_ALIGN_CENTER,
    )
    y += 56.0

    ubic_partes = [limpiar_opcional(proyecto.get(k)) for k in ("direccion_obra", "sector", "provincia")]
    ubic_txt = ", ".join(p for p in ubic_partes if p) or PENDIENTE
    escribir_texto_ajustado(
        page, pymupdf.Rect(56, y, PAGE_W - 56, y + 26),
        f"Ubicación: {ubic_txt}",
        fontsize=10.0, color=GRIS_SUAVE, align=pymupdf.TEXT_ALIGN_CENTER,
    )
    y += 30.0

    # Imagen representativa (planta marcada o foto principal)
    hero_rect = pymupdf.Rect(70, y, PAGE_W - 70, y + 225)
    if img_portada is not None:
        insertar_imagen_ajustada(page, hero_rect, img_portada[0], img_portada[1], img_portada[2], borde_color=VERDE_OSCURO, fondo=GRIS_FONDO)
    else:
        page.draw_rect(hero_rect, fill=GRIS_FONDO, color=GRIS_BORDE, width=0.8)
        escribir_texto_ajustado(
            page, pymupdf.Rect(90, y + 100, PAGE_W - 90, y + 130),
            "Sin imagen de portada o planta cargada en la visita.",
            fontsize=9.5, color=GRIS_SUAVE, align=pymupdf.TEXT_ALIGN_CENTER,
        )
    y += 242.0

    # Tarjeta resumen de metadatos reales
    card = pymupdf.Rect(52, y, PAGE_W - 52, y + 138)
    page.draw_rect(card, fill=GRIS_FONDO, color=VERDE_OSCURO, width=0.8)
    filas_meta = [
        ("Cliente / Solicitante:", limpiar_texto(proyecto.get("cliente"))),
        ("No. Licencia / Referencia:", limpiar_texto(proyecto.get("no_licencia"))),
        ("Ingeniero Residente:", limpiar_texto(proyecto.get("residente_obra"))),
        ("Visitas de campo incluidas:", f"{len(visitas)} visita(s) · {total_el} elementos · {total_fotos} fotos"),
        ("Escaneos GPR referenciados:", _resumen_gpr_portada(total_scanners, total_gpr_radargrama, total_gpr_resultados)),
        ("Fecha de emisión:", fecha_hoy_ddmmaaaa()),
    ]
    ry = y + 10
    for k, v in filas_meta:
        escribir_texto_ajustado(page, pymupdf.Rect(64, ry, 230, ry + 16), k, fontsize=8.8, bold=True, color=VERDE_OSCURO)
        escribir_texto_ajustado(page, pymupdf.Rect(232, ry, PAGE_W - 62, ry + 16), v, fontsize=8.8, color=GRIS_TEXTO)
        ry += 20.5

    y = card.y1 + 14
    if es_preliminar:
        aviso = pymupdf.Rect(52, y, PAGE_W - 52, y + 36)
        page.draw_rect(aviso, fill=AMBAR_FONDO, color=(0.85, 0.65, 0.15), width=0.7)
        escribir_texto_ajustado(
            page, pymupdf.Rect(62, y + 7, PAGE_W - 62, y + 32),
            "ENTREGA PRELIMINAR: Los datos aún no registrados en planos, cabecera, elementos o escaneos GPR se muestran explícitamente como 'pendiente de verificar' (Regla de Oro CATDIC).",
            fontsize=8.0, bold=True, color=AMBAR_TEXTO,
        )


def _renderizar_resumen(
    doc: pymupdf.Document,
    proyecto: Dict[str, Any],
    estado_obra: Dict[str, Any],
    visitas: List[Dict[str, Any]],
    logo_bytes: Optional[bytes],
) -> None:
    page = doc.new_page(width=PAGE_W, height=PAGE_H)
    _dibujar_marco_hv(page, logo_bytes, proyecto.get("nombre"), "1. FICHA TÉCNICA Y RESUMEN DEL LEVANTAMIENTO")
    y = 74.0

    # Sección 1.1 Datos generales
    page.draw_rect(pymupdf.Rect(34, y, PAGE_W - 34, y + 18), fill=VERDE_OSCURO, color=None)
    escribir_texto_ajustado(page, pymupdf.Rect(42, y + 4, PAGE_W - 42, y + 16), "1.1 DATOS GENERALES DE LA OBRA", fontsize=8.8, bold=True, color=BLANCO)
    y += 22.0

    datos_gen = [
        ("Nombre del proyecto", limpiar_texto(proyecto.get("nombre")), "Fecha de emisión", fecha_hoy_ddmmaaaa()),
        ("Cliente", limpiar_texto(proyecto.get("cliente")), "Provincia / Sector", f"{limpiar_texto(proyecto.get('provincia'))} / {limpiar_texto(proyecto.get('sector'))}"),
        ("Dirección", limpiar_texto(proyecto.get("direccion_obra")), "No. Licencia", limpiar_texto(proyecto.get("no_licencia"))),
        ("Ingeniero Residente", limpiar_texto(proyecto.get("residente_obra")), "No. Solicitud", limpiar_texto(proyecto.get("no_solicitud"))),
    ]
    for c1, v1, c2, v2 in datos_gen:
        h_row = 20.0
        page.draw_rect(pymupdf.Rect(34, y, PAGE_W - 34, y + h_row), color=GRIS_BORDE, width=0.5)
        page.draw_rect(pymupdf.Rect(34, y, 138, y + h_row), fill=VERDE_SUAVE, color=GRIS_BORDE, width=0.5)
        page.draw_rect(pymupdf.Rect(310, y, 412, y + h_row), fill=VERDE_SUAVE, color=GRIS_BORDE, width=0.5)
        escribir_texto_ajustado(page, pymupdf.Rect(38, y + 5, 135, y + 18), c1, fontsize=7.8, bold=True, color=VERDE_OSCURO)
        escribir_texto_ajustado(page, pymupdf.Rect(142, y + 5, 306, y + 18), v1, fontsize=8.0, color=GRIS_TEXTO)
        escribir_texto_ajustado(page, pymupdf.Rect(314, y + 5, 408, y + 18), c2, fontsize=7.8, bold=True, color=VERDE_OSCURO)
        escribir_texto_ajustado(page, pymupdf.Rect(416, y + 5, PAGE_W - 38, y + 18), v2, fontsize=8.0, color=GRIS_TEXTO)
        y += h_row

    y += 14.0
    # Sección 1.2 Visitas de campo incluidas
    page.draw_rect(pymupdf.Rect(34, y, PAGE_W - 34, y + 18), fill=VERDE_OSCURO, color=None)
    escribir_texto_ajustado(page, pymupdf.Rect(42, y + 4, PAGE_W - 42, y + 16), "1.2 VISITAS DE CAMPO INCLUIDAS", fontsize=8.8, bold=True, color=BLANCO)
    y += 22.0

    cols = [(34, 24, "#"), (58, 198, "Visita / Sector"), (256, 108, "Modo"), (364, 68, "Fecha"), (432, 48, "Elem."), (480, 44, "Fotos"), (524, 54, "Planta")]
    page.draw_rect(pymupdf.Rect(34, y, PAGE_W - 34, y + 18), fill=VERDE_SUAVE, color=VERDE_OSCURO, width=0.5)
    for cx, cw, lbl in cols:
        escribir_texto_ajustado(page, pymupdf.Rect(cx + 3, y + 4, cx + cw - 3, y + 16), lbl, fontsize=7.8, bold=True, color=VERDE_OSCURO)
    y += 18.0

    for idx, v in enumerate(visitas, 1):
        paq = v["paquete"]
        vals = [
            str(idx),
            limpiar_texto(paq.get("nombre_visita")),
            _etiqueta_modo(paq.get("modo")),
            fmt_fecha_ddmmaaaa(paq.get("fecha_visita")),
            str(len(v["elementos"])),
            str(sum(len(e.get("fotos") or []) for e in v["elementos"])),
            "Sí" if v["plantas"] else "No",
        ]
        bg = BLANCO if idx % 2 else GRIS_FONDO
        page.draw_rect(pymupdf.Rect(34, y, PAGE_W - 34, y + 18), fill=bg, color=GRIS_BORDE, width=0.4)
        for (cx, cw, _), val in zip(cols, vals):
            escribir_texto_ajustado(page, pymupdf.Rect(cx + 3, y + 4, cx + cw - 3, y + 16), val, fontsize=7.8, color=GRIS_TEXTO)
        y += 18.0
        if y > PAGE_H - 220:
            break

    y += 14.0
    # Sección 1.3 Alcance (5.1-5.4) + Conteo por tipo de elemento (lado a lado)
    alcance = estado_obra.get("alcance_lev") if isinstance(estado_obra.get("alcance_lev"), dict) else {}
    conteo_tipos = Counter()
    for v in visitas:
        for e in v["elementos"]:
            t = limpiar_opcional(e.get("tipo")) or "SIN CLASIFICAR"
            conteo_tipos[t.upper()] += 1

    page.draw_rect(pymupdf.Rect(34, y, 296, y + 18), fill=VERDE_OSCURO, color=None)
    escribir_texto_ajustado(page, pymupdf.Rect(42, y + 4, 292, y + 16), "1.3 ALCANCE DEL LEVANTAMIENTO", fontsize=8.4, bold=True, color=BLANCO)
    page.draw_rect(pymupdf.Rect(310, y, PAGE_W - 34, y + 18), fill=VERDE_OSCURO, color=None)
    escribir_texto_ajustado(page, pymupdf.Rect(318, y + 4, PAGE_W - 40, y + 16), "1.4 ELEMENTOS POR TIPO", fontsize=8.4, bold=True, color=BLANCO)
    y += 22.0

    y_izq = y
    for cod, nom in (("visual", "5.1 Inspección visual"), ("dimensional", "5.2 Levantamiento dimensional"), ("estructural", "5.3 Escaneo estructural (GPR)"), ("esclerometria", "5.4 Esclerometría")):
        est = limpiar_texto(alcance.get(cod), defecto="Pendiente")
        page.draw_rect(pymupdf.Rect(34, y_izq, 296, y_izq + 19), color=GRIS_BORDE, width=0.4)
        escribir_texto_ajustado(page, pymupdf.Rect(40, y_izq + 5, 205, y_izq + 17), nom, fontsize=8.0, color=GRIS_TEXTO)
        escribir_texto_ajustado(page, pymupdf.Rect(208, y_izq + 5, 290, y_izq + 17), est, fontsize=8.0, bold=True, color=VERDE_OSCURO, align=pymupdf.TEXT_ALIGN_RIGHT)
        y_izq += 19.0

    y_der = y
    for tipo, cnt in conteo_tipos.most_common(10):
        page.draw_rect(pymupdf.Rect(310, y_der, PAGE_W - 34, y_der + 19), color=GRIS_BORDE, width=0.4)
        escribir_texto_ajustado(page, pymupdf.Rect(316, y_der + 5, 510, y_der + 17), tipo, fontsize=8.0, color=GRIS_TEXTO)
        escribir_texto_ajustado(page, pymupdf.Rect(512, y_der + 5, PAGE_W - 40, y_der + 17), str(cnt), fontsize=8.0, bold=True, color=VERDE_OSCURO, align=pymupdf.TEXT_ALIGN_RIGHT)
        y_der += 19.0


def _renderizar_planta_y_tabla_visita(
    doc: pymupdf.Document,
    proyecto: Dict[str, Any],
    visita_idx: int,
    visita: Dict[str, Any],
    logo_bytes: Optional[bytes],
    imagenes: Dict[str, Tuple[bytes, int, int]],
) -> None:
    paq = visita["paquete"]
    nom_vis = limpiar_texto(paq.get("nombre_visita"))
    sub_hdr = f"2.{visita_idx} VISITA: {nom_vis} · {fmt_fecha_ddmmaaaa(paq.get('fecha_visita'))}"

    # Página de Planta marcada (si existe)
    for pl in visita["plantas"]:
        ruta_pl = str(pl.get("storage_path_marcada") or pl.get("storage_path_original") or "").strip()
        img_pl = imagenes.get(ruta_pl)
        if img_pl is None:
            continue
        page = doc.new_page(width=PAGE_W, height=PAGE_H)
        _dibujar_marco_hv(page, logo_bytes, proyecto.get("nombre"), sub_hdr)
        page.draw_rect(pymupdf.Rect(34, 72, PAGE_W - 34, 92), fill=VERDE_OSCURO, color=None)
        escribir_texto_ajustado(
            page, pymupdf.Rect(42, 77, PAGE_W - 42, 90),
            f"PLANTA DE LOCALIZACIÓN Y RUTA DE LEVANTAMIENTO - {nom_vis} ({limpiar_opcional(pl.get('nombre')) or 'Planta'})",
            fontsize=8.6, bold=True, color=BLANCO,
        )
        insertar_imagen_ajustada(
            page,
            pymupdf.Rect(34, 98, PAGE_W - 34, PAGE_H - 76),
            img_pl[0], img_pl[1], img_pl[2],
            borde_color=VERDE_OSCURO, fondo=GRIS_FONDO,
        )
        escribir_texto_ajustado(
            page, pymupdf.Rect(34, PAGE_H - 70, PAGE_W - 34, PAGE_H - 54),
            f"Puntos de ruta registrados: {len(visita['ruta_puntos'])} · Elementos: {len(visita['elementos'])} · Modo: {_etiqueta_modo(paq.get('modo'))}",
            fontsize=8.0, color=GRIS_SUAVE, align=pymupdf.TEXT_ALIGN_CENTER,
        )

    # Tabla resumen paginada de los elementos de esta visita
    elementos = visita["elementos"]
    if not elementos:
        return

    cols = [
        (34, 24, "#"),
        (58, 72, "Tipo"),
        (130, 56, "ID/Cód."),
        (186, 40, "Nivel"),
        (226, 46, "Ejes"),
        (272, 54, "GPR #"),
        (326, 126, "Dimensiones / Mediciones"),
        (452, 126, "Observaciones / Hallazgos"),
    ]

    def _nueva_pagina_tabla() -> Tuple[pymupdf.Page, float]:
        p = doc.new_page(width=PAGE_W, height=PAGE_H)
        _dibujar_marco_hv(p, logo_bytes, proyecto.get("nombre"), sub_hdr)
        p.draw_rect(pymupdf.Rect(34, 72, PAGE_W - 34, 90), fill=VERDE_OSCURO, color=None)
        escribir_texto_ajustado(
            p, pymupdf.Rect(42, 76, PAGE_W - 42, 88),
            f"RESUMEN DE ELEMENTOS LEVANTADOS - {nom_vis} ({len(elementos)} elementos)",
            fontsize=8.5, bold=True, color=BLANCO,
        )
        y0 = 94.0
        p.draw_rect(pymupdf.Rect(34, y0, PAGE_W - 34, y0 + 18), fill=VERDE_SUAVE, color=VERDE_OSCURO, width=0.5)
        for cx, cw, lbl in cols:
            escribir_texto_ajustado(p, pymupdf.Rect(cx + 2, y0 + 4, cx + cw - 2, y0 + 16), lbl, fontsize=7.4, bold=True, color=VERDE_OSCURO)
        return p, y0 + 18.0

    page, y = _nueva_pagina_tabla()
    for idx, el in enumerate(elementos, 1):
        obs_partes = []
        hall = _formatear_hallazgos(el)
        if hall != "Sin hallazgos registrados":
            obs_partes.append(hall)
        desc = limpiar_opcional(el.get("descripcion"))
        if desc:
            obs_partes.append(desc)
        obs_txt = " | ".join(obs_partes) or "-"

        vals = [
            str(el.get("orden") or idx),
            limpiar_texto(el.get("tipo"), defecto="S/T"),
            limpiar_texto(el.get("codigo"), defecto="-"),
            limpiar_opcional(el.get("nivel")) or "-",
            limpiar_opcional(el.get("ejes_texto")) or "-",
            f"#{el['scanner_num']}" if limpiar_opcional(el.get("scanner_num")) else "-",
            _formatear_dimensiones(el),
            obs_txt,
        ]
        max_ln = max(
            len(wrap_lineas(vals[6], 120, fontsize=7.2)),
            len(wrap_lineas(vals[7], 120, fontsize=7.2)),
            len(wrap_lineas(vals[1], 68, fontsize=7.2)),
        )
        h_row = max(17.0, min(46.0, 6.0 + max_ln * 9.5))
        if y + h_row > PAGE_H - 58:
            page, y = _nueva_pagina_tabla()
        bg = BLANCO if idx % 2 else GRIS_FONDO
        page.draw_rect(pymupdf.Rect(34, y, PAGE_W - 34, y + h_row), fill=bg, color=GRIS_BORDE, width=0.35)
        for (cx, cw, _), val in zip(cols, vals):
            escribir_texto_ajustado(page, pymupdf.Rect(cx + 2.5, y + 3, cx + cw - 2.5, y + h_row - 2), val, fontsize=7.2, color=GRIS_TEXTO, lineheight=1.2)
        y += h_row


def _dibujar_ficha_elemento(
    page: pymupdf.Page,
    y_top: float,
    alto: float,
    proyecto: Dict[str, Any],
    paq: Dict[str, Any],
    el: Dict[str, Any],
    imagenes: Dict[str, Tuple[bytes, int, int]],
    *,
    img_radargrama: Optional[Tuple[bytes, int, int]] = None,
    radargrama_es_editado: bool = False,
) -> None:
    """Dibuja una ficha de levantamiento estilo HV dentro del recuadro [y_top, y_top + alto].
    Si `img_radargrama` está presente, reserva la mitad inferior a todo ancho para que el radargrama sea legible."""
    x0, x1 = 34.0, PAGE_W - 34.0
    box = pymupdf.Rect(x0, y_top, x1, y_top + alto)
    page.draw_rect(box, fill=BLANCO, color=VERDE_OSCURO, width=0.9)

    # Encabezado verde HV (2 filas compactas)
    hdr_h = 34.0
    page.draw_rect(pymupdf.Rect(x0, y_top, x1, y_top + hdr_h), fill=VERDE_OSCURO, color=None)
    tipo_txt = limpiar_texto(el.get("tipo"), defecto="ELEMENTO").upper()
    cod_txt = limpiar_texto(el.get("codigo"), defecto=f"#{el.get('orden', '?')}")
    nivel_txt = limpiar_texto(el.get("nivel"))
    ejes_txt = limpiar_texto(el.get("ejes_texto"))
    fecha_txt = fmt_fecha_ddmmaaaa(paq.get("fecha_visita"))

    escribir_texto_ajustado(
        page, pymupdf.Rect(x0 + 8, y_top + 4, x0 + 340, y_top + 17),
        f"FICHA #{el.get('orden', '?')}  |  {tipo_txt} - {cod_txt}",
        fontsize=9.2, bold=True, color=BLANCO,
    )
    escribir_texto_ajustado(
        page, pymupdf.Rect(x0 + 344, y_top + 4, x1 - 8, y_top + 17),
        f"FECHA: {fecha_txt}",
        fontsize=8.0, bold=True, color=(0.82, 0.96, 0.86), align=pymupdf.TEXT_ALIGN_RIGHT,
    )
    escribir_texto_ajustado(
        page, pymupdf.Rect(x0 + 8, y_top + 19, x1 - 8, y_top + 32),
        f"NIVEL: {nivel_txt}   |   EJES: {ejes_txt}   |   VISITA: {limpiar_texto(paq.get('nombre_visita'))}",
        fontsize=7.6, color=(0.90, 0.96, 0.92),
    )

    body_y0 = y_top + hdr_h + 6
    if img_radargrama is not None:
        # Página completa (1 elemento/página): arriba fotos + datos (~246 pt), abajo radargrama a todo ancho (~366 pt)
        body_y1 = min(y_top + alto - 374.0, body_y0 + 250.0)
    else:
        body_y1 = y_top + alto - 6
    mid_x = x0 + 278.0

    # Mitad izquierda: Foto(s) de campo (1 grande o cuadrícula 2x2 hasta 4 fotos)
    fotos_validas = []
    for f in (el.get("fotos") or [])[:4]:
        sp = str(f.get("storage_path") or "").strip()
        if sp in imagenes:
            fotos_validas.append((f, imagenes[sp]))

    foto_area = pymupdf.Rect(x0 + 6, body_y0, mid_x - 6, body_y1)
    if not fotos_validas:
        page.draw_rect(foto_area, fill=GRIS_FONDO, color=GRIS_BORDE, width=0.5)
        escribir_texto_ajustado(
            page, pymupdf.Rect(foto_area.x0 + 10, foto_area.y0 + foto_area.height / 2 - 12, foto_area.x1 - 10, foto_area.y0 + foto_area.height / 2 + 12),
            "Sin fotografía disponible para este elemento.",
            fontsize=8.0, color=GRIS_SUAVE, align=pymupdf.TEXT_ALIGN_CENTER,
        )
    elif len(fotos_validas) == 1:
        fmeta, (fb, fw, fh) = fotos_validas[0]
        img_r = pymupdf.Rect(foto_area.x0, foto_area.y0, foto_area.x1, foto_area.y1 - 14)
        insertar_imagen_ajustada(page, img_r, fb, fw, fh, borde_color=GRIS_BORDE, fondo=GRIS_FONDO)
        cap = f"Foto #{fmeta.get('numero_global', 1)}" + (f" · {fmeta['hora_toma']}" if fmeta.get("hora_toma") else "")
        escribir_texto_ajustado(page, pymupdf.Rect(foto_area.x0, foto_area.y1 - 12, foto_area.x1, foto_area.y1), cap, fontsize=7.2, color=GRIS_SUAVE, align=pymupdf.TEXT_ALIGN_CENTER)
    else:
        n = len(fotos_validas)
        cols_g = 2
        rows_g = 1 if n == 2 else 2
        gap = 4.0
        cw = (foto_area.width - gap * (cols_g - 1)) / cols_g
        ch = (foto_area.height - gap * (rows_g - 1)) / rows_g
        for i, (fmeta, (fb, fw, fh)) in enumerate(fotos_validas):
            rc = i // cols_g
            cc = i % cols_g
            rx0 = foto_area.x0 + cc * (cw + gap)
            ry0 = foto_area.y0 + rc * (ch + gap)
            img_r = pymupdf.Rect(rx0, ry0, rx0 + cw, ry0 + ch - 11)
            insertar_imagen_ajustada(page, img_r, fb, fw, fh, borde_color=GRIS_BORDE, fondo=GRIS_FONDO)
            escribir_texto_ajustado(
                page, pymupdf.Rect(rx0, ry0 + ch - 10, rx0 + cw, ry0 + ch),
                f"Foto #{fmeta.get('numero_global', i + 1)}", fontsize=6.8, color=GRIS_SUAVE, align=pymupdf.TEXT_ALIGN_CENTER,
            )

    # Mitad derecha: Ficha técnica + Dimensiones + Hallazgos + GPR
    rx0, rx1 = mid_x + 4, x1 - 6
    ry = body_y0
    sc_num = limpiar_opcional(el.get("scanner_num"))
    gpr_list = el.get("gpr") or []
    g0 = gpr_list[0] if gpr_list else None
    if g0 is not None:
        partes_gpr = [f"Escáner #{sc_num or g0.get('scanner_num', '')}"]
        tiene_res = False
        if g0.get("cantidad_varillas") is not None:
            partes_gpr.append(f"{g0['cantidad_varillas']} varillas")
            tiene_res = True
        if g0.get("espaciamiento_cm") is not None:
            partes_gpr.append(f"s={g0['espaciamiento_cm']} cm")
            tiene_res = True
        if g0.get("recubrimiento_cm") is not None:
            partes_gpr.append(f"recub.={g0['recubrimiento_cm']} cm")
            tiene_res = True
        if g0.get("diametro_est_mm") is not None:
            partes_gpr.append(f"Ø={g0['diametro_est_mm']} mm")
            tiene_res = True
        if limpiar_opcional(g0.get("notas_tecnicas")):
            partes_gpr.append(limpiar_opcional(g0["notas_tecnicas"]))
            tiene_res = True
        if not tiene_res:
            if img_radargrama is not None:
                eti_img = "Radargrama editado adjunto abajo" if radargrama_es_editado else "Radargrama original adjunto abajo"
                partes_gpr.append(f"{eti_img} (resultados en ficha: {PENDIENTE})")
            else:
                partes_gpr.append(f"resultados GPR: {PENDIENTE}")
        gpr_txt = " · ".join(partes_gpr)
    elif sc_num:
        gpr_txt = f"Escáner #{sc_num} (radargrama y resultados GPR: {PENDIENTE})"
    else:
        gpr_txt = "No aplica / sin escáner asignado"

    bloques = [
        ("TIPO / ID", f"{tipo_txt} · {cod_txt}"),
        ("DIMENSIONES / MEDICIONES", _formatear_dimensiones(el)),
        ("HALLAZGOS VISUALES", _formatear_hallazgos(el)),
        ("ESCANEO GPR (ACERO)", gpr_txt),
        ("OBSERVACIONES DE CAMPO", limpiar_opcional(el.get("descripcion")) or "Sin observaciones adicionales."),
    ]
    for lbl, val in bloques:
        if ry >= body_y1 - 14:
            break
        page.draw_rect(pymupdf.Rect(rx0, ry, rx1, ry + 12.0), fill=VERDE_SUAVE, color=GRIS_BORDE, width=0.35)
        escribir_texto_ajustado(page, pymupdf.Rect(rx0 + 4, ry + 2.0, rx1 - 4, ry + 11.5), lbl, fontsize=6.9, bold=True, color=VERDE_OSCURO)
        ry += 13.0
        lineas_v = wrap_lineas(val, rx1 - rx0 - 6, fontsize=7.6)
        max_h = 34.0 if img_radargrama is not None else 44.0
        h_val = min(max_h, max(13.0, len(lineas_v) * 9.8 + 2.5))
        if ry + h_val > body_y1:
            h_val = max(11.0, body_y1 - ry)
        escribir_texto_ajustado(page, pymupdf.Rect(rx0 + 4, ry, rx1 - 4, ry + h_val), val, fontsize=7.6, color=GRIS_TEXTO, lineheight=1.2)
        ry += h_val + 3.0

    # Mitad inferior a todo ancho: Radargrama GPR legible (editado cuando exista; si no, original)
    if img_radargrama is not None:
        rad_y0 = body_y1 + 8.0
        rad_y1 = y_top + alto - 6.0
        hdr_rad = pymupdf.Rect(x0 + 6, rad_y0, x1 - 6, rad_y0 + 16.0)
        page.draw_rect(hdr_rad, fill=VERDE_SUAVE, color=VERDE_OSCURO, width=0.5)
        tipo_img = "IMAGEN EDITADA" if radargrama_es_editado else "IMAGEN ORIGINAL"
        sc_lbl = sc_num or (str(g0.get("scanner_num") or "") if g0 else "")
        escribir_texto_ajustado(
            page, pymupdf.Rect(hdr_rad.x0 + 6, hdr_rad.y0 + 3.5, hdr_rad.x1 - 140, hdr_rad.y1 - 1),
            f"RADARGRAMA GPR · ESCÁNER #{sc_lbl} ({tipo_img})",
            fontsize=7.8, bold=True, color=VERDE_OSCURO,
        )
        if g0 and g0.get("profundidad_max_cm") is not None:
            escribir_texto_ajustado(
                page, pymupdf.Rect(hdr_rad.x1 - 138, hdr_rad.y0 + 3.5, hdr_rad.x1 - 6, hdr_rad.y1 - 1),
                f"Prof. máx.: {g0['profundidad_max_cm']} cm",
                fontsize=7.4, color=GRIS_SUAVE, align=pymupdf.TEXT_ALIGN_RIGHT,
            )
        rad_rect = pymupdf.Rect(x0 + 6, hdr_rad.y1 + 2.0, x1 - 6, rad_y1)
        rb, rw, rh = img_radargrama
        insertar_imagen_ajustada(page, rad_rect, rb, rw, rh, borde_color=VERDE_OSCURO, fondo=BLANCO)


def _renderizar_esclerometria(
    doc: pymupdf.Document,
    proyecto: Dict[str, Any],
    estado_obra: Dict[str, Any],
    logo_bytes: Optional[bytes],
) -> None:
    esc = estado_obra.get("esclerometria") if isinstance(estado_obra.get("esclerometria"), dict) else {}
    puntos = esc.get("puntos") if isinstance(esc.get("puntos"), list) else []
    if not puntos:
        return
    page = doc.new_page(width=PAGE_W, height=PAGE_H)
    _dibujar_marco_hv(page, logo_bytes, proyecto.get("nombre"), "3. ANEXO DE ESCLEROMETRÍA")
    y = 74.0
    page.draw_rect(pymupdf.Rect(34, y, PAGE_W - 34, y + 18), fill=VERDE_OSCURO, color=None)
    escribir_texto_ajustado(
        page, pymupdf.Rect(42, y + 4, PAGE_W - 42, y + 16),
        f"LECTURAS DE ESCLEROMETRÍA REGISTRADAS ({len(puntos)} puntos · unidad: {limpiar_texto(esc.get('unidad'), 'kg/cm2')})",
        fontsize=8.5, bold=True, color=BLANCO,
    )
    y += 22.0
    cols = [(34, 24, "#"), (58, 120, "Elemento / Zona"), (178, 70, "Nivel"), (248, 170, "Lecturas"), (418, 80, "Promedio"), (498, 80, "Desv. Est.")]
    page.draw_rect(pymupdf.Rect(34, y, PAGE_W - 34, y + 18), fill=VERDE_SUAVE, color=VERDE_OSCURO, width=0.5)
    for cx, cw, lbl in cols:
        escribir_texto_ajustado(page, pymupdf.Rect(cx + 3, y + 4, cx + cw - 3, y + 16), lbl, fontsize=7.6, bold=True, color=VERDE_OSCURO)
    y += 18.0

    for idx, pt in enumerate(puntos[:25], 1):
        lecs = []
        raw_l = pt.get("lecturas")
        if isinstance(raw_l, list):
            for x in raw_l:
                try:
                    lecs.append(float(x))
                except (TypeError, ValueError):
                    pass
        prom = f"{sum(lecs) / len(lecs):.1f}" if lecs else PENDIENTE
        if len(lecs) >= 2:
            m_val = sum(lecs) / len(lecs)
            desv = f"{math.sqrt(sum((x - m_val) ** 2 for x in lecs) / (len(lecs) - 1)):.2f}"
        else:
            desv = "-"
        vals = [
            str(idx),
            limpiar_texto(pt.get("elemento") or pt.get("nombre"), defecto=f"Punto {idx}"),
            limpiar_opcional(pt.get("nivel")) or "-",
            ", ".join(f"{x:g}" for x in lecs[:12]) or PENDIENTE,
            prom,
            desv,
        ]
        page.draw_rect(pymupdf.Rect(34, y, PAGE_W - 34, y + 18), fill=BLANCO if idx % 2 else GRIS_FONDO, color=GRIS_BORDE, width=0.35)
        for (cx, cw, _), v in zip(cols, vals):
            escribir_texto_ajustado(page, pymupdf.Rect(cx + 3, y + 4, cx + cw - 3, y + 16), v, fontsize=7.5, color=GRIS_TEXTO)
        y += 18.0


def _renderizar_cierre_y_firmas(
    doc: pymupdf.Document,
    proyecto: Dict[str, Any],
    visitas: List[Dict[str, Any]],
    logo_bytes: Optional[bytes],
    pendientes: List[str],
) -> None:
    page = doc.new_page(width=PAGE_W, height=PAGE_H)
    _dibujar_marco_hv(page, logo_bytes, proyecto.get("nombre"), "OBSERVACIONES, PENDIENTES Y FIRMAS")
    y = 76.0

    page.draw_rect(pymupdf.Rect(34, y, PAGE_W - 34, y + 18), fill=VERDE_OSCURO, color=None)
    escribir_texto_ajustado(page, pymupdf.Rect(42, y + 4, PAGE_W - 42, y + 16), "RESUMEN DE HALLAZGOS Y PENDIENTES DE VERIFICAR", fontsize=8.8, bold=True, color=BLANCO)
    y += 24.0

    hallazgos_items: List[str] = []
    for v in visitas:
        nv = limpiar_texto(v["paquete"].get("nombre_visita"))
        for el in v["elementos"]:
            h = _formatear_hallazgos(el)
            desc = limpiar_opcional(el.get("descripcion"))
            if h != "Sin hallazgos registrados" or desc:
                cod = limpiar_opcional(el.get("codigo")) or f"#{el.get('orden', '?')}"
                txt = f"[{nv}] {limpiar_opcional(el.get('tipo')) or 'Elemento'} {cod}: "
                partes = []
                if h != "Sin hallazgos registrados":
                    partes.append(f"Hallazgos: {h}")
                if desc:
                    partes.append(desc)
                hallazgos_items.append(txt + " | ".join(partes))

    if not hallazgos_items:
        escribir_texto_ajustado(
            page, pymupdf.Rect(40, y, PAGE_W - 40, y + 20),
            "No se registraron hallazgos patológicos ni notas críticas en los elementos incluidos.",
            fontsize=8.5, color=GRIS_TEXTO,
        )
        y += 24.0
    else:
        for item in hallazgos_items[:12]:
            lineas = wrap_lineas(f"- {item}", PAGE_W - 84, fontsize=8.0)
            h_it = min(32.0, len(lineas) * 10.2 + 3)
            escribir_texto_ajustado(page, pymupdf.Rect(40, y, PAGE_W - 40, y + h_it), f"- {item}", fontsize=8.0, color=GRIS_TEXTO)
            y += h_it + 2.0
        if len(hallazgos_items) > 12:
            escribir_texto_ajustado(
                page, pymupdf.Rect(40, y, PAGE_W - 40, y + 16),
                f"... y {len(hallazgos_items) - 12} observación(es) adicional(es) detalladas en las fichas.",
                fontsize=7.8, color=GRIS_SUAVE,
            )
            y += 18.0

    y += 10.0
    if pendientes:
        alturas_p = [max(13.5, len(wrap_lineas(f"- {p_txt}", PAGE_W - 92, fontsize=7.8)) * 10.2 + 2.5) for p_txt in pendientes]
        box_h = 24.0 + sum(alturas_p)
        if y + box_h > PAGE_H - 175:
            page = doc.new_page(width=PAGE_W, height=PAGE_H)
            _dibujar_marco_hv(page, logo_bytes, proyecto.get("nombre"), "OBSERVACIONES, PENDIENTES Y FIRMAS")
            y = 76.0
        box_p = pymupdf.Rect(34, y, PAGE_W - 34, y + box_h)
        page.draw_rect(box_p, fill=AMBAR_FONDO, color=(0.85, 0.65, 0.15), width=0.6)
        escribir_texto_ajustado(page, pymupdf.Rect(42, y + 5, PAGE_W - 42, y + 18), "PUNTOS PENDIENTES ANTES DE ENTREGA DEFINITIVA:", fontsize=8.0, bold=True, color=AMBAR_TEXTO)
        py = y + 20.0
        for p_txt, hp in zip(pendientes, alturas_p):
            escribir_texto_ajustado(page, pymupdf.Rect(46, py, PAGE_W - 42, py + hp), f"- {p_txt}", fontsize=7.8, color=AMBAR_TEXTO, lineheight=1.2)
            py += hp
        y = box_p.y1 + 16.0

    if y > PAGE_H - 175:
        page = doc.new_page(width=PAGE_W, height=PAGE_H)
        _dibujar_marco_hv(page, logo_bytes, proyecto.get("nombre"), "OBSERVACIONES, PENDIENTES Y FIRMAS")
        y = 90.0

    # Bloque de firmas SIEMPRE EN BLANCO
    y_firmas = max(y + 18, PAGE_H - 165)
    dibujar_bloque_firmas(
        page,
        y_firmas,
        "INGENIERO RESPONSABLE / CATDIC",
        "Nombre, Firma y CODIA (firma en blanco)",
        "RECIBIDO POR / CLIENTE O RESIDENTE",
        limpiar_texto(proyecto.get("residente_obra"), defecto="Nombre, Firma y CODIA"),
        VERDE_OSCURO,
    )


def generar_informe_levantamiento_pdf(
    proyecto_id: str,
    *,
    paquete_ids: Optional[List[str]] = None,
    titulo: Optional[str] = None,
    usuario: Optional[str] = None,
    subir_nube: bool = True,
    descargador_imagenes: Optional[Callable[..., Dict[str, Tuple[bytes, int, int]]]] = None,
) -> Dict[str, Any]:
    """
    Genera el PDF de Levantamiento Estructural (HV / CATDIC), lo guarda versionado en disco y lo sube
    a Supabase Storage (`suite-informes` + tabla `informes_nube`).
    """
    datos = _cargar_datos_levantamiento(proyecto_id, paquete_ids=paquete_ids)
    proyecto = datos["proyecto"]
    estado_obra = datos["estado_obra"]
    visitas = datos["visitas"]

    # Recolectar rutas de imágenes (plantas + fotos en campo-imagenes, y radargramas en gpr-escaneos)
    rutas_campo: List[str] = []
    rutas_gpr: List[str] = []
    total_el = 0
    total_fotos = 0
    total_scanners = 0
    total_gpr_vinc = 0
    total_gpr_resultados = 0
    for v in visitas:
        for pl in v["plantas"]:
            r_pl = str(pl.get("storage_path_marcada") or pl.get("storage_path_original") or "").strip()
            if r_pl:
                rutas_campo.append(r_pl)
        for el in v["elementos"]:
            total_el += 1
            fotos = el.get("fotos") or []
            total_fotos += len(fotos)
            for f in fotos[:4]:
                sp = str(f.get("storage_path") or "").strip()
                if sp:
                    rutas_campo.append(sp)
            if limpiar_opcional(el.get("scanner_num")):
                total_scanners += 1
                if el.get("gpr"):
                    total_gpr_vinc += 1
                    if any(_gpr_tiene_resultados_humanos(g) for g in el["gpr"]):
                        total_gpr_resultados += 1
            ruta_rad, _ = _ruta_radargrama_elemento(el)
            if ruta_rad:
                rutas_gpr.append(ruta_rad)

    fetch_fn = descargador_imagenes or descargar_imagenes_storage
    imagenes = fetch_fn(rutas_campo, bucket=informes_nube.BUCKET_CAMPO, max_lado=1000, calidad=72)
    imagenes_gpr = (
        fetch_fn(rutas_gpr, bucket=informes_nube.BUCKET_GPR, max_lado=1400, calidad=82)
        if rutas_gpr
        else {}
    )
    logo_bytes = cargar_logo_bytes()

    total_gpr_radargrama = 0
    for v in visitas:
        for el in v["elementos"]:
            if limpiar_opcional(el.get("scanner_num")):
                ruta_rad, _ = _ruta_radargrama_elemento(el)
                if ruta_rad and ruta_rad in imagenes_gpr:
                    total_gpr_radargrama += 1

    pendientes = _evaluar_pendientes_levantamiento(
        proyecto, visitas, total_scanners, total_gpr_radargrama, total_gpr_resultados
    )
    es_preliminar = bool(pendientes)

    # Elegir imagen de portada (primera planta marcada disponible, o primera foto de campo)
    img_portada = None
    for v in visitas:
        for pl in v["plantas"]:
            r_pl = str(pl.get("storage_path_marcada") or pl.get("storage_path_original") or "").strip()
            if r_pl in imagenes:
                img_portada = imagenes[r_pl]
                break
        if img_portada is not None:
            break
    if img_portada is None and imagenes:
        img_portada = next(iter(imagenes.values()))

    titulo_doc = (titulo or "Informe de Levantamiento Estructural (HV-LEVEST)").strip()
    doc = pymupdf.open()
    try:
        _renderizar_portada(
            doc, proyecto, visitas, logo_bytes, img_portada,
            total_el, total_fotos, total_scanners, total_gpr_radargrama, total_gpr_resultados,
            es_preliminar, titulo_doc,
        )
        _renderizar_resumen(doc, proyecto, estado_obra, visitas, logo_bytes)

        for idx_v, v in enumerate(visitas, 1):
            _renderizar_planta_y_tabla_visita(doc, proyecto, idx_v, v, logo_bytes, imagenes)
            # Fichas de levantamiento: 1 elemento por página si lleva radargrama GPR legible; 2 por página si no
            elems = v["elementos"]
            paq = v["paquete"]
            sub_ficha = f"FICHAS DE LEVANTAMIENTO · {limpiar_texto(paq.get('nombre_visita'))}"
            cola_sin_rad: List[Dict[str, Any]] = []

            def _vaciar_sin_rad() -> None:
                for j in range(0, len(cola_sin_rad), 2):
                    pg = doc.new_page(width=PAGE_W, height=PAGE_H)
                    _dibujar_marco_hv(pg, logo_bytes, proyecto.get("nombre"), sub_ficha)
                    _dibujar_ficha_elemento(pg, 70.0, 322.0, proyecto, paq, cola_sin_rad[j], imagenes)
                    if j + 1 < len(cola_sin_rad):
                        _dibujar_ficha_elemento(pg, 400.0, 322.0, proyecto, paq, cola_sin_rad[j + 1], imagenes)
                cola_sin_rad.clear()

            for el in elems:
                ruta_rad, es_edit = _ruta_radargrama_elemento(el)
                img_rad = imagenes_gpr.get(ruta_rad) if ruta_rad else None
                if img_rad is not None:
                    _vaciar_sin_rad()
                    pg = doc.new_page(width=PAGE_W, height=PAGE_H)
                    _dibujar_marco_hv(pg, logo_bytes, proyecto.get("nombre"), sub_ficha)
                    _dibujar_ficha_elemento(
                        pg, 70.0, 664.0, proyecto, paq, el, imagenes,
                        img_radargrama=img_rad,
                        radargrama_es_editado=es_edit,
                    )
                else:
                    cola_sin_rad.append(el)
            _vaciar_sin_rad()

        _renderizar_esclerometria(doc, proyecto, estado_obra, logo_bytes)
        _renderizar_cierre_y_firmas(doc, proyecto, visitas, logo_bytes, pendientes)

        enumerar_paginas(
            doc,
            f"CATDIC · {limpiar_texto(proyecto.get('nombre'))} · Levantamiento Estructural",
            omitir_portada=True,
            y_pie=PAGE_H - 44.0,
        )
        total_paginas = len(doc)
        pdf_bytes = doc.tobytes(garbage=3, deflate=True)
    finally:
        doc.close()

    proy_nom = limpiar_texto(proyecto.get("nombre"), defecto=proyecto_id)
    fecha_slug = fecha_hoy_ddmmaaaa().replace("/", "-")
    suf_vis = f" - {limpiar_opcional(visitas[0]['paquete'].get('nombre_visita'))}" if len(visitas) == 1 else ""
    nombre_archivo = f"{proy_nom} - LEVANTAMIENTO{suf_vis} - {fecha_slug}.pdf"
    codigo_inf = f"LEV-{proyecto_id}" + (f"-{visitas[0]['paquete']['id']}" if len(visitas) == 1 else "-CONSOLIDADO")
    estado_inf = "Preliminar" if es_preliminar else "Generado"

    registro = informes_nube.registrar_informe_nube(
        proyecto_id=proyecto_id,
        tipo_informe="LEVANTAMIENTO-HV",
        codigo_informe=codigo_inf,
        pdf_bytes=pdf_bytes,
        nombre_archivo=nombre_archivo,
        estado=estado_inf,
        usuario=usuario or usuario_auditoria(),
        subir_nube=subir_nube,
    )
    return {
        "ok": True,
        "informe": registro,
        "resumen": {
            "visitas": len(visitas),
            "elementos": total_el,
            "fotos_incluidas": sum(min(4, len(e.get("fotos") or [])) for v in visitas for e in v["elementos"]),
            "plantas": sum(len(v["plantas"]) for v in visitas),
            "escaneos_gpr_campo": total_scanners,
            "escaneos_gpr_vinculados": total_gpr_vinc,
            "escaneos_gpr_radargramas": total_gpr_radargrama,
            "escaneos_gpr_resultados": total_gpr_resultados,
            "pendientes": len(pendientes),
            "paginas": total_paginas,
            "bytes": len(pdf_bytes),
        },
    }
