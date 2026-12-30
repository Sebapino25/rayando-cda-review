"""Corte horizontal para «Edición por encargo» (30/12/2026).

Los reels verticales los arma la Agencia del Barrio (motor de reels, 1080x1920, hasta 3 min).
Los encargos horizontales o de más de 3 minutos (hasta 10) pasan por aquí, en La Herramienta:

1. Transcribe cada video con Whisper (como el programa) y hace hojas de cuadros con su segundo.
2. Claude (suscripción, `claude -p`, solo lectura) mira las hojas y la transcripción y elige los
   tramos, en orden, para la instrucción y la duración pedidas.
3. ffmpeg corta cada tramo a 1920x1080 / 30 fps (lo vertical va sobre su propio fondo difuminado),
   los une, pone el logo del programa en su esquina y deja el sonido en -14 LUFS.

Primera versión: corte limpio con el audio original y el logo, sin música ni textos animados.
Deja `resultado.json` con el mismo contrato que la Agencia (ver encargos.CONTRATO_AGENCIA).

Prueba sin el resto del flujo:
    python corte_horizontal.py pedido.json [--programa spa]
"""
from __future__ import annotations

import json
import math
import os
import subprocess
import sys
import time
from pathlib import Path

if __name__ == "__main__":
    import programa_cli  # noqa: F401  (antes de config: fija PROGRAMA)
import config
import ffmpeg_utils

ANCHO, ALTO, FPS = 1920, 1080, 30
LUFS = -14.0
MAX_CUADROS_VIDEO = 120          # cuadros por video en las hojas (se espacian en videos largos)
COLUMNAS, MINIATURA = 6, (384, 216)
CUADROS_POR_HOJA = 48            # 8 filas de 6: una hoja legible por imagen
TRAMO_MIN_SEG = 1.5
FUNDIDO_SEG = 0.12               # fundido corto de audio en cada unión para que no chasquee
LOGO_ANCHO = 170
LOGO_MARGEN = 40
MODELO = os.environ.get("ENCARGO_HORIZONTAL_MODELO", "opus")
TIMEOUT_IA_SEG = 30 * 60

SCHEMA = {
    "type": "object",
    "properties": {
        "titulo": {"type": "string"},
        "resumen": {"type": "string"},
        "tramos": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "archivo": {"type": "string"},
                    "desde": {"type": "number"},
                    "hasta": {"type": "number"},
                    "motivo": {"type": "string"},
                },
                "required": ["archivo", "desde", "hasta"],
            },
        },
        "observaciones": {"type": "array", "items": {"type": "string"}},
        "material_trae_logo": {"type": "boolean"},
    },
    "required": ["titulo", "resumen", "tramos", "material_trae_logo"],
}


def _log(texto: str) -> None:
    print(f"[horizontal {time.strftime('%H:%M:%S')}] {texto}", flush=True)


# ---------- Material ----------

def transcribir(video: Path, cache: Path) -> list[dict]:
    """Segmentos [{desde, hasta, texto}] de Whisper; se guardan para no repetir."""
    if cache.exists():
        return json.loads(cache.read_text(encoding="utf-8"))
    import transcribir as tr
    first, iterator, _ = tr.load_model_and_start(video, config.WHISPER_MODEL_SIZE)
    segs = []
    for s in ([first] if first else []) + list(iterator):
        texto = s.text.strip()
        if texto:
            segs.append({"desde": round(s.start, 1), "hasta": round(s.end, 1), "texto": texto})
    cache.write_text(json.dumps(segs, ensure_ascii=False), encoding="utf-8")
    return segs


def paso_cuadros(duracion: float) -> float:
    return max(2.0, round(duracion / MAX_CUADROS_VIDEO, 1))


