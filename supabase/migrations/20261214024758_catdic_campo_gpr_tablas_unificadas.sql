-- Migración 2: Tablas compartidas de CATDIC Campo + Visor GPR + Informes Nube
-- Incluye los 3 ajustes aprobados con Chat CATDIC-CAMPO (2026-12-13):
--   1) paquete_v3_id TEXT (indexado) + visita_id TEXT nullable en plantas, ruta_puntos y elementos_campo
--   2) storage_path_marcada y mostrar_linea en plantas
--   3) id_punto_cliente en ruta_puntos; cara_escaneada y direccion en escaneos_gpr

CREATE TABLE public.plantas (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    proyecto_id TEXT NOT NULL REFERENCES public.proyectos(id) ON DELETE CASCADE,
    visita_id TEXT REFERENCES public.visitas(id) ON DELETE CASCADE,
    paquete_v3_id TEXT,
    nivel TEXT NOT NULL DEFAULT '',
    nombre TEXT NOT NULL DEFAULT '',
    storage_path_original TEXT NOT NULL DEFAULT '',
    storage_path_marcada TEXT NOT NULL DEFAULT '',
    mostrar_linea BOOLEAN NOT NULL DEFAULT TRUE,
    ancho_px INTEGER,
    alto_px INTEGER,
    creado_en TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX idx_plantas_proyecto ON public.plantas(proyecto_id);
CREATE INDEX idx_plantas_visita ON public.plantas(visita_id);
CREATE INDEX idx_plantas_paquete_v3 ON public.plantas(paquete_v3_id);

CREATE TABLE public.elementos_campo (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    proyecto_id TEXT NOT NULL REFERENCES public.proyectos(id) ON DELETE CASCADE,
    visita_id TEXT REFERENCES public.visitas(id) ON DELETE CASCADE,
    paquete_v3_id TEXT,
    orden INTEGER NOT NULL DEFAULT 1,
    tipo TEXT NOT NULL,
    codigo TEXT NOT NULL DEFAULT '',
    nivel TEXT NOT NULL DEFAULT '',
    ejes_texto TEXT NOT NULL DEFAULT '',
    ejes_json JSONB NOT NULL DEFAULT '{}'::jsonb,
    scanner_num TEXT NOT NULL DEFAULT '',
    estado TEXT NOT NULL DEFAULT '',
    mediciones TEXT NOT NULL DEFAULT '',
    dimensiones_json JSONB NOT NULL DEFAULT '{}'::jsonb,
    armado_obra_json JSONB NOT NULL DEFAULT '{}'::jsonb,
    hallazgos_visuales JSONB NOT NULL DEFAULT '[]'::jsonb,
    descripcion TEXT NOT NULL DEFAULT '',
    creado_en TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX idx_elementos_campo_proyecto ON public.elementos_campo(proyecto_id);
CREATE INDEX idx_elementos_campo_visita ON public.elementos_campo(visita_id);
CREATE INDEX idx_elementos_campo_paquete_v3 ON public.elementos_campo(paquete_v3_id);
CREATE INDEX idx_elementos_campo_scanner ON public.elementos_campo(proyecto_id, scanner_num) WHERE scanner_num <> '';

CREATE TABLE public.ruta_puntos (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    proyecto_id TEXT NOT NULL REFERENCES public.proyectos(id) ON DELETE CASCADE,
    visita_id TEXT REFERENCES public.visitas(id) ON DELETE CASCADE,
    paquete_v3_id TEXT,
    planta_id UUID REFERENCES public.plantas(id) ON DELETE CASCADE,
    elemento_id UUID REFERENCES public.elementos_campo(id) ON DELETE SET NULL,
    id_punto_cliente TEXT NOT NULL DEFAULT '',
    orden INTEGER NOT NULL DEFAULT 1,
    coord_x DOUBLE PRECISION NOT NULL,
    coord_y DOUBLE PRECISION NOT NULL,
    tipo TEXT NOT NULL DEFAULT '',
    codigo TEXT NOT NULL DEFAULT '',
    ejes TEXT NOT NULL DEFAULT '',
    nivel TEXT NOT NULL DEFAULT '',
    creado_en TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX idx_ruta_puntos_visita ON public.ruta_puntos(visita_id);
CREATE INDEX idx_ruta_puntos_planta ON public.ruta_puntos(planta_id);
CREATE INDEX idx_ruta_puntos_paquete_v3 ON public.ruta_puntos(paquete_v3_id);

CREATE TABLE public.fotos_elemento (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    elemento_id UUID NOT NULL REFERENCES public.elementos_campo(id) ON DELETE CASCADE,
    numero_global INTEGER NOT NULL DEFAULT 1,
    orden_en_elemento INTEGER NOT NULL DEFAULT 1,
    nombre_archivo TEXT NOT NULL DEFAULT '',
    storage_path TEXT NOT NULL DEFAULT '',
    hora_toma TEXT NOT NULL DEFAULT '',
    creado_en TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX idx_fotos_elemento_el ON public.fotos_elemento(elemento_id);

CREATE TABLE public.escaneos_gpr (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    proyecto_id TEXT NOT NULL REFERENCES public.proyectos(id) ON DELETE CASCADE,
    elemento_id UUID REFERENCES public.elementos_campo(id) ON DELETE SET NULL,
    scanner_num TEXT NOT NULL DEFAULT '',
    cara_escaneada TEXT NOT NULL DEFAULT '',
    direccion TEXT NOT NULL DEFAULT '',
    archivo_gpr_path TEXT NOT NULL DEFAULT '',
    radargrama_img_path TEXT NOT NULL DEFAULT '',
    cantidad_varillas INTEGER,
    espaciamiento_cm NUMERIC(8,2),
    recubrimiento_cm NUMERIC(8,2),
    diametro_est_mm NUMERIC(6,2),
    profundidad_max_cm NUMERIC(8,2),
    picos_detectados_json JSONB NOT NULL DEFAULT '[]'::jsonb,
    notas_tecnicas TEXT NOT NULL DEFAULT '',
    procesado_en TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX idx_escaneos_gpr_proyecto_scanner ON public.escaneos_gpr(proyecto_id, scanner_num);
CREATE INDEX idx_escaneos_gpr_elemento ON public.escaneos_gpr(elemento_id);

CREATE TABLE public.informes_nube (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    proyecto_id TEXT NOT NULL REFERENCES public.proyectos(id) ON DELETE CASCADE,
    visita_id TEXT REFERENCES public.visitas(id) ON DELETE SET NULL,
    tipo_informe TEXT NOT NULL DEFAULT 'STP-MIVED',
    codigo_informe TEXT NOT NULL DEFAULT '',
    version_informe INTEGER NOT NULL DEFAULT 1,
    estado TEXT NOT NULL DEFAULT 'Generado',
    storage_path_docx TEXT NOT NULL DEFAULT '',
    storage_path_pdf TEXT NOT NULL DEFAULT '',
    generado_en TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX idx_informes_nube_proyecto ON public.informes_nube(proyecto_id);

-- Seguridad: habilitar RLS en todas las tablas públicas (bloquea acceso anónimo PostgREST;
-- el backend FastAPI y service_role operan con autenticación propia F2 sin exposición pública).
DO $$
DECLARE
    t text;
BEGIN
    FOR t IN
        SELECT tablename FROM pg_tables WHERE schemaname = 'public'
    LOOP
        EXECUTE format('ALTER TABLE public.%I ENABLE ROW LEVEL SECURITY', t);
    END LOOP;
END $$;
