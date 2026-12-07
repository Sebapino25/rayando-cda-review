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
COLECCION_OBS = Path.home() / "AppData/Roaming/obs-studio/basic/scenes/Rayando_Lunes.json"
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


def adivinar_escena(frame: np.ndarray, escenas: dict) -> str | None:
    """Sin registro de OBS: "Conversación 3" si sus tres barras de nombre (oscuras) están
    en su lugar; si no, la primera escena de contenido con 3 cámaras."""
    def barra_oscura(cam):
        y0 = cam["y"] + cam["h"] - 45
        zona = frame[y0 + 5: y0 + 40, cam["x"] + 180: cam["x"] + cam["w"] - 10].astype(int)
        if zona.size == 0:
            return False
        lum = zona.mean(axis=2)
        return (lum < 70).mean() > 0.8
    conv = escenas.get("Conversación 3")
    if conv and all(barra_oscura(c) for c in conv):
        return "Conversación 3"
    for nombre in ("Contenido 3",):
        if nombre in escenas:
            return nombre
    return None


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


def planificar(horizontal: Path, escena: str | None = None) -> dict | None:
    """Plan del vertical para un horizontal_original.mp4 ya cortado (1920x1080)."""
    escenas = cargar_escenas()
    if escena is None:
        cuadro = leer_cuadro_color(horizontal, 1.0)
        escena = adivinar_escena(cuadro, escenas) if cuadro is not None else None
    if escena not in escenas:
        return None
    cams = escenas[escena]
    cuadros, fps = leer_cuadros(horizontal)
    segs = quien_habla(cuadros, fps, cams)
    return {"escena": escena, "cams": cams, "recortes": [recorte_primer_plano(c) for c in cams], "segs": segs}


# ------------------------------------------------------------------ filtro ffmpeg
def filtro(plan: dict, con_titulo: bool) -> str:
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
    if con_titulo:
        g.append("[st][2:v]overlay=0:40[withlogo]")
    else:
        g.append("[st]null[withlogo]")
    return ";".join(g)


SUBTITULOS = {"alineacion": 2, "margen_v": PROG_H + 70}
