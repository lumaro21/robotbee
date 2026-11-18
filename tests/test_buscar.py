"""Modo buscar: explora mirando con la cámara hasta encontrar una cara y va hacia ella."""
import math
import random
import time

import anyio
import pytest
from mcp import Client

from robot.buscar import Buscador
from robot.celular.servidor import SinImagen
from robot.comandos import ComandosLocales, interpretar
from robot.config import ConfigBuscar, ConfigExplorar
from robot.cuerpo.base import ErrorRobot
from robot.cuerpo.simulado import CuerpoSimulado
from robot.servidor_mcp import crear_servidor


def esperar(condicion, segundos=20.0):
    limite = time.monotonic() + segundos
    while time.monotonic() < limite:
        if condicion():
            return True
        time.sleep(0.01)
    return False


class CelularFalso:
    def __init__(self, con_camara=True):
        self.con_camara = con_camara

    def ultima_foto(self, max_edad_s=5.0):
        return b"foto"

    def foto_nueva(self, timeout_s=4.0):
        if not self.con_camara:
            raise SinImagen("El iPhone dejó de mandar fotos.")
        return b"foto"


class CarasEnLaHabitacion:
    """Una persona parada en la habitación simulada: se ve si está delante de la cámara."""
    CAMPO = 60

    def __init__(self, cuerpo, x, y, nombre="Lu"):
        self.cuerpo, self.x, self.y, self.nombre = cuerpo, x, y, nombre

    def conocidas(self):
        return {"Lu": 3, "María José": 2}

    def reconocer(self, jpeg, con_posicion=False):
        o = self.cuerpo.odometria
        dx, dy = self.x - o.x, self.y - o.y
        distancia = math.hypot(dx, dy)
        angulo = (math.degrees(math.atan2(dy, dx)) - o.rumbo + 180) % 360 - 180
        if abs(angulo) > self.CAMPO / 2 or distancia > 300:
            return []
        return [{"nombre": self.nombre, "parecido": 0.7, "x": angulo / (self.CAMPO / 2),
                 "tamano": 15 / distancia}]


def buscador(cuerpo, celular, caras, **kw):
    return Buscador(cuerpo, celular, caras, ConfigExplorar(), ConfigBuscar(),
                    azar=random.Random(3), registro=lambda *_: None, **kw)


def test_encuentra_a_lu_y_se_acerca():
    cuerpo = CuerpoSimulado()
    caras = CarasEnLaHabitacion(cuerpo, 340, 50)  # en una esquina, detrás de la mesa
    dichos = []
    b = buscador(cuerpo, CelularFalso(), caras, decir=dichos.append, max_pasos=300)
    estado = b.buscar("lu")  # como lo transcribe Whisper: en minúsculas
    assert estado["buscando_a"] == "Lu"
    assert esperar(lambda: not b.activo)
    assert b.encontrado == "Lu", b.estado()
    o = cuerpo.odometria
    assert math.hypot(340 - o.x, 50 - o.y) < 100  # quedó cerca de ella
    assert not cuerpo._choque
    assert dichos == ["¡Te encontré, Lu!"]


def test_busca_a_cualquiera():
    cuerpo = CuerpoSimulado()
    caras = CarasEnLaHabitacion(cuerpo, 120, 260, nombre=None)  # una cara que no conoce
    b = buscador(cuerpo, CelularFalso(), caras, max_pasos=300)
    assert b.buscar("alguien")["buscando_a"] == "cualquier persona"
    assert esperar(lambda: not b.activo)
    assert b.encontrado == "alguien"


def test_si_no_la_conoce_dice_cuales_conoce():
    cuerpo = CuerpoSimulado()
    b = buscador(cuerpo, CelularFalso(), CarasEnLaHabitacion(cuerpo, 0, 0))
    with pytest.raises(ErrorRobot, match="No conozco la cara de Pedro.*Lu, María José"):
        b.buscar("Pedro")
    assert b.conoce("maria") == "María José"  # basta el primer nombre, sin tilde
    assert not b.activo


def test_si_se_queda_sin_camara_se_rinde_y_avisa():
    cuerpo = CuerpoSimulado()
    dichos = []
    b = buscador(cuerpo, CelularFalso(con_camara=False), CarasEnLaHabitacion(cuerpo, 0, 0),
                 decir=dichos.append)
    b.buscar("Lu")
    assert esperar(lambda: not b.activo)
    assert "sin cámara" in b.estado()["por_que_paro"]
    assert dichos and dichos[0].startswith("No encontré a Lu")


def test_si_no_esta_se_rinde_al_rato():
    cuerpo = CuerpoSimulado()
    caras = CarasEnLaHabitacion(cuerpo, 9999, 9999)  # nunca se ve
    b = buscador(cuerpo, CelularFalso(), caras, max_pasos=40)
    b.buscar("Lu")
    assert esperar(lambda: not b.activo)
    assert b.encontrado is None and "pasos" in b.estado()["por_que_paro"]


def test_camara_en_espejo_gira_al_otro_lado():
    cuerpo = CuerpoSimulado()
    normal = buscador(cuerpo, CelularFalso(), None)
    espejo = Buscador(cuerpo, None, None, cfg_buscar=ConfigBuscar(camara_espejo=True))
    assert normal._grados_hacia({"x": 0.5}) == 15
    assert espejo._grados_hacia({"x": 0.5}) == -15


def test_explorar_a_secas_no_busca():
    cuerpo = CuerpoSimulado()
    b = buscador(cuerpo, CelularFalso(), CarasEnLaHabitacion(cuerpo, 340, 50), max_pasos=20)
    b.iniciar()
    assert esperar(lambda: not b.activo)
    assert "buscando_a" not in b.estado() and b.encontrado is None


def test_ordenes_de_buscar():
    assert interpretar("Busca a Lu") == ("buscar", "lu")
    assert interpretar("encuéntrame a María José") == ("buscar", "maria jose")
    assert interpretar("ve a buscar a alguien") == ("buscar", "alguien")
    assert interpretar("busca a Shakira en internet") is None
    cuerpo = CuerpoSimulado()
    b = buscador(cuerpo, CelularFalso(), CarasEnLaHabitacion(cuerpo, 340, 50), max_pasos=300)
    comandos = ComandosLocales(explorador=b)
    assert comandos.atender("busca a Pedro") is None  # no es una cara conocida: va a Claude
    assert comandos.atender("busca a Lu").startswith("¡Voy a buscar a Lu!")
    b.detener()


def test_herramienta_buscar_persona():
    async def prueba():
        cuerpo = CuerpoSimulado()
        b = buscador(cuerpo, CelularFalso(), CarasEnLaHabitacion(cuerpo, 9999, 9999),
                     max_pasos=100000)
        async with Client(crear_servidor(cuerpo, explorador=b)) as cliente:
            assert "buscar_persona" in {h.name for h in (await cliente.list_tools()).tools}
            r = await cliente.call_tool("buscar_persona", {"nombre": "Lu"})
            assert not r.is_error and r.structured_content["buscando_a"] == "Lu"
            r = await cliente.call_tool("detener", {})
            assert not b.activo
            r = await cliente.call_tool("buscar_persona", {"nombre": "Pedro"})
            assert r.is_error and "No conozco" in " ".join(getattr(x, "text", "") for x in r.content)

    anyio.run(prueba)
