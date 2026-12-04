# 📊 Monitor Financiero: API REST + Dashboard

![Tests](https://github.com/MatiasCarcamo01/finanzas-api-dashboard/actions/workflows/tests.yml/badge.svg)

API REST (FastAPI) y dashboard interactivo (Streamlit + Plotly) sobre los datos que carga el pipeline ETL [`pipeline-financiero`](https://github.com/MatiasCarcamo01/pipeline-financiero): precios diarios de acciones, índices, criptomonedas y divisas, con retornos, medias móviles y volatilidad. Todo se ejecuta en servicios gratuitos.

## 🔗 Demo en vivo

| Componente | Enlace |
|---|---|
| Dashboard | [https://monitor-financiero.streamlit.app/#monitor-financiero] |
| API (documentación Swagger) | [finanzas-api-dashboard.onrender.com/docs](https://finanzas-api-dashboard.onrender.com/docs) |

> Al usar planes gratuitos, la API se apaga tras 15 minutos sin tráfico y el dashboard tras 12 horas. La primera visita puede tardar hasta un minuto en despertar; el dashboard muestra un aviso mientras tanto.

![Resumen del mercado](docs/dashboard-resumen.png)
![Detalle de un activo](docs/dashboard-detalle.png)

## Arquitectura

```mermaid
flowchart LR
    Y[Yahoo Finance] --> E[Pipeline ETL<br/>Python · GitHub Actions]
    E --> DB[(PostgreSQL<br/>Neon)]
    DB --> A[API REST<br/>FastAPI · Render]
    A --> D[Dashboard<br/>Streamlit · Streamlit Cloud]
    D --> U([Usuario])
```

El dashboard **consume la API, no la base de datos**: las capas están desacopladas y cualquier otro cliente podría reutilizar la misma API.

## Stack

| Capa | Tecnología |
|---|---|
| API | Python, FastAPI, SQLAlchemy, Pydantic |
| Dashboard | Streamlit, Plotly, pandas |
| Base de datos | PostgreSQL (Neon), acceso de solo lectura |
| Tests y CI | pytest, GitHub Actions |
| Despliegue | Docker en Render (API) y Streamlit Community Cloud (dashboard) |

## Endpoints

| Método y ruta | Descripción |
|---|---|
| `GET /health` | Estado de la API y de la conexión a PostgreSQL (`503` si la base falla) |
| `GET /health/live` | Chequeo ligero que no consulta la base; lo usa la plataforma de despliegue |
| `GET /activos` | Catálogo de activos; filtro opcional `categoria` |
| `GET /precios/{ticker}` | Histórico con medias móviles y volatilidad; parámetros `fecha_inicio`, `fecha_fin` y `limit` |
| `GET /resumen/mercado` | Mayores subidas y caídas del último día, y activos sobre o bajo su media de 30 días; parámetro `top` |

## Dashboard

| Pestaña | Pregunta que responde |
|---|---|
| 📊 Resumen | ¿Qué pasó en el último día de datos? |
| 🔎 Detalle del activo | ¿Cómo se ve un activo? Velas, medias móviles, volumen, retorno y volatilidad |
| ⚖️ Comparador | ¿Qué activo rindió más? Índice base 100 desde una fecha común |
| 🛡️ Riesgo | ¿Cuánto cayó cada activo desde su máximo? ¿Qué se mueve junto? |

## Estructura del repositorio

```
.
├── api/
│   ├── main.py              # app, CORS, manejo de errores, /health
│   ├── database.py          # configuración, engine y sesiones de solo lectura
│   ├── schemas.py           # modelos Pydantic (contrato de salida)
│   └── routers/activos.py   # endpoints analíticos
├── dashboard/
│   ├── app.py               # interfaz Streamlit
│   └── requirements.txt
├── tests/
│   ├── conftest.py
│   └── test_api.py
├── .github/workflows/tests.yml
├── Dockerfile
├── requirements.txt
├── requirements-dev.txt
├── pytest.ini
├── .env.example
└── README.md
```

## Decisiones de diseño

- **Solo lectura en capas.** La API usa un rol de PostgreSQL con permisos únicamente de lectura; además, cada petición abre su transacción como `READ ONLY` y con un límite de 10 s por consulta.
- **SQL parametrizado.** Los valores que envía el usuario nunca se concatenan dentro del SQL.
- **Contratos explícitos.** Las respuestas se validan con Pydantic; los errores de base de datos devuelven `503` o `500` sin filtrar detalles internos.
- **Tests de contrato con base simulada.** 16 tests con `TestClient` y `dependency_overrides`: no necesitan red ni credenciales y corren en cada `push` con GitHub Actions.
- **Dos chequeos de salud.** `/health` verifica la base; `/health/live` no la consulta, para que los chequeos de la plataforma no mantengan despierta la base gratuita.
- **Métricas calculadas una sola vez.** Las medias móviles y la volatilidad las calcula el ETL y se sirven desde la base; el dashboard no las recalcula sobre el rango visible, así que están correctas desde el primer día del período.
- **Comparaciones justas.** El comparador parte de 100 en una fecha común a todos los activos, y las correlaciones se calculan solo sobre los días en que todos cotizan, para no mezclar retornos de un día con retornos de fin de semana.
- **Rendimiento en planes gratuitos.** Caché de 10 minutos en el dashboard y un "despertador" que llama a `/health/live` con reintentos cuando la API estaba dormida.

## Cómo ejecutarlo en local

Requiere una base PostgreSQL con el esquema y las vistas que crea [`pipeline-financiero`](https://github.com/MatiasCarcamo01/pipeline-financiero) (el resumen de mercado usa la vista `vw_ultimo_dia`).

```bash
git clone https://github.com/MatiasCarcamo01/finanzas-api-dashboard.git
cd finanzas-api-dashboard

python -m venv .venv
# Windows:      .venv\Scripts\Activate.ps1
# Linux/macOS:  source .venv/bin/activate

pip install -r requirements-dev.txt
pip install -r dashboard/requirements.txt
cp .env.example .env        # y completa DATABASE_URL (usuario de solo lectura)
```

```bash
uvicorn api.main:app --reload       # API en http://127.0.0.1:8000/docs
streamlit run dashboard/app.py      # dashboard en http://localhost:8501
python -m pytest -q                 # tests
```

### Variables de entorno

| Variable | Dónde | Descripción |
|---|---|---|
| `DATABASE_URL` | API | Cadena de conexión de solo lectura a PostgreSQL |
| `CORS_ORIGINS` | API | Orígenes permitidos, separados por comas |
| `API_URL` | Dashboard | URL de la API (variable de entorno o secreto de Streamlit); por defecto `http://127.0.0.1:8000` |

## Despliegue

- **API:** servicio web con Docker en Render (plan gratuito). Variables: `DATABASE_URL` y `CORS_ORIGINS`; ruta de chequeo de salud: `/health/live`.
- **Dashboard:** Streamlit Community Cloud, con `dashboard/app.py` como archivo principal, Python 3.12 y el secreto `API_URL`.

## Limitaciones y próximos pasos

- Los planes gratuitos tienen arranque en frío; la primera visita tras un periodo de inactividad es lenta.
- La primera carga del dashboard hace una petición por activo; un endpoint que devuelva varios activos a la vez reduciría esas llamadas.
- La API es pública y de solo lectura, sin autenticación ni límite de peticiones.
- Los tests no tocan una base real; faltan tests de integración contra PostgreSQL.
- Los datos provienen de `yfinance`, una librería no oficial.

## Aviso

Proyecto con fines educativos e informativos. No constituye asesoría financiera.

## Autor

**[Matías Cárcamo]** · [https://www.linkedin.com/in/matias-carcamo-barrientos/] · [matias17carcamo@gmail.com]