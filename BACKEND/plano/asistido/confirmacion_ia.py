# BACKEND/plano/asistido/confirmacion_ia.py
# Lectura asistida con IA: listado de hojas/elementos y confirmación por lote de campos anclados.
# Regla de Oro #1: ningún campo llega confirmado desde la IA; la confirmación por lote exige acción
# explícita del usuario y excluye siempre campos `zona` (revisión visual) y campos con duda `IA:` abierta.
import json
import re
import uuid
from pathlib import Path
from typing import Dict, List, Optional, Tuple

import config
from database import get_connection, por_confirmacion
from importadores.validador_diseno import CONFIRMADO
from obras import ErrorObra, _ahora, _proyecto, _transaccion, _usuario
from plano import lector_plano
from plano.asistido import preparar
from reglas_ingenieria import PENDIENTE

MODULO = "CONFIRMACION"
PREFIJO_IA = "IA:"
CAMPOS_IDENTIDAD = ("id_elemento", "tipo_elemento", "nivel_rango", "ejes", "hoja_plano_origen", "archivo_plano_origen")

_RE_TABLA_IA = re.compile(r"^IA:p(\d+)$")
_RE_PAGINA_DUDA = re.compile(r"^IA:p(\d+)\.")
_RE_IDX_ELEMENTO = re.compile(r"\.elementos\[(\d+)\]\.")


# ---------- Utilidades ----------

def _json(valor) -> str:
    return json.dumps(valor, ensure_ascii=False)


def _cargar(texto, defecto):
    try:
        return json.loads(texto) if texto else defecto
    except (TypeError, ValueError):
        return defecto


def _cargar_archivo(ruta: Path) -> Optional[Dict]:
    if not ruta.is_file():
        return None
    try:
        datos = json.loads(ruta.read_text(encoding="utf-8"))
        return datos if isinstance(datos, dict) else None
    except (OSError, ValueError):
        return None


def _colapsar(s) -> str:
    return " ".join(str(s or "").split())


def _es_pendiente(valor) -> bool:
    if valor is None:
        return True
    s = str(valor).strip()
    return not s or s.lower() == PENDIENTE


def _es_ia(fuente: Dict) -> bool:
    ext = fuente.get("extractor")
    return isinstance(ext, str) and ext.startswith(PREFIJO_IA)


def _numeros4(valor) -> bool:
    return (
        isinstance(valor, list)
        and len(valor) == 4
        and all(isinstance(x, (int, float)) and not isinstance(x, bool) for x in valor)
    )


def _union_bbox(cajas: List) -> Optional[List[float]]:
    validas = [c for c in cajas if _numeros4(c)]
    if not validas:
        return None
    return [
        round(min(float(c[0]) for c in validas), 2),
        round(min(float(c[1]) for c in validas), 2),
        round(max(float(c[2]) for c in validas), 2),
        round(max(float(c[3]) for c in validas), 2),
    ]


def _pagina_de(fuente: Dict) -> Optional[int]:
    for val in (fuente.get("valores") or {}).values():
        if isinstance(val, dict):
            p = val.get("pagina")
            if isinstance(p, int) and not isinstance(p, bool):
                return p
    m = _RE_TABLA_IA.match(str(fuente.get("tabla") or ""))
    return int(m.group(1)) if m else None


def _lector_de(fuente: Dict) -> str:
    for val in (fuente.get("valores") or {}).values():
        if isinstance(val, dict) and isinstance(val.get("lector"), str) and val["lector"].strip():
            return val["lector"].strip()
    ext = str(fuente.get("extractor") or "")
    return ext[len(PREFIJO_IA):] if ext.startswith(PREFIJO_IA) else ext


def _plano_vigente(conn, proyecto_id: str) -> Dict:
    _proyecto(conn, proyecto_id)
    fila = conn.execute(
        "SELECT * FROM planos WHERE proyecto_id = ? AND estado = 'vigente'",
        (proyecto_id,),
    ).fetchone()
    if fila is None:
        raise ErrorObra("La obra no tiene un plano vigente: sube primero el vectorial y el sellado.", 409)
    return dict(fila)


