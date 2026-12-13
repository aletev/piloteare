#!/usr/bin/env python3
import datetime
import random
import firebase_admin
from firebase_admin import credentials, firestore
import pandas as pd
import requests
import streamlit as st

# -----------------------------------------------------------------------------
# 1. CONFIGURACIÓN DE PÁGINA STREAMLIT
# -----------------------------------------------------------------------------
st.set_page_config(
    page_title="Piloteare Pro - CUA",
    page_icon="✈️",
    layout="wide",
    initial_sidebar_state="expanded",
)

st.title("✈️ Piloteare - Libro de Vuelo & Entrenamiento PPA")
st.caption("Centro Universitario de Aviación (CUA) - Matanza")
st.markdown("---")

st.markdown(
    """
    <style>
    div[data-testid="stDataFrame"] table td {
        white-space: normal !important;
        word-wrap: break-word !important;
    }
    </style>
""",
    unsafe_allow_html=True,
)


# -----------------------------------------------------------------------------
# 2. CONEXIÓN CON FIREBASE (FIRESTORE + REST AUTH)
# -----------------------------------------------------------------------------
@st.cache_resource
def init_firestore():
    if not firebase_admin._apps:
        cred_dict = dict(st.secrets["firebase"])
        cred = credentials.Certificate(cred_dict)
        firebase_admin.initialize_app(cred)
    return firestore.client()


db = init_firestore()
FIREBASE_API_KEY = st.secrets["FIREBASE_WEB_API_KEY"]


def firebase_login(email, password):
    url = f"https://identitytoolkit.googleapis.com/v1/accounts:signInWithPassword?key={FIREBASE_API_KEY}"
    resp = requests.post(
        url,
        json={"email": email, "password": password, "returnSecureToken": True},
        timeout=10,
    )
    return resp.json()


def firebase_signup(email, password, nombre_piloto):
    url = f"https://identitytoolkit.googleapis.com/v1/accounts:signUp?key={FIREBASE_API_KEY}"
    resp = requests.post(
        url,
        json={"email": email, "password": password, "returnSecureToken": True},
        timeout=10,
    )
    data = resp.json()
    if "localId" in data:
        uid = data["localId"]
        db.collection("usuarios").document(uid).set({
            "nombre": nombre_piloto,
            "email": email,
            "fecha_alta": datetime.datetime.now().strftime("%Y-%m-%d %H:%M"),
        })
    return data


for k, v in {
    "authenticated": False,
    "uid": None,
    "user_email": None,
    "user_nombre": None,
}.items():
    if k not in st.session_state:
        st.session_state[k] = v


def login_sidebar():
    st.sidebar.markdown("---")
    st.sidebar.subheader("🔒 Acceso Pilotos CUA")

    if not st.session_state.authenticated:
        tab_in, tab_reg = st.sidebar.tabs(["Ingresar", "Crear Cuenta"])

        with tab_in:
            email_in = st.text_input("Email", key="login_email")
            pass_in = st.text_input(
                "Contraseña", type="password", key="login_pass"
            )
            if st.button("Iniciar Sesión", use_container_width=True):
                res = firebase_login(email_in.strip(), pass_in)
                if "localId" in res:
                    uid = res["localId"]
                    doc_user = db.collection("usuarios").document(uid).get()
                    nombre = (
                        doc_user.to_dict().get("nombre")
                        if doc_user.exists
                        else email_in.split("@")[0]
                    )
                    st.session_state.authenticated = True
                    st.session_state.uid = uid
                    st.session_state.user_email = email_in.strip()
                    st.session_state.user_nombre = nombre
                    st.cache_data.clear()
                    st.rerun()
                else:
                    msg = res.get("error", {}).get("message", "Error de acceso")
                    st.error(f"No se pudo ingresar: {msg}")

        with tab_reg:
            nombre_reg = st.text_input("Nombre y Apellido", key="reg_nombre")
            email_reg = st.text_input("Email", key="reg_email")
            pass_reg = st.text_input(
                "Contraseña (mín. 6 caracteres)",
                type="password",
                key="reg_pass",
            )
            if st.button("Registrarme", use_container_width=True):
                if not nombre_reg.strip() or len(pass_reg) < 6:
                    st.warning("Completá tu nombre y una clave de 6+ caracteres.")
                else:
                    res = firebase_signup(
                        email_reg.strip(), pass_reg, nombre_reg.strip()
                    )
                    if "localId" in res:
                        st.session_state.authenticated = True
                        st.session_state.uid = res["localId"]
                        st.session_state.user_email = email_reg.strip()
                        st.session_state.user_nombre = nombre_reg.strip()
                        st.cache_data.clear()
                        st.rerun()
                    else:
                        msg = res.get("error", {}).get("message", "Error")
                        st.error(f"Error al registrar: {msg}")
    else:
        st.sidebar.success(f"🟢 Piloto: {st.session_state.user_nombre}")
        st.sidebar.caption(st.session_state.user_email)
        if st.sidebar.button("Cerrar Sesión", use_container_width=True):
            st.session_state.authenticated = False
            st.session_state.uid = None
            st.session_state.user_email = None
            st.session_state.user_nombre = None
            st.cache_data.clear()
            st.rerun()


