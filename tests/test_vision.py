"""Visión en el PC: movimiento, caras y el vigía (con piezas falsas donde hace falta)."""
import json

import anyio
import numpy as np
import pytest
from mcp import Client

from robot.config import ConfigCaras, ConfigVigilante
from robot.cuerpo.simulado import CuerpoSimulado
from robot.servidor_mcp import crear_servidor
from robot.vision import caras as modulo_caras
from robot.vision.movimiento import DetectorMovimiento
from robot.vision.vigia import Vigia

cv2 = pytest.importorskip("cv2")


def escena(x=None, brillo=0.0):
    """Una "foto" chica en grises: fondo con textura y, si x, un cuadro (alguien que pasa)."""
    rng = np.random.default_rng(1)
    img = rng.uniform(60, 120, (48, 64)).astype(np.float32) + brillo
    if x is not None:
        img[10:40, x:x + 14] = 240
    return img


# ----------------------------------------------------------------- movimiento

def test_quieto_no_es_movimiento_y_alguien_que_pasa_si():
    d = DetectorMovimiento()
    assert not any(d.ver(escena()) for _ in range(10))
    assert not d.ver(escena(x=10))  # una sola foto no basta (puede ser un destello)
    assert d.ver(escena(x=14))


def test_un_cambio_de_luz_de_toda_la_imagen_no_cuenta():
    d = DetectorMovimiento()
    for _ in range(10):
        d.ver(escena())
    assert not any(d.ver(escena(brillo=40)) for _ in range(3))


def test_no_avisa_mientras_aprende_el_fondo():
    d = DetectorMovimiento(calentamiento=6)
    assert not any(d.ver(escena(x=(i * 7) % 50)) for i in range(6))


# ----------------------------------------------------------------- caras (guardar y buscar)

@pytest.fixture
def caras(tmp_path):
    if not modulo_caras.DETECTOR.exists():
        pytest.skip("faltan los modelos de OpenCV")
    return modulo_caras.Caras(tmp_path / "caras.json")


def test_sin_caras_en_la_foto(caras):
    _, jpeg = cv2.imencode(".jpg", np.full((240, 320, 3), 128, np.uint8))
    assert caras.reconocer(jpeg.tobytes()) == []
    with pytest.raises(modulo_caras.ErrorCaras, match="No veo ninguna cara"):
        caras.aprender("Luisa", jpeg.tobytes())


def test_aprender_reconocer_y_olvidar(caras, monkeypatch, tmp_path):
    huellas = {"luisa": np.array([1, 0, 0], np.float32), "ana": np.array([0, 1, 0], np.float32)}
    actual = ["luisa"]
    monkeypatch.setattr(caras, "_imagen", lambda jpeg: "img")
    monkeypatch.setattr(caras, "_encontrar", lambda img: ["una cara"] * (2 if actual == ["dos"] else 1))
    monkeypatch.setattr(caras, "_huella", lambda img, cara: huellas[actual[0]])
    assert caras.aprender("Luisa", b"x") == {"aprendida": "Luisa", "muestras": 1}
    assert caras.aprender("luisa", b"x")["muestras"] == 2  # mismo nombre, otra muestra
    assert caras.reconocer(b"x") == [{"nombre": "Luisa", "parecido": 1.0}]
    actual[0] = "ana"
    assert caras.reconocer(b"x")[0]["nombre"] is None  # no la conoce
    actual[0] = "dos"
    with pytest.raises(modulo_caras.ErrorCaras, match="Veo 2 caras"):
        caras.aprender("Alguien", b"x")
    guardado = json.loads((tmp_path / "caras.json").read_text(encoding="utf-8"))
    assert list(guardado) == ["Luisa"] and len(guardado["Luisa"]) == 2  # huellas, no fotos
    assert caras.olvidar("LUISA") == {"olvidada": "Luisa"} and caras.conocidas() == {}


# ----------------------------------------------------------------- el vigía

class CelularFalso:
    def __init__(self):
        self.vigilando, self.pausado, self.emocion = False, False, "neutral"
        self.cola, self.hora = [], 0.0
        self.dichos = []

    def poner(self, jpeg):
        self.hora += 1
        self.cola.append((jpeg, self.hora))

    def foto_mas_nueva(self, despues_de):
        return self.cola.pop(0) if self.cola else None

    def decir(self, texto):
        self.dichos.append(texto)
        return len(self.dichos)

    def foto_nueva(self):
        return b"jpeg"

    def ultima_foto(self):
        return b"jpeg"

    def esperar_dicho(self, id_frase, timeout_s):
        return True

    def destello(self):
        self.dichos.append("(destello)")


class CarasFalsas:
    def __init__(self, nombres):
        self.nombres = nombres

    def reconocer(self, jpeg):
        return [{"nombre": n, "parecido": 0.7} for n in self.nombres]


