"""Configuración centralizada del proyecto leída desde variables de entorno.

Toda la configuración sensible (como credenciales de PostgreSQL) se obtiene de
variables de entorno o de un archivo `.env` local que nunca se sube a Git.
Aquí también centralizamos los parámetros del clasificador de IA (modelo de
embeddings, número de vecinos k y umbrales de decisión) para poder calibrarlos
sin tocar código.
"""

from pathlib import Path

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Ajustes globales de la aplicación, del pipeline ETL y del clasificador."""

    database_url: str = (
        "postgresql+psycopg://gastos_user:gastos_pass_local@localhost:5432/gastos_db"
    )
    inbox_dir: Path = Path("inbox")
    default_bank_parser: str = "generic_es"
    log_level: str = "INFO"

    # --- Parámetros de categorización con IA (Fase 2) ---
    embedding_model_name: str = "paraphrase-multilingual-MiniLM-L12-v2"
    embedding_dimension: int = 384
    knn_neighbors: int = Field(default=5, ge=1, le=20)
    auto_similarity_threshold: float = Field(default=0.85, ge=0.0, le=1.0)
    review_similarity_threshold: float = Field(default=0.65, ge=0.0, le=1.0)
    cluster_similarity_threshold: float = Field(default=0.80, ge=0.0, le=1.0)

    # --- Notificaciones: SMTP (correo) y ntfy opcional (Fase 3) ---
    smtp_host: str = ""
    smtp_port: int = 587
    smtp_user: str = ""
    smtp_password: str = ""
    smtp_use_tls: bool = True
    notify_email_to: str = ""
    ntfy_url: str = ""
    ntfy_topic: str = "gastos-personales"
    notify_dry_run: bool = False

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )


def get_settings() -> Settings:
    """Devuelve una instancia de configuración lista para usar."""
    return Settings()
