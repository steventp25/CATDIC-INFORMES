# BACKEND/generators/pdf_base.py
# Utilidades compartidas de renderizado PDF liviano con PyMuPDF (sin Chromium, ~15 MB RAM).
# Cumple reglas de informes CATDIC: fechas DD/MM/AAAA, fotos <=1000 px JPG 72, firmas siempre en blanco,
# y cero datos inventados ("pendiente de verificar").
from __future__ import annotations

import io
import re
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Tuple

import pymupdf
from PIL import Image, ImageOps

import informes_nube

PENDIENTE = "pendiente de verificar"
PAGE_W = 612.0   # Carta 8.5 in
PAGE_H = 792.0   # Carta 11.0 in

RUTA_LOGO_CATDIC = Path(__file__).resolve().parent.parent.parent / "FRONTEND" / "img" / "logo-catdic.jpg"


def limpiar_texto(val: Any, defecto: str = PENDIENTE) -> str:
    """Normaliza caracteres para fuentes estándar PDF (sin cuadros vacíos) y aplica Regla de Oro #1."""
    if val is None:
        return defecto
    txt = str(val).strip()
    if not txt:
        return defecto
    # Reemplazos tipográficos seguros para Helvetica (WinAnsi / Latin-1)
    reemplazos = {
        "∅": "Ø",
        "ø": "Ø",
        "“": '"',
        "”": '"',
        "‘": "'",
        "’": "'",
        "–": "-",
        "—": "-",
        "•": "-",
        "\u00a0": " ",
        "\r\n": "\n",
        "\r": "\n",
        "²": "2",
        "³": "3",
        "≤": "<=",
        "≥": ">=",
        "≠": "!=",
        "→": "->",
        "↔": "<->",
    }
    for k, v in reemplazos.items():
        txt = txt.replace(k, v)
    # Limpiar caracteres fuera de Latin-1 para evitar fallos en fuentes base
    txt = txt.encode("latin-1", "replace").decode("latin-1")
    return txt.strip() or defecto


def limpiar_opcional(val: Any) -> str:
    return limpiar_texto(val, defecto="")


def fmt_fecha_ddmmaaaa(fecha_raw: Any) -> str:
    """Convierte YYYY-MM-DD / ISO a DD/MM/AAAA. Si falta o no es válida devuelve 'pendiente de verificar'."""
    txt = str(fecha_raw or "").strip()
    if not txt:
        return PENDIENTE
    m = re.match(r"^(\d{4})-(\d{2})-(\d{2})", txt)
    if m:
        return f"{m.group(3)}/{m.group(2)}/{m.group(1)}"
    m2 = re.match(r"^(\d{2})/(\d{2})/(\d{4})", txt)
    if m2:
        return f"{m2.group(1)}/{m2.group(2)}/{m2.group(3)}"
    return limpiar_texto(txt)


def fecha_hoy_ddmmaaaa() -> str:
    return datetime.now().strftime("%d/%m/%Y")


def preparar_imagen_jpeg(raw: bytes, max_lado: int = 1000, calidad: int = 72) -> Optional[Tuple[bytes, int, int]]:
    """Corrige orientación EXIF, acota a max_lado px y comprime a JPEG para mantener el PDF < 30 MB."""
    if not raw:
        return None
    try:
        with Image.open(io.BytesIO(raw)) as img:
            img = ImageOps.exif_transpose(img)
            if img.mode in ("RGBA", "LA") or (img.mode == "P" and "transparency" in img.info):
                rgba = img.convert("RGBA")
                fondo = Image.new("RGB", rgba.size, (255, 255, 255))
                fondo.paste(rgba, mask=rgba.split()[3])
                img = fondo
            elif img.mode != "RGB":
                img = img.convert("RGB")
            img.thumbnail((max_lado, max_lado), Image.LANCZOS)
            w, h = img.size
            buf = io.BytesIO()
            img.save(buf, format="JPEG", quality=calidad, optimize=True)
            return buf.getvalue(), w, h
    except Exception:
        return None


def cargar_logo_bytes() -> Optional[bytes]:
    if RUTA_LOGO_CATDIC.is_file():
        try:
            return RUTA_LOGO_CATDIC.read_bytes()
        except OSError:
            return None
    return None


