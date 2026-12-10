import streamlit as st
import pandas as pd
import datetime
import os
import json
import time
import re
import unicodedata
import io
from google import genai
from google.genai.errors import APIError
from supabase import create_client
import pypdf

# Configuración inicial de la página (DEBE SER LO PRIMERO)
st.set_page_config(
    page_title="Gestor Integral Bombers & Fitness",
    page_icon="🚒",
    layout="wide"
)

# ==============================================================================
# CONFIGURACIÓN DE SUPABASE Y ESTADOS INICIALES
# ==============================================================================
SUPABASE_URL = st.secrets["SUPABASE_URL"]
SUPABASE_KEY = st.secrets["SUPABASE_KEY"]

@st.cache_resource
def init_supabase():
    try:
        return create_client(SUPABASE_URL, SUPABASE_KEY)
    except Exception as e:
        st.error(f"Error en connectar amb Supabase: {e}")
        return None

supabase = init_supabase()

# Carga de la API Key de Gemini
api_key = None
try:
    if "GEMINI_API_KEY" in st.secrets:
        api_key = st.secrets["GEMINI_API_KEY"]
except Exception:
    pass

if not api_key:
    api_key = os.environ.get("GEMINI_API_KEY")

if not api_key:
    st.sidebar.warning("⚠️ No s'ha trobat la clau API de Gemini al sistema.")
    api_key_input = st.sidebar.text_input("Introdueix la teva clau API de Gemini:", type="password")
    if api_key_input:
        api_key = api_key_input

client = genai.Client(api_key=api_key) if api_key else None
MODELO_IA = "gemini-3.8-flash"

# Archivos locales de respaldo
CSV_SIMULACROS = "historial_simulacros.csv"
CSV_TEST_TEMAS = "historial_test_temas.csv"
CSV_FALLOS_REPASO = "banco_fallos_repaso.csv"
CSV_FLASHCARDS = "flashcards_guardadas.csv"

# ==============================================================================
# FUNCIONES DE SINCRONIZACIÓN PERSISTENTE (NÚVOL / SUPABASE)
# ==============================================================================
def inicializar_estados_globales():
    # 1. Rutinas
    if "mis_rutinas" not in st.session_state:
        st.session_state.mis_rutinas = {}
        if supabase:
            try:
                res_rutinas = supabase.storage.from_("temarios").download("datos/mis_rutinas.json")
                if res_rutinas:
                    st.session_state.mis_rutinas = json.loads(res_rutinas.decode("utf-8"))
            except Exception:
                pass

    # 2. Plan de estudio y progreso de checkboxes
    if "plan_estudio_json" not in st.session_state or "progreso_estudio" not in st.session_state:
        if supabase:
            try:
                res_bytes = supabase.storage.from_("temarios").download("datos/plan_estudio.json")
                if res_bytes:
                    datos_nube = json.loads(res_bytes.decode("utf-8"))
                    st.session_state.plan_estudio_json = datos_nube.get("plan_json", [])
                    st.session_state.progreso_estudio = datos_nube.get("progreso", {})
            except Exception:
                pass
        if "plan_estudio_json" not in st.session_state:
            st.session_state.plan_estudio_json = []
        if "progreso_estudio" not in st.session_state:
            st.session_state.progreso_estudio = {}

    # Sincronizar checkboxes en session_state
    for k, v in st.session_state.progreso_estudio.items():
        st.session_state[k] = v

    # 3. Textos de PDFs del temario (Descarga automática de la carpeta 'temarios/')
    if "textos_pdfs_temario" not in st.session_state:
        st.session_state.textos_pdfs_temario = {}
        if supabase:
            try:
                archivos_nube = supabase.storage.from_("temarios").list("temarios")
                if archivos_nube:
                    for archivo in archivos_nube:
                        nombre_archivo = archivo.get("name") if isinstance(archivo, dict) else getattr(archivo, "name", None)
                        if nombre_archivo and nombre_archivo.endswith(".pdf"):
                            ruta_completa = f"temarios/{nombre_archivo}"
                            pdf_bytes = supabase.storage.from_("temarios").download(ruta_completa)
                            lector = pypdf.PdfReader(io.BytesIO(pdf_bytes))
                            texto_completo = ""
                            for pagina in lector.pages:
                                texto_extraido = pagina.extract_text()
                                if texto_extraido:
                                    texto_completo += texto_extraido + "\n"
                            st.session_state.textos_pdfs_temario[nombre_archivo] = texto_completo
            except Exception:
                pass

    # 4. Historiales
    if "historico" not in st.session_state:
        st.session_state.historico = pd.read_csv(CSV_SIMULACROS).to_dict("records") if os.path.exists(CSV_SIMULACROS) else []
    if "historico_test_temas" not in st.session_state:
        st.session_state.historico_test_temas = pd.read_csv(CSV_TEST_TEMAS).to_dict("records") if os.path.exists(CSV_TEST_TEMAS) else []
    if "banco_fallos" not in st.session_state:
        st.session_state.banco_fallos = pd.read_csv(CSV_FALLOS_REPASO).to_dict("records") if os.path.exists(CSV_FALLOS_REPASO) else []
    if "flashcards" not in st.session_state:
        st.session_state.flashcards = pd.read_csv(CSV_FLASHCARDS).to_dict("records") if os.path.exists(CSV_FLASHCARDS) else []
    if "historial_marcas" not in st.session_state:
        st.session_state.historial_marcas = []

inicializar_estados_globales()

def guardar_rutinas_nube():
    if supabase and "mis_rutinas" in st.session_state:
        try:
            json_bytes = json.dumps(st.session_state.mis_rutinas).encode("utf-8")
            supabase.storage.from_("temarios").upload(
                path="datos/mis_rutinas.json",
                file=json_bytes,
                file_options={"content-type": "application/json", "upsert": "true"}
            )
        except Exception:
            pass

def guardar_plan_nube():
    if supabase:
        try:
            datos_plan = {
                "plan_json": st.session_state.get("plan_estudio_json", []),
                "progreso": st.session_state.get("progreso_estudio", {})
            }
            json_bytes = json.dumps(datos_plan).encode("utf-8")
            supabase.storage.from_("temarios").upload(
                path="datos/plan_estudio.json", 
                file=json_bytes,
                file_options={"content-type": "application/json", "upsert": "true"}
            )
        except Exception:
            pass

def guardar_test_temas_disco():
    if st.session_state.historico_test_temas:
        df = pd.DataFrame(st.session_state.historico_test_temas)
        df.to_csv(CSV_TEST_TEMAS, index=False)
        if supabase:
            try:
                json_bytes = df.to_json(orient="records").encode("utf-8")
                supabase.storage.from_("temarios").upload(
                    path="datos/historico_test_temas.json", file=json_bytes,
                    file_options={"content-type": "application/json", "upsert": "true"}
                )
            except Exception:
                pass

if st.sidebar.button("🔄 Sincronitzar amb el Núvol"):
    for k in ["mis_rutinas", "plan_estudio_json", "textos_pdfs_temario", "progreso_estudio"]:
        if k in st.session_state:
            del st.session_state[k]
    inicializar_estados_globales()
    st.rerun()

# ------------------------------------------------------------------------------
# PARSER Y RENDERIZADOR DE TEST INTERACTIVO
# ------------------------------------------------------------------------------
def parsear_test_a_objetos(texto_ia):
    preguntas_limpias = []
    bloques = re.split(r'\n\s*(?=Pregunta\s*\d+|\d+[\.\-\)]\s)', texto_ia, flags=re.IGNORECASE)
    for bloque in bloques:
        if not bloque.strip(): continue
        lineas = [l.strip() for l in bloque.split('\n') if l.strip()]
        if not lineas: continue
        enunciado = lineas[0]
        opciones, correcta_idx, explicacion = [], 0, ""
        for linea in lineas[1:]:
            match_op = re.match(r'^([A-D])[\.\-\)]\s*(.*)', linea, re.IGNORECASE)
            if match_op: opciones.append((match_op.group(1).upper(), match_op.group(2)))
            if re.search(r'correcta\s*[:\-]?\s*([A-D])', linea, re.IGNORECASE):
                m_corr = re.search(r'correcta\s*[:\-]?\s*([A-D])', linea, re.IGNORECASE)
                letra_corr = m_corr.group(1).upper()
                for i, (l_op, _) in enumerate(opciones):
                    if l_op == letra_corr: correcta_idx = i
            if "explicación" in linea.lower() or "justificación" in linea.lower():
                explicacion = linea
        if len(opciones) >= 2:
            preguntas_limpias.append({
                "enunciado": enunciado,
                "opciones": [op[1] for op in opciones],
                "letras": [op[0] for op in opciones],
                "correcta": correcta_idx,
                "explicacion": explicacion if explicacion else "Resposta oficial validada."
            })
    return preguntas_limpias

def renderizar_test_interactivo(texto_ia, clave_sesion, nombre_tema="General"):
    if f"parsed_{clave_sesion}" not in st.session_state:
        st.session_state[f"parsed_{clave_sesion}"] = parsear_test_a_objetos(texto_ia)
    
    preguntas = st.session_state[f"parsed_{clave_sesion}"]
    if not preguntas:
        st.markdown(texto_ia)
        return

    st.info("💡 **Mode Interactiu:** Selecciona una opció a cada pregunta.")
    respuestas_usuario = {}
    total_preguntas = len(preguntas)
    
    for idx, p in enumerate(preguntas):
        st.markdown(f"**Pregunta {idx + 1}:** {p['enunciado']}")
        opciones_texto = [f"{p['letras'][i]}) {op}" for i, op in enumerate(p['opciones'])]
        seleccion = st.radio(f"Tria opció (P{idx+1}):", options=opciones_texto, key=f"test_q_{clave_sesion}_{idx}", index=None)
        if seleccion:
            letra_elegida = seleccion[0]
            idx_elegido = p['letras'].index(letra_elegida) if letra_elegida in p['letras'] else -1
            respuestas_usuario[idx] = idx_elegido
            if idx_elegido == p['correcta']: st.success("✅ ¡Correcte!")
            else: st.error(f"❌ Incorrecte. La bona era la **{p['letras'][p['correcta']]}) {p['opciones'][p['correcta']]}**")
            if p['explicacion']: st.markdown(f"> 📖 *{p['explicacion']}*")
        st.markdown("---")

    if st.button("💾 Finalitzar i Desar Resultats", key=f"btn_guardar_{clave_sesion}"):
        aciertos, fallos, nuevos_fallos = 0, 0, []
        for idx, p in enumerate(preguntas):
            if idx in respuestas_usuario and respuestas_usuario[idx] == p['correcta']: aciertos += 1
            else:
                fallos += 1
                nuevos_fallos.append({
                    "tema": nombre_tema, "enunciado": p['enunciado'],
                    "correcta": f"{p['letras'][p['correcta']]}) {p['opciones'][p['correcta']]}",
                    "explicacion": p['explicacion'], "fecha": str(datetime.date.today())
                })
        nota_calc = round((aciertos / total_preguntas) * 10, 2) if total_preguntas > 0 else 0.0
        st.session_state.historico_test_temas.append({"fecha": datetime.date.today(), "tema": nombre_tema, "nota": nota_calc, "aciertos": aciertos, "fallos": fallos, "total": total_preguntas})
        guardar_test_temas_disco()
        for nf in nuevos_fallos:
            if not any(f["enunciado"] == nf["enunciado"] for f in st.session_state.banco_fallos):
                st.session_state.banco_fallos.append(nf)
        st.success(f"🎉 Desat! Nota: {nota_calc}/10")

