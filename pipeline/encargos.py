"""Edición por encargo: el lado del PC (plan del 27/12/2026, docs/encargos-diseno.md).

Toma UN encargo de <schema del programa>.encargos (Rayando o SPA, `--programa spa`) (estado «nuevo» o «cambios»), baja la
carpeta de Drive, transcribe la instrucción en audio si la hay, le pide el video
a la Agencia del Barrio como proceso aparte y deja el resultado «pendiente» en
la app (YouTube no listado + mp4 en Storage). Nada se publica.

La Agencia vive en otro repo (privado). Este repo es público: aquí no se copia
nada de su código, solo se llama a su módulo con un pedido en JSON y se lee el
resultado. El contrato está en CONTRATO_AGENCIA (abajo).

Uso:
    python encargos.py                    # procesa a lo más un encargo y termina
    python encargos.py --dry-run          # dice qué tomaría, sin cambiar nada
    python encargos.py --programa spa      # lo mismo para SPAreírse (su tabla, su canal, su marca)
    python encargos.py --autorizar-drive  # una vez: permiso de lectura de Drive (sirve para los dos)
"""
from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import traceback
from datetime import datetime, timedelta, timezone
from pathlib import Path

import programa_cli  # noqa: F401  (antes de config: fija PROGRAMA)
import config

try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:
    pass

# --- Dónde y con qué ---
ENCARGOS_DIR = config.BASE_DIR / "encargos"          # ruta nueva; no se mueve nada existente
AGENCIA_DIR = Path(os.environ.get("AGENCIA_DIR", r"C:\Proyectos\Agencia-del-Barrio"))
AGENCIA_PYTHON = os.environ.get("AGENCIA_PYTHON", "py")
AGENCIA_MODULO = "tools.audiovisual.encargo_externo"
AGENCIA_TIMEOUT_SEG = 3 * 60 * 60
DRIVE_TOKEN = Path(__file__).resolve().parent / "drive_token.json"   # en .gitignore (*token*.json)
DRIVE_SCOPES = ["https://www.googleapis.com/auth/drive.readonly"]
# Por programa: bucket del audio de la instrucción y cliente en la Agencia (no se mezclan).
POR_PROGRAMA = {
    "rayando": {"bucket_audio": "encargos", "cliente": "rayando-el-cda"},
    "spa": {"bucket_audio": "encargos-spa", "cliente": "siempre-pasa-algo"},
}
_PROG = POR_PROGRAMA.get(config.PROGRAMA, POR_PROGRAMA["rayando"])
BUCKET_AUDIO = _PROG["bucket_audio"]
CLIENTE_AGENCIA = _PROG["cliente"]
STORAGE_MAX_BYTES = 45 * 1024 * 1024      # sobre esto se sube una copia liviana (720 px) para la app; el original va a YouTube
EXTENSIONES_VIDEO = {".mp4", ".mov", ".m4v", ".mkv", ".avi", ".3gp", ".webm", ".mts"}
MAX_ARCHIVOS = 60
ESTADOS_A_TOMAR = ("nuevo", "cambios")
ESTADOS_EN_CURSO = ("descargando", "editando")
COLGADO_DESPUES_DE = timedelta(hours=4)  # un encargo «en curso» más viejo que esto se retoma

