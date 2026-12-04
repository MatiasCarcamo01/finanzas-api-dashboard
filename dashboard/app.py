"""Dashboard interactivo del monitor financiero (Streamlit + Plotly).

Consume la API REST en lugar de acceder a la base de datos, de modo que la
arquitectura queda desacoplada: PostgreSQL -> API -> Dashboard.
"""

import os
import time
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


@st.cache_data(ttl=600, show_spinner="Despertando la API (puede tardar cerca de un minuto)...")
def despertar_api() -> bool:
    """Despierta la API gratuita (se apaga tras 15 minutos sin tráfico).

    Llama al endpoint ligero /health/live con reintentos. Devuelve True si la API
    respondió. Si ya estaba despierta, tarda menos de un segundo; el resultado se
    guarda 10 minutos en caché, así que el mensaje solo aparece cuando hace falta.
    """
    for _ in range(3):
        try:
            requests.get(f"{API_URL}/health/live", timeout=40).raise_for_status()
            return True
        except requests.exceptions.RequestException:
            time.sleep(5)
    return False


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
def barras_horizontales(
    df: pd.DataFrame, x: str, y: str, titulo: str, colorear_signo: bool = True
) -> go.Figure:
    """Barras horizontales; el DataFrame debe venir ordenado (la primera fila queda arriba).

    Con colorear_signo=True: verde si es positivo y rojo si es negativo.
    Con colorear_signo=False: un solo color neutro (para volatilidad, por ejemplo).
    """
    if colorear_signo:
        colores = [GREEN if v >= 0 else RED for v in df[x]]
        formato = "{:+.2f}%"
    else:
        colores = [BLUE] * len(df)
        formato = "{:.2f}%"

    fig = go.Figure(
        go.Bar(
            x=df[x],
            y=df[y],
            orientation="h",
            marker_color=colores,
            text=[formato.format(v) for v in df[x]],
            textposition="outside",
            cliponaxis=False,
            hovertemplate="%{y}: %{x:.2f}%<extra></extra>",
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


# --- Series de varios activos ------------------------------------------------------
def cargar_series(activos: pd.DataFrame, tickers: list[str], desde: date | None) -> pd.DataFrame:
    """Precios de varios activos en un solo DataFrame largo (con la columna 'nombre')."""
    nombres = dict(zip(activos["ticker"], activos["nombre"]))
    partes = []
    for ticker in tickers:
        df = get_precios(ticker, desde)
        if not df.empty:
            df["nombre"] = nombres[ticker]
            partes.append(df)
    return pd.concat(partes, ignore_index=True) if partes else pd.DataFrame()


# --- Pestaña 3: Comparador (base 100) ---------------------------------------------------
def render_comparador() -> None:
    activos = get_activos()
    if activos.empty:
        st.warning("No hay activos disponibles.")
        return

    etiquetas = {f"{a.nombre} ({a.ticker})": a.ticker for a in activos.itertuples()}
    # Por defecto: el primer activo de cada categoría, para ver contrastes.
    por_categoria = activos.drop_duplicates("categoria")
    por_defecto = [f"{a.nombre} ({a.ticker})" for a in por_categoria.itertuples()]

    col_a, col_b = st.columns([3, 2])
    elegidos = col_a.multiselect(
        "Activos a comparar", list(etiquetas), default=por_defecto, max_selections=6
    )
    periodo = col_b.radio("Período", list(PERIODOS), index=1, horizontal=True, key="periodo_comp")

    if len(elegidos) < 2:
        st.info("Elige al menos dos activos para compararlos.")
        return

    dias = PERIODOS[periodo]
    desde = date.today() - timedelta(days=dias) if dias else None
    with st.spinner("Cargando series..."):
        datos = cargar_series(activos, [etiquetas[e] for e in elegidos], desde)

    if datos.empty or datos.groupby("ticker").size().min() < 3:
        st.warning("No hay suficientes datos en el período elegido.")
        return

    # Todas las series parten de 100 en la misma fecha: el primer día con dato de todos.
    inicio = datos.groupby("ticker")["fecha"].min().max()
    datos = datos[datos["fecha"] >= inicio].sort_values(["ticker", "fecha"]).copy()
    datos["base100"] = datos["cierre"] / datos.groupby("ticker")["cierre"].transform("first") * 100

    fig = px.line(
        datos, x="fecha", y="base100", color="nombre",
        title=f"Rendimiento relativo (base 100 el {inicio:%Y-%m-%d})",
    )
    fig.add_hline(y=100, line_dash="dot", line_color="gray")
    fig.update_layout(
        hovermode="x unified", height=480, legend_title=None,
        xaxis_title=None, yaxis_title="Índice (base 100)",
        margin=dict(l=10, r=10, t=60, b=10),
    )
    st.plotly_chart(fig, width="stretch")

    # Métricas del período (el primer día de cada serie queda fuera de las estadísticas
    # diarias, porque su retorno pertenece a un día anterior al período).
    base = datos.groupby("nombre")["cierre"].agg(["first", "last"])
    retorno = ((base["last"] / base["first"] - 1) * 100).rename("retorno_pct")
    diarios = datos[datos.groupby("ticker").cumcount() > 0].groupby("nombre")["retorno_diario_pct"]
    tabla = (
        pd.concat(
            [retorno, diarios.std().rename("volatilidad"),
             diarios.max().rename("mejor_dia"), diarios.min().rename("peor_dia")],
            axis=1,
        )
        .rename_axis("nombre")
        .reset_index()
    )

    col1, col2 = st.columns(2)
    with col1:
        st.plotly_chart(
            barras_horizontales(
                tabla.sort_values("retorno_pct", ascending=False),
                "retorno_pct", "nombre", "Retorno en el período (%)",
            ),
            width="stretch",
        )
    with col2:
        st.markdown("**Resumen del período**")
        st.dataframe(
            tabla.rename(columns={
                "nombre": "Activo", "retorno_pct": "Retorno (%)",
                "volatilidad": "Volatilidad diaria (%)",
                "mejor_dia": "Mejor día (%)", "peor_dia": "Peor día (%)",
            }).round(2),
            hide_index=True,
            width="stretch",
        )
        st.caption("Volatilidad diaria = desviación estándar de los retornos diarios del período.")


# --- Pestaña 4: Riesgo -------------------------------------------------------------------
def render_riesgo() -> None:
    activos = get_activos()
    if activos.empty:
        st.warning("No hay activos disponibles.")
        return

    periodos_riesgo = {k: PERIODOS[k] for k in ("3M", "6M", "1A", "Todo")}
    periodo = st.radio("Período", list(periodos_riesgo), horizontal=True, key="periodo_riesgo")
    dias = periodos_riesgo[periodo]
    desde = date.today() - timedelta(days=dias) if dias else None

    with st.spinner("Cargando series..."):
        datos = cargar_series(activos, list(activos["ticker"]), desde)
    if datos.empty:
        st.warning("No hay datos en el período elegido.")
        return

    datos = datos.sort_values(["ticker", "fecha"]).reset_index(drop=True)
    # Drawdown: caída porcentual desde el máximo previo dentro del período.
    datos["drawdown_pct"] = (datos["cierre"] / datos.groupby("ticker")["cierre"].cummax() - 1) * 100

    vol = datos.groupby("nombre")["volatilidad_30d"].last().dropna().sort_values(ascending=False)
    dd_max = datos.groupby("nombre")["drawdown_pct"].min().sort_values()

    # Correlaciones: solo días en que TODOS los activos tienen precio.
    cierres = datos.pivot(index="fecha", columns="nombre", values="cierre").dropna()
    retornos = cierres.pct_change(fill_method=None).dropna()
    corr = retornos.corr() if cierres.shape[1] >= 2 and len(retornos) >= 20 else None

    # Tarjetas
    c1, c2, c3 = st.columns(3)
    if not vol.empty:
        c1.metric("Más volátil (30 días)", vol.index[0], f"{vol.iloc[0]:.2f}% diario", delta_color="off")
    c2.metric("Mayor caída del período", dd_max.index[0], f"{dd_max.iloc[0]:.1f}%")
    if corr is not None:
        pares = corr.stack()
        # Quita la diagonal y los pares repetidos (A-B y B-A).
        pares = pares[pares.index.get_level_values(0) < pares.index.get_level_values(1)]
        a, b = pares.idxmax()
        c3.metric("Par más correlacionado", f"{a} / {b}", f"{pares.max():.2f}", delta_color="off")

    col_a, col_b = st.columns(2)
    with col_a:
        if vol.empty:
            st.info("Aún no hay historia suficiente para la volatilidad de 30 días.")
        else:
            st.plotly_chart(
                barras_horizontales(
                    vol.reset_index(), "volatilidad_30d", "nombre",
                    "Volatilidad de 30 días (% diario)", colorear_signo=False,
                ),
                width="stretch",
            )
    with col_b:
        st.plotly_chart(
            barras_horizontales(
                dd_max.reset_index(), "drawdown_pct", "nombre", "Caída máxima desde el máximo (%)"
            ),
            width="stretch",
        )

    fig_dd = px.line(
        datos, x="fecha", y="drawdown_pct", color="nombre",
        title="Caída desde el máximo a lo largo del tiempo (haz clic en la leyenda para ocultar activos)",
    )
    fig_dd.update_yaxes(ticksuffix="%")
    fig_dd.update_layout(
        hovermode="x unified", height=420, legend_title=None,
        xaxis_title=None, yaxis_title=None, margin=dict(l=10, r=10, t=60, b=10),
    )
    st.plotly_chart(fig_dd, width="stretch")

    if corr is None:
        st.info("No hay suficientes días en común para calcular correlaciones.")
    else:
        fig_corr = px.imshow(
            corr, text_auto=".2f", color_continuous_scale="RdBu", zmin=-1, zmax=1,
            aspect="auto", title=f"Correlación de retornos diarios ({len(retornos)} días en común)",
        )
        fig_corr.update_layout(height=520, margin=dict(l=10, r=10, t=60, b=10))
        st.plotly_chart(fig_corr, width="stretch")
        st.caption(
            "Azul = se mueven en la misma dirección; rojo = en direcciones opuestas; "
            "cerca de 0 = sin relación clara. Correlación no implica causalidad."
        )


# --- Página principal ------------------------------------------------------------------
st.title("📈 Monitor Financiero")
st.caption(
    "Acciones, índices, criptomonedas y divisas · "
    "Yahoo Finance → pipeline ETL → PostgreSQL → API → dashboard"
)

despertar_api()

with st.sidebar:
    st.header("Opciones")
    if st.button("🔄 Actualizar datos"):
        st.cache_data.clear()
        st.rerun()
    st.caption(
        "Los datos se cargan de lunes a viernes. Cada consulta se guarda 10 minutos "
        "en caché; usa el botón para forzar una actualización."
    )

tab_resumen, tab_detalle, tab_comparador, tab_riesgo = st.tabs(
    ["📊 Resumen", "🔎 Detalle del activo", "⚖️ Comparador", "🛡️ Riesgo"]
)
with tab_resumen:
    render_resumen()
with tab_detalle:
    render_detalle()
with tab_comparador:
    render_comparador()
with tab_riesgo:
    render_riesgo()

st.divider()
st.caption("Información con fines educativos e informativos. No constituye asesoría financiera.")