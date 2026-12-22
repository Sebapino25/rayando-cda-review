"""Prueba AISLADA de ia_cliente (nunca llama a claude -p ni a la API real):
simula el subproceso y el cliente de la API y verifica que

(a) la suscripción va primero y su respuesta JSON se devuelve tal cual,
(b) el subproceso se lanza SIN ANTHROPIC_API_KEY/ANTHROPIC_AUTH_TOKEN, con el
    mensaje por stdin en UTF-8, sin herramientas, sin settings, con esquema,
    sin ventana y en una carpeta neutra (fuera del repo),
(c) si la suscripción falla (cupo, timeout, JSON roto, formato) pasa a la API
    y lo avisa en el log con la causa,
(d) si fallan las dos lanza IAError con ambas causas y un aviso visible,
(e) IA_PROVEEDOR invierte el orden o fuerza uno solo,
(f) los tres módulos que llaman a la IA siguen devolviendo lo mismo.

Uso:
    python test_ia_cliente.py
"""
from __future__ import annotations

import io
import json
import os
import subprocess
from contextlib import contextmanager, redirect_stdout
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import ia_cliente

SCHEMA = {
    "type": "object",
    "properties": {"titulo": {"type": "string"}},
    "required": ["titulo"],
    "additionalProperties": False,
}
REPO = Path(__file__).resolve().parent.parent


def _proc(payload, returncode=0, stderr=b""):
    stdout = payload if isinstance(payload, bytes) else json.dumps(payload).encode("utf-8")
    return subprocess.CompletedProcess(args=[], returncode=returncode, stdout=stdout, stderr=stderr)


def _ok(data):
    return {"type": "result", "subtype": "success", "is_error": False, "result": json.dumps(data),
            "structured_output": data, "stop_reason": "end_turn", "usage": {"input_tokens": 10}}


def _cliente_api(data=None, stop_reason="end_turn", falla=None):
    llamadas = []

    @contextmanager
    def stream(**kwargs):
        llamadas.append(kwargs)
        if falla:
            raise RuntimeError(falla)
        bloque = SimpleNamespace(type="text", text=json.dumps(data))
        yield SimpleNamespace(get_final_message=lambda: SimpleNamespace(stop_reason=stop_reason, content=[bloque]))

    cliente = SimpleNamespace(messages=SimpleNamespace(stream=stream))
    return (lambda: cliente), llamadas


def _pedir(cliente_api, **extra):
    return ia_cliente.pedir_json(system="Sistema ñandú", mensaje="Título del clip: «la U» ñ",
                                 schema=SCHEMA, modelo="claude-opus-4-8", max_tokens=100,
                                 cliente_api=cliente_api, etiqueta="prueba", **extra)


def _con_entorno(**vars_):
    base = {k: v for k, v in os.environ.items() if k != "IA_PROVEEDOR"}
    base.update({"ANTHROPIC_API_KEY": "sk-falsa", "ANTHROPIC_AUTH_TOKEN": "tok-falso"})
    base.update(vars_)
    return patch.dict(os.environ, base, clear=True)


def _patch_exe():
    return patch.object(ia_cliente, "ejecutable_claude", lambda: r"C:\falso\claude.exe")


