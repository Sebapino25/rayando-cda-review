"""Prueba AISLADA de encargos.py (nunca toca Supabase, Drive, YouTube ni la Agencia):

(a) elige el encargo más antiguo por tomar y retoma uno colgado,
(b) reclama de forma atómica (si otro lo tomó, no hace nada) y sube la versión,
(c) arma el pedido para la Agencia con los cambios pedidos solo desde la v2,
(d) lee resultado.json y no acepta un «ok» sin video,
(e) el flujo completo deja el encargo «pendiente» con el video, o «error» con el motivo,
(f) reconoce links de carpeta de Drive y videos por extensión.

Uso:
    python test_encargos.py
"""
from __future__ import annotations

import json
import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

import encargos

AHORA = datetime(2026, 12, 28, 12, 0, tzinfo=timezone.utc)


def fila(**kw):
    base = {"id": "a1b2c3d4-0000", "estado": "nuevo", "creado_en": "2026-12-28T10:00:00+00:00",
            "version": 0, "pedido_por": "René", "drive_url": "https://drive.google.com/drive/folders/abc",
            "instruccion": "Previa de la U", "formato": "vertical", "duracion_objetivo_seg": 60}
    base.update(kw)
    return base


class FakeQuery:
    def __init__(self, sb, op, datos=None):
        self.sb, self.op, self.datos, self.filtros = sb, op, datos, {}

    def select(self, *_):
        return self

    def in_(self, *_):
        return self

    def order(self, *_):
        return self

    def limit(self, *_):
        return self

    def eq(self, k, v):
        self.filtros[k] = v
        return self

    def execute(self):
        class R:
            pass
        r = R()
        if self.op == "select":
            r.data = list(self.sb.filas)
        else:
            self.sb.updates.append((self.filtros, self.datos))
            hits = [f for f in self.sb.filas if all(f.get(k) == v for k, v in self.filtros.items())]
            for f in hits:
                f.update(self.datos)
            r.data = [dict(f) for f in hits]
        return r


class FakeSB:
    def __init__(self, filas):
        self.filas, self.updates = filas, []

    def table(self, _):
        sb = self

        class T:
            def select(self, *_):
                return FakeQuery(sb, "select")

            def update(self, datos):
                return FakeQuery(sb, "update", datos)
        return T()


def test_elegir():
    viejo = fila(id="1", creado_en="2026-12-28T09:00:00+00:00")
    nuevo = fila(id="2", creado_en="2026-12-28T11:00:00+00:00", estado="cambios")
    assert encargos.elegir_encargo([nuevo, viejo], AHORA)["id"] == "1"
    en_curso = fila(id="3", estado="editando", tomado_en=(AHORA - timedelta(hours=1)).isoformat())
    assert encargos.elegir_encargo([en_curso], AHORA) is None
    colgado = fila(id="4", estado="editando", tomado_en=(AHORA - timedelta(hours=5)).isoformat())
    assert encargos.elegir_encargo([en_curso, colgado], AHORA)["id"] == "4"
    print("OK (a) elegir encargo")


def test_reclamar():
    sb = FakeSB([fila(version=1, estado="cambios")])
    with patch.object(encargos, "_ahora", return_value=AHORA):
        e = encargos.tomar_encargo(sb)
    assert e["estado"] == "descargando" and e["version"] == 2
    assert sb.updates[0][0] == {"id": "a1b2c3d4-0000", "estado": "cambios"}
    sb2 = FakeSB([fila()])
    sb2.filas[0]["estado"] = "nuevo"
    with patch.object(FakeQuery, "execute", side_effect=[type("R", (), {"data": [fila()]})(),
                                                          type("R", (), {"data": []})()]):
        assert encargos.tomar_encargo(sb2) is None  # otro PC lo tomó entre medio
    assert encargos.tomar_encargo(FakeSB([fila()]), dry_run=True)["estado"] == "nuevo"
    print("OK (b) reclamo atómico")