def _ruta_vectorial_vigente(plano: Dict, proyecto_id: str) -> Path:
    ruta = Path(plano["vectorial_ruta"])
    if not ruta.is_file():
        raise ErrorObra("El archivo del vectorial vigente no está en la carpeta de datos.", 409)
    try:
        carpeta_obra = (config.obtener_datos_raiz() / proyecto_id).resolve()
        dentro = carpeta_obra in ruta.resolve().parents
    except (config.CarpetaDatosInvalida, OSError):
        dentro = False
    if not dentro:
        raise ErrorObra("El archivo del vectorial vigente está fuera de la carpeta de datos de la obra.", 409)
    return ruta


def _resumen_plano(plano: Dict) -> Dict:
    return {
        "id": plano["id"],
        "revision": plano["revision"],
        "etiqueta_revision": plano["etiqueta_revision"],
        "vectorial_archivo": plano["vectorial_archivo"],
        "vectorial_paginas": plano["vectorial_paginas"],
        "vectorial_sha256": plano["vectorial_sha256"],
    }


def _propuesta_hoja(proyecto_id: str, pagina: Optional[int], sha256: str, cache: Dict) -> Optional[Dict]:
    if pagina is None:
        return None
    if pagina in cache:
        return cache[pagina]
    prop = None
    try:
        carpeta = preparar.carpeta_lectura(proyecto_id) / f"p{pagina:02d}"
        datos = _cargar_archivo(carpeta / "propuesta.json")
        if datos is not None and datos.get("sha256") == sha256:
            prop = datos
    except config.CarpetaDatosInvalida:
        prop = None
    cache[pagina] = prop
    return prop


def _info_propuesta_elemento(
    propuesta: Optional[Dict], id_elemento: str, nivel_rango: str
) -> Tuple[Optional[int], Optional[List[float]]]:
    if not propuesta or not isinstance(propuesta.get("elementos"), list):
        return None, None
    id_norm = _colapsar(id_elemento)
    nivel_norm = _colapsar(nivel_rango)
    coincidencias_id = []
    for idx, el in enumerate(propuesta["elementos"]):
        if not isinstance(el, dict):
            continue
        el_id = el.get("id_elemento")
        el_id_val = _colapsar(el_id.get("valor") if isinstance(el_id, dict) else el_id)
        if el_id_val != id_norm:
            continue
        el_niv = el.get("nivel_rango")
        el_niv_val = _colapsar(el_niv.get("valor") if isinstance(el_niv, dict) else el_niv)
        zona = el.get("zona") if _numeros4(el.get("zona")) else None
        if el_niv_val == nivel_norm:
            return idx, [round(float(v), 2) for v in zona] if zona else None
        coincidencias_id.append((idx, [round(float(v), 2) for v in zona] if zona else None))
    if len(coincidencias_id) == 1:
        return coincidencias_id[0]
    return None, None


def _zona_elemento(fuente: Dict, zona_propuesta: Optional[List[float]]) -> Optional[List[float]]:
    if _numeros4(zona_propuesta):
        return [round(float(v), 2) for v in zona_propuesta]
    cajas = []
    if _numeros4(fuente.get("bbox_id")):
        cajas.append(fuente["bbox_id"])
    for val in (fuente.get("valores") or {}).values():
        if not isinstance(val, dict):
            continue
        if _numeros4(val.get("bbox")):
            cajas.append(val["bbox"])
        if _numeros4(val.get("zona")):
            cajas.append(val["zona"])
    return _union_bbox(cajas)


# ---------- Dudas IA abiertas ----------

def _dudas_ia_abiertas(conn, proyecto_id: str) -> List[Dict]:
    filas = conn.execute(
        """SELECT id, id_elemento, campo_afectado, descripcion_pregunta
           FROM dudas_y_hallazgos
           WHERE proyecto_id = ? AND visita_id IS NULL AND resuelta = 0 AND campo_afectado LIKE 'IA:%'""",
        (proyecto_id,),
    ).fetchall()
    return [dict(f) for f in filas]


def _duda_coincide_contexto(campo_afectado: str, pagina: Optional[int], idx_prop: Optional[int]) -> bool:
    if pagina is not None:
        mp = _RE_PAGINA_DUDA.match(campo_afectado)
        if mp and int(mp.group(1)) != pagina:
            return False
    if idx_prop is not None:
        mi = _RE_IDX_ELEMENTO.search(campo_afectado)
        if mi and int(mi.group(1)) != idx_prop:
            return False
    return True


