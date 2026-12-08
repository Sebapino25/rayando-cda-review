"""Formato vertical dividido para Rayando el CDA (cuñas en vivo).

Arriba: primer plano de quien habla (recorte de su cámara en el lienzo de OBS),
1080x1312. Abajo: el programa completo 16:9, 1080x608. Sin márgenes.

Las regiones de cámara salen de la colección de escenas de OBS (Rayando_Lunes.json):
cada fuente "Cam ..." visible, con su posición y su caja (bounds). Así, si se mueve
una cámara en OBS, el recorte la sigue sin tocar código.

Quién habla: la grabación de Recda tiene una sola pista de audio mezclada, así que
se elige por movimiento de imagen en cada cámara (diferencia entre cuadros,
normalizada por la mediana de cada cámara) con un mínimo de permanencia.

Escena: idealmente viene del registro de escenas por OBS WebSocket (en_vivo.py lo
graba durante el programa). Si no hay registro, se adivina por el cuadro (barras de
nombre oscuras de "Conversación 3").
"""
from __future__ import annotations

import json
import subprocess
from pathlib import Path

import numpy as np

OUT_W, OUT_H = 1080, 1920
PROG_H = 608                      # programa completo 16:9 abajo
TOP_H = OUT_H - PROG_H            # 1312: primer plano arriba
ASPECTO_TOP = OUT_W / TOP_H       # 0.823
ROJO = "0xE30613"
_ESCENAS_OBS = Path.home() / "AppData/Roaming/obs-studio/basic/scenes"
# La colección definitiva de los lunes (8 dic 2026: v2 + Vertical 3, renombrada) manda si existe;
# las anteriores quedan como respaldo (archivadas en C:\Audiovisual\obs-archivo).
_ARCHIVO_OBS = Path("C:/Audiovisual/obs-archivo/2026-12-08/scenes")
COLECCION_OBS = next((p for p in (_ESCENAS_OBS / "Rayando_el_CDA_lunes.json", _ESCENAS_OBS / "Rayando_Lunes_v2.json",
                                  _ARCHIVO_OBS / "Rayando_Lunes_v2.json", _ESCENAS_OBS / "Rayando_Lunes.json") if p.exists()),
                     _ESCENAS_OBS / "Rayando_el_CDA_lunes.json")
# Pistas de audio de la grabación (perfil "Rayando el CDA lunes v2"): 1 = mezcla.
PISTAS = {"Seba": 2, "Cristian": 3, "Rene": 4, "Invitado": 5}
VIVO_DIR = Path("C:/Audiovisual/rayando-el-cda/transcripciones-vivo")  # lo escribe en_vivo.py
PLAN_NOMBRE = "layout_recda.json"


# ------------------------------------------------------------------ escenas desde OBS
def cargar_escenas(coleccion: Path = COLECCION_OBS) -> dict[str, list[dict]]:
    """{escena: [ {nombre, x, y, w, h}, ... ]} con las cámaras visibles de cada escena."""
    d = json.loads(Path(coleccion).read_text(encoding="utf-8"))
    escenas = {}
    for s in d.get("sources", []):
        if s.get("id") != "scene":
            continue
        cams = []
        for it in s.get("settings", {}).get("items", []):
            if not it.get("name", "").startswith("Cam ") or not it.get("visible", True):
                continue
            b = it.get("bounds") or {}
            w, h = b.get("x", 0), b.get("y", 0)
            if w < 50 or h < 50:
                continue
            cams.append({"nombre": it["name"][4:], "x": int(it["pos"]["x"]), "y": int(it["pos"]["y"]),
                         "w": int(w), "h": int(h)})
        if cams:
            escenas[s["name"]] = cams
    return escenas