# -----------------------------------------------------------------------------
# 3. FUNCIONES DE LECTURA Y ESCRITURA EN FIRESTORE (AISLADAS POR UID)
# -----------------------------------------------------------------------------
def detectar_filas_simulador(df):
    """Devuelve una Serie booleana indicando qué registros son de Simulador."""
    if df.empty:
        return pd.Series(dtype=bool)
    por_modelo = (
        df["Modelo"].astype(str).str.strip().str.lower() == "simulador"
        if "Modelo" in df.columns
        else False
    )
    por_matricula = (
        df["Aeronave"].astype(str).str.strip().str.upper() == "LV-RPN"
        if "Aeronave" in df.columns
        else False
    )
    return por_modelo | por_matricula


@st.cache_data(ttl=300, show_spinner="Cargando bitácora desde Firebase...")
def cargar_datos_bitacora(uid):
    if not uid:
        return pd.DataFrame()
    try:
        docs = (
            db.collection("usuarios")
            .document(uid)
            .collection("bitacora")
            .stream()
        )
        registros = [d.to_dict() for d in docs]
        if not registros:
            return pd.DataFrame()

        df = pd.DataFrame(registros)
        if "Etapa" not in df.columns:
            df["Etapa"] = "Etapa A"
        else:
            df["Etapa"] = df["Etapa"].fillna("Etapa A").replace("", "Etapa A")

        if "LogNro" in df.columns:
            df["LogNro"] = pd.to_numeric(df["LogNro"], errors="coerce")
            df = df.sort_values("LogNro").reset_index(drop=True)

        cols_orden = [
            "LogNro",
            "Fecha",
            "Etapa",
            "Instructor",
            "Aeronave",
            "Modelo",
            "Hora_Salida",
            "Hora_Llegada",
            "Aterrizajes",
            "Horas_DC",
            "Horas_VS",
            "Horas_Totales",
            "Costo_ARS",
            "Costo_USD",
            "Leccion",
            "Anecdotario",
            "Meteorologia",
        ]
        cols_presentes = [c for c in cols_orden if c in df.columns]
        otras_cols = [c for c in df.columns if c not in cols_presentes]
        return df[cols_presentes + otras_cols]
    except Exception as e:
        st.error(f"Error al leer bitácora en Firebase: {e}")
        return pd.DataFrame()


@st.cache_data(ttl=600, show_spinner="Cargando banco de preguntas...")
def cargar_banco_preguntas_completo():
    try:
        docs = db.collection("preguntas_trivia").stream()
        banco_total = []
        for d in docs:
            fila = d.to_dict()
            if fila.get("Pregunta"):
                banco_total.append({
                    "categoria": str(fila.get("Categoria", "General")),
                    "pregunta": str(fila.get("Pregunta", "")),
                    "opciones_orig": [
                        str(fila.get("Opcion_A", "")),
                        str(fila.get("Opcion_B", "")),
                        str(fila.get("Opcion_C", "")),
                        str(fila.get("Opcion_D", "")),
                    ],
                    "correcta_orig": int(fila.get("Indice_Correcta", 0)),
                    "explicacion": str(fila.get("Explicacion", "")),
                })
        return banco_total
    except Exception as e:
        st.warning(f"No se pudieron cargar preguntas desde Firebase: {e}")
        return []


def guardar_vuelo_bitacora(uid, datos_vuelo):
    try:
        ref_bitacora = (
            db.collection("usuarios").document(uid).collection("bitacora")
        )
        docs = list(ref_bitacora.stream())
        max_log = 0
        for d in docs:
            val = d.to_dict().get("LogNro", 0)
            try:
                max_log = max(max_log, int(float(val)))
            except (ValueError, TypeError):
                pass

        proximo_id = max_log + 1
        datos_vuelo["LogNro"] = proximo_id
        ref_bitacora.add(datos_vuelo)

        etiqueta = (
            "Sesión de Simulador"
            if datos_vuelo["Modelo"] == "Simulador"
            else "Vuelo"
        )
        st.success(
            f"✅ ¡{etiqueta} N° {proximo_id} ({datos_vuelo['Etapa']}) guardado"
            " en tu bitácora!"
        )
        return True
    except Exception as e:
        st.error(f"No se pudo guardar el registro: {e}")
        return False


def preparar_tanda_preguntas(banco_total, cantidad_tanda=15):
    if not banco_total:
        return []

    cant = min(cantidad_tanda, len(banco_total))
    seleccionadas = random.sample(banco_total, cant)

    tanda_preparada = []
    for q in seleccionadas:
        opciones_orig = q["opciones_orig"]
        texto_correcta = opciones_orig[q["correcta_orig"]]

        opciones_mezcladas = opciones_orig.copy()
        random.shuffle(opciones_mezcladas)
        nuevo_idx = opciones_mezcladas.index(texto_correcta)

        tanda_preparada.append({
            "categoria": q["categoria"],
            "pregunta": q["pregunta"],
            "opciones": opciones_mezcladas,
            "correcta": nuevo_idx,
            "explicacion": q["explicacion"],
        })

    return tanda_preparada


