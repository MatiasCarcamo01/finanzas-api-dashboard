"""Endpoints analíticos: catálogo de activos, históricos de precios y resumen de mercado.

Todas las consultas usan SQL parametrizado (text + parámetros enlazados):
los valores que envía el usuario nunca se concatenan dentro del SQL.
"""

from datetime import date
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import text
from sqlalchemy.engine import Result
from sqlalchemy.orm import Session

from api.database import get_db
from api.schemas import ActivoOut, PrecioOut, ResumenMercadoOut

router = APIRouter()

Categoria = Literal["indice", "accion", "cripto", "divisa"]

# {orden} solo recibe las constantes "DESC" o "ASC" definidas en este archivo.
SQL_MOVIMIENTOS = """
    SELECT ticker, nombre, categoria, fecha, cierre, retorno_diario_pct
    FROM vw_ultimo_dia
    WHERE retorno_diario_pct IS NOT NULL
    ORDER BY retorno_diario_pct {orden}
    LIMIT :top
"""

SQL_POSICION_MEDIA = """
    SELECT ticker, nombre, fecha, cierre, media_movil_30d,
           ROUND((cierre / media_movil_30d - 1) * 100, 2) AS distancia_pct
    FROM vw_ultimo_dia
    WHERE media_movil_30d IS NOT NULL
    ORDER BY distancia_pct DESC
"""


def _rows(result: Result) -> list[dict]:
    """Convierte el resultado de SQLAlchemy en una lista de diccionarios."""
    return [dict(r) for r in result.mappings().all()]


@router.get(
    "/activos",
    response_model=list[ActivoOut],
    tags=["Activos"],
    summary="Lista los activos disponibles",
)
def listar_activos(
    categoria: Categoria | None = Query(None, description="Filtra por categoría"),
    db: Session = Depends(get_db),
):
    sql = "SELECT ticker, nombre, categoria, moneda FROM dim_activos"
    params: dict = {}
    if categoria:
        sql += " WHERE categoria = :categoria"
        params["categoria"] = categoria
    sql += " ORDER BY categoria, nombre"
    return _rows(db.execute(text(sql), params))


@router.get(
    "/precios/{ticker}",
    response_model=list[PrecioOut],
    tags=["Precios"],
    summary="Histórico de precios y medias móviles de un activo",
)
def historico_precios(
    ticker: str,
    fecha_inicio: date | None = Query(None, description="Formato YYYY-MM-DD"),
    fecha_fin: date | None = Query(None, description="Formato YYYY-MM-DD"),
    limit: int = Query(365, ge=1, le=5000, description="Máximo de filas (las más recientes)"),
    db: Session = Depends(get_db),
):
    ticker = ticker.strip().upper()

    if fecha_inicio and fecha_fin and fecha_inicio > fecha_fin:
        raise HTTPException(status_code=422, detail="fecha_inicio no puede ser posterior a fecha_fin")

    existe = db.execute(text("SELECT 1 FROM dim_activos WHERE ticker = :t"), {"t": ticker}).first()
    if existe is None:
        raise HTTPException(status_code=404, detail=f"Ticker '{ticker}' no encontrado")

    # Filtros dinámicos: solo se agregan fragmentos fijos; los valores van como parámetros.
    filtros = ["ticker = :ticker"]
    params: dict = {"ticker": ticker, "limit": limit}
    if fecha_inicio:
        filtros.append("fecha >= :fecha_inicio")
        params["fecha_inicio"] = fecha_inicio
    if fecha_fin:
        filtros.append("fecha <= :fecha_fin")
        params["fecha_fin"] = fecha_fin
    where = " AND ".join(filtros)

    # Se toman las N filas más recientes y se devuelven en orden cronológico.
    sql = f"""
        SELECT * FROM (
            SELECT fecha, ticker, apertura, maximo, minimo, cierre, volumen,
                   retorno_diario_pct, media_movil_7d, media_movil_30d, volatilidad_30d
            FROM fact_precios_diarios
            WHERE {where}
            ORDER BY fecha DESC
            LIMIT :limit
        ) recientes
        ORDER BY fecha ASC
    """
    return _rows(db.execute(text(sql), params))


@router.get(
    "/resumen/mercado",
    response_model=ResumenMercadoOut,
    tags=["Mercado"],
    summary="Resumen del último dato disponible de cada activo",
)
def resumen_mercado(
    top: int = Query(3, ge=1, le=10, description="Cantidad de activos en los rankings de subidas y caídas"),
    db: Session = Depends(get_db),
):
    # Cada activo usa su propio último día (cripto cotiza hoy; la bolsa, el último día hábil).
    fecha_ref = db.execute(text("SELECT MAX(fecha) FROM vw_ultimo_dia")).scalar()
    if fecha_ref is None:
        raise HTTPException(status_code=404, detail="Aún no hay datos cargados")

    subidas = _rows(db.execute(text(SQL_MOVIMIENTOS.format(orden="DESC")), {"top": top}))
    caidas = _rows(db.execute(text(SQL_MOVIMIENTOS.format(orden="ASC")), {"top": top}))
    posicion = _rows(db.execute(text(SQL_POSICION_MEDIA)))

    return {
        "fecha_referencia": fecha_ref,
        "top_subidas": subidas,
        "top_caidas": caidas,
        "sobre_media_30d": [p for p in posicion if p["distancia_pct"] > 0],
        "bajo_media_30d": sorted(
            (p for p in posicion if p["distancia_pct"] < 0),
            key=lambda p: p["distancia_pct"],
        ),
    }