# Lo que este script le pasa a la Agencia (pedido.json) y lo que espera de vuelta
# (resultado.json en salida_dir). Cualquier cambio aquí se cambia también allá.
CONTRATO_AGENCIA = {
    "pedido": {
        "id": "uuid del encargo",
        "version": "1, 2, ... (sube con cada «pedir cambios»)",
        "cliente": "rayando-el-cda | siempre-pasa-algo",
        "instruccion": "texto (escrito o transcrito del audio)",
        "cambios_pedidos": "texto o null: lo que pidió el revisor sobre la versión anterior",
        "formato": "vertical | horizontal",
        "duracion_objetivo_seg": "30 a 180 (vertical; lo horizontal o más largo va por corte_horizontal.py)",
        "material_dir": "carpeta con los videos de Drive (los grabados de lado ya enderezados, ver enderezar.py)",
        "salida_dir": "carpeta donde la Agencia deja video y resultado.json",
        "musica_evitar": "ids de pistas de los encargos recientes: la Agencia elige otra",
        "transcripciones": "ruta de un .txt con lo que se dice en cada video, con segundos (o null)",
    },
    "resultado": {
        "ok": "true | false",
        "video": "ruta del mp4 final (si ok)",
        "portada": "ruta de una imagen (opcional)",
        "duracion_seg": "número",
        "resumen": "una línea para la app: qué se armó y cómo salió el control",
        "informe": "objeto libre (mediciones, observaciones del editor)",
        "error": "texto legible para el equipo (si no ok)",
    },
}


def _ahora() -> datetime:
    return datetime.now(timezone.utc)


def _log(texto: str) -> None:
    print(f"[encargos {_ahora().astimezone().strftime('%H:%M:%S')}] {texto}", flush=True)


# ---------- Supabase ----------

def _supabase():
    import publicar
    return publicar.get_supabase_client()


def elegir_encargo(filas: list[dict], ahora: datetime) -> dict | None:
    """El más antiguo por tomar; si no hay, uno «en curso» que quedó colgado."""
    por_tomar = [f for f in filas if f["estado"] in ESTADOS_A_TOMAR]
    if por_tomar:
        return min(por_tomar, key=lambda f: f["creado_en"])
    colgados = [
        f for f in filas
        if f["estado"] in ESTADOS_EN_CURSO
        and f.get("tomado_en")
        and ahora - datetime.fromisoformat(f["tomado_en"].replace("Z", "+00:00")) > COLGADO_DESPUES_DE
    ]
    return min(colgados, key=lambda f: f["creado_en"]) if colgados else None


def tomar_encargo(sb, dry_run: bool = False) -> dict | None:
    """Reclama un encargo de forma atómica (solo si sigue en el estado leído)."""
    filas = (
        sb.table("encargos")
        .select("*")
        .in_("estado", list(ESTADOS_A_TOMAR + ESTADOS_EN_CURSO))
        .order("creado_en")
        .limit(20)
        .execute()
        .data
        or []
    )
    elegido = elegir_encargo(filas, _ahora())
    if not elegido or dry_run:
        return elegido
    reclamado = (
        sb.table("encargos")
        .update({
            "estado": "descargando",
            "tomado_en": _ahora().isoformat(),
            "version": (elegido.get("version") or 0) + 1,
            "detalle_estado": "Bajando los videos de Drive",
        })
        .eq("id", elegido["id"])
        .eq("estado", elegido["estado"])
        .execute()
        .data
    )
    return reclamado[0] if reclamado else None


def _actualizar(sb, encargo_id: str, cambios: dict) -> None:
    sb.table("encargos").update(cambios).eq("id", encargo_id).execute()


# ---------- Drive ----------

def id_carpeta_drive(url: str) -> str:
    m = re.search(r"/folders/([\w-]+)", url) or re.search(r"[?&]id=([\w-]+)", url)
    if not m:
        raise ValueError("El link no es una carpeta de Drive.")
    return m.group(1)


def es_video(nombre: str) -> bool:
    return Path(nombre).suffix.lower() in EXTENSIONES_VIDEO


def _drive_service():
    from google.auth.transport.requests import Request
    from google.oauth2.credentials import Credentials
    from googleapiclient.discovery import build

    if not DRIVE_TOKEN.exists():
        return None
    creds = Credentials.from_authorized_user_file(str(DRIVE_TOKEN), DRIVE_SCOPES)
    if not creds.valid and creds.expired and creds.refresh_token:
        creds.refresh(Request())
        DRIVE_TOKEN.write_text(creds.to_json(), encoding="utf-8")
    return build("drive", "v3", credentials=creds, cache_discovery=False)


