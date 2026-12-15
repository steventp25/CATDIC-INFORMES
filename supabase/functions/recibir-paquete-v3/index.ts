import "jsr:@supabase/functions-js/edge-runtime.d.ts";
import { createClient } from "npm:@supabase/supabase-js@2";

const CORS_HEADERS: Record<string, string> = {
  "Access-Control-Allow-Origin": "*",
  "Access-Control-Allow-Methods": "GET, POST, OPTIONS",
  "Access-Control-Allow-Headers":
    "Content-Type, Authorization, apikey, X-CATDIC-Peticion, X-CATDIC-Campo-Token, X-Catdic-Paquete-Sha256",
};

const FORMATO_PAQUETE = "catdic-paquete-visita";
const MODOS_VALIDOS = new Set(["supervision", "levantamiento", "visual_dimensional"]);
const CLAVES_FIRMA_PROHIBIDAS = new Set([
  "firma",
  "firmas",
  "firma_supervisor",
  "firma_residente",
  "ephemeralSigSupervisor",
  "ephemeralSigResidente",
]);

function jsonResp(body: unknown, status = 200) {
  return new Response(JSON.stringify(body), {
    status,
    headers: { ...CORS_HEADERS, "Content-Type": "application/json" },
  });
}

async function sha256Hex(data: Uint8Array | string): Promise<string> {
  const bytes = typeof data === "string" ? new TextEncoder().encode(data) : data;
  const hashBuf = await crypto.subtle.digest("SHA-256", bytes);
  return Array.from(new Uint8Array(hashBuf))
    .map((b) => b.toString(16).padStart(2, "0"))
    .join("");
}

function limpiarSeg(texto: string, fallback = "SIN_NOMBRE"): string {
  const limpio = (texto || "")
    .trim()
    .replace(/[^A-Za-z0-9._-]+/g, "_")
    .replace(/^[._-]+|[._-]+$/g, "");
  return (limpio.slice(0, 64) || fallback).toUpperCase();
}

function decodeBase64DataUrl(val: unknown): Uint8Array | null {
  if (typeof val !== "string" || !val.trim()) return null;
  let s = val.trim();
  const commaIdx = s.indexOf(",");
  if (commaIdx !== -1 && s.toLowerCase().startsWith("data:")) {
    s = s.slice(commaIdx + 1);
  }
  s = s.replace(/\s+/g, "");
  try {
    const bin = atob(s);
    const out = new Uint8Array(bin.length);
    for (let i = 0; i < bin.length; i++) out[i] = bin.charCodeAt(i);
    return out;
  } catch {
    return null;
  }
}

