import json
import os
from pathlib import Path

PROJECT_DIR = Path(__file__).parent

# --- Multi-programa -------------------------------------------------------
# Un mismo pipeline sirve a varios programas. PROGRAMA=rayando (default) deja
# todo EXACTAMENTE como estaba. PROGRAMA=spa (u otro) carga programas/<n>.json
# y .env.<n> (que pisa las credenciales de .env), y aplica los overrides de
# más abajo. Ver programas/README.md. En la línea de comandos: --programa
# (programa_cli.py), que solo fija esta misma variable.
# "recda" es alias de "rayando" (el nombre interno no cambia: tarea, tests).
ALIAS_PROGRAMA = {"recda": "rayando"}
PROGRAMA = os.environ.get("PROGRAMA", "rayando").strip().lower()
PROGRAMA = ALIAS_PROGRAMA.get(PROGRAMA, PROGRAMA)
PROGRAMAS_DIR = PROJECT_DIR / "programas"


def _cargar_perfil(nombre: str) -> dict:
    ruta = PROGRAMAS_DIR / f"{nombre}.json"
    if nombre == "rayando":
        # rayando.json solo trae datos informativos (redes, día, tarea): los
        # valores de Recda son los de este archivo. No debe traer "config".
        perfil = json.loads(ruta.read_text(encoding="utf-8")) if ruta.exists() else {}
        if perfil.get("config"):
            raise RuntimeError("programas/rayando.json no debe pisar constantes: Recda usa los valores de config.py")
        return perfil
    if not ruta.exists():
        raise RuntimeError(f"PROGRAMA='{nombre}' pero no existe {ruta}")
    return json.loads(ruta.read_text(encoding="utf-8"))


_PERFIL = _cargar_perfil(PROGRAMA)

if PROGRAMA != "rayando":
    # override=True: las credenciales propias del programa (canal de YouTube,
    # cuentas de redes, schema) pisan las de .env. Las que no estén en
    # .env.<programa> (ej. ANTHROPIC_API_KEY) siguen viniendo de .env.
    from dotenv import load_dotenv

    load_dotenv(PROJECT_DIR / f".env.{PROGRAMA}", override=True)

BASE_DIR = Path(_PERFIL.get("base_dir", r"C:\Audiovisual\rayando-el-cda"))

RECORDINGS_DIR = BASE_DIR / "grabaciones"
CLIPS_DIR = BASE_DIR / "clips"
TRANSCRIPTS_DIR = BASE_DIR / "transcripciones"
RECURSOS_PORTADAS_DIR = BASE_DIR / "recursos-portadas"

RECORDING_EXTENSIONS = (".mkv", ".mp4", ".mov")

WHISPER_MODEL_SIZE = "medium"
WHISPER_LANGUAGE = "es"
WHISPER_COMPUTE_TYPE_GPU = "float16"
WHISPER_COMPUTE_TYPE_CPU = "int8"
WHISPER_VAD_FILTER = True
WHISPER_BEAM_SIZE = 5

VERTICAL_WIDTH = 1080
VERTICAL_HEIGHT = 1920
REEL_MAX_SECONDS = 90

# --- Aire y fades en los cortes (para que no se sientan "cortados" al empezar
# o terminar, aunque los timestamps ya calcen con límites de oración de
# Whisper) ---
CLIP_PAD_SECONDS = 0.4  # margen de silencio agregado antes del inicio y después del fin
CLIP_FADE_SECONDS = 0.25  # duración del fade-in/fade-out de video y audio (debe ser <= CLIP_PAD_SECONDS)

# --- Normalización de audio de los clips ---
# El audio de OBS es una sola pista mezclada (no hay un micrófono por persona),
# así que no se puede subir el volumen de una sola voz. Lo que sí se hace acá:
# emparejar niveles en cada clip con un compresor suave + loudnorm (EBU R128)
# al target de loudness que usan las redes. Ayuda a las voces que quedan bajas
# en la mezcla (pedido del 08/09) y deja todos los clips a un volumen parejo.
# Se aplica en build_vertical SOLO sobre el audio del clip, no sobre el cierre
# institucional (ese ya viene a nivel). AUDIO_NORMALIZAR=False vuelve al audio crudo.
AUDIO_NORMALIZAR = True
AUDIO_LOUDNORM_I = -14     # loudness integrado objetivo (LUFS); -14 = referencia YouTube/TikTok
AUDIO_LOUDNORM_TP = -1.5   # true peak máximo (dBTP)
AUDIO_LOUDNORM_LRA = 11    # rango de loudness objetivo
# Nivelado previo: dynaudnorm sube las partes bajas (la voz que queda baja en
# la mezcla) hacia las altas, en ventanas cortas. maxgain acotado a 8 dB para
# no inflar ruido de sala ni bombear. Corre ANTES de loudnorm.
AUDIO_NIVELADO = "dynaudnorm=framelen=250:gausssize=15:peak=0.9:maxgain=8:targetrms=0"

