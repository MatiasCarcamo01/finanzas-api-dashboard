"""Dashboard interactivo del monitor financiero (Streamlit + Plotly).

Consume la API REST en lugar de acceder a la base de datos, de modo que la
arquitectura queda desacoplada: PostgreSQL -> API -> Dashboard.
"""

import os
from datetime import date, timedelta
from urllib.parse import quote

import pandas as pd
import plotly.express as px
import plotly.graph_objects as go
import requests
import streamlit as st
from plotly.subplots import make_subplots

# --- Configuración ------------------------------------------------------------
st.set_page_config(page_title="Monitor Financiero", page_icon="📈", layout="wide")

GREEN = "#16a34a"
RED = "#dc2626"
BLUE = "#2563eb"
ORANGE = "#f59e0b"

# Período -> días hacia atrás (None = todo el histórico)
PERIODOS = {"1M": 30, "3M": 90, "6M": 180, "1A": 365, "Todo": None}

COLUMNAS_NUMERICAS = [
    "apertura", "maximo", "minimo", "cierre", "volumen",
    "retorno_diario_pct", "media_movil_7d", "media_movil_30d", "volatilidad_30d",
]


def get_api_url() -> str:
    """URL de la API: variable de entorno, o secreto de Streamlit, o localhost."""
    url = os.getenv("API_URL")
    if not url:
        try:
            url = st.secrets["API_URL"]
        except Exception:  # no hay secrets.toml o no tiene esa clave
            url = "http://127.0.0.1:8000"
    return url.rstrip("/")


API_URL = get_api_url()


# --- Acceso a la API (con caché) ------------------------------------------------
@st.cache_data(ttl=600, show_spinner=False)
def api_get(path: str, params: dict | None = None):
    """GET a la API con caché de 10 minutos (los datos cambian una vez al día).

    El timeout de 60 s tolera el arranque en frío de un servidor gratuito.
    """
    response = requests.get(f"{API_URL}{path}", params=params, timeout=60)
    response.raise_for_status()
    return response.json()


def fetch(path: str, params: dict | None = None):
    """Llama a la API; si falla, muestra un mensaje claro y detiene la página."""
    try:
        return api_get(path, params)
    except requests.exceptions.ConnectionError:
        st.error(f"No se pudo conectar con la API en {API_URL}. ¿Está en ejecución?")
    except requests.exceptions.Timeout:
        st.error("La API tardó demasiado en responder. Reintenta en unos segundos.")
    except requests.exceptions.HTTPError as exc:
        st.error(f"La API respondió con un error ({exc.response.status_code}).")
    st.stop()


def get_activos() -> pd.DataFrame:
    """Catálogo de activos (ticker, nombre, categoría, moneda)."""
    return pd.DataFrame(fetch("/activos"))


def get_precios(ticker: str, desde: date | None) -> pd.DataFrame:
    """Histórico de un activo, en orden cronológico y con tipos numéricos."""
    params: dict = {"limit": 5000}
    if desde:
        params["fecha_inicio"] = desde.isoformat()
    df = pd.DataFrame(fetch(f"/precios/{quote(ticker, safe='')}", params))
    if df.empty:
        return df
    df["fecha"] = pd.to_datetime(df["fecha"])
    df[COLUMNAS_NUMERICAS] = df[COLUMNAS_NUMERICAS].apply(pd.to_numeric, errors="coerce")
    return df


# --- Gráficos -----------------------------------------------------------------------
def barras_horizontales(df: pd.DataFrame, x: str, y: str, titulo: str) -> go.Figure:
    """Barras horizontales: verde si el valor es positivo y rojo si es negativo.

    El DataFrame debe venir ordenado de mayor a menor (la primera fila queda arriba).
    """
    fig = go.Figure(
        go.Bar(
            x=df[x],
            y=df[y],
            orientation="h",
            marker_color=[GREEN if v >= 0 else RED for v in df[x]],
            text=[f"{v:+.2f}%" for v in df[x]],
            textposition="outside",
            cliponaxis=False,
            hovertemplate="%{y}: %{x:+.2f}%<extra></extra>",
        )
    )
    fig.add_vline(x=0, line_width=1, line_color="gray")
    fig.update_layout(
        title=titulo,
        height=max(260, 55 * len(df) + 90),
        margin=dict(l=10, r=50, t=50, b=10),
        yaxis=dict(autorange="reversed"),
        xaxis_title=None,
        yaxis_title=None,
    )
    return fig


