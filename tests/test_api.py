"""Tests de contrato de la API con una base de datos simulada (sin red ni credenciales)."""

from datetime import date

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.exc import OperationalError

import api.main as main_module
from api.database import get_db
from api.main import app

# --- Datos de prueba ----------------------------------------------------------
HOY = date(2026, 12, 3)

ACTIVOS = [
    {"ticker": "BTC-USD", "nombre": "Bitcoin", "categoria": "cripto", "moneda": "USD"},
    {"ticker": "AAPL", "nombre": "Apple", "categoria": "accion", "moneda": "USD"},
]

PRECIOS = [
    {"fecha": date(2026, 12, 1), "ticker": "AAPL", "apertura": 100.0, "maximo": 102.0,
     "minimo": 99.0, "cierre": 101.0, "volumen": 1000, "retorno_diario_pct": None,
     "media_movil_7d": None, "media_movil_30d": None, "volatilidad_30d": None},
    {"fecha": date(2026, 12, 2), "ticker": "AAPL", "apertura": 101.0, "maximo": 103.0,
     "minimo": 100.0, "cierre": 102.0, "volumen": 1200, "retorno_diario_pct": 0.9901,
     "media_movil_7d": None, "media_movil_30d": None, "volatilidad_30d": None},
]

SUBIDAS = [
    {"ticker": "^IXIC", "nombre": "NASDAQ Composite", "categoria": "indice",
     "fecha": HOY, "cierre": 24773.02, "retorno_diario_pct": 0.34},
    {"ticker": "^GSPC", "nombre": "S&P 500", "categoria": "indice",
     "fecha": HOY, "cierre": 7405.98, "retorno_diario_pct": 0.06},
]

CAIDAS = [
    {"ticker": "BTC-USD", "nombre": "Bitcoin", "categoria": "cripto",
     "fecha": HOY, "cierre": 53791.44, "retorno_diario_pct": -8.62},
    {"ticker": "MSFT", "nombre": "Microsoft", "categoria": "accion",
     "fecha": HOY, "cierre": 467.11, "retorno_diario_pct": -1.98},
]

# Orden que devuelve el SQL real: de mayor a menor distancia a la media.
POSICION = [
    {"ticker": "USDCLP=X", "nombre": "USD/CLP", "fecha": HOY, "cierre": 1029.47,
     "media_movil_30d": 995.89, "distancia_pct": 3.37},
    {"ticker": "AAPL", "nombre": "Apple", "fecha": HOY, "cierre": 346.85,
     "media_movil_30d": 348.86, "distancia_pct": -0.58},
    {"ticker": "BTC-USD", "nombre": "Bitcoin", "fecha": HOY, "cierre": 53791.44,
     "media_movil_30d": 65394.97, "distancia_pct": -17.74},
]


# --- Dobles de prueba -----------------------------------------------------------
class FakeResult:
    """Imita el resultado de SQLAlchemy (solo los métodos que usa la API)."""

    def __init__(self, rows=None, scalar=None):
        self._rows = rows or []
        self._scalar = scalar

    def mappings(self):
        return self

    def all(self):
        return self._rows

    def first(self):
        return self._rows[0] if self._rows else None

    def scalar(self):
        return self._scalar


class FakeSession:
    """Sesión falsa: responde según el SQL recibido."""

    def __init__(self, hay_datos: bool = True):
        self.hay_datos = hay_datos

    def execute(self, statement, params=None):
        sql = " ".join(str(statement).split())  # normaliza espacios y saltos de línea
        params = params or {}

        if "SELECT 1 FROM dim_activos" in sql:
            existe = any(a["ticker"] == params["t"] for a in ACTIVOS)
            return FakeResult([{"ok": 1}] if existe else [])
        if "FROM dim_activos" in sql:
            filas = [a for a in ACTIVOS if params.get("categoria") in (None, a["categoria"])]
            return FakeResult(filas)
        if "FROM fact_precios_diarios" in sql:
            return FakeResult(PRECIOS)
        if "SELECT MAX(fecha) FROM vw_ultimo_dia" in sql:
            return FakeResult(scalar=HOY if self.hay_datos else None)
        if "ORDER BY retorno_diario_pct DESC" in sql:
            return FakeResult(SUBIDAS)
        if "ORDER BY retorno_diario_pct ASC" in sql:
            return FakeResult(CAIDAS)
        if "distancia_pct" in sql:
            return FakeResult(POSICION)
        raise AssertionError(f"SQL no previsto en el test: {sql}")

    def close(self):
        pass


class BrokenSession:
    """Sesión que falla con la excepción indicada."""

    def __init__(self, exc: Exception):
        self.exc = exc

    def execute(self, *args, **kwargs):
        raise self.exc

    def close(self):
        pass


class FakeEngine:
    """Engine falso cuya conexión funciona (para /health)."""

    def connect(self):
        return self

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def execute(self, *args, **kwargs):
        return FakeResult([{"ok": 1}])


