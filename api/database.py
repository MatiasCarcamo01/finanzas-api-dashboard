"""Conexión a PostgreSQL: configuración, engine y sesiones de solo lectura."""

import logging
from collections.abc import Iterator
from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict
from sqlalchemy import create_engine, text
from sqlalchemy.orm import Session, sessionmaker

logger = logging.getLogger(__name__)


class Settings(BaseSettings):
    """Variables de entorno de la API (se leen de .env o del entorno del servidor)."""

    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    database_url: str
    cors_origins: str = "http://localhost:8501"  # separados por comas

    @property
    def cors_origins_list(self) -> list[str]:
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]


@lru_cache
def get_settings() -> Settings:
    """Devuelve la configuración (se crea una sola vez)."""
    return Settings()


def _normalize_url(url: str) -> str:
    """Fija el driver psycopg2 y corrige el prefijo antiguo postgres://."""
    if url.startswith("postgres://"):
        url = "postgresql://" + url[len("postgres://"):]
    if url.startswith("postgresql://"):
        url = "postgresql+psycopg2://" + url[len("postgresql://"):]
    return url


# Pool pequeño: los planes gratuitos limitan las conexiones simultáneas.
# pool_pre_ping y pool_recycle evitan usar conexiones cerradas por la base "dormida".
engine = create_engine(
    _normalize_url(get_settings().database_url),
    pool_size=5,
    max_overflow=2,
    pool_pre_ping=True,
    pool_recycle=300,
    connect_args={"connect_timeout": 10},
)

SessionLocal = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)


def get_db() -> Iterator[Session]:
    """Dependencia de FastAPI: una sesión por petición, siempre de solo lectura.

    - SET TRANSACTION READ ONLY: la base rechaza cualquier escritura.
    - statement_timeout: corta consultas que tarden más de 10 segundos.
    """
    db = SessionLocal()
    try:
        db.execute(text("SET TRANSACTION READ ONLY; SET LOCAL statement_timeout = 10000"))
        yield db
    finally:
        db.close()  # devuelve la conexión al pool (con rollback implícito)