function csvCell(v: unknown): string {
  const s = String(v ?? "");
  if (/[",\r\n]/.test(s)) return `"${s.replace(/"/g, '""')}"`;
  return s;
}

Deno.serve(async (req: Request) => {
  if (req.method === "OPTIONS") {
    return new Response("ok", { status: 200, headers: CORS_HEADERS });
  }

  const supabaseUrl = Deno.env.get("SUPABASE_URL") ?? "";
  const serviceKey = Deno.env.get("SUPABASE_SERVICE_ROLE_KEY") ?? "";
  if (!supabaseUrl || !serviceKey) {
    return jsonResp({ detail: "Entorno Supabase incompleto." }, 500);
  }
  const sb = createClient(supabaseUrl, serviceKey, {
    auth: { persistSession: false, autoRefreshToken: false },
  });

  // 1. Autenticación obligatoria por X-CATDIC-Campo-Token (hash SHA-256 contra public.campo_tokens)
  const rawToken = (req.headers.get("X-CATDIC-Campo-Token") || "").trim();
  if (!rawToken) {
    return jsonResp({ detail: "Falta encabezado X-CATDIC-Campo-Token." }, 401);
  }
  const tokenHash = await sha256Hex(rawToken);
  const { data: tokenRow, error: tokErr } = await sb
    .from("campo_tokens")
    .select("id, usuario_id, etiqueta, activo")
    .eq("token_sha256", tokenHash)
    .eq("activo", true)
    .maybeSingle();

  if (tokErr || !tokenRow) {
    return jsonResp({ detail: "Token de CATDIC Campo inválido o revocado." }, 401);
  }

  // Actualizar último uso en segundo plano (sin bloquear respuesta)
  sb.from("campo_tokens")
    .update({ ultimo_uso_en: new Date().toISOString() })
    .eq("id", tokenRow.id)
    .then(() => {});

  // GET: listar proyectos disponibles / probar conexión
  if (req.method === "GET") {
    const { data: proyectos, error: pErr } = await sb
      .from("proyectos")
      .select("id, nombre")
      .order("nombre", { ascending: true });
    if (pErr) return jsonResp({ detail: pErr.message }, 500);
    return jsonResp({
      status: "ok",
      conectado: true,
      etiqueta_token: tokenRow.etiqueta,
      proyectos: proyectos || [],
    });
  }

  if (req.method !== "POST") {
    return jsonResp({ detail: "Método no permitido." }, 405);
  }

  // 2. Leer cuerpo y verificar SHA-256
  const rawBytes = new Uint8Array(await req.arrayBuffer());
  if (rawBytes.byteLength > 55 * 1024 * 1024) {
    return jsonResp({ detail: "El paquete supera el límite permitido." }, 413);
  }

  const sha256 = await sha256Hex(rawBytes);
  const headerSha = (req.headers.get("X-Catdic-Paquete-Sha256") || "").trim().toLowerCase();
  if (headerSha && headerSha !== sha256) {
    return jsonResp({ detail: "SHA-256 no coincide con el encabezado enviado." }, 400);
  }

  let datos: Record<string, unknown>;
  try {
    datos = JSON.parse(new TextDecoder().decode(rawBytes));
  } catch (e) {
    return jsonResp({ detail: `JSON inválido: ${String(e)}` }, 400);
  }

  if (!datos || typeof datos !== "object" || datos.formato !== FORMATO_PAQUETE || datos.version !== 3) {
    return jsonResp({ detail: "Formato o versión inválida (se requiere catdic-paquete-visita v3)." }, 400);
  }

  const visita = datos.visita as Record<string, unknown> | undefined;
  if (!visita || typeof visita !== "object") {
    return jsonResp({ detail: "Falta bloque 'visita'." }, 400);
  }

  // Regla de oro: jamás aceptar firmas efímeras
  for (const k of CLAVES_FIRMA_PROHIBIDAS) {
    if (k in datos || k in visita) {
      return jsonResp({ detail: "El paquete no puede incluir firmas de Bitácora (son efímeras)." }, 400);
    }
  }

  const idCliente = typeof visita.id_cliente === "string" ? visita.id_cliente.trim() : "";
  const modo = typeof visita.modo === "string" ? visita.modo.trim().toLowerCase() : "";
  if (!idCliente) return jsonResp({ detail: "Falta visita.id_cliente." }, 400);
  if (!MODOS_VALIDOS.has(modo)) return jsonResp({ detail: `Modo inválido: ${modo}` }, 400);

  const elementos = Array.isArray(datos.elementos) ? (datos.elementos as Record<string, unknown>[]) : [];
  if (!elementos.length) return jsonResp({ detail: "El paquete v3 debe incluir al menos 1 elemento." }, 400);

  let totalFotos = 0;
  for (const el of elementos) {
    const fotos = Array.isArray(el.fotos) ? el.fotos : [];
    totalFotos += fotos.length;
  }

  const usuarioId = String(tokenRow.usuario_id || "1");
  const obra = (typeof datos.obra === "string" ? datos.obra.trim() : "") || "SIN_OBRA";
  const fechaVisita = typeof visita.fecha === "string" ? visita.fecha.trim() : "";
  const nombreVisita = (typeof visita.nombre === "string" ? visita.nombre.trim() : "") || "Visita sin título";

  // 3. Idempotencia por (usuario_id, id_cliente, sha256)
  const { data: existente } = await sb
    .from("campo_paquetes_v3")
    .select("*")
    .eq("usuario_id", usuarioId)
    .eq("id_cliente", idCliente)
    .eq("sha256", sha256)
    .maybeSingle();

  if (existente) {
    return jsonResp(
      {
        status: "ok",
        duplicado: true,
        id: existente.id,
        version_paquete: existente.version_paquete,
        proyecto_id: existente.proyecto_id,
        modo: existente.modo,
        estado_bandeja: existente.estado_bandeja,
        total_elementos: existente.total_elementos,
        total_fotos: existente.total_fotos,
        sha256: existente.sha256,
        recibido_en: existente.recibido_en,
      },
      200
    );
  }

  // 4. Resolver proyecto_id contra public.proyectos
  let proyectoId: string | null = null;
  const reqProyId = typeof datos.proyecto_suite_id === "string" ? datos.proyecto_suite_id.trim() : "";
  if (reqProyId) {
    const { data: pExact } = await sb.from("proyectos").select("id").eq("id", reqProyId).maybeSingle();
    if (pExact) proyectoId = pExact.id;
  }
  if (!proyectoId && obra) {
    const { data: allProys } = await sb.from("proyectos").select("id, nombre");
    const matches = (allProys || []).filter(
      (p) => typeof p.nombre === "string" && p.nombre.trim().toLowerCase() === obra.toLowerCase()
    );
    if (matches.length === 1) proyectoId = matches[0].id;
  }

  // Calcular siguiente versión
  const { data: prevVersions } = await sb
    .from("campo_paquetes_v3")
    .select("version_paquete")
    .eq("usuario_id", usuarioId)
    .eq("id_cliente", idCliente)
    .order("version_paquete", { ascending: false })
    .limit(1);

  const versionPaquete = prevVersions && prevVersions.length ? Number(prevVersions[0].version_paquete) + 1 : 1;
  const estadoBandeja = !proyectoId
    ? "pendiente_asignar"
    : modo === "levantamiento" || modo === "visual_dimensional"
    ? "sin_procesar"
    : "recibido";

  const paqueteId = `pv3_${crypto.randomUUID().replace(/-/g, "").slice(0, 12)}`;
  const ahora = new Date().toISOString();
  const folderSeg = limpiarSeg(proyectoId || obra, "SIN_ASIGNAR");
  const visitaSeg = `${limpiarSeg(idCliente, "VISITA")}_v${versionPaquete}`;
  const baseStorageDir = `${folderSeg}/${visitaSeg}`;

  const archivosSubidos: string[] = [];
  const uploadFile = async (relPath: string, bytes: Uint8Array, contentType: string) => {
    const fullPath = `${baseStorageDir}/${relPath}`;
    const { error } = await sb.storage.from("campo-imagenes").upload(fullPath, bytes, {
      contentType,
      upsert: true,
    });
    if (!error) archivosSubidos.push(fullPath);
    return error ? "" : fullPath;
  };

  // 5. Subir planta marcada y original si viene ruta_planta
  const rutaPlanta = datos.ruta_planta && typeof datos.ruta_planta === "object"
    ? (datos.ruta_planta as Record<string, unknown>)
    : null;
  let storagePathMarcada = "";
  let storagePathOriginal = "";

  if (rutaPlanta) {
    const marcadaBytes = decodeBase64DataUrl(rutaPlanta.planta_marcada_data_url);
    const origBytes = decodeBase64DataUrl(rutaPlanta.planta_original_data_url);
    if (marcadaBytes) {
      storagePathMarcada = await uploadFile("00_PLANTA_RUTA_MARCADA.jpg", marcadaBytes, "image/jpeg");
    }
    if (origBytes) {
      storagePathOriginal = await uploadFile("00_PLANTA_ORIGINAL.jpg", origBytes, "image/jpeg");
    }
  }

  // 6. Insertar cabecera en campo_paquetes_v3
  const { error: insPkgErr } = await sb.from("campo_paquetes_v3").insert({
    id: paqueteId,
    usuario_id: usuarioId,
    id_cliente: idCliente,
    sha256,
    version_paquete: versionPaquete,
    proyecto_id: proyectoId,
    obra,
    modo,
    fecha_visita: fechaVisita,
    nombre_visita: nombreVisita,
    estado_bandeja: estadoBandeja,
    total_elementos: elementos.length,
    total_fotos: totalFotos,
    ruta_archivo: `${baseStorageDir}/00_RUTA_SUITE.json`,
    recibido_en: ahora,
  });

  if (insPkgErr) {
    return jsonResp({ detail: `Error guardando paquete v3: ${insPkgErr.message}` }, 500);
  }

  // 7. Subir fotos nombradas y registrar en plantas / elementos_campo / fotos_elemento / ruta_puntos
  let plantaUuid: string | null = null;
  if (rutaPlanta && proyectoId) {
    const { data: plRow } = await sb
      .from("plantas")
      .insert({
        proyecto_id: proyectoId,
        visita_id: null,
        paquete_v3_id: paqueteId,
        nivel: String(visita.nivel || "").trim().toUpperCase(),
        nombre: String(rutaPlanta.planta_nombre || "Planta").trim(),
        storage_path_original: storagePathOriginal,
        storage_path_marcada: storagePathMarcada,
        mostrar_linea: Boolean(rutaPlanta.mostrar_linea ?? true),
        ancho_px: Number(rutaPlanta.planta_ancho || 0) || null,
        alto_px: Number(rutaPlanta.planta_alto || 0) || null,
      })
      .select("id")
      .single();
    if (plRow) plantaUuid = plRow.id;
  }

  const csvRows: string[] = [
    ["Orden", "Tipo", "ID", "Nivel", "Ejes", "Scanner", "Dimensiones", "Estado", "Observacion", "Fotos"].join(","),
  ];
  const elementosResumen: Record<string, unknown>[] = [];
  const clientElemIdToUuid = new Map<string, string>();

  for (let i = 0; i < elementos.length; i++) {
    const el = elementos[i];
    const orden = Number(el.orden || i + 1);
    const tipo = String(el.tipo || "").trim();
    const codigo = String(el.id || "").trim();
    const nivel = String(el.nivel || "").trim();
    let ejesTxt = String(el.ejes_texto || "").trim();
    if (["pendiente de verificar", "—", "-", "n/a"].includes(ejesTxt.toLowerCase())) ejesTxt = "";
    const scanner = String(el.scanner_num || "").trim();
    const mediciones = String(el.mediciones || "").trim();
    const estado = String(el.estado || "").trim();
    const descripcion = String(el.descripcion || "").trim();
    const idElemCliente = String(el.id_elemento_cliente || `itm_${orden}`);

    let elemUuid: string | null = null;
    if (proyectoId) {
      const { data: elRow } = await sb
        .from("elementos_campo")
        .insert({
          proyecto_id: proyectoId,
          visita_id: null,
          paquete_v3_id: paqueteId,
          orden,
          tipo,
          codigo,
          nivel,
          ejes_texto: ejesTxt,
          ejes_json: el.ejes && typeof el.ejes === "object" ? el.ejes : {},
          scanner_num: scanner,
          estado,
          mediciones,
          dimensiones_json: el.dimensiones && typeof el.dimensiones === "object" ? el.dimensiones : {},
          armado_obra_json: el.obra && typeof el.obra === "object" ? el.obra : {},
          hallazgos_visuales: Array.isArray(el.hallazgos_visuales) ? el.hallazgos_visuales : [],
          descripcion,
        })
        .select("id")
        .single();
      if (elRow) {
        elemUuid = elRow.id;
        clientElemIdToUuid.set(idElemCliente, elRow.id);
      }
    }

    const parts = [String(orden).padStart(2, "0")];
    if (tipo) parts.push(limpiarSeg(tipo, "ELEM"));
    if (codigo) parts.push(limpiarSeg(codigo, ""));
    if (ejesTxt) parts.push(limpiarSeg(ejesTxt.replace(/^EJE\s+/i, ""), ""));
    if (scanner) parts.push(`SCANNER-${limpiarSeg(scanner, "")}`);
    const baseName = parts.filter(Boolean).join("_");

    const fotosRel: string[] = [];
    const fotosArr = Array.isArray(el.fotos) ? (el.fotos as Record<string, unknown>[]) : [];
    for (let j = 0; j < fotosArr.length; j++) {
      const f = fotosArr[j];
      const imgBytes = decodeBase64DataUrl(f.base64);
      if (!imgBytes) continue;
      const fname = `${baseName}_f${j + 1}.jpg`;
      const storedPath = await uploadFile(`FOTOS/${fname}`, imgBytes, "image/jpeg");
      if (storedPath) {
        fotosRel.push(`FOTOS/${fname}`);
        if (elemUuid) {
          await sb.from("fotos_elemento").insert({
            elemento_id: elemUuid,
            numero_global: Number(f.numero || j + 1),
            orden_en_elemento: j + 1,
            nombre_archivo: fname,
            storage_path: storedPath,
            hora_toma: String(f.hora || ""),
          });
        }
      }
    }

    csvRows.push(
      [orden, tipo, codigo, nivel, ejesTxt, scanner, mediciones, estado, descripcion, fotosRel.join("; ")]
        .map(csvCell)
        .join(",")
    );
    elementosResumen.push({
      orden,
      id_elemento_cliente: idElemCliente,
      tipo,
      codigo,
      nivel,
      ejes_texto: ejesTxt,
      scanner_num: scanner,
      mediciones,
      estado,
      descripcion,
      fotos: fotosRel,
    });
  }

  // Insertar puntos de la ruta si hay planta y proyecto
  if (rutaPlanta && proyectoId && Array.isArray(rutaPlanta.puntos)) {
    const puntosInsert = (rutaPlanta.puntos as Record<string, unknown>[]).map((pt, idx) => ({
      proyecto_id: proyectoId,
      visita_id: null,
      paquete_v3_id: paqueteId,
      planta_id: plantaUuid,
      elemento_id: pt.item_id ? clientElemIdToUuid.get(String(pt.item_id)) || null : null,
      id_punto_cliente: String(pt.id || `rpt_${idx + 1}`),
      orden: Number(pt.orden || idx + 1),
      coord_x: Number(pt.x || 0),
      coord_y: Number(pt.y || 0),
      tipo: String(pt.tipo || ""),
      codigo: String(pt.codigo || ""),
      ejes: String(pt.ejes || ""),
      nivel: String(pt.nivel || ""),
    }));
    if (puntosInsert.length) {
      await sb.from("ruta_puntos").insert(puntosInsert);
    }
  }

  // Subir 00_TABLA_RUTA.csv (con BOM UTF-8) y 00_RUTA_SUITE.json
  const csvBytes = new TextEncoder().encode("\uFEFF" + csvRows.join("\r\n"));
  await uploadFile("00_TABLA_RUTA.csv", csvBytes, "text/csv; charset=utf-8");

  const resumenJson = new TextEncoder().encode(
    JSON.stringify(
      {
        paquete_v3_id: paqueteId,
        obra,
        proyecto_id: proyectoId,
        modo,
        fecha_visita: fechaVisita,
        nombre_visita: nombreVisita,
        id_cliente: idCliente,
        storage_planta_marcada: storagePathMarcada || null,
        storage_planta_original: storagePathOriginal || null,
        elementos: elementosResumen,
      },
      null,
      2
    )
  );
  await uploadFile("00_RUTA_SUITE.json", resumenJson, "application/json");

  return jsonResp(
    {
      status: "ok",
      duplicado: false,
      id: paqueteId,
      version_paquete: versionPaquete,
      proyecto_id: proyectoId,
      modo,
      estado_bandeja: estadoBandeja,
      total_elementos: elementos.length,
      total_fotos: totalFotos,
      sha256,
      recibido_en: ahora,
      carpeta_storage: baseStorageDir,
      archivos_subidos: archivosSubidos.length,
    },
    201
  );
});
