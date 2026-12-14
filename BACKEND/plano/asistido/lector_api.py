# BACKEND/plano/asistido/lector_api.py
# Lectura asistida de planos vía API REST de Google Gemini (httpx directo, sin google-genai).
# Prepara la hoja (72 ppp + textos.txt + recortes a 150 ppp), envía el paquete multimodal a Gemini,
# normaliza la cabecera de propuesta.json e importa con el mismo validador estricto de importar.py.
# Nada nace confirmado y la clave API nunca se registra, devuelve ni guarda en el repositorio o nube.
import base64
import json
import os
import re
from datetime import datetime
from pathlib import Path
from typing import Dict, List, Optional, Tuple

import httpx

from plano.asistido import esquema as es
from plano.asistido import importar as imp
from plano.asistido import paquete as pq
from plano.asistido import preparar as pr

PROVEEDOR = "google"
ENV_API_KEY = "GEMINI_API_KEY"
ENV_MODELO = "CATDIC_IA_MODELO"
MODELO_DEFECTO = "gemini-3.5-flash-lite"
MODELOS_DISPONIBLES = (
    "gemini-3.5-flash-lite",
    "gemini-3.5-flash",
    "gemini-3-flash-preview",
    "gemini-3.1-pro-preview",
)
SKILL_DEFECTO = "extraer-plano@1"
MAX_PAGINAS_LOTE = 10
TIMEOUT_SEGUNDOS = 95.0
GEMINI_ENDPOINT = "https://generativelanguage.googleapis.com/v1beta/models/{modelo}:generateContent"

_RE_FENCE = re.compile(r"^\s*```(?:json)?\s*(.*?)\s*```\s*$", re.DOTALL | re.IGNORECASE)


class ErrorApiIA(RuntimeError):
    """Error controlado en la lectura asistida vía API de IA."""

    def __init__(self, mensaje: str, codigo: int = 502):
        super().__init__(mensaje)
        self.codigo = codigo


def _ruta_key_local() -> Path:
    return Path.home() / ".gemini" / "config" / "gemini_api_key.txt"


def _obtener_api_key() -> Optional[str]:
    clave = os.environ.get(ENV_API_KEY, "").strip()
    if clave:
        return clave
    ruta = _ruta_key_local()
    try:
        if ruta.is_file():
            clave = ruta.read_text(encoding="utf-8").strip()
            if clave:
                return clave
    except OSError:
        return None
    return None


def _modelo_por_defecto() -> str:
    return os.environ.get(ENV_MODELO, MODELO_DEFECTO).strip() or MODELO_DEFECTO


def _resolver_modelo(modelo: Optional[str]) -> str:
    elegido = (modelo or "").strip() or _modelo_por_defecto()
    if elegido not in MODELOS_DISPONIBLES:
        raise ErrorApiIA(
            f"Modelo '{elegido}' no soportado. Modelos disponibles: {', '.join(MODELOS_DISPONIBLES)}.",
            422,
        )
    return elegido


def estado_api() -> dict:
    """Estado de configuración de la API de Gemini (sin exponer jamás la clave)."""
    return {
        "configurada": bool(_obtener_api_key()),
        "proveedor": PROVEEDOR,
        "modelo": _modelo_por_defecto(),
        "modelos_disponibles": list(MODELOS_DISPONIBLES),
    }


def _parte_png(ruta: Path) -> Dict:
    datos_b64 = base64.b64encode(ruta.read_bytes()).decode("ascii")
    return {"inlineData": {"mimeType": "image/png", "data": datos_b64}}