# ------------------------------------------------------------------------------
# PANEL DE NAVEGACIÓN LATERAL
# ------------------------------------------------------------------------------
st.sidebar.title("🚒 Panell de Navegació")
opcion = st.sidebar.radio(
    "Selecciona un mòdul:",
    [
        "📚 Biblioteca del Temari",
        "📝 Simulacre d'Examen",
        "🎯 Test per Temes",
        "💡 Preguntes de Repàs",
        "🏋️‍♂️ Preparació Física",
        "📅 Pla d'Estudi Personalitzat",
        "🎴 Flashcards de Memorització",
        "📄 Esquemes i Taules Tècniques",
        "🏛️ Preguntes Exàmens Oficials",
        "📊 Estadístiques i Progressos",
        "💬 Tutor IA 24/7"
    ]
)

opcion_str = str(opcion)

def limpiar_nombre_archivo(nombre):
    nfkd_form = unicodedata.normalize('NFKD', nombre)
    solo_ascii = nfkd_form.encode('ASCII', 'ignore').decode('ASCII')
    nombre_limpio = re.sub(r'[^\w\s.-]', '', solo_ascii)
    return nombre_limpio.replace(' ', '_')

# ------------------------------------------------------------------------------
# 1. BIBLIOTECA DEL TEMARI (CORREGIDA I SINCRONITZADA)
# ------------------------------------------------------------------------------
if opcion == "📚 Biblioteca del Temari":
    st.header("📚 Biblioteca del Temari Oficial (Núvol)")
    st.write("Puja els teus PDF. Es guarden automàticament a la subcarpeta del núvol de Supabase.")

    archivos_subidos = st.file_uploader("Puja fitxers PDF:", type=["pdf"], accept_multiple_files=True, key="up_temario")

    if archivos_subidos and supabase:
        for archivo in archivos_subidos:
            nombre_limpio = limpiar_nombre_archivo(archivo.name)
            try:
                supabase.storage.from_("temarios").upload(
                    path=f"temarios/{nombre_limpio}",
                    file=archivo.getvalue(),
                    file_options={"content-type": "application/pdf", "upsert": "true"}
                )
                archivo.seek(0)
                texto = "".join([p.extract_text() + "\n" for p in pypdf.PdfReader(archivo).pages if p.extract_text()])
                if texto.strip():
                    st.session_state.textos_pdfs_temario[nombre_limpio] = texto
                    st.success(f"📄 '{nombre_limpio}' pujat i desat al núvol amb èxit.")
            except Exception as e:
                st.error(f"Error en pujar {archivo.name}: {e}")

    if supabase:
        try:
            archivos_nube = supabase.storage.from_("temarios").list("temarios")
            nombres_nube = [f['name'] for f in archivos_nube if f['name'] != '']
        except Exception:
            nombres_nube = []
    else:
        nombres_nube = list(st.session_state.textos_pdfs_temario.keys())

    if nombres_nube:
        st.subheader("📁 Documents al Núvol")
        for doc in nombres_nube:
            c1, c2 = st.columns([0.8, 0.2])
            with c1: st.write(f"• **{doc}**")
            with c2:
                if st.button("Eliminar", key=f"del_doc_{doc}"):
                    if doc in st.session_state.textos_pdfs_temario:
                        del st.session_state.textos_pdfs_temario[doc]
                    try: 
                        supabase.storage.from_("temarios").remove([f"temarios/{doc}"])
                    except Exception: 
                        pass
                    st.rerun()

        st.markdown("---")
        st.subheader("👀 Visor de Documents")
        pdf_seleccionado = st.selectbox("Selecciona el temari que vols visualizar:", nombres_nube, key="visor_temario_select")
        
        if pdf_seleccionado:
            if st.button("📖 Carregar i Veure Document", key="btn_cargar_visor"):
                with st.spinner("Descarregant document des del núvol..."):
                    try:
                        ruta_archivo = f"temarios/{pdf_seleccionado}" if not pdf_seleccionado.startswith("temarios/") else pdf_seleccionado
                        response_bytes = supabase.storage.from_("temarios").download(ruta_archivo)
                        
                        if response_bytes:
                            import base64
                            base64_pdf = base64.b64encode(response_bytes).decode('utf-8')
                            altura_visor = st.slider("Ajustar alçada del visor (px):", 400, 1000, 700, 50, key="slider_altura_visor")
                            
                            pdf_display = f'<iframe src="data:application/pdf;base64,{base64_pdf}" width="100%" height="{altura_visor}px" type="application/pdf"></iframe>'
                            st.markdown(pdf_display, unsafe_allow_html=True)
                            
                            st.markdown("---")
                            st.download_button(
                                label=f"📥 Descarregar {pdf_seleccionado}",
                                data=response_bytes,
                                file_name=pdf_seleccionado,
                                mime="application/pdf",
                                key="btn_descarga_visor"
                            )
                    except Exception as e:
                        st.error(f"Error en descarregar el PDF per a la visualització: {e}")


# ------------------------------------------------------------------------------
# 2. SIMULACRE D'EXAMEN
# ------------------------------------------------------------------------------
elif opcion == "📝 Simulacre d'Examen":
    st.header("📝 Simulacre d'Examen Oficial")
    c1, c2 = st.columns(2)
    with c1: 
        num_preguntas = st.slider("Nombre de preguntes:", 10, 120, 50, 10)
    with c2: 
        tiempo_limite = st.slider("Temps límit (minuts):", 15, 180, 90, 15)

    if st.button("🚀 Generar Simulacre"):
        if client is not None:
            txt_ref = obtener_texto_acumulado()
            prompt = (
                f"Genera un examen tipus test oficial de {num_preguntas} preguntes amb 4 opcions (A, B, C, D), "
                f"resposta correcta i explicació. "
                f"Les preguntes s'han de generar estrictament sobre el temari dels PDF pujats a la biblioteca del temari i RESPON EN CATALÀ:\n\n"
                f"{txt_ref[:15000]}"
            )
            with st.spinner("Generant simulacre amb el temari de la biblioteca..."):
                resp = generar_con_reintento(prompt)
                if resp: 
                    st.session_state.simulacro_activo = resp.text

    if "simulacro_activo" in st.session_state:
        st.markdown("---")
        renderizar_test_interactivo(st.session_state.simulacro_activo, "simulacre_gen", nombre_tema="Simulacre Oficial")