def recorte_primer_plano(cam: dict) -> dict:
    """Rectángulo con la proporción del bloque de arriba (1080x1312) dentro de la cámara.
    Cámara más angosta que el bloque: ancho completo, desde arriba (las caras van arriba).
    Cámara más ancha: alto completo, centrado."""
    x, y, w, h = cam["x"], cam["y"], cam["w"], cam["h"]
    if w / h <= ASPECTO_TOP:
        hc = int(round(w / ASPECTO_TOP))
        return {"x": x, "y": y, "w": w // 2 * 2, "h": min(h, hc) // 2 * 2}
    wc = int(round(h * ASPECTO_TOP))
    return {"x": x + (w - wc) // 2, "y": y, "w": wc // 2 * 2, "h": h // 2 * 2}


# ------------------------------------------------------------------ análisis del clip
def leer_cuadros(video: Path, fps: float = 5.0, ancho: int = 480):
    """Cuadros en gris a baja resolución (ancho x ancho*9/16). Devuelve (array N,H,W, fps)."""
    alto = ancho * 9 // 16
    cmd = ["ffmpeg", "-v", "error", "-i", str(video), "-vf", f"fps={fps},scale={ancho}:{alto},format=gray",
           "-f", "rawvideo", "-"]
    raw = subprocess.run(cmd, capture_output=True, check=True).stdout
    n = len(raw) // (ancho * alto)
    return np.frombuffer(raw[: n * ancho * alto], dtype=np.uint8).reshape(n, alto, ancho), fps


def leer_cuadro_color(video: Path, t: float) -> np.ndarray | None:
    cmd = ["ffmpeg", "-v", "error", "-ss", f"{t:.2f}", "-i", str(video), "-frames:v", "1",
           "-vf", "scale=1920:1080", "-f", "rawvideo", "-pix_fmt", "rgb24", "-"]
    raw = subprocess.run(cmd, capture_output=True).stdout
    if len(raw) < 1920 * 1080 * 3:
        return None
    return np.frombuffer(raw[: 1920 * 1080 * 3], dtype=np.uint8).reshape(1080, 1920, 3)


def cargar_barras(coleccion: Path = None) -> dict[str, list[dict]]:
    """{escena: [barras de nombre (Barra oscura) visibles]} para adivinar la escena por el cuadro."""
    d = json.loads(Path(coleccion or COLECCION_OBS).read_text(encoding="utf-8"))
    out = {}
    for s in d.get("sources", []):
        if s.get("id") != "scene":
            continue
        bs = [{"x": int(it["pos"]["x"]), "y": int(it["pos"]["y"]), "w": int(it["bounds"]["x"]), "h": int(it["bounds"]["y"])}
              for it in s.get("settings", {}).get("items", [])
              if it.get("name") == "Barra oscura" and it.get("visible", True) and (it.get("bounds") or {}).get("y", 0) <= 60]
        if bs:
            out[s["name"]] = bs
    return out


def adivinar_escena(frame: np.ndarray, escenas: dict, coleccion: Path | None = None) -> str | None:
    """Sin registro de OBS: una Conversación si todas sus barras de nombre (oscuras) están en
    su lugar; si no, "Contenido 3"."""
    def oscura(b):
        zona = frame[b["y"] + 8: b["y"] + b["h"] - 8, b["x"] + 180: b["x"] + b["w"] - 10].astype(int)
        return zona.size > 0 and zona.mean() < 85 and zona.std() < 40
    barras = cargar_barras(coleccion)
    for nombre in sorted(barras, key=lambda n: -len(barras[n])):
        if nombre in escenas and all(oscura(b) for b in barras[nombre]):
            return nombre
    return "Contenido 3" if "Contenido 3" in escenas else None


def quien_habla(cuadros: np.ndarray, fps: float, cams: list[dict], ancho: int = 480,
                suavizado_s: float = 1.5, min_seg_s: float = 2.5) -> list[dict]:
    """Segmentos [{t0, t1, cam}] (cam = índice en cams) según movimiento en cada cámara."""
    esc = ancho / 1920
    if len(cuadros) < 3 or not cams:
        return [{"t0": 0.0, "t1": len(cuadros) / fps, "cam": 0}]
    energias = []
    for c in cams:
        # zona de la cara: mitad central del ancho, del 10% al 75% del alto
        x0 = int((c["x"] + c["w"] * 0.2) * esc); x1 = int((c["x"] + c["w"] * 0.8) * esc)
        y0 = int((c["y"] + c["h"] * 0.1) * esc); y1 = int((c["y"] + c["h"] * 0.75) * esc)
        zona = cuadros[:, y0:y1, x0:x1].astype(np.int16)
        e = np.abs(np.diff(zona, axis=0)).mean(axis=(1, 2))
        e = np.concatenate([[e[0]], e])
        # movimiento absoluto menos el piso de ruido de esa cámara (normalizar por la
        # mediana premiaba al que está quieto y se mueve de vez en cuando)
        energias.append(np.maximum(0, e - np.percentile(e, 10)))
    m = np.stack(energias)  # cams x N
    k = max(1, int(suavizado_s * fps))
    ker = np.ones(k) / k
    m = np.stack([np.convolve(f, ker, mode="same") for f in m])
    elegido = m.argmax(axis=0)
    # segmentos y fusión de los cortos con el anterior
    segs = []
    for i, c in enumerate(elegido):
        t = i / fps
        if segs and segs[-1]["cam"] == int(c):
            segs[-1]["t1"] = t + 1 / fps
        else:
            segs.append({"t0": t, "t1": t + 1 / fps, "cam": int(c)})
    cambio = True
    while cambio and len(segs) > 1:
        cambio = False
        for i, s in enumerate(segs):
            if s["t1"] - s["t0"] < min_seg_s:
                if i > 0:
                    segs[i - 1]["t1"] = s["t1"]
                else:
                    segs[1]["t0"] = s["t0"]
                segs.pop(i)
                cambio = True
                break
        # unir vecinos con la misma cámara
        j = 1
        while j < len(segs):
            if segs[j]["cam"] == segs[j - 1]["cam"]:
                segs[j - 1]["t1"] = segs[j]["t1"]
                segs.pop(j)
            else:
                j += 1
    segs[0]["t0"] = 0.0
    segs[-1]["t1"] = len(cuadros) / fps + 5  # holgura hasta el final del clip
    return segs


# ------------------------------------------------------------------ quién habla por audio
def contar_pistas(mkv: Path) -> int:
    r = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "a", "-show_entries", "stream=index",
                        "-of", "csv=p=0", str(mkv)], capture_output=True, text=True)
    return len([l for l in r.stdout.split() if l.strip()])


