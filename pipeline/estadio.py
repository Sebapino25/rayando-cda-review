"""Estadio: clips desde la cancha a la app, sin editor humano.

El equipo graba en el estadio y sube los videos a Drive desde el celular. Este
script corre en el PC de Seba (Drive para escritorio en G:), toma cada video
nuevo, lo deja vertical con logo, título y subtítulos, y lo registra como
pendiente en la app de La Herramienta (Rayando y SPA) sin pasar por YouTube.
Además arma resúmenes (previa, entretiempo, post partido y a pedido).

Comandos:
  py estadio.py preparar                 crea carpetas de Drive y copia logos/fuentes
  py estadio.py vigilar [--inicio 18:00] [--sin-subir]
  py estadio.py fuente <video> --marcas rayando,spa [--sin-subir]
  py estadio.py resumen --marca rayando --fase entretiempo [--sin-subir]

Reglas (pedido de Seba, 12 dic 2026):
- Lo de «Subir aquí · Rayando» sale en Rayando y también en SPA; lo de SPA no pasa
  a Rayando (así el material de Samuel nunca va a Rayando con su voz).
- Título abajo, justo sobre la franja segura de Instagram; sube bajo el logo si
  abajo hay una cara. Logo arriba a la derecha, pegado a la línea de seguridad.
- Máximo 2 renders a la vez. Nada se publica: todo queda «pendiente» en la app.
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import re
import shutil
import subprocess
import sys
import time
import traceback
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

AQUI = Path(__file__).resolve().parent
PY = sys.executable

DRIVE = Path(os.environ.get("ESTADIO_DRIVE", r"G:\Mi unidad\Final Copa Chile 13 dic"))
TRABAJO = Path(os.environ.get("ESTADIO_TRABAJO", r"C:\Audiovisual\estadio-2026-12-13"))
AGENCIA = Path(r"C:\Proyectos\Agencia-del-Barrio")
FECHA = os.environ.get("ESTADIO_FECHA", "2026-12-13")
SEMANA = os.environ.get("ESTADIO_SEMANA", FECHA)   # columna semana de clips (fecha); pruebas: una fecha vieja
RAZON_MARCA = "[ESTADIO]"  # la app y publicar-clip reconocen los clips del estadio por esta marca

# Una carpeta por persona. René graba solo la U (Rayando y SPA); Samuel manda material de otras
# partes (solo SPA, nunca Rayando); Cristian y Seba graban a los dos equipos: la IA mira las
# camisetas y lo de Colo-Colo va solo a SPA (ver equipo_ia).
SUBIR = {"rene": DRIVE / "Subir aquí · René", "cristian": DRIVE / "Subir aquí · Cristian",
         "seba": DRIVE / "Subir aquí · Seba", "samuel": DRIVE / "Subir aquí · Samuel"}
DESTINO = {"rene": ["rayando", "spa"], "cristian": ["auto"], "seba": ["auto"], "samuel": ["spa"]}
LISTOS = {"rayando": DRIVE / "Listos · Rayando", "spa": DRIVE / "Listos · SPA"}
PEDIR = DRIVE / "Pedir resumen"
EXT_VIDEO = {".mp4", ".mov", ".m4v", ".3gp", ".mkv", ".webm", ".avi", ".hevc"}

W, H = 1080, 1920
FPS = 30
ABAJO = 1920 - 1378          # el borde de abajo del título queda justo sobre la franja segura de IG
LOGO_ANCHO, LOGO_DERECHA, LOGO_ARRIBA = 260, 75, 250
CORTO = float(os.environ.get("ESTADIO_CORTO", "15"))   # bajo esto, el clip no sale solo
MAX_MOMENTO = 75.0


def solo_resumen() -> bool:
    """13 dic 17:45, Seba: mal internet, no más shorts sueltos; todo el material va solo a los resúmenes."""
    return (TRABAJO / "solo-resumen").exists()           # más largo que esto se recorta a la ventana más intensa
VENTANA_MOMENTO = 45.0

MARCAS = {
    "rayando": {
        "nombre": "Rayando el CDA",
        "logo": AGENCIA / "clientes/rayando-el-cda/logo.png",
        "caja": "&H00EA8204",      # azul #0482EA (BGR)
        "acento": "&H00120BFC",    # rojo
        "hashtags": "#RayandoElCDA #LaU #UdeChile #FinalCopaChile #CopaChile",
        "tono": ("Rayando el CDA es un medio de hinchas de la Universidad de Chile (la U). "
                 "Hablas como hincha azul: cercano, emocionado, con humor. Puedes bromear contra "
                 "Colo-Colo, pero sin insultos ni groserías."),
        "musica": AGENCIA / "contenido/musica/Urbana/atlasaudio-90s-hip-hop-617537.mp3",
    },
    "spa": {
        "nombre": "Siempre Pasa Algo",
        "logo": AGENCIA / "clientes/siempre-pasa-algo/logo-thumbnail.png",
        "caja": "&H00E8D022",      # cian #22D0E8
        "acento": "&H00DC32E4",    # magenta #E432DC
        "hashtags": "#SiemprePasaAlgo #FinalCopaChile #CopaChile #UdeChile #ColoColo",
        "tono": ("Siempre Pasa Algo es un medio de humor sobre el lado B del fútbol chileno. Es "
                 "transversal: cubre a la U y a Colo-Colo por igual, sin tomar partido. Tono "
                 "irreverente, cercano y chileno."),
        "musica": AGENCIA / "contenido/musica/Urbana/atlasaudio-90s-hip-hop-617537.mp3",
    },
}
TITULOS_RESUMEN = {
    "previa": "ASÍ SE VIVE LA PREVIA",
    "entretiempo": "ASÍ VA LA FINAL",
    "final": "ASÍ SE VIVIÓ LA FINAL",
    "pedido": "LO ÚLTIMO DESDE RANCAGUA",
}
FUENTES = AGENCIA / "tools/audiovisual/fuentes_subtitulos"
FUENTE = "SubMontserrat800"
MODELO_IA = "claude-opus-4-8"


# ---------------------------------------------------------------- utilidades
def log(msg: str) -> None:
    linea = f"[{dt.datetime.now():%H:%M:%S}] {msg}"
    print(linea, flush=True)
    try:
        TRABAJO.mkdir(parents=True, exist_ok=True)
        with open(TRABAJO / "estadio.log", "a", encoding="utf-8") as f:
            f.write(linea + "\n")
    except OSError:
        pass


def ff(args: list[str], **kw) -> None:
    cmd = ["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", *args]
    r = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace", **kw)
    if r.returncode != 0:
        raise RuntimeError(f"ffmpeg falló: {r.stderr[-1500:]}")


def probe(path: Path) -> dict:
    r = subprocess.run(["ffprobe", "-v", "error", "-print_format", "json", "-show_streams", "-show_format", str(path)],
                       capture_output=True, text=True, encoding="utf-8", errors="replace")
    if r.returncode != 0:
        raise RuntimeError(f"ffprobe no pudo leer {path.name}: {r.stderr[-400:]}")
    d = json.loads(r.stdout)
    v = next((s for s in d["streams"] if s["codec_type"] == "video"), None)
    if not v:
        raise RuntimeError(f"{path.name} no tiene video")
    w, h = int(v["width"]), int(v["height"])
    rot = 0
    for sd in v.get("side_data_list", []) or []:
        if "rotation" in sd:
            rot = int(float(sd["rotation"]))
    rot = int(v.get("tags", {}).get("rotate", rot) or rot)
    if abs(rot) % 180 == 90:
        w, h = h, w
    dur = float(d["format"].get("duration") or v.get("duration") or 0)
    audio = any(s["codec_type"] == "audio" for s in d["streams"])
    return {"w": w, "h": h, "dur": dur, "audio": audio}


def ts(x: float) -> str:
    x = max(0.0, x)
    return f"{int(x // 3600)}:{int(x % 3600 // 60):02d}:{x % 60:05.2f}"


def esc_filtro(p: Path) -> str:
    return p.as_posix().replace(":", "\\:")


class Candado:
    """Candado entre procesos (archivo exclusivo). Whisper usa la GPU de 4 GB: uno a la vez."""

    def __init__(self, nombre: str):
        self.p = TRABAJO / f".{nombre}.lock"
        self.fd = None

    def __enter__(self):
        TRABAJO.mkdir(parents=True, exist_ok=True)
        while True:
            try:
                self.fd = os.open(self.p, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
                os.write(self.fd, str(os.getpid()).encode())
                return self
            except FileExistsError:
                try:
                    if time.time() - self.p.stat().st_mtime > 900:  # candado huérfano
                        self.p.unlink()
                        continue
                except OSError:
                    pass
                time.sleep(1)

    def __exit__(self, *a):
        os.close(self.fd)
        try:
            self.p.unlink()
        except OSError:
            pass


# ---------------------------------------------------------------- preparar
def preparar() -> None:
    for p in [*SUBIR.values(), *LISTOS.values(), PEDIR]:
        p.mkdir(parents=True, exist_ok=True)
    leeme = DRIVE / "LÉEME.txt"
    if not leeme.exists():
        leeme.write_text(
            "FINAL COPA CHILE, U vs Colo-Colo (13 dic)\n\n"
            "1. Graba clips cortos (10 a 40 s), en HORIZONTAL y en 1080p (no 4K).\n"
            "   Excepción: si alguien habla a cámara para un short, en vertical.\n"
            "2. Cada uno sube TODO lo que grabe a su carpeta, desde la app de Drive:\n"
            "   «Subir aquí · René», «· Cristian», «· Seba» y «· Samuel».\n"
            "   No hay que elegir cuenta: el PC mira si el clip es de la U o de Colo-Colo.\n"
            "   Lo de la U va a Rayando y a SPA; lo de Colo-Colo, solo a SPA. Lo de\n"
            "   Samuel (material de otras partes) va solo a SPA.\n"
            "3. Cada video es un momento: el PC lo pasa a vertical, le pone logo, título y\n"
            "   subtítulos y lo deja pendiente en la app de La Herramienta para aprobarlo\n"
            "   y publicarlo. Rayando aprueba desde el estadio; SPA lo aprueba Samuel.\n"
            "4. Resúmenes automáticos a las 17:40, 18:52 y 20:05. ¿Uno extra? Sube\n"
            "   cualquier foto a «Pedir resumen».\n"
            "5. No grabes la pantalla del estadio ni la transmisión de TV, y ojo con\n"
            "   niños en primer plano.\n"
            "Los videos editados también quedan en «Listos · Rayando» y «Listos · SPA».\n",
            encoding="utf-8")
    log(f"Carpetas listas en {DRIVE}")


# ---------------------------------------------------------------- análisis
def audio_rms(src: Path, paso: float = 0.5):
    import numpy as np
    r = subprocess.run(["ffmpeg", "-v", "error", "-i", str(src), "-vn", "-ac", "1", "-ar", "8000", "-f", "s16le", "-"],
                       capture_output=True)
    a = np.frombuffer(r.stdout, dtype=np.int16).astype(np.float32) / 32768.0
    n = int(8000 * paso)
    if len(a) < n:
        return np.zeros(1)
    a = a[: len(a) // n * n].reshape(-1, n)
    return np.sqrt((a ** 2).mean(axis=1) + 1e-12)


def mejor_ventana(src: Path, dur: float, largo: float) -> float:
    """Inicio de la ventana de `largo` segundos con más energía (el grito del gol, el canto)."""
    import numpy as np
    if dur <= largo:
        return 0.0
    rms = audio_rms(src)
    k = max(1, int(largo / 0.5))
    if len(rms) <= k:
        return 0.0
    suma = np.convolve(rms, np.ones(k), mode="valid")
    return float(np.argmax(suma) * 0.5)


def transcribir(wav: Path) -> list[dict]:
    """Palabras confiables (voz clara). En el estadio Whisper inventa letras de cánticos:
    se botan los segmentos dudosos."""
    from faster_whisper import WhisperModel
    # En este PC la GPU no tiene cuBLAS para Whisper (falla en la primera pasada): CPU int8.
    with Candado("whisper"):
        m = WhisperModel(os.environ.get("ESTADIO_WHISPER", "medium"), device="cpu", compute_type="int8",
                         cpu_threads=6)
        segs, _ = m.transcribe(str(wav), language="es", vad_filter=True, word_timestamps=True, beam_size=5,
                               initial_prompt="Final de la Copa Chile, Universidad de Chile contra Colo-Colo, en Rancagua.")
        segs = list(segs)
        palabras = []
        for s in segs:
            if s.no_speech_prob > 0.5 or s.avg_logprob < -0.75 or s.compression_ratio > 2.2:
                continue
            for p in s.words or []:
                if p.probability >= 0.45:
                    palabras.append({"p": p.word.strip(), "i": float(p.start), "f": float(p.end)})
    return palabras


def frases(palabras: list[dict], maxc: int = 28) -> list[list]:
    out, cur = [], []
    for k, p in enumerate(palabras):
        cur.append(p)
        largo = sum(len(x["p"]) + 1 for x in cur)
        sig = palabras[k + 1] if k + 1 < len(palabras) else None
        if (sig is None or largo + len(sig["p"]) + 1 > maxc or p["p"].endswith((".", "?", "!"))
                or (sig and sig["i"] - p["f"] > 0.45)):
            out.append([cur[0]["i"], cur[-1]["f"] + 0.15, " ".join(x["p"] for x in cur).strip(" ,").upper()])
            cur = []
    for i in range(len(out) - 1):
        if out[i][1] > out[i + 1][0] or out[i + 1][0] - out[i][1] < 0.3:
            out[i][1] = out[i + 1][0]
    return out


def caras_abajo(base: Path, dur: float) -> bool:
    """¿Hay una cara en la franja donde va el texto? Entonces el texto sube bajo el logo."""
    try:
        import cv2
    except ImportError:
        return False
    det = cv2.CascadeClassifier(cv2.data.haarcascades + "haarcascade_frontalface_default.xml")
    cap = cv2.VideoCapture(str(base))
    golpes, total = 0, 0
    for t in [dur * f for f in (0.15, 0.35, 0.55, 0.75, 0.9)]:
        cap.set(cv2.CAP_PROP_POS_MSEC, t * 1000)
        ok, img = cap.read()
        if not ok:
            continue
        total += 1
        gris = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
        for (x, y, w, h) in det.detectMultiScale(gris, 1.15, 6, minSize=(110, 110)):
            if y + h > 1378 - 420 and y < 1378:
                golpes += 1
                break
    cap.release()
    return total > 0 and golpes / total >= 0.4


def cuadros(base: Path, dur: float, carpeta: Path) -> list[Path]:
    out = []
    for i, f in enumerate((0.2, 0.5, 0.8)):
        p = carpeta / f"cuadro{i}.jpg"
        try:
            ff(["-ss", f"{dur * f:.2f}", "-i", str(base), "-frames:v", "1", "-vf", "scale=540:-2", "-q:v", "4", str(p)])
            out.append(p)
        except RuntimeError:
            pass
    return out


def textos_ia(marca: str, transcripcion: str, imagenes: list[Path], resumen: bool = False) -> dict:
    """Título (corto, abajo del video) y copy de Instagram, con la IA mirando cuadros y audio."""
    import base64
    m = MARCAS[marca]
    respaldo = {"titulo": "FINAL COPA CHILE", "copy": "Desde Rancagua, la final de la Copa Chile."}
    try:
        import anthropic
        from dotenv import load_dotenv
        load_dotenv(AQUI / ".env")
        cli = anthropic.Anthropic()
        contenido = []
        for p in imagenes[:3]:
            contenido.append({"type": "image", "source": {"type": "base64", "media_type": "image/jpeg",
                                                          "data": base64.b64encode(p.read_bytes()).decode()}})
        que = "un resumen de varios momentos" if resumen else "un momento grabado con el celular"
        contenido.append({"type": "text", "text": (
            f"{m['tono']}\n\nEstamos en el estadio El Teniente de Rancagua, en la final de la Copa Chile "
            f"entre la U y Colo-Colo. Estos cuadros son de {que} para Instagram.\n"
            f"Lo que se oye (puede venir vacío o con errores): «{transcripcion[:1500]}»\n\n"
            "Escribe en español de Chile, con tuteo y sin voseo, sin doble guion y sin inventar "
            "resultados, goles ni nombres que no se vean o se oigan con claridad.\n"
            "Responde SOLO un JSON: {\"titulo\": \"...\", \"copy\": \"...\"}\n"
            "- titulo: 2 a 5 palabras, máximo 24 caracteres, en MAYÚSCULAS, sin emojis ni hashtags.\n"
            "- copy: 1 o 2 frases para el texto de la publicación, con 1 emoji como máximo, sin hashtags.")})
        r = cli.messages.create(model=MODELO_IA, max_tokens=300, messages=[{"role": "user", "content": contenido}])
        txt = "".join(b.text for b in r.content if getattr(b, "type", "") == "text")
        j = json.loads(re.search(r"\{.*\}", txt, re.S).group(0))
        titulo = re.sub(r"\s+", " ", str(j.get("titulo", ""))).strip().upper().replace("--", "-")[:30]
        copy = str(j.get("copy", "")).strip().replace("--", ",")
        return {"titulo": titulo or respaldo["titulo"], "copy": copy or respaldo["copy"]}
    except Exception as e:  # noqa: BLE001
        log(f"  IA sin respuesta ({e}); título de respaldo")
        return respaldo


def equipo_ia(transcripcion: str, imagenes: list[Path]) -> str:
    """¿De qué hinchada o equipo es el clip? 'u', 'colo-colo' o 'neutro' (no se sabe, o se ven los dos).
    Solo 'colo-colo' saca el clip de Rayando: lo dudoso entra y se filtra al aprobar."""
    import base64
    try:
        import anthropic
        from dotenv import load_dotenv
        load_dotenv(AQUI / ".env")
        contenido = [{"type": "image", "source": {"type": "base64", "media_type": "image/jpeg",
                                                  "data": base64.b64encode(p.read_bytes()).decode()}}
                     for p in imagenes[:3]]
        contenido.append({"type": "text", "text": (
            "Cuadros de un clip grabado en la final de la Copa Chile entre la Universidad de Chile "
            "(camiseta azul, a veces con rojo; hinchas de azul) y Colo-Colo (camiseta blanca con negro; "
            "hinchas de blanco y negro).\n"
            f"Lo que se oye (puede venir vacío o con errores): «{transcripcion[:800]}»\n\n"
            "¿El protagonista del clip es de la U, de Colo-Colo, o no se puede saber? Si se ven los dos "
            "equipos jugando, o es algo general del estadio, responde neutro. Responde SOLO una palabra: "
            "u, colo-colo o neutro.")})
        r = anthropic.Anthropic().messages.create(model=MODELO_IA, max_tokens=10,
                                                  messages=[{"role": "user", "content": contenido}])
        txt = "".join(b.text for b in r.content if getattr(b, "type", "") == "text").strip().lower()
        if "colo" in txt:
            return "colo-colo"
        if re.match(r"^\W*u\b", txt):
            return "u"
        return "neutro"
    except Exception as e:  # noqa: BLE001
        log(f"  IA no clasificó el equipo ({e}); queda neutro")
        return "neutro"


def foco_ia(src: Path, t0: float, dur: float, transcripcion: str, carpeta: Path) -> float | None:
    """Centro horizontal (0 a 1) del recorte vertical: la IA mira el cuadro horizontal completo y lo
    que se dice, y busca a la persona de la que se habla (un jugador va con ropa deportiva o recién
    salido del camarín). None si no hay foco claro: entonces se usa el centro."""
    import base64
    try:
        import anthropic
        from dotenv import load_dotenv
        load_dotenv(AQUI / ".env")
        contenido = []
        for i, f in enumerate((0.25, 0.5, 0.75)):
            p = carpeta / f"horizontal{i}.jpg"
            ff(["-ss", f"{t0 + dur * f:.2f}", "-i", str(src), "-frames:v", "1", "-vf", "scale=960:-2",
                "-q:v", "4", str(p)])
            contenido.append({"type": "image", "source": {"type": "base64", "media_type": "image/jpeg",
                                                          "data": base64.b64encode(p.read_bytes()).decode()}})
        contenido.append({"type": "text", "text": (
            "Tres cuadros de un clip horizontal grabado con el celular en un estadio de fútbol. "
            "Hay que recortarlo a vertical (una franja de un tercio del ancho), así que necesito saber "
            "dónde está el protagonista.\n"
            f"Lo que se oye (puede venir vacío o con errores): «{transcripcion[:1200]}»\n\n"
            "El protagonista es la persona o cosa de la que se habla. Si se nombra a alguien (por ejemplo "
            "un jugador), búscalo: un futbolista va con ropa deportiva, buzo del club o recién salido del "
            "camarín, no es un hincha cualquiera que pasa cerca de la cámara. Si no se habla de nadie, el "
            "protagonista es lo que la cámara sigue. Quien graba suele dejarlo al medio.\n"
            "Responde SOLO un JSON: {\"x\": número de 0 a 1 con el centro horizontal del protagonista "
            "(0 izquierda, 1 derecha), o null si no hay uno claro}")})
        r = anthropic.Anthropic().messages.create(model=MODELO_IA, max_tokens=60,
                                                  messages=[{"role": "user", "content": contenido}])
        txt = "".join(b.text for b in r.content if getattr(b, "type", "") == "text")
        x = json.loads(re.search(r"\{.*\}", txt, re.S).group(0)).get("x")
        if x is None:
            return None
        x = float(x)
        log(f"  foco de la IA: x={x:.2f}")
        return min(1.0, max(0.0, x))
    except Exception as e:  # noqa: BLE001
        log(f"  IA sin foco ({e}); recorte al centro")
        return None


# ---------------------------------------------------------------- render
def centro_recorte(src: Path, info: dict, t0: float, dur: float) -> float:
    """Centro horizontal (0 a 1) del recorte vertical de un video horizontal: la mediana
    de las caras grandes que se ven en el clip; sin caras, el centro del cuadro."""
    try:
        import cv2
    except ImportError:
        return 0.5
    frontal = cv2.CascadeClassifier(cv2.data.haarcascades + "haarcascade_frontalface_default.xml")
    perfil = cv2.CascadeClassifier(cv2.data.haarcascades + "haarcascade_profileface.xml")
    cap = cv2.VideoCapture(str(src))
    centros = []
    for f in (0.1, 0.25, 0.4, 0.55, 0.7, 0.85):
        cap.set(cv2.CAP_PROP_POS_MSEC, (t0 + dur * f) * 1000)
        ok, img = cap.read()
        if not ok:
            continue
        alto, ancho = img.shape[:2]
        esc = 960 / ancho if ancho > 960 else 1.0
        gris = cv2.cvtColor(cv2.resize(img, None, fx=esc, fy=esc) if esc < 1 else img, cv2.COLOR_BGR2GRAY)
        caras = []
        for det in (frontal, perfil):
            caras += [tuple(c) for c in det.detectMultiScale(gris, 1.12, 6, minSize=(40, 40))]
        if caras:
            x, y, w, h = max(caras, key=lambda c: c[2] * c[3])   # la cara más grande del cuadro
            centros.append((x + w / 2) / gris.shape[1])
    cap.release()
    if not centros:
        return 0.5
    centros.sort()
    return centros[len(centros) // 2]


def base_vertical(src: Path, info: dict, t0: float, dur: float, out: Path, transcripcion: str = "",
                  carpeta: Path | None = None) -> None:
    """Vertical 1080x1920 sin textos, audio a -14 LUFS. Horizontal: recorte sobre las caras
    (ESTADIO_HORIZONTAL=difuminado vuelve al cuadro entero sobre fondo difuminado)."""
    vertical = info["h"] >= info["w"] * 1.2
    if vertical:
        vf = (f"scale={W}:{H}:force_original_aspect_ratio=increase:flags=lanczos,crop={W}:{H},"
              f"fps={FPS},format=yuv420p,setsar=1")
        fc = f"[0:v]{vf}[v]"
    elif os.environ.get("ESTADIO_HORIZONTAL", "recorte") == "recorte":
        # Recorte vertical fijo sobre las caras: se usa una franja de 9:16 del cuadro y se
        # agranda (en 1080p, casi el doble). Un enfoque suave compensa algo de esa pérdida.
        cx = foco_ia(src, t0, dur, transcripcion, carpeta or out.parent)
        if cx is None:
            cx = 0.5   # el equipo graba con el protagonista al medio
        fc = (f"[0:v]crop=trunc(ih*9/16/2)*2:ih:"
              f"'max(0,min(iw-ow,{cx:.4f}*iw-ow/2))':0,"
              f"scale={W}:{H}:flags=lanczos,unsharp=5:5:0.5:5:5:0,"
              f"fps={FPS},format=yuv420p,setsar=1[v]")
    else:
        fc = (f"[0:v]split[a][b];[a]scale={W}:{H}:force_original_aspect_ratio=increase,crop={W}:{H},"
              f"gblur=sigma=30,eq=brightness=-0.08[fondo];[b]scale={W}:-2:flags=lanczos[frente];"
              f"[fondo][frente]overlay=0:(H-h)/2,fps={FPS},format=yuv420p,setsar=1[v]")
    if info["audio"]:
        audio = ["-map", "0:a:0", "-af", "loudnorm=I=-14:TP=-1.5:LRA=11,aresample=48000"]
    else:
        audio = ["-f", "lavfi", "-t", f"{dur}", "-i", "anullsrc=r=48000:cl=stereo", "-map", "1:a"]
    args = ["-ss", f"{t0:.3f}", "-t", f"{dur:.3f}", "-i", str(src)]
    if not info["audio"]:
        args += audio[:6]
        audio = audio[6:]
    ff([*args, "-filter_complex", fc, "-map", "[v]", *audio,
        "-c:v", "h264_nvenc", "-preset", "p5", "-rc", "vbr", "-cq", "19", "-b:v", "0", "-maxrate", "12M", "-bufsize", "24M",
        "-c:a", "pcm_s16le", "-shortest", str(out)])


def logo_png(marca: str) -> Path:
    from PIL import Image
    p = TRABAJO / "assets" / f"logo-{marca}.png"
    if not p.exists():
        p.parent.mkdir(parents=True, exist_ok=True)
        im = Image.open(MARCAS[marca]["logo"]).convert("RGBA")
        im = im.crop(im.getbbox())
        im = im.resize((LOGO_ANCHO, round(im.height * LOGO_ANCHO / im.width)), Image.LANCZOS)
        im.save(p)
    return p


def escribir_ass(marca: str, titulo: str, subs: list[list], dur: float, arriba: bool, destino: Path,
                 titulo_hasta: float | None = None) -> None:
    m = MARCAS[marca]
    blanco, negro = "&H00FFFFFF", "&H00000000"
    if arriba:   # cara abajo: el texto sube y queda bajo el logo
        y_tit, al = 250 + 300, 8
        y_sub = y_tit + 150
        estilos = [
            f"Style: Titulo,{FUENTE},76,{blanco},{blanco},{m['caja']},{negro},0,0,0,0,100,100,2,0,3,20,0,{al},60,60,{y_tit},1",
            f"Style: Sub,{FUENTE},58,{blanco},{blanco},&H64000000,&H64000000,0,0,0,0,100,100,1,0,3,12,0,{al},80,80,{y_sub},1",
        ]
    else:
        estilos = [
            f"Style: Titulo,{FUENTE},76,{blanco},{blanco},{m['caja']},{negro},0,0,0,0,100,100,2,0,3,20,0,2,60,60,{ABAJO + 20},1",
            f"Style: Sub,{FUENTE},58,{blanco},{blanco},&H64000000,&H64000000,0,0,0,0,100,100,1,0,3,12,0,2,80,80,{ABAJO + 175},1",
        ]
    cab = ("[Script Info]\nScriptType: v4.00+\nPlayResX: 1080\nPlayResY: 1920\nWrapStyle: 0\nScaledBorderAndShadow: yes\n\n"
           "[V4+ Styles]\nFormat: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, "
           "Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, "
           "MarginL, MarginR, MarginV, Encoding\n" + "\n".join(estilos) +
           "\n\n[Events]\nFormat: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text\n")
    pop = r"{\fad(120,0)\fscx80\fscy80\t(0,150,\fscx104\fscy104)\t(150,240,\fscx100\fscy100)}"
    ev = [f"Dialogue: 2,{ts(0.05)},{ts(titulo_hasta or dur)},Titulo,,0,0,0,,{pop}{titulo}"]
    for a, b, txt in subs:
        if b > a + 0.1:
            ev.append(f"Dialogue: 0,{ts(a)},{ts(min(b, dur))},Sub,,0,0,0,,{txt}")
    destino.write_text(cab + "\n".join(ev) + "\n", encoding="utf-8")


def render_final(base: Path, marca: str, ass: Path, out: Path, audio: Path | None = None) -> None:
    lg = logo_png(marca)
    subs = f"subtitles=filename='{esc_filtro(ass)}':fontsdir='{esc_filtro(FUENTES)}'"
    fc = (f"[0:v][1:v]overlay=W-w-{LOGO_DERECHA}:{LOGO_ARRIBA}[b];[b]{subs},format=yuv420p[v]")
    entrada_audio = ["-i", str(audio)] if audio else []
    mapa_audio = "2:a" if audio else "0:a"
    ff(["-i", str(base), "-i", str(lg), *entrada_audio, "-filter_complex", fc, "-map", "[v]", "-map", mapa_audio,
        "-c:v", "h264_nvenc", "-preset", "p5", "-rc", "vbr", "-cq", "23", "-b:v", "0", "-maxrate", "4500k", "-bufsize", "9M",
        "-pix_fmt", "yuv420p", "-color_primaries", "bt709", "-color_trc", "bt709", "-colorspace", "bt709",
        "-c:a", "aac", "-b:a", "192k", "-ar", "48000", "-shortest", "-movflags", "+faststart", str(out)])


# ---------------------------------------------------------------- subir a la app
def _aprobados(ids: list[str]) -> None:
    """Corre con PROGRAMA=<marca>: imprime cuáles de esos clips están aprobados o publicados."""
    import config  # noqa: F401
    import publicar
    from dotenv import load_dotenv
    load_dotenv(AQUI / ".env")
    if config.PROGRAMA != "rayando":
        load_dotenv(AQUI / f".env.{config.PROGRAMA}", override=True)
    sb = publicar.get_supabase_client()
    filas = sb.table(config.SUPABASE_TABLE).select("id,estado,publicado").in_("id", ids).execute().data
    print(json.dumps([f["id"] for f in filas if f.get("publicado") or f.get("estado") == "aprobado"]))


def mixtos_aprobados_rayando(claves: list[str]) -> set[str]:
    """Clips de la carpeta mixta (Cristian y Seba) que alguien aprobó en Rayando: solo esos entran a
    los resúmenes de Rayando, para que no se cuele nada de Colo-Colo."""
    ids = {}
    for c in claves:
        f = TRABAJO / "fuentes" / c / "subido-rayando.json"
        if f.exists():
            ids[json.loads(f.read_text(encoding="utf-8"))["supabase_id"]] = c
    if not ids:
        return set()
    r = subprocess.run([PY, str(AQUI / "estadio.py"), "_aprobados", ",".join(ids)], cwd=AQUI,
                       env=dict(os.environ, PROGRAMA="rayando", PYTHONIOENCODING="utf-8"),
                       capture_output=True, text=True, encoding="utf-8", errors="replace")
    try:
        return {ids[i] for i in json.loads(r.stdout.strip().splitlines()[-1])}
    except Exception:  # noqa: BLE001
        log(f"No pude revisar los aprobados de Rayando: {(r.stdout + r.stderr)[-400:]}")
        return set()


def subir_app(marca: str, carpeta: Path, video: Path, portada: Path, meta: dict, con_youtube: bool) -> dict:
    """Corre en un proceso aparte con PROGRAMA=<marca>: config y .env de cada programa no se mezclan."""
    env = dict(os.environ, PROGRAMA=marca)
    pedido = carpeta / f"subir-{marca}.json"
    pedido.write_text(json.dumps({"video": str(video), "portada": str(portada), "meta": meta,
                                  "con_youtube": con_youtube}, ensure_ascii=False), encoding="utf-8")
    r = subprocess.run([PY, str(AQUI / "estadio.py"), "_subir", str(pedido)], env=env, cwd=AQUI,
                       capture_output=True, text=True, encoding="utf-8", errors="replace")
    if r.returncode != 0:
        raise RuntimeError(f"subida a la app ({marca}) falló: {(r.stdout + r.stderr)[-1200:]}")
    return json.loads((carpeta / f"subido-{marca}.json").read_text(encoding="utf-8"))


def _subir(pedido_path: Path) -> None:
    import config  # noqa: F401  (carga el .env del programa según PROGRAMA)
    import publicar
    from dotenv import load_dotenv
    load_dotenv(AQUI / ".env")
    if config.PROGRAMA != "rayando":
        load_dotenv(AQUI / f".env.{config.PROGRAMA}", override=True)
    pedido = json.loads(Path(pedido_path).read_text(encoding="utf-8"))
    meta = pedido["meta"]
    video, portada = Path(pedido["video"]), Path(pedido["portada"])
    nombre = meta["nombre"]
    ruta = f"estadio-{FECHA}/{nombre}"
    youtube_id = None
    if pedido["con_youtube"] and os.environ.get("ESTADIO_YOUTUBE", "1") != "0" and not publicar.youtube_faltante():
        try:
            youtube_id = publicar.subir_youtube(video, f"{meta['youtube_titulo']}"[:95], meta["youtube_descripcion"])
        except Exception as e:  # noqa: BLE001
            print(f"YouTube no ({e}); queda solo con Storage")
    portada_url = publicar.subir_portada_storage(portada, f"{ruta}.jpg")
    video_url = publicar.subir_video_storage(video, f"{ruta}.mp4")
    payload = {
        "youtube_video_id": youtube_id,
        "titulo": meta["titulo"],
        "copy_instagram": meta["copy_instagram"],
        "youtube_titulo": meta["youtube_titulo"],
        "youtube_descripcion": meta["youtube_descripcion"],
        "copy_tiktok": meta["copy_tiktok"],
        "razon": meta["razon"],
        "transcripcion": meta["transcripcion"],
        "timestamp_inicio": 0,
        "timestamp_fin": round(meta["dur"], 3),
        "semana": SEMANA,
        "estado": "pendiente",
        "portada_url": portada_url,
        "video_url": video_url,
    }
    sid = publicar.insertar_clip_supabase(payload)
    out = {"supabase_id": sid, "video_url": video_url, "youtube_video_id": youtube_id}
    Path(pedido_path).with_name(f"subido-{config.PROGRAMA}.json").write_text(json.dumps(out), encoding="utf-8")
    print(json.dumps(out))


def meta_clip(marca: str, nombre: str, titulo: str, copy: str, transcripcion: str, dur: float, razon: str) -> dict:
    m = MARCAS[marca]
    titulo_cap = titulo.capitalize()
    return {
        "nombre": nombre,
        "titulo": titulo,
        "copy_instagram": f"{copy}\n\n{m['hashtags']}",
        "copy_tiktok": f"{copy} {m['hashtags']}",
        "youtube_titulo": f"{titulo_cap} | Final Copa Chile #Shorts",
        "youtube_descripcion": f"{copy}\n\n{m['hashtags']}",
        "transcripcion": transcripcion,
        "razon": f"{RAZON_MARCA} {razon}",
        "dur": dur,
    }


# ---------------------------------------------------------------- una fuente
def procesar_fuente(src: Path, marcas: list[str], sin_subir: bool) -> dict:
    t_ini = time.time()
    clave = clave_ascii(src.stem) + f"-{int(src.stat().st_size) % 100000:05d}"
    carpeta = TRABAJO / "fuentes" / clave
    carpeta.mkdir(parents=True, exist_ok=True)
    local = carpeta / ("original" + src.suffix.lower())
    if not local.exists() or local.stat().st_size != src.stat().st_size:
        shutil.copy2(src, local)   # en G: esto fuerza la bajada completa desde Drive
    info = probe(local)
    if info["dur"] < 1.5:
        raise RuntimeError(f"{src.name} dura {info['dur']:.1f} s: muy corto")
    t0, dur = 0.0, info["dur"]
    if dur > MAX_MOMENTO:
        t0 = mejor_ventana(local, dur, VENTANA_MOMENTO)
        dur = VENTANA_MOMENTO
    # la transcripción va antes del recorte: la IA la usa para saber de quién se habla
    trans_p = carpeta / "palabras.json"
    if trans_p.exists():
        palabras = json.loads(trans_p.read_text(encoding="utf-8"))
    elif info["audio"]:
        wav = carpeta / "voz.wav"
        ff(["-ss", f"{t0:.3f}", "-t", f"{dur:.3f}", "-i", str(local), "-vn", "-ac", "1", "-ar", "16000", str(wav)])
        palabras = transcribir(wav)
        trans_p.write_text(json.dumps(palabras, ensure_ascii=False), encoding="utf-8")
    else:
        palabras = []
    subs = frases(palabras) if len(palabras) >= 4 else []
    transcripcion = " ".join(p["p"] for p in palabras)
    base = carpeta / "base.mov"
    if not base.exists():
        base_vertical(local, info, t0, dur, base, transcripcion, carpeta)
    dur = probe(base)["dur"]
    arriba = caras_abajo(base, dur)
    imgs = cuadros(base, dur, carpeta)
    resultado = {"fuente": str(src), "clave": clave, "dur": dur, "subtitulos": bool(subs), "texto_arriba": arriba,
                 "marcas": {}}
    if "auto" in marcas:   # Cristian y Seba: Colo-Colo va solo a SPA
        resultado["equipo"] = equipo_ia(transcripcion, imgs)
        marcas = ["spa"] if resultado["equipo"] == "colo-colo" else ["rayando", "spa"]
        log(f"  equipo: {resultado['equipo']} -> {', '.join(marcas)}")
    resultado["destino"] = marcas
    if solo_resumen():
        resultado["solo_resumen"] = True
        resultado["segundos"] = round(time.time() - t_ini, 1)
        log(f"  {dur:.0f} s: guardado para el resumen (sin short suelto)")
        (carpeta / "resultado.json").write_text(json.dumps(resultado, ensure_ascii=False, indent=1), encoding="utf-8")
        return resultado
    if dur < CORTO:   # muy corto para salir solo: se junta con otros en un short (ver juntar_cortos)
        resultado["corto"] = True
        resultado["segundos"] = round(time.time() - t_ini, 1)
        log(f"  {dur:.0f} s: corto, espera para juntarse con otros")
        (carpeta / "resultado.json").write_text(json.dumps(resultado, ensure_ascii=False, indent=1), encoding="utf-8")
        return resultado
    hora = dt.datetime.fromtimestamp(src.stat().st_mtime).strftime("%H%M")
    for marca in marcas:
        txt = textos_ia(marca, transcripcion, imgs)
        ass = carpeta / f"textos-{marca}.ass"
        escribir_ass(marca, txt["titulo"], subs, dur, arriba, ass)
        nombre = f"{hora}-{clave}"[:80]
        out = carpeta / f"{marca}-{nombre}.mp4"
        render_final(base, marca, ass, out)
        portada = carpeta / f"portada-{marca}.jpg"
        ff(["-ss", f"{min(1.5, dur / 2):.2f}", "-i", str(out), "-frames:v", "1", "-q:v", "3", str(portada)])
        destino = LISTOS[marca] / f"{hora} {txt['titulo'][:40].replace('/', '-')}.mp4"
        try:
            shutil.copy2(out, destino)
        except OSError as e:
            log(f"  no se pudo copiar a Listos ({e})")
        r = {"titulo": txt["titulo"], "copy": txt["copy"], "video": str(out), "listos": str(destino)}
        if not sin_subir:
            meta = meta_clip(marca, f"{marca}-{nombre}", txt["titulo"], txt["copy"], transcripcion, dur,
                             f"Momento desde el estadio ({src.name})")
            try:
                r["app"] = subir_app(marca, carpeta, out, portada, meta, con_youtube=False)
            except Exception as e:  # noqa: BLE001  (el clip igual queda en «Listos»)
                r["error_app"] = str(e)[-600:]
                log(f"  {marca}: no entró a la app, queda solo en Listos: {str(e)[-300:]}")
        resultado["marcas"][marca] = r
        log(f"  {marca}: «{txt['titulo']}» listo{' y en la app' if r.get('app') else ''}")
    resultado["segundos"] = round(time.time() - t_ini, 1)
    (carpeta / "resultado.json").write_text(json.dumps(resultado, ensure_ascii=False, indent=1), encoding="utf-8")
    return resultado


# ---------------------------------------------------------------- encargos (carpeta con instrucción)
EXT_AUDIO = {".m4a", ".mp3", ".aac", ".ogg", ".opus", ".wav", ".amr", ".3ga"}


def clave_ascii(texto: str) -> str:
    """Nombre seguro para Storage: sin tildes ni símbolos."""
    import unicodedata
    t = unicodedata.normalize("NFKD", texto).encode("ascii", "ignore").decode()
    return re.sub(r"[^A-Za-z0-9.-]+", "_", t)[:60]


def preparar_clip(src: Path) -> dict:
    """Base vertical y palabras de un video (lo mismo que un momento, sin textos ni subida)."""
    clave = clave_ascii(src.stem) + f"-{int(src.stat().st_size) % 100000:05d}"
    carpeta = TRABAJO / "fuentes" / clave
    carpeta.mkdir(parents=True, exist_ok=True)
    local = carpeta / ("original" + src.suffix.lower())
    if not local.exists() or local.stat().st_size != src.stat().st_size:
        shutil.copy2(src, local)
    info = probe(local)
    t0, dur = 0.0, info["dur"]
    if dur > MAX_MOMENTO:
        t0 = mejor_ventana(local, dur, VENTANA_MOMENTO)
        dur = VENTANA_MOMENTO
    trans_p = carpeta / "palabras.json"
    if trans_p.exists():
        palabras = json.loads(trans_p.read_text(encoding="utf-8"))
    elif info["audio"]:
        wav = carpeta / "voz.wav"
        ff(["-ss", f"{t0:.3f}", "-t", f"{dur:.3f}", "-i", str(local), "-vn", "-ac", "1", "-ar", "16000", str(wav)])
        palabras = transcribir(wav)
        trans_p.write_text(json.dumps(palabras, ensure_ascii=False), encoding="utf-8")
    else:
        palabras = []
    base = carpeta / "base.mov"
    if not base.exists():
        base_vertical(local, info, t0, dur, base, " ".join(x["p"] for x in palabras), carpeta)
    dur = probe(base)["dur"]
    cuadro = carpeta / "cuadro-encargo.jpg"
    ff(["-ss", f"{dur / 2:.2f}", "-i", str(base), "-frames:v", "1", "-vf", "scale=360:-2", "-q:v", "5", str(cuadro)])
    return {"clave": clave, "carpeta": carpeta, "base": base, "palabras": palabras, "dur": dur, "cuadro": cuadro}


def instruccion_encargo(carpeta_drive: Path, trabajo: Path) -> str:
    """El nombre de la carpeta, más notas de voz (transcritas) y textos que vengan adentro."""
    partes = [f"Nombre de la carpeta: {carpeta_drive.name}"]
    for i, a in enumerate(listar(carpeta_drive, EXT_AUDIO)):
        wav = trabajo / f"nota{i}.wav"
        ff(["-i", str(a), "-ac", "1", "-ar", "16000", str(wav)])
        partes.append(f"Nota de voz: {' '.join(x['p'] for x in transcribir(wav))}")
    for t in listar(carpeta_drive, {".txt"}):
        partes.append(f"Nota escrita: {t.read_text(encoding='utf-8', errors='replace')[:1500]}")
    return "\n".join(partes)


def plan_encargo(instruccion: str, clips: list[dict], marca: str) -> dict:
    """La IA decide orden, tramos, título y subtítulos según la instrucción."""
    import base64
    import anthropic
    from dotenv import load_dotenv
    load_dotenv(AQUI / ".env")
    contenido = []
    for i, c in enumerate(clips):
        contenido.append({"type": "text", "text": f"Clip {i} ({c['dur']:.1f} s). Se oye: "
                          f"«{' '.join(x['p'] for x in c['palabras'])[:500] or '(sin voz clara)'}»"})
        contenido.append({"type": "image", "source": {"type": "base64", "media_type": "image/jpeg",
                                                      "data": base64.b64encode(c["cuadro"].read_bytes()).decode()}})
    contenido.append({"type": "text", "text": (
        f"{MARCAS[marca]['tono']}\n\nSon clips grabados con el celular el día de la final de la Copa Chile entre la U y "
        "Colo-Colo (estadio El Teniente, Rancagua). Alguien del equipo pidió armar UN video vertical con ellos:\n"
        f"«{instruccion}»\n\n"
        "Arma el plan respetando lo pedido. Si no dice orden, usa el orden de los clips. Total entre 20 y 60 s. "
        "Cada tramo dura al menos 2 s y cae dentro del clip. Sin música: se oye el sonido de cada clip. "
        "Escribe en español de Chile, con tuteo y sin voseo, sin doble guion, sin inventar resultados ni nombres.\n"
        'Responde SOLO un JSON: {"tramos": [{"clip": n, "desde": s, "hasta": s}], "titulo": "2 a 5 palabras, '
        'máx 24 caracteres, MAYÚSCULAS", "subtitulos": true o false (true salvo que pida lo contrario), '
        '"copy": "1 o 2 frases para la publicación, 1 emoji como máximo, sin hashtags"}')})
    r = anthropic.Anthropic().messages.create(model=MODELO_IA, max_tokens=1200,
                                              messages=[{"role": "user", "content": contenido}])
    t = "".join(b.text for b in r.content if getattr(b, "type", "") == "text")
    j = json.loads(re.search(r"\{.*\}", t, re.S).group(0))
    tramos = []
    for tr in j.get("tramos", []):
        try:
            c = clips[int(tr["clip"])]
            a = max(0.0, float(tr["desde"]))
            b = min(c["dur"], float(tr["hasta"]))
            if b - a >= 1.0:
                tramos.append((int(tr["clip"]), a, b))
        except (KeyError, ValueError, IndexError, TypeError):
            continue
    if not tramos:
        tramos = [(i, 0.0, c["dur"]) for i, c in enumerate(clips)]
    return {"tramos": tramos, "titulo": re.sub(r"\s+", " ", str(j.get("titulo") or "LA PREVIA")).strip().upper()[:30],
            "subtitulos": bool(j.get("subtitulos", True)),
            "copy": str(j.get("copy") or "Desde Rancagua, la final de la Copa Chile.").replace("--", ",")}


def armar_montaje(marca: str, clips: list[dict], instruccion: str, trabajo: Path, etiqueta: str, razon: str,
                  sin_subir: bool) -> dict:
    """Un video con tramos de varios clips según la instrucción (encargos y shorts juntados)."""
    plan = plan_encargo(instruccion, clips, marca)
    log(f"  {marca}: «{plan['titulo']}», {len(plan['tramos'])} tramos, subtítulos {plan['subtitulos']}")
    partes, subs, t = [], [], 0.0
    for k, (i, a, b) in enumerate(plan["tramos"]):
        c = clips[i]
        pz = trabajo / f"{marca}-p{k:02d}.mov"
        ff(["-ss", f"{a:.3f}", "-t", f"{b - a:.3f}", "-i", str(c["base"]), "-c:v", "h264_nvenc", "-preset", "p5",
            "-cq", "19", "-r", str(FPS), "-af", f"afade=t=in:d=0.06,afade=t=out:st={max(0, b - a - 0.06):.3f}:d=0.06",
            "-c:a", "pcm_s16le", "-ar", "48000", "-ac", "2", str(pz)])
        partes.append(pz)
        if plan["subtitulos"]:
            pal = [dict(x, i=x["i"] - a + t, f=x["f"] - a + t) for x in c["palabras"] if a <= x["i"] and x["f"] <= b]
            if len(pal) >= 2:
                subs += frases(pal)
        t += b - a
    n = len(partes)
    montaje = trabajo / f"{marca}-montaje.mov"
    ff([*sum([["-i", str(pz)] for pz in partes], []), "-filter_complex",
        "".join(f"[{i}:v][{i}:a]" for i in range(n)) + f"concat=n={n}:v=1:a=1[v][a]",
        "-map", "[v]", "-map", "[a]", "-c:v", "h264_nvenc", "-preset", "p5", "-cq", "19", "-c:a", "pcm_f32le",
        str(montaje)])
    total = probe(montaje)["dur"]
    audio = trabajo / f"{marca}-audio.wav"
    ff(["-i", str(montaje), "-af", "loudnorm=I=-14:TP=-1.5:LRA=11,aresample=48000", "-t", f"{total:.3f}",
        "-c:a", "pcm_f32le", str(audio)])
    ass = trabajo / f"{marca}-textos.ass"
    escribir_ass(marca, plan["titulo"], subs, total, False, ass)
    hora = f"{dt.datetime.now():%H%M}"
    nombre = f"{marca}-{hora}-{etiqueta}"[:80]
    out = trabajo / f"{nombre}.mp4"
    render_final(montaje, marca, ass, out, audio=audio)
    portada = trabajo / f"portada-{marca}.jpg"
    ff(["-ss", "1.5", "-i", str(out), "-frames:v", "1", "-q:v", "3", str(portada)])
    destino = LISTOS[marca] / f"{hora} {plan['titulo'][:40].replace('/', '-')}.mp4"
    try:
        shutil.copy2(out, destino)
    except OSError as e:
        log(f"  no se pudo copiar a Listos ({e})")
    r = {"titulo": plan["titulo"], "dur": total, "video": str(out), "listos": str(destino)}
    if not sin_subir:
        meta = meta_clip(marca, nombre, plan["titulo"], plan["copy"], "", total, razon)
        try:
            r["app"] = subir_app(marca, trabajo, out, portada, meta, con_youtube=False)
        except Exception as e:  # noqa: BLE001
            r["error_app"] = str(e)[-600:]
            log(f"  {marca}: no entró a la app, queda solo en Listos: {str(e)[-300:]}")
    log(f"  {marca}: montaje «{plan['titulo']}» ({total:.0f} s) listo{' y en la app' if r.get('app') else ''}")
    return r


def juntar_cortos(marca: str, claves: list[str], sin_subir: bool) -> dict:
    """Un short de 25 a 45 s con varios clips cortos seguidos."""
    clips = []
    for c in claves:
        carpeta = TRABAJO / "fuentes" / c
        base = carpeta / "base.mov"
        if not base.exists():
            continue
        cuadro = carpeta / "cuadro-encargo.jpg"
        dur = probe(base)["dur"]
        if not cuadro.exists():
            ff(["-ss", f"{dur / 2:.2f}", "-i", str(base), "-frames:v", "1", "-vf", "scale=360:-2", "-q:v", "5", str(cuadro)])
        pal = json.loads((carpeta / "palabras.json").read_text(encoding="utf-8")) if (carpeta / "palabras.json").exists() else []
        clips.append({"clave": c, "carpeta": carpeta, "base": base, "palabras": pal, "dur": dur, "cuadro": cuadro})
    if len(clips) < 2:
        raise RuntimeError("menos de 2 clips para juntar")
    trabajo = TRABAJO / "juntados" / f"{marca}-{dt.datetime.now():%H%M%S}"
    trabajo.mkdir(parents=True, exist_ok=True)
    instruccion = ("Arma un short de 25 a 45 segundos juntando lo más interesante de estos clips cortos, en el orden "
                   "en que vienen (es el orden en que se grabaron). Deja el sonido de cada uno.")
    r = armar_montaje(marca, clips, instruccion, trabajo, f"juntado-{dt.datetime.now():%H%M%S}",
                      "Short juntado de varios momentos", sin_subir)
    return {"marca": marca, "clips": [c["clave"] for c in clips], **r}


def procesar_encargo(carpeta_drive: Path, marcas: list[str], sin_subir: bool) -> dict:
    t_ini = time.time()
    import unicodedata   # Storage no acepta tildes en las rutas
    nombre_enc = unicodedata.normalize("NFKD", carpeta_drive.name).encode("ascii", "ignore").decode()
    nombre_enc = re.sub(r"[^A-Za-z0-9.-]+", "_", nombre_enc)[:40]
    trabajo = TRABAJO / "encargos" / f"{nombre_enc}-{dt.datetime.now():%H%M}"
    trabajo.mkdir(parents=True, exist_ok=True)
    videos = listar(carpeta_drive, EXT_VIDEO)
    if not videos:
        raise RuntimeError("la carpeta no tiene videos")
    instruccion = instruccion_encargo(carpeta_drive, trabajo)
    log(f"  encargo {carpeta_drive.name}: {len(videos)} videos; {instruccion[:300]}")
    clips = [preparar_clip(v) for v in videos]
    resultado = {"encargo": carpeta_drive.name, "instruccion": instruccion, "clave": f"encargo-{nombre_enc}",
                 "marcas": {}}
    if "auto" in marcas:
        marcas = ["rayando", "spa"]
    for marca in marcas:
        resultado["marcas"][marca] = armar_montaje(marca, clips, instruccion, trabajo, f"encargo-{nombre_enc}",
                                                   f"Encargo «{carpeta_drive.name}»", sin_subir)
    resultado["segundos"] = round(time.time() - t_ini, 1)
    (trabajo / "resultado.json").write_text(json.dumps(resultado, ensure_ascii=False, indent=1), encoding="utf-8")
    return resultado


# ---------------------------------------------------------------- correcciones desde la app
def _cliente_programa(marca: str):
    """Supabase del programa (corre en un proceso propio: config se carga según PROGRAMA)."""
    os.environ["PROGRAMA"] = marca
    import config  # noqa: F401
    import publicar
    from dotenv import load_dotenv
    load_dotenv(AQUI / ".env")
    if marca != "rayando":
        load_dotenv(AQUI / f".env.{marca}", override=True)
    return config, publicar


def _correcciones(marca: str) -> None:
    """Imprime los clips del estadio de hoy que alguien mandó a corregir desde la app."""
    config, publicar = _cliente_programa(marca)
    sb = publicar.get_supabase_client()
    filas = (sb.table(config.SUPABASE_TABLE).select("id,comentarios_video")
             .eq("estado", "correccion_video").eq("semana", SEMANA).like("razon", f"{RAZON_MARCA}%").execute().data)
    print(json.dumps(filas, ensure_ascii=False))


def interpretar_correccion(pedido: str, titulo: str) -> dict:
    """Pasa el pedido en texto libre a cambios concretos que el PC sabe hacer."""
    import anthropic
    from dotenv import load_dotenv
    load_dotenv(AQUI / ".env")
    txt = anthropic.Anthropic().messages.create(model=MODELO_IA, max_tokens=300, messages=[{"role": "user", "content": (
        f"Un clip vertical para Instagram tiene el título «{titulo}» quemado abajo y subtítulos de lo que se dice. "
        f"Quien lo revisó pidió: «{pedido}»\n\n"
        "Sé hacer solo esto: cambiar el título y sacar o dejar los subtítulos. La música que suena viene del "
        "lugar mezclada con el ambiente: no la puedo bajar por separado. Responde SOLO un JSON:\n"
        '{"titulo": "el título nuevo EXACTO si lo pidió textual, si no \\"\\"", '
        '"subtitulos": true o false (false si pidió sacarlos; si no dijo nada, true), '
        '"bajar_audio": true si pidió bajar la música o el volumen, '
        '"no_se_puede": "lo que pidió y no sé hacer, o \\"\\""}')}]).content
    t = "".join(b.text for b in txt if getattr(b, "type", "") == "text")
    j = json.loads(re.search(r"\{.*\}", t, re.S).group(0))
    return {"titulo": str(j.get("titulo") or "").strip().upper().replace("--", "-")[:30],
            "subtitulos": bool(j.get("subtitulos", True)), "bajar_audio": bool(j.get("bajar_audio")),
            "no_se_puede": str(j.get("no_se_puede") or "")}


def corregir(marca: str, clip_id: str) -> dict:
    """Aplica un pedido de corrección de la app a un momento del estadio y lo devuelve a Pendientes."""
    config, publicar = _cliente_programa(marca)
    sb = publicar.get_supabase_client()
    fila = sb.table(config.SUPABASE_TABLE).select("*").eq("id", clip_id).single().execute().data
    pedido = fila.get("comentarios_video") or ""
    nombre = Path(fila["video_url"].split("?")[0]).stem            # <marca>-<HHMM>-<clave>[-cN]
    nombre = re.sub(r"-c\d+$", "", nombre)
    m = re.match(rf"^{marca}-\d{{4}}-(.+)$", nombre)
    carpeta = TRABAJO / "fuentes" / (m.group(1) if m else "")
    base = carpeta / "base.mov"
    if not m or not base.exists():
        raise RuntimeError(f"no encuentro el material de {nombre} (¿es un resumen?): se corrige a mano")
    cambio = interpretar_correccion(pedido, fila.get("titulo") or "")
    log(f"  corrección {marca}/{nombre}: «{pedido[:120]}» -> {cambio}")
    titulo = cambio["titulo"] or fila.get("titulo") or "FINAL COPA CHILE"
    dur = probe(base)["dur"]
    palabras = json.loads((carpeta / "palabras.json").read_text(encoding="utf-8")) if (carpeta / "palabras.json").exists() else []
    subs = frases(palabras) if cambio["subtitulos"] and len(palabras) >= 4 else []
    n = len(list(carpeta.glob(f"{marca}-*-c*.mp4"))) + 1
    ass = carpeta / f"textos-{marca}-c{n}.ass"
    escribir_ass(marca, titulo, subs, dur, caras_abajo(base, dur), ass)
    audio = None   # la música del lugar viene mezclada con el ambiente: no se puede bajar por separado
    out = carpeta / f"{nombre}-c{n}.mp4"
    render_final(base, marca, ass, out, audio=audio)
    portada = carpeta / f"portada-{marca}-c{n}.jpg"
    ff(["-ss", f"{min(1.5, dur / 2):.2f}", "-i", str(out), "-frames:v", "1", "-q:v", "3", str(portada)])
    ruta = f"estadio-{FECHA}/{nombre}-c{n}"
    portada_url = publicar.subir_portada_storage(portada, f"{ruta}.jpg")
    video_url = publicar.subir_video_storage(out, f"{ruta}.mp4")
    campos = {"titulo": titulo, "video_url": video_url, "estado": "pendiente", "revisado_por": None,
              "revisado_en": None, "comentarios_video": None}
    if portada_url:
        campos["portada_url"] = portada_url
    publicar.actualizar_clip_supabase(clip_id, campos)
    try:
        shutil.copy2(out, LISTOS[marca] / f"{dt.datetime.now():%H%M} {titulo[:40].replace('/', '-')} (corregido).mp4")
    except OSError:
        pass
    return {"id": clip_id, "titulo": titulo, **cambio}


# ---------------------------------------------------------------- resúmenes
def armar_resumen(marca: str, fase: str, fuentes: list[str], sin_subir: bool) -> dict:
    """Montaje de 45 a 58 s con lo más intenso de cada clip y título de la fase. Sin música (13 dic,
    decisión de Seba): solo el sonido ambiente y lo que se dice, que pesa más y no trae líos de derechos."""
    import numpy as np
    bases = []
    for clave in fuentes:
        b = TRABAJO / "fuentes" / clave / "base.mov"
        if b.exists():
            bases.append(b)
    if len(bases) < 2:
        raise RuntimeError(f"resumen {marca}/{fase}: hay {len(bases)} clips, se necesitan 2 o más")
    bases = bases[-14:]
    objetivo = 52.0
    largo = max(2.5, min(10.0, objetivo / len(bases)))   # con pocos clips, tramos más largos
    carpeta = TRABAJO / "resumenes" / f"{marca}-{fase}-{dt.datetime.now():%H%M}"
    carpeta.mkdir(parents=True, exist_ok=True)
    partes = []
    for i, b in enumerate(bases):
        d = probe(b)["dur"]
        l = min(largo, d)
        t0 = mejor_ventana(b, d, l)
        p = carpeta / f"p{i:02d}.mov"
        ff(["-ss", f"{t0:.3f}", "-t", f"{l:.3f}", "-i", str(b), "-c:v", "h264_nvenc", "-preset", "p5", "-cq", "19",
            "-r", str(FPS), "-af", f"afade=t=in:d=0.06,afade=t=out:st={max(0, l - 0.06):.3f}:d=0.06",
            "-c:a", "pcm_s16le", "-ar", "48000", "-ac", "2", str(p)])
        partes.append(p)
    n = len(partes)
    entradas = sum([["-i", str(p)] for p in partes], [])
    fc = "".join(f"[{i}:v][{i}:a]" for i in range(n)) + f"concat=n={n}:v=1:a=1[v][a]"
    montaje = carpeta / "montaje.mov"
    ff([*entradas, "-filter_complex", fc, "-map", "[v]", "-map", "[a]", "-c:v", "h264_nvenc", "-preset", "p5",
        "-cq", "19", "-c:a", "pcm_f32le", str(montaje)])
    total = probe(montaje)["dur"]
    mezcla = carpeta / "audio.wav"   # solo ambiente, sin música
    ff(["-i", str(montaje), "-af", "loudnorm=I=-14:TP=-1.5:LRA=11,aresample=48000",
        "-t", f"{total:.3f}", "-c:a", "pcm_f32le", str(mezcla)])
    titulo = TITULOS_RESUMEN.get(fase, TITULOS_RESUMEN["pedido"])
    imgs = cuadros(montaje, total, carpeta)
    txt = textos_ia(marca, "", imgs, resumen=True)
    ass = carpeta / "textos.ass"
    escribir_ass(marca, titulo, [], total, False, ass)
    out = carpeta / f"resumen-{marca}-{fase}.mp4"
    render_final(montaje, marca, ass, out, audio=mezcla)
    portada = carpeta / "portada.jpg"
    ff(["-ss", "1.5", "-i", str(out), "-frames:v", "1", "-q:v", "3", str(portada)])
    destino = LISTOS[marca] / f"{dt.datetime.now():%H%M} RESUMEN {fase.upper()}.mp4"
    try:
        shutil.copy2(out, destino)
    except OSError as e:
        log(f"  no se pudo copiar a Listos ({e})")
    r = {"marca": marca, "fase": fase, "clips": n, "dur": total, "video": str(out), "listos": str(destino),
         "copy": txt["copy"]}
    if not sin_subir:
        meta = meta_clip(marca, f"resumen-{fase}-{carpeta.name}", titulo, txt["copy"], "", total,
                         f"Resumen {fase} ({n} momentos)")
        try:
            r["app"] = subir_app(marca, carpeta, out, portada, meta, con_youtube=True)
        except Exception as e:  # noqa: BLE001
            r["error_app"] = str(e)[-600:]
            log(f"  resumen {marca}: no entró a la app, queda solo en Listos: {str(e)[-300:]}")
    log(f"  resumen {marca}/{fase}: {n} momentos, {total:.0f} s{' y en la app' if not sin_subir else ''}")
    (carpeta / "resultado.json").write_text(json.dumps(r, ensure_ascii=False, indent=1), encoding="utf-8")
    return r


# ---------------------------------------------------------------- vigilante
class Estado:
    def __init__(self):
        self.p = TRABAJO / "estado.json"
        self.d = json.loads(self.p.read_text(encoding="utf-8")) if self.p.exists() else {
            "fuentes": {}, "resumenes": {"rayando": [], "spa": []}, "pedidos": []}

    def guardar(self):
        tmp = self.p.with_suffix(".tmp")
        tmp.write_text(json.dumps(self.d, ensure_ascii=False, indent=1), encoding="utf-8")
        os.replace(tmp, self.p)


def listar(carpeta: Path, ext: set[str] | None) -> list[Path]:
    try:
        return sorted([p for p in carpeta.iterdir() if p.is_file() and not p.name.startswith(("~", "."))
                       and (ext is None or p.suffix.lower() in ext)], key=lambda p: p.stat().st_mtime)
    except OSError:
        return []


def vigilar(inicio: str, sin_subir: bool) -> None:
    preparar()
    try:  # que Windows no suspenda el PC mientras esta ventana esté abierta
        import ctypes
        ctypes.windll.kernel32.SetThreadExecutionState(0x80000000 | 0x00000001)
    except Exception:  # noqa: BLE001
        pass
    est = Estado()
    pool = ThreadPoolExecutor(max_workers=2)    # máximo 2 renders a la vez
    en_curso: dict[str, object] = {}
    tamanos: dict[str, int] = {}
    h, m = map(int, inicio.split(":"))
    hoy = dt.datetime.now().date()
    pitazo = dt.datetime.combine(hoy, dt.time(h, m))
    horarios = {"previa": pitazo - dt.timedelta(minutes=20),
                "entretiempo": pitazo + dt.timedelta(minutes=40),   # 18:40: listo para el entretiempo
                "final": pitazo + dt.timedelta(minutes=125)}
    log(f"Vigilando {DRIVE} (pitazo {inicio}; resúmenes {', '.join(f'{k} {v:%H:%M}' for k, v in horarios.items())})"
        f"{' SIN subir a la app' if sin_subir else ''}")

    def lanzar(clave: str, cmd: list[str], al_terminar):
        def tarea():
            r = subprocess.run([PY, str(AQUI / "estadio.py"), *cmd], cwd=AQUI, capture_output=True, text=True,
                               encoding="utf-8", errors="replace", env=dict(os.environ, PYTHONIOENCODING="utf-8"))
            return r
        fut = pool.submit(tarea)
        en_curso[clave] = (fut, al_terminar)

    ultimo_corr = 0.0
    while True:
        try:
            # 1) videos nuevos
            for marca_origen, carpeta in SUBIR.items():
                for f in listar(carpeta, EXT_VIDEO):
                    clave = f"{marca_origen}/{f.name}"
                    if clave in est.d["fuentes"] or clave in en_curso:
                        continue
                    tam = f.stat().st_size
                    if tam == 0:
                        continue
                    if tamanos.get(clave) != tam:   # espera a que el tamaño se quede quieto
                        tamanos[clave] = tam
                        continue
                    marcas = DESTINO[marca_origen]
                    log(f"Nuevo: {clave} ({tam / 1e6:.0f} MB) -> {', '.join(marcas)}")
                    extra = ["--sin-subir"] if sin_subir else []

                    def fin_fuente(r, clave=clave, marca_origen=marca_origen, f=f):
                        out = r.stdout.strip().splitlines()
                        try:
                            res = json.loads(out[-1])
                            est.d["fuentes"][clave] = {"ok": True, "origen": marca_origen, "clave": res["clave"],
                                                       "equipo": res.get("equipo"), "corto": res.get("corto", False),
                                                       "destino": res.get("destino", []),
                                                       "solo_resumen": res.get("solo_resumen", False),
                                                       "hora": dt.datetime.now().isoformat(timespec="seconds"),
                                                       "segundos": res.get("segundos")}
                            log(f"Listo: {clave} en {res.get('segundos')} s")
                        except Exception:  # noqa: BLE001
                            est.d["fuentes"][clave] = {"ok": False, "origen": marca_origen,
                                                       "error": (r.stdout + r.stderr)[-1500:]}
                            log(f"ERROR en {clave}: {(r.stdout + r.stderr)[-600:]}")
                    lanzar(clave, ["fuente", str(f), "--marcas", ",".join(marcas), "--json", *extra], fin_fuente)

            # 1a) encargos: subcarpetas con videos e instrucción, cuando nada cambia en 60 s
            for marca_origen, carpeta in SUBIR.items():
                try:
                    subs_dir = [d for d in carpeta.iterdir() if d.is_dir() and not d.name.startswith((".", "~"))]
                except OSError:
                    subs_dir = []
                for d in subs_dir:
                    clave = f"encargo/{marca_origen}/{d.name}"
                    if clave in est.d.setdefault("encargos", {}) or clave in en_curso:
                        continue
                    archivos = [p for p in d.iterdir() if p.is_file() and p.name != "desktop.ini"]
                    if not any(p.suffix.lower() in EXT_VIDEO for p in archivos):
                        continue
                    firma = sum(p.stat().st_size for p in archivos) + len(archivos)
                    previo = tamanos.get(clave)
                    if previo is None or previo[0] != firma:
                        tamanos[clave] = (firma, time.time())
                        continue
                    if time.time() - previo[1] < 60:
                        continue
                    log(f"Encargo nuevo: {clave} ({len(archivos)} archivos)")

                    def fin_enc(r, clave=clave):
                        est.d["encargos"][clave] = {"ok": r.returncode == 0,
                                                    "hora": dt.datetime.now().isoformat(timespec="seconds")}
                        log(("Listo: " if r.returncode == 0 else "ERROR en ") + clave +
                            ("" if r.returncode == 0 else f": {(r.stdout + r.stderr)[-600:]}"))
                    lanzar(clave, ["encargo", str(d), "--marcas", ",".join(DESTINO[marca_origen]),
                                   *(["--sin-subir"] if sin_subir else [])], fin_enc)

            # 1c) clips cortos: cada 15 min (o con 4 esperando) se juntan en un short por marca
            jun = est.d.setdefault("juntados", {"rayando": [], "spa": []})
            for marca in (() if solo_resumen() else ("rayando", "spa")):
                cola = [v["clave"] for k, v in est.d["fuentes"].items() if v.get("ok") and v.get("corto")
                        and marca in v.get("destino", []) and v["clave"] not in jun[marca]]
                ultimo = est.d.setdefault("ultimo_juntado", {}).get(marca, 0)
                if len(cola) >= 4 or (len(cola) >= 2 and time.time() - ultimo >= 900 and
                                      not any(k.startswith(f"juntar/{marca}") for k in en_curso)):
                    cola = cola[:8]
                    jun[marca] += cola
                    est.d["ultimo_juntado"][marca] = time.time()
                    clave = f"juntar/{marca}/{dt.datetime.now():%H%M%S}"
                    log(f"Juntando {len(cola)} clips cortos para {marca}")

                    def fin_jun(r, clave=clave):
                        log(("Listo: " if r.returncode == 0 else "ERROR en ") + clave +
                            ("" if r.returncode == 0 else f": {(r.stdout + r.stderr)[-500:]}"))
                    lanzar(clave, ["juntar", "--marca", marca, "--fuentes", ",".join(cola),
                                   *(["--sin-subir"] if sin_subir else [])], fin_jun)

            # 1b) correcciones pedidas desde la app (cada 30 s)
            if not sin_subir and time.time() - ultimo_corr >= 30:
                ultimo_corr = time.time()
                for marca in ("rayando", "spa"):
                    r = subprocess.run([PY, str(AQUI / "estadio.py"), "_correcciones", "--marca", marca], cwd=AQUI,
                                       capture_output=True, text=True, encoding="utf-8", errors="replace",
                                       env=dict(os.environ, PYTHONIOENCODING="utf-8"))
                    try:
                        filas = json.loads(r.stdout.strip().splitlines()[-1])
                    except Exception:  # noqa: BLE001
                        log(f"No pude leer correcciones de {marca}: {(r.stdout + r.stderr)[-300:]}")
                        filas = []
                    hechas = est.d.setdefault("correcciones", {})
                    for fila in filas:
                        clave = f"corr/{marca}/{fila['id']}/{hash(fila.get('comentarios_video') or '') & 0xffffff:x}"
                        if clave in hechas or clave in en_curso:
                            continue
                        log(f"Corrección pedida en {marca}: «{(fila.get('comentarios_video') or '')[:100]}»")

                        def fin_corr(r, clave=clave):
                            hechas[clave] = r.returncode == 0
                            log(("Corregido: " if r.returncode == 0 else "ERROR corrigiendo ") + clave +
                                ("" if r.returncode == 0 else f": {(r.stdout + r.stderr)[-500:]}"))
                        lanzar(clave, ["corregir", fila["id"], "--marca", marca], fin_corr)

            # 2) resúmenes: por horario o a pedido (cualquier archivo en «Pedir resumen»)
            ahora = dt.datetime.now()
            # si hay momentos editándose, el resumen espera a que terminen (para incluirlos)
            ocupado = not solo_resumen() and any(c not in est.d["fuentes"] and c not in est.d.get("encargos", {})
                                                 for c in tamanos)
            fases = [] if ocupado else [k for k, v in horarios.items() if ahora >= v and ahora - v < dt.timedelta(minutes=40)
                     and not any(r["fase"] == k for r in est.d["resumenes"]["spa"])]
            for f in ([] if ocupado else listar(PEDIR, None)):
                if f.name not in est.d["pedidos"]:
                    est.d["pedidos"].append(f.name)
                    fases.append("pedido")
                    log(f"Resumen pedido ({f.name})")
            for fase in dict.fromkeys(fases):
                for marca in ("rayando", "spa"):
                    hechas = {c for r in est.d["resumenes"][marca] for c in r["fuentes"]}
                    # Rayando: lo de René y, de Cristian y Seba, solo lo que ya se aprobó en Rayando
                    # (si la IA se equivoca de equipo, una persona ya lo filtró)
                    ok = [v["clave"] for k, v in est.d["fuentes"].items() if v.get("ok")
                          and (marca == "spa" or v["origen"] == "rene")]
                    if marca == "rayando":
                        dudosos = [v["clave"] for v in est.d["fuentes"].values()
                                   if v.get("ok") and v.get("equipo") in ("u", "neutro")]
                        ok += sorted(mixtos_aprobados_rayando(dudosos)) if dudosos else []
                        # sin shorts sueltos no hay nada que aprobar: vale lo que la IA marcó como U o dudoso
                        ok += [v["clave"] for v in est.d["fuentes"].values() if v.get("ok") and v.get("solo_resumen")
                               and "rayando" in v.get("destino", []) and v["clave"] not in ok]
                    nuevas = [c for c in ok if c not in hechas]
                    if len(nuevas) < 2:
                        log(f"Resumen {marca}/{fase}: sin material nuevo suficiente ({len(nuevas)})")
                        est.d["resumenes"][marca].append({"fase": fase, "fuentes": [], "omitido": True})
                        continue
                    clave = f"resumen/{marca}/{fase}/{ahora:%H%M}"
                    log(f"Armando {clave} con {len(nuevas)} momentos")
                    est.d["resumenes"][marca].append({"fase": fase, "fuentes": nuevas, "hora": ahora.isoformat()})
                    extra = ["--sin-subir"] if sin_subir else []

                    def fin_res(r, clave=clave):
                        log(("Listo: " if r.returncode == 0 else "ERROR en ") + clave +
                            ("" if r.returncode == 0 else f": {(r.stdout + r.stderr)[-600:]}"))
                    lanzar(clave, ["resumen", "--marca", marca, "--fase", fase, "--fuentes", ",".join(nuevas), *extra],
                           fin_res)
            est.guardar()

            # 3) trabajos terminados
            for clave, (fut, al_terminar) in list(en_curso.items()):
                if fut.done():
                    del en_curso[clave]
                    try:
                        al_terminar(fut.result())
                    except Exception:  # noqa: BLE001
                        log(f"ERROR al cerrar {clave}: {traceback.format_exc()[-600:]}")
                    est.guardar()
        except Exception:  # noqa: BLE001
            log(f"ERROR en el vigilante: {traceback.format_exc()[-800:]}")
        time.sleep(10)


# ---------------------------------------------------------------- main
def main() -> None:
    try:
        sys.stdout.reconfigure(encoding="utf-8")
        sys.stderr.reconfigure(encoding="utf-8")
    except Exception:  # noqa: BLE001
        pass
    ap = argparse.ArgumentParser()
    ap.add_argument("comando", choices=["preparar", "vigilar", "fuente", "resumen", "encargo", "juntar", "_subir", "_aprobados", "_correcciones", "corregir"])
    ap.add_argument("ruta", nargs="?")
    ap.add_argument("--marcas", default="rayando,spa")
    ap.add_argument("--marca")
    ap.add_argument("--fase", default="pedido")
    ap.add_argument("--fuentes", default="")
    ap.add_argument("--inicio", default="18:00")
    ap.add_argument("--sin-subir", action="store_true")
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args()
    if a.comando == "preparar":
        preparar()
    elif a.comando == "vigilar":
        vigilar(a.inicio, a.sin_subir)
    elif a.comando == "fuente":
        r = procesar_fuente(Path(a.ruta), a.marcas.split(","), a.sin_subir)
        print(json.dumps(r, ensure_ascii=False) if a.json else json.dumps(r, ensure_ascii=False, indent=1))
    elif a.comando == "resumen":
        fuentes = [x for x in a.fuentes.split(",") if x] or sorted(
            p.name for p in (TRABAJO / "fuentes").iterdir() if (p / "base.mov").exists())
        print(json.dumps(armar_resumen(a.marca, a.fase, fuentes, a.sin_subir), ensure_ascii=False))
    elif a.comando == "juntar":
        print(json.dumps(juntar_cortos(a.marca, [x for x in a.fuentes.split(",") if x], a.sin_subir), ensure_ascii=False))
    elif a.comando == "encargo":
        print(json.dumps(procesar_encargo(Path(a.ruta), a.marcas.split(","), a.sin_subir), ensure_ascii=False))
    elif a.comando == "_correcciones":
        _correcciones(a.marca)
    elif a.comando == "corregir":
        print(json.dumps(corregir(a.marca, a.ruta), ensure_ascii=False))
    elif a.comando == "_aprobados":
        _aprobados(a.ruta.split(","))
    elif a.comando == "_subir":
        _subir(Path(a.ruta))


if __name__ == "__main__":
    main()