def guardar_resultado_trivia(
    uid, puntaje_obtenido, puntaje_maximo, tema="Tanda Pre-vuelo C150"
):
    try:
        porcentaje = (
            round((puntaje_obtenido / puntaje_maximo) * 100, 1)
            if puntaje_maximo > 0
            else 0
        )
        if porcentaje >= 90:
            estado = "Excelente (Puesto de Pilotaje listo)"
        elif porcentaje >= 70:
            estado = "Aprobado (Listo para briefing)"
        else:
            estado = "Repasar Manual con Instructor"

        nuevo_registro = {
            "Fecha_Hora": datetime.datetime.now().strftime("%Y-%m-%d %H:%M"),
            "Puntaje_Obtenido": puntaje_obtenido,
            "Puntaje_Maximo": puntaje_maximo,
            "Porcentaje_Acierto": f"{porcentaje}%",
            "Estado": estado,
            "Tema": tema,
        }

        db.collection("usuarios").document(uid).collection(
            "historial_trivias"
        ).add(nuevo_registro)
        st.success("✅ ¡Puntaje guardado en tu historial personal!")
    except Exception as e:
        st.error(f"No se pudo guardar el puntaje: {e}")


def guardar_autoevaluacion_completa(uid, datos_dict):
    try:
        datos_dict["Fecha_Hora"] = datetime.datetime.now().strftime(
            "%Y-%m-%d %H:%M"
        )
        db.collection("usuarios").document(uid).collection(
            "autoevaluacion_maniobras"
        ).add(datos_dict)
        st.success("✅ ¡Matriz de Maniobras PPA guardada en tu cuenta!")
    except Exception as e:
        st.error(f"No se pudo guardar la autoevaluación: {e}")


# Flota oficial del CUA + Simulador LV-RPN
FLOTA_CUA = {
    "LV-LGF (Cessna 150)": {"modelo": "Cessna 150", "mat": "LV-LGF"},
    "LV-JPK (Cessna 150)": {"modelo": "Cessna 150", "mat": "LV-JPK"},
    "LV-CQU (Cessna 150)": {"modelo": "Cessna 150", "mat": "LV-CQU"},
    "LV-JIF (Cessna 150)": {"modelo": "Cessna 150", "mat": "LV-JIF"},
    "LV-CHE (Cessna 150)": {"modelo": "Cessna 150", "mat": "LV-CHE"},
    "LV-OEE (Cessna 152)": {"modelo": "Cessna 152", "mat": "LV-OEE"},
    "LV-IKE (Cessna 172)": {"modelo": "Cessna 172", "mat": "LV-IKE"},
    "LV-S042 (Tecnam)": {"modelo": "Tecnam P92", "mat": "LV-S042"},
    "LV-RPN (Simulador)": {"modelo": "Simulador", "mat": "LV-RPN"},
    "Otro / Avión Visitante": {"modelo": "Otro", "mat": "LV-"},
}

LISTA_MANIOBRAS = [
    ("Ascensos", "Velocidad de máx. ángulo (VX), máx. régimen (VY) y ascenso normal.", "Ascensos"),
    ("Vuelo recto y nivelado", "Mantención de altitud, rumbo y actitud.", "Vuelo_Recto_Nivelado"),
    ("Virajes", "Suaves (15°), medios (30°), escarpados (45°+) y virajes en ascenso.", "Virajes_Suaves_Medios_Escarpados_Ascenso"),
    ("Planeos normales", "Velocidad de mejor planeo (70 MPH) y compensación.", "Planeos_Normales"),
    ("Virajes en planeo", "Mantenimiento de velocidad y actitud sin motor.", "Virajes_en_Planeo"),
    ("Deslizamiento", "Deslizamiento con alerón y timón opuesto.", "Deslizamiento"),
    ("Coordinación sobre el eje", "Uso correcto de guiñada adversa y bola centrada.", "Coordinacion_Eje"),
    ("Cambio de velocidades & vuelo lento", "Línea de vuelo y vuelo lento al límite de pérdida.", "Cambio_Velocidades_Vuelo_Lento"),
    ("Pérdida y aproximación a la pérdida", "Recuperación con y sin motor / con y sin flaps.", "Perdida_Aproximacion"),
    ("Maniobras con referencias terrestres", "División de atención fuera de cabina.", "Maniobras_Referencias_Terrestres"),
    ("Giros alrededor de un punto", "Corrección de deriva por viento.", "Giros_Alrededor_Punto"),
    ("Virajes en 'S' a través de un camino", "Igualdad de arcos sobre eje lineal.", "Virajes_S_Camino"),
    ("Ocho alrededor de pilones", "Maniobra de precisión y altitud.", "Ocho_Pilones"),
    ("Aproximaciones", "Circuitos de aproximación de 90°, 180° y 360°.", "Aproximaciones_90_180_360"),
    ("Aterrizajes", "Toma normal y viento cruzado (alineación y ala baja).", "Aterrizajes_Viento_Cruzado"),
    ("Simulación de emergencia", "Falla de motor en vuelo, campo apto y memoria.", "Simulacion_Emergencia"),
]

