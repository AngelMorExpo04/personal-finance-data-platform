-- =============================================================================
-- Esquema inicial de base de datos — Gestor de gastos personales con IA
-- =============================================================================
-- Este script se ejecuta automáticamente la primera vez que arranca el
-- contenedor de PostgreSQL (imagen pgvector/pgvector:pg16).
--
-- Arquitectura de esquemas (siguiendo buenas prácticas de ingeniería de datos):
--   * raw     : Datos tal cual llegan del banco (fuente de verdad inmutable)
--               y registro de filas rechazadas por validación.
--   * app     : Lógica operativa de la aplicación (comercios, categorías,
--               embeddings vectoriales, cola de revisión, presupuestos y logs).
--   * staging : Capa intermedia gestionada por dbt (Fase 4).
--   * marts   : Tablas analíticas finales para Streamlit y MCP (Fase 4).
-- =============================================================================

-- 1. Activamos la extensión pgvector para almacenar y buscar embeddings (384 dims)
CREATE EXTENSION IF NOT EXISTS vector;

-- 2. Creamos los cuatro esquemas lógicos del proyecto
CREATE SCHEMA IF NOT EXISTS raw;
CREATE SCHEMA IF NOT EXISTS staging;
CREATE SCHEMA IF NOT EXISTS marts;
CREATE SCHEMA IF NOT EXISTS app;

-- =============================================================================
-- TABLAS OPERATIVAS DE OBSERVABILIDAD (se crean antes por referencias FK)
-- =============================================================================

-- Registro de cada ejecución del pipeline de ingesta.
-- Nos permite auditar cuántos ficheros se han procesado, cuántas filas eran
-- válidas, duplicadas o erróneas, y cuánto tardó cada carga.
CREATE TABLE IF NOT EXISTS app.ingestion_runs (
    id              BIGSERIAL PRIMARY KEY,
    source_file     TEXT NOT NULL,
    bank_parser     VARCHAR(64) NOT NULL,
    rows_read       INTEGER NOT NULL DEFAULT 0 CHECK (rows_read >= 0),
    rows_accepted   INTEGER NOT NULL DEFAULT 0 CHECK (rows_accepted >= 0),
    rows_rejected   INTEGER NOT NULL DEFAULT 0 CHECK (rows_rejected >= 0),
    rows_duplicated INTEGER NOT NULL DEFAULT 0 CHECK (rows_duplicated >= 0),
    status          VARCHAR(20) NOT NULL
                    CHECK (status IN ('running', 'success', 'partial_success', 'failed')),
    error_message   TEXT,
    duration_ms     INTEGER CHECK (duration_ms IS NULL OR duration_ms >= 0),
    started_at      TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    finished_at     TIMESTAMPTZ
);

CREATE INDEX IF NOT EXISTS idx_ingestion_runs_started_at
    ON app.ingestion_runs (started_at DESC);

-- =============================================================================
-- ESQUEMA RAW: Datos brutos bancarios y filas rechazadas
-- =============================================================================

