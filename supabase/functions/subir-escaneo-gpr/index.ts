// Edge Function `subir-escaneo-gpr` — Recibe copias de radargramas GPR (original.png, editado.png opcional,
// matriz.npz opcional, edicion.json opcional y ficha.json) desde gpr/subir_nube.py hacia el bucket privado
// `gpr-escaneos` y la tabla `public.escaneos_gpr`.
// Misma autenticación que `subir-informe-suite` (X-CATDIC-Campo-Token en public.campo_tokens).
// Repetir un envío actualiza el mismo escaneo (id = scan_id de Proceq) sin pisar columnas de análisis humano.
import "jsr:@supabase/functions-js/edge-runtime.d.ts";
import { createClient } from "jsr:@supabase/supabase-js@2";

const BUCKET = "gpr-escaneos";
const MAX_PNG_BYTES = 10 * 1024 * 1024;
const MAX_NPZ_BYTES = 10 * 1024 * 1024;
const MAX_JSON_BYTES = 1 * 1024 * 1024;
const UUID_RE = /^[0-9a-f]{8}(-[0-9a-f]{4}){3}-[0-9a-f]{12}$/;
const RUTA_RE = /^[a-z0-9-]+\/[a-z0-9-]+\/[a-z0-9-]+$/;
const PNG_MAGIC = [0x89, 0x50, 0x4e, 0x47, 0x0d, 0x0a, 0x1a, 0x0a];
const ZIP_MAGIC = [0x50, 0x4b, 0x03, 0x04];

const resp = (p: Record<string, unknown>, status: number) =>
  new Response(JSON.stringify(p), {
    status,
    headers: { "Content-Type": "application/json; charset=utf-8" },
  });

async function sha256Hex(t: string): Promise<string> {
  const b = await crypto.subtle.digest("SHA-256", new TextEncoder().encode(t));
  return Array.from(new Uint8Array(b)).map((x) => x.toString(16).padStart(2, "0")).join("");
}

async function leerPng(f: FormDataEntryValue | null): Promise<Uint8Array | null> {
  if (!(f instanceof File) || f.size === 0 || f.size > MAX_PNG_BYTES) return null;
  const b = new Uint8Array(await f.arrayBuffer());
  if (b.byteLength < PNG_MAGIC.length) return null;
  return PNG_MAGIC.every((x, i) => b[i] === x) ? b : null;
}

async function leerNpz(f: FormDataEntryValue | null): Promise<Uint8Array | null> {
  if (!(f instanceof File) || f.size === 0 || f.size > MAX_NPZ_BYTES) return null;
  const b = new Uint8Array(await f.arrayBuffer());
  if (b.byteLength < ZIP_MAGIC.length) return null;
  return ZIP_MAGIC.every((x, i) => b[i] === x) ? b : null;
}

async function leerJsonBytes(f: FormDataEntryValue | null): Promise<Uint8Array | null> {
  if (f === null) return null;
  let txt = "";
  if (f instanceof File) {
    if (f.size === 0 || f.size > MAX_JSON_BYTES) return null;
    txt = await f.text();
  } else if (typeof f === "string") {
    if (!f.trim() || f.length > MAX_JSON_BYTES) return null;
    txt = f;
  } else {
    return null;
  }
  try {
    const parsed = JSON.parse(txt);
    if (!parsed || typeof parsed !== "object" || Array.isArray(parsed)) return null;
    return new TextEncoder().encode(JSON.stringify(parsed));
  } catch {
    return null;
  }
}