def test_pedido():
    m, s = Path("m"), Path("s")
    p1 = encargos.armar_pedido(fila(version=1, comentario_revision="viejo"), "Previa", m, s)
    assert p1["cambios_pedidos"] is None and p1["cliente"] == "rayando-el-cda"
    p2 = encargos.armar_pedido(fila(version=2, comentario_revision="sacar el bus"), "Previa", m, s)
    assert p2["cambios_pedidos"] == "sacar el bus"
    assert set(p2) == set(encargos.CONTRATO_AGENCIA["pedido"])
    assert p2["musica_evitar"] == [] and p2["transcripciones"] is None
    p3 = encargos.armar_pedido(fila(version=1), "Previa", m, s, ["atlasaudio_gym_606259"])
    assert p3["musica_evitar"] == ["atlasaudio_gym_606259"]

    class SBMusicas:
        def table(self, _):
            return self
        def __getattr__(self, _):
            return lambda *a, **k: self
        @property
        def not_(self):
            return self
        def execute(self):
            return type("R", (), {"data": [{"informe": {"musica": "gym"}}, {"informe": {"musica": "gym"}},
                                           {"informe": {}}, {"informe": {"musica": "warm"}}]})()
    assert encargos.musicas_recientes(SBMusicas()) == ["gym", "warm"]
    import enderezar
    assert enderezar.limpiar([{"archivo": "a.mp4", "grados": 270}, {"archivo": "x.mp4", "grados": 90},
                              {"archivo": "b.mp4", "grados": 45}], {"a.mp4", "b.mp4"}) == {"a.mp4": 270}
    print("OK (c) pedido a la Agencia (música sin repetir, giros)")


def test_resultado():
    with tempfile.TemporaryDirectory() as d:
        d = Path(d)
        assert not encargos.leer_resultado(d)["ok"]
        (d / "resultado.json").write_text(json.dumps({"ok": True, "video": str(d / "no.mp4")}), encoding="utf-8")
        assert "no está" in encargos.leer_resultado(d)["error"]
        (d / "v.mp4").write_bytes(b"x")
        (d / "resultado.json").write_text(json.dumps({"ok": True, "video": str(d / "v.mp4")}), encoding="utf-8")
        assert encargos.leer_resultado(d)["ok"]
    print("OK (d) leer resultado")


def test_flujo():
    with tempfile.TemporaryDirectory() as d:
        d = Path(d)
        sb = FakeSB([fila(estado="descargando", version=1)])
        encargo = dict(sb.filas[0])

        def fake_drive(url, destino):
            destino.mkdir(parents=True, exist_ok=True)
            (destino / "a.mp4").write_bytes(b"x")
            return [destino / "a.mp4"]

        def fake_agencia(pedido_path, log_path):
            pedido = json.loads(pedido_path.read_text(encoding="utf-8"))
            assert pedido["instruccion"] == "Previa de la U"
            out = Path(pedido["salida_dir"])
            (out / "final.mp4").write_bytes(b"x")
            (out / "resultado.json").write_text(json.dumps(
                {"ok": True, "video": str(out / "final.mp4"), "duracion_seg": 58.2, "resumen": "OK"}), encoding="utf-8")

        with patch.object(encargos, "ENCARGOS_DIR", d), \
             patch.object(encargos, "descargar_drive", fake_drive), \
             patch.object(encargos, "llamar_agencia", fake_agencia), \
             patch.object(encargos, "subir_resultado", lambda e, r: {"estado": "pendiente", "duracion_seg": r["duracion_seg"]}):
            encargos.procesar(encargo, sb)
        assert sb.filas[0]["estado"] == "pendiente" and sb.filas[0]["duracion_seg"] == 58.2

        sb = FakeSB([fila(estado="descargando", version=1)])

        def agencia_falla(pedido_path, log_path):
            out = json.loads(pedido_path.read_text(encoding="utf-8"))["salida_dir"]
            Path(out, "resultado.json").write_text(json.dumps({"ok": False, "error": "Material muy oscuro"}), encoding="utf-8")

        with patch.object(encargos, "ENCARGOS_DIR", d), \
             patch.object(encargos, "descargar_drive", fake_drive), \
             patch.object(encargos, "llamar_agencia", agencia_falla), \
             patch.object(encargos, "_supabase", lambda: sb), \
             patch.object(encargos, "tomar_encargo", lambda s, dry_run=False: dict(sb.filas[0])), \
             patch("sys.argv", ["encargos.py"]):
            assert encargos.main() == 1
        assert sb.filas[0]["estado"] == "error" and "oscuro" in sb.filas[0]["detalle_estado"]
    print("OK (e) flujo completo")


