"""Cuñas en vivo (Rayando el CDA y SPAreírse): corta shorts MIENTRAS el programa se está haciendo.

Lee la grabación de OBS mientras crece (el .mkv se puede leer a medio escribir), y
cada ~2,5 min:
  1. saca el audio nuevo y lo transcribe (faster-whisper en CPU, prioridad baja, para
     no competir con OBS);
  2. le pasa a la IA los últimos minutos y le pide como máximo UNA frase contundente;
  3. si la hay (puntaje >= umbral), corta el vertical en formato dividido (primer plano
     de quien habla arriba, programa completo abajo, ver layout_recda.py), con
     subtítulos, copys y portada, lo sube a YouTube NO LISTADO (subida lenta, para no
     ahogar la transmisión) y lo deja PENDIENTE en la app.
Nada se publica solo: se aprueba y publica desde la app (botón + PIN), como siempre.

Usa el mismo núcleo que los shorts del martes (cortar_clip.cortar_y_publicar) con
algunos cambios solo dentro de este proceso:
  - transcripción en vivo propia (transcripciones-vivo\\), así la del martes no se
    salta: el martes se transcribe y procesa todo como siempre, y procesar_programa
    no repite los tramos ya cortados en vivo (lee metadata.json de clips\\<fecha>\\vivo-NN);
  - video con NVENC (la tarjeta de video tiene un codificador aparte) en vez de x264;
  - formato dividido en vez del fondo desenfocado.

Uso (dejar abierto durante el programa; se cierra solo cuando OBS deja de grabar):
  python en_vivo.py                     # espera la grabación nueva y trabaja en vivo
  python en_vivo.py --programa spa      # SPAreírse (online o presencial: mira las dos carpetas)
  python en_vivo.py --sin-publicar      # corta en local, no sube nada
  python en_vivo.py --simular "<mkv>" --desde 2300 --velocidad 8 --sin-publicar
                                        # prueba con una grabación vieja
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import re
import sys
import threading
import time
import traceback
from pathlib import Path

import programa_cli  # noqa: F401  (antes de config)
import config
import cortar_clip
import corregir_nombres
import detectar_momentos as dm
import layout_recda
import portadas
import publicar

VIVO_DIR = config.BASE_DIR / "transcripciones-vivo"
MARCA_VIVO = "[EN VIVO] "
MARCA_PREVIA = "[PREVIA] "  # tras MARCA_VIVO: la app manda cta «canal» (link de suscripción)
# la app la usa para mostrar la cuña arriba y con el botón «Publicar historia»
LOG: Path | None = None


def log(msg: str) -> None:
    linea = f"{dt.datetime.now():%H:%M:%S} {msg}"
    print(linea, flush=True)
    if LOG:
        with open(LOG, "a", encoding="utf-8") as f:
            f.write(linea + "\n")


def bajar_prioridad() -> None:
    """Prioridad 'por debajo de lo normal' (los ffmpeg hijos la heredan): OBS siempre gana."""
    try:
        import psutil
        psutil.Process().nice(psutil.BELOW_NORMAL_PRIORITY_CLASS)
    except Exception as e:  # noqa: BLE001
        print(f"(no se pudo bajar la prioridad: {e})")


# ------------------------------------------------------------------ OBS
class ObsMonitor(threading.Thread):
    """Lee OBS por WebSocket cada segundo: tiempo de grabación, escena al aire y
    congestión de la transmisión. Si no conecta, el resto funciona igual (la escena
    se adivina por el cuadro y el tiempo por el nombre del archivo)."""

    def __init__(self):
        super().__init__(daemon=True)
        self.ok = False
        self.grabando = False
        self.dur = 0.0
        self.congestion = 0.0
        self.escenas: list[tuple[float, str]] = []
        self._cli = None
        self.coleccion: str | None = None

    def conectar(self) -> bool:
        try:
            import obsws_python as obs
            cfg = json.loads((Path.home() / "AppData/Roaming/obs-studio/plugin_config/obs-websocket/config.json")
                             .read_text(encoding="utf-8"))
            self._cli = obs.ReqClient(host="localhost", port=cfg.get("server_port", 4455),
                                      password=cfg.get("server_password", ""), timeout=3)
            self.ok = True
            try:
                self.coleccion = self._cli.get_scene_collection_list().current_scene_collection_name
            except Exception:  # noqa: BLE001
                pass
        except Exception as e:  # noqa: BLE001
            log(f"OBS WebSocket no disponible ({type(e).__name__}): sigo sin registro de escenas.")
            self.ok = False
        return self.ok

    def run(self):
        while True:
            if not self.ok:
                time.sleep(10)
                self.conectar()
                continue
            try:
                r = self._cli.get_record_status()
                self.grabando = bool(r.output_active)
                self.dur = r.output_duration / 1000.0
                esc = self._cli.get_current_program_scene().current_program_scene_name
                if self.grabando and (not self.escenas or self.escenas[-1][1] != esc):
                    self.escenas.append((self.dur, esc))
                try:
                    self.congestion = float(self._cli.get_stream_status().output_congestion or 0)
                except Exception:  # noqa: BLE001
                    pass
            except Exception as e:  # noqa: BLE001
                log(f"OBS WebSocket se cayó ({type(e).__name__}); reintento.")
                self.ok = False
            time.sleep(1)

    def escena_en(self, t0: float, t1: float) -> str | None:
        """Escena con más tiempo al aire entre t0 y t1 (segundos de grabación)."""
        if not self.escenas:
            return None
        tiempos: dict[str, float] = {}
        marcas = self.escenas + [(1e9, "")]
        for (a, esc), (b, _) in zip(marcas, marcas[1:]):
            ini, fin = max(a, t0), min(b, t1)
            if fin > ini:
                tiempos[esc] = tiempos.get(esc, 0) + fin - ini
        return max(tiempos, key=tiempos.get) if tiempos else None


# ------------------------------------------------------------------ transcripción
class Transcriptor:
    def __init__(self, modelo: str):
        transcribir_mod = __import__("transcribir")  # registra las DLL de NVIDIA si hacen falta
        del transcribir_mod
        from faster_whisper import WhisperModel
        log(f"Cargando Whisper '{modelo}' en CPU (int8, 4 hilos)...")
        self.m = WhisperModel(modelo, device="cpu", compute_type="int8", cpu_threads=4)
        self.dic = corregir_nombres.cargar_diccionario()
        self.prompt = corregir_nombres.construir_initial_prompt(self.dic) or config.WHISPER_CONTEXTO

    def tramo(self, mkv: Path, t0: float, t1: float, wav: Path) -> list[dict]:
        cortar_clip.run_ffmpeg(["ffmpeg", "-y", "-v", "error", "-ss", f"{t0:.2f}", "-i", str(mkv),
                                "-t", f"{t1 - t0:.2f}", "-vn", "-ac", "1", "-ar", "16000", str(wav)])
        segs, _ = self.m.transcribe(str(wav), language="es", vad_filter=True, beam_size=1,
                                    initial_prompt=self.prompt)
        out = []
        for s in segs:
            texto = corregir_nombres.corregir_texto(s.text.strip(), self.dic)
            if texto:
                out.append({"start": t0 + s.start, "end": t0 + s.end, "text": texto})
        return out


# ------------------------------------------------------------------ detección
SYSTEM_VIVO = """Eres el editor de redes de {programa}

