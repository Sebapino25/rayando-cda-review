"""Cliente único de IA del pipeline: primero la suscripción de Claude (Claude
Code sin ventana, `claude -p`) y, si falla, la API de Anthropic (saldo de la
consola). Lo usan detectar_momentos.py (selección de momentos y cuñas en vivo),
copys_ia.py (títulos, titulares y copys) e interpretar_correccion.py
(pedidos de corrección del equipo).

Los prompts, el esquema JSON de salida y el modelo los pone quien llama: este
módulo solo decide por dónde va la llamada y devuelve el JSON ya parseado.

Ajustes (en pipeline/.env o en el entorno):
- IA_PROVEEDOR: orden de proveedores separado por comas. Por defecto
  "suscripcion,api". "api,suscripcion" invierte el orden; "suscripcion" o
  "api" fuerzan uno solo (sin respaldo).
- IA_SUSCRIPCION_TIMEOUT: segundos máximos por llamada a `claude -p`
  (si no está, cada llamada usa el suyo).
- IA_SUSCRIPCION_EFFORT: esfuerzo de razonamiento de `claude -p`
  (por defecto "high", el mismo que usa la API con thinking adaptativo).
- CLAUDE_CLI: ruta a claude.exe si no se encuentra solo.

Cuidados de la llamada por suscripción (verificados con Claude Code 2.1.353):
- Se sacan ANTHROPIC_API_KEY y ANTHROPIC_AUTH_TOKEN del entorno del
  subproceso: si quedan, Claude Code cobra a la API en vez de a la suscripción.
  Por lo mismo NO se usa --bare (en ese modo solo acepta ANTHROPIC_API_KEY).
- El mensaje va por stdin en UTF-8 y el system prompt por archivo, no por
  argumento (límite de largo de la línea de comandos en Windows).
- Sin herramientas (--tools ""), sin settings de usuario ni de proyecto
  (--setting-sources "": sin hooks ni plugins), sin MCP, sin comandos, sin
  guardar la sesión, y con la carpeta de trabajo en un temporal neutro para
  que no cargue ningún CLAUDE.md ni memorias.
- Salida --output-format json con --json-schema: se revisa el código de
  salida, is_error/subtype y que la respuesta traiga las claves del esquema.
- Sin ventana de consola (CREATE_NO_WINDOW) y con timeout.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from typing import Callable

PROVEEDORES = ("suscripcion", "api")
NOMBRES = {"suscripcion": "suscripción de Claude (claude -p)", "api": "API de Anthropic"}
_VARIABLES_QUE_COBRAN_A_LA_API = ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN")

# Última llamada exitosa (para medir tiempos y dejar evidencia en el log).
ULTIMA_LLAMADA: dict = {}


class IAError(Exception):
    """Fallaron todos los proveedores configurados (o el único forzado)."""


def _log(texto: str) -> None:
    print(texto, flush=True)


def orden_proveedores() -> list[str]:
    crudo = os.environ.get("IA_PROVEEDOR", "").strip().lower()
    if not crudo:
        return list(PROVEEDORES)
    orden = []
    for p in crudo.replace(";", ",").split(","):
        p = p.strip().replace("ó", "o")
        if p in ("suscripción", "subscription"):
            p = "suscripcion"
        if p in PROVEEDORES and p not in orden:
            orden.append(p)
    if not orden:
        _log(f"[IA] AVISO: IA_PROVEEDOR={crudo!r} no se entiende; uso suscripcion,api.")
        return list(PROVEEDORES)
    return orden


# ---------------------------------------------------------------- suscripción

def ejecutable_claude() -> str:
    """Ruta a Claude Code. Prioriza claude.exe (un .cmd pasa por cmd.exe y
    complica las comillas del esquema JSON)."""
    candidatos: list[str | None] = [os.environ.get("CLAUDE_CLI")]
    candidatos += [shutil.which("claude.exe"), shutil.which("claude")]
    home = Path.home()
    candidatos += [
        str(home / ".local" / "bin" / "claude.exe"),
        str(home / ".local" / "bin" / "claude"),
        str(Path(os.environ.get("APPDATA", home)) / "npm" / "claude.cmd"),
    ]
    for c in candidatos:
        if c and Path(c).is_file():
            return c
    raise IAError("no encontré Claude Code (claude.exe); define CLAUDE_CLI en el .env")


def _carpeta_neutra() -> str:
    carpeta = Path(tempfile.gettempdir()) / "la-herramienta-claude-neutro"
    carpeta.mkdir(exist_ok=True)
    return str(carpeta)


def entorno_suscripcion() -> dict:
    return {k: v for k, v in os.environ.items() if k not in _VARIABLES_QUE_COBRAN_A_LA_API}


def comando_suscripcion(exe: str, modelo: str, system_path: str, schema: dict) -> list[str]:
    return [
        exe, "-p",
        "--output-format", "json",
        "--model", modelo,
        "--effort", os.environ.get("IA_SUSCRIPCION_EFFORT", "high"),
        "--tools", "",
        "--setting-sources", "",
        "--strict-mcp-config",
        "--disable-slash-commands",
        "--no-session-persistence",
        "--system-prompt-file", system_path,
        "--json-schema", json.dumps(schema, ensure_ascii=False, separators=(",", ":")),
    ]


def _validar_claves(data, schema: dict) -> dict:
    """La API garantiza el esquema con output_config; claude -p lo valida con
    --json-schema, pero igual se revisa aquí antes de usar la respuesta."""
    if not isinstance(data, dict):
        raise IAError("la respuesta no es un objeto JSON")
    faltan = [k for k in schema.get("required", []) if k not in data]
    if faltan:
        raise IAError(f"la respuesta no tiene el formato esperado (faltan {faltan})")
    return data


def _por_suscripcion(system: str, mensaje: str, schema: dict, modelo: str, timeout: float) -> dict:
    exe = ejecutable_claude()
    timeout = float(os.environ.get("IA_SUSCRIPCION_TIMEOUT") or timeout)
    fd, system_path = tempfile.mkstemp(prefix="lh-system-", suffix=".txt")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(system)
        flags = getattr(subprocess, "CREATE_NO_WINDOW", 0) if sys.platform == "win32" else 0
        try:
            proc = subprocess.run(
                comando_suscripcion(exe, modelo, system_path, schema),
                input=mensaje.encode("utf-8"),
                capture_output=True,
                cwd=_carpeta_neutra(),
                env=entorno_suscripcion(),
                timeout=timeout,
                creationflags=flags,
            )
        except subprocess.TimeoutExpired:
            raise IAError(f"timeout: claude -p no respondió en {timeout:.0f} s")
        except OSError as e:
            raise IAError(f"no se pudo ejecutar claude -p: {e}")
    finally:
        try:
            os.remove(system_path)
        except OSError:
            pass

    salida = proc.stdout.decode("utf-8", errors="replace").strip()
    error = proc.stderr.decode("utf-8", errors="replace").strip()
    try:
        d = json.loads(salida)
    except json.JSONDecodeError:
        detalle = (error or salida or "sin salida")[-400:]
        raise IAError(f"claude -p terminó con código {proc.returncode} sin JSON: {detalle}")
    if not isinstance(d, dict):
        raise IAError("claude -p devolvió un JSON inesperado")

    if d.get("is_error") or d.get("subtype") != "success" or proc.returncode != 0:
        causa = d.get("result") or d.get("subtype") or error[-300:] or "error sin detalle"
        estado = d.get("api_error_status")
        raise IAError(
            f"claude -p falló (código {proc.returncode}"
            f"{', HTTP ' + str(estado) if estado else ''}): {str(causa)[:400]}"
        )
    if d.get("stop_reason") == "refusal":
        raise IAError("la suscripción rechazó la solicitud (stop_reason=refusal)")

    data = d.get("structured_output")
    if data is None:
        try:
            data = json.loads(d.get("result") or "")
        except (json.JSONDecodeError, TypeError):
            raise IAError("la respuesta de claude -p no trae el JSON pedido")
    ULTIMA_LLAMADA["uso"] = d.get("usage") or {}
    return _validar_claves(data, schema)


# ------------------------------------------------------------------------ API

def _por_api(system: str, mensaje: str, schema: dict, modelo: str, max_tokens: int,
             cliente_api: Callable) -> dict:
    """La llamada de siempre a la API (streaming, thinking adaptativo y salida
    con esquema), igual que antes de este módulo."""
    try:
        client = cliente_api()
    except Exception as e:  # falta ANTHROPIC_API_KEY, etc.
        raise IAError(str(e)) from e
    try:
        with client.messages.stream(
            model=modelo,
            max_tokens=max_tokens,
            thinking={"type": "adaptive"},
            system=system,
            output_config={"format": {"type": "json_schema", "schema": schema}},
            messages=[{"role": "user", "content": mensaje}],
        ) as stream:
            response = stream.get_final_message()
    except Exception as e:
        raise IAError(f"Llamada a la API de Anthropic falló: {e}") from e

    if response.stop_reason == "refusal":
        raise IAError("La API de Anthropic rechazó la solicitud (stop_reason=refusal)")
    if response.stop_reason == "max_tokens":
        raise IAError(
            "La respuesta de la API se cortó por el límite de tokens "
            "(stop_reason=max_tokens): el JSON quedó incompleto."
        )
    try:
        texto = next(b.text for b in response.content if b.type == "text")
        data = json.loads(texto)
    except (StopIteration, json.JSONDecodeError, TypeError) as e:
        raise IAError(f"Respuesta de la API no tiene el formato esperado: {e}") from e
    if not isinstance(data, dict):
        raise IAError("la respuesta de la API no es un objeto JSON")
    return data


# -------------------------------------------------------------------- entrada

def pedir_json(
    *,
    system: str,
    mensaje: str,
    schema: dict,
    modelo: str,
    max_tokens: int,
    cliente_api: Callable,
    etiqueta: str,
    timeout_suscripcion: float = 900,
) -> dict:
    """Pide al modelo una respuesta JSON que cumpla `schema`. Prueba los
    proveedores en el orden de IA_PROVEEDOR; deja en el log quién respondió y
    cuánto demoró, o por qué falló cada uno. Lanza IAError si fallan todos."""
    orden = orden_proveedores()
    causas = []
    for i, proveedor in enumerate(orden):
        t0 = time.monotonic()
        try:
            if proveedor == "suscripcion":
                data = _por_suscripcion(system, mensaje, schema, modelo, timeout_suscripcion)
            else:
                data = _por_api(system, mensaje, schema, modelo, max_tokens, cliente_api)
        except IAError as e:
            segundos = time.monotonic() - t0
            causas.append(f"{NOMBRES[proveedor]}: {e}")
            if i + 1 < len(orden):
                _log(
                    f"[IA] AVISO ({etiqueta}): falló la {NOMBRES[proveedor]} tras {segundos:.1f} s "
                    f"-> {e}. Paso a la {NOMBRES[orden[i + 1]]}."
                )
            continue
        segundos = time.monotonic() - t0
        ULTIMA_LLAMADA.update({"etiqueta": etiqueta, "proveedor": proveedor, "segundos": segundos, "modelo": modelo})
        _log(f"[IA] {etiqueta}: respondió la {NOMBRES[proveedor]} ({modelo}) en {segundos:.1f} s")
        return data

    linea = "!" * 72
    _log(
        f"\n{linea}\n[IA] ERROR ({etiqueta}): FALLARON TODOS LOS PROVEEDORES DE IA "
        f"({', '.join(orden)}).\n" + "\n".join(f"   - {c}" for c in causas) + f"\n{linea}\n"
    )
    raise IAError(" | ".join(causas))
