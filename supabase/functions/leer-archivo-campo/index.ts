import "jsr:@supabase/functions-js/edge-runtime.d.ts";
import { createClient } from "jsr:@supabase/supabase-js@2";

const ALLOWED_BUCKETS = new Set(["campo-imagenes", "gpr-escaneos", "suite-informes"]);

async function sha256Hex(text: string): Promise<string> {
  const buf = await crypto.subtle.digest("SHA-256", new TextEncoder().encode(text));
  return Array.from(new Uint8Array(buf))
    .map((b) => b.toString(16).padStart(2, "0"))
    .join("");
}

function contentTypeFor(path: string): string {
  const lower = path.toLowerCase();
  if (lower.endsWith(".jpg") || lower.endsWith(".jpeg")) return "image/jpeg";
  if (lower.endsWith(".png")) return "image/png";
  if (lower.endsWith(".webp")) return "image/webp";
  if (lower.endsWith(".pdf")) return "application/pdf";
  if (lower.endsWith(".json")) return "application/json; charset=utf-8";
  if (lower.endsWith(".csv")) return "text/csv; charset=utf-8";
  return "application/octet-stream";
}

function jsonErr(detail: string, status: number): Response {
  return new Response(JSON.stringify({ detail }), {
    status,
    headers: { "Content-Type": "application/json" },
  });
}

Deno.serve(async (req: Request) => {
  if (req.method !== "GET") {
    return jsonErr("Método no permitido.", 405);
  }
  const supabaseUrl = Deno.env.get("SUPABASE_URL") ?? "";
  const serviceKey = Deno.env.get("SUPABASE_SERVICE_ROLE_KEY") ?? "";
  if (!supabaseUrl || !serviceKey) {
    return jsonErr("Entorno Supabase incompleto.", 500);
  }
  const rawToken = (req.headers.get("X-CATDIC-Campo-Token") || "").trim();
  if (!rawToken) {
    return jsonErr("Falta encabezado X-CATDIC-Campo-Token.", 401);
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
    return jsonErr("Token inválido o revocado.", 401);
  }

  const url = new URL(req.url);
  const bucket = (url.searchParams.get("bucket") || "campo-imagenes").trim();
  const path = (url.searchParams.get("path") || "").trim().replace(/^\/+/, "");
  if (!ALLOWED_BUCKETS.has(bucket) || !path || path.includes("..")) {
    return jsonErr("Bucket o ruta no válidos.", 400);
  }

  const { data: blob, error: dlErr } = await sb.storage.from(bucket).download(path);
  if (dlErr || !blob) {
    return jsonErr("Archivo no encontrado en Storage.", 404);
  }

  return new Response(blob, {
    status: 200,
    headers: {
      "Content-Type": contentTypeFor(path),
      "Cache-Control": "private, max-age=300",
    },
  });
});