# ------------------------------------------------------------------------------
# 3. TEST PER TEMES
# ------------------------------------------------------------------------------
elif opcion == "🎯 Test per Temes":
    st.header("🎯 Test per Temes")

    import random
    import re
    import time

    def generar_con_reintento(prompt, reintentos=3, pausa_base=2.0):
        modelos_candidatos = []
        modelo_principal = globals().get("MODELO_IA") or "gemini-3.8-flash"
        for m in [modelo_principal, "gemini-3.8-flash", "gemini-3.5-flash-lite"]:
            if m and m not in modelos_candidatos:
                modelos_candidatos.append(m)

        ultimo_error = None
        for idx_mod, mod_nombre in enumerate(modelos_candidatos):
            for intento in range(reintentos):
                try:
                    if "client" in globals() and hasattr(client, "models"):
                        return client.models.generate_content(
                            model=mod_nombre,
                            contents=prompt,
                        )
                    if "model" in globals() and hasattr(model, "generate_content"):
                        return model.generate_content(prompt)
                    if "modelo" in globals() and hasattr(modelo, "generate_content"):
                        return modelo.generate_content(prompt)
                    raise RuntimeError("No s'ha trobat el client o model de Gemini configurat a l'app.")
                except Exception as e:
                    ultimo_error = e
                    msg = str(e)
                    if "404" in msg or "NOT_FOUND" in msg:
                        break
                    es_saturacion = (
                        "503" in msg
                        or "UNAVAILABLE" in msg
                        or "429" in msg
                        or "RESOURCE_EXHAUSTED" in msg
                    )
                    if es_saturacion and intento < reintentos - 1:
                        espera = pausa_base * (2 ** intento)
                        st.toast(f"Servidor saturat ({mod_nombre}). Reintentant en {espera:.0f}s...")
                        time.sleep(espera)
                    else:
                        break
            if idx_mod < len(modelos_candidatos) - 1:
                st.toast(f"Canviant temporalment a {modelos_candidatos[idx_mod + 1]}...")

        raise ultimo_error

    def dividir_en_trozos(texto, n_trozos=2, max_por_trozo=12000, variacion=True):
        texto = texto.strip()
        if not texto:
            return []
        longitud_total = len(texto)
        if longitud_total <= max_por_trozo:
            return [(1, texto)]

        tam_ventana = max(1, longitud_total // n_trozos)
        trozos = []
        for i in range(n_trozos):
            base_inicio = i * tam_ventana
            fin = longitud_total if i == n_trozos - 1 else (i + 1) * tam_ventana
            disponible = max(0, (fin - base_inicio) - max_por_trozo)
            desplazamiento = random.randint(0, disponible) if (variacion and disponible > 0) else 0
            inicio = base_inicio + desplazamiento
            fragmento = texto[inicio : min(fin, inicio + max_por_trozo)]
            if fragmento.strip():
                trozos.append((i + 1, fragmento))
        return trozos

    def _clave_normalizada(txt):
        return re.sub(r"[^a-zàèéíòóúüçñ0-9]+", "", txt.lower())

    def deduplicar_oraciones(texto):
        texto = re.sub(r"\s+", " ", texto).strip()
        if not texto:
            return ""

        texto = re.sub(
            r"\b(.{12,180}?[:?.!])\s*(?:\1\s*)+",
            r"\1 ",
            texto,
            flags=re.IGNORECASE,
        ).strip()

        segmentos = re.findall(r"[^:?.!]+[:?.!]?", texto)
        resultado = []
        vistas = set()

        for seg in segmentos:
            limpia = seg.strip()
            if not limpia:
                continue
            clave = _clave_normalizada(limpia)
            if not clave or clave in vistas:
                continue
            if resultado and (
                _clave_normalizada(resultado[-1]) in clave
                or clave in _clave_normalizada(resultado[-1])
            ):
                if len(limpia) > len(resultado[-1]):
                    resultado[-1] = limpia
                continue
            vistas.add(clave)
            resultado.append(limpia)

        unido = " ".join(resultado)
        unido = re.sub(r"\s+([:?.!])", r"\1", unido)
        return unido.strip()

    def resolver_tema_coherente(tema_ia, enunciado, explicacion, opciones, tema_por_defecto=""):
        texto_analisis = " ".join([enunciado, explicacion] + opciones).lower()
        tema_limpio = deduplicar_oraciones(tema_ia or "")
        tema_lower = tema_limpio.lower()

        pistas_estatut = [
            "estatut", "generalitat", "conseller", "parlament de catalunya",
            "síndic de greuges", "sindic de greuges", "consell de garanties",
            "decret llei", "competències exclusives", "competencies exclusives",
            "7 títols", "7 titols",
        ]
        pistas_constitucion = [
            "constitució espanyola", "constitución española", "cortes generales",
            "corts generals", "tribunal constitucional", "corona",
            "defensor del pueblo", "inviolabilitat del domicili", "llibertat ideològica",
            "10 títols", "10 titols",
        ]

        if "estatut" in tema_lower:
            return "Estatut d'Autonomia"
        if "constituci" in tema_lower:
            return "Constitució Espanyola"

        score_estatut = sum(1 for p in pistas_estatut if p in texto_analisis)
        score_const = sum(1 for p in pistas_constitucion if p in texto_analisis)

        if score_estatut > score_const and score_estatut >= 1:
            return "Estatut d'Autonomia"
        if score_const > score_estatut and score_const >= 1:
            return "Constitució Espanyola"

        if tema_limpio and not tema_limpio.lower().endswith(".pdf"):
            limpio = re.sub(r"[_]+", " ", tema_limpio).strip(" -–")
            return limpio[:52].rstrip() + "..." if len(limpio) > 55 else limpio

        base = tema_por_defecto[:-4] if tema_por_defecto.lower().endswith(".pdf") else tema_por_defecto
        base = re.sub(r"[_]+", " ", base).strip(" -–")
        return base[:52].rstrip() + "..." if len(base) > 55 else base

    def detectar_contradiccion_norma(tema_pregunta, enunciado, explicacion):
        enun_l = enunciado.lower()
        exp_l = explicacion.lower()
        tema_l = (tema_pregunta or "").lower()

        pregunta_ce = "constituci" in enun_l or "constitució espanyola" in tema_l
        explicacio_estatut = (
            "estatut" in exp_l
            or re.search(r"\b7\s+t[íi]tols\b", exp_l) is not None
        )
        if pregunta_ce and explicacio_estatut and "constitució espanyola" not in exp_l:
            return (
                "Atenció: aquesta pregunta sembla barrejar dades de l'Estatut d'Autonomia "
                "(7 títols + preliminar) amb una pregunta sobre la Constitució Espanyola (10 títols + preliminar)."
            )

        pregunta_estatut = "estatut" in enun_l or "estatut d'autonomia" in tema_l
        explicacio_ce = (
            "constitució espanyola" in exp_l
            or re.search(r"\b10\s+t[íi]tols\b", exp_l) is not None
        )
        if pregunta_estatut and explicacio_ce and "estatut" not in exp_l:
            return (
                "Atenció: aquesta pregunta sembla barrejar dades de la Constitució Espanyola "
                "(10 títols + preliminar) amb una pregunta sobre l'Estatut d'Autonomia (7 títols + preliminar)."
            )

        return ""

    def extraer_enunciados_para_evitar_repeticion(texto_test):
        enunciados = []
        for linea in texto_test.splitlines():
            m = re.match(r"^(?:###\s*\d+\.\s*|Pregunta\s+\d+\s*:\s*)(.+)$", linea.strip(), re.IGNORECASE)
            if m:
                enunciados.append(deduplicar_oraciones(m.group(1))[:120])
        return enunciados

    def normalizar_numeracion_test(texto_test):
        bloques = re.split(r"(?im)^Pregunta\s+\d+\s*:", texto_test.strip())
        enunciados = re.findall(r"(?im)^(Pregunta\s+\d+\s*:.*)", texto_test.strip())
        if not enunciados or len(bloques) <= 1:
            return texto_test.strip()

        salida = []
        for idx, cabecera in enumerate(enunciados, start=1):
            cuerpo = bloques[idx] if idx < len(bloques) else ""
            texto_preg = cabecera + cuerpo
            texto_preg = re.sub(
                r"(?im)^Pregunta\s+\d+\s*:",
                f"Pregunta {idx}:",
                texto_preg,
                count=1,
            )
            salida.append(texto_preg.strip())
        return "\n\n".join(salida)

    def mostrar_test_5_opciones(texto_test, key_prefijo, tema_por_defecto=""):
        bloques = re.split(r"(?im)^Pregunta\s+\d+\s*:", texto_test.strip())
        enunciados = re.findall(r"(?im)^(Pregunta\s+\d+\s*:.*)", texto_test.strip())

        if not enunciados or len(bloques) <= 1:
            st.markdown(texto_test)
            return

        preguntas_parseadas = []
        for idx, cabecera in enumerate(enunciados, start=1):
            cuerpo = bloques[idx] if idx < len(bloques) else ""
            texto_completo_preg = cabecera + cuerpo

            tema_match = re.search(
                r"(?im)^Tema\s*:\s*(.+)$",
                texto_completo_preg,
            )
            tema_ia = tema_match.group(1) if tema_match else ""

            resp_match = re.search(
                r"(?im)^Resposta\s+correcta\s*:\s*([A-E])\b.*$",
                texto_completo_preg,
            )
            correcta = resp_match.group(1).upper() if resp_match else None

            exp_match = re.search(
                r"(?im)^Explicaci[oó]\s*:\s*(.+)$",
                texto_completo_preg,
            )
            explicacion = deduplicar_oraciones(exp_match.group(1)) if exp_match else ""

            texto_limpio = re.sub(
                r"(?im)^(?:Tema|Resposta\s+correcta|Explicaci[oó])\s*:.*$",
                "",
                texto_completo_preg,
            ).strip()
            lineas = [l.strip() for l in texto_limpio.splitlines() if l.strip()]

            primera_linea = (
                re.sub(r"(?i)^Pregunta\s+\d+\s*:\s*", "", lineas[0]).strip()
                if lineas
                else ""
            )
            enunciado_limpio = deduplicar_oraciones(primera_linea) or f"Pregunta {idx}"
            opciones = []
            for l in lineas[1:]:
                if re.match(r"^[A-E][\)\.]\s+", l):
                    opciones.append(deduplicar_oraciones(l))
                elif not opciones and deduplicar_oraciones(l).lower() == enunciado_limpio.lower():
                    continue
                elif opciones:
                    opciones[-1] = deduplicar_oraciones(opciones[-1] + " " + l)

            tema_pregunta = resolver_tema_coherente(
                tema_ia,
                enunciado_limpio,
                explicacion,
                opciones,
                tema_por_defecto=tema_por_defecto,
            )
            aviso_contradiccion = detectar_contradiccion_norma(
                tema_pregunta,
                enunciado_limpio,
                explicacion,
            )

            preguntas_parseadas.append({
                "num": idx,
                "tema": tema_pregunta,
                "enunciado": enunciado_limpio,
                "opciones": opciones,
                "correcta": correcta,
                "explicacion": explicacion,
                "aviso_contradiccion": aviso_contradiccion,
            })

        aciertos = 0
        respondidas = 0

        for p in preguntas_parseadas:
            etiqueta_tema = f"`[{p['tema']}]` " if p["tema"] else ""
            st.markdown(f"### {p['num']}. {etiqueta_tema}{p['enunciado']}")
            if p["aviso_contradiccion"]:
                st.warning(p["aviso_contradiccion"])
            if p["opciones"]:
                eleccion = st.radio(
                    "Tria una opció:",
                    p["opciones"],
                    index=None,
                    key=f"{key_prefijo}_q_{p['num']}",
                    label_visibility="collapsed",
                )
                if eleccion is not None:
                    respondidas += 1
                    letra_elegida = eleccion[0].upper()
                    if p["correcta"]:
                        if letra_elegida == p["correcta"]:
                            aciertos += 1
                            msg_ok = f"Correcte ({p['correcta']})."
                            if p["explicacion"]:
                                msg_ok += f" {p['explicacion']}"
                            st.success(msg_ok)
                        else:
                            msg_ko = f"Incorrecte. La resposta correcta és la **{p['correcta']}**."
                            if p["explicacion"]:
                                msg_ko += f" {p['explicacion']}"
                            st.error(msg_ko)
            else:
                st.markdown("\n".join(p["opciones"]))

            if p["correcta"] or p["explicacion"]:
                with st.expander("Veure resposta correcta i explicació"):
                    if p["tema"]:
                        st.write(f"**Àmbit / Tema:** {p['tema']}")
                    if p["correcta"]:
                        st.write(f"**Resposta correcta:** {p['correcta']}")
                    if p["explicacion"]:
                        st.write(p["explicacion"])
            st.divider()

        if preguntas_parseadas:
            st.info(f"Progrés: **{respondidas}/{len(preguntas_parseadas)}** respostes | Encerts: **{aciertos}**")

    if "textos_pdfs_temario" not in st.session_state:
        st.session_state.textos_pdfs_temario = {}

    # Botó de sincronització manual per a la carpeta 'temarios'
    if st.button("🔄 Sincronitzar PDFs des de Supabase"):
        try:
            archivos_nube = supabase.storage.from_("temarios").list("temarios")

            contador = 0
            for archivo in archivos_nube:
                nombre_archivo = (
                    archivo.get("name")
                    if isinstance(archivo, dict)
                    else getattr(archivo, "name", None)
                )

                if nombre_archivo and nombre_archivo.endswith(".pdf"):
                    ruta_archivo = f"temarios/{nombre_archivo}"
                    pdf_bytes = supabase.storage.from_("temarios").download(ruta_archivo)
                    lector = pypdf.PdfReader(io.BytesIO(pdf_bytes))
                    texto_completo = ""
                    for pagina in lector.pages:
                        texto_extraido = pagina.extract_text()
                        if texto_extraido:
                            texto_completo += texto_extraido + "\n"
                    st.session_state.textos_pdfs_temario[nombre_archivo] = texto_completo
                    contador += 1

            if contador > 0:
                st.success(f"¡S'han carregat {contador} PDFs correctament des de la carpeta 'temarios'!")
                st.rerun()
            else:
                st.warning("No s'han trobat arxius PDF dins de la carpeta 'temarios'.")
        except Exception as e:
            st.error(f"Error en sincronitzar amb Supabase: {e}")

    docs = list(st.session_state.textos_pdfs_temario.keys())

    if not docs:
        st.warning("Puja PDFs a la Biblioteca o prem el botó de dalt per sincronitzar amb el núvol.")
    else:
        tema_sel = st.selectbox("Selecciona un document/tema:", docs)
        texto_entero = st.session_state.textos_pdfs_temario[tema_sel]
        st.caption(f"Longitud extreta del PDF: {len(texto_entero):,} caràcters")

        key_vistas = f"preguntas_vistas_{tema_sel}"
        if key_vistas not in st.session_state:
            st.session_state[key_vistas] = []

        col_a, col_b = st.columns([3, 1])
        with col_a:
            num_preguntas = st.slider("Nombre total de preguntes:", 5, 20, 10)
            num_partes = st.slider("Parts del PDF a cobrir (menys parts = menys peticions):", 1, 4, 2)
        with col_b:
            st.write("")
            st.write("")
            if st.button("🧹 Netejar historial"):
                st.session_state[key_vistas] = []
                st.toast("Historial de preguntes netejat per a aquest tema.")

        if st.button("🚀 Generar Test del Tema"):
            trozos = dividir_en_trozos(texto_entero, n_trozos=num_partes, max_por_trozo=12000, variacion=True)
            if not trozos:
                st.error("El PDF seleccionat no té text extraïble.")
            else:
                t_inicio = time.time()
                preguntas_por_parte = max(1, num_preguntas // len(trozos))
                resto = num_preguntas % len(trozos)
                test_acumulado = []
                evitar_lista = st.session_state[key_vistas][-25:]
                evitar_texto = (
                    "NO repeteixis ni reformulis preguntes sobre aquests enunciats ja fets:\n- "
                    + "\n- ".join(evitar_lista)
                    + "\n\n"
                    if evitar_lista
                    else ""
                )

                barra = st.progress(0, text="Preparant generació del test...")
                try:
                    contador_preg = 1
                    for idx, (num_parte, fragmento) in enumerate(trozos):
                        n_q = preguntas_por_parte + (1 if idx < resto else 0)
                        if n_q <= 0:
                            continue
                        barra.progress(
                            int((idx / len(trozos)) * 100),
                            text=f"Generant preguntes de la part {num_parte}/{len(trozos)}...",
                        )
                        prompt = (
                            f"Basat ESTRICTAMENT i ÚNICAMENT en el fragment del document '{tema_sel}' que tens a sota, "
                            f"genera exactament {n_q} preguntes tipus test en català, numerades a partir de la pregunta {contador_preg}. "
                            f"REGLES OBLIGATÒRIES PER EVITAR CONFUSIONS ENTRE NORMES:\n"
                            f"1) Recorda que la Constitució Espanyola té 10 títols més el Títol Preliminar, i l'Estatut d'Autonomia de Catalunya té 7 títols més el Títol Preliminar. Mai barregis dades d'una norma dins d'una pregunta o explicació de l'altra.\n"
                            f"2) La línia 'Resposta correcta:' ha d'indicar la lletra d'una opció que sigui REALMENT certa segons el fragment i la norma indicada a 'Tema:'.\n"
                            f"3) Escriu cada pregunta i cada frase UNA SOLA VEGADA (mai repeteixis frases seguides).\n"
                            f"4) No escriguis cap introducció ni comentari inicial.\n"
                            f"{evitar_texto}"
                            f"Per a cada pregunta, segueix EXACTAMENT aquest format:\n"
                            f"Pregunta X: [enunciat net, indicant clarament de quina norma o apartat tracta]\n"
                            f"Tema: [Constitució Espanyola / Estatut d'Autonomia / bloc concret]\n"
                            f"A) [opció A]\n"
                            f"B) [opció B]\n"
                            f"C) [opció C]\n"
                            f"D) [opció D]\n"
                            f"E) [opció E]\n"
                            f"Resposta correcta: [només la lletra A, B, C, D o E]\n"
                            f"Explicació: [justificació breu i coherent amb la norma i el fragment]\n\n"
                            f"Fragment:\n{fragmento}"
                        )
                        resp = generar_con_reintento(prompt)
                        if resp is not None:
                            texto_resp = resp.text if hasattr(resp, "text") else str(resp)
                            test_acumulado.append(texto_resp.strip())
                            st.session_state[key_vistas].extend(
                                extraer_enunciados_para_evitar_repeticion(texto_resp)
                            )
                            contador_preg += n_q

                    barra.progress(100, text="Test completat!")
                    t_total = round(time.time() - t_inicio, 1)

                    if test_acumulado:
                        st.session_state[f"test_{tema_sel}"] = normalizar_numeracion_test(
                            "\n\n".join(test_acumulado)
                        )
                        st.success(f"Test generat cobrint {len(trozos)} parts en {t_total} s.")
                except Exception as e:
                    if test_acumulado:
                        st.session_state[f"test_{tema_sel}"] = normalizar_numeracion_test(
                            "\n\n".join(test_acumulado)
                        )
                        st.warning(f"S'ha generat un test parcial abans d'un error temporal del servidor: {e}")
                    else:
                        st.error(f"Error en generar el test: {e}")

        key_test = f"test_{tema_sel}"
        if key_test in st.session_state:
            mostrar_test_5_opciones(st.session_state[key_test], key_test, tema_por_defecto=tema_sel)
# ------------------------------------------------------------------------------
# 4. PREGUNTES DE REPÀS
# ------------------------------------------------------------------------------
elif opcion == "💡 Preguntes de Repàs":
    st.header("💡 Preguntes de Repàs Ràpid")
    modo = st.radio("Mode:", ["🎯 Repàs dels meus Errors", "🎲 Repàs Aleatori"])
    
    if "Errors" in modo or "Fallos" in modo:
        if not st.session_state.banco_fallos: 
            st.info("No hi ha errors registrats encara.")
        else:
            st.success(f"Tens {len(st.session_state.banco_fallos)} preguntes guardades dels teus errors anteriors.")
            if st.button("🚀 Carregar Repàs dels Meus Errors"):
                texto_banco_local = ""
                for i, f in enumerate(st.session_state.banco_fallos, 1):
                    texto_banco_local += f"\nPregunta {i}: {f.get('enunciado')}\n"
                    for opcion_letra in ['A', 'B', 'C', 'D']:
                        if f.get(opcion_letra):
                            texto_banco_local += f"- {opcion_letra}) {f[opcion_letra]}\n"
                    texto_banco_local += f"Resposta Correcta: {f.get('correcta')}\n"
                
                st.session_state.repaso_fallos_activo = texto_banco_local

            if "repaso_fallos_activo" in st.session_state:
                renderizar_test_interactivo(st.session_state.repaso_fallos_activo, "repaso_fallos", nombre_tema="Repàs dels Meus Errors")
                
    else:
        if st.button("🚀 Generar Repàs Aleatori"):
            resp = generar_con_reintento("Genera 10 preguntes de repàs general tipus test per a Bombers. RESPON EN CATALÀ.")
            if resp: 
                st.session_state.repaso_aleatorio = resp.text
        if "repaso_aleatorio" in st.session_state:
            renderizar_test_interactivo(st.session_state.repaso_aleatorio, "repaso_rand", nombre_tema="Repàs Aleatori")
# ------------------------------------------------------------------------------
# 5. PREPARACIÓ FÍSICA (ESTIL HEVY INTEGRAT)
# ------------------------------------------------------------------------------
elif "Preparación Física" in opcion or "Preparació Física" in opcion:
    st.header("🏋️‍♂️ Preparación Física & Progreso")
    
    # Assegurar variables per evitar fallades en blanc
    if "mis_rutinas" not in st.session_state:
        st.session_state.mis_rutinas = {}
    if "historial_marcas" not in st.session_state:
        st.session_state.historial_marcas = []
    if "historial_carreras" not in st.session_state:
        st.session_state.historial_carreras = []
    
    lista_ej_disponibles = globals().get("LISTA_EJERCICIOS_HEAVY", ["Press Banca", "Dominades", "Sentadilla", "Peso Muerto", "Cursa"])

    t1, t2, t3, t4 = st.tabs(["🏋️‍♂️ Entrenar Rutina", "➕ Crear / Gestionar Rutinas", "📈 Gráficas de Progreso", "🏃‍♂️ Entrenamientos de Carrera"])
    
    with t1:
        if not st.session_state.mis_rutinas:
            st.info("No tienes ninguna rutina creada todavía. Ve a la pestaña 'Crear / Gestionar Rutinas' para añadir una.")
        else:
            rutina_sel = st.selectbox("Selecciona tu rutina de hoy:", list(st.session_state.mis_rutinas.keys()), key="select_rutina_hoy")
            fecha_entreno = st.date_input("Fecha del entrenamiento:", value=datetime.date.today(), key="fecha_entreno_hoy")
            
            st.markdown(f"### Ejercicios de: {rutina_sel}")
            ejercicios_rutina = st.session_state.mis_rutinas[rutina_sel]
            
            nuevos_registros = []
            
            for ej in ejercicios_rutina:
                st.markdown(f"#### 🔹 {ej}")
                num_series = st.number_input(f"Número de series para {ej}:", 1, 6, 3, key=f"ns_{ej}")
                
                for s in range(1, int(num_series) + 1):
                    peso_anterior_s = 0.0
                    reps_anterior_s = 10
                    if st.session_state.historial_marcas:
                        df_h = pd.DataFrame(st.session_state.historial_marcas)
                        if "Ejercicio" in df_h.columns and "Serie" in df_h.columns:
                            df_ej = df_h[(df_h["Ejercicio"] == ej) & (df_h["Serie"] == s)]
                            if not df_ej.empty:
                                ultimo_reg_s = df_ej.iloc[-1]
                                peso_anterior_s = float(ultimo_reg_s.get("Peso (kg)", 0.0))
                                reps_anterior_s = int(ultimo_reg_s.get("Reps", 10))
                            else:
                                df_ej_gen = df_h[df_h["Ejercicio"] == ej]
                                if not df_ej_gen.empty:
                                    ultimo_reg_gen = df_ej_gen.iloc[-1]
                                    peso_anterior_s = float(ultimo_reg_gen.get("Peso (kg)", 0.0))
                                    reps_anterior_s = int(ultimo_reg_gen.get("Reps", 10))

                    col_prev, col_s1, col_s2, col_s3 = st.columns([1.2, 0.8, 1, 1])
                    
                    with col_prev:
                        if peso_anterior_s > 0:
                            st.markdown(f"🕒 *Ant: {peso_anterior_s}kg × {reps_anterior_s}r*")
                        else:
                            st.markdown("🕒 *Ant: Sin datos*")
                            
                    with col_s1: st.text(f"Serie {s}")
                    with col_s2: 
                        peso_s = st.number_input(f"Peso (kg) - {ej} S{s}", min_value=0.0, value=peso_anterior_s, step=0.5, key=f"peso_{ej}_{s}")
                    with col_s3: 
                        reps_s = st.number_input(f"Reps - {ej} S{s}", min_value=1, max_value=100, value=reps_anterior_s, step=1, key=f"reps_{ej}_{s}")
                    
                    if peso_anterior_s > 0 and (peso_s > peso_anterior_s or (peso_s == peso_anterior_s and reps_s > reps_anterior_s)):
                        st.success(f"🏆 ¡Récord superado en {ej} (Serie {s})! 🥇")
                    
                    nuevos_registros.append({
                        "Fecha": str(fecha_entreno),
                        "Rutina": rutina_sel,
                        "Ejercicio": ej,
                        "Serie": s,
                        "Peso (kg)": peso_s,
                        "Reps": reps_s
                    })
                st.markdown("---")
            
            if st.button("💾 Guardar Entrenamiento y Actualizar Progreso", key="btn_guardar_entreno_fuerza"):
                st.session_state.historial_marcas.extend(nuevos_registros)
                if "guardar_marcas_nube" in globals():
                    guardar_marcas_nube()
                st.success("🎉 ¡Entrenamiento guardado con éxito en la nube!")

    with t2:
        st.subheader("Crea y gestiona tus rutinas de entrenamiento")
        
        if "editando_rutina" not in st.session_state:
            st.session_state.editando_rutina = None
        if "form_nombre_rutina" not in st.session_state:
            st.session_state.form_nombre_rutina = ""
        if "form_ejs_rutina" not in st.session_state:
            st.session_state.form_ejs_rutina = []

        rutina_en_edicion = st.session_state.editando_rutina

        if rutina_en_edicion:
            st.info(f"✏️ Estás editando la rutina: **{rutina_en_edicion}**.")

        nombre_nueva_rutina = st.text_input("Nombre de la rutina:", value=st.session_state.form_nombre_rutina, key="input_nombre_rutina_t2")
        lista_ejercicios = st.multiselect("Selecciona o deselecciona ejercicios:", lista_ej_disponibles, default=st.session_state.form_ejs_rutina, key="multiselect_ejercicios_t2")
        
        col_b1, col_b2 = st.columns([0.8, 0.2])
        with col_b1:
            btn_texto = "💾 Guardar Cambios de la Rutina" if rutina_en_edicion else "➕ Guardar Nueva Rutina"
            if st.button(btn_texto, key="btn_guardar_rutina_accion_t2"):
                if nombre_nueva_rutina and lista_ejercicios:
                    if rutina_en_edicion and rutina_en_edicion != nombre_nueva_rutina:
                        if rutina_en_edicion in st.session_state.mis_rutinas:
                            del st.session_state.mis_rutinas[rutina_en_edicion]

                    st.session_state.mis_rutinas[nombre_nueva_rutina] = lista_ejercicios
                    st.session_state.editando_rutina = None
                    st.session_state.form_nombre_rutina = ""
                    st.session_state.form_ejs_rutina = []
                    st.success(f"¡Rutina '{nombre_nueva_rutina}' guardada con éxito!")
                    st.rerun()
                else:
                    st.warning("Introduce un nombre y selecciona al menos un ejercicio.")
        
        with col_b2:
            if rutina_en_edicion:
                if st.button("❌ Cancelar", key="cancelar_edicion_rutina_t2"):
                    st.session_state.editando_rutina = None
                    st.session_state.form_nombre_rutina = ""
                    st.session_state.form_ejs_rutina = []
                    st.rerun()

        if st.session_state.mis_rutinas:
            st.markdown("---")
            st.markdown("### TUS RUTINAS ACTUALES:")
            for i, r_nombre in enumerate(list(st.session_state.mis_rutinas.keys())):
                r_ejs = st.session_state.mis_rutinas[r_nombre]
                c_r1, c_r2, c_r3 = st.columns([0.65, 0.17, 0.18])
                with c_r1: st.write(f"• **{r_nombre}**: {', '.join(r_ejs)}")
                with c_r2:
                    if st.button("✏️", key=f"edit_rutina_idx_{i}"):
                        st.session_state.editando_rutina = r_nombre
                        st.session_state.form_nombre_rutina = r_nombre
                        st.session_state.form_ejs_rutina = r_ejs
                        st.rerun()
                with c_r3:
                    if st.button("🗑️", key=f"del_rutina_idx_{i}"):
                        if r_nombre in st.session_state.mis_rutinas:
                            del st.session_state.mis_rutinas[r_nombre]
                        st.rerun()

    with t3:
        st.subheader("📈 Gráficas de Progreso")
        tipo_progreso = st.radio("Selecciona el tipo de progreso a visualizar:", ["🏋️‍♂️ Fuerza (Gym)", "🏃‍♂️ Carrera"], horizontal=True, key="radio_tipo_progreso")
        
        if "Fuerza" in tipo_progreso:
            if st.session_state.historial_marcas and st.session_state.mis_rutinas:
                df_marcas = pd.DataFrame(st.session_state.historial_marcas)
                rutina_grafico = st.selectbox("Selecciona la rutina para ver el desglose de sus ejercicios:", list(st.session_state.mis_rutinas.keys()), key="select_rutina_grafico")
                if rutina_grafico:
                    for ej in st.session_state.mis_rutinas[rutina_grafico]:
                        st.markdown(f"#### 📊 {ej}")
                        df_filtrado = df_marcas[df_marcas["Ejercicio"] == ej]
                        if not df_filtrado.empty:
                            max_peso = df_filtrado["Peso (kg)"].max()
                            st.metric(label=f"🏆 Récord Personal (PR) en {ej}", value=f"{max_peso} kg")
                            st.line_chart(df_filtrado.set_index("Fecha")[["Peso (kg)"]])
                        else:
                            st.info(f"Todavía no hay registros guardados para {ej}.")
            else:
                st.info("Todavía no hay registros de entrenamientos de fuerza o rutinas guardadas.")
        else:
            if st.session_state.historial_carreras:
                df_carreras = pd.DataFrame(st.session_state.historial_carreras)
                st.markdown("#### 📊 Evolución de Kilómetros por Sesión")
                st.line_chart(df_carreras.set_index("Fecha")[["Kilómetros (km)"]])
                st.markdown("#### 📋 Historial Completo de Carrera")
                st.dataframe(df_carreras, use_container_width=True)
            else:
                st.info("Todavía no hay registros de entrenamientos de carrera guardados.")

    with t4:
        st.subheader("🏃‍♂️ Registrar Entrenamiento de Carrera")
        fecha_carrera = st.date_input("Fecha de la carrera:", value=datetime.date.today(), key="fecha_carrera_input_t4")
        col_c1, col_c2 = st.columns(2)
        with col_c1:
            tipo_carrera = st.text_input("Tipo de entreno / Nombre (ej: Series 400m, Rodaje Suave):", value="Rodaje Suave", key="input_tipo_carrera_t4")
            n_series = st.number_input("Cantidad de series (0 si es continuo):", min_value=0, step=1, value=0, key="input_n_series_t4")
            km_totales = st.number_input("Kilómetros totales (km):", min_value=0.0, step=0.1, value=5.0, key="input_km_totales_t4")
        with col_c2:
            tiempo_total = st.text_input("Tiempo total (ej: 25:00):", value="25:00", key="input_tiempo_total_t4")
            ritmo_medio = st.text_input("Ritmo medio (ej: 4:30 min/km):", value="5:00", key="input_ritmo_medio_t4")

        if st.button("💾 Guardar Entrenamiento de Carrera y Progreso", key="btn_guardar_carrera_t4"):
            st.session_state.historial_carreras.append({
                "Fecha": str(fecha_carrera), "Entreno": tipo_carrera, "Series": n_series,
                "Kilómetros (km)": km_totales, "Tiempo": tiempo_total, "Ritmo": ritmo_medio
            })
            if "guardar_carreras_nube" in globals():
                guardar_carreras_nube()
            st.success("🎉 ¡Entrenamiento de carrera guardado y añadido al progreso con éxito!")

    # ------------------------------------------------------------------------------
    # REGISTRE DE LES NOVES PROVES FÍSIQUES - BOMBERS GENERALITAT
    # ------------------------------------------------------------------------------
    st.markdown("---")
    st.markdown("### 🚒 Simulacre de les Noves Proves Oficials")
    tipo_prueba_oficial = st.selectbox("Selecciona la prova oficial a registrar:", [
        "1. Intervenció Estructural (Circuit)",
        "2. Intervenció Forestal (Rectes + Slam Ball)",
        "3. Prova Aquàtica / Rescat (6 fases)"
    ], key="select_prova_oficial_bombers")

    fecha_oficial = st.date_input("Data del simulacre:", value=datetime.date.today(), key="fecha_simulacre_oficial_bombers")

    if "1. Intervenció Estructural" in tipo_prueba_oficial:
        st.info("Circuit continu: Transport de discos, Step-Up, kettlebells, arrossegament/empenta de trineu, obstacle, maniquí i esprint.")
        c1, c2 = st.columns(2)
        with c1: temps_estructural = st.text_input("Temps total empleat (ej: 03:45):", value="03:45", key="t_est")
        with c2: penalitzacions_est = st.number_input("Segons de penalització (errors):", min_value=0, step=1, value=0, key="p_est")
        
        if st.button("💾 Guardar Registre Estructural", key="btn_est"):
            reg_est = {"Data": str(fecha_oficial), "Prova": "Intervenció Estructural", "Temps/Marca": temps_estructural, "Penalització (s)": penalitzacions_est}
            if "historial_proves_oficials" not in st.session_state: st.session_state.historial_proves_oficials = []
            st.session_state.historial_proves_oficials.append(reg_est)
            st.success("🎉 ¡Simulacre estructural guardat correctament!")

    elif "2. Intervenció Forestal" in tipo_prueba_oficial:
        st.info("Prova progressiva: Alterna desplaçaments de 20m amb llançaments de Slam Ball per blocs (8, 10 o 12 rectes).")
        f1, f2 = st.columns(2)
        with f1: bloc_assolit = st.selectbox("Últim bloc completat:", ["Bloc 1 (8 rectes + 16 Slam Ball)", "Bloc 2 (10 rectes + 20 Slam Ball)", "Bloc 3 (12 rectes + 24 Slam Ball)"], key="b_for")
        with f2: temps_forestal = st.text_input("Temps total (ej: 02:30):", value="02:30", key="t_for")
            
        if st.button("💾 Guardar Registre Forestal", key="btn_for"):
            reg_for = {"Data": str(fecha_oficial), "Prova": f"Intervenció Forestal - {bloc_assolit}", "Temps/Marca": temps_forestal, "Penalització (s)": 0}
            if "historial_proves_oficials" not in st.session_state: st.session_state.historial_proves_oficials = []
            st.session_state.historial_proves_oficials.append(reg_for)
            st.success("🎉 ¡Simulacre forestal guardat correctament!")

    else:
        st.info("Prova Aquàtica de Rescat: Entrada, 15m apnea, 30s flotació, crol lliure, crol de salvament i remolc de maniquí (6 fases consecutives).")
        a1, a2 = st.columns(2)
        with a1: temps_aigua = st.text_input("Temps total de la prova aquàtica (ej: 01:55):", value="01:55", key="t_aq")
        with a2: fase_fallida = st.selectbox("Fase amb més dificultat o error:", ["Cap (Completat)", "Fase 1: Entrada", "Fase 2: Apnea 15m", "Fase 3: Flotació 30s", "Fase 4: Crol lliure", "Fase 5: Crol salvament", "Fase 6: Remolc maniquí"], key="f_aq")

        if st.button("💾 Guardar Registre Aquàtic", key="btn_aq"):
            reg_aq = {"Data": str(fecha_oficial), "Prova": f"Aquàtica (Incidència: {fase_fallida})", "Temps/Marca": temps_aigua, "Penalització (s)": 0}
            if "historial_proves_oficials" not in st.session_state: st.session_state.historial_proves_oficials = []
            st.session_state.historial_proves_oficials.append(reg_aq)
            st.success("🎉 ¡Registre aquàtic guardat correctament!")

    if st.session_state.get("historial_proves_oficials"):
        st.markdown("---")
        st.markdown("### 📋 Historial de Simulacres de las Nuevas Pruebas")
        st.dataframe(pd.DataFrame(st.session_state.historial_proves_oficials), use_container_width=True)

# ------------------------------------------------------------------------------
# 6. PLA D'ESTUDI (FLEXIBLE I AMB CASILLES)
# ------------------------------------------------------------------------------
elif "6." in opcion_str or "Pla" in opcion_str or "Plan" in opcion_str:
    st.header("📅 Planificador Estratègic d'Estudi")
    st.write("Planificació teòrica per sessions i tasques. Marca les caselles a mesura que completis l'estudi.")
    
    col_ps1, _ = st.columns(2)
    with col_ps1:
        st.slider("Hores estimades per sessió/setmana:", 5, 50, 20, 5, key="slider_horas_estudio")

    pla_por_defecto = [
        {"semana": "1: Marc constitucional", "objetivo": "Inici flexible.", "sesiones": [
            {"titulo": "Sessió 1", "tareas": ["Tema 01: Constitució, Estatut i Administració - 3h lectura + 1h test"]},
            {"titulo": "Sessió 2", "tareas": ["Tema 01: Constitució, Estatut i Administració - 3h esquemes + 1h test"]}
        ]},
        {"semana": "2: Legislació específica", "objetivo": "Bloc normatiu.", "sesiones": [
            {"titulo": "Sessió 3", "tareas": ["Tema 02: Funció pública i règim disciplinari - 3h lectura + 1h test"]},
            {"titulo": "Sessió 4", "tareas": ["Tema 02: Funció pública i règim disciplinari - 3h profundització + 1h test"]},
            {"titulo": "Sessió 5", "tareas": ["Tema 03: Prevenció de Riscos Laborals (Llei 31/1995) - 3h estudi + 1h test"]},
            {"titulo": "Sessió 6", "tareas": ["Tema 04: Llei 19/2020 d'igualtat i no discriminació - 3h lectura + 1h test"]},
            {"titulo": "Sessió 7", "tareas": ["Tema 05: Llei 17/2015 d'igualtat efectiva - 3h esquemes + 1h test"]}
        ]},
        {"semana": "3: Fons de Física, Química i Foc", "objetivo": "Ciències aplicades.", "sesiones": [
            {"titulo": "Sessió 8", "tareas": ["Tema 06: Llei 5/1994 Bombers i Protecció Civil - 3h lectura + 1h test"]},
            {"titulo": "Sessió 9", "tareas": ["Tema 06: Llei 5/1994 Bombers i Protecció Civil - 3h consolidació + 1h test"]},
            {"titulo": "Sessió 10", "tareas": ["Tema 07: Decrets de guàrdia i estructura Interior - 3h estudi + 1h test"]},
            {"titulo": "Sessió 11", "tareas": ["Tema 08: Teoria del Fuego - 3h lectura + 1h test"]},
            {"titulo": "Sessió 12", "tareas": ["Tema 09: Física fonamental - 3h conceptes + 1h test"]}
        ]},
        {"semana": "4: Hidràulica, Electricitat i Química", "objetivo": "Instal·lacions i física.", "sesiones": [
            {"titulo": "Sessió 13", "tareas": ["Tema 09: Física - 3h resolució problemes + 1h test"]},
            {"titulo": "Sessió 14", "tareas": ["Tema 10: Química bàsica i reaccions - 3h lectura + 1h test"]},
            {"titulo": "Sessió 15", "tareas": ["Tema 10: Química - 3h productes perillosos + 1h test"]},
            {"titulo": "Sessió 16", "tareas": ["Tema 11: Electricitat - 3h esquemes + 1h test"]},
            {"titulo": "Sessió 17", "tareas": ["Tema 12: Instal·lacions en edificació - 3h estudi + 1h test"]}
        ]},
        {"semana": "5: Construcció, Vehicles i Parcs", "objetivo": "Sistemes i parcs.", "sesiones": [
            {"titulo": "Sessió 18", "tareas": ["Tema 13: Hidràulica i Bombes - 3h hidroestàtica + 1h test"]},
            {"titulo": "Sessió 19", "tareas": ["Tema 13: Hidràulica i Bombas - 3h hidrodinàmica + 1h test"]},
            {"titulo": "Sessió 20", "tareas": ["Tema 14: Cartografia i Orientació - 3h mapes + 1h test"]},
            {"titulo": "Sessió 21", "tareas": ["Tema 15: Construcció i estructures - 3h anàlisi + 1h test"]},
            {"titulo": "Sessió 22", "tareas": ["Tema 16: Assistències tècniques bàsiques - 3h procediments + 1h test"]}
        ]},
        {"semana": "6: EPIs, Operativitat i Comunicacions", "objetivo": "Gestió operativa.", "sesiones": [
            {"titulo": "Sessió 23", "tareas": ["Tema 17: Comunicacions per ràdio - 3h protocols + 1h test"]},
            {"titulo": "Sessió 24", "tareas": ["Tema 18: Vehicles d'emergència - 3h tipologies + 1h test"]},
            {"titulo": "Sessió 25", "tareas": ["Tema 19: Conducció i mecànica d'emergència - 3h estudi + 1h test"]},
            {"titulo": "Sessió 26", "tareas": ["Tema 20: EPIs i Equips de Respiració Autònoma - 3h estudi + 1h test"]},
            {"titulo": "Sessió 27", "tareas": ["Tema 21: Gestió d'emergències i Protecció Civil - 3h lectura + 1h test"]}
        ]},
        {"semana": "7: Incendis Forestals i Estructurals", "objetivo": "Extinció.", "sesiones": [
            {"titulo": "Sessió 28", "tareas": ["Tema 22: Sistema de Mando (SMA) - 3h anàlisi + 1h test"]},
            {"titulo": "Sessió 29", "tareas": ["Tema 23: Prevenció bàsica d'incendis - 3h normativa + 1h test"]},
            {"titulo": "Sessió 30", "tareas": ["Tema 24: Incendis estructurals - 3h tàctica + 1h test"]},
            {"titulo": "Sessió 31", "tareas": ["Tema 24: Incendis estructurals - 3h hidràulica d'incendis + 1h test"]},
            {"titulo": "Sessió 32", "tareas": ["Tema 25: Incendis forestals - 3h comportament i extinció + 1h test"]}
        ]},
        {"semana": "8: Sanitària, NRBQ i Riscos", "objetivo": "Rescats i salut.", "sesiones": [
            {"titulo": "Sessió 33", "tareas": ["Tema 26: Prevenció incendis varis - 3h lectura + 1h test"]},
            {"titulo": "Sessió 34", "tareas": ["Tema 27: Riscos NRBQ - 3h zonificació i identificació + 1h test"]},
            {"titulo": "Sessió 35", "tareas": ["Tema 27: Riscos NRBQ - 3h descontaminació + 1h test"]},
            {"titulo": "Sessió 36", "tareas": ["Tema 28: Asistencia sanitaria - 3h SVB i anatomia + 1h test"]},
            {"titulo": "Sessió 37", "tareas": ["Tema 28: Asistencia sanitaria - 3h trauma i urgències + 1h test"]}
        ]},
        {"semana": "9: Rescats i Accidents de Trànsit", "objetivo": "Rescats complexos.", "sesiones": [
            {"titulo": "Sessió 38", "tareas": ["Tema 29: Múltiples víctimes i triatge - 3h organització + 1h test"]},
            {"titulo": "Sessió 39", "tareas": ["Tema 30: Estructures col·lapsades - 3h apuntalaments + 1h test"]},
            {"titulo": "Sessió 40", "tareas": ["Tema 31: Rescat al medi natural - 3h tècniques terrestres + 1h test"]},
            {"titulo": "Sessió 41", "tareas": ["Tema 32: Accidents de trànsit - 3h excarceració + 1h test"]},
            {"titulo": "Sessió 42", "tareas": ["Tema 33: Rescat urbà (altura i espais confinats) - 3h estudi + 1h test"]}
        ]},
        {"semana": "10: Repàs Final", "objetivo": "Consolidació.", "sesiones": [
            {"titulo": "Sessió 43", "tareas": ["Tema 34: Inundacions i rescat aquàtic - 3h dinàmiques + 1h test"]},
            {"titulo": "Sessió 44", "tareas": ["Tema 28: Asistencia sanitaria - 3h repàs algoritmes + 1h test"]},
            {"titulo": "Sessió 45", "tareas": ["Tema 13: Hidràulica - 3h repàs càlculs i fórmules + 1h test"]}
        ]}
    ]

    if st.button("🚀 Reiniciar / Regenerar Pla d'Estudi amb Caselles"):
        st.session_state.plan_estudio_json = pla_por_defecto
        guardar_plan_nube()
        st.success("Pla d'estudi actualitzat!")
        st.rerun()

    if "plan_estudio_json" not in st.session_state or not st.session_state.plan_estudio_json:
        st.session_state.plan_estudio_json = pla_por_defecto

    st.markdown("---")
    st.subheader("📋 El teu Pla d'Estudi (Caselles de Progrés)")
    
    if "progreso_estudio" not in st.session_state:
        st.session_state.progreso_estudio = {}

    for sem in st.session_state.plan_estudio_json:
        bloque_titulo = sem.get('semana', 'Bloc')
        bloque_objetivo = sem.get('objetivo', '')
        
        with st.expander(f"Bloc {bloque_titulo}: {bloque_objetivo}", expanded=False):
            elementos = sem.get('sesiones', []) or sem.get('dias', [])
            
            for elem in elementos:
                elem_titulo = elem.get('titulo') or elem.get('dia') or 'Sessió'
                st.markdown(f"**📌 {elem_titulo}**")
                
                for t_idx, tarea in enumerate(elem.get('tareas', [])):
                    key_check = f"chk_sem_{bloque_titulo}_{elem_titulo}_{t_idx}"
                    if key_check not in st.session_state:
                        st.session_state[key_check] = st.session_state.progreso_estudio.get(key_check, False)

                    def actualizar_checkbox(k=key_check):
                        st.session_state.progreso_estudio[k] = st.session_state[k]
                        guardar_plan_nube()

                    st.checkbox(tarea, key=key_check, on_change=actualizar_checkbox)
                st.markdown("")
# ------------------------------------------------------------------------------
# 8. ESQUEMES I TAULES TÈCNIQUES
# ------------------------------------------------------------------------------
elif "8." in opcion_str or "Esquemas" in opcion_str or "Esquemes" in opcion_str:
    st.header("📄 Generador de Material Sintètic")
    docs = list(st.session_state.textos_pdfs_temario.keys())
    if not docs: 
        st.warning("Puja PDFs primer a la biblioteca.")
    else:
        ts = st.selectbox("Tema:", docs)
        tipo = st.selectbox("Format:", ["Maquetat Mnemotècnic", "Taula Comparativa", "Resum Executiu"])
        if st.button("Generar Esquema"):
            resp = generar_con_reintento(f"Genera un recurs tipus '{tipo}' enfocat a oposicions de Bombers basat en: {st.session_state.textos_pdfs_temario[ts][:12000]}. RESPON EN CATALÀ.")
            if resp: 
                st.markdown(resp.text)


# ------------------------------------------------------------------------------
# 9. EXÀMENS OFICIALS
# ------------------------------------------------------------------------------
elif "9." in opcion_str or "Exámenes" in opcion_str or "Exàmens" in opcion_str:
    st.header("🏛️ Simulador Exàmens Oficials (Núvol)")
    oficiales = st.file_uploader("Puja exàmens oficials anteriors:", type=["pdf"], accept_multiple_files=True, key="up_oficiales")
    if oficiales and supabase:
        for arch in oficiales:
            nombre_limpio_of = limpiar_nombre_archivo(arch.name)
            if nombre_limpio_of not in st.session_state.textos_pdfs_oficiales:
                try:
                    supabase.storage.from_("temarios").upload(f"oficiales/{nombre_limpio_of}", arch.getvalue(), {"content-type": "application/pdf", "upsert": "true"})
                    arch.seek(0)
                    txt = "".join([p.extract_text() + "\n" for p in pypdf.PdfReader(arch).pages if p.extract_text()])
                    if txt.strip(): 
                        st.session_state.textos_pdfs_oficiales[nombre_limpio_of] = txt
                except Exception as e: 
                    st.error(f"Error: {e}")
    
    docs_oficiales = list(st.session_state.textos_pdfs_oficiales.keys())
    if docs_oficiales:
        st.success(f"Hi ha {len(docs_oficiales)} document(s) oficial(s) carregat(s) a la base.")
        
        st.markdown("---")
        st.subheader("⚙️ Configuració del Test / Simulacre")
        c1, c2 = st.columns(2)
        with c1: 
            num_preg_of = st.slider("Nombre de preguntes:", 10, 100, 25, 5, key="slider_num_oficiales")
        with c2: 
            tiempo_lim_of = st.slider("Temps límit (minuts):", 15, 180, 45, 15, key="slider_tiempo_oficiales")
        
        modo_gen_of = st.radio(
            "Selecciona el mode d'examen oficial:",
            ["Simulacre Mixt (Tots els exàmens)", "Test Específic per Temari Oficial"],
            horizontal=True
        )

        if modo_gen_of == "Simulacre Mixt (Tots els exàmens)":
            if st.button("🚀 Generar Simulacre Oficial Mixt"):
                if verificar_cliente():
                    texto_oficiales_acumulado = obtener_texto_acumulado_oficiales()
                    prompt_oficial = (
                        f"Actua com un tribunal d'oposició de Bombers de la Generalitat. "
                        f"Genera un simulacre d'examen oficial de {num_preg_of} preguntes tipus test amb 4 opcions (A, B, C, D) "
                        f"basades estrictament en els següents exàmens oficials i RESPON EN CATALÀ:\n\n{texto_oficiales_acumulado[:15000]}"
                    )
                    with st.spinner("Generant simulacre mixt..."):
                        resp = generar_con_reintento(prompt_oficial)
                        if resp: 
                            st.session_state.sim_of_activo = resp.text
                            st.success("¡Simulacre oficial generat amb èxit!")

        else:
            tema_oficial_elegido = st.selectbox(
                "Selecciona el temari corresponent de la biblioteca:",
                ["Física i Hidràulica", "Química i Foc", "Legislació", "Mecànica i Vehicles", "Construcció i Edificació", "Sanitària / Primers Auxilis", "General / Diversos"]
            )
            
            if st.button("🚀 Generar Test Oficial per Temari"):
                if verificar_cliente():
                    texto_oficiales_acumulado = obtener_texto_acumulado_oficiales()
                    prompt_oficial_tema = (
                        f"Actua com un tribunal d'oposició de Bombers de la Generalitat. "
                        f"Genera un test oficial de {num_preg_of} preguntes tipus test (A, B, C, D) sobre el tema '{tema_oficial_elegido}' "
                        f"basat en els següents documents i RESPON EN CATALÀ:\n{texto_oficiales_acumulado[:15000]}"
                    )
                    with st.spinner(f"Generant test de '{tema_oficial_elegido}'..."):
                        resp = generar_con_reintento(prompt_oficial_tema)
                        if resp: 
                            st.session_state.sim_of_activo = resp.text
                            st.success("¡Test oficial generat amb èxit!")

        if "sim_of_activo" in st.session_state:
            st.markdown("---")
            renderizar_test_interactivo(st.session_state.sim_of_activo, "sim_of", nombre_tema="Examen Oficial")
    else:
        st.info("Puja almenys un PDF d'examen oficial a dalt.")


# ------------------------------------------------------------------------------
# 10. ESTADÍSTIQUES I PROGRESSOS
# ------------------------------------------------------------------------------
elif "10." in opcion_str or "Estadísticas" in opcion_str or "Estadístiques" in opcion_str:
    st.header("📊 Panell d'Estadístiques i Progrés")
    t1, t2, t3 = st.tabs(["📝 Simulacres", "🎯 Test per Temes", "📚 Temari"])
    
    with t1:
        if "historico" in st.session_state and st.session_state.historico:
            df = pd.DataFrame(st.session_state.historico)
            st.metric("Nota Mitjana Simulacres", f"{df['nota'].mean():.2f}")
            st.dataframe(df, use_container_width=True)
            if "fecha" in df.columns and "nota" in df.columns:
                st.line_chart(df.set_index("fecha")[["nota"]])
        else: 
            st.info("Sense registres de simulacres.")
            
    with t2:
        if "historico_test_temas" in st.session_state and st.session_state.historico_test_temas:
            df2 = pd.DataFrame(st.session_state.historico_test_temas)
            st.metric("Nota Mitjana Temes", f"{df2['nota'].mean():.2f}")
            st.dataframe(df2, use_container_width=True)
            if "fecha" in df2.columns and "nota" in df2.columns:
                st.line_chart(df2.set_index("fecha")[["nota"]])
        else: 
            st.info("Sense registres de test per temes.")
            
    with t3:
        st.subheader("📈 Estat i Maduració Global del Temari")
        
        # Càlcul del progrés del pla d'estudi basat en els checkboxes
        progreso = st.session_state.get("progreso_estudio", {})
        plan = st.session_state.get("plan_estudio_json", [])
        
        total_tareas = 0
        tareas_completadas = 0
        
        for sem in plan:
            for d_info in sem.get('dias', []):
                dia_nombre = d_info.get('dia', '')
                for t_idx, _ in enumerate(d_info.get('tareas', [])):
                    total_tareas += 1
                    key_check = f"chk_sem_{sem.get('semana')}_{dia_nombre}_{t_idx}"
                    if progreso.get(key_check, False):
                        tareas_completadas += 1
                        
        if total_tareas > 0:
            porcentaje_completado = (tareas_completadas / total_tareas) * 100
            voltas_completas = tareas_completadas // total_tareas
            tareas_vuelta_actual = tareas_completadas % total_tareas
            porcentaje_vuelta_actual = (tareas_vuelta_actual / total_tareas) * 100
        else:
            porcentaje_completado = 0
            voltas_completas = 0
            porcentaje_vuelta_actual = 0

        # Mètriques principals
        col_m1, col_m2, col_m3 = st.columns(3)
        with col_m1:
            st.metric("Temari Completat (Total)", f"{porcentaje_completado:.1f}%")
        with col_m2:
            st.metric("Voltes completes", f"{voltas_completas}")
        with col_m3:
            st.metric("Progrés volta actual", f"{porcentaje_vuelta_actual:.1f}%")
            
        st.progress(min(porcentaje_vuelta_actual / 100.0, 1.0))
        st.markdown("---")
        
        # Anàlisi de Punts Febles i Forts Generals
        st.subheader("🔍 Anàlisi Global de Test per Temes")
        historico_tests = st.session_state.get("historico_test_temas", [])
        
        df_tests = pd.DataFrame(historico_tests) if historico_tests else pd.DataFrame()
        col_tema_candidatas = [c for c in df_tests.columns if 'tema' in c.lower()] if not df_tests.empty else []
        col_nota_candidatas = [c for c in df_tests.columns if 'nota' in c.lower() or 'puntuacion' in c.lower()] if not df_tests.empty else []
        
        if not df_tests.empty and col_tema_candidatas and col_nota_candidatas:
            c_tema = col_tema_candidatas[0]
            c_nota = col_nota_candidatas[0]
            
            df_resumen = df_tests.groupby(c_tema).agg(
                nota_mitjana=(c_nota, 'mean'),
                tests_fets=(c_nota, 'count')
            ).reset_index()
            
            df_resumen_sorted = df_resumen.sort_values(by='nota_mitjana', ascending=True)
            
            col_f1, col_f2 = st.columns(2)
            with col_f1:
                st.markdown("⚠️ **Temes amb pitjor nota mitjana:**")
                for _, row in df_resumen_sorted.head(5).iterrows():
                    st.write(f"- **{row[c_tema]}**: {row['nota_mitjana']:.2f} ({row['tests_fets']} testos)")
            with col_f2:
                st.markdown("🏆 **Temes amb millor nota mitjana:**")
                for _, row in df_resumen_sorted.tail(5).sort_values(by='nota_mitjana', ascending=False).iterrows():
                    st.write(f"- **{row[c_tema]}**: {row['nota_mitjana']:.2f} ({row['tests_fets']} testos)")
            
            st.markdown("---")
            st.subheader("📋 Desglossament Detallat per Tema")
            
            # Construim una llista de temes únics detectats o definits al temari oficial
            temario_oficial_nombres = [
                "Tema 01", "Tema 02", "Tema 03", "Tema 04", "Tema 05", "Tema 06", "Tema 07", 
                "Tema 08", "Tema 09", "Tema 10", "Tema 11", "Tema 12", "Tema 13", "Tema 14", 
                "Tema 15", "Tema 16", "Tema 17", "Tema 18", "Tema 19", "Tema 20", "Tema 21", 
                "Tema 22", "Tema 23", "Tema 24", "Tema 25", "Tema 26", "Tema 27", "Tema 28", 
                "Tema 29", "Tema 30", "Tema 31", "Tema 32", "Tema 33", "Tema 34"
            ]
            
            # Creem una taula de detall creuant dades del pla i dels testos
            detalle_temas = []
            for t_nom in temario_oficial_nombres:
                # Busquem quantes tasques d'aquest tema s'han completat al pla
                t_total_tema = 0
                t_completades_tema = 0
                for sem in plan:
                    for d_info in sem.get('dias', []):
                        dia_nombre = d_info.get('dia', '')
                        for t_idx, tarea_txt in enumerate(d_info.get('tareas', [])):
                            if t_nom.lower() in tarea_txt.lower():
                                t_total_tema += 1
                                key_check = f"chk_sem_{sem.get('semana')}_{dia_nombre}_{t_idx}"
                                if progreso.get(key_check, False):
                                    t_completades_tema += 1
                
                pct_estudi = (t_completades_tema / t_total_tema * 100) if t_total_tema > 0 else 0.0
                
                # Busquem dades de testos per a aquest tema
                matches_test = df_tests[df_tests[c_tema].astype(str).str.contains(t_nom, case=False, na=False)]
                n_tests = len(matches_test)
                nota_mitjana_tema = matches_test[c_nota].mean() if n_tests > 0 else 0.0
                
                detalle_temas.append({
                    "Tema": t_nom,
                    "Progrés Estudi (%)": round(pct_estudi, 1),
                    "Tests Fets": n_tests,
                    "Nota Mitjana Test": round(nota_mitjana_tema, 2) if n_tests > 0 else "Sense testos"
                })
            
            df_detall_final = pd.DataFrame(detalle_temas)
            st.dataframe(df_detall_final, use_container_width=True)
            
        else:
            st.info("Encara no hi ha suficients registres a 'Test per Temes' amb format de tema identificable per mostrar el desglossament detallat.")


# ------------------------------------------------------------------------------
# 11. TUTOR IA 24/7 (Amb opció de xat per veu corregida)
# ------------------------------------------------------------------------------
elif opcion == "💬 Tutor IA 24/7":
    st.header("💬 Tutor IA 24/7")
    st.write("Resol dubtes al moment sobre qualsevol tema del temari de Bombers de la Generalitat.")
    
    docs_tutor = list(st.session_state.textos_pdfs_temario.keys())
    tema_contexto = st.selectbox("Selecciona un tema de referència (opcional):", ["Cap (General)"] + docs_tutor)
    
    if "mensajes_tutor" not in st.session_state:
        st.session_state.mensajes_tutor = []

    for msg in st.session_state.mensajes_tutor:
        with st.chat_message(msg["role"]):
            st.markdown(msg["content"])

    pregunta_usuario = st.chat_input("Escriu el teu dubte sobre l'oposició...")

    st.markdown("---")
    st.markdown("🎙️ **O pots parlar directament amb el tutor:**")
    audio_file = st.audio_input("Fes clic al micròfon per gravar la teva consulta:")

    if audio_file is not None and audio_file != st.session_state.get("ultimo_audio_procesado"):
        with st.spinner("Pujant i processant l'àudio amb la IA..."):
            try:
                st.session_state["ultimo_audio_procesado"] = audio_file
                
                # Guardar temporalmente el archivo de audio en disco para subirlo a la API
                temp_audio_path = "temp_audio_consulta.wav"
                with open(temp_audio_path, "wb") as f:
                    f.write(audio_file.getbuffer())
                
                # Subir el archivo usando el gestor de archivos de la API de Google GenAI
                audio_ref = client.files.upload(file=temp_audio_path)
                
                prompt_audio = [
                    audio_ref,
                    "Transcriu fidelment el que diu l'alumne en aquest àudio i actua com a tutor expert de Bombers de la Generalitat per respondre-li tècnicament en català."
                ]
                
                resp_audio = client.models.generate_content(model=MODELO_IA, contents=prompt_audio)
                
                # Borrar el archivo temporal local
                if os.path.exists(temp_audio_path):
                    os.remove(temp_audio_path)
                
                if resp_audio:
                    respuesta_texto = resp_audio.text
                    st.session_state.mensajes_tutor.append({"role": "user", "content": "🎤 *(Missatge de veu enviat)*"})
                    st.session_state.mensajes_tutor.append({"role": "assistant", "content": respuesta_texto})
                    st.rerun()
            except Exception as e:
                st.error(f"Error al processar l'àudio amb l'API: {e}")

    if pregunta_usuario:
        st.session_state.mensajes_tutor.append({"role": "user", "content": pregunta_usuario})
        with st.chat_message("user"):
            st.markdown(pregunta_usuario)

        with st.chat_message("assistant"):
            with st.spinner("Pensant la resposta..."):
                contexto_extra = ""
                if tema_contexto != "Cap (General)" and tema_contexto in st.session_state.textos_pdfs_temario:
                    contexto_extra = f"\n\nContext del document de referència '{tema_contexto}':\n{st.session_state.textos_pdfs_temario[tema_contexto][:8000]}"
                
                prompt_tutor = (
                    f"Actua com un tutor expert i professor acadèmic per a les oposicions de Bombers de la Generalitat de Catalunya. "
                    f"Resol el següent dubte de l'opositor de manera clara, rigorosa i tècnica, basant-te en la normativa vigent i el temari oficial. "
                    f"RESPON SEMPRE EN CATALÀ.\n"
                    f"{contexto_extra}\n\n"
                    f"Dubte de l'alumne: {pregunta_usuario}"
                )
                
                resp = generar_con_reintento(prompt_tutor)
                if resp:
                    respuesta_texto = resp.text
                    st.markdown(respuesta_texto)
                    st.session_state.mensajes_tutor.append({"role": "assistant", "content": respuesta_texto})
                else:
                    error_msg = "Disculpa, hi ha hagut un error a l'hora de generar la resposta. Torna-ho a provar."
                    st.error(error_msg)
                    st.session_state.mensajes_tutor.append({"role": "assistant", "content": error_msg})