SUBTITLE_FONT_NAME = "Arial"
# Subido de 58 a 64 (pedido de René: letra un poco más grande).
SUBTITLE_FONT_SIZE = 64
SUBTITLE_OUTLINE = 4
SUBTITLE_SHADOW = 0
SUBTITLE_MARGIN_L = 50
SUBTITLE_MARGIN_R = 50
# Historial: 140 (original) -> 300 (primera ronda) -> 400 (esta ronda, René
# pidió aún más arriba tras ver el resultado real). Sigue dentro de la franja
# borrosa inferior (~611px típico con VERTICAL_FOREGROUND_SCALE=1.15 y fuente
# 16:9), pero con menos margen de sobra que antes — si algún cue llega a 3
# líneas podría rozar el video real. Verificar con frame real antes de dar
# por bueno; si sigue sin convencer o se corta, la próxima opción es acercar
# más el video real (bajar VERTICAL_FOREGROUND_SCALE) en vez de seguir
# subiendo el margen.
SUBTITLE_MARGIN_V = 400

# Máximo de palabras por pantalla al quemar subtítulos (ver
# cortar_clip.split_into_captions). Antes se quemaba el segmento de Whisper
# completo tal cual (a veces una oración entera de 15-20 palabras); ahora se
# divide en fragmentos cortos, repartiendo el tiempo del segmento original
# proporcional a la cantidad de palabras de cada fragmento (no hay timestamps
# por palabra porque Whisper corre sin word_timestamps, así que es una
# aproximación, no timing exacto por palabra).
SUBTITLE_MAX_WORDS_PER_CUE = 7

# Cuánto se agranda el video en primer plano del vertical antes de recortarlo de
# vuelta al ancho del canvas (1.0 = tal cual, sin zoom; ocupa solo el ancho
# completo pero queda "chico" verticalmente con mucho blur arriba/abajo). Un
# valor > 1.0 hace zoom (recorta un poco los bordes izq/der) y el video se ve
# más grande/protagonista, con menos blur visible.
VERTICAL_FOREGROUND_SCALE = 1.15

# Formato del vertical. "blur" (Rayando): el video horizontal centrado sobre su
# propio fondo desenfocado. "split" (SPAreírse): contenido arriba y el conductor
# que habla abajo, armado desde la grabacion multipista de OBS (layout_split.py).
# Con "split", si no se puede planificar un clip, ese clip cae a "blur".
# Ajustes manuales por nombre de clip (título, frame de portada, imagen de
# fondo...). Cada programa tiene su propio archivo: los nombres "candidato-NN"
# se repiten entre programas y un ajuste de Rayando no debe caer en un clip de SPA.
CLIP_OVERRIDES_PATH = PROJECT_DIR / "clip_overrides.json"

