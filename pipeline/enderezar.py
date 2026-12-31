"""Enderezar videos grabados de lado antes de mandarlos a la Agencia (31/12/2026).

Algunos celulares guardan la orientación mal: el video dice «vertical» pero lo grabado está acostado
(la entrevista de Pepe Rojas en el encargo de René). El motor de reels de la Agencia confía en esa marca
y el video le llega acostado, así que lo descarta. Aquí Claude (suscripción, `claude -p`, solo lectura)
mira cuatro cuadros de cada video y dice cuáles hay que girar; esos se vuelven a codificar derechos en
otra carpeta (`material-derecho/`) con el mismo nombre y los demás se enlazan sin copiar.

Nunca frena un encargo: si algo falla, se sigue con el material tal como vino.
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import ffmpeg_utils

GIRO = {90: "transpose=1", 180: "hflip,vflip", 270: "transpose=2"}  # grados en sentido horario
MODELO = os.environ.get("ENCARGO_HORIZONTAL_MODELO", "opus")
TIMEOUT_IA_SEG = 15 * 60
ALTO_CUADRO = 240

SCHEMA = {
    "type": "object",
    "properties": {
        "girar": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "archivo": {"type": "string"},
                    "grados": {"type": "integer", "enum": [90, 180, 270]},
                },
                "required": ["archivo", "grados"],
            },
        },
    },
    "required": ["girar"],
}


def _log(texto: str) -> None:
    print(f"[enderezar] {texto}", flush=True)


def tira_de_cuadros(video: Path, destino: Path) -> Path:
    """Cuatro cuadros del video (como lo muestra un reproductor) uno al lado del otro."""
    if destino.exists():
        return destino
    dur = ffmpeg_utils.ffprobe_duration(video) or 1.0
    paso = max(dur / 5, 0.1)
    ffmpeg_utils.run_ffmpeg([
        "ffmpeg", "-y", "-v", "error", "-i", str(video), "-vf",
        f"fps=1/{paso:.3f},scale=-2:{ALTO_CUADRO},tile=4x1:padding=6:color=black",
        "-frames:v", "1", "-q:v", "4", str(destino),
    ])
    return destino


def prompt_giros(tiras: dict[str, Path]) -> str:
    lista = "\n".join(f"- `{nombre}`: lee `{ruta.name}`" for nombre, ruta in tiras.items())
    return f"""Cada imagen es una tira con cuatro cuadros de un video, tal como lo muestra un reproductor.
Revisa si el video se ve acostado o de cabeza: personas tendidas de lado, horizonte vertical, letreros girados.
Para cada video que NO esté derecho, di cuántos grados hay que girarlo en sentido horario para que quede
derecho (90, 180 o 270). Un video derecho no va en la lista. Si dudas, no lo incluyas.

{lista}

Responde solo con el JSON pedido."""


def pedir_giros(tiras: dict[str, Path], carpeta: Path) -> dict[str, int]:
    import ia_cliente
    cmd = [
        ia_cliente.ejecutable_claude(), "-p", "--output-format", "json", "--model", MODELO,
        "--tools", "Read", "--allowedTools", "Read",
        "--setting-sources", "", "--strict-mcp-config", "--disable-slash-commands",
        "--no-session-persistence",
        "--json-schema", json.dumps(SCHEMA, separators=(",", ":")),
    ]
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0) if sys.platform == "win32" else 0
    proc = subprocess.run(cmd, input=prompt_giros(tiras).encode("utf-8"), capture_output=True, cwd=str(carpeta),
                          env=ia_cliente.entorno_suscripcion(), timeout=TIMEOUT_IA_SEG, creationflags=flags)
    salida = proc.stdout.decode("utf-8", errors="replace").strip()
    (carpeta / "ia-giros.log").write_text(
        salida + "\n--- stderr ---\n" + proc.stderr.decode("utf-8", errors="replace"), encoding="utf-8")
    d = json.loads(salida)
    if d.get("is_error") or proc.returncode != 0:
        raise RuntimeError(f"La IA falló al revisar los giros: {str(d.get('result'))[:200]}")
    data = d.get("structured_output")
    if data is None:
        data = json.loads(d.get("result") or "{}")
    return limpiar(data.get("girar") or [], set(tiras))


def limpiar(girar: list[dict], nombres: set[str]) -> dict[str, int]:
    return {g["archivo"]: int(g["grados"]) for g in girar
            if g.get("archivo") in nombres and int(g.get("grados") or 0) in GIRO}


def girar_video(origen: Path, destino: Path, grados: int) -> None:
    """Aplica la orientación guardada (autorotate) y además el giro pedido; la salida queda sin marca de giro."""
    parcial = destino.with_name(destino.stem + ".parcial" + destino.suffix)
    ffmpeg_utils.run_ffmpeg([
        "ffmpeg", "-y", "-v", "error", "-i", str(origen), "-vf", GIRO[grados],
        "-c:v", "libx264", "-crf", "18", "-preset", "veryfast", "-pix_fmt", "yuv420p",
        "-c:a", "copy", "-metadata:s:v:0", "rotate=0", "-movflags", "+faststart", str(parcial),
    ])
    parcial.replace(destino)


def _enlazar(origen: Path, destino: Path) -> None:
    if destino.exists():
        if destino.stat().st_size == origen.stat().st_size:
            return
        destino.unlink()
    try:
        os.link(origen, destino)
    except OSError:
        shutil.copy2(origen, destino)


def material_derecho(videos: list[Path], carpeta: Path) -> tuple[Path, dict[str, int]]:
    """Devuelve la carpeta que se le pasa a la Agencia y los giros aplicados. Si falla, la carpeta original."""
    original = videos[0].parent
    try:
        trabajo = carpeta / "giros"
        trabajo.mkdir(parents=True, exist_ok=True)
        cache = trabajo / "giros.json"
        nombres = sorted(v.name for v in videos)
        guardado = json.loads(cache.read_text(encoding="utf-8")) if cache.exists() else {}
        if guardado.get("archivos") == nombres:
            giros = {k: int(v) for k, v in guardado["giros"].items()}
        else:
            tiras = {v.name: tira_de_cuadros(v, trabajo / f"{v.stem}.jpg") for v in videos}
            giros = pedir_giros(tiras, trabajo)
            cache.write_text(json.dumps({"archivos": nombres, "giros": giros}, ensure_ascii=False, indent=1),
                             encoding="utf-8")
        if not giros:
            return original, {}
        destino = carpeta / "material-derecho"
        destino.mkdir(exist_ok=True)
        hecho = trabajo / "aplicados.json"
        aplicados = json.loads(hecho.read_text(encoding="utf-8")) if hecho.exists() else {}
        for v in videos:
            final = destino / v.name
            if v.name in giros:
                firma = f"{giros[v.name]}:{v.stat().st_size}"
                if aplicados.get(v.name) != firma or not final.exists():
                    _log(f"girando {v.name} {giros[v.name]}°")
                    if final.exists():
                        final.unlink()
                    girar_video(v, final, giros[v.name])
                    aplicados[v.name] = firma
            else:
                _enlazar(v, final)
        hecho.write_text(json.dumps(aplicados, indent=1), encoding="utf-8")
        for sobra in destino.iterdir():
            if sobra.is_file() and sobra.name not in {v.name for v in videos}:
                sobra.unlink()
        return destino, giros
    except Exception as e:  # noqa: BLE001  enderezar nunca frena el encargo
        _log(f"no se pudo revisar los giros ({e}); sigue con el material tal como vino")
        return original, {}
