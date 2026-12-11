# BACKEND/plano/asistido/rutas.py
# Rutas REST para la lectura asistida con IA (Modo A vía Gemini API y Modo B manual) y confirmación por lote.
import json
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from fastapi import APIRouter, Body, HTTPException
from pydantic import BaseModel

import config
from database import get_connection
from obras import ErrorObra, _usuario
from plano.asistido import confirmacion_ia, importar, lector_api, preparar

router = APIRouter()


class CuerpoExtraerIA(BaseModel):
    paginas: List[int]
    modelo: Optional[str] = None


class CuerpoConfirmarLoteIA(BaseModel):
    uids: Optional[List[str]] = None
    pagina: Optional[int] = None


def _http(exc: ErrorObra) -> HTTPException:
    return HTTPException(status_code=exc.status, detail=str(exc))


def _plano_y_ruta_vigente(proyecto_id: str) -> Tuple[Dict, Path]:
    conn = get_connection()
    try:
        plano = confirmacion_ia._plano_vigente(conn, proyecto_id)
        ruta = confirmacion_ia._ruta_vectorial_vigente(plano, proyecto_id)
    finally:
        conn.close()
    return plano, ruta


@router.get("/api/asistido/estado")
def api_estado_asistido():
    return lector_api.estado_api()


@router.get("/api/proyectos/{proyecto_id}/asistido/hojas")
def api_hojas_asistido(proyecto_id: str):
    try:
        return confirmacion_ia.listar_hojas_asistido(proyecto_id)
    except ErrorObra as exc:
        raise _http(exc)


@router.post("/api/proyectos/{proyecto_id}/asistido/extraer-ia")
def api_extraer_ia(proyecto_id: str, cuerpo: CuerpoExtraerIA):
    try:
        _, ruta_pdf = _plano_y_ruta_vigente(proyecto_id)
        return lector_api.extraer_paginas_con_gemini(
            proyecto_id,
            ruta_pdf,
            cuerpo.paginas,
            modelo=cuerpo.modelo,
            usuario=_usuario(),
        )
    except lector_api.ErrorApiIA as exc:
        raise HTTPException(status_code=exc.codigo, detail=str(exc))
    except ErrorObra as exc:
        raise _http(exc)
    except config.CarpetaDatosInvalida as exc:
        raise HTTPException(status_code=409, detail=str(exc))


@router.post("/api/proyectos/{proyecto_id}/asistido/hojas/{pagina}/propuesta")
def api_subir_propuesta_manual(
    proyecto_id: str,
    pagina: int,
    propuesta: Dict[str, Any] = Body(...),
):
    try:
        plano, ruta_pdf = _plano_y_ruta_vigente(proyecto_id)
        if not 1 <= pagina <= plano["vectorial_paginas"]:
            raise ErrorObra(
                f"La hoja {pagina} no existe: el vectorial tiene {plano['vectorial_paginas']} hojas.",
                404,
            )
        carpeta = preparar.carpeta_lectura(proyecto_id)
        try:
            preparar.preparar_hojas(ruta_pdf, carpeta, [pagina])
        except ValueError as exc:
            status = 409 if "sha256" in str(exc).lower() else 422
            raise HTTPException(status_code=status, detail=str(exc))
        carpeta_pagina = carpeta / f"p{pagina:02d}"
        (carpeta_pagina / "propuesta.json").write_bytes(
            (json.dumps(propuesta, ensure_ascii=False, indent=1) + "\n").encode("utf-8")
        )
        return importar.importar_hoja(proyecto_id, carpeta_pagina, usuario=_usuario())
    except ErrorObra as exc:
        raise _http(exc)
    except config.CarpetaDatosInvalida as exc:
        raise HTTPException(status_code=409, detail=str(exc))


@router.get("/api/proyectos/{proyecto_id}/asistido/elementos")
def api_elementos_ia(proyecto_id: str, pagina: Optional[int] = None):
    try:
        return confirmacion_ia.listar_elementos_ia(proyecto_id, pagina=pagina)
    except ErrorObra as exc:
        raise _http(exc)


@router.post("/api/proyectos/{proyecto_id}/asistido/confirmar-lote")
def api_confirmar_lote_ia(proyecto_id: str, cuerpo: CuerpoConfirmarLoteIA):
    try:
        return confirmacion_ia.confirmar_lote_ia(
            proyecto_id,
            uids=cuerpo.uids,
            pagina=cuerpo.pagina,
            usuario=_usuario(),
        )
    except ErrorObra as exc:
        raise _http(exc)