VERTICAL_LAYOUT = "recda_split"  # Recda: arriba quien habla, abajo el programa (layout_recda.py, 7 dic 2026). SPA lo fija en "split"; "blur" = fondo desenfocado
LAYOUT_SPLIT_JSON = None  # ruta al layout.json del programa (lo fija el perfil con la clave "layout")
# Formato dividido que lee OBS (layout_recda.py, para todos los programas desde el 8 dic 2026):
# colecciones de OBS del programa, en orden de preferencia (la grabada manda si en_vivo.py la anotó).
OBS_COLECCIONES = ("Rayando_el_CDA_lunes.json", "Rayando_Lunes_v2.json")
OBS_CAMARAS_GRUPALES = {}  # {"Cam General": 2}: cámara con varias personas, se parte en franjas
VERTICAL_LAYOUT_RESPALDO = None  # SPA: "split" (su formato anterior) si el dividido de OBS no se puede
# Cuñas en vivo (en_vivo.py): cómo se presenta el programa a la IA y la banda del video.
EN_VIVO_PROGRAMA = (
    '"Rayando el CDA", programa semanal de hinchas de Universidad de Chile (la U), hecho por un panel '
    "de 3 personas. Identidad crítica de la dirigencia actual del club, no oficialista. Tono cercano, "
    "chileno, directo."
)
EN_VIVO_CUNA = "una opinión fuerte sobre la U o la dirigencia, un remate gracioso, una predicción polémica"
EN_VIVO_CTA = ("ENTRA A VER EL PROGRAMA EN VIVO", "youtube.com/@rayandoelcda")
EN_VIVO_CTA_PREVIA = ("SUSCRÍBETE AL CANAL", "youtube.com/@rayandoelcda")
EN_VIVO_CTA_COLOR = (0xE3, 0x06, 0x13)  # rojo Recda
EN_VIVO_CARPETAS_EXTRA = ()  # otras carpetas donde OBS puede grabar el programa (SPA presencial)

# --- Texto de titulo_portada en la franja superior de relleno (blur) del
# vertical (ver build_vertical en cortar_clip.py). Se dibuja debajo del logo,
# dentro del espacio libre que deja VERTICAL_FOREGROUND_SCALE arriba del
# video real. Los ratios son sobre el alto *disponible* (la franja menos el
# espacio que ocupa el logo), no sobre el alto del canvas completo.
VIDEO_TITULO_MARGEN_PX = 60
VIDEO_TITULO_MAX_LINEAS = 3
VIDEO_TITULO_FONT_SIZE_MAX_RATIO = 0.34
VIDEO_TITULO_FONT_SIZE_MIN_RATIO = 0.14
VIDEO_TITULO_LOGO_GAP_PX = 20  # separación extra debajo del logo, cuando el logo está arriba
VIDEO_TITULO_MIN_USABLE_PX = 120  # si el espacio libre bajo el logo es menor a esto, no se agrega texto

# --- Logo (overlay permanente en todos los verticales) ---
LOGO_PATH = BASE_DIR / "Logo PNG.png"
LOGO_POSICION = "top-right"  # top-left | top-right | bottom-left | bottom-right
LOGO_ANCHO_RATIO = 0.16  # ancho del logo como fracción del ancho del vertical
LOGO_MARGEN_PX = 40
LOGO_OPACIDAD = 0.9  # 0-1, se combina con el canal alfa del PNG si lo tiene

# --- Cierre institucional (outro pegado al final de cada vertical) ---
# René entregó 3 variantes verticales (1080x1920, mismo formato que el
# vertical final) para ir rotando y que no se sienta repetitivo. El
# horizontal que entregó junto con estos queda guardado en CIERRES_DIR sin
# integrar por ahora — horizontal_original.mp4 no se publica en ningún lado
# hoy, así que no tiene destino todavía.
CIERRES_DIR = BASE_DIR / "cierres"
CIERRE_VERTICAL_FILES = [
    "CIERRE VERTICAL.mp4",
    "CIERRE VERTICAL 2.mp4",
    "CIERRE VERTICAL 3.mp4",
]
# Round-robin persistido en disco (no random) para que nunca se repita el
# mismo cierre dos veces seguidas, incluso si el pipeline se reinicia entre
# clips.
CIERRE_ROTACION_STATE_PATH = CIERRES_DIR / "rotacion_estado.json"

# --- Portadas automáticas (v2) ---
PORTADA_VERTICAL_SIZE = (1080, 1920)
PORTADA_HORIZONTAL_SIZE = (1280, 720)

# Tipografía: Anton (Google Fonts, licencia SIL Open Font License 1.1, libre para
# uso comercial). Descargada en fonts/Anton-Regular.ttf. Condensada, en mayúsculas
# gruesas, pensada para titulares gritados de una sola palabra por línea.
PORTADA_FONT_PATH = str(PROJECT_DIR / "fonts" / "Anton-Regular.ttf")
# Tamaño de fuente como fracción del ALTO del canvas (no píxeles absolutos), para
# que la vertical (1080x1920) y la horizontal (1280x720) escalen proporcional y
# el título nunca choque con el logo arriba ni con la franja de marca abajo.
PORTADA_FONT_SIZE_MAX_RATIO = 0.099  # ≈190px en la vertical de 1920 de alto
PORTADA_FONT_SIZE_MIN_RATIO = 0.036  # ≈70px en la vertical de 1920 de alto
PORTADA_MAX_LINEAS = 3

