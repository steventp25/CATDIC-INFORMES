# CATDIC Suite v2 — Sistema de Diseño y Arquitectura Frontend

## 1. Principios de Diseño
- **Identidad visual:** hormigón arquitectónico claro (`#eef0ee` / `#ffffff` / `#1c201d`), modo oscuro técnico (`#131614` / `#1c201e`) para sesiones de Visor GPR, acento amarillo CATDIC (`#f2b705`) con marca diagonal de obra y tipografía tabular (`Cascadia Mono` / `Consolas`) para cotas, profundidades y porcentajes.
- **Cero CDN externos:** todo el CSS (`FRONTEND/css/suite-v2.css`), Vue 3 (`FRONTEND/vendor/vue/vue.global.prod.min.js`) y los módulos (`esclerometria.js`, `visor-gpr.js`, `app-v2.js`) corren 100% locales y offline.
- **Regla de Oro #1:** la interfaz nunca inventa pisos, porcentajes ni datos estructurales. Los datos vienen de la API real (`/api/dashboard`, `/api/dudas`, `/api/suite/*`) y el ingeniero configura los niveles o edificios de cada obra explícitamente.

## 2. Arquitectura de Navegación (decidida por Steven)
1. **Primera pantalla:** `Presentación de las Obras` (portafolio en vivo con filtro `Todas / Supervisión / Levantamiento + GPR`).
2. **Barras laterales:**
   - **Izquierda (colapsable):** navegación global (`Presentación de Obras`, `Cola y Campo v3`, `Reporte Semanal`) + lista rápida `Tus Obras`.
   - **Derecha (contextual):** inspector de nivel/edificio, visita, marca GPR (`B1, B2…`) o pulso/atajos rápidos + `Ctrl+K`.
3. **Al entrar a una obra:** abre directo en **`Progreso`** (configurable entre **Por pisos / Torre** o **Por edificios / bloques**).
4. **Pestañas adaptativas por tipo de obra:**
   - **Supervisión STP:** `Progreso` · `Visitas` (con sub-pestaña **`Dudas`** adentro, nunca encima, y carga directa de `.catdic-visita.json` v1/v2/v3) · `Informes` (con sub-pestaña `Correcciones`) · `Cierre STP` · `Configuración` (**Planos estructurales viven aquí**).
   - **Levantamiento + GPR:** `Progreso` (alcance `5.1–5.4` e insumos) · **`Visor GPR`** (CSV Proceq GP8000/GP8800 en `<canvas>`, LUT Proceq, calibración $\varepsilon_r$, ganancia, TGC, marcaje de varillas y exportación PNG) · `Visitas y Campo` (con `Dudas` adentro) · `Esclerometría` · `Informes` · `Configuración`.

## 3. Despliegue (Dokploy o Vercel / Cloudflare Pages)
- **Opción A — Dokploy (recomendada, \$0, mismo origen):** FastAPI sirve `FRONTEND/` directamente en `/` junto a `/api/*` (cookies F2 sin configuración adicional).
- **Opción B — Vercel / Cloudflare Pages:** usar `vercel.json` en la raíz reemplazando `TU-BACKEND-DOKPLOY.ejemplo.com` por la URL HTTPS real del backend en Dokploy (y agregar ese dominio en `CATDIC_HOSTS_PERMITIDOS` del backend) para conservar las cookies `HttpOnly` de F2 en el mismo dominio.
