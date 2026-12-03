# ==============================================================================
# Makefile — Comandos frecuentes del proyecto
# ==============================================================================
.PHONY: up down logs ingest-sample ingest-inbox categorize evaluate dashboard generate-sample test lint format backup

# Levanta la base de datos y ejecuta la ingesta inicial con datos sintéticos
up:
	docker compose up --build

# Detiene los contenedores manteniendo los datos persistidos en el volumen
down:
	docker compose down

# Detiene y borra el volumen de la base de datos (empezar desde cero)
reset-db:
	docker compose down -v

# Muestra los logs de PostgreSQL y del pipeline
logs:
	docker compose logs -f

# Ejecuta el pipeline ETL sobre los datos sintéticos
ingest-sample:
	python -m src.ingest.cli --file data/sample/movimientos_sinteticos_2026_01.csv --parser generic_es

# Ejecuta el pipeline ETL sobre los CSV reales colocados en inbox/
ingest-inbox:
	python -m src.ingest.cli --dir inbox --parser generic_es

# Categoriza en local las transacciones pendientes de raw.transactions
categorize:
	python -m src.categorize.cli

# Evalúa precisión y cobertura sobre el conjunto etiquetado y calibra umbrales
evaluate:
	python -m src.categorize.evaluate

# Lanza el dashboard de Streamlit en local
dashboard:
	streamlit run dashboard/app.py

# Regenera los ficheros CSV sintéticos en data/sample/
generate-sample:
	python -m src.ingest.synthetic --output data/sample/movimientos_sinteticos_2026_01.csv --months 3 --seed 42

# Lanza la suite de tests con pytest
test:
	pytest

# Comprueba estilo y calidad estática con ruff
lint:
	ruff check src tests
	ruff format --check src tests

# Formatea automáticamente el código con ruff
format:
	ruff format src tests
	ruff check --fix src tests

# Crea una copia de seguridad local (pg_dump) en backups/ (carpeta ignorada por Git)
backup:
	mkdir -p backups
	docker compose exec -T db pg_dump -U $${POSTGRES_USER:-gastos_user} $${POSTGRES_DB:-gastos_db} > backups/backup_$$(date +%Y%m%d_%H%M%S).sql