def test_suscripcion_primero_y_cuidados() -> None:
    capturado = {}

    def run(cmd, **kw):
        capturado["cmd"], capturado["kw"] = cmd, kw
        capturado["system"] = Path(cmd[cmd.index("--system-prompt-file") + 1]).read_text(encoding="utf-8")
        return _proc(_ok({"titulo": "La U en la mira"}))

    api, llamadas_api = _cliente_api({"titulo": "no debería"})
    with _con_entorno(), _patch_exe(), patch.object(ia_cliente.subprocess, "run", run):
        with redirect_stdout(io.StringIO()) as log:
            data = _pedir(api)
    assert data == {"titulo": "La U en la mira"}, data
    assert not llamadas_api, "no debió tocar la API"
    cmd, kw = capturado["cmd"], capturado["kw"]
    env = kw["env"]
    assert "ANTHROPIC_API_KEY" not in env and "ANTHROPIC_AUTH_TOKEN" not in env
    assert kw["input"] == "Título del clip: «la U» ñ".encode("utf-8")
    assert "Título" not in " ".join(cmd), "el mensaje no debe ir por argumento"
    assert capturado["system"] == "Sistema ñandú"
    assert cmd[cmd.index("--tools") + 1] == "" and cmd[cmd.index("--setting-sources") + 1] == ""
    assert cmd[cmd.index("--output-format") + 1] == "json"
    assert cmd[cmd.index("--model") + 1] == "claude-opus-4-8"
    assert json.loads(cmd[cmd.index("--json-schema") + 1]) == SCHEMA
    assert "--bare" not in cmd, "--bare obliga a usar la API key"
    for flag in ("-p", "--strict-mcp-config", "--disable-slash-commands", "--no-session-persistence"):
        assert flag in cmd, flag
    assert kw["timeout"] > 0
    assert REPO not in Path(kw["cwd"]).resolve().parents and Path(kw["cwd"]).resolve() != REPO
    if os.name == "nt":
        assert kw["creationflags"] & subprocess.CREATE_NO_WINDOW
    assert "respondió la suscripción" in log.getvalue()
    assert ia_cliente.ULTIMA_LLAMADA["proveedor"] == "suscripcion"


def _falla_y_pasa_a_api(proc_o_excepcion, texto_causa) -> None:
    def run(cmd, **kw):
        if isinstance(proc_o_excepcion, Exception):
            raise proc_o_excepcion
        return proc_o_excepcion

    api, llamadas_api = _cliente_api({"titulo": "Desde la API"})
    with _con_entorno(), _patch_exe(), patch.object(ia_cliente.subprocess, "run", run):
        with redirect_stdout(io.StringIO()) as log:
            data = _pedir(api)
    assert data == {"titulo": "Desde la API"}, data
    assert len(llamadas_api) == 1
    assert llamadas_api[0]["model"] == "claude-opus-4-8" and llamadas_api[0]["system"] == "Sistema ñandú"
    salida = log.getvalue()
    assert "AVISO" in salida and "Paso a la API" in salida and texto_causa in salida, salida
    assert ia_cliente.ULTIMA_LLAMADA["proveedor"] == "api"


def test_respaldo_api() -> None:
    cupo = {"type": "result", "subtype": "success", "is_error": True,
            "result": "Claude AI usage limit reached", "api_error_status": 429}
    _falla_y_pasa_a_api(_proc(cupo, returncode=1), "usage limit")
    _falla_y_pasa_a_api(subprocess.TimeoutExpired(cmd="claude", timeout=5), "timeout")
    _falla_y_pasa_a_api(_proc(b"Not logged in", returncode=1), "Not logged in")
    _falla_y_pasa_a_api(_proc(_ok({"otro": 1})), "faltan ['titulo']")
    _falla_y_pasa_a_api(OSError("no existe"), "no se pudo ejecutar")


def test_fallan_las_dos() -> None:
    api, _ = _cliente_api(falla="credit balance is too low")
    with _con_entorno(), _patch_exe(), patch.object(ia_cliente.subprocess, "run",
                                                    lambda *a, **k: _proc({"is_error": True, "subtype": "error_during_execution", "result": "sesión cerrada"}, 1)):
        with redirect_stdout(io.StringIO()) as log:
            try:
                _pedir(api)
            except ia_cliente.IAError as e:
                mensaje = str(e)
            else:
                raise AssertionError("esperaba IAError")
    assert "sesión cerrada" in mensaje and "credit balance" in mensaje, mensaje
    assert "FALLARON TODOS LOS PROVEEDORES" in log.getvalue()