def hojas_de_cuadros(video: Path, duracion: float, carpeta: Path) -> list[Path]:
    """Hojas JPG con miniaturas etiquetadas con su segundo (como una hoja de contacto)."""
    from PIL import Image, ImageDraw, ImageFont

    carpeta.mkdir(parents=True, exist_ok=True)
    hechas = sorted(carpeta.glob("hoja-*.jpg"))
    if hechas:
        return hechas
    paso = paso_cuadros(duracion)
    tmp = carpeta / "cuadros"
    tmp.mkdir(exist_ok=True)
    ffmpeg_utils.run_ffmpeg([
        "ffmpeg", "-y", "-v", "error", "-i", str(video), "-vf",
        f"fps=1/{paso},scale={MINIATURA[0]}:{MINIATURA[1]}:force_original_aspect_ratio=decrease,"
        f"pad={MINIATURA[0]}:{MINIATURA[1]}:(ow-iw)/2:(oh-ih)/2",
        "-q:v", "4", str(tmp / "c_%05d.jpg"),
    ])
    cuadros = sorted(tmp.glob("c_*.jpg"))
    try:
        fuente = ImageFont.truetype("arial.ttf", 22)
    except OSError:
        fuente = ImageFont.load_default()
    hojas = []
    for n in range(0, len(cuadros), CUADROS_POR_HOJA):
        grupo = cuadros[n:n + CUADROS_POR_HOJA]
        filas = math.ceil(len(grupo) / COLUMNAS)
        etiqueta = 30
        hoja = Image.new("RGB", (COLUMNAS * MINIATURA[0], filas * (MINIATURA[1] + etiqueta)), (24, 24, 24))
        d = ImageDraw.Draw(hoja)
        for i, ruta in enumerate(grupo):
            t = (n + i) * paso
            x, y = (i % COLUMNAS) * MINIATURA[0], (i // COLUMNAS) * (MINIATURA[1] + etiqueta)
            hoja.paste(Image.open(ruta).convert("RGB"), (x, y + etiqueta))
            d.text((x + 6, y + 4), f"{video.name}  {int(t // 60)}:{t % 60:04.1f}  ({t:.1f} s)", font=fuente,
                   fill=(255, 255, 255))
        destino = carpeta / f"hoja-{len(hojas) + 1:02d}.jpg"
        hoja.save(destino, quality=85)
        hojas.append(destino)
    for ruta in cuadros:
        ruta.unlink(missing_ok=True)
    return hojas


# ---------- Selección de tramos ----------

def _texto_transcripcion(segs: list[dict]) -> str:
    if not segs:
        return "   (sin voz detectada)"
    return "\n".join(f"   [{s['desde']:.1f}-{s['hasta']:.1f}] {s['texto']}" for s in segs)


def prompt_seleccion(pedido: dict, materiales: list[dict], nombre_programa: str) -> str:
    bloques = []
    for m in materiales:
        hojas = ", ".join(f"`{h}`" for h in m["hojas"])
        bloques.append(
            f"### {m['archivo']} ({m['duracion']:.1f} s, {m['ancho']}x{m['alto']})\n"
            f"Hojas de cuadros (un cuadro cada {m['paso']:g} s, cada miniatura dice su segundo): {hojas}\n"
            f"Transcripción:\n{_texto_transcripcion(m['segmentos'])}"
        )
    cambios = (f"\nCambios pedidos sobre la versión anterior: «{pedido['cambios_pedidos']}»"
               if pedido.get("cambios_pedidos") else "")
    return f"""Eres el editor de {nombre_programa}. Arma un video HORIZONTAL (1920x1080) a partir del material.

Instrucción del equipo: «{pedido['instruccion']}»{cambios}
Duración objetivo: {pedido['duracion_objetivo_seg']} s (puedes quedar hasta un 10 % abajo; nunca arriba).

Material:
{chr(10).join(bloques)}

Mira TODAS las hojas de cuadros con la herramienta Read antes de elegir (son imágenes). Después responde con:
- `tramos`: en el orden en que van en el video. `archivo` exacto, `desde` y `hasta` en segundos del archivo.
  Cada tramo de al menos {TRAMO_MIN_SEG:g} s. Si alguien habla, corta en pausas: nunca a mitad de palabra
  (usa los tiempos de la transcripción, con 0,3 s de aire). Evita imagen movida, negra o tapada.
- `titulo`: título corto del video (para YouTube no listado).
- `resumen`: una línea para el equipo: qué armaste.
- `observaciones`: lo que el equipo debería revisar antes de publicar (dudas, partes flojas, permisos).
- `material_trae_logo`: true si el material ya trae quemado el logo de {nombre_programa} en casi todos los
  cuadros (entonces no se agrega otro encima); false si no lo trae.
Español de Chile, tuteo, sin voseo. No inventes nada que no esté en el material."""


def pedir_tramos(pedido: dict, materiales: list[dict], carpeta: Path, nombre_programa: str) -> dict:
    import ia_cliente
    exe = ia_cliente.ejecutable_claude()
    cmd = [
        exe, "-p", "--output-format", "json", "--model", MODELO,
        "--tools", "Read", "--allowedTools", "Read",
        "--setting-sources", "", "--strict-mcp-config", "--disable-slash-commands",
        "--no-session-persistence",
        "--json-schema", json.dumps(SCHEMA, ensure_ascii=False, separators=(",", ":")),
    ]
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0) if sys.platform == "win32" else 0
    proc = subprocess.run(
        cmd, input=prompt_seleccion(pedido, materiales, nombre_programa).encode("utf-8"),
        capture_output=True, cwd=str(carpeta), env=ia_cliente.entorno_suscripcion(),
        timeout=TIMEOUT_IA_SEG, creationflags=flags,
    )
    salida = proc.stdout.decode("utf-8", errors="replace").strip()
    (carpeta / "ia-seleccion.log").write_text(
        salida + "\n--- stderr ---\n" + proc.stderr.decode("utf-8", errors="replace"), encoding="utf-8")
    try:
        d = json.loads(salida)
    except json.JSONDecodeError:
        raise RuntimeError(f"La IA no devolvió la selección (código {proc.returncode}).")
    if d.get("is_error") or proc.returncode != 0:
        raise RuntimeError(f"La IA falló al elegir los tramos: {str(d.get('result'))[:300]}")
    data = d.get("structured_output")
    if data is None:
        data = json.loads(d.get("result") or "{}")
    return data


