# ==============================================================================
# Imagen del servicio de pipeline ETL (Python 3.12 slim)
# ==============================================================================
# Usamos una imagen ligera de Python 3.12 para mantener la reproducibilidad
# y un tiempo de construcción rápido.
FROM python:3.12-slim

# Evitamos que Python genere archivos .pyc y forzamos salida sin búfer
# para ver los logs en tiempo real dentro de Docker.
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1

WORKDIR /app

# Copiamos primero la definición del proyecto para aprovechar la caché de capas
COPY pyproject.toml README.md ./
COPY src/ ./src/
COPY data/ ./data/

# Instalamos el paquete en modo estándar junto con sus dependencias
RUN pip install --upgrade pip && pip install .

# Por defecto ejecutamos la ingesta sobre la carpeta de entrada configurada
# (o sobre los datos sintéticos si se sobrescribe el comando en docker-compose).
ENTRYPOINT ["python", "-m", "src.ingest.cli"]
CMD ["--file", "/app/data/sample/movimientos_sinteticos_2026_01.csv"]