def _tiene_duda_campo(
    dudas: List[Dict], id_elemento: str, pagina: Optional[int], idx_prop: Optional[int], campo: str
) -> bool:
    pat = re.compile(rf"\.(?:campos|datos_diseno|doble_lectura)\.{re.escape(campo)}(?:@.*)?$")
    for d in dudas:
        if d["id_elemento"] != id_elemento:
            continue
        ca = d["campo_afectado"] or ""
        if _duda_coincide_contexto(ca, pagina, idx_prop) and pat.search(ca):
            return True
    return False


def _tiene_duda_identidad(
    dudas: List[Dict], id_elemento: str, pagina: Optional[int], idx_prop: Optional[int], campo: str
) -> bool:
    pat = re.compile(rf"\.elementos\[\d+\]\.{re.escape(campo)}(?:@.*)?$")
    for d in dudas:
        if d["id_elemento"] != id_elemento:
            continue
        ca = d["campo_afectado"] or ""
        if _duda_coincide_contexto(ca, pagina, idx_prop) and pat.search(ca):
            return True
    return False


# ---------- Evaluación de elementos IA ----------

def _evaluar_elemento(e, proyecto_id: str, sha256: str, dudas: List[Dict], cache_prop: Dict) -> Dict:
    fuente = _cargar(e["fuente_json"], {})
    datos = _cargar(e["datos_diseno_json"], {})
    estado = _cargar(e["estado_campos_json"], {})
    valores_fuente = fuente.get("valores") or {}

    pag = _pagina_de(fuente)
    lector = _lector_de(fuente)
    prop = _propuesta_hoja(proyecto_id, pag, sha256, cache_prop)
    idx_prop, zona_prop = _info_propuesta_elemento(prop, e["id_elemento"], e["nivel_rango"])
    zona = _zona_elemento(fuente, zona_prop)

    campos_out: List[Dict] = []
    for campo, valor in datos.items():
        est = estado.get(f"datos_diseno.{campo}", "")
        f_val = valores_fuente.get(campo)
        if isinstance(f_val, dict):
            evidencia = f_val.get("evidencia") or ("usuario" if f_val.get("origen") == "usuario" else "literal")
        else:
            evidencia = None

        if est == CONFIRMADO:
            conf, motivo = False, "ya confirmado"
        elif _es_pendiente(valor):
            conf, motivo = False, "pendiente de verificar"
        elif evidencia == "zona":
            conf, motivo = False, "lectura visual (zona): confirmar en Mesa de Dudas"
        elif not isinstance(f_val, dict):
            conf, motivo = False, "sin fuente anclada"
        elif _tiene_duda_campo(dudas, e["id_elemento"], pag, idx_prop, campo):
            conf, motivo = False, "tiene duda IA abierta: resolver en Mesa de Dudas"
        else:
            conf, motivo = True, None

        campos_out.append({
            "campo": campo,
            "valor": valor,
            "estado": est,
            "evidencia": evidencia,
            "confirmable_lote": conf,
            "motivo_no_confirmable": motivo,
            "fuente": f_val if isinstance(f_val, dict) else None,
        })

    identidad_pendiente = [
        c
        for c in CAMPOS_IDENTIDAD
        if estado.get(c) != CONFIRMADO
        and not _es_pendiente(e[c])
        and not _tiene_duda_identidad(dudas, e["id_elemento"], pag, idx_prop, c)
    ]

    confirmable_lote = any(c["confirmable_lote"] for c in campos_out) or bool(identidad_pendiente)
    return {
        "uid": e["uid"],
        "id_elemento": e["id_elemento"],
        "tipo_elemento": e["tipo_elemento"],
        "nivel_rango": e["nivel_rango"],
        "ejes": e["ejes"],
        "hoja_plano_origen": e["hoja_plano_origen"],
        "archivo_plano_origen": e["archivo_plano_origen"],
        "pagina": pag,
        "lector": lector,
        "zona": zona,
        "campos": campos_out,
        "identidad_pendiente": identidad_pendiente,
        "confirmable_lote": confirmable_lote,
    }