def limpiar_tramos(tramos: list[dict], duraciones: dict[str, float], objetivo: float) -> tuple[list[dict], list[str]]:
    """Ajusta los tramos a lo que existe y al tope de duración. Devuelve (tramos, avisos)."""
    limpios, avisos, total = [], [], 0.0
    for t in tramos:
        nombre = Path(str(t.get("archivo", ""))).name
        if nombre not in duraciones:
            avisos.append(f"Tramo descartado: no existe «{nombre}».")
            continue
        desde = max(0.0, float(t["desde"]))
        hasta = min(duraciones[nombre], float(t["hasta"]))
        if hasta - desde < TRAMO_MIN_SEG:
            avisos.append(f"Tramo descartado por corto: {nombre} {desde:.1f}-{hasta:.1f}.")
            continue
        if total + (hasta - desde) > objetivo:
            hasta = desde + (objetivo - total)
            if hasta - desde < TRAMO_MIN_SEG:
                avisos.append("Se cortaron los últimos tramos para no pasar la duración pedida.")
                break
            avisos.append("El último tramo se acortó para no pasar la duración pedida.")
        limpios.append({"archivo": nombre, "desde": round(desde, 2), "hasta": round(hasta, 2),
                        "motivo": t.get("motivo", "")})
        total += hasta - desde
        if total >= objetivo - 0.01:
            break
    return limpios, avisos


# ---------- Render ----------

def filtro_lienzo() -> str:
    """Cualquier proporción a 1920x1080: la imagen entera al centro sobre su propio fondo difuminado."""
    return (f"[0:v]split=2[a][b];"
            f"[a]scale={ANCHO}:{ALTO}:force_original_aspect_ratio=increase,crop={ANCHO}:{ALTO},boxblur=30:2,"
            f"eq=brightness=-0.08[fondo];"
            f"[b]scale={ANCHO}:{ALTO}:force_original_aspect_ratio=decrease[img];"
            f"[fondo][img]overlay=(W-w)/2:(H-h)/2,fps={FPS},setsar=1,format=yuv420p[v]")