def energia_pista(mkv: Path, pista: int, t0: float, dur: float, ventana: float = 0.25, sr: int = 8000) -> np.ndarray:
    """dB por ventana de la pista (1-based) entre t0 y t0+dur."""
    cmd = ["ffmpeg", "-v", "error", "-ss", f"{t0:.3f}", "-i", str(mkv), "-t", f"{dur:.3f}",
           "-map", f"0:a:{pista - 1}", "-ac", "1", "-ar", str(sr), "-f", "f32le", "-"]
    x = np.frombuffer(subprocess.run(cmd, capture_output=True, check=True).stdout, dtype=np.float32)
    n = int(ventana * sr)
    k = len(x) // n
    if k == 0:
        return np.array([-90.0])
    rms = np.sqrt((x[: k * n].reshape(k, n) ** 2).mean(axis=1) + 1e-12)
    return 20 * np.log10(rms)


def quien_habla_audio(mkv: Path, t0: float, dur: float, cams: list[dict], ventana: float = 0.25,
                      min_seg_s: float = 1.5) -> list[dict] | None:
    """Segmentos [{t0, t1, cam}] eligiendo la pista con más voz. None si faltan pistas."""
    pistas = [PISTAS.get(c["nombre"]) for c in cams]
    if None in pistas or contar_pistas(mkv) < max(pistas):
        return None
    m = [energia_pista(mkv, p, t0, dur, ventana) for p in pistas]
    n = min(len(e) for e in m)
    m = np.stack([e[:n] for e in m])
    # suavizado de 1 s y umbral: si nadie supera el piso, se mantiene el anterior
    k = max(1, int(1.0 / ventana))
    m = np.stack([np.convolve(e, np.ones(k) / k, mode="same") for e in m])
    piso = np.percentile(m, 20)
    elegido, actual = [], int(np.argmax(m.mean(axis=1)))
    for i in range(n):
        j = int(np.argmax(m[:, i]))
        if m[j, i] > piso + 6:
            actual = j
        elegido.append(actual)
    segs = []
    for i, c in enumerate(elegido):
        t = i * ventana
        if segs and segs[-1]["cam"] == c:
            segs[-1]["t1"] = t + ventana
        else:
            segs.append({"t0": t, "t1": t + ventana, "cam": c})
    return _fusionar(segs, min_seg_s, dur)


def _fusionar(segs: list[dict], min_seg_s: float, dur: float) -> list[dict]:
    cambio = True
    while cambio and len(segs) > 1:
        cambio = False
        for i, s in enumerate(segs):
            if s["t1"] - s["t0"] < min_seg_s:
                if i > 0:
                    segs[i - 1]["t1"] = s["t1"]
                else:
                    segs[1]["t0"] = s["t0"]
                segs.pop(i)
                cambio = True
                break
        j = 1
        while j < len(segs):
            if segs[j]["cam"] == segs[j - 1]["cam"]:
                segs[j - 1]["t1"] = segs[j]["t1"]
                segs.pop(j)
            else:
                j += 1
    segs[0]["t0"] = 0.0
    segs[-1]["t1"] = dur + 5
    return segs


def escena_registrada(mkv: Path, t0: float, t1: float) -> str | None:
    """Escena al aire entre t0 y t1 según el registro que deja en_vivo.py (OBS WebSocket)."""
    ruta = VIVO_DIR / Path(mkv).stem / "escenas.json"
    try:
        marcas = [tuple(m) for m in json.loads(ruta.read_text(encoding="utf-8"))]
    except (OSError, ValueError):
        return None
    tiempos: dict[str, float] = {}
    for (a, esc), (b, _) in zip(marcas, marcas[1:] + [(1e9, "")]):
        ini, fin = max(a, t0), min(b, t1)
        if fin > ini:
            tiempos[esc] = tiempos.get(esc, 0) + fin - ini
    return max(tiempos, key=tiempos.get) if tiempos else None


