-- Esquema de Base de Datos Compartida CATDIC (Campo + Suite + Visor GPR)
-- Compatible 100% con PostgreSQL 17 (Supabase y futuro Synology / servidor propio)

create table if not exists public.proyectos (
  id text primary key,
  nombre text not null,
  cliente text not null default '',
  ubicacion text not null default '',
  estado text not null default 'activo',
  creado_en timestamptz not null default now(),
  actualizado_en timestamptz not null default now()
);

create table if not exists public.usuarios (
  id uuid primary key default gen_random_uuid(),
  nombre text not null,
  correo text not null unique,
  rol_global text not null default 'ingeniero',
  activo boolean not null default true,
  creado_en timestamptz not null default now()
);

create table if not exists public.membresias (
  id uuid primary key default gen_random_uuid(),
  usuario_id uuid not null references public.usuarios(id) on delete cascade,
  proyecto_id text not null references public.proyectos(id) on delete cascade,
  rol_proyecto text not null default 'editor',
  creado_en timestamptz not null default now(),
  unique (usuario_id, proyecto_id)
);

create table if not exists public.plantas (
  id uuid primary key default gen_random_uuid(),
  proyecto_id text references public.proyectos(id) on delete set null,
  nivel text not null default '',
  nombre text not null default 'Planta',
  storage_path_original text not null default '',
  ancho_px integer not null default 0,
  alto_px integer not null default 0,
  creado_en timestamptz not null default now()
);

create table if not exists public.visitas (
  id uuid primary key default gen_random_uuid(),
  proyecto_id text references public.proyectos(id) on delete set null,
  usuario_id uuid references public.usuarios(id) on delete set null,
  id_cliente text not null,
  version_paquete integer not null default 1,
  sha256 text not null,
  modo text not null check (modo in ('supervision', 'levantamiento', 'visual_dimensional')),
  fecha_visita date,
  nivel text not null default '',
  clase text not null default '',
  nombre_visita text not null default '',
  obra_texto text not null default '',
  supervisores text not null default '',
  ing_campo text not null default '',
  fecha_vaciado text not null default '',
  autorizacion text not null default '',
  observaciones_bitacora text not null default '',
  estado_bandeja text not null default 'recibido',
  storage_path_planta_marcada text not null default '',
  storage_path_paquete_json text not null default '',
  recibido_en timestamptz not null default now()
);

create table if not exists public.elementos_campo (
  id uuid primary key default gen_random_uuid(),
  visita_id uuid not null references public.visitas(id) on delete cascade,
  proyecto_id text references public.proyectos(id) on delete set null,
  id_elemento_cliente text not null default '',
  orden integer not null default 1,
  tipo text not null default '',
  codigo text not null default '',
  nivel text not null default '',
  ejes_texto text not null default '',
  ejes_json jsonb not null default '{}'::jsonb,
  scanner_num text not null default '',
  estado text not null default '',
  mediciones text not null default '',
  dimensiones_json jsonb not null default '{}'::jsonb,
  armado_obra_json jsonb not null default '{}'::jsonb,
  hallazgos_visuales jsonb not null default '[]'::jsonb,
  descripcion text not null default '',
  creado_en timestamptz not null default now()
);

create table if not exists public.ruta_puntos (
  id uuid primary key default gen_random_uuid(),
  visita_id uuid not null references public.visitas(id) on delete cascade,
  planta_id uuid references public.plantas(id) on delete set null,
  elemento_id uuid references public.elementos_campo(id) on delete set null,
  orden integer not null default 1,
  coord_x double precision not null,
  coord_y double precision not null,
  tipo text not null default '',
  codigo text not null default '',
  ejes text not null default '',
  nivel text not null default ''
);

create table if not exists public.fotos_elemento (
  id uuid primary key default gen_random_uuid(),
  elemento_id uuid not null references public.elementos_campo(id) on delete cascade,
  numero_global integer not null,
  orden_en_elemento integer not null default 1,
  nombre_archivo text not null,
  storage_path text not null,
  hora_toma text not null default '',
  creado_en timestamptz not null default now()
);

create table if not exists public.escaneos_gpr (
  id uuid primary key default gen_random_uuid(),
  proyecto_id text references public.proyectos(id) on delete set null,
  elemento_id uuid references public.elementos_campo(id) on delete set null,
  scanner_num text not null,
  cara_escaneada text not null default '',
  direccion text not null default '',
  archivo_gpr_path text not null default '',
  radargrama_img_path text not null default '',
  cantidad_varillas integer,
  espaciamiento_cm numeric(8,2),
  recubrimiento_cm numeric(8,2),
  diametro_est_mm numeric(6,2),
  profundidad_max_cm numeric(8,2),
  picos_detectados_json jsonb not null default '[]'::jsonb,
  notas_tecnicas text not null default '',
  procesado_en timestamptz not null default now()
);

create table if not exists public.informes (
  id uuid primary key default gen_random_uuid(),
  proyecto_id text references public.proyectos(id) on delete set null,
  tipo_informe text not null default 'supervision',
  codigo_informe text not null default '',
  estado text not null default 'borrador',
  storage_path_docx text not null default '',
  storage_path_pdf text not null default '',
  generado_en timestamptz not null default now()
);

-- Índices para consultas rápidas e idempotencia
create index if not exists idx_visitas_idempotencia on public.visitas (id_cliente, sha256);
create index if not exists idx_visitas_proyecto_fecha on public.visitas (proyecto_id, fecha_visita desc);
create index if not exists idx_elementos_visita_orden on public.elementos_campo (visita_id, orden);
create index if not exists idx_elementos_proyecto_scanner on public.elementos_campo (proyecto_id, scanner_num) where scanner_num <> '';
create index if not exists idx_ruta_puntos_visita_orden on public.ruta_puntos (visita_id, orden);
create index if not exists idx_fotos_elemento on public.fotos_elemento (elemento_id, orden_en_elemento);
create index if not exists idx_gpr_proyecto_scanner on public.escaneos_gpr (proyecto_id, scanner_num);
create index if not exists idx_gpr_elemento on public.escaneos_gpr (elemento_id);

-- Seguridad: habilitar RLS en todas las tablas públicas (el backend accede vía conexión directa / service_role)
alter table public.proyectos enable row level security;
alter table public.usuarios enable row level security;
alter table public.membresias enable row level security;
alter table public.plantas enable row level security;
alter table public.visitas enable row level security;
alter table public.elementos_campo enable row level security;
alter table public.ruta_puntos enable row level security;
alter table public.fotos_elemento enable row level security;
alter table public.escaneos_gpr enable row level security;
alter table public.informes enable row level security;