def descargar_imagenes_storage(
    rutas: Iterable[str],
    bucket: str = informes_nube.BUCKET_CAMPO,
    max_lado: int = 1000,
    calidad: int = 72,
    max_workers: int = 4,
) -> Dict[str, Tuple[bytes, int, int]]:
    """Descarga y comprime imágenes en paralelo desde Supabase Storage (deduplicando rutas)."""
    unicas = []
    vistas = set()
    for r in rutas:
        s = str(r or "").strip()
        if s and s not in vistas:
            vistas.add(s)
            unicas.append(s)
    if not unicas:
        return {}

    def _fetch(path: str) -> Tuple[str, Optional[Tuple[bytes, int, int]]]:
        raw = informes_nube.descargar_de_storage(bucket, path, timeout=35.0)
        if not raw:
            return path, None
        return path, preparar_imagen_jpeg(raw, max_lado=max_lado, calidad=calidad)

    resultados: Dict[str, Tuple[bytes, int, int]] = {}
    with ThreadPoolExecutor(max_workers=min(max_workers, len(unicas))) as pool:
        for path, prep in pool.map(_fetch, unicas):
            if prep is not None:
                resultados[path] = prep
    return resultados


def cargar_imagenes_locales(
    rutas: Iterable[str],
    max_lado: int = 1000,
    calidad: int = 72,
) -> Dict[str, Tuple[bytes, int, int]]:
    out: Dict[str, Tuple[bytes, int, int]] = {}
    for r in rutas:
        s = str(r or "").strip()
        if not s or s in out:
            continue
        p = Path(s)
        if p.is_file():
            try:
                prep = preparar_imagen_jpeg(p.read_bytes(), max_lado=max_lado, calidad=calidad)
                if prep is not None:
                    out[s] = prep
            except OSError:
                continue
    return out


def insertar_imagen_ajustada(
    page: pymupdf.Page,
    rect: pymupdf.Rect,
    img_bytes: bytes,
    w: int,
    h: int,
    borde_color: Optional[Tuple[float, float, float]] = None,
    fondo: Optional[Tuple[float, float, float]] = None,
) -> None:
    """Inserta una imagen centrada dentro de `rect` preservando relación de aspecto (sin distorsión)."""
    if fondo is not None:
        page.draw_rect(rect, color=borde_color, fill=fondo, width=0.5 if borde_color else 0)
    elif borde_color is not None:
        page.draw_rect(rect, color=borde_color, width=0.5)
    pad = 2.0
    box_w = max(1.0, rect.width - 2 * pad)
    box_h = max(1.0, rect.height - 2 * pad)
    scale = min(box_w / max(1, w), box_h / max(1, h))
    draw_w = w * scale
    draw_h = h * scale
    x0 = rect.x0 + pad + (box_w - draw_w) / 2.0
    y0 = rect.y0 + pad + (box_h - draw_h) / 2.0
    target = pymupdf.Rect(x0, y0, x0 + draw_w, y0 + draw_h)
    page.insert_image(target, stream=img_bytes, keep_proportion=True)


def wrap_lineas(texto: str, ancho_pt: float, fontsize: float = 8.5, bold: bool = False) -> List[str]:
    """Envuelve texto respetando saltos de línea y el ancho real de Helvetica."""
    fontname = "hebo" if bold else "helv"
    max_w = max(24.0, ancho_pt)
    out: List[str] = []
    for parrafo in str(texto or "").split("\n"):
        palabras = parrafo.split()
        if not palabras:
            out.append("")
            continue
        actual = palabras[0]
        for pal in palabras[1:]:
            prueba = f"{actual} {pal}"
            if pymupdf.get_text_length(prueba, fontname=fontname, fontsize=fontsize) <= max_w:
                actual = prueba
            else:
                out.append(actual)
                actual = pal
        out.append(actual)
    return out or [""]