OPCIONES_CALIFICACION = ["N/A"] + [str(n) for n in range(1, 11)]

# -----------------------------------------------------------------------------
# 4. NAVEGACIÓN Y MENÚ LATERAL (SIDEBAR)
# -----------------------------------------------------------------------------
st.sidebar.markdown(
    "<h1 style='text-align: center; margin-bottom: -10px;'>✈️</h1>",
    unsafe_allow_html=True,
)
st.sidebar.title("Navegación Piloteare")

if st.sidebar.button("🔄 Refrescar Datos"):
    st.cache_data.clear()
    st.rerun()

opcion_menu = st.sidebar.radio(
    "Seleccioná una sección:",
    ["📝 Registrar Vuelo", "📊 Ver Bitácora", "🎮 Trivia & Progreso"],
)

login_sidebar()

df_existente = (
    cargar_datos_bitacora(st.session_state.uid)
    if st.session_state.authenticated
    else pd.DataFrame()
)
BANCO_COMPLETO = cargar_banco_preguntas_completo()

# -----------------------------------------------------------------------------
# SECCIÓN 1: REGISTRAR NUEVO VUELO O SIMULADOR
# -----------------------------------------------------------------------------
if opcion_menu == "📝 Registrar Vuelo":
    st.header("📝 Registrar Nuevo Vuelo / Simulador (Formato Libro Azul CUA)")

    st.subheader("💵 Cotización & Calculadora de Hora")
    col_cot1, col_cot2, col_cot3 = st.columns(3)

    with col_cot1:
        tipo_cambio_usd = st.number_input(
            "Cotización Dólar (ARS/USD)", min_value=1.0, value=1530.0, step=10.0
        )
    with col_cot2:
        costo_hora_ars = st.number_input(
            "Valor Hora Avión / Simulador (ARS)",
            min_value=0,
            value=235000,
            step=1000,
            help="Ajustá este valor si el turno es de simulador (LV-RPN).",
        )
    with col_cot3:
        costo_hora_usd = round(costo_hora_ars / tipo_cambio_usd, 2)
        st.metric(
            label="Valor Hora en USD",
            value=f"USD {costo_hora_usd}",
            delta=f"T.C.: ${tipo_cambio_usd}",
        )

    st.markdown("---")

    if not st.session_state.authenticated:
        st.warning(
            "🔒 Iniciá sesión o creá tu cuenta en la barra lateral para"
            " registrar vuelos o sesiones de simulador."
        )
    else:
        with st.form("vuelo_oficial_form", clear_on_submit=True):
            col1, col2, col3 = st.columns(3)

            with col1:
                fecha_vuelo = st.date_input("Fecha", datetime.date.today())
                etapa_vuelo = st.selectbox(
                    "Etapa del Libro Azul", ["Etapa B", "Etapa A"], index=0
                )
                instructor = st.text_input(
                    "Instructor a Cargo", value="Juan Cruz Arrascaeta"
                )
                avion_sel = st.selectbox(
                    "Aeronave / Simulador CUA",
                    list(FLOTA_CUA.keys()),
                    index=3,
                    help="Seleccioná LV-RPN (Simulador) para entrenamientos en tierra.",
                )

            with col2:
                hora_salida = st.time_input("Hora Salida / Inicio", datetime.time(12, 0))
                hora_llegada = st.time_input("Hora Llegada / Fin", datetime.time(12, 48))
                aterrizajes = st.number_input(
                    "Aterrizajes Realizados (0 si es Simulador)",
                    min_value=0,
                    value=1,
                )

            with col3:
                horas_dc = st.number_input(
                    "Horas Doble Comando (DC)",
                    min_value=0.0,
                    max_value=5.0,
                    value=0.8,
                    step=0.1,
                )
                horas_vs = st.number_input(
                    "Horas Solo (VS)", min_value=0.0, max_value=5.0, value=0.0, step=0.1
                )

                horas_totales_vuelo = round(horas_dc + horas_vs, 2)
                costo_vuelo_ars = int(horas_totales_vuelo * costo_hora_ars)
                costo_vuelo_usd = round(horas_totales_vuelo * costo_hora_usd, 2)

                st.text_input(
                    "Costo Total Calculado",
                    value=f"${costo_vuelo_ars:,} ARS / USD {costo_vuelo_usd}",
                    disabled=True,
                )

            st.markdown("---")
            leccion = st.text_area(
                "Detalle de la Lección / Maniobras Realizadas", value=""
            )
            anecdotario = st.text_area(
                "Anecdotario / Sensaciones Personales", value=""
            )
            meteorologia = st.text_input(
                "Meteorología / Pista en Uso / Condiciones",
                value="Viento 8 nudos del Este. Pista 35",
            )

            if st.form_submit_button("💾 Guardar en Bitácora Digital"):
                info_aeronave = FLOTA_CUA[avion_sel]
                nuevo_vuelo_data = {
                    "Fecha": fecha_vuelo.strftime("%Y-%m-%d"),
                    "Etapa": etapa_vuelo,
                    "Instructor": instructor,
                    "Aeronave": info_aeronave["mat"],
                    "Modelo": info_aeronave["modelo"],
                    "Hora_Salida": hora_salida.strftime("%H:%M"),
                    "Hora_Llegada": hora_llegada.strftime("%H:%M"),
                    "Aterrizajes": aterrizajes,
                    "Horas_DC": horas_dc,
                    "Horas_VS": horas_vs,
                    "Horas_Totales": horas_totales_vuelo,
                    "Costo_ARS": costo_vuelo_ars,
                    "Costo_USD": costo_vuelo_usd,
                    "Leccion": leccion,
                    "Anecdotario": anecdotario,
                    "Meteorologia": meteorologia,
                }
                if guardar_vuelo_bitacora(st.session_state.uid, nuevo_vuelo_data):
                    st.cache_data.clear()