def autorizar_drive() -> None:
    """Una sola vez: abre el navegador para dar permiso de lectura de Drive con la
    cuenta que tiene acceso a las carpetas del equipo (la de Rayando)."""
    from google_auth_oauthlib.flow import InstalledAppFlow

    import publicar
    client_config = {
        "installed": {
            "client_id": publicar._env("YOUTUBE_CLIENT_ID"),
            "client_secret": publicar._env("YOUTUBE_CLIENT_SECRET"),
            "auth_uri": "https://accounts.google.com/o/oauth2/auth",
            "token_uri": "https://oauth2.googleapis.com/token",
            "redirect_uris": ["http://localhost"],
        }
    }
    flow = InstalledAppFlow.from_client_config(client_config, DRIVE_SCOPES)
    creds = flow.run_local_server(port=0, prompt="consent")
    DRIVE_TOKEN.write_text(creds.to_json(), encoding="utf-8")
    print(f"Listo: permiso de Drive guardado en {DRIVE_TOKEN.name}.")


def _listar_drive(servicio, carpeta_id: str) -> list[dict]:
    archivos, token = [], None
    while True:
        r = servicio.files().list(
            q=f"'{carpeta_id}' in parents and trashed = false",
            fields="nextPageToken, files(id, name, mimeType, size)",
            pageSize=200,
            pageToken=token,
            supportsAllDrives=True,
            includeItemsFromAllDrives=True,
        ).execute()
        archivos += r.get("files", [])
        token = r.get("nextPageToken")
        if not token:
            return archivos


def descargar_drive(url: str, destino: Path) -> list[Path]:
    """Baja los videos de la carpeta (sin subcarpetas). Lo ya bajado no se repite."""
    destino.mkdir(parents=True, exist_ok=True)
    carpeta_id = id_carpeta_drive(url)
    servicio = _drive_service()
    if servicio is None:
        # Sin permiso de Drive: solo sirve si la carpeta es «cualquiera con el enlace».
        import gdown
        gdown.download_folder(id=carpeta_id, output=str(destino), quiet=True, use_cookies=False)
    else:
        from googleapiclient.http import MediaIoBaseDownload
        videos = [a for a in _listar_drive(servicio, carpeta_id)
                  if a["mimeType"].startswith("video/") or es_video(a["name"])]
        if len(videos) > MAX_ARCHIVOS:
            raise RuntimeError(f"La carpeta tiene {len(videos)} videos; el máximo es {MAX_ARCHIVOS}.")
        for i, a in enumerate(videos, 1):
            final = destino / a["name"]
            if final.exists() and final.stat().st_size == int(a.get("size") or -1):
                continue
            parcial = final.with_suffix(final.suffix + ".parcial")
            with open(parcial, "wb") as fh:
                req = servicio.files().get_media(fileId=a["id"], supportsAllDrives=True)
                bajada = MediaIoBaseDownload(fh, req, chunksize=32 * 1024 * 1024)
                listo = False
                while not listo:
                    _, listo = bajada.next_chunk()
            parcial.replace(final)
            _log(f"  {i}/{len(videos)} {a['name']}")
    videos = sorted(p for p in destino.iterdir() if p.is_file() and es_video(p.name))
    if not videos:
        raise RuntimeError(
            "No se encontraron videos en la carpeta. Revisa que esté compartida con la cuenta de Rayando."
        )
    return videos


# ---------- Instrucción en audio ----------

def transcribir_audio(sb, path_storage: str, carpeta: Path) -> str:
    destino = carpeta / ("instruccion" + Path(path_storage).suffix)
    if not destino.exists():
        destino.write_bytes(sb.storage.from_(BUCKET_AUDIO).download(path_storage))
    import transcribir  # carga Whisper (GPU con respaldo en CPU), igual que el programa
    first, iterator, _ = transcribir.load_model_and_start(destino, config.WHISPER_MODEL_SIZE)
    partes = [s.text.strip() for s in ([first] if first else []) + list(iterator)]
    return " ".join(p for p in partes if p).strip()


