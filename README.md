# Gestor de Gastos Personales con Categorización por IA

[![CI](https://github.com/AngelMorExpo04/personal-finance-data-platform/actions/workflows/ci.yml/badge.svg)](https://github.com/AngelMorExpo04/personal-finance-data-platform/actions/workflows/ci.yml)
![Python](https://img.shields.io/badge/Python-3.11%2B-3776AB?logo=python&logoColor=white)
![PostgreSQL](https://img.shields.io/badge/PostgreSQL%2016-pgvector-4169E1?logo=postgresql&logoColor=white)
![dbt](https://img.shields.io/badge/dbt--postgres-ELT-FF694B?logo=dbt&logoColor=white)
![Dagster](https://img.shields.io/badge/Dagster-Orquestaci%C3%B3n-4F43DD)
![Streamlit](https://img.shields.io/badge/Streamlit-Dashboard-FF4B4B?logo=streamlit&logoColor=white)
![MCP](https://img.shields.io/badge/MCP-Servidor%20Local-111827)

Plataforma de datos de finanzas personales **100 % local y privada**, pensada para uso diario real. Ningún movimiento bancario ni credencial sale de tu equipo ni depende de APIs de terceros.

> **Documentación técnica completa (LaTeX / PDF, 13 páginas):** [`docs/documentacion_completa.pdf`](docs/documentacion_completa.pdf)

---

## ¿Qué problema resuelve?

- **Privacidad total:** analizas en qué se va tu dinero y cuánto ahorras cada mes sin entregar acceso bancario a aplicaciones de terceros.
- **Cero categorización repetitiva:** un clasificador híbrido (reglas exactas + embeddings locales en `pgvector`) aprende de cada corrección humana y nunca inventa cuando tiene dudas.
- **Control real del mes:** detecta suscripciones recurrentes olvidadas, gastos anómalos, cumplimiento de presupuestos y calcula una previsión realista de cierre de mes.
- **Automatización sin esfuerzo:** Dagster vigila la carpeta `inbox/` y envía recordatorios por correo los días 1, 3 y 7 si se te olvidó subir el extracto del mes anterior.

---

## Arquitectura de punta a punta

```text
  Extracto CSV del banco (arrastrar en web o soltar en inbox/)
                            │
                            ▼
  ┌──────────────────────────────────────────────────────────┐
  │ 1. ETL en Python (src/ingest/)                           │
  │    Parser modular -> Normalización -> Pydantic -> SHA256 │
  └─────────────────────────┬────────────────────────────────┘
                            │ ON CONFLICT DO NOTHING (idempotente)
                            ▼
  ┌──────────────────────────────────────────────────────────┐
  │ 2. PostgreSQL 16 + pgvector (sql/01_init_schema.sql)     │
  │    raw.transactions | raw.rejected_rows | app.merchants  │
  │    app.embeddings vector(384) [HNSW] | app.review_queue  │
  └─────────────────────────┬────────────────────────────────┘
                            │
                            ▼
  ┌──────────────────────────────────────────────────────────┐
  │ 3. Clasificador IA local (src/categorize/)               │
  │    Regla exacta -> k-NN coseno (k=5) -> Umbrales         │
  │    >=0,85 auto | 0,65..0,85 revisión | <0,65 nueva cat.  │
  │    Clustering Union-Find + aprendizaje continuo (RF7)    │
  └─────────────────────────┬────────────────────────────────┘
                            │
                            ▼
  ┌──────────────────────────────────────────────────────────┐
  │ 4. Transformación ELT con dbt (dbt/)                     │
  │    staging: stg_transactions                             │
  │    marts: cashflow/ahorro, gasto mensual, suscripciones, │
  │           anomalías (z-score + IQR), presupuestos,       │
  │           patrones por día y época del curso             │
  └──────────┬───────────────────────────┬───────────────────┘
             │                           │
             ▼                           ▼
  ┌───────────────────────┐   ┌──────────────────────────────┐
  │ 5. Interfaces         │   │ 6. Orquestación y avisos     │
  │ • Dashboard Streamlit │   │ • Dagster (assets + sensor   │
  │   (puerto 8501)       │   │   + schedule días 1, 3 y 7)  │
  │ • Servidor MCP (8000) │   │ • Correo SMTP / ntfy         │
  │ • Agente Ollama (opc.)│   │ • Tarea programada Windows   │
  └───────────────────────┘   └──────────────────────────────┘
```

---

## Demo guiada paso a paso (3 minutos con datos sintéticos)

El repositorio incluye un dataset sintético reproducible de **125 movimientos bancarios españoles** (`data/sample/movimientos_sinteticos_2026_01.csv`) y un conjunto etiquetado de **150 gastos** (`data/sample/labeled_transactions.csv`) sin ningún dato personal real.

### Paso 1. Clonar y levantar todo con un solo comando

```bash
git clone https://github.com/AngelMorExpo04/personal-finance-data-platform.git
cd personal-finance-data-platform
cp .env.example .env
docker compose up --build -d
```

Al arrancar, Docker Compose levanta automáticamente:
- **`db`** (PostgreSQL 16 + `pgvector`): crea los 4 esquemas (`raw`, `app`, `staging`, `marts`), el índice vectorial `HNSW` y 11 categorías semilla.
- **`pipeline`**: carga los 125 movimientos sintéticos de ejemplo.
- **`dbt`**: materializa las vistas `staging` y los 6 `marts` analíticos y pasa todos sus tests de calidad.
- **`dashboard`** (`http://localhost:8501`): interfaz web amigable en Streamlit.
- **`dagster`** (`http://localhost:3000`): orquestador con grafo de assets, sensor de `inbox/` y schedule mensual.
- **`mcp`** (`http://localhost:8000`): servidor MCP local de solo lectura.

### Paso 2. Explorar el dashboard web (`http://localhost:8501`)

1. En la barra lateral izquierda pulsa **«Clasificar con comercios habituales»**: el sistema cargará el catálogo semilla de comercios frecuentes en España y clasificará automáticamente una gran parte de los movimientos.
2. Entra en **«Resumen y ahorro»**: verás los KPIs del mes (**Ingresos**, **Gastos**, **Ahorro neto + tasa %** y **Estimación fin de mes**), el gráfico de gasto por categoría y la evolución mensual del ahorro.
3. Entra en **«Revisar gastos»**: confirma o corrige un comercio nuevo (por ejemplo un restaurante o comercio local). Después pulsa **«Aplicar lo aprendido a pendientes»** en la barra izquierda y verás cómo el clasificador aplica inmediatamente lo aprendido.
4. Entra en **«Suscripciones y alertas»** y **«Presupuestos y hábitos»**: crea un presupuesto mensual para *Supermercado* o *Restauración* y consulta las suscripciones mensuales detectadas (Spotify, Netflix, gimnasio) y los gastos anómalos.
5. Prueba la pestaña **«Subir extractos»**: arrastra cualquier archivo CSV bancario y pulsa **«Subir y procesar»** para ejecutar ingesta + IA + `dbt` en un solo clic.

### Paso 3. Comprobar la idempotencia (cero duplicados)

Vuelve a lanzar el pipeline sobre exactamente el mismo fichero sintético:

```bash
docker compose up pipeline
```

En los logs verás `leídas=125, insertadas=0, duplicadas=125, rechazadas=0`, demostrando que el hash determinista SHA-256 + `ON CONFLICT (transaction_hash) DO NOTHING` impide cualquier duplicado.

### Paso 4. Ver la orquestación en Dagster (`http://localhost:3000`)

- En **Lineage** verás el grafo completo de los 4 assets (`raw_transactions_ingested` → `categorized_transactions` → `analytics_marts` → `monthly_summary_notification`) y podrás ejecutar **Materialize all**.
- En **Automation** verás `inbox_csv_sensor` (vigila `inbox/` cada 30 s) y `monthly_reminder_schedule` (días 1, 3 y 7 a las 09:00).

### Paso 5. Probar el servidor MCP y el agente local

```bash
# Consulta en español usando las herramientas MCP de solo lectura (sin necesidad de LLM)
python -m mcp_server.local_agent "¿Qué suscripciones tengo activas?"
python -m mcp_server.local_agent "¿Cómo fue la última carga de datos?"

# Con Ollama encendido en local (opcional, redacta respuestas naturales con llama3.2:3b)
python -m mcp_server.local_agent "¿Cuánto he gastado este mes por categoría?" --ollama
```

### Paso 6. Ejecutar tests, linter y evaluación de IA en local

```bash
python -m venv .venv
# Windows PowerShell: .venv\Scripts\Activate.ps1
# Linux / macOS:      source .venv/bin/activate
pip install -e ".[dev]"

ruff check src tests dashboard orchestration mcp_server
pytest
python -m src.categorize.evaluate --backend char-hash
```

---

## Métricas de calidad y evaluación

| Dimensión | Resultado verificado |
| :--- | :--- |
| **Precisión automática del clasificador** (dataset etiquetado de 150 gastos) | **97,62 %** (objetivo $\ge 95\,\%$) |
| **Cobertura automática inicial** (sin intervención humana) | **56,00 %** (44,00 % derivados a revisión segura) |
| **Suite de pruebas automatizadas (`pytest`)** | **51 tests unitarios/regresión** + test de integración PostgreSQL |
| **Análisis estático y formato (`ruff`)** | **0 errores** en todo el repositorio |
| **Integración continua (GitHub Actions)** | `ruff` + `dbt compile/build` + `pytest` contra `pgvector:pg16` |

El informe completo del barrido de umbrales se guarda de forma reproducible en [`docs/evaluation_results.json`](docs/evaluation_results.json).

---

## Uso diario con tus datos bancarios reales

1. **Empezar limpio (sin los datos sintéticos de demo):**
   ```bash
   docker compose down -v
   docker compose up -d db dashboard dagster mcp
   ```
2. **Subir tus extractos:** exporta los movimientos de tu banco en **CSV** (puedes subir un mes o varios meses de golpe) y arrástralos en la pestaña **«Subir extractos»** de `http://localhost:8501` (o cópialos en `inbox/`).
3. **Configurar avisos por correo:** rellena `SMTP_USER`, `SMTP_PASSWORD` (contraseña de aplicación), `NOTIFY_EMAIL_TO` y `NOTIFY_DRY_RUN=false` en tu `.env` local.
4. **Automatizar en Windows (encender → avisar si faltan datos → apagar):**
   ```powershell
   powershell -ExecutionPolicy Bypass -File scripts\install_windows_task.ps1
   ```
   Esto registra la tarea `GestorGastos_AvisoMensual` para los días **1, 3 y 7 a las 09:00** con recuperación automática si el equipo estaba apagado.

> **Privacidad garantizada:** `.env`, `inbox/*` y `backups/` están excluidos en `.gitignore`. Ningún archivo real ni credencial se versiona jamás en Git.

---

## Estructura del repositorio

```text
.
├── .github/workflows/ci.yml        # CI: Ruff + PostgreSQL + dbt build + Pytest
├── .env.example                    # Plantilla de configuración (sin secretos)
├── .gitignore                      # Protege .env, inbox/*, backups/, .venv/, dbt/target/
├── Dockerfile*                     # Imágenes de pipeline, dashboard, dagster, dbt y mcp
├── docker-compose.yml              # Stack completo levantable con un comando
├── Makefile                        # Atajos de uso frecuente y copias pg_dump
├── pyproject.toml                  # Dependencias, extras opcionales, Ruff y Pytest
├── sql/01_init_schema.sql          # Esquemas raw/app/staging/marts, pgvector e índice HNSW
├── src/
│   ├── config.py                   # Configuración centralizada con pydantic-settings
│   ├── ingest/                     # Fase 1: parsers, normalizer, validator, hasher, loader, synthetic
│   ├── categorize/                 # Fase 2: embedder, bootstrap, decision, clustering, repository, evaluate
│   ├── notify/                     # Fase 3: templates HTML/texto, SMTP, ntfy, repository, service
│   └── stats/                      # Fase 4: previsión a fin de mes, anomalías y lectura de marts
├── dbt/                            # Fase 4: stg_transactions + 6 marts analíticos con tests
├── orchestration/                  # Fase 3: assets, sensor de inbox/ y schedule mensual en Dagster
├── dashboard/app.py                # Fases 2 y 4: web amigable en Streamlit (5 pestañas)
├── mcp_server/                     # Fase 5: servidor FastMCP de solo lectura + agente local Ollama
├── scripts/                        # Automatización en Windows (Task Scheduler)
├── data/sample/                    # Dataset sintético (125) + etiquetado (150 gastos)
├── tests/                          # 51 tests unitarios, aprendizaje, regresión, dbt, MCP e integración
└── docs/                           # Documentación técnica completa en LaTeX y PDF
```

---

## Hoja de ruta

- [x] **Fase 1 – ETL y base de datos:** Docker Compose, PostgreSQL 16 + `pgvector`, esquema completo, parser modular, normalización, validación con cuarentena, hash anti-duplicados, datos sintéticos, tests y CI.
- [x] **Fase 2 – Categorización con IA:** embeddings locales, vecinos en `pgvector`, reglas exactas, umbrales, clustering de pendientes, catálogo semilla, cola de revisión y evaluación reproducible.
- [x] **Fase 3 – Orquestación y avisos:** Dagster con assets por etapa, sensor de `inbox/`, schedule mensual condicional (días 1, 3 y 7), correo SMTP / `ntfy` y tarea programada de Windows.
- [x] **Fase 4 – Estadísticas con dbt:** capas `staging` y `marts` con tests de dbt, ahorro mensual, suscripciones, anomalías, presupuestos, previsión a fin de mes y panel web completo en Streamlit.
- [x] **Fase 5 – IA ampliada:** servidor MCP de solo lectura (`mcp_server/`), agente local opcional con Ollama y documentación técnica final en LaTeX/PDF.