def grafico_velas(df: pd.DataFrame, nombre: str, categoria: str) -> go.Figure:
    """Velas japonesas + medias móviles de 7 y 30 días (+ volumen si existe)."""
    con_volumen = df["volumen"].fillna(0).sum() > 0  # las divisas traen volumen 0
    fig = make_subplots(
        rows=2 if con_volumen else 1,
        cols=1,
        shared_xaxes=True,
        vertical_spacing=0.03,
        row_heights=[0.75, 0.25] if con_volumen else [1.0],
    )
    fig.add_trace(
        go.Candlestick(
            x=df["fecha"], open=df["apertura"], high=df["maximo"],
            low=df["minimo"], close=df["cierre"], name="Precio",
            increasing_line_color=GREEN, decreasing_line_color=RED,
        ),
        row=1, col=1,
    )
    fig.add_trace(
        go.Scatter(x=df["fecha"], y=df["media_movil_7d"], name="Media móvil 7d",
                   line=dict(color=BLUE, width=1.5)),
        row=1, col=1,
    )
    fig.add_trace(
        go.Scatter(x=df["fecha"], y=df["media_movil_30d"], name="Media móvil 30d",
                   line=dict(color=ORANGE, width=1.5)),
        row=1, col=1,
    )
    if con_volumen:
        fig.add_trace(
            go.Bar(x=df["fecha"], y=df["volumen"], name="Volumen",
                   marker_color="rgba(100,116,139,0.5)"),
            row=2, col=1,
        )
    if categoria != "cripto":
        # Bolsa y divisas no cotizan el fin de semana: se quitan los huecos.
        fig.update_xaxes(rangebreaks=[dict(bounds=["sat", "mon"])])
    fig.update_layout(
        title=f"{nombre}: precio y medias móviles",
        xaxis_rangeslider_visible=False,
        height=560 if con_volumen else 480,
        hovermode="x unified",
        legend=dict(orientation="h", y=1.08),
        margin=dict(l=10, r=10, t=80, b=10),
    )
    return fig


# --- Pestaña 1: Resumen del mercado --------------------------------------------------
def render_resumen() -> None:
    top = st.slider("Activos en cada ranking", min_value=1, max_value=5, value=3)
    resumen = fetch("/resumen/mercado", {"top": top})

    subidas, caidas = resumen["top_subidas"], resumen["top_caidas"]
    sobre, bajo = resumen["sobre_media_30d"], resumen["bajo_media_30d"]
    total = len(sobre) + len(bajo)

    c1, c2, c3, c4 = st.columns(4)
    c1.metric("Datos al", resumen["fecha_referencia"])
    c2.metric("Sobre su media de 30 días", f"{len(sobre)} de {total}")
    if subidas:
        c3.metric("Mayor subida", subidas[0]["nombre"], f"{subidas[0]['retorno_diario_pct']:+.2f}%")
    if caidas:
        c4.metric("Peor retorno", caidas[0]["nombre"], f"{caidas[0]['retorno_diario_pct']:+.2f}%")

    col_a, col_b = st.columns(2)

    movimientos = pd.DataFrame(subidas + caidas)
    with col_a:
        if movimientos.empty:
            st.info("Aún no hay retornos diarios para mostrar.")
        else:
            movimientos = movimientos.drop_duplicates("ticker").sort_values(
                "retorno_diario_pct", ascending=False
            )
            st.plotly_chart(
                barras_horizontales(movimientos, "retorno_diario_pct", "nombre",
                                    "Retorno del último día (%)"),
                width="stretch",
            )

    posicion = pd.DataFrame(sobre + bajo)
    with col_b:
        if posicion.empty:
            st.info("Aún no hay historia suficiente para la media móvil de 30 días.")
        else:
            posicion = posicion.sort_values("distancia_pct", ascending=False)
            st.plotly_chart(
                barras_horizontales(posicion, "distancia_pct", "nombre",
                                    "Distancia al promedio móvil de 30 días (%)"),
                width="stretch",
            )
            with st.expander("Ver datos"):
                st.dataframe(
                    posicion[["nombre", "fecha", "cierre", "media_movil_30d", "distancia_pct"]],
                    hide_index=True,
                    width="stretch",
                )


