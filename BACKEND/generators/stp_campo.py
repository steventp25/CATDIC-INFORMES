# BACKEND/generators/stp_campo.py
# Generador de Informe de Supervisión STP-MIVED (PDF) desde una visita de CATDIC Campo (Nube)
# o desde una visita registrada en `visitas` + `elementos_visita`.
# Complementa el motor estricto `procesador_cola.py` + `stp_mived.py` permitiendo emitir informes
# STP-MIVED en PDF directamente en Render/Supabase (sin Chromium, ~15 MB RAM), respetando 100%
# Regla de Oro #1 (cero datos inventados: lo ausente queda "pendiente de verificar", firmas en blanco).
from __future__ import annotations

import json
from typing import Any, Callable, Dict, List, Optional, Tuple

import pymupdf

import informes_nube
from database import get_connection, usuario_auditoria
from generators.pdf_base import (
    PAGE_H,
    PAGE_W,
    PENDIENTE,
    cargar_imagenes_locales,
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
from sync import lector_visita

# Paleta corporativa STP-MIVED (Azul Marino CATDIC + Dorado; separada de HV verde)
AZUL_STP = (0.06, 0.15, 0.27)       # #0F2744
AZUL_MEDIO = (0.14, 0.29, 0.48)
AZUL_SUAVE = (0.93, 0.95, 0.98)
DORADO_CATDIC = (0.85, 0.63, 0.12)  # #D9A11E
GRIS_TEXTO = (0.14, 0.16, 0.19)
GRIS_SUAVE = (0.40, 0.44, 0.48)
GRIS_BORDE = (0.78, 0.81, 0.85)
GRIS_FONDO = (0.96, 0.97, 0.98)
VERDE_OK_BG = (0.91, 0.98, 0.93)
VERDE_OK_TX = (0.08, 0.46, 0.22)
ROJO_OBS_BG = (0.99, 0.92, 0.92)
ROJO_OBS_TX = (0.68, 0.12, 0.12)
AMBAR_BG = (1.0, 0.96, 0.86)
AMBAR_TX = (0.58, 0.36, 0.02)
BLANCO = (1.0, 1.0, 1.0)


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


def _norm_clave(txt: Any) -> str:
    return " ".join(str(txt or "").upper().split())


def _dibujar_encabezado_stp(page: pymupdf.Page, logo_bytes: Optional[bytes], proyecto_nombre: str, seccion: str) -> None:
    page.draw_rect(pymupdf.Rect(28, 24, PAGE_W - 28, 60), fill=AZUL_STP, color=None)
    page.draw_rect(pymupdf.Rect(28, 58, PAGE_W - 28, 61), fill=DORADO_CATDIC, color=None)
    if logo_bytes:
        page.draw_rect(pymupdf.Rect(34, 28, 92, 54), fill=BLANCO, color=None)
        page.insert_image(pymupdf.Rect(36, 29, 90, 53), stream=logo_bytes, keep_proportion=True)
        x_txt = 100
    else:
        x_txt = 36
    escribir_texto_ajustado(
        page, pymupdf.Rect(x_txt, 28, PAGE_W - 160, 42),
        f"PROYECTO: {limpiar_texto(proyecto_nombre)}",
        fontsize=9.2, bold=True, color=BLANCO,
    )
    escribir_texto_ajustado(
        page, pymupdf.Rect(x_txt, 42, PAGE_W - 160, 55),
        f"INFORME DE SUPERVISIÓN TÉCNICA PRIVADA (STP-MIVED) · {seccion}",
        fontsize=7.3, color=(0.86, 0.90, 0.96),
    )
    escribir_texto_ajustado(
        page, pymupdf.Rect(PAGE_W - 156, 36, PAGE_W - 36, 52),
        f"Fecha: {fecha_hoy_ddmmaaaa()}",
        fontsize=7.6, bold=True, color=(0.98, 0.88, 0.56), align=pymupdf.TEXT_ALIGN_RIGHT,
    )


def _cargar_datos_stp(
    proyecto_id: str,
    *,
    paquete_v3_id: Optional[str] = None,
    visita_id: Optional[str] = None,
) -> Dict[str, Any]:
    conn = get_connection()
    try:
        proy_row = conn.execute("SELECT * FROM proyectos WHERE id = ?", (proyecto_id,)).fetchone()
        if proy_row is None:
            raise LookupError(f"Proyecto '{proyecto_id}' no encontrado.")
        proyecto = {k: proy_row[k] for k in proy_row.keys()}

        # Índice de diseño confirmado de la obra (solo para cruce Planos vs Obra, sin adivinar)
        diseno_por_clave: Dict[Tuple[str, str], Dict[str, Any]] = {}
        diseno_por_id: Dict[str, Dict[str, Any]] = {}
        for dr in conn.execute(
            """SELECT uid, id_elemento, tipo_elemento, nivel_rango, ejes, datos_diseno_json
               FROM elementos_diseno WHERE proyecto_id = ?""",
            (proyecto_id,),
        ).fetchall():
            dd = {k: dr[k] for k in dr.keys()}
            dd["datos"] = _json_seguro(dd.get("datos_diseno_json"), {})
            id_k = _norm_clave(dd.get("id_elemento"))
            tp_k = _norm_clave(dd.get("tipo_elemento"))
            if id_k:
                diseno_por_clave[(tp_k, id_k)] = dd
                diseno_por_id.setdefault(id_k, dd)

        origen = "campo_nube"
        visita_info: Dict[str, Any] = {}
        plantas: List[Dict[str, Any]] = []
        elementos: List[Dict[str, Any]] = []
        fotos_locales: List[str] = []
        fotos_storage: List[str] = []

        # Caso A: paquete de CATDIC Campo (Nube)
        if paquete_v3_id or (not visita_id and _tabla_existe(conn, "campo_paquetes_v3")):
            paq_row = None
            if paquete_v3_id:
                paq_row = conn.execute(
                    """SELECT id, id_cliente, version_paquete, modo, fecha_visita, nombre_visita,
                              total_elementos, total_fotos, recibido_en
                       FROM campo_paquetes_v3 WHERE id = ? AND proyecto_id = ?""",
                    (paquete_v3_id, proyecto_id),
                ).fetchone()
            else:
                paq_row = conn.execute(
                    """SELECT id, id_cliente, version_paquete, modo, fecha_visita, nombre_visita,
                              total_elementos, total_fotos, recibido_en
                       FROM campo_paquetes_v3
                       WHERE proyecto_id = ? AND modo = 'supervision'
                       ORDER BY version_paquete DESC, recibido_en DESC LIMIT 1""",
                    (proyecto_id,),
                ).fetchone()

            if paq_row is not None:
                paq = {k: (paq_row[k].isoformat() if hasattr(paq_row[k], "isoformat") else paq_row[k]) for k in paq_row.keys()}
                visita_info = {
                    "id": paq["id"],
                    "visita_id_bd": None,
                    "nombre": paq.get("nombre_visita") or "Visita de Supervisión",
                    "fecha": paq.get("fecha_visita"),
                    "clase": "Parcial",
                    "numero": paq.get("version_paquete"),
                    "modo": paq.get("modo") or "supervision",
                }
                if _tabla_existe(conn, "plantas"):
                    for pr in conn.execute(
                        "SELECT nombre, nivel, storage_path_marcada, storage_path_original FROM plantas WHERE paquete_v3_id = ?",
                        (paq["id"],),
                    ).fetchall():
                        pd = {k: pr[k] for k in pr.keys()}
                        rp = str(pd.get("storage_path_marcada") or pd.get("storage_path_original") or "").strip()
                        if rp:
                            fotos_storage.append(rp)
                        plantas.append(pd)

                fotos_por_el: Dict[str, List[Dict[str, Any]]] = {}
                if _tabla_existe(conn, "fotos_elemento"):
                    for fr in conn.execute(
                        """SELECT f.elemento_id, f.numero_global, f.storage_path, f.hora_toma
                           FROM fotos_elemento f
                           JOIN elementos_campo e ON e.id = f.elemento_id
                           WHERE e.paquete_v3_id = ?
                           ORDER BY f.numero_global ASC, f.orden_en_elemento ASC""",
                        (paq["id"],),
                    ).fetchall():
                        fotos_por_el.setdefault(str(fr["elemento_id"]), []).append({k: fr[k] for k in fr.keys()})

                for er in conn.execute(
                    """SELECT id, orden, tipo, codigo, nivel, ejes_texto, estado,
                              mediciones, dimensiones_json, armado_obra_json, descripcion
                       FROM elementos_campo WHERE paquete_v3_id = ? ORDER BY orden ASC""",
                    (paq["id"],),
                ).fetchall():
                    ed = {k: (str(er[k]) if k == "id" else er[k]) for k in er.keys()}
                    armado = _json_seguro(ed.get("armado_obra_json"), {})
                    dims = _json_seguro(ed.get("dimensiones_json"), {})
                    f_el = fotos_por_el.get(ed["id"], [])
                    for f in f_el[:4]:
                        sp = str(f.get("storage_path") or "").strip()
                        if sp:
                            fotos_storage.append(sp)
                    id_k = _norm_clave(ed.get("codigo"))
                    tp_k = _norm_clave(ed.get("tipo"))
                    dis = diseno_por_clave.get((tp_k, id_k)) or (diseno_por_id.get(id_k) if id_k else None)
                    elementos.append({
                        "orden": ed.get("orden") or len(elementos) + 1,
                        "tipo": limpiar_opcional(ed.get("tipo")) or "ELEMENTO",
                        "codigo": limpiar_opcional(ed.get("codigo")) or f"#{ed.get('orden', '?')}",
                        "nivel": limpiar_opcional(ed.get("nivel")),
                        "ejes": limpiar_opcional(ed.get("ejes_texto")),
                        "estado": limpiar_opcional(ed.get("estado")) or "Observación",
                        "mediciones": limpiar_opcional(ed.get("mediciones")),
                        "dimensiones": dims,
                        "armado_obra": armado,
                        "descripcion": limpiar_opcional(ed.get("descripcion")),
                        "diseno": dis,
                        "fotos_storage": [str(f.get("storage_path") or "") for f in f_el[:4] if f.get("storage_path")],
                        "fotos_locales": [],
                    })

        # Caso B: visita clásica en `visitas` + `elementos_visita`
        if not visita_info:
            origen = "visitas_bd"
            if visita_id:
                v_row = conn.execute(
                    "SELECT * FROM visitas WHERE id = ? AND proyecto_id = ?",
                    (visita_id, proyecto_id),
                ).fetchone()
            else:
                v_row = conn.execute(
                    "SELECT * FROM visitas WHERE proyecto_id = ? ORDER BY fecha_visita DESC, numero DESC LIMIT 1",
                    (proyecto_id,),
                ).fetchone()
            if v_row is None:
                raise ValueError("Esta obra no tiene visitas de supervisión cargadas (ni en Campo Nube ni en Visitas).")
            vd = {k: v_row[k] for k in v_row.keys()}
            visita_info = {
                "id": vd["id"],
                "visita_id_bd": vd["id"],
                "nombre": vd.get("nombre_carpeta") or f"Visita #{vd.get('numero', '?')}",
                "fecha": vd.get("fecha_visita"),
                "clase": vd.get("clase") or "Parcial",
                "numero": vd.get("numero"),
                "modo": "supervision",
            }
            cache_raiz = lector_visita.obtener_cache_raiz()
            for ev in conn.execute(
                """SELECT uid, orden_en_log, etiqueta_original, id_elemento, tipo_elemento,
                          nivel, ejes, fotos_json, medidas_acero_campo_json, elemento_diseno_uid
                   FROM elementos_visita WHERE visita_id = ? ORDER BY orden_en_log ASC""",
                (vd["id"],),
            ).fetchall():
                evd = {k: ev[k] for k in ev.keys()}
                med_c = _json_seguro(evd.get("medidas_acero_campo_json"), {})
                fotos_j = _json_seguro(evd.get("fotos_json"), [])
                rutas_loc = [str(cache_raiz / f["cache"]) for f in fotos_j[:4] if isinstance(f, dict) and f.get("cache")]
                fotos_locales.extend(rutas_loc)
                id_k = _norm_clave(evd.get("id_elemento"))
                tp_k = _norm_clave(evd.get("tipo_elemento"))
                dis = diseno_por_clave.get((tp_k, id_k)) or (diseno_por_id.get(id_k) if id_k else None)
                elementos.append({
                    "orden": evd.get("orden_en_log") or len(elementos) + 1,
                    "tipo": limpiar_opcional(evd.get("tipo_elemento")) or "ELEMENTO",
                    "codigo": limpiar_opcional(evd.get("id_elemento")) or limpiar_opcional(evd.get("etiqueta_original")) or "?",
                    "nivel": limpiar_opcional(evd.get("nivel")),
                    "ejes": limpiar_opcional(evd.get("ejes")),
                    "estado": limpiar_opcional(med_c.get("estado_campo")) or "Observación",
                    "mediciones": "",
                    "dimensiones": {},
                    "armado_obra": {"textos": med_c.get("obra") or {}, "medidas_acero": {k: v for k, v in med_c.items() if len(k) == 1}},
                    "descripcion": limpiar_opcional(evd.get("etiqueta_original")),
                    "diseno": dis,
                    "fotos_storage": [],
                    "fotos_locales": rutas_loc,
                })

        if not elementos:
            raise ValueError("La visita seleccionada no contiene elementos registrados.")

        return {
            "origen": origen,
            "proyecto": proyecto,
            "visita": visita_info,
            "plantas": plantas,
            "elementos": elementos,
            "fotos_storage": fotos_storage,
            "fotos_locales": fotos_locales,
        }
    finally:
        conn.close()


def _cabecera_faltantes(proyecto: Dict[str, Any]) -> List[str]:
    mapa = [
        ("no_solicitud", "No. Solicitud"),
        ("no_licencia", "No. Licencia"),
        ("direccion_obra", "Dirección de Obra"),
        ("provincia", "Provincia"),
        ("sector", "Sector"),
        ("residente_obra", "Residente de Obra"),
    ]
    return [lbl for k, lbl in mapa if not limpiar_opcional(proyecto.get(k))]


def _filas_comparativas(el: Dict[str, Any]) -> List[Tuple[str, str, str]]:
    """Arma filas (Concepto, PLANOS, OBRA) sin inventar ningún valor."""
    dis = (el.get("diseno") or {}).get("datos") or {}
    arm = el.get("armado_obra") if isinstance(el.get("armado_obra"), dict) else {}
    textos_o = arm.get("textos") if isinstance(arm.get("textos"), dict) else {}
    meds_o = arm.get("medidas_acero") if isinstance(arm.get("medidas_acero"), dict) else {}

    def _p(claves: Tuple[str, ...]) -> str:
        for k in claves:
            v = limpiar_opcional(dis.get(k))
            if v:
                return v
        return PENDIENTE

    def _o(letras: Tuple[str, ...], fallback: str = "") -> str:
        vals = []
        for l in letras:
            if l in meds_o and str(meds_o[l]).strip():
                vals.append(f"{meds_o[l]} m (acero)")
            elif l in textos_o and str(textos_o[l]).strip():
                vals.append(limpiar_opcional(textos_o[l]))
        if vals:
            return " / ".join(vals)
        if fallback:
            return fallback
        if str(el.get("estado") or "").strip().lower() == "conforme" and dis:
            return "Conforme en obra (según campo)"
        return PENDIENTE

    dim_plano = " x ".join(p for p in (limpiar_opcional(dis.get("b_m")), limpiar_opcional(dis.get("h_m")), limpiar_opcional(dis.get("espesor_m"))) if p) or PENDIENTE
    dim_obra = _o(("b", "c", "d"), fallback=limpiar_opcional(el.get("mediciones")))

    return [
        ("Resistencia f'c", _p(("fc", "resistencia")), _o(("a", "b"))),
        ("Dimensiones / Espesor", dim_plano, dim_obra),
        ("Acero longitudinal / Malla", _p(("acero_longitudinal", "as_vertical", "barras_top", "barras_bot")), _o(("h", "i", "j", "k", "m", "n"))),
        ("Estribos / Acero transversal", _p(("estribos", "as_horizontal")), _o(("f", "g", "h"))),
        ("Estado / Nota en obra", "Según planos vigentes" if dis else PENDIENTE, f"{limpiar_texto(el.get('estado'))}" + (f" · {el['descripcion']}" if el.get("descripcion") else "")),
    ]


def generar_informe_stp_campo_pdf(
    proyecto_id: str,
    *,
    paquete_v3_id: Optional[str] = None,
    visita_id: Optional[str] = None,
    usuario: Optional[str] = None,
    subir_nube: bool = True,
    descargador_imagenes: Optional[Callable[..., Dict[str, Tuple[bytes, int, int]]]] = None,
) -> Dict[str, Any]:
    """Genera un PDF formato STP-MIVED desde una visita de Campo Nube o Visita BD y lo guarda en `informes_nube`."""
    datos = _cargar_datos_stp(proyecto_id, paquete_v3_id=paquete_v3_id, visita_id=visita_id)
    proyecto = datos["proyecto"]
    visita = datos["visita"]
    plantas = datos["plantas"]
    elementos = datos["elementos"]

    fetch_fn = descargador_imagenes or descargar_imagenes_storage
    imgs_storage = fetch_fn(datos["fotos_storage"], bucket=informes_nube.BUCKET_CAMPO, max_lado=1000, calidad=72)
    imgs_locales = cargar_imagenes_locales(datos["fotos_locales"], max_lado=1000, calidad=72)
    imagenes = {**imgs_locales, **imgs_storage}
    logo_bytes = cargar_logo_bytes()

    faltantes_cab = _cabecera_faltantes(proyecto)
    con_diseno = sum(1 for e in elementos if e.get("diseno"))
    conformes = sum(1 for e in elementos if str(e.get("estado") or "").strip().lower() == "conforme")
    con_obs = [e for e in elementos if str(e.get("estado") or "").strip().lower() != "conforme" or limpiar_opcional(e.get("descripcion"))]
    es_preliminar = bool(faltantes_cab) or (con_diseno < len(elementos)) or any(str(e.get("estado") or "").strip().lower() == "pendiente" for e in elementos)

    doc = pymupdf.open()
    try:
        # ---------- PÁGINA 1: PORTADA STP-MIVED ----------
        p1 = doc.new_page(width=PAGE_W, height=PAGE_H)
        p1.draw_rect(pymupdf.Rect(24, 24, PAGE_W - 24, PAGE_H - 24), color=AZUL_STP, width=1.6)
        p1.draw_rect(pymupdf.Rect(24, 24, PAGE_W - 24, 108), fill=AZUL_STP, color=None)
        p1.draw_rect(pymupdf.Rect(24, 108, PAGE_W - 24, 114), fill=DORADO_CATDIC, color=None)

        if logo_bytes:
            p1.draw_rect(pymupdf.Rect(42, 36, 134, 96), fill=BLANCO, color=None)
            p1.insert_image(pymupdf.Rect(46, 40, 130, 92), stream=logo_bytes, keep_proportion=True)
            x_h = 148
        else:
            x_h = 42
        escribir_texto_ajustado(
            p1, pymupdf.Rect(x_h, 40, PAGE_W - 40, 68),
            "INFORME DE SUPERVISIÓN TÉCNICA PRIVADA",
            fontsize=14.5, bold=True, color=BLANCO,
        )
        escribir_texto_ajustado(
            p1, pymupdf.Rect(x_h, 68, PAGE_W - 40, 96),
            "FORMATO STP-MIVED · INSPECCIÓN DE ELEMENTOS ESTRUCTURALES EN OBRA",
            fontsize=9.0, bold=True, color=(0.98, 0.88, 0.56),
        )

        y = 136.0
        if es_preliminar:
            p1.draw_rect(pymupdf.Rect(48, y, PAGE_W - 48, y + 28), fill=AMBAR_BG, color=DORADO_CATDIC, width=0.9)
            escribir_texto_ajustado(
                p1, pymupdf.Rect(56, y + 8, PAGE_W - 56, y + 24),
                "BORRADOR / PRELIMINAR - CONTIENE DATOS DE CABECERA O DISEÑO PENDIENTES DE VERIFICAR",
                fontsize=8.2, bold=True, color=AMBAR_TX, align=pymupdf.TEXT_ALIGN_CENTER,
            )
            y += 40.0

        escribir_texto_ajustado(
            p1, pymupdf.Rect(48, y, PAGE_W - 48, y + 48),
            limpiar_texto(proyecto.get("nombre")),
            fontsize=20.0, bold=True, color=AZUL_STP, align=pymupdf.TEXT_ALIGN_CENTER,
        )
        y += 50.0
        escribir_texto_ajustado(
            p1, pymupdf.Rect(48, y, PAGE_W - 48, y + 24),
            f"Visita: {limpiar_texto(visita.get('nombre'))}  ·  Fecha: {fmt_fecha_ddmmaaaa(visita.get('fecha'))}",
            fontsize=11.0, bold=True, color=AZUL_MEDIO, align=pymupdf.TEXT_ALIGN_CENTER,
        )
        y += 34.0

        # Ficha oficial MIVED en portada
        ficha_portada = [
            ("PROYECTO:", limpiar_texto(proyecto.get("nombre"))),
            ("CLIENTE / PROPIETARIO:", limpiar_texto(proyecto.get("cliente"))),
            ("NO. DE SOLICITUD:", limpiar_texto(proyecto.get("no_solicitud"))),
            ("NO. DE LICENCIA MIVED:", limpiar_texto(proyecto.get("no_licencia"))),
            ("DIRECCIÓN DE LA OBRA:", limpiar_texto(proyecto.get("direccion_obra"))),
            ("PROVINCIA / SECTOR:", f"{limpiar_texto(proyecto.get('provincia'))} / {limpiar_texto(proyecto.get('sector'))}"),
            ("INGENIERO RESIDENTE:", limpiar_texto(proyecto.get("residente_obra"))),
            ("CLASE DE INSPECCIÓN:", limpiar_texto(visita.get("clase"), defecto="Parcial")),
            ("FECHA DE VISITA:", fmt_fecha_ddmmaaaa(visita.get("fecha"))),
            ("ELEMENTOS INSPECCIONADOS:", f"{len(elementos)} elementos ({conformes} conformes · {len(elementos) - conformes} pendientes/observación)"),
            ("FECHA DE EMISIÓN:", fecha_hoy_ddmmaaaa()),
        ]
        for idx, (k, v) in enumerate(ficha_portada):
            h_f = 24.0
            p1.draw_rect(pymupdf.Rect(48, y, 224, y + h_f), fill=AZUL_SUAVE, color=GRIS_BORDE, width=0.5)
            p1.draw_rect(pymupdf.Rect(224, y, PAGE_W - 48, y + h_f), fill=BLANCO if idx % 2 else GRIS_FONDO, color=GRIS_BORDE, width=0.5)
            escribir_texto_ajustado(p1, pymupdf.Rect(56, y + 7, 220, y + 20), k, fontsize=8.3, bold=True, color=AZUL_STP)
            c_val = AMBAR_TX if v == PENDIENTE else GRIS_TEXTO
            escribir_texto_ajustado(p1, pymupdf.Rect(232, y + 7, PAGE_W - 56, y + 20), v, fontsize=8.5, bold=(v != PENDIENTE), color=c_val)
            y += h_f

        # ---------- PÁGINA 2: HOJA DE INSPECCIÓN Y OBSERVACIONES ----------
        p2 = doc.new_page(width=PAGE_W, height=PAGE_H)
        _dibujar_encabezado_stp(p2, logo_bytes, proyecto.get("nombre"), "HOJA DE INSPECCIÓN")
        y = 74.0

        # KPIs rápidos
        kpis = [
            ("ELEMENTOS", str(len(elementos)), AZUL_STP),
            ("CONFORMES", str(conformes), VERDE_OK_TX),
            ("PEND. / OBS.", str(len(elementos) - conformes), ROJO_OBS_TX if (len(elementos) - conformes) else VERDE_OK_TX),
            ("CON DISEÑO", f"{con_diseno}/{len(elementos)}", AZUL_MEDIO),
        ]
        kw = (PAGE_W - 56 - 24) / 4.0
        for idx, (kl, kv, kc) in enumerate(kpis):
            kx = 28 + idx * (kw + 8)
            p2.draw_rect(pymupdf.Rect(kx, y, kx + kw, y + 48), fill=GRIS_FONDO, color=GRIS_BORDE, width=0.6)
            escribir_texto_ajustado(p2, pymupdf.Rect(kx + 6, y + 6, kx + kw - 6, y + 18), kl, fontsize=7.2, bold=True, color=GRIS_SUAVE, align=pymupdf.TEXT_ALIGN_CENTER)
            escribir_texto_ajustado(p2, pymupdf.Rect(kx + 6, y + 20, kx + kw - 6, y + 42), kv, fontsize=15.0, bold=True, color=kc, align=pymupdf.TEXT_ALIGN_CENTER)
        y += 60.0

        # Tabla resumen de elementos inspeccionados
        p2.draw_rect(pymupdf.Rect(28, y, PAGE_W - 28, y + 18), fill=AZUL_STP, color=None)
        escribir_texto_ajustado(p2, pymupdf.Rect(36, y + 4, PAGE_W - 36, y + 16), "RESUMEN DE ELEMENTOS INSPECCIONADOS EN OBRA", fontsize=8.5, bold=True, color=BLANCO)
        y += 20.0

        cols_s = [(28, 24, "#"), (52, 82, "Tipo"), (134, 92, "ID / Código"), (226, 56, "Nivel"), (282, 66, "Estado"), (348, 236, "Observaciones / Armado en obra")]
        p2.draw_rect(pymupdf.Rect(28, y, PAGE_W - 28, y + 17), fill=AZUL_SUAVE, color=AZUL_STP, width=0.5)
        for cx, cw, lbl in cols_s:
            escribir_texto_ajustado(p2, pymupdf.Rect(cx + 3, y + 4, cx + cw - 3, y + 15), lbl, fontsize=7.4, bold=True, color=AZUL_STP)
        y += 17.0

        for idx, el in enumerate(elementos, 1):
            nota_txt = limpiar_opcional(el.get("descripcion")) or "-"
            vals = [str(el["orden"]), el["tipo"], el["codigo"], el["nivel"] or "-", el["estado"], nota_txt]
            ln_c = max(len(wrap_lineas(nota_txt, 228, fontsize=7.2)), len(wrap_lineas(el["codigo"], 86, fontsize=7.2)))
            h_r = max(16.0, min(40.0, 6.0 + ln_c * 9.2))
            if y + h_r > PAGE_H - 130:
                p2 = doc.new_page(width=PAGE_W, height=PAGE_H)
                _dibujar_encabezado_stp(p2, logo_bytes, proyecto.get("nombre"), "HOJA DE INSPECCIÓN (CONT.)")
                y = 74.0
                p2.draw_rect(pymupdf.Rect(28, y, PAGE_W - 28, y + 17), fill=AZUL_SUAVE, color=AZUL_STP, width=0.5)
                for cx, cw, lbl in cols_s:
                    escribir_texto_ajustado(p2, pymupdf.Rect(cx + 3, y + 4, cx + cw - 3, y + 15), lbl, fontsize=7.4, bold=True, color=AZUL_STP)
                y += 17.0
            es_conf = el["estado"].strip().lower() == "conforme"
            bg = BLANCO if idx % 2 else GRIS_FONDO
            p2.draw_rect(pymupdf.Rect(28, y, PAGE_W - 28, y + h_r), fill=bg, color=GRIS_BORDE, width=0.35)
            for c_i, ((cx, cw, _), val) in enumerate(zip(cols_s, vals)):
                col_t = VERDE_OK_TX if (c_i == 4 and es_conf) else (ROJO_OBS_TX if c_i == 4 else GRIS_TEXTO)
                escribir_texto_ajustado(p2, pymupdf.Rect(cx + 3, y + 3, cx + cw - 3, y + h_r - 2), val, fontsize=7.2, bold=(c_i == 4), color=col_t)
            y += h_r

        # Bloque de datos faltantes / observaciones generales
        if faltantes_cab or con_diseno < len(elementos):
            y += 12.0
            notas_p = []
            if faltantes_cab:
                notas_p.append(f"Cabecera MIVED pendiente de completar: {', '.join(faltantes_cab)}.")
            if con_diseno < len(elementos):
                notas_p.append(f"{len(elementos) - con_diseno} de {len(elementos)} elemento(s) sin ficha de diseño vinculada en la obra (columna PLANOS marcada '{PENDIENTE}').")
            h_np = 20 + len(notas_p) * 14
            if y + h_np > PAGE_H - 46:
                p2 = doc.new_page(width=PAGE_W, height=PAGE_H)
                _dibujar_encabezado_stp(p2, logo_bytes, proyecto.get("nombre"), "PENDIENTES DE VERIFICACIÓN")
                y = 74.0
            p2.draw_rect(pymupdf.Rect(28, y, PAGE_W - 28, y + h_np), fill=AMBAR_BG, color=DORADO_CATDIC, width=0.6)
            escribir_texto_ajustado(p2, pymupdf.Rect(36, y + 4, PAGE_W - 36, y + 16), "DATOS PENDIENTES DE VERIFICAR:", fontsize=7.8, bold=True, color=AMBAR_TX)
            ny = y + 18
            for np_t in notas_p:
                escribir_texto_ajustado(p2, pymupdf.Rect(40, ny, PAGE_W - 36, ny + 13), f"- {np_t}", fontsize=7.6, color=AMBAR_TX)
                ny += 13.5

        # ---------- PLANTA MARCADA (SI EXISTE) ----------
        for pl in plantas:
            rp = str(pl.get("storage_path_marcada") or pl.get("storage_path_original") or "").strip()
            if rp not in imagenes:
                continue
            pp = doc.new_page(width=PAGE_W, height=PAGE_H)
            _dibujar_encabezado_stp(pp, logo_bytes, proyecto.get("nombre"), "LOCALIZACIÓN EN PLANTA")
            pp.draw_rect(pymupdf.Rect(28, 70, PAGE_W - 28, 88), fill=AZUL_STP, color=None)
            escribir_texto_ajustado(pp, pymupdf.Rect(36, 74, PAGE_W - 36, 86), f"PLANTA CON RUTA DE INSPECCIÓN - {limpiar_texto(visita.get('nombre'))}", fontsize=8.4, bold=True, color=BLANCO)
            fb, fw, fh = imagenes[rp]
            insertar_imagen_ajustada(pp, pymupdf.Rect(28, 94, PAGE_W - 28, PAGE_H - 50), fb, fw, fh, borde_color=AZUL_STP, fondo=GRIS_FONDO)

        # ---------- FICHAS COMPARATIVAS + FOTOGRÁFICAS POR ELEMENTO (2 POR PÁGINA) ----------
        for i in range(0, len(elementos), 2):
            pf = doc.new_page(width=PAGE_W, height=PAGE_H)
            _dibujar_encabezado_stp(pf, logo_bytes, proyecto.get("nombre"), "COMPARATIVA PLANOS VS. OBRA")
            for slot, el in enumerate(elementos[i : i + 2]):
                y_top = 70.0 + slot * 340.0
                alto = 330.0
                x0, x1 = 28.0, PAGE_W - 28.0
                pf.draw_rect(pymupdf.Rect(x0, y_top, x1, y_top + alto), fill=BLANCO, color=AZUL_STP, width=0.9)
                # Barra título del elemento
                pf.draw_rect(pymupdf.Rect(x0, y_top, x1, y_top + 24), fill=AZUL_STP, color=None)
                escribir_texto_ajustado(
                    pf, pymupdf.Rect(x0 + 8, y_top + 6, x0 + 380, y_top + 20),
                    f"ELEMENTO #{el['orden']} · {el['tipo'].upper()} - {el['codigo']}  (Nivel: {el['nivel'] or PENDIENTE} | Ejes: {el['ejes'] or PENDIENTE})",
                    fontsize=8.3, bold=True, color=BLANCO,
                )
                es_conf = el["estado"].strip().lower() == "conforme"
                pill_r = pymupdf.Rect(x1 - 92, y_top + 4, x1 - 6, y_top + 20)
                pf.draw_rect(pill_r, fill=VERDE_OK_BG if es_conf else ROJO_OBS_BG, color=None)
                escribir_texto_ajustado(
                    pf, pymupdf.Rect(pill_r.x0 + 2, pill_r.y0 + 3, pill_r.x1 - 2, pill_r.y1 - 2),
                    el["estado"].upper(), fontsize=7.2, bold=True, color=VERDE_OK_TX if es_conf else ROJO_OBS_TX, align=pymupdf.TEXT_ALIGN_CENTER,
                )

                # Tabla comparativa arriba (compacta)
                ty = y_top + 28.0
                pf.draw_rect(pymupdf.Rect(x0 + 6, ty, x1 - 6, ty + 14), fill=AZUL_SUAVE, color=GRIS_BORDE, width=0.4)
                escribir_texto_ajustado(pf, pymupdf.Rect(x0 + 10, ty + 3, x0 + 142, ty + 13), "CONCEPTO", fontsize=7.0, bold=True, color=AZUL_STP)
                escribir_texto_ajustado(pf, pymupdf.Rect(x0 + 146, ty + 3, x0 + 340, ty + 13), "PLANOS (DISEÑO)", fontsize=7.0, bold=True, color=AZUL_STP)
                escribir_texto_ajustado(pf, pymupdf.Rect(x0 + 344, ty + 3, x1 - 10, ty + 13), "OBRA (INSPECCIÓN)", fontsize=7.0, bold=True, color=AZUL_STP)
                ty += 14.0
                for idx_c, (conc, val_p, val_o) in enumerate(_filas_comparativas(el)):
                    h_c = 18.0 if idx_c < 4 else 24.0
                    pf.draw_rect(pymupdf.Rect(x0 + 6, ty, x1 - 6, ty + h_c), fill=BLANCO if idx_c % 2 else GRIS_FONDO, color=GRIS_BORDE, width=0.35)
                    escribir_texto_ajustado(pf, pymupdf.Rect(x0 + 10, ty + 3, x0 + 142, ty + h_c - 2), conc, fontsize=7.0, bold=True, color=AZUL_STP)
                    escribir_texto_ajustado(pf, pymupdf.Rect(x0 + 146, ty + 3, x0 + 340, ty + h_c - 2), val_p, fontsize=7.0, color=AMBAR_TX if val_p == PENDIENTE else GRIS_TEXTO)
                    escribir_texto_ajustado(pf, pymupdf.Rect(x0 + 344, ty + 3, x1 - 10, ty + h_c - 2), val_o, fontsize=7.0, color=AMBAR_TX if val_o == PENDIENTE else GRIS_TEXTO)
                    ty += h_c

                # Tira fotográfica inferior (hasta 4 fotos reales del elemento)
                fy0 = ty + 5.0
                fy1 = y_top + alto - 6.0
                rutas_el = el["fotos_storage"] or el["fotos_locales"]
                fotos_ok = [imagenes[r] for r in rutas_el[:4] if r in imagenes]
                f_area = pymupdf.Rect(x0 + 6, fy0, x1 - 6, fy1)
                if not fotos_ok:
                    pf.draw_rect(f_area, fill=GRIS_FONDO, color=GRIS_BORDE, width=0.4)
                    escribir_texto_ajustado(
                        pf, pymupdf.Rect(f_area.x0, f_area.y0 + f_area.height / 2 - 8, f_area.x1, f_area.y0 + f_area.height / 2 + 8),
                        "Sin fotografía disponible para este elemento.", fontsize=7.6, color=GRIS_SUAVE, align=pymupdf.TEXT_ALIGN_CENTER,
                    )
                else:
                    n = len(fotos_ok)
                    gap = 5.0
                    cw = (f_area.width - gap * (n - 1)) / n
                    for fi, (fb, fw, fh) in enumerate(fotos_ok):
                        rx = f_area.x0 + fi * (cw + gap)
                        insertar_imagen_ajustada(pf, pymupdf.Rect(rx, f_area.y0, rx + cw, f_area.y1), fb, fw, fh, borde_color=GRIS_BORDE, fondo=GRIS_FONDO)

        # ---------- HOJA FINAL: FIRMAS EN BLANCO ----------
        p_fin = doc.new_page(width=PAGE_W, height=PAGE_H)
        _dibujar_encabezado_stp(p_fin, logo_bytes, proyecto.get("nombre"), "CIERRE DE INSPECCIÓN Y FIRMAS")
        y = 84.0
        p_fin.draw_rect(pymupdf.Rect(28, y, PAGE_W - 28, y + 18), fill=AZUL_STP, color=None)
        escribir_texto_ajustado(p_fin, pymupdf.Rect(36, y + 4, PAGE_W - 36, y + 16), "OBSERVACIONES FINALES DE LA VISITA", fontsize=8.5, bold=True, color=BLANCO)
        y += 26.0
        resumen_obs = [
            f"Visita inspeccionada: {limpiar_texto(visita.get('nombre'))} ({fmt_fecha_ddmmaaaa(visita.get('fecha'))}).",
            f"Total de elementos inspeccionados: {len(elementos)} ({conformes} conformes, {len(elementos) - conformes} con observaciones o pendientes).",
            "Las verificaciones registradas corresponden exclusivamente a los elementos visibles e inspeccionados durante la visita.",
        ]
        if con_obs:
            for eo in con_obs[:8]:
                resumen_obs.append(f"Elemento {eo['tipo']} {eo['codigo']} ({eo['estado']}): {eo['descripcion'] or 'revisar en obra'}.")
        for ln in resumen_obs:
            h_l = max(16.0, len(wrap_lineas(ln, PAGE_W - 76, fontsize=8.3)) * 11.0 + 3)
            escribir_texto_ajustado(p_fin, pymupdf.Rect(36, y, PAGE_W - 36, y + h_l), f"- {ln}", fontsize=8.3, color=GRIS_TEXTO)
            y += h_l + 3.0

        dibujar_bloque_firmas(
            p_fin,
            max(y + 36, PAGE_H - 185),
            "SUPERVISOR TÉCNICO PRIVADO (STP)",
            "CATDIC · Firma y CODIA (firma en blanco)",
            "INGENIERO RESIDENTE DE OBRA",
            limpiar_texto(proyecto.get("residente_obra"), defecto="Nombre, Firma y CODIA"),
            AZUL_STP,
        )

        enumerar_paginas(
            doc,
            f"PROYECTO {limpiar_texto(proyecto.get('nombre')).upper()} · STP-MIVED",
            omitir_portada=True,
        )
        total_paginas = len(doc)
        pdf_bytes = doc.tobytes(garbage=3, deflate=True)
    finally:
        doc.close()

    proy_nom = limpiar_texto(proyecto.get("nombre"), defecto=proyecto_id)
    vis_nom = limpiar_texto(visita.get("nombre"), defecto="Visita")
    fecha_slug = fmt_fecha_ddmmaaaa(visita.get("fecha")).replace("/", "-")
    suf_pre = " - PRELIMINAR" if es_preliminar else ""
    nombre_archivo = f"{proy_nom} - STP - {vis_nom} - {fecha_slug}{suf_pre}.pdf"
    codigo_inf = f"STP-{proyecto_id}-{visita['id']}"
    estado_inf = "Preliminar" if es_preliminar else "Generado"

    registro = informes_nube.registrar_informe_nube(
        proyecto_id=proyecto_id,
        tipo_informe="STP-MIVED",
        codigo_informe=codigo_inf,
        pdf_bytes=pdf_bytes,
        nombre_archivo=nombre_archivo,
        visita_id=visita.get("visita_id_bd"),
        estado=estado_inf,
        usuario=usuario or usuario_auditoria(),
        subir_nube=subir_nube,
    )
    return {
        "ok": True,
        "informe": registro,
        "resumen": {
            "visita": vis_nom,
            "origen": datos["origen"],
            "elementos": len(elementos),
            "conformes": conformes,
            "con_diseno": con_diseno,
            "preliminar": es_preliminar,
            "faltantes_cabecera": faltantes_cab,
            "paginas": total_paginas,
            "bytes": len(pdf_bytes),
        },
    }