# Jerarquía de color del titular
PORTADA_TEXTO_COLOR = (255, 255, 255)  # blanco para el texto principal
PORTADA_TEXTO_SOMBRA_COLOR = (0, 0, 0)  # contorno/sombra negra gruesa
PORTADA_TEXTO_STROKE_RATIO = 0.09  # grosor del contorno como fracción del tamaño de fuente
PORTADA_COLOR_DESTACADO = (255, 215, 0)  # #FFD700 amarillo, para la palabra clave del titular
# Palabras que nunca se destacan como "palabra clave" aunque sean las más largas
PORTADA_STOPWORDS_CLAVE = {
    "que", "para", "esto", "esta", "este", "estos", "estas", "pero", "como",
    "donde", "cuando", "sobre", "entre", "hasta", "desde", "porque", "vamos",
    "todo", "toda", "todos", "todas", "quien", "cual", "cuales",
}

# Franja diagonal semitransparente azul oscuro detrás del titular (legibilidad)
PORTADA_COLOR_FRANJA = (8, 24, 51)  # azul marino oscuro
PORTADA_FRANJA_OPACIDAD = 190  # 0-255
PORTADA_FRANJA_PADDING_RATIO = 0.35  # relleno vertical alrededor del bloque de texto, como fracción del alto de línea
PORTADA_FRANJA_SLANT_RATIO = 0.06  # inclinación de la franja como fracción del ancho

# Oscurecido general de fondo (uniforme, independiente de la franja) para que el
# fotograma no compita con el texto
PORTADA_OSCURECIDO_OPACIDAD = 55  # 0-255

# Composición "VS" (dos fotogramas separados por una línea diagonal)
PORTADA_VS_SLANT_RATIO = 0.14  # inclinación de la línea divisoria como fracción del ancho
PORTADA_VS_LINEA_GROSOR = 8
PORTADA_VS_LINEA_COLOR = (255, 255, 255)
PORTADA_VS_BADGE_COLOR = (196, 22, 28)  # rojo insignia "VS"
PORTADA_VS_BADGE_TEXTO_COLOR = (255, 255, 255)

# Logo (misma posición que en los videos, ver LOGO_POSICION más arriba)
PORTADA_LOGO_ANCHO_RATIO = 0.22
PORTADA_MARGEN_PX = 60

# Franja inferior de marca
PORTADA_MARCA_TEXTO = "RAYANDO EL CDA"
PORTADA_MARCA_ALTURA_RATIO = 0.045  # alto de la franja como fracción del alto del canvas
PORTADA_MARCA_COLOR_FONDO = (8, 24, 51)
PORTADA_MARCA_COLOR_TEXTO = (255, 255, 255)
PORTADA_MARCA_COLOR_ACENTO = (255, 215, 0)  # línea delgada superior de la franja

# Selección de fotograma con criterio
PORTADA_CANDIDATOS_N = 7  # fotogramas candidatos distribuidos en el clip (6-8)
PORTADA_CANDIDATOS_MARGEN_INICIO = 0.08  # fracción del clip a saltar al inicio (evita negros/transiciones)
PORTADA_CANDIDATOS_MARGEN_FIN = 0.08
PORTADA_CANDIDATOS_TOP_N = 4  # cuántos candidatos se numeran en el contact sheet
PORTADA_MINIATURA_ESCALA = 0.20  # escala de la vista previa de legibilidad en el contact sheet

# --- Copys automáticos ---
COPYS_HASHTAGS_BASE = ["#UdeChile", "#LaU", "#VamosLaU", "#RayandoElCDA"]

# --- Publicación a YouTube (no listado) + registro en Supabase para revisión ---
# Paso final del pipeline (ver publicar.py): sube horizontal_original.mp4 como
# video no listado y registra el candidato en la tabla rayando_cda.clips para
# que René lo revise ahí. La calificación de contenido la hace René en esa
# tabla, no este script — acá solo se valida que el archivo sea técnicamente
# subible (existe, ffprobe lo lee, duración > 0).
YOUTUBE_TITULO_TEMPLATE = "Rayando el CDA - candidato {fecha} - clip {n}"
YOUTUBE_CATEGORY_ID = "17"  # Sports
YOUTUBE_PRIVACY_STATUS = "unlisted"
YOUTUBE_SCOPES = ["https://www.googleapis.com/auth/youtube"]
# Canal esperado del token (publicar.get_youtube_client lo verifica). None = sin
# verificar (Recda, como siempre). Lo da autorizar_youtube.py.
YOUTUBE_CANAL_ID = None