# ---------- Funciones públicas ----------

def listar_hojas_asistido(proyecto_id: str) -> Dict:
    """Índice de hojas del plano vigente con estado de propuestas IA y conteo de elementos (pendientes vs confirmados)."""
    conn = get_connection()
    try:
        plano = _plano_vigente(conn, proyecto_id)
        ruta_pdf = _ruta_vectorial_vigente(plano, proyecto_id)
        filas = conn.execute(
            """SELECT id_elemento, tipo_elemento, nivel_rango, ejes, hoja_plano_origen, archivo_plano_origen,
                      datos_diseno_json, estado_campos_json, fuente_json
               FROM elementos_diseno
               WHERE proyecto_id = ? AND plano_id = ?""",
            (proyecto_id, plano["id"]),
        ).fetchall()
    finally:
        conn.close()

    indice = lector_plano.indice_hojas(ruta_pdf)
    conteos: Dict[int, Dict[str, int]] = {}
    for e in filas:
        fuente = _cargar(e["fuente_json"], {})
        if not _es_ia(fuente):
            continue
        pag = _pagina_de(fuente)
        if pag is None:
            continue
        c = conteos.setdefault(pag, {"elementos_ia": 0, "pendientes": 0, "confirmados": 0})
        c["elementos_ia"] += 1
        datos = _cargar(e["datos_diseno_json"], {})
        estado = _cargar(e["estado_campos_json"], {})
        datos_ok = all(estado.get(f"datos_diseno.{k}") == CONFIRMADO for k in datos)
        id_ok = all(estado.get(k) == CONFIRMADO for k in CAMPOS_IDENTIDAD if not _es_pendiente(e[k]))
        tiene_alguno = bool(datos) or any(not _es_pendiente(e[k]) for k in CAMPOS_IDENTIDAD)
        if tiene_alguno and datos_ok and id_ok:
            c["confirmados"] += 1
        else:
            c["pendientes"] += 1

    try:
        carpeta_base = preparar.carpeta_lectura(proyecto_id)
    except config.CarpetaDatosInvalida:
        carpeta_base = None

    sha = plano["vectorial_sha256"]
    hojas_out = []
    for h in indice:
        pag = h["pagina"]
        tiene_propuesta = False
        importacion = None
        if carpeta_base is not None:
            dir_p = carpeta_base / f"p{pag:02d}"
            prop_data = _cargar_archivo(dir_p / "propuesta.json")
            textos_data = _cargar_archivo(dir_p / "textos.json")
            prop_vigente = prop_data is not None and prop_data.get("sha256") == sha
            textos_vigente = textos_data is not None and textos_data.get("sha256") == sha
            tiene_propuesta = prop_vigente
            if prop_vigente or textos_vigente:
                importacion = _cargar_archivo(dir_p / "importacion.json")
        c = conteos.get(pag, {"elementos_ia": 0, "pendientes": 0, "confirmados": 0})
        hojas_out.append({
            "pagina": pag,
            "hoja": h["hoja"],
            "titulos": [t["texto"] for t in h["titulos"]],
            "tiene_propuesta": tiene_propuesta,
            "importacion": importacion,
            "elementos_ia": c["elementos_ia"],
            "pendientes": c["pendientes"],
            "confirmados": c["confirmados"],
        })

    return {"plano": _resumen_plano(plano), "hojas": hojas_out}


def listar_elementos_ia(proyecto_id: str, pagina: Optional[int] = None) -> Dict:
    """Lista los elementos IA del plano vigente (opcionalmente filtrados por página) y su elegibilidad para lote."""
    conn = get_connection()
    try:
        plano = _plano_vigente(conn, proyecto_id)
        filas = conn.execute(
            """SELECT * FROM elementos_diseno
               WHERE proyecto_id = ? AND plano_id = ?
               ORDER BY id_elemento, nivel_rango""",
            (proyecto_id, plano["id"]),
        ).fetchall()
        dudas = _dudas_ia_abiertas(conn, proyecto_id)
    finally:
        conn.close()

    cache_prop: Dict = {}
    elementos = []
    for e in filas:
        fuente = _cargar(e["fuente_json"], {})
        if not _es_ia(fuente):
            continue
        if pagina is not None and _pagina_de(fuente) != pagina:
            continue
        elementos.append(_evaluar_elemento(e, proyecto_id, plano["vectorial_sha256"], dudas, cache_prop))

    return {"plano": _resumen_plano(plano), "pagina": pagina, "elementos": elementos}