# ---------- Agencia ----------

MUSICAS_RECIENTES = 30  # encargos hacia atrás cuya música no se repite


def musicas_recientes(sb, excluir_id: str | None = None) -> list[str]:
    """Las pistas de los encargos recientes del programa (y la de la versión anterior del mismo), para no repetir."""
    try:
        filas = (sb.table("encargos").select("id,informe").not_.is_("informe", "null")
                 .order("creado_en", desc=True).limit(MUSICAS_RECIENTES).execute().data or [])
    except Exception as e:  # noqa: BLE001  sin historial se elige igual
        _log(f"  no pude leer las músicas recientes: {e}")
        return []
    vistas = []
    for f in filas:
        m = (f.get("informe") or {}).get("musica")
        if m and m not in vistas:
            vistas.append(m)
    return vistas


def escribir_transcripciones(videos: list[Path], carpeta: Path, destino: Path) -> Path | None:
    """Whisper de cada video (guardado en `transcripciones/`) en un solo .txt con segundos, para que la Agencia
    elija las frases de las entrevistas. Nunca frena el encargo."""
    try:
        import corte_horizontal
        cache = carpeta / "transcripciones"
        cache.mkdir(exist_ok=True)
        partes = []
        for v in videos:
            segs = corte_horizontal.transcribir(v, cache / f"{v.stem}.json")
            partes.append(f"## {v.name}\n" + corte_horizontal._texto_transcripcion(segs))
        destino.write_text("\n\n".join(partes) + "\n", encoding="utf-8")
        return destino
    except Exception as e:  # noqa: BLE001
        _log(f"  no pude transcribir el material: {e}")
        return None


def armar_pedido(encargo: dict, instruccion: str, material_dir: Path, salida_dir: Path,
                 musica_evitar: list[str] | None = None, transcripciones: Path | None = None) -> dict:
    return {
        "id": encargo["id"],
        "version": encargo["version"],
        "cliente": CLIENTE_AGENCIA,
        "instruccion": instruccion,
        "cambios_pedidos": encargo.get("comentario_revision") if encargo["version"] > 1 else None,
        "formato": encargo["formato"],
        "duracion_objetivo_seg": encargo["duracion_objetivo_seg"],
        "material_dir": str(material_dir),
        "salida_dir": str(salida_dir),
        "musica_evitar": musica_evitar or [],
        "transcripciones": str(transcripciones) if transcripciones else None,
    }


def leer_resultado(salida_dir: Path) -> dict:
    ruta = salida_dir / "resultado.json"
    if not ruta.exists():
        return {"ok": False, "error": "La Agencia terminó sin dejar resultado.json."}
    try:
        r = json.loads(ruta.read_text(encoding="utf-8"))
    except json.JSONDecodeError as e:
        return {"ok": False, "error": f"resultado.json ilegible: {e}"}
    if r.get("ok") and not (r.get("video") and Path(r["video"]).exists()):
        return {"ok": False, "error": "La Agencia dijo ok, pero el video no está."}
    return r


def llamar_agencia(pedido_path: Path, log_path: Path) -> None:
    if not (AGENCIA_DIR / "tools" / "audiovisual").is_dir():
        raise RuntimeError(f"No encuentro la Agencia en {AGENCIA_DIR}.")
    with open(log_path, "w", encoding="utf-8") as log:
        subprocess.run(
            [AGENCIA_PYTHON, "-m", AGENCIA_MODULO, str(pedido_path)],
            cwd=str(AGENCIA_DIR),
            stdout=log,
            stderr=subprocess.STDOUT,
            timeout=AGENCIA_TIMEOUT_SEG,
            env={**os.environ, "PYTHONIOENCODING": "utf-8"},
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            check=False,
        )


# ---------- Resultado a la app ----------

