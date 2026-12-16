import "jsr:@supabase/functions-js/edge-runtime.d.ts";
import { createClient } from "jsr:@supabase/supabase-js@2";

const ALLOWED_BUCKETS = new Set(["suite-informes"]);
const MAX_PDF_BYTES = 30 * 1024 * 1024; // 30 MB (manual CATDIC)

async function sha256Hex(text: string): Promise<string> {
  const buf = await crypto.subtle.digest("SHA-256", new TextEncoder().encode(text));
  return Array.from(new Uint8Array(buf))
    .map((b) => b.toString(16).padStart(2, "0"))
    .join("");
}

function jsonResp(payload: Record<string, unknown>, status: number): Response {
  return new Response(JSON.stringify(payload), {
    status,
    headers: { "Content-Type": "application/json; charset=utf-8" },
  });
}

Deno.serve(async (req: Request) => {
  if (req.method !== "POST") {
    return jsonResp({ detail: "Método no permitido." }, 405);
  }
  const supabaseUrl = Deno.env.get("SUPABASE_URL") ?? "";
  const serviceKey = Deno.env.get("SUPABASE_SERVICE_ROLE_KEY") ?? "";
  if (!supabaseUrl || !serviceKey) {
    return jsonResp({ detail: "Entorno Supabase incompleto." }, 500);
  }
  const rawToken = (req.headers.get("X-CATDIC-Campo-Token") || "").trim();
  if (!rawToken) {
    return jsonResp({ detail: "Falta encabezado X-CATDIC-Campo-Token." }, 401);
  }

  const sb = createClient(supabaseUrl, serviceKey, {
    auth: { persistSession: false, autoRefreshToken: false },
  });

  const tokenHash = await sha256Hex(rawToken);
  const { data: tokenRow, error: tokErr } = await sb
    .from("campo_tokens")
    .select("id, activo")
    .eq("token_sha256", tokenHash)
    .eq("activo", true)
    .maybeSingle();

  if (tokErr || !tokenRow) {
    return jsonResp({ detail: "Token inválido o revocado." }, 401);
  }

  const url = new URL(req.url);
  const bucket = (url.searchParams.get("bucket") || "suite-informes").trim();
  const path = (url.searchParams.get("path") || "").trim().replace(/^\/+/, "");
  if (!ALLOWED_BUCKETS.has(bucket) || !path || path.includes("..") || !path.toLowerCase().endsWith(".pdf")) {
    return jsonResp({ detail: "Bucket o ruta PDF no válidos." }, 400);
  }

  const body = new Uint8Array(await req.arrayBuffer());
  if (body.byteLength === 0) {
    return jsonResp({ detail: "El PDF está vacío." }, 400);
  }
  if (body.byteLength > MAX_PDF_BYTES) {
    return jsonResp({ detail: "El PDF supera el límite de 30 MB." }, 413);
  }
  // Cabecera mágica %PDF-
  if (
    body.byteLength < 5 ||
    body[0] !== 0x25 ||
    body[1] !== 0x50 ||
    body[2] !== 0x44 ||
    body[3] !== 0x46 ||
    body[4] !== 0x2d
  ) {
    return jsonResp({ detail: "El contenido no es un archivo PDF válido." }, 400);
  }

  const { error: upErr } = await sb.storage.from(bucket).upload(path, body, {
    contentType: "application/pdf",
    upsert: false,
  });

  if (upErr) {
    const msg = String(upErr.message || upErr);
    const status = msg.toLowerCase().includes("already exists") || msg.includes("409") ? 409 : 500;
    return jsonResp({ detail: `Error subiendo PDF a Storage: ${msg}` }, status);
  }

  return jsonResp({ ok: true, bucket, path, bytes: body.byteLength }, 201);
});