def armar(nombres=(), telefono="+573001112233", **cfg):
    celular, avisos, reloj = CelularFalso(), [], [1000.0]
    v = Vigia(celular, CarasFalsas(list(nombres)), lambda texto, jpeg: avisos.append((texto, jpeg)),
              celular.decir, registro=lambda *_: None,
              vigilante=ConfigVigilante(telefono=telefono, **cfg), reloj=lambda: reloj[0])
    v._mandar = lambda texto, jpeg: avisos.append((texto, jpeg))  # sin hilos en la prueba
    return v, celular, avisos, reloj


def correr(v, celular, reloj, fotos, paso=1.0):
    for f in fotos:
        reloj[0] += paso
        celular.poner(f)
        v.revisar()


def test_saluda_a_quien_conoce_una_vez_cada_tanto():
    v, celular, _, reloj = armar(nombres=["Ana", None])
    correr(v, celular, reloj, [b"a"] * 3)
    assert len(celular.dichos) == 1 and "Ana" in celular.dichos[0]
    reloj[0] += 3 * 3600 + 1
    correr(v, celular, reloj, [b"a"])
    assert len(celular.dichos) == 2 and "Ana" in celular.dichos[1]


def test_vigilante_avisa_con_foto_y_no_inunda(monkeypatch):
    import robot.vision.vigia as vigia
    v, celular, avisos, reloj = armar(nombres=["Ana", None])
    v.cfg_caras = ConfigCaras(saludar=False)
    assert v.vigilar(True)["avisa_a"] == "+573001112233" and celular.vigilando is True
    monkeypatch.setattr(vigia, "preparar", lambda jpeg: jpeg)
    v.detector = type("D", (), {"ver": lambda self, f: f == "mov", "reiniciar": lambda self: None})()
    correr(v, celular, reloj, ["quieto", "mov"])
    assert len(avisos) == 1 and avisos[0][1] == "mov"
    assert "reconocí a Ana; 1 persona que no conozco" in avisos[0][0]
    correr(v, celular, reloj, ["mov"] * 5)  # en menos de un minuto: no repite
    assert len(avisos) == 1
    correr(v, celular, reloj, ["mov"], paso=61)
    assert len(avisos) == 2
    v.vigilar(False)
    correr(v, celular, reloj, ["mov"], paso=61)
    assert len(avisos) == 2 and celular.vigilando is False


def test_vigilante_avisa_si_se_queda_sin_camara():
    v, celular, avisos, reloj = armar()
    v.vigilar(True)
    reloj[0] += 30
    v.revisar()
    assert avisos == []
    reloj[0] += 40
    v.revisar()
    v.revisar()
    assert len(avisos) == 1 and "sin cámara" in avisos[0][0] and avisos[0][1] is None


def test_sin_numero_no_vigila():
    v, *_ = armar(telefono="")
    with pytest.raises(ValueError, match="robot.toml"):
        v.vigilar(True)


def test_herramientas_de_vision():
    async def prueba():
        v, celular, _, _ = armar()
        aprendidas = []

        class CarasHerramienta(CarasFalsas):
            def aprender(self, nombre, jpeg):
                aprendidas.append((nombre, jpeg))
                return {"aprendida": nombre, "muestras": 1}

            def conocidas(self):
                return {"Luisa": 1}

        async with Client(crear_servidor(CuerpoSimulado(), celular=celular, vigia=v,
                                         caras=CarasHerramienta(["Luisa"]))) as c:
            r = await c.call_tool("vigilar", {"activar": True})
            assert r.structured_content["vigilando"] is True
            r = await c.call_tool("aprender_cara", {"nombre": "Luisa"})
            assert r.structured_content["aprendida"] == "Luisa" and aprendidas == [("Luisa", b"jpeg")]
            r = await c.call_tool("quien_esta", {})
            assert r.structured_content["caras"][0]["nombre"] == "Luisa"
            r = await c.call_tool("ver_caras", {})
            assert r.structured_content["conocidas"] == {"Luisa": 1}
    anyio.run(prueba)


def test_el_aviso_usa_lo_que_reconocio_hace_un_momento(monkeypatch):
    import robot.vision.vigia as vigia
    v, celular, avisos, reloj = armar(nombres=["Lu"])
    v.cfg_caras = ConfigCaras(saludar=False)
    v.vigilar(True)
    monkeypatch.setattr(vigia, "preparar", lambda jpeg: jpeg)
    v.detector = type("D", (), {"ver": lambda self, f: f == "mov", "reiniciar": lambda self: None})()
    correr(v, celular, reloj, ["quieto", "mov"], paso=0.5)  # el movimiento cae entre revisiones
    assert len(avisos) == 1 and "reconocí a Lu" in avisos[0][0]