def cortar_tramo(fuente: Path, desde: float, hasta: float, destino: Path) -> None:
    largo = hasta - desde
    entrada = ["ffmpeg", "-y", "-v", "error", "-ss", f"{desde:.3f}", "-t", f"{largo:.3f}", "-i", str(fuente),
               "-f", "lavfi", "-t", f"{largo:.3f}", "-i", "anullsrc=r=48000:cl=stereo"]
    if _tiene_audio(fuente):
        filtro = (filtro_lienzo() + f";[0:a]aresample=48000,aformat=channel_layouts=stereo,"
                  f"afade=t=in:d={FUNDIDO_SEG},afade=t=out:st={max(0.0, largo - FUNDIDO_SEG):.3f}:d={FUNDIDO_SEG}[au]")
        mapa = ["-map", "[v]", "-map", "[au]"]
    else:  # sin audio: silencio, para que la unión no se descuadre
        filtro, mapa = filtro_lienzo(), ["-map", "[v]", "-map", "1:a"]
    ffmpeg_utils.run_ffmpeg([*entrada, "-filter_complex", filtro, *mapa, "-c:v", "libx264", "-preset", "medium",
                             "-crf", "19", "-c:a", "aac", "-b:a", "192k", "-ar", "48000", str(destino)])


def _tiene_audio(video: Path) -> bool:
    r = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "a", "-show_entries", "stream=index",
                        "-of", "csv=p=0", str(video)], capture_output=True, text=True)
    return bool(r.stdout.strip())


def _dimensiones(video: Path) -> tuple[int, int]:
    r = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries",
                        "stream=width,height:stream_side_data=rotation", "-of", "json", str(video)],
                       capture_output=True, text=True)
    s = (json.loads(r.stdout or "{}").get("streams") or [{}])[0]
    w, h = int(s.get("width") or 0), int(s.get("height") or 0)
    rot = next((abs(int(x.get("rotation", 0))) for x in s.get("side_data_list") or [] if "rotation" in x), 0)
    return (h, w) if rot in (90, 270) else (w, h)


def _loudnorm_dos_pasadas(video: Path) -> str:
    """Mide primero y corrige después: una sola pasada deja el sonido 1 a 2 LU abajo del objetivo."""
    base = f"loudnorm=I={LUFS}:TP=-1.5:LRA=11"
    r = subprocess.run(["ffmpeg", "-hide_banner", "-i", str(video), "-af", base + ":print_format=json",
                        "-f", "null", "-"], capture_output=True, text=True, encoding="utf-8", errors="replace")
    try:
        m = json.loads(r.stderr[r.stderr.rindex("{"):r.stderr.rindex("}") + 1])
        return (f"{base}:measured_I={m['input_i']}:measured_TP={m['input_tp']}:measured_LRA={m['input_lra']}"
                f":measured_thresh={m['input_thresh']}:offset={m['target_offset']}:linear=true")
    except (ValueError, KeyError):
        return base


def unir_y_terminar(partes: list[Path], logo: Path | None, posicion: str, destino: Path) -> None:
    lista = destino.with_suffix(".txt")
    lista.write_text("".join(f"file '{p.as_posix()}'\n" for p in partes), encoding="utf-8")
    unido = destino.with_name(destino.stem + "_unido.mp4")
    ffmpeg_utils.run_ffmpeg(["ffmpeg", "-y", "-v", "error", "-f", "concat", "-safe", "0", "-i", str(lista),
                             "-c", "copy", str(unido)])
    entradas = ["-i", str(unido)]
    audio = f"[0:a]{_loudnorm_dos_pasadas(unido)}[au]"
    if logo and logo.exists():
        x = f"W-w-{LOGO_MARGEN}" if "right" in posicion else str(LOGO_MARGEN)
        y = f"H-h-{LOGO_MARGEN}" if "bottom" in posicion else str(LOGO_MARGEN)
        entradas += ["-i", str(logo)]
        video = f"[1:v]scale={LOGO_ANCHO}:-1,format=rgba,colorchannelmixer=aa=0.9[lg];[0:v][lg]overlay={x}:{y}[v]"
    else:
        video = "[0:v]null[v]"
    ffmpeg_utils.run_ffmpeg(["ffmpeg", "-y", "-v", "error", *entradas, "-filter_complex", f"{video};{audio}",
                             "-map", "[v]", "-map", "[au]", "-c:v", "libx264", "-preset", "medium", "-crf", "20",
                             "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "192k", "-ar", "48000",
                             "-movflags", "+faststart", str(destino)])
    unido.unlink(missing_ok=True)
    lista.unlink(missing_ok=True)


