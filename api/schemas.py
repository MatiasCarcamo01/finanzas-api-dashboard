"""Modelos Pydantic: contrato de salida de la API (lo que se ve en /docs)."""

from datetime import date

from pydantic import BaseModel, ConfigDict


class ActivoOut(BaseModel):
    """Un activo del catálogo (dim_activos)."""

    model_config = ConfigDict(
        json_schema_extra={
            "example": {"ticker": "BTC-USD", "nombre": "Bitcoin", "categoria": "cripto", "moneda": "USD"}
        }
    )

    ticker: str
    nombre: str
    categoria: str
    moneda: str


class PrecioOut(BaseModel):
    """Un día de precios y métricas de un activo (fact_precios_diarios)."""

    fecha: date
    ticker: str
    apertura: float
    maximo: float
    minimo: float
    cierre: float
    volumen: int
    # Las métricas son None mientras no haya historia suficiente para la ventana.
    retorno_diario_pct: float | None = None
    media_movil_7d: float | None = None
    media_movil_30d: float | None = None
    volatilidad_30d: float | None = None


class MovimientoOut(BaseModel):
    """Retorno del último día disponible de un activo."""

    ticker: str
    nombre: str
    categoria: str
    fecha: date
    cierre: float
    retorno_diario_pct: float


class PosicionMediaOut(BaseModel):
    """Posición del cierre respecto de su media móvil de 30 días."""

    ticker: str
    nombre: str
    fecha: date
    cierre: float
    media_movil_30d: float
    distancia_pct: float  # (cierre / media_movil_30d - 1) * 100


class ResumenMercadoOut(BaseModel):
    """Resumen del último dato disponible de cada activo."""

    fecha_referencia: date  # el dato más reciente entre todos los activos
    top_subidas: list[MovimientoOut]
    top_caidas: list[MovimientoOut]
    sobre_media_30d: list[PosicionMediaOut]
    bajo_media_30d: list[PosicionMediaOut]


class HealthOut(BaseModel):
    """Estado de la API y de su conexión a la base de datos."""

    status: str
    database: str