def _auditar_campo(conn, usuario: str, ahora: str, uid: str, detalle: Dict) -> None:
    conn.execute(
        "INSERT INTO auditoria (fecha_hora, usuario, modulo, accion, entidad_id, detalle_json) "
        "VALUES (?, ?, ?, 'CONFIRMAR_CAMPO', ?, ?)",
        (ahora, usuario, MODULO, uid, _json(detalle)),
    )


def confirmar_lote_ia(
    proyecto_id: str,
    uids: Optional[List[str]] = None,
    pagina: Optional[int] = None,
    usuario: Optional[str] = None,
) -> Dict:
    """
    Confirma en UNA transacción atómica los campos anclados y la identidad no pendiente de los elementos IA
    seleccionados del plano vigente. Excluye siempre campos `zona` y campos con duda `IA:` abierta.
    Lanza ErrorObra(..., 409) si el plano cambió o no hay nada confirmable.
    """
    usuario = usuario or _usuario()
    conn = get_connection()
    try:
        _proyecto(conn, proyecto_id)
        _transaccion(conn)
        try:
            resumen = _confirmar_lote(conn, proyecto_id, uids, pagina, usuario)
            conn.execute("COMMIT")
        except Exception:
            if conn.in_transaction:
                conn.execute("ROLLBACK")
            raise
    finally:
        conn.close()
    return resumen