def test_drive_y_videos():
    assert encargos.id_carpeta_drive("https://drive.google.com/drive/u/1/folders/AbC_9-x?usp=sharing") == "AbC_9-x"
    assert encargos.id_carpeta_drive("https://drive.google.com/open?id=Zz1") == "Zz1"
    assert encargos.es_video("IMG_1.MOV") and not encargos.es_video("nota.txt")
    t = encargos.titulo_youtube("x" * 100, 2)
    assert t.startswith("Encargo: ") and t.endswith("(v2)") and len(t) < 100
    print("OK (f) Drive y videos")


def test_horizontal():
    import corte_horizontal as ch
    assert encargos.va_por_corte_horizontal({"formato": "horizontal", "duracion_objetivo_seg": 60})
    assert encargos.va_por_corte_horizontal({"formato": "vertical", "duracion_objetivo_seg": 600})
    assert not encargos.va_por_corte_horizontal({"formato": "vertical", "duracion_objetivo_seg": 180})
    assert encargos.kbps_para_app(600) * 600 / 8192 < 85 and encargos.kbps_para_app(30) == 2500
    tramos, avisos = ch.limpiar_tramos(
        [{"archivo": "a.mp4", "desde": -2, "hasta": 50}, {"archivo": "x.mp4", "desde": 0, "hasta": 9},
         {"archivo": "a.mp4", "desde": 60, "hasta": 61}, {"archivo": "a.mp4", "desde": 70, "hasta": 100}],
        {"a.mp4": 90.0}, 60)
    assert [(t["desde"], t["hasta"]) for t in tramos] == [(0.0, 50.0), (70.0, 80.0)], tramos
    assert any("x.mp4" in a for a in avisos) and any("acortó" in a for a in avisos)
    assert ch.paso_cuadros(30) == 2.0 and ch.paso_cuadros(690) == 5.8
    # apoyos encima (J/L-cuts), ambiente, giros y «sin logo» (31/12)
    tramos, _ = ch.limpiar_tramos(
        [{"archivo": "a.mp4", "desde": 0, "hasta": 10, "audio": "ambiente", "cubrir": [
            {"archivo": "b.mp4", "desde": 0, "hasta": 4, "en": 2},
            {"archivo": "b.mp4", "desde": 10, "hasta": 30, "en": 3},   # se corre a 6 y se corta al final
            {"archivo": "z.mp4", "desde": 0, "hasta": 3, "en": 0},
            {"archivo": "b.mp4", "desde": 0, "hasta": 0.5, "en": 9}]}],
        {"a.mp4": 90.0, "b.mp4": 40.0}, 600)
    assert tramos[0]["audio"] == "ambiente"
    assert [(c["desde"], c["hasta"], c["en"]) for c in tramos[0]["cubrir"]] == [(0.0, 4.0, 2.0), (10.0, 14.0, 6.0)]
    assert ch.limpiar_giros([{"archivo": "b.mp4", "grados": 270}, {"archivo": "z.mp4", "grados": 90}],
                            {"b.mp4": 1.0}) == {"b.mp4": 270}
    f = ch.filtro_tramo(10, 270, tramos[0]["cubrir"], {"b.mp4": 90}, True, "ambiente")
    assert "transpose=2" in f and "transpose=1" in f and "volume=0.35" in f and "between(t,6.000,10.000)" in f
    assert ch.pide_sin_logo("- Sin logos ni marcas de agua añadidas.") and not ch.pide_sin_logo("con el logo")


if __name__ == "__main__":
    test_elegir()
    test_reclamar()
    test_pedido()
    test_resultado()
    test_flujo()
    test_drive_y_videos()
    test_horizontal()
    print("\nTodo OK")