# Subir cada candidato a YouTube como no listado para revisarlo. False = el
# video se revisa desde Supabase Storage (video_url) y youtube_video_id queda
# NULL (SPA, mientras no esté conectado su canal de YouTube).
SUBIR_YOUTUBE = True
SUPABASE_SCHEMA = "rayando_cda"
SUPABASE_TABLE = "clips"
SUPABASE_CAPITULOS_TABLE = "capitulos"
SUPABASE_PORTADAS_BUCKET = "portadas"

# --- Capítulo en la descripción de YouTube (ver capitulos.py y
# publicar.descripcion_con_capitulo). Lo pone el código, no la IA: si el
# clip no tiene capítulo, no se agrega nada. {n} = número de capítulo.
CAPITULO_LINEA_YOUTUBE = "Del capítulo {n} de Rayando el CDA"
CAPITULO_HASHTAG = "#RECDA{n}"
SUPABASE_CLIPS_VIDEO_BUCKET = "clips-video"

# --- Limpieza automática de la cola de clips (ver limpiar_clips.py) ---
# El "programa vigente" es el MAX(semana) de la tabla clips. Cuando entra un
# programa nuevo (el pipeline corre la madrugada del martes), todo lo de
# programas anteriores deja de ser "la semana en curso":
#   - 'pendiente' de un programa anterior -> se borra (nadie lo aprobó a
#     tiempo, ya salió el próximo programa).
#   - 'rechazado' sin publicar de un programa anterior -> se borra (hubo toda
#     la semana para deshacer el rechazo desde la app).
#   - 'aprobado' sin publicar de un programa anterior -> pasa a la pestaña
#     "Antiguas" del front (reserva de contenido) y ahí dura hasta que su
#     `semana` tenga más de DIAS_RESERVA_ANTIGUAS días; después se borra.
# NO toca: publicados ni 'correccion_video' (trabajo en curso).
DIAS_RESERVA_ANTIGUAS = 30

# YouTube es el archivo permanente; Storage es de paso (decisión 30/10/2026).
# Un clip publicado hace N días o más pierde su mp4 de Storage (video_url = NULL;
# la fila, la portada y YouTube quedan). Los N días dan margen para subir TikTok
# a mano. None = no se borra nunca. Lo corre limpiar_clips.py.
BORRAR_VIDEO_PUBLICADO_DIAS = 7

# Si no es None, al terminar de subir un capítulo procesar_programa.py borra de la
# cola (fila + video + portada) todo lo que no sea de los N capítulos más recientes.
# SPA lo usa (2); Rayando sigue con la limpieza por estado de auto_procesar.ps1.
MANTENER_CAPITULOS = None

# --- Publicación final automática (ver publicar_automatico.py) ---
# Ambos en False por defecto: nada se publica solo. Se prenden a mano cuando
# el flujo esté validado y el equipo quiera activarlo.
AUTO_PUBLICAR_YOUTUBE = False
AUTO_PUBLICAR_INSTAGRAM = False
# Cuánto esperar (segundos) a que un contenedor de media de Instagram
# (Reels) termine de procesar el video antes de publicarlo.
INSTAGRAM_CONTAINER_TIMEOUT_S = 60

# Clips que no pasan la validación técnica no se suben; queda registrado acá
# en vez de fallar en silencio.
PUBLICAR_ERROR_LOG = BASE_DIR / "errores_publicacion.log"