def _confirmar_lote(
    conn,
    proyecto_id: str,
    uids: Optional[List[str]],
    pagina: Optional[int],
    usuario: str,
) -> Dict:
    plano = _plano_vigente(conn, proyecto_id)
    sha = plano["vectorial_sha256"]

    if uids is not None:
        uids_unicos = list(dict.fromkeys(uids))
        if not uids_unicos:
            raise ErrorObra("No se indicaron elementos para confirmar.", 409)
        placeholders = ",".join("?" for _ in uids_unicos)
        filas = conn.execute(
            f"SELECT * FROM elementos_diseno WHERE proyecto_id = ? AND uid IN ({placeholders}) ORDER BY id_elemento, nivel_rango",
            (proyecto_id, *uids_unicos),
        ).fetchall()
    else:
        filas = conn.execute(
            "SELECT * FROM elementos_diseno WHERE proyecto_id = ? AND plano_id = ? ORDER BY id_elemento, nivel_rango",
            (proyecto_id, plano["id"]),
        ).fetchall()

    objetivo = []
    for e in filas:
        fuente = _cargar(e["fuente_json"], {})
        if not _es_ia(fuente):
            continue
        if pagina is not None and _pagina_de(fuente) != pagina:
            continue
        if (
            e["plano_id"] != plano["id"]
            or fuente.get("plano_id") != plano["id"]
            or fuente.get("sha256") != sha
            or fuente.get("revision") != plano["revision"]
        ):
            raise ErrorObra(
                "No se confirma: el plano vigente cambió desde que se extrajeron estos elementos. Vuelve a extraer.",
                409,
            )
        objetivo.append(e)

    if not objetivo:
        raise ErrorObra("No hay elementos IA pendientes para confirmar en este lote.", 409)

    dudas = _dudas_ia_abiertas(conn, proyecto_id)
    cache_prop: Dict = {}
    plan = []
    omitidos_por_duda_o_zona = 0

    for e in objetivo:
        evaluado = _evaluar_elemento(e, proyecto_id, sha, dudas, cache_prop)
        campos_ok = [c for c in evaluado["campos"] if c["confirmable_lote"]]
        for c in campos_ok:
            f_sha = (c["fuente"] or {}).get("sha256")
            if f_sha is not None and f_sha != sha:
                raise ErrorObra(
                    f"No se confirma: el sha256 del campo {c['campo']} de {e['id_elemento']} no coincide con el plano vigente.",
                    409,
                )
        omitidos_por_duda_o_zona += sum(
            1 for c in evaluado["campos"] if not c["confirmable_lote"] and c["estado"] != CONFIRMADO
        )
        identidad_ok = evaluado["identidad_pendiente"]
        if campos_ok or identidad_ok:
            plan.append((e, evaluado, campos_ok, identidad_ok))

    if not plan:
        raise ErrorObra(
            "No hay campos anclados ni identidad pendientes para confirmar en este lote (los campos visuales o con duda se confirman en Mesa de Dudas).",
            409,
        )

    lote = f"lote-ia-{uuid.uuid4().hex[:12]}"
    ahora = _ahora()
    por = por_confirmacion(usuario)
    elementos_confirmados = 0
    campos_confirmados = 0
    identidad_confirmada = 0

    for e, evaluado, campos_ok, identidad_ok in plan:
        uid = e["uid"]
        estado = _cargar(e["estado_campos_json"], {})
        fuente = _cargar(e["fuente_json"], {})
        valores_fuente = fuente.setdefault("valores", {})
        pag = evaluado["pagina"]

        for c in campos_ok:
            campo = c["campo"]
            estado[f"datos_diseno.{campo}"] = CONFIRMADO
            f_campo = valores_fuente.get(campo)
            if isinstance(f_campo, dict):
                f_campo["confirmado"] = {"lote": lote, "por": por, "en": ahora}
            else:
                valores_fuente[campo] = {"confirmado": {"lote": lote, "por": por, "en": ahora}}
            _auditar_campo(
                conn,
                usuario,
                ahora,
                uid,
                {
                    "lote": lote,
                    "tabla": fuente.get("tabla"),
                    "origen": fuente.get("extractor"),
                    "pagina": pag,
                    "hoja": e["hoja_plano_origen"],
                    "id_elemento": e["id_elemento"],
                    "nivel_rango": e["nivel_rango"],
                    "ejes": e["ejes"],
                    "campo": campo,
                    "valor": c["valor"],
                    "evidencia": c["evidencia"],
                    "fuente": c["fuente"],
                },
            )
            campos_confirmados += 1

        for campo_id in identidad_ok:
            estado[campo_id] = CONFIRMADO
            fuente_id = {
                "archivo": fuente.get("archivo"),
                "revision": fuente.get("revision"),
                "sha256": fuente.get("sha256"),
                "pagina": pag,
                "hoja": e["hoja_plano_origen"],
                "origen": fuente.get("extractor"),
                "bbox": fuente.get("bbox_id") if campo_id == "id_elemento" else None,
            }
            fuente.setdefault("identidad", {})[campo_id] = {
                "valor": e[campo_id],
                **fuente_id,
                "confirmado": {"lote": lote, "por": por, "en": ahora},
            }
            _auditar_campo(
                conn,
                usuario,
                ahora,
                uid,
                {
                    "lote": lote,
                    "tabla": fuente.get("tabla"),
                    "origen": fuente.get("extractor"),
                    "pagina": pag,
                    "hoja": e["hoja_plano_origen"],
                    "id_elemento": e["id_elemento"],
                    "nivel_rango": e["nivel_rango"],
                    "ejes": e["ejes"],
                    "campo": campo_id,
                    "valor": e[campo_id],
                    "fuente": fuente_id,
                },
            )
            identidad_confirmada += 1

        pendientes = sorted(k for k, v in estado.items() if v != CONFIRMADO)
        conn.execute(
            """UPDATE elementos_diseno
               SET estado_campos_json = ?, pendientes_json = ?, fuente_json = ?, actualizado = ?
               WHERE uid = ?""",
            (_json(estado), _json(pendientes), _json(fuente), ahora, uid),
        )
        elementos_confirmados += 1

    resumen = {
        "lote": lote,
        "elementos_confirmados": elementos_confirmados,
        "campos_confirmados": campos_confirmados,
        "identidad_confirmada": identidad_confirmada,
        "omitidos_por_duda_o_zona": omitidos_por_duda_o_zona,
    }
    conn.execute(
        "INSERT INTO auditoria (fecha_hora, usuario, modulo, accion, entidad_id, detalle_json) "
        "VALUES (?, ?, ?, 'CONFIRMAR_LOTE', ?, ?)",
        (ahora, usuario, MODULO, proyecto_id, _json({"tipo": "IA", "pagina": pagina, **resumen})),
    )
    return resumen
