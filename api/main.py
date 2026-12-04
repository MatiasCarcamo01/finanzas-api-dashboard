"""Punto de entrada de la API REST del monitor financiero."""

import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, RedirectResponse
from sqlalchemy import text
from sqlalchemy.exc import OperationalError, SQLAlchemyError

from api.database import engine, get_settings
from api.routers import activos
from api.schemas import HealthOut

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)-8s | %(name)s | %(message)s",
)
logger = logging.getLogger("api")


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Ciclo de vida: cierra el pool de conexiones al apagar el servidor."""
    logger.info("API iniciada")
    yield
    engine.dispose()
    logger.info("Conexiones a la base cerradas")


app = FastAPI(
    title="API Monitor Financiero",
    description="Consulta de precios diarios, métricas y resumen de mercado "
                "(acciones, índices, cripto y divisas). Solo lectura.",
    version="1.0.0",
    lifespan=lifespan,
)

# CORS: solo lectura (GET) y solo desde los orígenes configurados.
app.add_middleware(
    CORSMiddleware,
    allow_origins=get_settings().cors_origins_list,
    allow_methods=["GET"],
    allow_headers=["*"],
)

app.include_router(activos.router)


# --- Manejo global de errores (el más específico gana) -----------------------
@app.exception_handler(OperationalError)
async def db_unavailable_handler(request: Request, exc: OperationalError):
    logger.error("Base de datos no disponible: %s", exc.orig)
    return JSONResponse(
        status_code=503,
        content={"detail": "Base de datos no disponible. Reintenta en unos segundos."},
    )


@app.exception_handler(SQLAlchemyError)
async def db_error_handler(request: Request, exc: SQLAlchemyError):
    logger.exception("Error de base de datos en %s", request.url.path)
    return JSONResponse(status_code=500, content={"detail": "Error interno al consultar la base de datos."})


@app.exception_handler(Exception)
async def unhandled_error_handler(request: Request, exc: Exception):
    logger.exception("Error no controlado en %s", request.url.path)
    return JSONResponse(status_code=500, content={"detail": "Error interno del servidor."})


# --- Endpoints del sistema -----------------------------------------------------
@app.get("/", include_in_schema=False)
def root():
    return RedirectResponse(url="/docs")


@app.get(
    "/health",
    response_model=HealthOut,
    tags=["Sistema"],
    summary="Estado de la API y de la conexión a PostgreSQL",
    responses={503: {"model": HealthOut, "description": "La base de datos no responde"}},
)
def health():
    try:
        with engine.connect() as conn:
            conn.execute(text("SELECT 1"))
    except SQLAlchemyError:
        logger.exception("Health check: la base de datos no responde")
        return JSONResponse(status_code=503, content={"status": "degraded", "database": "error"})
    return HealthOut(status="ok", database="ok")


@app.get("/health/live", tags=["Sistema"], summary="La API responde (sin consultar la base)")
def health_live():
    """Chequeo ligero para la plataforma de despliegue: no abre conexión a PostgreSQL."""
    return {"status": "ok"}