def planificar(horizontal: Path, escena: str | None = None, mkv: Path | None = None,
               t0: float | None = None) -> dict | None:
    """Plan del vertical para un horizontal_original.mp4 ya cortado (1920x1080).
    Con mkv/t0 (inicio real del corte en la grabación) se usan el registro de escenas y
    las pistas de audio por persona, si existen; si no, cuadro y movimiento."""
    coleccion = COLECCION_OBS
    if mkv is not None:  # la colección con que se grabó, si en_vivo.py la anotó
        try:
            nombre = json.loads((VIVO_DIR / Path(mkv).stem / "coleccion.json").read_text(encoding="utf-8"))["archivo"]
            for carpeta in (_ESCENAS_OBS, _ARCHIVO_OBS):  # grabaciones viejas: colección archivada
                if (carpeta / nombre).exists():
                    coleccion = carpeta / nombre
                    break
        except (OSError, ValueError, KeyError):
            pass
    escenas = cargar_escenas(coleccion)
    if escena is None and mkv is not None and t0 is not None:
        escena = escena_registrada(mkv, t0, t0 + 30)
    if escena is None:
        cuadro = leer_cuadro_color(horizontal, 1.0)
        escena = adivinar_escena(cuadro, escenas, coleccion) if cuadro is not None else None
    if escena not in escenas:
        return None
    cams = escenas[escena]
    segs, metodo = None, "movimiento"
    if mkv is not None and t0 is not None:
        try:
            dur = float(subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0",
                                        str(horizontal)], capture_output=True, text=True).stdout.strip())
            segs = quien_habla_audio(Path(mkv), t0, dur, cams)
            metodo = "audio"
        except Exception:  # noqa: BLE001
            segs = None
    if segs is None:
        metodo = "movimiento"
        cuadros, fps = leer_cuadros(horizontal)
        segs = quien_habla(cuadros, fps, cams)
    return {"escena": escena, "cams": cams, "recortes": [recorte_primer_plano(c) for c in cams], "segs": segs,
            "metodo": metodo}


# ------------------------------------------------------------------ filtro ffmpeg
def filtro(plan: dict, con_titulo: bool, cta_input: int | None = None) -> str:
    """filter_complex hasta [withlogo]. Entradas: [0:v] horizontal 1920x1080, [1:v] logo
    (no se usa: el programa ya trae su logo), [2:v] PNG del título (si con_titulo)."""
    rec = plan["recortes"]
    usados = sorted({s["cam"] for s in plan["segs"]})
    n = len(usados)
    g = [f"[0:v]scale=1920:1080,setsar=1,split={n + 1}[prog]" + "".join(f"[c{i}]" for i in usados)]
    g.append(f"[prog]scale={OUT_W}:{PROG_H},setsar=1[bot]")
    for i in usados:
        r = rec[i]
        g.append(f"[c{i}]crop={r['w']}:{r['h']}:{r['x']}:{r['y']},scale={OUT_W}:{TOP_H}:flags=lanczos,"
                 f"unsharp=5:5:0.6,setsar=1[t{i}]")
    base = f"t{usados[0]}"
    for i in usados[1:]:
        en = "+".join(f"between(t,{s['t0']:.2f},{s['t1']:.2f})" for s in plan["segs"] if s["cam"] == i)
        g.append(f"[{base}][t{i}]overlay=0:0:enable='{en}'[o{i}]")
        base = f"o{i}"
    g.append(f"[{base}][bot]vstack,drawbox=x=0:y={TOP_H - 4}:w={OUT_W}:h=8:color={ROJO}:t=fill[st]")
    if cta_input is not None:  # llamado a entrar al programa (cuñas en vivo)
        g.append(f"[st][{cta_input}:v]overlay=0:{CTA_Y}[st2]")
        st = "st2"
    else:
        st = "st"
    if con_titulo:
        g.append(f"[{st}][2:v]overlay=0:{TITULO_Y}[withlogo]")
    else:
        g.append(f"[{st}]null[withlogo]")
    return ";".join(g)


SUBTITULOS = {"alineacion": 2, "margen_v": PROG_H + 70}
TITULO_ALTO = 300  # alto de la banda del título sobre el primer plano (en_vivo.py lo agranda)
TITULO_Y = 40  # en historias se baja, para que no lo tape la barra de Instagram
CTA_PNG = None  # Path de la banda "entra a ver el programa" (solo cuñas en vivo; la pone en_vivo.py)
CTA_ALTO = 170
CTA_Y = TOP_H - CTA_ALTO - 4  # justo sobre la línea roja, fuera de la barra de respuesta de Instagram
