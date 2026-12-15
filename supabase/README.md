# Supabase — CATDIC-SUITE (`nevbfxronrkevazczqsy`)

Esta carpeta mantiene bajo control de versiones (GitHub `steventp25/CATDIC-INFORMES`) la infraestructura de **Supabase** de CATDIC-SUITE:

- `config.toml`: configuración de PostgreSQL 17 y Edge Functions (`verify_jwt = false`, autenticación propia por `X-CATDIC-Campo-Token` validado por SHA-256 contra `public.campo_tokens`).
- `migrations/`: espejo exacto de las 5 migraciones ya aplicadas en producción (`supabase_migrations.schema_migrations`) para que la integración nativa **GitHub ↔ Supabase** reconozca el historial actual y solo aplique futuras migraciones nuevas al fusionar a `main`.
- `functions/`: código fuente de las Edge Functions activas:
  - `recibir-paquete-v3`: recepción idempotente de Paquetes v3 desde **CATDIC Campo** hacia PostgreSQL + Storage (`campo-imagenes`).
  - `leer-archivo-campo`: lectura autenticada de archivos privados en Storage (`campo-imagenes`, `gpr-escaneos`, `suite-informes`).

## Conectar este repositorio en Supabase Dashboard

1. Abrir **Project Settings → Integrations → GitHub Integration** en el proyecto `nevbfxronrkevazczqsy`.
2. Hacer clic en **Authorize GitHub** y seleccionar `steventp25/CATDIC-INFORMES`.
3. Configurar:
   - **Production branch:** `main`
   - **Working directory:** `.`
   - **Deploy to production:** activado (disponible en el plan Free; *Automatic branching* requiere plan Pro).
4. **Regla de seguridad:** jamás subir claves (`SUPABASE_SERVICE_ROLE_KEY`, tokens de campo, `.env`, `DATABASE_URL`) a esta carpeta ni a GitHub.
