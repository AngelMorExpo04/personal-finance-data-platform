# Gestor de Gastos Personales con Categorización por IA

Plataforma de datos de finanzas personales **100 % local**, pensada tanto para uso diario real como para portfolio de Ingeniería del Dato e Inteligencia Artificial. Ningún dato bancario sale del equipo ni depende de APIs de terceros.

> **Estado actual:** **Proyecto completo (Fases 1 a 5 finalizadas)** — Pipeline ETL, PostgreSQL 16 + `pgvector`, categorización local con embeddings y vecinos, orquestación con Dagster + avisos, modelos analíticos `dbt` con tests, previsión a fin de mes, dashboard en Streamlit, servidor MCP + agente local opcional con Ollama, 51 tests unitarios + integración, CI y documentación técnica en LaTeX/PDF.

## Arquitectura (Fase 1)

```text
CSV bancario (inbox/ o data/sample/)
        │
        ▼
  [Parser modular por banco]   (src/ingest/parsers/)
        │
        ▼
  [Normalización + Validación + Hash SHA-256]   (normalizer.py, validator.py, hasher.py)
        │
        ├──► Filas válidas ──► PostgreSQL `raw.transactions` (ON CONFLICT DO NOTHING)
        ├──► Filas inválidas ─► PostgreSQL `raw.rejected_rows` (cuarentena sin parar la carga)
        └──► Métricas ───────► PostgreSQL `app.ingestion_runs` (observabilidad)
```

## Estructura del repositorio

- `docker-compose.yml`, `Dockerfile`, `.env.example`, `Makefile`: entorno reproducible en contenedores.
- `sql/01_init_schema.sql`: esquemas `raw`, `staging`, `marts` y `app`, extensión `pgvector` e índice HNSW.
- `src/ingest/`: parsers bancarios, normalizador de comercios, validador Pydantic, hash anti-duplicados, cargador SQLAlchemy, CLI y generador de datos sintéticos.
- `data/sample/`: dataset sintético reproducible (sin ningún dato bancario real).
- `inbox/`: carpeta local para extractos reales (ignorada en Git por privacidad).
- `tests/`: pruebas unitarias y de integración contra PostgreSQL.
- `docs/`: documentación técnica en LaTeX y PDF (`docs/fase1_documentacion.pdf`).
- `.github/workflows/ci.yml`: integración continua con Ruff y Pytest + PostgreSQL.

## Puesta en marcha rápida (Docker)

1. (Opcional) Copia `.env.example` a `.env` si quieres personalizar credenciales:
   ```bash
   cp .env.example .env
   ```
2. Levanta PostgreSQL 16 + `pgvector` y ejecuta la carga inicial con datos sintéticos:
   ```bash
   docker compose up --build
   ```
3. Si vuelves a ejecutar `docker compose up pipeline`, comprobarás que **todos los movimientos se detectan como duplicados** y `rows_accepted=0` (idempotencia garantizada).

## Ejecución en local (sin Docker para Python)

```bash
python -m venv .venv
# Windows PowerShell: .venv\Scripts\Activate.ps1
# Linux / macOS:      source .venv/bin/activate
pip install -e ".[dev]"

# Ejecutar tests y linter
ruff check src tests
pytest

# Regenerar datos sintéticos
python -m src.ingest.synthetic --output data/sample/movimientos_sinteticos_2026_01.csv --months 3 --seed 42
```

## Hoja de ruta

- [x] **Fase 1 – ETL y base de datos:** Docker Compose, PostgreSQL + `pgvector`, esquema completo, parser modular, normalización, validación, hash anti-duplicados, datos sintéticos, tests y CI.
- [x] **Fase 2 – Categorización con IA:** embeddings locales (`sentence-transformers`), vecinos en `pgvector`, reglas exactas, umbrales, clustering de pendientes, cola de revisión en Streamlit y evaluación de precisión/cobertura.
- [x] **Fase 3 – Orquestación y avisos:** Dagster con assets por etapa, sensor de `inbox/`, schedule mensual (días 1, 3 y 7) y avisos por correo SMTP / `ntfy`.
- [x] **Fase 4 – Estadísticas con dbt:** capas `staging` y `marts` con tests de dbt, suscripciones, anomalías, presupuestos, previsión a fin de mes y gráficos en el dashboard.
- [x] **Fase 5 – IA ampliada:** servidor MCP de solo lectura (`mcp_server/`), agente local opcional con Ollama y documentación técnica final completa.