def _instrucciones_hoja(textos_meta: Dict, carpeta_pagina: Path, archivos: List[str], modelo: str) -> str:
    pagina = textos_meta["pagina"]
    lote = f"p{pagina:02d}"
    fila = {
        "pagina": pagina,
        "hoja": textos_meta["hoja"],
        "archivo": textos_meta["archivo"],
        "sha256": textos_meta["sha256"],
        "carpeta": str(carpeta_pagina),
        "archivos": archivos,
    }
    base = (
        pq.PLANTILLA.read_text(encoding="utf-8")
        .replace("{{LOTE}}", lote)
        .replace("{{ARCHIVO}}", textos_meta["archivo"])
        .replace("{{SHA256}}", textos_meta["sha256"])
        .replace("{{FECHA}}", datetime.now().strftime("%d/%m/%Y"))
        .replace("{{HOJAS}}", pq._tabla_hojas([fila]))
    )
    nota_api = (
        f"\n\n---\nResponde ÚNICAMENTE con un único objeto JSON válido correspondiente a `propuesta.json` "
        f"para la página {pagina} (hoja {textos_meta['hoja']}), sin texto introductorio, sin resumen final "
        f"y sin bloques Markdown. Usa `\"lector\": \"{PROVEEDOR}:{modelo}\"` y la cabecera exacta indicada.\n"
    )
    return base + nota_api


def _construir_partes(
    textos_meta: Dict,
    textos_txt: str,
    carpeta_pagina: Path,
    recortes: List[Tuple[str, Path]],
    modelo: str,
) -> List[Dict]:
    pagina = textos_meta["pagina"]
    nombre_hoja = f"p{pagina:02d}-hoja.png"
    nombre_txt = f"p{pagina:02d}-textos.txt"
    archivos = [nombre_hoja, nombre_txt] + [nombre for nombre, _ in recortes]
    partes: List[Dict] = [
        {"text": _instrucciones_hoja(textos_meta, carpeta_pagina, archivos, modelo)},
        {"text": f"Archivo `{nombre_txt}`:\n{textos_txt}"},
        {"text": f"Imagen `{nombre_hoja}` (hoja completa a {textos_meta.get('ppp', 72)} ppp):"},
        _parte_png(carpeta_pagina / "hoja.png"),
    ]
    for nombre_crop, ruta_crop in recortes:
        partes.append({"text": f"Imagen `{nombre_crop}` (recorte a {pq.PPP_RECORTE} ppp):"})
        partes.append(_parte_png(ruta_crop))
    return partes


def _detalle_error_http(resp: httpx.Response) -> str:
    try:
        cuerpo = resp.json()
        if isinstance(cuerpo, dict):
            err = cuerpo.get("error")
            if isinstance(err, dict) and isinstance(err.get("message"), str):
                return err["message"][:300]
    except ValueError:
        pass
    texto = (resp.text or "").strip()
    return texto[:300] if texto else resp.reason_phrase or "Error sin detalle"


def _llamar_gemini(modelo: str, partes: List[Dict], api_key: str) -> Dict:
    url = GEMINI_ENDPOINT.format(modelo=modelo)
    payload = {
        "contents": [{"role": "user", "parts": partes}],
        "generationConfig": {
            "temperature": 0,
            "responseMimeType": "application/json",
        },
    }
    headers = {
        "Content-Type": "application/json",
        "x-goog-api-key": api_key,
    }
    resp = None
    ultimo_err = None
    for intento in range(2):
        try:
            resp = httpx.post(url, headers=headers, json=payload, timeout=TIMEOUT_SEGUNDOS)
            if resp.status_code == 503 and intento == 0:
                continue
            break
        except httpx.TimeoutException as e:
            ultimo_err = e
            if intento == 0:
                continue
            raise ErrorApiIA(
                f"Tiempo de espera agotado al consultar Gemini ({modelo}). Prueba con gemini-3.5-flash-lite o usa 'Prompt + Pegar JSON'.",
                502,
            ) from e
        except httpx.HTTPError as e:
            msg = str(e).replace(api_key, "***") if api_key else str(e)
            raise ErrorApiIA(f"Error de red al consultar Gemini ({modelo}): {msg}", 502) from e
    if resp is None:
        raise ErrorApiIA(f"Sin respuesta de Gemini ({modelo}).", 502) from ultimo_err
    if resp.status_code >= 400:
        detalle = _detalle_error_http(resp).replace(api_key, "***") if api_key else _detalle_error_http(resp)
        raise ErrorApiIA(f"Gemini devolvió HTTP {resp.status_code} ({modelo}): {detalle}", 502)
    try:
        data = resp.json()
    except ValueError as e:
        raise ErrorApiIA("La respuesta HTTP de Gemini no contiene JSON válido.", 502) from e
    if not isinstance(data, dict):
        raise ErrorApiIA("La respuesta de Gemini tiene un formato inesperado.", 502)
    return data