-- Movimientos tal como llegan del CSV del banco.
-- La columna `transaction_hash` es la clave de idempotencia: un hash SHA-256
-- determinista que impide duplicar movimientos aunque se cargue el mismo CSV
-- dos veces o haya ficheros con fechas solapadas.
CREATE TABLE IF NOT EXISTS raw.transactions (
    id                     BIGSERIAL PRIMARY KEY,
    transaction_hash       VARCHAR(64) NOT NULL UNIQUE,
    transaction_date       DATE NOT NULL,
    raw_description        TEXT NOT NULL,
    normalized_description TEXT NOT NULL,
    amount                 NUMERIC(12, 2) NOT NULL,
    balance                NUMERIC(12, 2),
    source_file            TEXT NOT NULL,
    bank_parser            VARCHAR(64) NOT NULL,
    ingestion_run_id       BIGINT REFERENCES app.ingestion_runs (id) ON DELETE SET NULL,
    ingested_at            TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_raw_transactions_date
    ON raw.transactions (transaction_date DESC);

CREATE INDEX IF NOT EXISTS idx_raw_transactions_normalized_desc
    ON raw.transactions (normalized_description);

-- Cuarentena de filas inválidas: si una línea del CSV viene rota (fecha mala,
-- importe no numérico, concepto vacío...), no detenemos toda la carga; la
-- guardamos aquí con el motivo exacto para poder revisarla después.
CREATE TABLE IF NOT EXISTS raw.rejected_rows (
    id               BIGSERIAL PRIMARY KEY,
    ingestion_run_id BIGINT NOT NULL REFERENCES app.ingestion_runs (id) ON DELETE CASCADE,
    source_file      TEXT NOT NULL,
    row_number       INTEGER NOT NULL,
    raw_payload      JSONB NOT NULL,
    error_reason     TEXT NOT NULL,
    rejected_at      TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_rejected_rows_run_id
    ON raw.rejected_rows (ingestion_run_id);

-- =============================================================================
-- ESQUEMA APP: Categorías, comercios, transacciones procesadas e IA
-- =============================================================================

-- Catálogo de categorías de gasto/ingreso.
-- `origin` distingue si la creó manualmente el usuario o la propuso el sistema.
CREATE TABLE IF NOT EXISTS app.categories (
    id          SERIAL PRIMARY KEY,
    name        VARCHAR(100) NOT NULL UNIQUE,
    origin      VARCHAR(16) NOT NULL DEFAULT 'user'
                CHECK (origin IN ('user', 'system')),
    description TEXT,
    created_at  TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- Comercios normalizados.
-- Cada comercio confirmado actúa como una regla exacta (confianza 1.0) para
-- futuros movimientos del mismo establecimiento.
CREATE TABLE IF NOT EXISTS app.merchants (
    id              SERIAL PRIMARY KEY,
    normalized_name TEXT NOT NULL UNIQUE,
    display_name    TEXT NOT NULL,
    category_id     INTEGER REFERENCES app.categories (id) ON DELETE SET NULL,
    is_confirmed    BOOLEAN NOT NULL DEFAULT FALSE,
    created_at      TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at      TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_merchants_category_id
    ON app.merchants (category_id);

-- Transacciones procesadas y enriquecidas con comercio y categoría.
-- En Fase 1 la tabla queda lista; en Fase 2 el clasificador de IA la poblará
-- automáticamente a partir de `raw.transactions`.
CREATE TABLE IF NOT EXISTS app.transactions (
    id                 BIGSERIAL PRIMARY KEY,
    raw_transaction_id BIGINT NOT NULL UNIQUE
                       REFERENCES raw.transactions (id) ON DELETE CASCADE,
    transaction_date   DATE NOT NULL,
    amount             NUMERIC(12, 2) NOT NULL,
    balance            NUMERIC(12, 2),
    merchant_id        INTEGER REFERENCES app.merchants (id) ON DELETE SET NULL,
    category_id        INTEGER REFERENCES app.categories (id) ON DELETE SET NULL,
    category_source    VARCHAR(16)
                       CHECK (category_source IN ('rule', 'similarity', 'manual')),
    confidence         NUMERIC(5, 4)
                       CHECK (confidence IS NULL OR (confidence >= 0 AND confidence <= 1)),
    status             VARCHAR(16) NOT NULL DEFAULT 'pending'
                       CHECK (status IN ('categorized', 'pending')),
    created_at         TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at         TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_app_transactions_date
    ON app.transactions (transaction_date DESC);

CREATE INDEX IF NOT EXISTS idx_app_transactions_status
    ON app.transactions (status);

CREATE INDEX IF NOT EXISTS idx_app_transactions_category
    ON app.transactions (category_id);

-- Embeddings vectoriales de 384 dimensiones (paraphrase-multilingual-MiniLM-L12-v2).
-- El índice HNSW con similitud coseno permite búsquedas de k-vecinos muy rápidas
-- directamente dentro de PostgreSQL sin necesitar una base vectorial externa.
CREATE TABLE IF NOT EXISTS app.embeddings (
    id              BIGSERIAL PRIMARY KEY,
    merchant_id     INTEGER UNIQUE REFERENCES app.merchants (id) ON DELETE CASCADE,
    normalized_text TEXT NOT NULL UNIQUE,
    embedding       vector(384) NOT NULL,
    model_name      VARCHAR(128) NOT NULL DEFAULT 'paraphrase-multilingual-MiniLM-L12-v2',
    created_at      TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_embeddings_hnsw_cosine
    ON app.embeddings
    USING hnsw (embedding vector_cosine_ops);

-- Cola de revisión humana para gastos cuya similitud queda por debajo del
-- umbral automático (Fase 2). Guarda tanto la propuesta del sistema como
-- la decisión final del usuario para realimentar el aprendizaje.
CREATE TABLE IF NOT EXISTS app.review_queue (
    id                       BIGSERIAL PRIMARY KEY,
    transaction_id           BIGINT NOT NULL UNIQUE
                             REFERENCES app.transactions (id) ON DELETE CASCADE,
    proposed_category_id     INTEGER REFERENCES app.categories (id) ON DELETE SET NULL,
    proposed_new_category    VARCHAR(100),
    similarity_score         NUMERIC(5, 4)
                             CHECK (similarity_score IS NULL OR (similarity_score >= 0 AND similarity_score <= 1)),
    cluster_id               INTEGER,
    user_decision            VARCHAR(20) NOT NULL DEFAULT 'pending'
                             CHECK (user_decision IN ('pending', 'confirmed', 'corrected', 'new_category')),
    resolved_category_id     INTEGER REFERENCES app.categories (id) ON DELETE SET NULL,
    created_at               TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    resolved_at              TIMESTAMPTZ
);

CREATE INDEX IF NOT EXISTS idx_review_queue_pending
    ON app.review_queue (user_decision)
    WHERE user_decision = 'pending';

-- Presupuestos mensuales por categoría (para alertas y comparativas en Fase 4).
CREATE TABLE IF NOT EXISTS app.budgets (
    id              SERIAL PRIMARY KEY,
    category_id     INTEGER NOT NULL UNIQUE REFERENCES app.categories (id) ON DELETE CASCADE,
    monthly_limit   NUMERIC(12, 2) NOT NULL CHECK (monthly_limit > 0),
    alert_threshold NUMERIC(4, 2) NOT NULL DEFAULT 0.80
                    CHECK (alert_threshold > 0 AND alert_threshold <= 1.00),
    active          BOOLEAN NOT NULL DEFAULT TRUE,
    created_at      TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at      TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- Registro de avisos enviados (recordatorio del día 1, reintentos día 3/7 y
-- resumen mensual tras cada carga).
CREATE TABLE IF NOT EXISTS app.notifications_log (
    id                BIGSERIAL PRIMARY KEY,
    notification_type VARCHAR(32) NOT NULL
                      CHECK (notification_type IN ('monthly_reminder', 'monthly_summary', 'budget_alert')),
    channel           VARCHAR(16) NOT NULL
                      CHECK (channel IN ('email', 'ntfy')),
    recipient         TEXT NOT NULL,
    subject           TEXT,
    status            VARCHAR(16) NOT NULL
                      CHECK (status IN ('sent', 'failed')),
    error_message     TEXT,
    sent_at           TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- =============================================================================
-- DATOS SEMILLA INICIALES (categorías base más habituales)
-- =============================================================================
INSERT INTO app.categories (name, origin, description) VALUES
    ('Supermercado',    'user', 'Compra semanal de alimentación y hogar'),
    ('Restauración',    'user', 'Bares, cafeterías, restaurantes y comida a domicilio'),
    ('Transporte',      'user', 'Transporte público, gasolina, trenes, VTC y aparcamiento'),
    ('Suscripciones',   'user', 'Servicios digitales recurrentes (streaming, nube, música)'),
    ('Vivienda',        'user', 'Alquiler, comunidad, luz, agua, gas e internet'),
    ('Salud',           'user', 'Farmacia, médico, dentista y bienestar'),
    ('Ocio',            'user', 'Cine, conciertos, videojuegos, libros y actividades'),
    ('Compras',         'user', 'Ropa, tecnología, hogar y comercio general'),
    ('Educación',       'user', 'Matrículas, cursos, papelería y material académico'),
    ('Ingresos',        'user', 'Nómina, becas, transferencias recibidas y reembolsos'),
    ('Transferencias',  'user', 'Bizum y transferencias entre cuentas o personas')
ON CONFLICT (name) DO NOTHING;