Deno.serve(async (req: Request) => {
  if (req.method !== "POST") return resp({ detail: "Método no permitido." }, 405);

  const supabaseUrl = Deno.env.get("SUPABASE_URL") ?? "";
  const serviceKey = Deno.env.get("SUPABASE_SERVICE_ROLE_KEY") ?? "";
  if (!supabaseUrl || !serviceKey) return resp({ detail: "Entorno Supabase incompleto." }, 500);

  const token = (req.headers.get("X-CATDIC-Campo-Token") || "").trim();
  if (!token) return resp({ detail: "Falta encabezado X-CATDIC-Campo-Token." }, 401);

  const sb = createClient(supabaseUrl, serviceKey, {
    auth: { persistSession: false, autoRefreshToken: false },
  });

  const { data: tok, error: tokErr } = await sb
    .from("campo_tokens")
    .select("id, activo")
    .eq("token_sha256", await sha256Hex(token))
    .eq("activo", true)
    .maybeSingle();
  if (tokErr || !tok) return resp({ detail: "Token inválido o revocado." }, 401);

  let form: FormData;
  let d: Record<string, unknown>;
  try {
    form = await req.formData();
    const raw = JSON.parse(String(form.get("datos") || ""));
    if (!raw || typeof raw !== "object" || Array.isArray(raw)) {
      return resp({ detail: "Datos JSON no válidos." }, 400);
    }
    d = raw as Record<string, unknown>;
  } catch {
    return resp({ detail: "Formulario no válido." }, 400);
  }

  const id = typeof d.id === "string" ? d.id.trim().toLowerCase() : "";
  const proyectoId = typeof d.proyecto_id === "string" ? d.proyecto_id.trim() : "";
  const visita = typeof d.visita === "string" ? d.visita.trim() : "";
  const scannerNum = typeof d.scanner_num === "string" ? d.scanner_num.trim() : "";
  const ruta = typeof d.ruta === "string" ? d.ruta.trim() : "";

  if (!UUID_RE.test(id) || !RUTA_RE.test(ruta) || !proyectoId || !scannerNum || !visita) {
    return resp({ detail: "Datos no válidos." }, 400);
  }

  const original = await leerPng(form.get("original"));
  const tieneEditado = form.has("editado");
  const editado = tieneEditado ? await leerPng(form.get("editado")) : null;
  if (!original || (tieneEditado && !editado)) {
    return resp({ detail: "PNG no válido o mayor de 10 MB." }, 400);
  }

  const tieneMatriz = form.has("matriz");
  const matriz = tieneMatriz ? await leerNpz(form.get("matriz")) : null;
  if (tieneMatriz && !matriz) {
    return resp({ detail: "Archivo matriz.npz no válido o mayor de 10 MB." }, 400);
  }

  const tieneEdicion = form.has("edicion");
  const edicionBytes = tieneEdicion ? await leerJsonBytes(form.get("edicion")) : null;
  if (tieneEdicion && !edicionBytes) {
    return resp({ detail: "Archivo edicion.json no válido." }, 400);
  }

  const { data: obra, error: eObra } = await sb
    .from("proyectos")
    .select("id")
    .eq("id", proyectoId)
    .maybeSingle();
  if (eObra) return resp({ detail: eObra.message }, 500);
  if (!obra) return resp({ detail: "La obra no existe en la suite." }, 422);

  // Elemento de campo: última versión de ESA visita. El número solo no basta, se repite entre edificios.
  const { data: paq, error: ePaq } = await sb
    .from("campo_paquetes_v3")
    .select("id")
    .eq("proyecto_id", proyectoId)
    .eq("nombre_visita", visita)
    .order("version_paquete", { ascending: false })
    .order("recibido_en", { ascending: false })
    .limit(1);
  if (ePaq) return resp({ detail: ePaq.message }, 500);

  let elemento: string | null = null;
  if (paq?.length) {
    const { data: els, error: eEl } = await sb
      .from("elementos_campo")
      .select("id")
      .eq("paquete_v3_id", paq[0].id)
      .eq("scanner_num", scannerNum);
    if (eEl) return resp({ detail: eEl.message }, 500);
    if (els?.length === 1) elemento = els[0].id;
  }

  const fichaBase = d.ficha && typeof d.ficha === "object" && !Array.isArray(d.ficha)
    ? (d.ficha as Record<string, unknown>)
    : {};
  const fichaBytes = new TextEncoder().encode(
    JSON.stringify({
      ...fichaBase,
      proyecto_gpr: d.proyecto_gpr ?? null,
      carpeta: d.carpeta ?? null,
      visita,
      tiene_matriz: Boolean(matriz || fichaBase.tiene_matriz),
    }),
  );

  const subir: [string, Uint8Array, string][] = [
    ["original.png", original, "image/png"],
    ["ficha.json", fichaBytes, "application/json"],
  ];
  if (editado) subir.push(["editado.png", editado, "image/png"]);
  if (matriz) subir.push(["matriz.npz", matriz, "application/octet-stream"]);
  if (edicionBytes) subir.push(["edicion.json", edicionBytes, "application/json"]);

  for (const [nombre, bytes, contentType] of subir) {
    const { error } = await sb.storage.from(BUCKET).upload(`${ruta}/${nombre}`, bytes, {
      contentType,
      upsert: true,
    });
    if (error) return resp({ detail: `Storage ${nombre}: ${error.message}` }, 500);
  }

  // Solo columnas propias: no pisa cara_escaneada, direccion ni las cantidades/diámetros (regla de Steven).
  const prof = Number(fichaBase.max_depth_m);
  const { error: eUpsert } = await sb.from("escaneos_gpr").upsert(
    {
      id,
      proyecto_id: proyectoId,
      elemento_id: elemento,
      scanner_num: scannerNum,
      archivo_gpr_path: `${ruta}/ficha.json`,
      radargrama_img_path: `${ruta}/${editado ? "editado" : "original"}.png`,
      profundidad_max_cm: Number.isFinite(prof) && prof > 0 ? Math.round(prof * 1e4) / 100 : null,
      procesado_en: new Date().toISOString(),
    },
    { onConflict: "id" },
  );
  if (eUpsert) return resp({ detail: eUpsert.message }, 500);

  return resp({ ok: true, id, elemento_id: elemento, ruta, tiene_matriz: Boolean(matriz) }, 200);
});
