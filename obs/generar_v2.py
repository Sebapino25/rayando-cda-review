"""Genera la colección de escenas Rayando_Lunes_v2 (sin márgenes, audio por pistas)
a partir de Rayando_Lunes.json, sin tocar la original.
Pistas: 1 = mezcla completa (transmisión), 2 = Seba, 3 = Cristián, 4 = René, 5 = Invitado."""
import json, sys, copy
from pathlib import Path

ORIG = Path.home() / "AppData/Roaming/obs-studio/basic/scenes/Rayando_Lunes.json"
DEST = Path(sys.argv[1]) if len(sys.argv) > 1 else ORIG.with_name("Rayando_Lunes_v2.json")
# Margen chico (v3, a pedido de Seba): 48 px a los lados, 40 arriba, 16 entre cuadros;
# los cuadros terminan en y=856, justo sobre la franja del GC (parte en y=869).
MARGEN, SEP, ARRIBA, ABAJO = 48, 16, 40, 856
GC_TOP = ABAJO
COL_W = 464           # columna de cámaras en las escenas de contenido
PISTAS = {"Cam Seba": 2, "Cam Cristian": 3, "Cam Rene": 4, "Cam Invitado": 5}

d = json.loads(ORIG.read_text(encoding="utf-8"))
d["name"] = "Rayando_Lunes_v2"
src = {s["name"]: s for s in d["sources"]}

def colocar(it, x, y, w, h):
    it["pos"] = {"x": float(x), "y": float(y)}
    it["pos_rel"] = {"x": (x - 960) / 540, "y": (y - 540) / 540}
    it["bounds"] = {"x": float(w), "y": float(h)}
    it["bounds_rel"] = {"x": w / 540, "y": h / 540}

def cams_de(items):
    return [it for it in items if it["name"].startswith("Cam ")]

def conversacion(nombre):
    items = src[nombre]["settings"]["items"]
    cams = sorted(cams_de(items), key=lambda i: i["pos"]["x"])
    n = len(cams); w = (1920 - 2 * MARGEN - (n - 1) * SEP) // n; h = ABAJO - ARRIBA
    viejos = [(c["pos"]["x"], c["pos"]["x"] + c["bounds"]["x"]) for c in cams]
    for k, c in enumerate(cams):
        colocar(c, MARGEN + k * (w + SEP), ARRIBA, w, h)
    # barras y nombres: abajo a la izquierda de su cámara (según dónde estaban)
    for it in items:
        if it["name"] == "Barra oscura" or it["name"].startswith("Nombre "):
            x = it["pos"]["x"]
            k = next((j for j, (a, b) in enumerate(viejos) if a - 20 <= x <= b), None)
            if k is None:
                continue
            x0 = MARGEN + k * (w + SEP)
            if it["name"] == "Barra oscura":
                colocar(it, x0, ABAJO - 50, min(w, 360), 50)
            else:
                colocar(it, x0 + 14, ABAJO - 47, min(330, w - 28), 44)

def contenido(nombre):
    items = src[nombre]["settings"]["items"]
    cams = sorted(cams_de(items), key=lambda i: i["pos"]["y"])
    n = len(cams); h = (ABAJO - ARRIBA - (n - 1) * SEP) // n
    x_col = 1920 - MARGEN - COL_W
    for k, c in enumerate(cams):
        colocar(c, x_col, ARRIBA + k * (h + SEP), COL_W, h)
    for it in items:
        if it["name"] == "📺 Contenido":
            colocar(it, MARGEN, ARRIBA, x_col - SEP - MARGEN, ABAJO - ARRIBA)

conversacion("Conversación 3"); conversacion("Conversación 4 (invitado)")
contenido("Contenido 3"); contenido("Contenido 4 (invitado)")

# audio: todo a la pista 1; cada cámara además a su pista
for s in d["sources"]:
    if s.get("id") == "scene":
        continue
    s["mixers"] = 1 | (1 << (PISTAS[s["name"]] - 1)) if s["name"] in PISTAS else (1 if s.get("mixers", 0) else 0)
for k in ("AuxAudioDevice1", "AuxAudioDevice2", "DesktopAudioDevice1", "DesktopAudioDevice2"):
    if k in d:
        d[k]["mixers"] = 3 if k == "AuxAudioDevice1" else 1  # Mic/Aux = micrófono de Seba (pistas 1 y 2)
DEST.write_text(json.dumps(d, ensure_ascii=False, indent=4), encoding="utf-8")
print("Escrito:", DEST)