# -----------------------------------------------------------------------------
# SECCIÓN 2: VER BITÁCORA HISTÓRICA (FILTRADA POR ETAPA Y TIPO)
# -----------------------------------------------------------------------------
elif opcion_menu == "📊 Ver Bitácora":
    st.header("📊 Libro de Vuelo Digital (Historial Personal)")

    if not st.session_state.authenticated:
        st.info("🔒 Iniciá sesión en la barra lateral para ver tu bitácora.")
    elif not df_existente.empty:
        col_f1, col_f2 = st.columns([2, 2])
        with col_f1:
            filtro_etapa = st.multiselect(
                "Filtrar por Etapa:",
                options=["Etapa A", "Etapa B"],
                default=["Etapa A", "Etapa B"],
            )
        with col_f2:
            filtro_tipo = st.multiselect(
                "Filtrar por Tipo:",
                options=["Avión", "Simulador"],
                default=["Avión", "Simulador"],
            )

        es_sim_df = detectar_filas_simulador(df_existente)
        tipo_serie = es_sim_df.map({True: "Simulador", False: "Avión"})

        df_mostrar = df_existente[
            df_existente["Etapa"].isin(filtro_etapa)
            & tipo_serie.isin(filtro_tipo)
        ].reset_index(drop=True)

        st.info(
            "💡 **Tip:** Hacé clic en la casilla o en cualquier fila de la tabla"
            " para ver arriba la tarjeta completa con el detalle del registro."
        )

        contenedor_detalle = st.empty()

        evento_seleccion = st.dataframe(
            df_mostrar,
            use_container_width=True,
            on_select="rerun",
            selection_mode="single-row",
            column_config={
                "Leccion": st.column_config.TextColumn(
                    "Lección / Detalle", width="large"
                ),
                "Anecdotario": st.column_config.TextColumn(
                    "Anecdotario", width="medium"
                ),
            },
        )

        filas_seleccionadas = evento_seleccion.get("selection", {}).get("rows", [])

        if filas_seleccionadas:
            idx_fila = filas_seleccionadas[0]
            vuelo = df_mostrar.iloc[idx_fila]
            es_sim_fila = (
                str(vuelo.get("Modelo", "")).strip().lower() == "simulador"
                or str(vuelo.get("Aeronave", "")).strip().upper() == "LV-RPN"
            )
            icono_cab = "🕹️" if es_sim_fila else "🔍"
            titulo_tipo = "Sesión Simulador" if es_sim_fila else "Vuelo"

            with contenedor_detalle.container(border=True):
                st.subheader(
                    f"{icono_cab} Detalle de {titulo_tipo} N°"
                    f" {vuelo.get('LogNro', idx_fila + 1)} —"
                    f" {vuelo.get('Fecha', 'S/D')} ({vuelo.get('Etapa', 'Etapa A')})"
                )

                c1, c2, c3, c4 = st.columns(4)
                modelo_txt = vuelo.get("Modelo", "")
                aeronave_txt = f"{vuelo.get('Aeronave', 'N/A')}" + (
                    f" ({modelo_txt})" if pd.notna(modelo_txt) and modelo_txt else ""
                )
                c1.markdown(f"**✈️ Equipo:** {aeronave_txt}")
                c2.markdown(f"**👨‍✈️ Instructor:** {vuelo.get('Instructor', 'N/A')}")
                c3.markdown(
                    f"**⏱️ Horario:** {vuelo.get('Hora_Salida', '--')} a"
                    f" {vuelo.get('Hora_Llegada', '--')}"
                )
                c4.markdown(f"**🛬 Aterrizajes:** {vuelo.get('Aterrizajes', 'N/A')}")

                c5, c6, c7, c8 = st.columns(4)
                c5.markdown(f"**⏱️ Horas DC:** {vuelo.get('Horas_DC', 0)} hs")
                c6.markdown(f"**⏱️ Horas VS:** {vuelo.get('Horas_VS', 0)} hs")
                c7.markdown(f"**⏱️ Total Sesión:** {vuelo.get('Horas_Totales', 0)} hs")
                c8.markdown(f"**🌤️ Condiciones:** {vuelo.get('Meteorologia', 'N/A')}")

                st.markdown("---")
                c9, c10 = st.columns(2)
                c9.markdown(
                    f"**💰 Costo ARS:**"
                    f" ${pd.to_numeric(vuelo.get('Costo_ARS'), errors='coerce') or 0:,.0f}"
                )
                c10.markdown(
                    f"**💵 Costo USD:** USD"
                    f" {pd.to_numeric(vuelo.get('Costo_USD'), errors='coerce') or 0:,.2f}"
                )

                st.markdown("---")
                st.markdown("### 📝 Lección / Maniobras Realizadas")
                st.write(vuelo.get("Leccion", "Sin detalle registrado."))
                st.markdown("### 📖 Anecdotario & Sensaciones")
                st.write(vuelo.get("Anecdotario", "Sin anécdotas registradas."))
    else:
        st.info("Aún no tenés vuelos registrados en tu bitácora.")

