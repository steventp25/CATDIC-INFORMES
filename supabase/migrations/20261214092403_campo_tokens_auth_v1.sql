-- Tabla de tokens de acceso para dispositivos CATDIC Campo (solo hash SHA-256, nunca texto plano)
create table if not exists public.campo_tokens (
  id uuid primary key default gen_random_uuid(),
  etiqueta text not null,
  usuario_id text not null default '1',
  token_sha256 text not null unique,
  activo boolean not null default true,
  creado_en timestamptz not null default now(),
  ultimo_uso_en timestamptz
);

alter table public.campo_tokens enable row level security;

-- Nota de seguridad: los tokens de dispositivo se provisionan fuera de git (nunca se commitean valores ni hashes de producción).
