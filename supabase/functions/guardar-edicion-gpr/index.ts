// Edge Function `guardar-edicion-gpr` — Guarda una edición hecha en CATDIC Suite (editado.png + edicion.json)
// en el bucket privado `gpr-escaneos` sin tocar nunca `original.png`, `ficha.json` ni `matriz.npz`.
// Misma autenticación que `subir-escaneo-gpr` (X-CATDIC-Campo-Token en public.campo_tokens).
// No rellena cantidad_varillas, espaciamiento_cm, diametro_est_mm ni picos_detectados_json (regla de Steven).
import "jsr:@supabase/functions-js/edge-runtime.d.ts";
import { createClient } from "jsr:@supabase/supabase-js@2";

const BUCKET = "gpr-escaneos";
const MAX_PNG_BYTES = 10 * 1024 * 1024;
const UUID_RE = /^[0-9a-f]{8}(-[0-9a-f]{4}){3}-[0-9a-f]{12}$/;
const RUTA_RE = /^[a-z0-9-]+\/[a-z0-9-]+\/[a-z0-9-]+$/;
const PNG_MAGIC = [0x89, 0x50, 0x4e, 0x47, 0x0d, 0x0a, 0x1a, 0x0a];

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
  const ruta = typeof d.ruta === "string" ? d.ruta.trim() : "";
  if (!UUID_RE.test(id) || !proyectoId || !RUTA_RE.test(ruta)) {
    return resp({ detail: "Identificador, obra o ruta no válidos." }, 400);
  }

  const editado = await leerPng(form.get("editado"));
  if (!editado) {
    return resp({ detail: "Imagen editado.png no válida o mayor de 10 MB." }, 400);
  }

  // Verificar que el escaneo existe en esa obra y pertenece exactamente a esa carpeta
  const { data: scanRow, error: eScan } = await sb
    .from("escaneos_gpr")
    .select("id, proyecto_id, radargrama_img_path, archivo_gpr_path")
    .eq("id", id)
    .eq("proyecto_id", proyectoId)
    .maybeSingle();
  if (eScan) return resp({ detail: eScan.message }, 500);
  if (!scanRow) return resp({ detail: "El escaneo GPR no existe en esta obra." }, 404);

  const imgPrev = String(scanRow.radargrama_img_path || "").trim().replace(/^\/+/, "");
  const fichaPrev = String(scanRow.archivo_gpr_path || "").trim().replace(/^\/+/, "");
  const pref = `${ruta}/`;
  if ((imgPrev && !imgPrev.startsWith(pref)) || (fichaPrev && !fichaPrev.startsWith(pref))) {
    return resp({ detail: "La ruta no coincide con la carpeta registrada del escaneo." }, 400);
  }

  const edicionObj = d.edicion && typeof d.edicion === "object" && !Array.isArray(d.edicion)
    ? (d.edicion as Record<string, unknown>)
    : {};
  const edicionBytes = new TextEncoder().encode(
    JSON.stringify({
      version: 1,
      scan_id: id,
      proyecto_id: proyectoId,
      ruta,
      guardado: new Date().toISOString(),
      ...edicionObj,
    }),
  );

  const editadoPath = `${ruta}/editado.png`;
  const edicionPath = `${ruta}/edicion.json`;

  const { error: ePng } = await sb.storage.from(BUCKET).upload(editadoPath, editado, {
    contentType: "image/png",
    upsert: true,
  });
  if (ePng) return resp({ detail: `Storage editado.png: ${ePng.message}` }, 500);

  const { error: eJson } = await sb.storage.from(BUCKET).upload(edicionPath, edicionBytes, {
    contentType: "application/json",
    upsert: true,
  });
  if (eJson) return resp({ detail: `Storage edicion.json: ${eJson.message}` }, 500);

  // Actualizar solo la ruta de la imagen editada y timestamp (nunca columnas de conteo automático)
  const { error: eUpd } = await sb
    .from("escaneos_gpr")
    .update({
      radargrama_img_path: editadoPath,
      procesado_en: new Date().toISOString(),
    })
    .eq("id", id)
    .eq("proyecto_id", proyectoId);
  if (eUpd) return resp({ detail: eUpd.message }, 500);

  return resp(
    { ok: true, id, ruta, radargrama_img_path: editadoPath, edicion_path: edicionPath },
    200,
  );
});