# --- Detección automática de momentos (ver detectar_momentos.py) ---
# Opus 4.8: es juicio editorial sobre la transcripción completa de un
# programa (humor/declaraciones fuertes/carga emocional), corre sin
# supervisión y solo una vez por semana — el costo real (~55-65K tokens de
# entrada por programa) es marginal en ambos modelos, así que no vale la
# pena arriesgar criterio por ahorrar centavos.
CANDIDATOS_MODEL = "claude-opus-4-8"
CANDIDATOS_MIN_N = 5
CANDIDATOS_MAX_N = 8
CANDIDATOS_DURACION_MIN = 20.0
# Duración máxima: mismo límite que REEL_MAX_SECONDS.
# Detección por ventanas (ver detectar_momentos._detectar_por_ventanas).
# 0 = una sola llamada con el programa completo (comportamiento de Rayando).
# >0 = una llamada por cada N segundos de programa, con puntaje, y selección
# final entre todas. Solo se usa si el programa tiene prompt propio.
DETECCION_VENTANA_SEG = 0
DETECCION_VENTANA_SOLAPE_SEG = 90  # segundos extra al final de cada ventana
DETECCION_POR_VENTANA_MAX = 3  # candidatos máximos que se piden por ventana
# Tope de candidatos tras juntar las ventanas. None = CANDIDATOS_MAX_N.
CANDIDATOS_POOL_N = None

# --- Identidad del programa (textos que antes estaban fijos en el código) ---
PROGRAMA_NOMBRE = "Rayando el CDA"
# Frase inicial del initial_prompt de Whisper (ver corregir_nombres.py)
WHISPER_CONTEXTO = "Rayando el CDA, programa de Universidad de Chile."
# Diccionario de nombres propios (relativo a PROJECT_DIR)
DICCIONARIO_PATH = PROJECT_DIR / "diccionario.json"
# Prompts propios del programa. None = se usan los de Rayando que viven en
# detectar_momentos.py / copys_ia.py / interpretar_correccion.py.
PROMPT_DETECCION = None  # admite {min_n} {max_n} {dur_min} {dur_max}
CONTEXTO_COPYS = None
PROMPT_CORRECCION_PROGRAMA = None  # nombre con el que interpretar_correccion nombra al programa
# Informativos (los fija el perfil; A1b los usa para capítulos y la tarea).
REDES = ("youtube", "instagram", "tiktok")  # dónde publica el programa
DIA_PROGRAMA = 0  # 0 = lunes ... 3 = jueves


def _leer_texto_programa(ruta_rel: str) -> str:
    return (PROGRAMAS_DIR / ruta_rel).read_text(encoding="utf-8").strip()


def _aplicar_perfil(perfil: dict) -> None:
    """Pisa constantes de este módulo con las del perfil. Solo se aceptan
    claves que ya existen acá (un typo en el JSON falla fuerte, no en silencio).
    Rutas: si la constante original es Path, el valor del JSON se resuelve
    relativo a BASE_DIR (salvo que sea absoluto). Listas -> tuplas si la
    constante original es tupla."""
    g = globals()
    for clave, valor in perfil.get("config", {}).items():
        if clave not in g or clave.startswith("_"):
            raise RuntimeError(f"Perfil '{PROGRAMA}': clave de config desconocida '{clave}'")
        actual = g[clave]
        if isinstance(actual, Path) and isinstance(valor, str):
            valor = Path(valor) if Path(valor).is_absolute() else BASE_DIR / valor
        elif isinstance(actual, tuple) and isinstance(valor, list):
            valor = tuple(valor)
        g[clave] = valor
    if "nombre" in perfil:
        g["PROGRAMA_NOMBRE"] = perfil["nombre"]
    if "whisper_contexto" in perfil:
        g["WHISPER_CONTEXTO"] = perfil["whisper_contexto"]
    if "clip_overrides" in perfil:
        g["CLIP_OVERRIDES_PATH"] = PROGRAMAS_DIR / perfil["clip_overrides"]
    if "layout" in perfil:
        g["LAYOUT_SPLIT_JSON"] = PROGRAMAS_DIR / perfil["layout"]
    if "diccionario" in perfil:
        g["DICCIONARIO_PATH"] = PROGRAMAS_DIR / perfil["diccionario"]
    if "redes" in perfil:
        g["REDES"] = tuple(perfil["redes"])
    if "dia_programa" in perfil:
        g["DIA_PROGRAMA"] = perfil["dia_programa"]
    prompts = perfil.get("prompts", {})
    if "deteccion" in prompts:
        g["PROMPT_DETECCION"] = _leer_texto_programa(prompts["deteccion"])
    if "copys_contexto" in prompts:
        g["CONTEXTO_COPYS"] = _leer_texto_programa(prompts["copys_contexto"])


_aplicar_perfil(_PERFIL)