El programa está AL AIRE ahora. Te paso los últimos minutos de la transcripción, como \
lista numerada de segmentos. Tu trabajo: decidir si en este tramo hay UNA cuña para subir \
ya mismo a Shorts y Reels mientras el programa sigue. Una cuña es una frase contundente \
que se entiende sola, sin contexto: {cuna}, algo que dan ganas de compartir o comentar.

Devuelve como máximo 1 candidato: el mejor momento del tramo. Ninguno solo si el tramo \
es puro saludo, transición o lectura de datos sin opinión (el 7 dic, con un criterio más \
estricto, la IA no eligió nada en 22 minutos de programa). Elige un rango contiguo \
[idx_inicio, idx_fin] de la lista, nunca un tiempo inventado. Debe durar entre {dmin} y \
{dmax} segundos. Que empiece donde empieza la idea (empieza_oracion=true) y termine en el \
remate (termina_oracion=true): mejor corto y punzante que largo.

razon: 1-2 frases específicas sobre por qué funciona sola. puntaje: entero de 1 a 10 \
(9-10 imperdible, 7-8 muy buena, 6 o menos no vale la pena subirla en vivo). \
Escribe la razón en español de Chile, sin voseo."""


def detectar(segments: list[dict], i0: int, i1: int, dmin: float, dmax: float):
    lista = dm._construir_lista_segmentos(segments, i0, i1)
    system = SYSTEM_VIVO.format(dmin=int(dmin), dmax=int(dmax), programa=config.EN_VIVO_PROGRAMA,
                                cuna=config.EN_VIVO_CUNA)
    if Ctx.previa:
        system = system.replace("El programa está AL AIRE ahora.", PREVIA_TEXTO)
    msg = (f"Tramo de {segments[i0]['start'] / 60:.1f} a {segments[i1 - 1]['end'] / 60:.1f} minutos del programa "
           f"({i1 - i0} segmentos). Índices del programa completo: elige solo de este tramo.\n\n{lista}")
    crudos = dm._llamar_modelo(system, msg, dm._schema_con_puntaje())
    validos = dm._validar_candidatos(crudos, segments, None, i0, i1 - 1, [])
    return [c for c in validos if dmin <= c.duracion_segundos <= dmax]


# ------------------------------------------------------------------ cambios dentro de este proceso
class Ctx:
    mkv: Path | None = None
    dur = 0.0
    segments: list[dict] = []
    obs: ObsMonitor | None = None
    previa = False
    clip: tuple[float, float] | None = None
    kbps_subida = 20000


_ffprobe_dur_orig = cortar_clip.ffprobe_duration
_run_ffmpeg_orig = cortar_clip.run_ffmpeg


def _ffprobe_duration(path: Path) -> float:
    if Ctx.mkv and Path(path) == Ctx.mkv:
        return Ctx.dur
    return _ffprobe_dur_orig(path)


def _run_ffmpeg(cmd, cwd=None):
    """x264 -> NVENC (codificador aparte en la tarjeta; casi no carga CPU)."""
    cmd = list(cmd)
    if "libx264" in cmd:
        i = cmd.index("libx264")
        cmd[i] = "h264_nvenc"
        # -preset veryfast -crf N  ->  -preset p5 -rc vbr -cq N+3 -maxrate 6M
        if "-preset" in cmd:
            cmd[cmd.index("-preset") + 1] = "p5"
        if "-crf" in cmd:
            j = cmd.index("-crf")
            cq = str(int(cmd[j + 1]) + 3)
            cmd[j:j + 2] = ["-rc", "vbr", "-cq", cq, "-b:v", "0", "-maxrate", "6M", "-bufsize", "12M"]
    return _run_ffmpeg_orig(cmd, cwd=cwd)


def _load_master_segments(video_path):
    return Ctx.segments


def _subir_youtube_lento(video_path: Path, titulo: str, descripcion: str = "") -> str:
    """Igual que publicar.subir_youtube, pero en trozos de 1 MB a ~Ctx.kbps_subida, y
    pausando si OBS reporta congestión, para no ahogar la transmisión."""
    from googleapiclient.http import MediaFileUpload
    youtube = publicar.get_youtube_client()
    body = {
        "snippet": {"title": titulo, "description": descripcion or "", "categoryId": config.YOUTUBE_CATEGORY_ID},
        "status": {"privacyStatus": config.YOUTUBE_PRIVACY_STATUS, "selfDeclaredMadeForKids": False},
    }
    trozo = 1024 * 1024
    media = MediaFileUpload(str(video_path), chunksize=trozo, resumable=True, mimetype="video/mp4")
    req = youtube.videos().insert(part="snippet,status", body=body, media_body=media)
    resp = None
    objetivo = trozo * 8 / (Ctx.kbps_subida * 1000)
    while resp is None:
        while Ctx.obs and Ctx.obs.congestion > 0.2:
            time.sleep(2)
        t = time.time()
        _, resp = req.next_chunk()
        espera = objetivo - (time.time() - t)
        if resp is None and espera > 0:
            time.sleep(espera)
    return resp["id"]


_build_vertical_orig = cortar_clip.build_vertical


def _build_vertical_sin_subtitulos(out_dir, has_subtitles, titulo_portada=None, plan=None):
    """Cuña en vivo: sin subtítulos (va rápido y como historia), solo el titular grande."""
    return _build_vertical_orig(out_dir, False, titulo_portada, plan)


def avisar_pc(titulo: str, texto: str) -> None:
    """Aviso de Windows en el PC (globo en la barra de tareas). No bloquea ni sale en OBS."""
    t = titulo.replace("'", "''"); x = texto.replace("'", "''")
    ps = ("Add-Type -AssemblyName System.Windows.Forms; $n=New-Object System.Windows.Forms.NotifyIcon; "
          "$n.Icon=[System.Drawing.SystemIcons]::Information; $n.Visible=$true; "
          f"$n.ShowBalloonTip(15000,'{t}','{x}',[System.Windows.Forms.ToolTipIcon]::Info); Start-Sleep 16; $n.Dispose()")
    try:
        import subprocess
        subprocess.Popen(["powershell", "-NoProfile", "-WindowStyle", "Hidden", "-Command", ps],
                         creationflags=0x08000000)
    except Exception:  # noqa: BLE001
        pass


CTA_LINEA1, CTA_LINEA2 = config.EN_VIVO_CTA  # por programa (programas/<n>.json)


# Previa (el equipo se conecta antes del programa y se graba, sin transmitir): todavía no
# hay link del vivo, así que la banda invita a suscribirse al canal.
CTA_PREVIA = tuple(config.EN_VIVO_CTA_PREVIA)

PREVIA_TEXTO = """Ahora NO es el programa: es la PREVIA, el panel conversando y preparándose unos minutos antes de salir al aire (se graba, no se transmite). Busca una cuña que dé ganas de ver el programa de esta noche: una opinión fuerte, un adelanto de lo que se va a discutir, un remate gracioso."""


def render_cta_png(destino: Path, lineas: tuple[str, str] | None = None) -> Path:
    """Banda con el llamado a entrar al programa, en el color del programa. El enlace
    clickeable va aparte: sticker en la historia de Instagram (lo pone Seba desde la app)
    y, en el Short, el logo del canal con el anillo EN VIVO."""
    from PIL import Image, ImageDraw, ImageFont
    w, h = layout_recda.OUT_W, layout_recda.CTA_ALTO
    img = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    m = 48
    d.rounded_rectangle([m, 10, w - m, h - 10], radius=28, fill=(*config.EN_VIVO_CTA_COLOR, 235))
    f1 = ImageFont.truetype(config.PORTADA_FONT_PATH, 54)
    f2 = ImageFont.truetype(config.PORTADA_FONT_PATH, 40)
    linea1, linea2 = lineas or (CTA_LINEA1, CTA_LINEA2)
    # punto "en vivo" + línea 1
    t1w = d.textlength(linea1, font=f1)
    x1 = (w - t1w - 40) / 2
    d.ellipse([x1, 46, x1 + 26, 72], fill="white")
    d.text((x1 + 40, 22), linea1, font=f1, fill="white")
    t2w = d.textlength(linea2, font=f2)
    d.text(((w - t2w) / 2, 92), linea2, font=f2, fill=(255, 255, 255, 230))
    destino.parent.mkdir(parents=True, exist_ok=True)
    img.save(destino)
    return destino


def aplicar_cambios(sin_publicar_youtube: bool, previa: bool = False) -> None:
    if previa:
        layout_recda.CTA_PNG = render_cta_png(layout_recda.VIVO_DIR / "cta_previa.png", CTA_PREVIA)
    else:
        layout_recda.CTA_PNG = render_cta_png(layout_recda.VIVO_DIR / "cta_en_vivo.png")
    cortar_clip.build_vertical = _build_vertical_sin_subtitulos
    layout_recda.TITULO_ALTO = 440
    layout_recda.TITULO_Y = 230  # historias: la parte de arriba la tapa la barra del perfil
    cortar_clip.ffprobe_duration = _ffprobe_duration
    cortar_clip.run_ffmpeg = _run_ffmpeg
    cortar_clip.load_master_segments = _load_master_segments
    publicar.subir_youtube = _subir_youtube_lento
    if sin_publicar_youtube:
        config.SUBIR_YOUTUBE = False


# ------------------------------------------------------------------ bucle
def mover_a_descartadas(mkv: Path) -> None:
    """La previa no es el programa: si queda en grabaciones, el martes se procesaría como tal."""
    destino_dir = mkv.parent / "descartadas"
    for _ in range(12):  # OBS puede tardar unos segundos en soltar el archivo
        try:
            destino_dir.mkdir(exist_ok=True)
            mkv.rename(destino_dir / mkv.name)
            log(f"Previa movida a {destino_dir} (no se procesa el martes).")
            return
        except OSError:
            time.sleep(5)
    log(f"OJO: no pude mover {mkv.name} a descartadas. Muévela a mano antes del martes.")


def carpetas_grabacion() -> list[Path]:
    """Donde puede grabar OBS el programa (SPA presencial graba en pruebas/Vivo)."""
    extra = [Path(c) if Path(c).is_absolute() else config.BASE_DIR / c for c in config.EN_VIVO_CARPETAS_EXTRA]
    return [config.RECORDINGS_DIR] + [c for c in extra if c.exists()]


def esperar_grabacion(obs: ObsMonitor, inicio: float) -> Path:
    carpetas = carpetas_grabacion()
    log("Esperando que OBS empiece a grabar en " + " o ".join(str(c) for c in carpetas) + " ...")
    while True:
        mkvs = sorted((m for c in carpetas for m in c.glob("*.mkv")), key=lambda p: p.stat().st_mtime)
        if mkvs:
            m = mkvs[-1]
            if m.stat().st_ctime > inicio - 1800 and time.time() - m.stat().st_mtime < 30:
                return m
        time.sleep(10)


def duracion_viva(mkv: Path, obs: ObsMonitor) -> float:
    if obs.ok and obs.grabando:
        return obs.dur
    try:  # "AAAA-MM-DD HH-MM-SS.mkv": hora de inicio en el nombre
        ini = dt.datetime.strptime(mkv.stem, "%Y-%m-%d %H-%M-%S")
        return max(0.0, (dt.datetime.fromtimestamp(mkv.stat().st_mtime) - ini).total_seconds() - 5)
    except ValueError:
        return 0.0


def main():
    global LOG
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--mkv", help="Grabación a seguir (por defecto, la que OBS empiece a grabar).")
    ap.add_argument("--simular", help="Grabación terminada para probar como si fuera en vivo.")
    ap.add_argument("--desde", type=float, default=0, help="(simular) segundo donde parte.")
    ap.add_argument("--hasta", type=float, default=None, help="(simular) segundo donde termina.")
    ap.add_argument("--velocidad", type=float, default=1.0, help="(simular) 8 = 8 veces más rápido.")
    ap.add_argument("--intervalo", type=float, default=150, help="Segundos de grabación por tramo.")
    ap.add_argument("--previa", action="store_true",
                    help="Previa grabada antes del programa: banda «Suscríbete», tope 1 cuña y al final mueve el mkv a descartadas.")
    ap.add_argument("--max-cunas", type=int, default=None, help="Tope por programa (cuota de YouTube: ~6 subidas al día).")
    ap.add_argument("--umbral", type=int, default=7, help="Puntaje mínimo de la IA (1-10).")
    ap.add_argument("--dur-min", type=float, default=10)
    ap.add_argument("--separacion", type=float, default=12,
                    help="Minutos mínimos entre cuñas, para repartir el cupo en todo el programa (puntaje 9+ no espera).")
    ap.add_argument("--dur-max", type=float, default=60)
    ap.add_argument("--modelo", default="small", help="Whisper (small rinde ~10x en CPU).")
    ap.add_argument("--kbps", type=int, default=20000, help="Tope de subida a YouTube (kbit/s).")
    ap.add_argument("--sin-publicar", action="store_true", help="Corta en local; no sube nada a YouTube ni a la app.")
    ap.add_argument("--sin-youtube", action="store_true", help="Sube solo a la app (Storage), no a YouTube.")
    ap.add_argument("--capitulo", type=int, default=None)
    args = ap.parse_args()

    bajar_prioridad()
    Ctx.previa = args.previa
    if args.max_cunas is None:
        args.max_cunas = 1 if args.previa else 4
    aplicar_cambios(args.sin_youtube, args.previa)
    Ctx.kbps_subida = args.kbps
    VIVO_DIR.mkdir(parents=True, exist_ok=True)

    obs = ObsMonitor()
    Ctx.obs = obs
    simulando = bool(args.simular)
    if not simulando:
        obs.conectar()
        obs.start()
        mkv = Path(args.mkv) if args.mkv else esperar_grabacion(obs, time.time())
    else:
        mkv = Path(args.simular)
    Ctx.mkv = mkv
    trabajo = VIVO_DIR / mkv.stem
    trabajo.mkdir(parents=True, exist_ok=True)
    LOG = trabajo / "en_vivo.log"
    log(f"Grabación: {mkv}" + (f"  (SIMULACIÓN x{args.velocidad} desde {args.desde:.0f}s)" if simulando else ""))

    capitulo = args.capitulo
    if capitulo is None and not args.sin_publicar and config.PROGRAMA == "rayando":  # SPA aún no lleva capítulos
        try:
            import capitulos
            capitulo = capitulos.asignar_capitulo(mkv)
        except Exception as e:  # noqa: BLE001
            log(f"Capítulo no asignado ({e}); se corrige después con corregir_capitulo.py.")
    log(f"Capítulo: {capitulo}")

    program_date = cortar_clip.program_date_from_name(mkv)
    fecha_dir = config.CLIPS_DIR / program_date
    hechas = sorted(fecha_dir.glob("vivo-*")) if fecha_dir.exists() else []
    n_cuna = len(hechas)  # numeración vivo-NN del día (previa incluida)
    n_otras = 0  # cuñas de otra grabación del día: no cuentan para el tope de esta
    rangos = []
    for h in hechas:
        try:
            md = json.loads((h / "metadata.json").read_text(encoding="utf-8"))
            if md.get("video_fuente") and Path(md["video_fuente"]).stem != mkv.stem:
                n_otras += 1
                continue  # cuña de otra grabación del día (la previa)
            rangos.append((cortar_clip.parse_time(md["timestamp_inicio"]), cortar_clip.parse_time(md["timestamp_fin"])))
        except Exception:  # noqa: BLE001
            pass

    tr = Transcriptor(args.modelo)
    transcrito = args.desde  # hasta dónde hay transcripción
    revisado = args.desde    # hasta dónde ya se buscó cuña
    t_sim0 = time.time()
    sin_cambio = 0
    estado_path = trabajo / "estado.json"

    while True:
        if simulando:
            Ctx.dur = args.desde + (time.time() - t_sim0) * args.velocidad
            if args.hasta and Ctx.dur >= args.hasta:
                Ctx.dur = args.hasta
            terminada = bool(args.hasta) and Ctx.dur >= args.hasta
        else:
            nueva = duracion_viva(mkv, obs)
            sin_cambio = sin_cambio + 1 if nueva <= Ctx.dur + 0.5 else 0
            Ctx.dur = max(Ctx.dur, nueva)
            terminada = (obs.ok and not obs.grabando and Ctx.dur > 0) or sin_cambio > 12

        fin_tramo = Ctx.dur - 3
        if fin_tramo - transcrito >= args.intervalo or (terminada and fin_tramo - transcrito > 20):
            t0 = max(args.desde, transcrito - 8)
            reloj = time.time()
            try:
                nuevos = tr.tramo(mkv, t0, fin_tramo, trabajo / "tramo.wav")
            except Exception as e:  # noqa: BLE001
                log(f"Transcripción del tramo falló: {e}")
                nuevos = []
            ultimo_fin = Ctx.segments[-1]["end"] if Ctx.segments else 0
            nuevos = [s for s in nuevos if s["start"] >= ultimo_fin - 0.8]
            Ctx.segments.extend(nuevos)
            transcrito = fin_tramo
            (trabajo / "transcripcion.json").write_text(json.dumps({"segments": Ctx.segments}, ensure_ascii=False),
                                                       encoding="utf-8")
            (trabajo / "escenas.json").write_text(json.dumps(obs.escenas, ensure_ascii=False), encoding="utf-8")
            if obs.coleccion:
                (trabajo / "coleccion.json").write_text(json.dumps({"nombre": obs.coleccion, "archivo": obs.coleccion.replace(" ", "_") + ".json"}, ensure_ascii=False), encoding="utf-8")
            log(f"Transcrito hasta {transcrito / 60:.1f} min (+{len(nuevos)} segmentos, {time.time() - reloj:.0f} s).")

            # buscar cuña en los últimos minutos (dejando fuera los últimos 15 s, que pueden seguir)
            if n_cuna - n_otras < args.max_cunas and Ctx.segments and (transcrito - revisado >= 200 or terminada):
                desde_t = max(revisado - 60, rangos[-1][1] if rangos else 0)
                hasta_t = transcrito - 15
                idx = [i for i, s in enumerate(Ctx.segments) if s["start"] >= desde_t and s["end"] <= hasta_t]
                if len(idx) >= 5:
                    try:
                        cands = detectar(Ctx.segments, idx[0], idx[-1] + 1, args.dur_min, args.dur_max)
                    except Exception as e:  # noqa: BLE001
                        log(f"Detección falló: {e}")
                        cands = []
                    revisado = hasta_t
                    if not cands:
                        log(f"Sin cuña entre {desde_t / 60:.1f} y {hasta_t / 60:.1f} min.")
                    for c in cands:
                        solapa = any(not (c.timestamp_fin < a or c.timestamp_inicio > b) for a, b in rangos)
                        log(f"Candidata {c.timestamp_inicio / 60:.1f}-{c.timestamp_fin / 60:.1f} min, "
                            f"puntaje {c.puntaje}: {c.razon}")
                        if solapa or (c.puntaje or 0) < args.umbral:
                            log("  (no llega al umbral o se repite)")
                            continue
                        if rangos and (c.puntaje or 0) < 9 and c.timestamp_inicio - rangos[-1][1] < args.separacion * 60:
                            log(f"  (muy cerca de la anterior: espero {args.separacion:.0f} min entre cuñas salvo puntaje 9+)")
                            continue
                        n_cuna += 1
                        nombre = f"vivo-{n_cuna:02d}"
                        Ctx.clip = (c.timestamp_inicio, c.timestamp_fin)
                        reloj = time.time()
                        try:
                            res = cortar_clip.cortar_y_publicar(
                                mkv, c.timestamp_inicio, c.timestamp_fin, nombre, razon=MARCA_VIVO + (MARCA_PREVIA if Ctx.previa else "") + c.razon,
                                publicar_clip=not args.sin_publicar, capitulo=capitulo)
                            rangos.append((c.timestamp_inicio, c.timestamp_fin))
                            log(f"CUÑA {nombre} lista en {time.time() - reloj:.0f} s: {res}")
                            if res and not res.get("sin_publicar"):
                                avisar_pc("Cuña lista para aprobar", f"{nombre}: {c.razon[:120]}")
                        except Exception as e:  # noqa: BLE001
                            log(f"Cortar/subir {nombre} falló: {e}\n{traceback.format_exc()}")
            estado_path.write_text(json.dumps({
                "grabacion": str(mkv), "transcrito_min": round(transcrito / 60, 1), "cunas": n_cuna,
                "obs": obs.ok, "escena": obs.escenas[-1][1] if obs.escenas else None,
                "congestion": obs.congestion, "hora": dt.datetime.now().isoformat(timespec="seconds"),
            }, ensure_ascii=False), encoding="utf-8")

        if terminada and fin_tramo - transcrito <= 20:
            (trabajo / "escenas.json").write_text(json.dumps(obs.escenas, ensure_ascii=False), encoding="utf-8")
            log(f"La grabación terminó. {n_cuna} cuña(s). El martes se procesa todo como siempre.")
            if args.previa and not simulando:
                mover_a_descartadas(mkv)
            break
        time.sleep(5)


if __name__ == "__main__":
    main()