def test_orden_configurable() -> None:
    with _con_entorno(IA_PROVEEDOR="api,suscripcion"):
        assert ia_cliente.orden_proveedores() == ["api", "suscripcion"]
    with _con_entorno(IA_PROVEEDOR="suscripción"):
        assert ia_cliente.orden_proveedores() == ["suscripcion"]
    with _con_entorno():
        assert ia_cliente.orden_proveedores() == ["suscripcion", "api"]
    # Forzar API: no se lanza ningún subproceso.
    api, llamadas = _cliente_api({"titulo": "x"})
    def run(*a, **k):
        raise AssertionError("no debía llamar a claude -p")
    with _con_entorno(IA_PROVEEDOR="api"), patch.object(ia_cliente.subprocess, "run", run):
        with redirect_stdout(io.StringIO()):
            assert _pedir(api) == {"titulo": "x"} and len(llamadas) == 1
    # Forzar suscripción: si falla, no hay respaldo.
    api, llamadas = _cliente_api({"titulo": "x"})
    with _con_entorno(IA_PROVEEDOR="suscripcion"), _patch_exe(), patch.object(
            ia_cliente.subprocess, "run", lambda *a, **k: _proc(b"", 1)):
        with redirect_stdout(io.StringIO()):
            try:
                _pedir(api)
            except ia_cliente.IAError:
                pass
            else:
                raise AssertionError("esperaba IAError")
    assert not llamadas


def test_modulos_que_llaman() -> None:
    import copys_ia
    import detectar_momentos as dm
    import interpretar_correccion as ic

    copys = {"copy_instagram_cuerpo": "a", "youtube_titulo": "b", "youtube_descripcion": "c",
             "copy_tiktok_cuerpo": "d", "titulo_portada": "E"}
    vistos = []

    enviado = {}

    def run(cmd, **kw):
        vistos.append(cmd[cmd.index("--model") + 1])
        schema = json.loads(cmd[cmd.index("--json-schema") + 1])
        if "copy_instagram_cuerpo" in schema["properties"]:
            enviado["mensaje"] = kw["input"].decode("utf-8")
            enviado["system"] = Path(cmd[cmd.index("--system-prompt-file") + 1]).read_text(encoding="utf-8")
            enviado["cmd"] = " ".join(cmd)
            return _proc(_ok(copys))
        if "candidatos" in schema["properties"]:
            return _proc(_ok({"candidatos": [{"idx_inicio": 0, "idx_fin": 1}]}))
        return _proc(_ok({"confianza": False, "cambia_corte": False, "idx_inicio": 0, "idx_fin": 0,
                              "titulo_nuevo": "", "motivo": "no sé"}))

    sin_api = lambda: (_ for _ in ()).throw(RuntimeError("la prueba no usa la API"))
    with _con_entorno(), _patch_exe(), patch.object(ia_cliente.subprocess, "run", run), \
            patch.object(copys_ia, "_client", sin_api), patch.object(dm, "_client", sin_api), \
            patch.object(ic, "_client", sin_api):
        with redirect_stdout(io.StringIO()):
            g = copys_ia.generar_copys("candidato-02", "hola")
            crudos = dm._llamar_modelo("sys", "msg", dm._SCHEMA)
            r = ic.interpretar_correccion("cortar antes", [{"start": 0.0, "end": 1.0, "text": "Hola."}])
    assert g.youtube_titulo == "b" and g.titulo_portada == "E"
    # El nombre de carpeta no llega a la IA por ninguna vía (la IA lo tomaba
    # como la persona del clip: "el candidato", cap. 88).
    for via, texto in enviado.items():
        assert "candidato" not in texto.lower(), (via, texto[:200])
    assert "hola" in enviado["mensaje"]
    assert crudos == [{"idx_inicio": 0, "idx_fin": 1}]
    assert r.confianza is False
    assert set(vistos) == {"claude-opus-4-8"}, vistos

    # Si fallan las dos, cada módulo lanza su propio error de siempre.
    api_falla = lambda: (_ for _ in ()).throw(RuntimeError("credit balance is too low"))
    with _con_entorno(), _patch_exe(), patch.object(ia_cliente.subprocess, "run", lambda *a, **k: _proc(b"", 1)), \
            patch.object(copys_ia, "_client", api_falla):
        with redirect_stdout(io.StringIO()):
            try:
                copys_ia.generar_copys("candidato-02", "hola")
            except copys_ia.CopyIAError as e:
                assert "credit balance" in str(e)
            else:
                raise AssertionError("esperaba CopyIAError")


if __name__ == "__main__":
    test_suscripcion_primero_y_cuidados()
    test_respaldo_api()
    test_fallan_las_dos()
    test_orden_configurable()
    test_modulos_que_llaman()
    print("OK: ia_cliente usa la suscripción primero (sin API key en el subproceso), "
          "pasa a la API con aviso, falla visible si caen las dos y el orden se configura.")