# --- Pestaña 2: Detalle del activo --------------------------------------------------
def render_detalle() -> None:
    activos = get_activos()
    if activos.empty:
        st.warning("No hay activos disponibles.")
        return

    etiquetas = {f"{a.nombre} ({a.ticker})": a.ticker for a in activos.itertuples()}
    col_a, col_b = st.columns([2, 3])
    seleccion = col_a.selectbox("Activo", list(etiquetas))
    periodo = col_b.radio("Período", list(PERIODOS), index=1, horizontal=True)

    ticker = etiquetas[seleccion]
    info = activos[activos["ticker"] == ticker].iloc[0]
    dias = PERIODOS[periodo]
    desde = date.today() - timedelta(days=dias) if dias else None

    df = get_precios(ticker, desde)
    if df.empty:
        st.warning("No hay datos para este activo en el período elegido.")
        return

    ultimo = df.iloc[-1]
    decimales = 4 if info["categoria"] == "divisa" else 2

    m1, m2, m3, m4 = st.columns(4)
    retorno = ultimo["retorno_diario_pct"]
    m1.metric(
        "Último cierre",
        f"{ultimo['cierre']:,.{decimales}f} {info['moneda']}",
        f"{retorno:+.2f}%" if pd.notna(retorno) else None,
    )
    vol = ultimo["volatilidad_30d"]
    m2.metric("Volatilidad 30 días", f"{vol:.2f}%" if pd.notna(vol) else "—")
    if pd.notna(ultimo["media_movil_7d"]) and pd.notna(ultimo["media_movil_30d"]):
        tendencia = "Alcista" if ultimo["media_movil_7d"] > ultimo["media_movil_30d"] else "Bajista"
    else:
        tendencia = "—"
    m3.metric("Tendencia (media 7d vs 30d)", tendencia)
    m4.metric("Datos al", ultimo["fecha"].strftime("%Y-%m-%d"))

    st.plotly_chart(grafico_velas(df, info["nombre"], info["categoria"]), width="stretch")

    col1, col2 = st.columns(2)
    with col1:
        ret = df.dropna(subset=["retorno_diario_pct"])
        fig_ret = go.Figure(
            go.Bar(
                x=ret["fecha"], y=ret["retorno_diario_pct"],
                marker_color=[GREEN if v >= 0 else RED for v in ret["retorno_diario_pct"]],
            )
        )
        fig_ret.update_layout(title="Retorno diario (%)", height=300,
                              margin=dict(l=10, r=10, t=50, b=10))
        st.plotly_chart(fig_ret, width="stretch")
    with col2:
        vol_df = df.dropna(subset=["volatilidad_30d"])
        if vol_df.empty:
            st.info("Aún no hay historia suficiente para calcular la volatilidad de 30 días.")
        else:
            fig_vol = px.line(vol_df, x="fecha", y="volatilidad_30d",
                              title="Volatilidad 30 días (desv. estándar de retornos, %)")
            fig_vol.update_traces(line_color=BLUE)
            fig_vol.update_layout(height=300, margin=dict(l=10, r=10, t=50, b=10),
                                  xaxis_title=None, yaxis_title=None)
            st.plotly_chart(fig_vol, width="stretch")

    with st.expander("Ver datos"):
        st.dataframe(df.sort_values("fecha", ascending=False), hide_index=True, width="stretch")
        archivo = ticker.replace("^", "").replace("=", "_")
        st.download_button(
            "Descargar CSV",
            df.to_csv(index=False).encode("utf-8"),
            file_name=f"{archivo}.csv",
            mime="text/csv",
        )


# --- Página principal ------------------------------------------------------------------
st.title("📈 Monitor Financiero")
st.caption(
    "Acciones, índices, criptomonedas y divisas · "
    "Yahoo Finance → pipeline ETL → PostgreSQL → API → dashboard"
)

with st.sidebar:
    st.header("Opciones")
    if st.button("🔄 Actualizar datos"):
        st.cache_data.clear()
        st.rerun()
    st.caption(
        "Los datos se cargan de lunes a viernes. Cada consulta se guarda 10 minutos "
        "en caché; usa el botón para forzar una actualización."
    )

tab_resumen, tab_detalle = st.tabs(["📊 Resumen", "🔎 Detalle del activo"])
with tab_resumen:
    render_resumen()
with tab_detalle:
    render_detalle()

st.divider()
st.caption("Información con fines educativos e informativos. No constituye asesoría financiera.")