class BrokenEngine:
    """Engine falso que no logra conectar."""

    def connect(self):
        raise OperationalError("SELECT 1", {}, Exception("sin conexion"))


# --- Fixtures --------------------------------------------------------------------
def make_client(session, raise_server_exceptions: bool = True) -> TestClient:
    app.dependency_overrides[get_db] = lambda: session
    return TestClient(app, raise_server_exceptions=raise_server_exceptions)


@pytest.fixture(autouse=True)
def limpiar_overrides():
    yield
    app.dependency_overrides.clear()


@pytest.fixture
def client() -> TestClient:
    return make_client(FakeSession())


# --- /health ---------------------------------------------------------------------
def test_health_live_no_consulta_la_base(monkeypatch):
    monkeypatch.setattr(main_module, "engine", BrokenEngine())
    response = TestClient(app).get("/health/live")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_health_ok(monkeypatch):
    monkeypatch.setattr(main_module, "engine", FakeEngine())
    response = TestClient(app).get("/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok", "database": "ok"}


def test_health_degradado_si_la_base_falla(monkeypatch):
    monkeypatch.setattr(main_module, "engine", BrokenEngine())
    response = TestClient(app).get("/health")
    assert response.status_code == 503
    assert response.json() == {"status": "degraded", "database": "error"}


# --- /activos --------------------------------------------------------------------
def test_listar_activos(client):
    response = client.get("/activos")
    assert response.status_code == 200
    datos = response.json()
    assert len(datos) == 2
    assert set(datos[0]) == {"ticker", "nombre", "categoria", "moneda"}


def test_listar_activos_filtra_por_categoria(client):
    response = client.get("/activos", params={"categoria": "cripto"})
    assert response.status_code == 200
    assert [a["ticker"] for a in response.json()] == ["BTC-USD"]


def test_categoria_invalida_devuelve_422(client):
    response = client.get("/activos", params={"categoria": "bonos"})
    assert response.status_code == 422


# --- /precios/{ticker} -------------------------------------------------------------
def test_precios_ok(client):
    response = client.get("/precios/AAPL")
    assert response.status_code == 200
    datos = response.json()
    assert [p["fecha"] for p in datos] == ["2026-12-01", "2026-12-02"]  # orden cronológico
    assert datos[0]["retorno_diario_pct"] is None  # sin historia: null, no 0
    assert datos[1]["retorno_diario_pct"] == pytest.approx(0.9901)


def test_precios_acepta_ticker_en_minusculas(client):
    assert client.get("/precios/aapl").status_code == 200


def test_precios_ticker_inexistente_devuelve_404(client):
    response = client.get("/precios/ZZZZ")
    assert response.status_code == 404
    assert "ZZZZ" in response.json()["detail"]


def test_precios_rango_de_fechas_invalido_devuelve_422(client):
    response = client.get(
        "/precios/AAPL", params={"fecha_inicio": "2026-11-01", "fecha_fin": "2026-10-01"}
    )
    assert response.status_code == 422


@pytest.mark.parametrize("limit", [0, 5001])
def test_precios_limit_fuera_de_rango_devuelve_422(client, limit):
    assert client.get("/precios/AAPL", params={"limit": limit}).status_code == 422


# --- /resumen/mercado --------------------------------------------------------------
def test_resumen_mercado_estructura(client):
    response = client.get("/resumen/mercado", params={"top": 2})
    assert response.status_code == 200
    datos = response.json()

    assert datos["fecha_referencia"] == "2026-12-03"
    assert [m["ticker"] for m in datos["top_subidas"]] == ["^IXIC", "^GSPC"]
    assert [m["ticker"] for m in datos["top_caidas"]] == ["BTC-USD", "MSFT"]
    assert [p["ticker"] for p in datos["sobre_media_30d"]] == ["USDCLP=X"]
    # Los que están por debajo se ordenan de la mayor distancia a la menor.
    assert [p["ticker"] for p in datos["bajo_media_30d"]] == ["BTC-USD", "AAPL"]
    assert all(p["distancia_pct"] < 0 for p in datos["bajo_media_30d"])


def test_resumen_mercado_sin_datos_devuelve_404():
    response = make_client(FakeSession(hay_datos=False)).get("/resumen/mercado")
    assert response.status_code == 404


# --- Manejo de errores ----------------------------------------------------------------
def test_error_de_base_devuelve_503():
    session = BrokenSession(OperationalError("SELECT 1", {}, Exception("conexion rota")))
    response = make_client(session).get("/activos")
    assert response.status_code == 503
    assert "no disponible" in response.json()["detail"]


def test_error_inesperado_no_filtra_detalles():
    session = BrokenSession(RuntimeError("secreto interno"))
    response = make_client(session, raise_server_exceptions=False).get("/activos")
    assert response.status_code == 500
    assert "secreto interno" not in response.text