# -----------------------------------------------------------------------------
# SECCIÓN 3: TRIVIA, PROGRESO Y MODO AMIGOS
# -----------------------------------------------------------------------------
elif opcion_menu == "🎮 Trivia & Progreso":
    tab1, tab2, tab3 = st.tabs([
        "📈 Mi Progreso de Horas PPA",
        "🧠 Bitácora de Entrenamiento (Oficial)",
        "👥 Trivia Desafío & Amigos (Casual)",
    ])

    # --- TAB 1: PROGRESO DE HORAS (AVIÓN VS SIMULADOR) & MATRIZ ---
    with tab1:
        st.header("📊 Avance hacia la Licencia PPA (Mínimo ANAC: 40 hs reales)")

        if not st.session_state.authenticated:
            st.info("🔒 Iniciá sesión para ver tus estadísticas de horas PPA.")
        else:
            HORAS_OBJETIVO = 40.0
            if not df_existente.empty and "Horas_Totales" in df_existente.columns:
                es_sim = detectar_filas_simulador(df_existente)
                df_avion = df_existente[~es_sim]
                df_sim = df_existente[es_sim]

                # Horas válidas para las 40 hs ANAC (solo avión real)
                horas_dc = pd.to_numeric(df_avion.get("Horas_DC"), errors="coerce").dropna().sum()
                horas_vs = pd.to_numeric(df_avion.get("Horas_VS"), errors="coerce").dropna().sum()
                horas_totales = pd.to_numeric(df_avion.get("Horas_Totales"), errors="coerce").dropna().sum()
                hs_etapa_a = pd.to_numeric(df_avion[df_avion["Etapa"] == "Etapa A"]["Horas_Totales"], errors="coerce").dropna().sum()
                hs_etapa_b = pd.to_numeric(df_avion[df_avion["Etapa"] == "Etapa B"]["Horas_Totales"], errors="coerce").dropna().sum()

                # Horas de simulador LV-RPN (separadas)
                horas_simulador = pd.to_numeric(df_sim.get("Horas_Totales"), errors="coerce").dropna().sum()
                sesiones_simulador = len(df_sim)

                # Inversión económica total (Avión + Simulador)
                costo_total_ars = pd.to_numeric(df_existente.get("Costo_ARS"), errors="coerce").dropna().sum()
                costo_total_usd = pd.to_numeric(df_existente.get("Costo_USD"), errors="coerce").dropna().sum()
            else:
                horas_dc = horas_vs = horas_totales = hs_etapa_a = hs_etapa_b = 0.0
                horas_simulador = 0.0
                sesiones_simulador = 0
                costo_total_ars = costo_total_usd = 0.0

            porcentaje = min(1.0, horas_totales / HORAS_OBJETIVO)

            r1c1, r1c2, r1c3, r1c4 = st.columns(4)
            r1c1.metric(
                "Horas Reales PPA (Avión)",
                f"{horas_totales:.1f} hs",
                delta=f"-{max(0.0, HORAS_OBJETIVO - horas_totales):.1f} hs para 40 hs",
            )
            r1c2.metric("Horas Etapa A (Avión)", f"{hs_etapa_a:.1f} hs")
            r1c3.metric("Horas Etapa B (Avión)", f"{hs_etapa_b:.1f} hs")
            r1c4.metric(
                "🕹️ Simulador (LV-RPN)",
                f"{horas_simulador:.1f} hs",
                delta=f"{sesiones_simulador} sesiones",
                delta_color="off",
            )

            r2c1, r2c2, r2c3, r2c4 = st.columns(4)
            r2c1.metric("Doble Comando (DC Avión)", f"{horas_dc:.1f} hs")
            r2c2.metric("Solo (VS Avión)", f"{horas_vs:.1f} hs")
            r2c3.metric("Gasto Total ARS", f"${costo_total_ars:,.0f}")
            r2c4.metric("Gasto Total USD", f"USD {costo_total_usd:,.2f}")

            st.subheader("Barra del Curso (Horas Reales de Vuelo)")
            st.progress(porcentaje)
            st.caption(
                f"🚀 Completaste el **{porcentaje * 100:.1f}%** de las 40 horas"
                " reglamentarias en aeronave (sin contar simulador)."
            )

            st.markdown("---")
            st.subheader("🎯 Matriz de Autoevaluación de Maniobras PPA (16 Maniobras)")
            df_matriz_init = pd.DataFrame({
                "Maniobra PPA": [m[0] for m in LISTA_MANIOBRAS],
                "Detalle de Maniobra": [m[1] for m in LISTA_MANIOBRAS],
                "Calificación": ["N/A"] * len(LISTA_MANIOBRAS),
            })

            matriz_editada = st.data_editor(
                df_matriz_init,
                column_config={
                    "Maniobra PPA": st.column_config.TextColumn(disabled=True),
                    "Detalle de Maniobra": st.column_config.TextColumn(disabled=True),
                    "Calificación": st.column_config.SelectboxColumn(
                        "Calificación", options=OPCIONES_CALIFICACION, required=True
                    ),
                },
                use_container_width=True,
                hide_index=True,
                key="editor_matriz_maniobras_v2",
            )

            if st.button("💾 Guardar Matriz de Maniobras"):
                dict_a_guardar = {
                    m[2]: matriz_editada.iloc[idx]["Calificación"]
                    for idx, m in enumerate(LISTA_MANIOBRAS)
                }
                guardar_autoevaluacion_completa(st.session_state.uid, dict_a_guardar)

            st.markdown("---")
            st.subheader("📈 Tu Historial de Maniobras")
            docs_m = (
                db.collection("usuarios")
                .document(st.session_state.uid)
                .collection("autoevaluacion_maniobras")
                .stream()
            )
            lista_m = [d.to_dict() for d in docs_m]
            if lista_m:
                st.dataframe(pd.DataFrame(lista_m), use_container_width=True)
            else:
                st.caption("Aún no registraste ninguna autoevaluación de maniobras.")

    # --- TAB 2: TRIVIA OFICIAL ---
    with tab2:
        st.header("🧠 Examen Teórico Personal")
        if not BANCO_COMPLETO:
            st.warning("No se cargaron preguntas desde Firebase.")
        else:
            col_cfg1, col_cfg2 = st.columns([2, 2])
            with col_cfg1:
                tanda_sel = st.selectbox("Seleccioná la cantidad de preguntas:", [15, 10, 20], index=0)
            with col_cfg2:
                if st.button("🎲 Generar Tanda Oficial"):
                    st.session_state.tanda_actual = preparar_tanda_preguntas(BANCO_COMPLETO, tanda_sel)
                    st.session_state.score = 0
                    st.session_state.respondidas = set()
                    st.rerun()

            if "tanda_actual" not in st.session_state or not st.session_state.tanda_actual:
                st.session_state.tanda_actual = preparar_tanda_preguntas(BANCO_COMPLETO, tanda_sel)
                st.session_state.score = 0
                st.session_state.respondidas = set()

            preguntas_activas = st.session_state.tanda_actual
            cant_respondidas = len(st.session_state.respondidas)
            cant_totales = len(preguntas_activas)
            progreso_quiz = cant_respondidas / cant_totales if cant_totales > 0 else 0

            st.markdown("---")
            col_s1, col_s2 = st.columns([3, 1])
            with col_s1:
                st.markdown(f"**Progreso:** {cant_respondidas} de {cant_totales} preguntas ({progreso_quiz*100:.1f}%)")
                st.progress(progreso_quiz)
            with col_s2:
                st.subheader(f"🏆 Score: {st.session_state.score} pts")
            st.markdown("---")

            for idx, q in enumerate(preguntas_activas):
                esta_respondida = idx in st.session_state.respondidas
                marca_estado = "✅ **[RESPONDIDA]**" if esta_respondida else "⏳ [PENDIENTE]"
                st.markdown(f"##### ❓ Pregunta {idx + 1} [{q['categoria']}] {marca_estado}: {q['pregunta']}")
                opcion_sel = st.radio("Seleccioná tu respuesta:", q["opciones"], key=f"q_tanda_{idx}", disabled=esta_respondida)

                if not esta_respondida:
                    if st.button("Confirmar Respuesta", key=f"btn_tanda_{idx}"):
                        idx_sel = q["opciones"].index(opcion_sel)
                        st.session_state.respondidas.add(idx)
                        if idx_sel == q["correcta"]:
                            st.session_state.score += 10
                        st.rerun()
                else:
                    st.info(f"Opción correcta: **{q['opciones'][q['correcta']]}** — *{q['explicacion']}*")
                st.markdown("---")

            if cant_respondidas == cant_totales and cant_totales > 0:
                st.balloons()
                max_score = cant_totales * 10
                st.info(f"🎉 **¡Tanda completada!** Lograste **{st.session_state.score} de {max_score} puntos**.")
                col_g1, col_g2 = st.columns(2)
                with col_g1:
                    if not st.session_state.authenticated:
                        st.warning("🔒 Iniciá sesión para guardar tu puntaje.")
                    elif st.button("💾 Guardar mi Puntaje"):
                        guardar_resultado_trivia(st.session_state.uid, st.session_state.score, max_score, f"Tanda Aleatoria ({cant_totales} preg)")
                with col_g2:
                    if st.button("🔄 Nueva Tanda Aleatoria"):
                        st.session_state.tanda_actual = preparar_tanda_preguntas(BANCO_COMPLETO, tanda_sel)
                        st.session_state.score = 0
                        st.session_state.respondidas = set()
                        st.rerun()

            if st.session_state.authenticated:
                st.markdown("---")
                st.subheader("📈 Tu Historial de Evaluaciones")
                docs_h = db.collection("usuarios").document(st.session_state.uid).collection("historial_trivias").stream()
                lista_h = [d.to_dict() for d in docs_h]
                if lista_h:
                    st.dataframe(pd.DataFrame(lista_h), use_container_width=True)

    # --- TAB 3: TRIVIA DESAFÍO & AMIGOS (LIBRE SIN LOGIN) ---
    with tab3:
        st.header("👥 Trivia Express para Compartir & Desafío Diario")
        if not BANCO_COMPLETO:
            st.warning("No se pudo cargar el banco de preguntas.")
        else:
            st.subheader("🔥 Pregunta Desafío del Día")
            dia_del_ano = datetime.date.today().timetuple().tm_yday
            q_dia = BANCO_COMPLETO[dia_del_ano % len(BANCO_COMPLETO)]
            st.markdown(f"##### 🎯 **[Tema: {q_dia['categoria']}]** {q_dia['pregunta']}")

            if "desafio_respondido" not in st.session_state:
                st.session_state.desafio_respondido = False

            opc_dia_sel = st.radio("Elige una opción:", q_dia["opciones_orig"], key="radio_desafio_dia", disabled=st.session_state.desafio_respondido)
            if not st.session_state.desafio_respondido:
                if st.button("💥 Validar Desafío del Día"):
                    st.session_state.desafio_respondido = True
                    if q_dia["opciones_orig"].index(opc_dia_sel) == q_dia["correcta_orig"]:
                        st.balloons()
                        st.success(f"🎉 **¡CORRECTO!** *{q_dia['explicacion']}*")
                    else:
                        st.error(f"❌ **Incorrecto.** Era: **{q_dia['opciones_orig'][q_dia['correcta_orig']]}** — *{q_dia['explicacion']}*")
            else:
                st.caption("Ya respondiste el desafío de hoy.")

            st.markdown("---")
            st.subheader("🎮 Trivia Rápida para Amigos")
            col_amg1, col_amg2 = st.columns([2, 2])
            with col_amg1:
                cant_amigos_sel = st.selectbox("Cantidad de preguntas:", [5, 10, 15, 20, len(BANCO_COMPLETO)], index=1, key="sel_cant_amigos")
            with col_amg2:
                if st.button("🎲 Iniciar Nueva Trivia para Amigos"):
                    st.session_state.tanda_amigos = preparar_tanda_preguntas(BANCO_COMPLETO, cant_amigos_sel)
                    st.session_state.score_amigos = 0
                    st.session_state.resp_amigos = set()
                    st.rerun()

            if "tanda_amigos" not in st.session_state or not st.session_state.tanda_amigos:
                st.session_state.tanda_amigos = preparar_tanda_preguntas(BANCO_COMPLETO, cant_amigos_sel)
                st.session_state.score_amigos = 0
                st.session_state.resp_amigos = set()

            tanda_amg = st.session_state.tanda_amigos
            st.caption(f"Contestadas: **{len(st.session_state.resp_amigos)} / {len(tanda_amg)}** | Score: **{st.session_state.score_amigos} pts**")
            st.markdown("---")

            for idx_a, qa in enumerate(tanda_amg):
                ya_resp = idx_a in st.session_state.resp_amigos
                st.markdown(f"##### ❓ Pregunta {idx_a + 1} [{qa['categoria']}]: {qa['pregunta']}")
                opc_amg_sel = st.radio("Seleccioná:", qa["opciones"], key=f"radio_amg_{idx_a}", disabled=ya_resp)
                if not ya_resp:
                    if st.button("Comprobar Respuesta", key=f"btn_amg_{idx_a}"):
                        st.session_state.resp_amigos.add(idx_a)
                        if qa["opciones"].index(opc_amg_sel) == qa["correcta"]:
                            st.session_state.score_amigos += 10
                        st.rerun()
                else:
                    st.info(f"Correcta: **{qa['opciones'][qa['correcta']]}** — *{qa['explicacion']}*")
                st.markdown("---")