def titulo_youtube(instruccion: str, version: int) -> str:
    base = re.sub(r"\s+", " ", instruccion or "Encargo").strip()
    if len(base) > 70:
        base = base[:69].rstrip() + "…"
    return f"Encargo: {base}" + (f" (v{version})" if version > 1 else "")


def kbps_para_app(duracion_seg: float) -> int:
    """Bitrate de video para que la copia de la app quede bajo ~85 MB (el bucket acepta 100)."""
    return max(500, min(2500, int(85 * 8192 / max(duracion_seg, 1)) - 128))


def copia_liviana(video: Path) -> Path:
    if video.stat().st_size <= STORAGE_MAX_BYTES:
        return video
    import ffmpeg_utils
    liviano = video.with_name(video.stem + "_app.mp4")
    kbps = kbps_para_app(ffmpeg_utils.ffprobe_duration(video))
    # El lado largo a 1280 (horizontal) o el corto a 720 (vertical): -2 mantiene la proporción.
    escala = "scale='if(gt(iw,ih),1280,720)':-2"
    subprocess.run(
        ["ffmpeg", "-y", "-loglevel", "error", "-i", str(video), "-vf", escala, "-c:v", "libx264",
         "-b:v", f"{kbps}k", "-maxrate", f"{kbps}k", "-bufsize", f"{2 * kbps}k",
         "-preset", "veryfast", "-c:a", "aac", "-b:a", "128k", "-movflags", "+faststart", str(liviano)],
        check=True,
    )
    return liviano


def subir_resultado(encargo: dict, resultado: dict) -> dict:
    import publicar
    video = Path(resultado["video"])
    instruccion = encargo.get("instruccion") or encargo.get("instruccion_audio_texto") or ""
    yt_id = publicar.reintentar_transitorio(
        lambda: publicar.subir_youtube(video, titulo_youtube(instruccion, encargo["version"]))
    )
    prefijo = f"encargos/{encargo['id']}-v{encargo['version']}"
    video_url = publicar.subir_video_storage(copia_liviana(video), f"{prefijo}.mp4")
    portada_url = None
    if resultado.get("portada") and Path(resultado["portada"]).exists():
        portada = Path(resultado["portada"])
        portada_url = publicar.subir_portada_storage(portada, f"{prefijo}{portada.suffix}")
    informe = dict(resultado.get("informe") or {})
    if resultado.get("resumen"):
        informe["resumen"] = resultado["resumen"]
    if encargo.get("youtube_video_id"):
        informe["youtube_version_anterior"] = encargo["youtube_video_id"]
    return {
        "estado": "pendiente",
        "detalle_estado": None,
        "video_url": video_url,
        "youtube_video_id": yt_id,
        "portada_url": portada_url,
        "duracion_seg": resultado.get("duracion_seg"),
        "informe": informe,
        "terminado_en": _ahora().isoformat(),
        "revisado_por": None,
        "revisado_en": None,
    }


# ---------- Orquestación ----------

# El motor de reels de la Agencia arma vertical (1080x1920) hasta 3 minutos. Lo horizontal o más largo
# (hasta 10 min) lo arma corte_horizontal.py, aquí mismo.
MAX_SEG_AGENCIA = 180


def va_por_corte_horizontal(encargo: dict) -> bool:
    return encargo.get("formato") == "horizontal" or int(encargo.get("duracion_objetivo_seg") or 0) > MAX_SEG_AGENCIA


