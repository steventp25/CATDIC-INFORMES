# Despliegue 24/7 en la Nube — CATDIC Suite (Render + Supabase)

Con esta configuración **CATDIC Suite** corre 24/7 con HTTPS automático (`https://catdic-suite.onrender.com`) conectado a tu base de datos y fotos privadas de **Supabase (`nevbfxronrkevazczqsy`)**, sin encender tu PC.

## Pasos para publicar en Render (5 minutos)

1. **Fusiona el PR en GitHub** hacia `main` (`steventp25/CATDIC-INFORMES`).
2. Entra a **https://dashboard.render.com** (inicia sesión con tu cuenta de **GitHub**).
3. Haz clic en **New + → Blueprint** y elige el repositorio **`steventp25/CATDIC-INFORMES`** (Render detecta automáticamente `render.yaml` y `Dockerfile`).
4. Render te pedirá llenar las **4 variables secretas** (cópialas desde tus archivos locales en `C:\Users\Steve\.gemini\config\`, **nunca** las subas a git ni Drive):
   - **`CATDIC_DB_URL`**: valor de `DATABASE_URL` en `supabase_catdic_prueba.env` *(Session Pooler IPv4, puerto `5432`, con `?sslmode=require`)*.
   - **`SUPABASE_URL`**: `https://nevbfxronrkevazczqsy.supabase.co`
   - **`CATDIC_CAMPO_TOKEN`**: valor de `CATDIC_CAMPO_TOKEN` en `supabase_catdic_prueba.env` *(para ver las fotos y plantas privadas de CATDIC Campo)*.
   - **`GEMINI_API_KEY`**: tu clave de Google AI Studio *(de `gemini_api_key.txt`; opcional)*.
5. Pulsa **Apply / Create Blueprint**. El primer build de Docker tarda ~4–6 minutos (instala Python 3.14 + Chromium + `pg_dump` 17). Al terminar verás **Live** y tu URL HTTPS (`https://catdic-suite.onrender.com`).

## Seguridad incluida automáticamente
- `guardia.py` autoriza automáticamente `RENDER_EXTERNAL_HOSTNAME` (y cualquier dominio propio en `CATDIC_HOSTS_PERMITIDOS`) exigiendo siempre `Origin == Host` + `X-CATDIC-Peticion: 1`.
- Las cookies de sesión F2 se emiten con `HttpOnly; SameSite=Strict; Secure` bajo HTTPS.
- Si luego conectas un dominio propio (ej. `suite.catdic.com`), solo añade `CATDIC_HOSTS_PERMITIDOS=suite.catdic.com` en **Environment** de Render.

## Notas prácticas
- **Plan `free` vs `starter`:** el plan `free` sirve perfecto para probar hoy mismo (hiberna tras 15 min sin uso y despierta en ~30 s). Cuando lo uses diario con tu equipo y generes PDFs pesados con Playwright, cambia a **`starter`** en Render (USD 7/mes, 24/7 sin hibernar).
- **Visor GPR:** el visor Proceq local (`127.0.0.1:8765`) solo corre en la PC donde está abierto por seguridad (no tiene login); en la nube la pestaña **Visor GPR** usa el **Visor Rápido / Ficha 5.3** (abriendo cualquier `.csv` de Proceq desde tu PC).
