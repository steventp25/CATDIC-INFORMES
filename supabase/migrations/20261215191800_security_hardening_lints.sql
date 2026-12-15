-- Hardening de seguridad Supabase (resuelve los 4 avisos del Security Advisor):
-- 1. 0028 / 0029: revocar EXECUTE público en public.rls_auto_enable() (SECURITY DEFINER event trigger)
-- 2. 0011: fijar search_path = '' en las 6 funciones trigger/helper catdic_*
-- 3. 0014: mover extensión citext fuera de public al esquema extensions

-- 1. Event trigger SECURITY DEFINER no debe ser invocable por anon/authenticated/PUBLIC
REVOKE ALL ON FUNCTION public.rls_auto_enable() FROM PUBLIC, anon, authenticated;

-- 2. Fijar search_path inmutable en funciones catdic_* (ya usan referencias calificadas a public.*)
ALTER FUNCTION public.catdic_usuario_id() SET search_path = '';
ALTER FUNCTION public.catdic_copiar_autor() SET search_path = '';
ALTER FUNCTION public.catdic_copiar_usuario() SET search_path = '';
ALTER FUNCTION public.catdic_dudas_origen() SET search_path = '';
ALTER FUNCTION public.catdic_membresias_funciones() SET search_path = '';
ALTER FUNCTION public.catdic_proyectos_servicio_inicial() SET search_path = '';

-- 3. Mover extensión citext del esquema public a extensions (incluido en search_path de Supabase)
CREATE SCHEMA IF NOT EXISTS extensions;
DO $$
BEGIN
  IF EXISTS (
    SELECT 1
    FROM pg_extension e
    JOIN pg_namespace n ON n.oid = e.extnamespace
    WHERE e.extname = 'citext' AND n.nspname = 'public'
  ) THEN
    ALTER EXTENSION citext SET SCHEMA extensions;
  END IF;
END $$;
