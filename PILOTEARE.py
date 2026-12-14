#!/usr/bin/env python3
import datetime
from decimal import Decimal, ROUND_HALF_UP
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

# Compatibilidad con @st.fragment (Streamlit >= 1.37) o experimental_fragment
_fragment = getattr(st, "fragment", None) or getattr(
    st, "experimental_fragment", lambda fn: fn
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
    """Inicializa y devuelve el cliente de Cloud Firestore."""
    if not firebase_admin._apps:
        cred_dict = dict(st.secrets["firebase"])
        cred = credentials.Certificate(cred_dict)
        firebase_admin.initialize_app(cred)
    return firestore.client()


db = init_firestore()
FIREBASE_API_KEY = st.secrets["FIREBASE_WEB_API_KEY"]


def firebase_login(email, password):
    """Autentica un usuario mediante la API REST de Firebase Identity Toolkit."""
    url = f"https://identitytoolkit.googleapis.com/v1/accounts:signInWithPassword?key={FIREBASE_API_KEY}"
    resp = requests.post(
        url,
        json={"email": email, "password": password, "returnSecureToken": True},
        timeout=10,
    )
    return resp.json()


def firebase_signup(email, password, nombre_piloto):
    """Registra un usuario nuevo en Firebase Auth y crea su perfil en Firestore."""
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
    """Renderiza el módulo de acceso e identidad de piloto en la barra lateral."""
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
# 3. FUNCIONES DE UTILIDAD, LECTURA Y ESCRITURA EN FIRESTORE (AISLADAS POR UID)
# -----------------------------------------------------------------------------
def redondear_1_decimal(valor):
    """Redondea un número a 1 decimal usando redondeo estándar (half-up)."""
    return float(
        Decimal(str(valor)).quantize(Decimal("0.1"), rounding=ROUND_HALF_UP)
    )


def calcular_horas_entre(hora_salida, hora_llegada):
    """Calcula la duración en horas decimales redondeada a 1 decimal (soporta cruce de medianoche)."""
    salida_min = hora_salida.hour * 60 + hora_salida.minute
    llegada_min = hora_llegada.hour * 60 + hora_llegada.minute
    diff_min = llegada_min - salida_min
    if diff_min < 0:
        diff_min += 24 * 60
    horas_dec = Decimal(diff_min) / Decimal(60)
    return float(horas_dec.quantize(Decimal("0.1"), rounding=ROUND_HALF_UP))


def parsear_fecha_segura(valor, default=None):
    """Convierte un string YYYY-MM-DD a datetime.date de forma segura."""
    if default is None:
        default = datetime.date.today()
    if isinstance(valor, datetime.date) and not isinstance(valor, datetime.datetime):
        return valor
    try:
        return datetime.datetime.strptime(str(valor)[:10], "%Y-%m-%d").date()
    except (ValueError, TypeError):
        return default


def parsear_hora_segura(valor, default):
    """Convierte un string HH:MM a datetime.time de forma segura."""
    if isinstance(valor, datetime.time):
        return valor
    try:
        return datetime.datetime.strptime(str(valor)[:5], "%H:%M").time()
    except (ValueError, TypeError):
        return default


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
    """Carga los registros de bitácora del usuario incluyendo el ID de documento Firestore."""
    if not uid:
        return pd.DataFrame()
    try:
        docs = (
            db.collection("usuarios")
            .document(uid)
            .collection("bitacora")
            .stream()
        )
        registros = []
        for d in docs:
            item = d.to_dict()
            item["_doc_id"] = d.id
            registros.append(item)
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
        otras_cols = [
            c for c in df.columns if c not in cols_presentes and c != "_doc_id"
        ]
        cols_finales = cols_presentes + otras_cols
        if "_doc_id" in df.columns:
            cols_finales.append("_doc_id")
        return df[cols_finales]
    except Exception as e:
        st.error(f"Error al leer bitácora en Firebase: {e}")
        return pd.DataFrame()


@st.cache_data(ttl=600, show_spinner="Cargando banco de preguntas...")
def cargar_banco_preguntas_completo():
    """Descarga el banco de preguntas compartidas desde Firestore."""
    try:
        docs = db.collection("preguntas_trivia").stream()
        banco_total = []
        for d in docs:
            fila = d.to_dict()
            if fila.get("Pregunta"):
                try:
                    idx_corr = int(fila.get("Indice_Correcta", 0))
                except (ValueError, TypeError):
                    idx_corr = 0
                idx_corr = max(0, min(3, idx_corr))
                banco_total.append({
                    "categoria": str(fila.get("Categoria", "General")),
                    "pregunta": str(fila.get("Pregunta", "")),
                    "opciones_orig": [
                        str(fila.get("Opcion_A", "")),
                        str(fila.get("Opcion_B", "")),
                        str(fila.get("Opcion_C", "")),
                        str(fila.get("Opcion_D", "")),
                    ],
                    "correcta_orig": idx_corr,
                    "explicacion": str(fila.get("Explicacion", "")),
                })
        return banco_total
    except Exception as e:
        st.warning(f"No se pudieron cargar preguntas desde Firebase: {e}")
        return []


@st.cache_data(ttl=300)
def cargar_historial_maniobras(uid):
    """Carga y ordena cronológicamente (más reciente primero) las autoevaluaciones de maniobras."""
    if not uid:
        return pd.DataFrame()
    try:
        docs = (
            db.collection("usuarios")
            .document(uid)
            .collection("autoevaluacion_maniobras")
            .stream()
        )
        lista = [d.to_dict() for d in docs]
        if not lista:
            return pd.DataFrame()
        df = pd.DataFrame(lista)
        if "Fecha_Hora" in df.columns:
            df = df.sort_values("Fecha_Hora", ascending=False).reset_index(drop=True)
            cols = ["Fecha_Hora"] + [c for c in df.columns if c != "Fecha_Hora"]
            df = df[cols]
        return df
    except Exception as e:
        st.error(f"Error al cargar historial de maniobras: {e}")
        return pd.DataFrame()


@st.cache_data(ttl=300)
def cargar_historial_trivias(uid):
    """Carga y ordena cronológicamente (más reciente primero) el historial de trivias."""
    if not uid:
        return pd.DataFrame()
    try:
        docs = (
            db.collection("usuarios")
            .document(uid)
            .collection("historial_trivias")
            .stream()
        )
        lista = [d.to_dict() for d in docs]
        if not lista:
            return pd.DataFrame()
        df = pd.DataFrame(lista)
        if "Fecha_Hora" in df.columns:
            df = df.sort_values("Fecha_Hora", ascending=False).reset_index(drop=True)
        cols_orden = [
            "Fecha_Hora",
            "Tema",
            "Puntaje_Obtenido",
            "Puntaje_Maximo",
            "Porcentaje_Acierto",
            "Estado",
        ]
        cols_presentes = [c for c in cols_orden if c in df.columns]
        otras_cols = [c for c in df.columns if c not in cols_presentes]
        return df[cols_presentes + otras_cols]
    except Exception as e:
        st.error(f"Error al cargar historial de trivias: {e}")
        return pd.DataFrame()


def guardar_vuelo_bitacora(uid, datos_vuelo):
    """Guarda un vuelo o sesión de simulador calculando el próximo LogNro del piloto."""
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
        return True, f"✅ ¡{etiqueta} N° {proximo_id} ({datos_vuelo['Etapa']}) guardado en tu bitácora!"
    except Exception as e:
        st.error(f"No se pudo guardar el registro: {e}")
        return False, ""


def actualizar_vuelo_bitacora(uid, doc_id, datos_actualizados):
    """Actualiza un registro existente de la bitácora en Firestore."""
    try:
        (
            db.collection("usuarios")
            .document(uid)
            .collection("bitacora")
            .document(doc_id)
            .update(datos_actualizados)
        )
        return True
    except Exception as e:
        st.error(f"No se pudo actualizar el registro: {e}")
        return False


def eliminar_vuelo_bitacora(uid, doc_id):
    """Elimina un registro específico de la bitácora en Firestore."""
    try:
        (
            db.collection("usuarios")
            .document(uid)
            .collection("bitacora")
            .document(doc_id)
            .delete()
        )
        return True
    except Exception as e:
        st.error(f"No se pudo eliminar el registro: {e}")
        return False


def preparar_tanda_preguntas(banco_total, cantidad_tanda=15):
    """Selecciona una tanda aleatoria y mezcla las opciones de cada pregunta."""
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
    """Persiste el resultado de una tanda de trivia en el historial del usuario."""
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
        cargar_historial_trivias.clear()
        return True
    except Exception as e:
        st.error(f"No se pudo guardar el puntaje: {e}")
        return False


def guardar_autoevaluacion_completa(uid, datos_dict):
    """Guarda una instantánea de la matriz de 16 maniobras PPA con fecha y hora."""
    try:
        datos_dict["Fecha_Hora"] = datetime.datetime.now().strftime(
            "%Y-%m-%d %H:%M"
        )
        db.collection("usuarios").document(uid).collection(
            "autoevaluacion_maniobras"
        ).add(datos_dict)
        cargar_historial_maniobras.clear()
        return True
    except Exception as e:
        st.error(f"No se pudo guardar la autoevaluación: {e}")
        return False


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


def buscar_clave_flota(matricula):
    """Encuentra la clave de FLOTA_CUA correspondiente a una matrícula o devuelve Otro."""
    mat_norm = str(matricula or "").strip().upper()
    for clave, info in FLOTA_CUA.items():
        if info["mat"].upper() == mat_norm and clave != "Otro / Avión Visitante":
            return clave
    return "Otro / Avión Visitante"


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
# FRAGMENTOS Y CALLBACKS DE INTERFAZ
# -----------------------------------------------------------------------------
def _sync_horas_desde_horario():
    """Recalcula las horas de vuelo según Hora Salida / Hora Llegada y modalidad."""
    h_sal = st.session_state.get("reg_hora_salida", datetime.time(12, 0))
    h_lle = st.session_state.get("reg_hora_llegada", datetime.time(12, 48))
    duracion = calcular_horas_entre(h_sal, h_lle)
    modalidad = st.session_state.get("reg_modalidad", "Doble Comando (DC)")
    if modalidad == "Doble Comando (DC)":
        st.session_state.reg_horas_dc = duracion
        st.session_state.reg_horas_vs = 0.0
    elif modalidad == "Solo (VS)":
        st.session_state.reg_horas_dc = 0.0
        st.session_state.reg_horas_vs = duracion


def _sync_avion_registro():
    """Ajusta aterrizajes por defecto a 0 cuando se selecciona el simulador LV-RPN."""
    avion_sel = st.session_state.get("reg_avion_sel", "")
    if FLOTA_CUA.get(avion_sel, {}).get("modelo") == "Simulador":
        st.session_state.reg_aterrizajes = 0
    elif st.session_state.get("reg_aterrizajes", 0) == 0:
        st.session_state.reg_aterrizajes = 1


def _init_estado_registro():
    """Inicializa y limpia los campos del formulario reactivo antes de instanciar widgets."""
    defaults = {
        "reg_fecha": datetime.date.today(),
        "reg_etapa": "Etapa B",
        "reg_instructor": "Juan Cruz Arrascaeta",
        "reg_avion_sel": list(FLOTA_CUA.keys())[3],
        "reg_mat_otro": "LV-",
        "reg_mod_otro": "Cessna 150",
        "reg_hora_salida": datetime.time(12, 0),
        "reg_hora_llegada": datetime.time(12, 48),
        "reg_aterrizajes": 1,
        "reg_modalidad": "Doble Comando (DC)",
        "reg_horas_dc": 0.8,
        "reg_horas_vs": 0.0,
        "reg_leccion": "",
        "reg_anecdotario": "",
        "reg_meteorologia": "Viento 8 nudos del Este. Pista 35",
        "reg_msg_exito": "",
    }
    for k, v in defaults.items():
        if k not in st.session_state:
            st.session_state[k] = v

    if st.session_state.pop("_limpiar_campos_registro", False):
        st.session_state.reg_leccion = ""
        st.session_state.reg_anecdotario = ""


@_fragment
def render_ver_bitacora(df_datos, uid):
    """Muestra la bitácora filtrable con tarjeta de detalle, edición y eliminación."""
    col_f1, col_f2, col_f3 = st.columns([2, 2, 1.5])
    with col_f1:
        filtro_etapa = st.multiselect(
            "Filtrar por Etapa:",
            options=["Etapa A", "Etapa B"],
            default=["Etapa A", "Etapa B"],
            key="bit_filtro_etapa",
        )
    with col_f2:
        filtro_tipo = st.multiselect(
            "Filtrar por Tipo:",
            options=["Avión", "Simulador"],
            default=["Avión", "Simulador"],
            key="bit_filtro_tipo",
        )
    with col_f3:
        recientes_primero = st.checkbox(
            "Más recientes primero",
            value=True,
            key="bit_orden_desc",
        )

    es_sim_df = detectar_filas_simulador(df_datos)
    tipo_serie = es_sim_df.map({True: "Simulador", False: "Avión"})

    df_mostrar = df_datos[
        df_datos["Etapa"].isin(filtro_etapa) & tipo_serie.isin(filtro_tipo)
    ].copy()
    if recientes_primero and "LogNro" in df_mostrar.columns:
        df_mostrar = df_mostrar.sort_values("LogNro", ascending=False)
    df_mostrar = df_mostrar.reset_index(drop=True)

    st.info(
        "💡 **Tip:** Hacé clic en la casilla o en cualquier fila de la tabla"
        " para ver arriba la tarjeta completa, editar o eliminar el registro."
    )

    contenedor_detalle = st.empty()

    df_tabla = df_mostrar.drop(columns=["_doc_id"], errors="ignore")
    evento_seleccion = st.dataframe(
        df_tabla,
        use_container_width=True,
        on_select="rerun",
        selection_mode="single-row",
        column_config={
            "Horas_DC": st.column_config.NumberColumn("Horas DC", format="%.1f"),
            "Horas_VS": st.column_config.NumberColumn("Horas VS", format="%.1f"),
            "Horas_Totales": st.column_config.NumberColumn("Total (hs)", format="%.1f"),
            "Leccion": st.column_config.TextColumn(
                "Lección / Detalle", width="large"
            ),
            "Anecdotario": st.column_config.TextColumn(
                "Anecdotario", width="medium"
            ),
        },
        key="tabla_bitacora_interactiva",
    )

    filas_seleccionadas = evento_seleccion.get("selection", {}).get("rows", [])

    if filas_seleccionadas:
        idx_fila = filas_seleccionadas[0]
        if idx_fila < len(df_mostrar):
            vuelo = df_mostrar.iloc[idx_fila]
            doc_id = vuelo.get("_doc_id")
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
                dc_disp = pd.to_numeric(vuelo.get("Horas_DC"), errors="coerce") or 0
                vs_disp = pd.to_numeric(vuelo.get("Horas_VS"), errors="coerce") or 0
                tot_disp = pd.to_numeric(vuelo.get("Horas_Totales"), errors="coerce") or 0
                c5.markdown(f"**⏱️ Horas DC:** {dc_disp:.1f} hs")
                c6.markdown(f"**⏱️ Horas VS:** {vs_disp:.1f} hs")
                c7.markdown(f"**⏱️ Total Sesión:** {tot_disp:.1f} hs")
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

                if doc_id:
                    st.markdown("---")
                    col_ed, col_del = st.columns([3, 2])
                    with col_ed:
                        with st.expander("✏️ Editar este registro"):
                            with st.form(f"form_edit_{doc_id}"):
                                ec1, ec2, ec3 = st.columns(3)
                                with ec1:
                                    ed_fecha = st.date_input(
                                        "Fecha",
                                        value=parsear_fecha_segura(vuelo.get("Fecha")),
                                    )
                                    etapas_opc = ["Etapa B", "Etapa A"]
                                    etapa_actual = str(vuelo.get("Etapa", "Etapa A"))
                                    idx_etapa = (
                                        etapas_opc.index(etapa_actual)
                                        if etapa_actual in etapas_opc
                                        else 1
                                    )
                                    ed_etapa = st.selectbox(
                                        "Etapa", etapas_opc, index=idx_etapa
                                    )
                                    ed_instructor = st.text_input(
                                        "Instructor",
                                        value=str(vuelo.get("Instructor", "") or ""),
                                    )
                                    clave_flota = buscar_clave_flota(
                                        vuelo.get("Aeronave", "")
                                    )
                                    lista_flota = list(FLOTA_CUA.keys())
                                    ed_avion = st.selectbox(
                                        "Aeronave / Simulador",
                                        lista_flota,
                                        index=lista_flota.index(clave_flota),
                                    )
                                with ec2:
                                    ed_h_sal = st.time_input(
                                        "Hora Salida",
                                        value=parsear_hora_segura(
                                            vuelo.get("Hora_Salida"),
                                            datetime.time(12, 0),
                                        ),
                                    )
                                    ed_h_lle = st.time_input(
                                        "Hora Llegada",
                                        value=parsear_hora_segura(
                                            vuelo.get("Hora_Llegada"),
                                            datetime.time(12, 48),
                                        ),
                                    )
                                    aterr_val = int(
                                        pd.to_numeric(
                                            vuelo.get("Aterrizajes"), errors="coerce"
                                        )
                                        or 0
                                    )
                                    ed_aterr = st.number_input(
                                        "Aterrizajes",
                                        min_value=0,
                                        value=max(0, aterr_val),
                                    )
                                    ed_recalc = st.checkbox(
                                        "Recalcular horas según horario",
                                        value=False,
                                    )
                                with ec3:
                                    dc_val = float(
                                        pd.to_numeric(
                                            vuelo.get("Horas_DC"), errors="coerce"
                                        )
                                        or 0.0
                                    )
                                    vs_val = float(
                                        pd.to_numeric(
                                            vuelo.get("Horas_VS"), errors="coerce"
                                        )
                                        or 0.0
                                    )
                                    ed_dc = st.number_input(
                                        "Horas DC",
                                        min_value=0.0,
                                        max_value=24.0,
                                        value=redondear_1_decimal(max(0.0, dc_val)),
                                        step=0.1,
                                        format="%.1f",
                                    )
                                    ed_vs = st.number_input(
                                        "Horas VS",
                                        min_value=0.0,
                                        max_value=24.0,
                                        value=redondear_1_decimal(max(0.0, vs_val)),
                                        step=0.1,
                                        format="%.1f",
                                    )
                                    ars_val = int(
                                        pd.to_numeric(
                                            vuelo.get("Costo_ARS"), errors="coerce"
                                        )
                                        or 0
                                    )
                                    usd_val = float(
                                        pd.to_numeric(
                                            vuelo.get("Costo_USD"), errors="coerce"
                                        )
                                        or 0.0
                                    )
                                    ed_ars = st.number_input(
                                        "Costo ARS",
                                        min_value=0,
                                        value=max(0, ars_val),
                                        step=1000,
                                    )
                                    ed_usd = st.number_input(
                                        "Costo USD",
                                        min_value=0.0,
                                        value=max(0.0, usd_val),
                                        step=1.0,
                                    )

                                ed_mat_custom = ""
                                ed_mod_custom = ""
                                if ed_avion == "Otro / Avión Visitante":
                                    cm1, cm2 = st.columns(2)
                                    ed_mat_custom = cm1.text_input(
                                        "Matrícula",
                                        value=str(vuelo.get("Aeronave", "LV-") or "LV-"),
                                    )
                                    ed_mod_custom = cm2.text_input(
                                        "Modelo",
                                        value=str(vuelo.get("Modelo", "Otro") or "Otro"),
                                    )

                                ed_leccion = st.text_area(
                                    "Detalle de la Lección",
                                    value=str(vuelo.get("Leccion", "") or ""),
                                )
                                ed_anec = st.text_area(
                                    "Anecdotario",
                                    value=str(vuelo.get("Anecdotario", "") or ""),
                                )
                                ed_meteo = st.text_input(
                                    "Meteorología / Pista",
                                    value=str(vuelo.get("Meteorologia", "") or ""),
                                )

                                if st.form_submit_button("💾 Guardar Cambios"):
                                    if ed_recalc:
                                        dur = calcular_horas_entre(ed_h_sal, ed_h_lle)
                                        if ed_vs > 0 and ed_dc == 0:
                                            ed_vs = dur
                                        else:
                                            ed_dc = dur
                                    info_av = FLOTA_CUA[ed_avion]
                                    mat_final = (
                                        ed_mat_custom.strip().upper()
                                        if ed_avion == "Otro / Avión Visitante"
                                        and ed_mat_custom.strip()
                                        else info_av["mat"]
                                    )
                                    mod_final = (
                                        ed_mod_custom.strip()
                                        if ed_avion == "Otro / Avión Visitante"
                                        and ed_mod_custom.strip()
                                        else info_av["modelo"]
                                    )
                                    ed_dc_final = redondear_1_decimal(ed_dc)
                                    ed_vs_final = redondear_1_decimal(ed_vs)
                                    datos_upd = {
                                        "Fecha": ed_fecha.strftime("%Y-%m-%d"),
                                        "Etapa": ed_etapa,
                                        "Instructor": ed_instructor,
                                        "Aeronave": mat_final,
                                        "Modelo": mod_final,
                                        "Hora_Salida": ed_h_sal.strftime("%H:%M"),
                                        "Hora_Llegada": ed_h_lle.strftime("%H:%M"),
                                        "Aterrizajes": ed_aterr,
                                        "Horas_DC": ed_dc_final,
                                        "Horas_VS": ed_vs_final,
                                        "Horas_Totales": redondear_1_decimal(ed_dc_final + ed_vs_final),
                                        "Costo_ARS": ed_ars,
                                        "Costo_USD": round(ed_usd, 2),
                                        "Leccion": ed_leccion,
                                        "Anecdotario": ed_anec,
                                        "Meteorologia": ed_meteo,
                                    }
                                    if actualizar_vuelo_bitacora(uid, doc_id, datos_upd):
                                        st.cache_data.clear()
                                        st.rerun()

                    with col_del:
                        with st.expander("🗑️ Eliminar registro"):
                            st.warning(
                                "Esta acción elimina permanentemente el registro"
                                f" N° {vuelo.get('LogNro', '')} de Firebase."
                            )
                            confirma_del = st.checkbox(
                                "Confirmo eliminar este registro",
                                key=f"chk_del_{doc_id}",
                            )
                            if st.button(
                                "Eliminar definitivamente",
                                key=f"btn_del_{doc_id}",
                                disabled=not confirma_del,
                                type="primary",
                            ):
                                if eliminar_vuelo_bitacora(uid, doc_id):
                                    st.cache_data.clear()
                                    st.rerun()


@_fragment
def render_matriz_maniobras(uid):
    """Renderiza la matriz editable de maniobras PPA precargando la última evaluación."""
    st.subheader("🎯 Matriz de Autoevaluación de Maniobras PPA (16 Maniobras)")
    df_hist_m = cargar_historial_maniobras(uid)

    ultima_eval = df_hist_m.iloc[0].to_dict() if not df_hist_m.empty else {}
    calificaciones_iniciales = []
    for _, _, clave_db in LISTA_MANIOBRAS:
        val = str(ultima_eval.get(clave_db, "N/A"))
        calificaciones_iniciales.append(
            val if val in OPCIONES_CALIFICACION else "N/A"
        )

    if ultima_eval.get("Fecha_Hora"):
        st.caption(
            f"📌 Valores precargados desde tu última autoevaluación ({ultima_eval['Fecha_Hora']})."
        )

    df_matriz_init = pd.DataFrame({
        "Maniobra PPA": [m[0] for m in LISTA_MANIOBRAS],
        "Detalle de Maniobra": [m[1] for m in LISTA_MANIOBRAS],
        "Calificación": calificaciones_iniciales,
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

    if st.button("💾 Guardar Matriz de Maniobras", key="btn_guardar_matriz"):
        dict_a_guardar = {
            m[2]: matriz_editada.iloc[idx]["Calificación"]
            for idx, m in enumerate(LISTA_MANIOBRAS)
        }
        if guardar_autoevaluacion_completa(uid, dict_a_guardar):
            st.success("✅ ¡Matriz de Maniobras PPA guardada en tu cuenta!")
            df_hist_m = cargar_historial_maniobras(uid)

    st.markdown("---")
    st.subheader("📈 Tu Historial de Maniobras")
    if not df_hist_m.empty:
        st.dataframe(df_hist_m, use_container_width=True, hide_index=True)
    else:
        st.caption("Aún no registraste ninguna autoevaluación de maniobras.")


def _iniciar_tanda_oficial(banco, cantidad):
    """Callback para generar una nueva tanda oficial sin perder el foco del fragmento."""
    st.session_state.tanda_actual = preparar_tanda_preguntas(banco, cantidad)
    st.session_state.score = 0
    st.session_state.respondidas = set()
    st.session_state.tanda_version = st.session_state.get("tanda_version", 0) + 1
    st.session_state.tanda_balloons_shown = False


def _confirmar_respuesta_tanda(idx, idx_correcta, radio_key):
    """Callback que valida una respuesta de la tanda oficial dentro del fragmento."""
    if idx in st.session_state.respondidas:
        return
    opcion_sel = st.session_state.get(radio_key)
    q = st.session_state.tanda_actual[idx]
    st.session_state.respondidas.add(idx)
    if opcion_sel in q["opciones"] and q["opciones"].index(opcion_sel) == idx_correcta:
        st.session_state.score += 10


@_fragment
def render_trivia_oficial(banco, authenticated, uid):
    """Fragmento de examen teórico oficial con progreso e historial ordenado."""
    st.header("🧠 Examen Teórico Personal")
    if not banco:
        st.warning("No se cargaron preguntas desde Firebase.")
        return

    col_cfg1, col_cfg2 = st.columns([2, 2])
    with col_cfg1:
        tanda_sel = st.selectbox(
            "Seleccioná la cantidad de preguntas:",
            [15, 10, 20],
            index=0,
            key="sel_tanda_oficial",
        )
    with col_cfg2:
        st.button(
            "🎲 Generar Tanda Oficial",
            on_click=_iniciar_tanda_oficial,
            args=(banco, tanda_sel),
            key="btn_gen_tanda_oficial",
        )

    if "tanda_actual" not in st.session_state or not st.session_state.tanda_actual:
        _iniciar_tanda_oficial(banco, tanda_sel)

    ver = st.session_state.get("tanda_version", 0)
    preguntas_activas = st.session_state.tanda_actual
    cant_respondidas = len(st.session_state.respondidas)
    cant_totales = len(preguntas_activas)
    progreso_quiz = cant_respondidas / cant_totales if cant_totales > 0 else 0

    st.markdown("---")
    col_s1, col_s2 = st.columns([3, 1])
    with col_s1:
        st.markdown(
            f"**Progreso:** {cant_respondidas} de {cant_totales} preguntas"
            f" ({progreso_quiz * 100:.1f}%)"
        )
        st.progress(progreso_quiz)
    with col_s2:
        st.subheader(f"🏆 Score: {st.session_state.score} pts")
    st.markdown("---")

    for idx, q in enumerate(preguntas_activas):
        esta_respondida = idx in st.session_state.respondidas
        marca_estado = "✅ **[RESPONDIDA]**" if esta_respondida else "⏳ [PENDIENTE]"
        st.markdown(
            f"##### ❓ Pregunta {idx + 1} [{q['categoria']}] {marca_estado}:"
            f" {q['pregunta']}"
        )
        radio_key = f"q_tanda_{ver}_{idx}"
        st.radio(
            "Seleccioná tu respuesta:",
            q["opciones"],
            key=radio_key,
            disabled=esta_respondida,
        )

        if not esta_respondida:
            st.button(
                "Confirmar Respuesta",
                key=f"btn_tanda_{ver}_{idx}",
                on_click=_confirmar_respuesta_tanda,
                args=(idx, q["correcta"], radio_key),
            )
        else:
            st.info(
                f"Opción correcta: **{q['opciones'][q['correcta']]}** —"
                f" *{q['explicacion']}*"
            )
        st.markdown("---")

    if cant_respondidas == cant_totales and cant_totales > 0:
        if not st.session_state.get("tanda_balloons_shown", False):
            st.balloons()
            st.session_state.tanda_balloons_shown = True
        max_score = cant_totales * 10
        st.info(
            f"🎉 **¡Tanda completada!** Lograste **{st.session_state.score} de"
            f" {max_score} puntos**."
        )
        col_g1, col_g2 = st.columns(2)
        with col_g1:
            if not authenticated:
                st.warning("🔒 Iniciá sesión para guardar tu puntaje.")
            elif st.button("💾 Guardar mi Puntaje", key=f"btn_save_tanda_{ver}"):
                if guardar_resultado_trivia(
                    uid,
                    st.session_state.score,
                    max_score,
                    f"Tanda Aleatoria ({cant_totales} preg)",
                ):
                    st.success("✅ ¡Puntaje guardado en tu historial personal!")
        with col_g2:
            st.button(
                "🔄 Nueva Tanda Aleatoria",
                on_click=_iniciar_tanda_oficial,
                args=(banco, tanda_sel),
                key=f"btn_nueva_tanda_{ver}",
            )

    if authenticated:
        st.markdown("---")
        st.subheader("📈 Tu Historial de Evaluaciones")
        df_hist_t = cargar_historial_trivias(uid)
        if not df_hist_t.empty:
            st.dataframe(df_hist_t, use_container_width=True, hide_index=True)
        else:
            st.caption("Aún no guardaste puntajes de trivia en tu historial.")


def _validar_desafio_dia(q_dia):
    """Callback para validar la pregunta del desafío diario dentro del fragmento."""
    sel = st.session_state.get("radio_desafio_dia")
    st.session_state.desafio_respondido = True
    st.session_state.desafio_acierto = (
        sel in q_dia["opciones_orig"]
        and q_dia["opciones_orig"].index(sel) == q_dia["correcta_orig"]
    )


def _iniciar_tanda_amigos(banco, cantidad):
    """Callback para iniciar una nueva tanda de trivia rápida para amigos."""
    st.session_state.tanda_amigos = preparar_tanda_preguntas(banco, cantidad)
    st.session_state.score_amigos = 0
    st.session_state.resp_amigos = set()
    st.session_state.amigos_version = st.session_state.get("amigos_version", 0) + 1


def _confirmar_respuesta_amigos(idx_a, idx_correcta, radio_key):
    """Callback que valida una respuesta de la trivia rápida para amigos."""
    if idx_a in st.session_state.resp_amigos:
        return
    sel = st.session_state.get(radio_key)
    qa = st.session_state.tanda_amigos[idx_a]
    st.session_state.resp_amigos.add(idx_a)
    if sel in qa["opciones"] and qa["opciones"].index(sel) == idx_correcta:
        st.session_state.score_amigos += 10


@_fragment
def render_trivia_amigos(banco):
    """Fragmento de Desafío Diario y Trivia Rápida para Amigos (libre sin login)."""
    st.header("👥 Trivia Express para Compartir & Desafío Diario")
    if not banco:
        st.warning("No se pudo cargar el banco de preguntas.")
        return

    st.subheader("🔥 Pregunta Desafío del Día")
    dia_del_ano = datetime.date.today().timetuple().tm_yday
    q_dia = banco[dia_del_ano % len(banco)]
    st.markdown(f"##### 🎯 **[Tema: {q_dia['categoria']}]** {q_dia['pregunta']}")

    if "desafio_respondido" not in st.session_state:
        st.session_state.desafio_respondido = False

    st.radio(
        "Elige una opción:",
        q_dia["opciones_orig"],
        key="radio_desafio_dia",
        disabled=st.session_state.desafio_respondido,
    )
    if not st.session_state.desafio_respondido:
        st.button(
            "💥 Validar Desafío del Día",
            on_click=_validar_desafio_dia,
            args=(q_dia,),
            key="btn_validar_desafio_dia",
        )
    else:
        if st.session_state.get("desafio_acierto"):
            st.success(f"🎉 **¡CORRECTO!** *{q_dia['explicacion']}*")
        else:
            st.error(
                f"❌ **Incorrecto.** Era:"
                f" **{q_dia['opciones_orig'][q_dia['correcta_orig']]}** —"
                f" *{q_dia['explicacion']}*"
            )

    st.markdown("---")
    st.subheader("🎮 Trivia Rápida para Amigos")
    col_amg1, col_amg2 = st.columns([2, 2])
    with col_amg1:
        cant_amigos_sel = st.selectbox(
            "Cantidad de preguntas:",
            [5, 10, 15, 20, len(banco)],
            index=1,
            key="sel_cant_amigos",
        )
    with col_amg2:
        st.button(
            "🎲 Iniciar Nueva Trivia para Amigos",
            on_click=_iniciar_tanda_amigos,
            args=(banco, cant_amigos_sel),
            key="btn_nueva_amigos",
        )

    if "tanda_amigos" not in st.session_state or not st.session_state.tanda_amigos:
        _iniciar_tanda_amigos(banco, cant_amigos_sel)

    ver_a = st.session_state.get("amigos_version", 0)
    tanda_amg = st.session_state.tanda_amigos
    st.caption(
        f"Contestadas: **{len(st.session_state.resp_amigos)} / {len(tanda_amg)}**"
        f" | Score: **{st.session_state.score_amigos} pts**"
    )
    st.markdown("---")

    for idx_a, qa in enumerate(tanda_amg):
        ya_resp = idx_a in st.session_state.resp_amigos
        st.markdown(f"##### ❓ Pregunta {idx_a + 1} [{qa['categoria']}]: {qa['pregunta']}")
        radio_key_a = f"radio_amg_{ver_a}_{idx_a}"
        st.radio(
            "Seleccioná:",
            qa["opciones"],
            key=radio_key_a,
            disabled=ya_resp,
        )
        if not ya_resp:
            st.button(
                "Comprobar Respuesta",
                key=f"btn_amg_{ver_a}_{idx_a}",
                on_click=_confirmar_respuesta_amigos,
                args=(idx_a, qa["correcta"], radio_key_a),
            )
        else:
            st.info(
                f"Correcta: **{qa['opciones'][qa['correcta']]}** —"
                f" *{qa['explicacion']}*"
            )
        st.markdown("---")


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
        _init_estado_registro()

        if st.session_state.reg_msg_exito:
            st.success(st.session_state.reg_msg_exito)
            st.session_state.reg_msg_exito = ""

        with st.container(border=True):
            col1, col2, col3 = st.columns(3)

            with col1:
                fecha_vuelo = st.date_input("Fecha", key="reg_fecha")
                etapa_vuelo = st.selectbox(
                    "Etapa del Libro Azul", ["Etapa B", "Etapa A"], key="reg_etapa"
                )
                instructor = st.text_input(
                    "Instructor a Cargo", key="reg_instructor"
                )
                avion_sel = st.selectbox(
                    "Aeronave / Simulador CUA",
                    list(FLOTA_CUA.keys()),
                    key="reg_avion_sel",
                    on_change=_sync_avion_registro,
                    help="Seleccioná LV-RPN (Simulador) para entrenamientos en tierra.",
                )
                if avion_sel == "Otro / Avión Visitante":
                    cm1, cm2 = st.columns(2)
                    cm1.text_input("Matrícula", key="reg_mat_otro")
                    cm2.text_input("Modelo", key="reg_mod_otro")

            with col2:
                hora_salida = st.time_input(
                    "Hora Salida / Inicio",
                    key="reg_hora_salida",
                    on_change=_sync_horas_desde_horario,
                )
                hora_llegada = st.time_input(
                    "Hora Llegada / Fin",
                    key="reg_hora_llegada",
                    on_change=_sync_horas_desde_horario,
                )
                duracion_calc = calcular_horas_entre(hora_salida, hora_llegada)
                st.caption(f"⏱️ Duración calculada por horario: **{duracion_calc:.1f} hs**")
                aterrizajes = st.number_input(
                    "Aterrizajes Realizados (0 si es Simulador)",
                    min_value=0,
                    key="reg_aterrizajes",
                )

            with col3:
                st.radio(
                    "Modalidad de horas",
                    ["Doble Comando (DC)", "Solo (VS)", "Mixto (DC + VS)"],
                    horizontal=True,
                    key="reg_modalidad",
                    on_change=_sync_horas_desde_horario,
                )
                horas_dc = st.number_input(
                    "Horas Doble Comando (DC)",
                    min_value=0.0,
                    max_value=24.0,
                    step=0.1,
                    format="%.1f",
                    key="reg_horas_dc",
                )
                horas_vs = st.number_input(
                    "Horas Solo (VS)",
                    min_value=0.0,
                    max_value=24.0,
                    step=0.1,
                    format="%.1f",
                    key="reg_horas_vs",
                )

                horas_dc_r = redondear_1_decimal(horas_dc)
                horas_vs_r = redondear_1_decimal(horas_vs)
                horas_totales_vuelo = redondear_1_decimal(horas_dc_r + horas_vs_r)
                costo_vuelo_ars = int(horas_totales_vuelo * costo_hora_ars)
                costo_vuelo_usd = round(horas_totales_vuelo * costo_hora_usd, 2)

                st.text_input(
                    "Costo Total Calculado (en vivo)",
                    value=f"${costo_vuelo_ars:,} ARS / USD {costo_vuelo_usd} ({horas_totales_vuelo:.1f} hs)",
                    disabled=True,
                )

            st.markdown("---")
            leccion = st.text_area(
                "Detalle de la Lección / Maniobras Realizadas", key="reg_leccion"
            )
            anecdotario = st.text_area(
                "Anecdotario / Sensaciones Personales", key="reg_anecdotario"
            )
            meteorologia = st.text_input(
                "Meteorología / Pista en Uso / Condiciones",
                key="reg_meteorologia",
            )

            if st.button("💾 Guardar en Bitácora Digital", type="primary"):
                info_aeronave = FLOTA_CUA[avion_sel]
                mat_guardar = (
                    st.session_state.reg_mat_otro.strip().upper()
                    if avion_sel == "Otro / Avión Visitante"
                    and st.session_state.reg_mat_otro.strip()
                    else info_aeronave["mat"]
                )
                mod_guardar = (
                    st.session_state.reg_mod_otro.strip()
                    if avion_sel == "Otro / Avión Visitante"
                    and st.session_state.reg_mod_otro.strip()
                    else info_aeronave["modelo"]
                )
                nuevo_vuelo_data = {
                    "Fecha": fecha_vuelo.strftime("%Y-%m-%d"),
                    "Etapa": etapa_vuelo,
                    "Instructor": instructor,
                    "Aeronave": mat_guardar,
                    "Modelo": mod_guardar,
                    "Hora_Salida": hora_salida.strftime("%H:%M"),
                    "Hora_Llegada": hora_llegada.strftime("%H:%M"),
                    "Aterrizajes": aterrizajes,
                    "Horas_DC": horas_dc_r,
                    "Horas_VS": horas_vs_r,
                    "Horas_Totales": horas_totales_vuelo,
                    "Costo_ARS": costo_vuelo_ars,
                    "Costo_USD": costo_vuelo_usd,
                    "Leccion": leccion,
                    "Anecdotario": anecdotario,
                    "Meteorologia": meteorologia,
                }
                ok, msg = guardar_vuelo_bitacora(st.session_state.uid, nuevo_vuelo_data)
                if ok:
                    st.session_state.reg_msg_exito = msg
                    st.session_state._limpiar_campos_registro = True
                    st.cache_data.clear()
                    st.rerun()

# -----------------------------------------------------------------------------
# SECCIÓN 2: VER BITÁCORA HISTÓRICA (FILTRADA POR ETAPA Y TIPO)
# -----------------------------------------------------------------------------
elif opcion_menu == "📊 Ver Bitácora":
    st.header("📊 Libro de Vuelo Digital (Historial Personal)")

    if not st.session_state.authenticated:
        st.info("🔒 Iniciá sesión en la barra lateral para ver tu bitácora.")
    elif not df_existente.empty:
        render_ver_bitacora(df_existente, st.session_state.uid)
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
            render_matriz_maniobras(st.session_state.uid)

    # --- TAB 2: TRIVIA OFICIAL ---
    with tab2:
        render_trivia_oficial(
            BANCO_COMPLETO, st.session_state.authenticated, st.session_state.uid
        )

    # --- TAB 3: TRIVIA DESAFÍO & AMIGOS (LIBRE SIN LOGIN) ---
    with tab3:
        render_trivia_amigos(BANCO_COMPLETO)