# ---------- Orquestación ----------

def armar(pedido: dict) -> dict:
    """Arma el video y escribe resultado.json en salida_dir. Devuelve el resultado."""
    salida = Path(pedido["salida_dir"])
    salida.mkdir(parents=True, exist_ok=True)
    material = Path(pedido["material_dir"])
    trabajo = material.parent / "horizontal"
    trabajo.mkdir(exist_ok=True)
    nombre_programa = getattr(config, "NOMBRE_PROGRAMA", None) or (
        "SPAreírse" if config.PROGRAMA == "spa" else "Rayando el CDA")
    try:
        videos = sorted(p for p in material.iterdir() if p.is_file() and p.suffix.lower() in
                        {".mp4", ".mov", ".m4v", ".mkv", ".avi", ".3gp", ".webm", ".mts"})
        if not videos:
            raise RuntimeError("No hay videos en el material.")
        materiales = []
        for v in videos:
            dur = ffmpeg_utils.ffprobe_duration(v)
            w, h = _dimensiones(v)
            base = trabajo / v.stem
            base.mkdir(exist_ok=True)
            _log(f"{v.name}: transcribiendo y armando hojas ({dur:.0f} s)")
            segs = transcribir(v, base / "transcripcion.json")
            hojas = hojas_de_cuadros(v, dur, base)
            materiales.append({"archivo": v.name, "duracion": dur, "ancho": w, "alto": h, "segmentos": segs,
                               "paso": paso_cuadros(dur), "hojas": [h_.relative_to(trabajo).as_posix() for h_ in hojas]})
        _log("la IA elige los tramos")
        eleccion = pedir_tramos(pedido, materiales, trabajo, nombre_programa)
        (salida / "seleccion.json").write_text(json.dumps(eleccion, ensure_ascii=False, indent=2), encoding="utf-8")
        tramos, avisos = limpiar_tramos(eleccion.get("tramos") or [], {m["archivo"]: m["duracion"] for m in materiales},
                                        float(pedido["duracion_objetivo_seg"]))
        if not tramos:
            raise RuntimeError("La IA no dejó ningún tramo utilizable.")
        _log(f"cortando {len(tramos)} tramos")
        partes_dir = trabajo / f"partes-v{pedido['version']}"
        partes_dir.mkdir(exist_ok=True)
        partes = []
        for i, t in enumerate(tramos, 1):
            parte = partes_dir / f"p{i:03d}.mp4"
            cortar_tramo(material / t["archivo"], t["desde"], t["hasta"], parte)
            partes.append(parte)
        final = salida / f"encargo-{str(pedido['id'])[:8]}_v{pedido['version']}_horizontal.mp4"
        _log("uniendo, logo y sonido")
        logo = None if eleccion.get("material_trae_logo") else Path(config.LOGO_PATH)
        unir_y_terminar(partes, logo, getattr(config, "LOGO_POSICION", "top-right"), final)
        for p in partes:
            p.unlink(missing_ok=True)
        duracion = ffmpeg_utils.ffprobe_duration(final)
        resultado = {
            "ok": True, "video": str(final), "duracion_seg": round(duracion, 1),
            "resumen": eleccion.get("resumen") or "Corte horizontal armado.",
            "informe": {"modo": "horizontal", "titulo": eleccion.get("titulo"), "tramos": tramos,
                        "logo_agregado": logo is not None,
                        "observaciones": list(eleccion.get("observaciones") or []) + avisos +
                        ["Versión horizontal: corte limpio con el audio original y el logo, sin música ni textos."]},
        }
        _log(f"listo: {duracion:.1f} s")
    except Exception as e:  # noqa: BLE001  el encargo queda en error con el motivo
        resultado = {"ok": False, "error": str(e)[:500]}
        _log(f"error: {e}")
    (salida / "resultado.json").write_text(json.dumps(resultado, ensure_ascii=False, indent=2), encoding="utf-8")
    return resultado


if __name__ == "__main__":
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except Exception:  # noqa: BLE001
        pass
    r = armar(json.loads(Path(sys.argv[1]).read_text(encoding="utf-8")))
    sys.exit(0 if r.get("ok") else 1)