def procesar(encargo: dict, sb) -> None:
    eid, version = encargo["id"], encargo["version"]
    carpeta = ENCARGOS_DIR / eid[:8]
    material_dir = carpeta / "material"
    salida_dir = carpeta / f"v{version}"
    if salida_dir.exists():
        # Se aparta en vez de borrarla: en Windows, borrar y volver a crear la misma carpeta al tiro
        # puede dar «Acceso denegado» (le pasó al reintento del 29/12).
        salida_dir.rename(carpeta / f"v{version}-anterior-{_ahora().strftime('%Y%m%d%H%M%S')}")
    salida_dir.mkdir(parents=True)

    _log(f"Encargo {eid[:8]} v{version} de {encargo['pedido_por']}: bajando Drive")
    videos = descargar_drive(encargo["drive_url"], material_dir)

    instruccion = (encargo.get("instruccion") or "").strip()
    if encargo.get("instruccion_audio_path"):
        if not encargo.get("instruccion_audio_texto"):
            texto = transcribir_audio(sb, encargo["instruccion_audio_path"], carpeta)
            _actualizar(sb, eid, {"instruccion_audio_texto": texto})
            encargo["instruccion_audio_texto"] = texto
        instruccion = (instruccion + "\n" + encargo["instruccion_audio_texto"]).strip()

    _actualizar(sb, eid, {"estado": "editando", "detalle_estado": f"Editando {len(videos)} videos"})
    horizontal = va_por_corte_horizontal(encargo)
    musica_evitar, transcripciones = [], None
    if not horizontal:  # el motor de la Agencia confía en la marca de giro: se le mandan los videos derechos
        import enderezar
        material_dir, giros = enderezar.material_derecho(videos, carpeta)
        if giros:
            _log(f"  enderezados: {giros}")
        musica_evitar = musicas_recientes(sb)
        _actualizar(sb, eid, {"detalle_estado": "Transcribiendo lo que se dice en los videos"})
        transcripciones = escribir_transcripciones(videos, carpeta, salida_dir / "transcripciones.txt")
        _actualizar(sb, eid, {"detalle_estado": f"Editando {len(videos)} videos"})
    pedido = armar_pedido(encargo, instruccion, material_dir, salida_dir, musica_evitar, transcripciones)
    pedido_path = salida_dir / "pedido.json"
    pedido_path.write_text(json.dumps(pedido, ensure_ascii=False, indent=1), encoding="utf-8")
    if horizontal:
        _log(f"  corte horizontal en La Herramienta ({len(videos)} videos)")
        import corte_horizontal
        corte_horizontal.armar(pedido)
    else:
        _log(f"  llamando a la Agencia ({len(videos)} videos); log en {salida_dir / 'agencia.log'}")
        llamar_agencia(pedido_path, salida_dir / "agencia.log")

    resultado = leer_resultado(salida_dir)
    if not resultado.get("ok"):
        raise RuntimeError(resultado.get("error") or "La Agencia no pudo armar el video.")
    _log("  subiendo a YouTube (no listado) y a la app")
    _actualizar(sb, eid, subir_resultado(encargo, resultado))
    _log(f"Encargo {eid[:8]} v{version} listo para revisar.")


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--autorizar-drive", action="store_true")
    args = ap.parse_args()

    if config.PROGRAMA not in POR_PROGRAMA:
        _log(f"Encargos no existe para PROGRAMA={config.PROGRAMA}.")
        return 0
    if args.autorizar_drive:
        autorizar_drive()
        return 0

    sb = _supabase()
    encargo = tomar_encargo(sb, dry_run=args.dry_run)
    if not encargo:
        _log("No hay encargos por hacer.")
        return 0
    if args.dry_run:
        _log(f"[dry-run] tomaría {encargo['id'][:8]} ({encargo['estado']}) de {encargo['pedido_por']}: "
             f"{(encargo.get('instruccion') or 'instrucción en audio')[:80]}")
        _log(f"[dry-run] Drive: {'API con permiso' if DRIVE_TOKEN.exists() else 'sin permiso (solo carpetas públicas)'}; "
             f"Agencia en {AGENCIA_DIR}: {'OK' if (AGENCIA_DIR / 'tools' / 'audiovisual').is_dir() else 'NO ESTÁ'}")
        return 0
    try:
        procesar(encargo, sb)
    except Exception as e:  # el encargo queda en «error» con el motivo; los shorts no se frenan
        traceback.print_exc()
        _actualizar(sb, encargo["id"], {"estado": "error", "detalle_estado": str(e)[:500],
                                        "terminado_en": _ahora().isoformat()})
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