def _extraer_texto_respuesta(respuesta: Dict) -> str:
    candidatos = respuesta.get("candidates")
    if not isinstance(candidatos, list) or not candidatos:
        feedback = respuesta.get("promptFeedback")
        motivo = ""
        if isinstance(feedback, dict) and feedback.get("blockReason"):
            motivo = f" (blockReason={feedback['blockReason']})"
        raise ErrorApiIA(f"Gemini no devolvió candidatos en la respuesta{motivo}.", 502)
    primero = candidatos[0] if isinstance(candidatos[0], dict) else {}
    contenido = primero.get("content") if isinstance(primero.get("content"), dict) else {}
    partes = contenido.get("parts")
    if not isinstance(partes, list):
        raise ErrorApiIA("El candidato de Gemini no trae partes de texto.", 502)
    fragmentos = [
        p["text"]
        for p in partes
        if isinstance(p, dict) and isinstance(p.get("text"), str) and not p.get("thought")
    ]
    texto = "\n".join(fragmentos).strip()
    if not texto:
        raise ErrorApiIA("Gemini devolvió una respuesta vacía.", 502)
    return texto


def _parsear_json_propuesta(texto: str) -> Dict:
    m = _RE_FENCE.match(texto)
    crudo = m.group(1).strip() if m else texto.strip()
    try:
        obj = json.loads(crudo)
    except ValueError as e:
        raise ErrorApiIA(f"No se pudo parsear el JSON devuelto por Gemini: {e}", 502) from e
    if isinstance(obj, list) and len(obj) == 1 and isinstance(obj[0], dict):
        obj = obj[0]
    if not isinstance(obj, dict):
        raise ErrorApiIA("La propuesta devuelta por Gemini debe ser un objeto JSON.", 502)
    return obj


def _normalizar_propuesta(propuesta: Dict, textos_meta: Dict, modelo: str) -> Dict:
    out = dict(propuesta)
    out["version"] = es.VERSION
    out["archivo"] = textos_meta["archivo"]
    out["sha256"] = textos_meta["sha256"]
    out["pagina"] = textos_meta["pagina"]
    out["hoja"] = textos_meta["hoja"]
    out["lector"] = f"{PROVEEDOR}:{modelo}"
    if not isinstance(out.get("skill"), str) or not out["skill"].strip():
        out["skill"] = SKILL_DEFECTO
    if "elementos" not in out:
        out["elementos"] = []
    if "dudas_hoja" not in out:
        out["dudas_hoja"] = []
    if "comprobaciones" not in out:
        out["comprobaciones"] = []
    return out