def escribir_texto_ajustado(
    page: pymupdf.Page,
    rect: pymupdf.Rect,
    texto: str,
    *,
    fontsize: float = 8.5,
    bold: bool = False,
    color: Tuple[float, float, float] = (0.12, 0.14, 0.18),
    align: int = pymupdf.TEXT_ALIGN_LEFT,
    lineheight: float = 1.25,
) -> float:
    """Dibuja texto multilínea dentro de `rect` y devuelve la coordenada Y final aproximada."""
    fontname = "hebo" if bold else "helv"
    limpio = limpiar_opcional(texto)
    if not limpio:
        return rect.y0
    lineas = wrap_lineas(limpio, rect.width, fontsize=fontsize, bold=bold)
    step = fontsize * lineheight
    max_lineas = max(1, int(rect.height / step))
    if len(lineas) > max_lineas:
        lineas = lineas[:max_lineas]
        if len(lineas[-1]) > 3:
            lineas[-1] = lineas[-1][:-3] + "..."
    y = rect.y0 + fontsize
    for ln in lineas:
        if align == pymupdf.TEXT_ALIGN_CENTER:
            w = pymupdf.get_text_length(ln, fontname=fontname, fontsize=fontsize)
            x = rect.x0 + max(0.0, (rect.width - w) / 2.0)
        elif align == pymupdf.TEXT_ALIGN_RIGHT:
            w = pymupdf.get_text_length(ln, fontname=fontname, fontsize=fontsize)
            x = max(rect.x0, rect.x1 - w)
        else:
            x = rect.x0
        page.insert_text((x, y), ln, fontname=fontname, fontsize=fontsize, color=color)
        y += step
    return y


def dibujar_bloque_firmas(
    page: pymupdf.Page,
    y_top: float,
    izq_titulo: str,
    izq_sub: str,
    der_titulo: str,
    der_sub: str,
    color_acento: Tuple[float, float, float],
    margen_x: float = 42.0,
) -> None:
    """Dibuja 2 líneas de firma SIEMPRE EN BLANCO (Regla de Oro: firmas nunca fabricadas)."""
    col_w = (PAGE_W - 2 * margen_x - 36.0) / 2.0
    for idx, (titulo, sub) in enumerate(((izq_titulo, izq_sub), (der_titulo, der_sub))):
        x0 = margen_x + idx * (col_w + 36.0)
        x1 = x0 + col_w
        y_linea = y_top + 48.0
        page.draw_line((x0, y_linea), (x1, y_linea), color=color_acento, width=1.0)
        escribir_texto_ajustado(
            page,
            pymupdf.Rect(x0, y_linea + 5, x1, y_linea + 20),
            titulo,
            fontsize=9.0,
            bold=True,
            color=(0.12, 0.14, 0.18),
            align=pymupdf.TEXT_ALIGN_CENTER,
        )
        escribir_texto_ajustado(
            page,
            pymupdf.Rect(x0, y_linea + 19, x1, y_linea + 42),
            sub,
            fontsize=8.0,
            bold=False,
            color=(0.35, 0.38, 0.42),
            align=pymupdf.TEXT_ALIGN_CENTER,
        )


def enumerar_paginas(
    doc: pymupdf.Document,
    pie_izq: str,
    color_texto=(0.35, 0.38, 0.42),
    omitir_portada: bool = True,
    y_pie: Optional[float] = None,
) -> None:
    total = len(doc)
    y_pos = y_pie if y_pie is not None else (PAGE_H - 28.0)
    for i, page in enumerate(doc):
        if omitir_portada and i == 0:
            continue
        page.draw_line((36, y_pos - 4), (PAGE_W - 36, y_pos - 4), color=(0.82, 0.85, 0.88), width=0.5)
        escribir_texto_ajustado(
            page,
            pymupdf.Rect(36, y_pos, PAGE_W - 140, y_pos + 14),
            pie_izq,
            fontsize=7.5,
            color=color_texto,
        )
        escribir_texto_ajustado(
            page,
            pymupdf.Rect(PAGE_W - 140, y_pos, PAGE_W - 36, y_pos + 14),
            f"Página {i + 1} de {total}",
            fontsize=7.5,
            bold=True,
            color=color_texto,
            align=pymupdf.TEXT_ALIGN_RIGHT,
        )