def extraer_hoja_con_gemini(
    proyecto_id: str,
    ruta_pdf: Path,
    pagina: int,
    modelo: Optional[str] = None,
    usuario: Optional[str] = None,
) -> dict:
    """
    Prepara una página del PDF (72 ppp + textos.txt + recortes a 150 ppp), llama a Gemini,
    guarda `pNN/propuesta.json` e importa la hoja con validación estricta en importar.py.
    """
    if not isinstance(pagina, int) or isinstance(pagina, bool) or pagina < 1:
        raise ErrorApiIA(f"Número de página inválido: {pagina!r}.", 422)
    modelo_final = _resolver_modelo(modelo)
    api_key = _obtener_api_key()
    if not api_key:
        raise ErrorApiIA(
            "La API de Gemini no está configurada (define GEMINI_API_KEY o ~/.gemini/config/gemini_api_key.txt).",
            503,
        )

    pdf = Path(ruta_pdf)
    destino = pr.carpeta_lectura(proyecto_id)
    try:
        pr.preparar_hojas(pdf, destino, [pagina])
    except ValueError as e:
        raise ErrorApiIA(str(e), 422) from e
    except OSError as e:
        raise ErrorApiIA(f"No se pudo leer el PDF '{pdf.name}': {e}", 422) from e

    carpeta_pagina = destino / f"p{pagina:02d}"
    textos_meta = json.loads((carpeta_pagina / "textos.json").read_text(encoding="utf-8"))
    textos_txt = (carpeta_pagina / "textos.txt").read_text(encoding="utf-8")

    recortes: List[Tuple[str, Path]] = []
    try:
        for caja in pq.cuadricula(textos_meta["ancho_pt"], textos_meta["alto_pt"]):
            ruta_rec = pr.recortar(pdf, destino, pagina, caja, pq.PPP_RECORTE)
            recortes.append((f"p{pagina:02d}-zona-{ruta_rec.name}", ruta_rec))
    except ValueError as e:
        raise ErrorApiIA(str(e), 422) from e

    partes = _construir_partes(textos_meta, textos_txt, carpeta_pagina, recortes, modelo_final)
    respuesta = _llamar_gemini(modelo_final, partes, api_key)
    texto_json = _extraer_texto_respuesta(respuesta)
    propuesta_cruda = _parsear_json_propuesta(texto_json)
    propuesta = _normalizar_propuesta(propuesta_cruda, textos_meta, modelo_final)

    (carpeta_pagina / "propuesta.json").write_bytes(pr._json(propuesta))
    res = imp.importar_hoja(proyecto_id, carpeta_pagina, usuario=usuario)
    return {
        "pagina": pagina,
        "hoja": textos_meta["hoja"],
        "modelo": modelo_final,
        "importacion": res,
    }


def extraer_paginas_con_gemini(
    proyecto_id: str,
    ruta_pdf: Path,
    paginas: List[int],
    modelo: Optional[str] = None,
    usuario: Optional[str] = None,
) -> dict:
    """Ejecuta extraer_hoja_con_gemini para hasta 10 páginas y devuelve el resumen agregado."""
    if not isinstance(paginas, list) or not paginas:
        raise ErrorApiIA("Debes indicar al menos una página para extraer.", 422)
    if len(paginas) > MAX_PAGINAS_LOTE:
        raise ErrorApiIA(f"Máximo {MAX_PAGINAS_LOTE} páginas por llamada (recibidas {len(paginas)}).", 422)
    for p in paginas:
        if not isinstance(p, int) or isinstance(p, bool) or p < 1:
            raise ErrorApiIA(f"Número de página inválido en la lista: {p!r}.", 422)

    modelo_final = _resolver_modelo(modelo)
    if not _obtener_api_key():
        raise ErrorApiIA(
            "La API de Gemini no está configurada (define GEMINI_API_KEY o ~/.gemini/config/gemini_api_key.txt).",
            503,
        )

    unicas = list(dict.fromkeys(paginas))
    hojas = [
        extraer_hoja_con_gemini(proyecto_id, ruta_pdf, p, modelo=modelo_final, usuario=usuario)
        for p in unicas
    ]
    resumen = {
        "paginas": len(hojas),
        "importadas": sum(1 for h in hojas if h["importacion"].get("estado") == "importada"),
        "rechazadas": sum(1 for h in hojas if h["importacion"].get("estado") == "rechazada"),
        "nuevos": sum(int(h["importacion"].get("nuevo", 0)) for h in hojas),
        "dudas_abiertas": sum(int(h["importacion"].get("dudas_abiertas", 0)) for h in hojas),
    }
    return {
        "modelo": modelo_final,
        "hojas": hojas,
        "resumen": resumen,
    }
