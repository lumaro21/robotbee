"""La velocidad: 30 % si no se dice nada, la que se pida por voz (hasta 100 %), y al seguir
a alguien, 100 %."""
import random
import time

import pytest

from robot.buscar import Buscador
from robot.comandos import ComandosLocales
from robot.config import Config, ConfigExplorar
from robot.cuerpo.ev3_red import CuerpoEV3Red, distancia_de_frenado
from robot.cuerpo.simulado import CuerpoSimulado
from robot.mapa_casa import CuerpoConMapa, MapaCasa


def esperar(condicion, segundos=10.0):
    limite = time.monotonic() + segundos
    while time.monotonic() < limite:
        if condicion():
            return True
        time.sleep(0.01)
    return False


class CuerpoQueAnota(CuerpoSimulado):
    """El simulador, anotando a qué velocidad le piden cada movimiento."""
    def __init__(self, **kw):
        super().__init__(**kw)
        self.avances, self.giros = [], []

    def avanzar(self, cm, velocidad=30):
        self.avances.append(velocidad)
        return super().avanzar(cm, velocidad)

    def girar(self, grados, velocidad=30):
        self.giros.append(velocidad)
        return super().girar(grados, velocidad)


class Persona:
    def __init__(self, cuerpo):
        self.cuerpo = cuerpo

    def vista(self):
        return {"x": 0.0, "alto": 1.0, "ancho": 0.2, "distancia": 150}


class Celular:
    def ultima_foto(self, max_edad_s=5.0):
        return b"foto"

    def foto_nueva(self, timeout_s=4.0):
        time.sleep(0.01)
        return b"foto"


class Caras:
    def conocidas(self):
        return {"Lu": 2}

    def reconocer(self, jpeg, con_posicion=False):
        return [{"nombre": "Lu", "x": 0.0, "tamano": 0.1, "caja": [0.45, 0.1, 0.1, 0.15]}]


def robot(**kw):
    cuerpo = CuerpoQueAnota()
    b = Buscador(CuerpoConMapa(cuerpo, MapaCasa(None)), Celular(), Caras(), ConfigExplorar(),
                 registro=lambda *_: None, azar=random.Random(1), **kw)

    class SeguimientoFijo:
        def aprender(self, jpeg, caja):
            pass

        def buscar(self, jpeg):
            return {"x": 0.0, "alto": 1.0, "ancho": 0.2}

    b.crear_seguimiento = SeguimientoFijo
    return cuerpo, b


def test_explora_al_30_si_no_se_dice_nada():
    cuerpo, b = robot(max_pasos=10)
    b.iniciar()
    assert esperar(lambda: not b.activo)
    assert set(cuerpo.avances) == {30} and b.estado()["velocidad_pct"] == 30
    assert set(cuerpo.giros) == {30}


def test_explora_a_la_velocidad_pedida_y_la_siguiente_orden_vuelve_al_30():
    cuerpo, b = robot(max_pasos=10)
    b.iniciar(80)
    assert esperar(lambda: not b.activo)
    assert set(cuerpo.avances) == {80}
    assert set(cuerpo.giros) == {50}  # los giros no pasan de 50: rápidos se pasan de largo
    cuerpo.avances.clear()
    b.iniciar()
    assert esperar(lambda: not b.activo)
    assert set(cuerpo.avances) == {30}


def test_al_seguir_va_al_100_salvo_que_se_pida_otra():
    cuerpo, b = robot()
    b.seguir()
    assert esperar(lambda: len(cuerpo.avances) >= 2)
    b.detener()
    assert set(cuerpo.avances) == {100}
    cuerpo, b = robot()  # de nuevo desde el inicio (si no, ya llegó cerca de la pared)
    b.seguir(velocidad=40)
    assert esperar(lambda: len(cuerpo.avances) >= 2)
    b.detener()
    assert set(cuerpo.avances) == {40}


def test_por_voz():
    cuerpo, b = robot(max_pasos=8)
    comandos = ComandosLocales(explorador=b)
    r = comandos.atender("explora la casa al 60 por ciento")
    assert r.startswith("¡Me voy a explorar al 60 por ciento!")
    assert esperar(lambda: not b.activo)
    assert set(cuerpo.avances) == {60}
    cuerpo.avances.clear()
    assert comandos.atender("explora la casa rápido").startswith("¡Me voy a explorar al 60")
    assert esperar(lambda: not b.activo)
    assert set(cuerpo.avances) == {60}
    cuerpo.avances.clear()
    assert comandos.atender("explora la casa a toda velocidad").startswith("¡Me voy a explorar al 100")
    assert esperar(lambda: not b.activo)
    assert set(cuerpo.avances) == {100}


def test_cambiar_la_velocidad_mientras_anda():
    cuerpo, b = robot(max_pasos=100000)
    comandos = ComandosLocales(explorador=b)
    assert comandos.atender("más rápido").startswith("Ahora estoy quieto")
    b.iniciar()
    assert comandos.atender("más rápido") == "Listo, voy al 50 por ciento."
    assert comandos.atender("velocidad al 90") == "Listo, voy al 90 por ciento."
    assert comandos.atender("más despacio") == "Listo, voy al 75 por ciento."
    assert esperar(lambda: cuerpo.avances and cuerpo.avances[-1] == 75)
    b.detener()


def test_la_velocidad_no_pasa_de_100_ni_baja_de_5():
    cuerpo, b = robot(max_pasos=3)
    b.iniciar(250)
    assert esperar(lambda: not b.activo)
    assert set(cuerpo.avances) == {100}
    cuerpo.avances.clear()
    b.iniciar(1)
    assert esperar(lambda: not b.activo)
    assert set(cuerpo.avances) == {5}


def test_mas_rapido_frena_desde_mas_lejos():
    assert distancia_de_frenado(15, 30) == 15
    assert distancia_de_frenado(15, 20) == 15
    assert distancia_de_frenado(15, 100) == pytest.approx(32.5)

    class Cliente:
        def pedir(self, metodo, ruta, datos=None, timeout_s=None, reintentar=True):
            self.datos = datos
            return {"motivo": "ok", "grados": datos["motores"] if datos else {}}

        def cerrar(self):
            pass

    cfg = Config()
    cfg.ev3.pantalla = False
    cliente = Cliente()
    c = CuerpoEV3Red(cfg, cliente=cliente)
    c._con_giroscopio = False
    c.avanzar(20)
    assert cliente.datos["vigilar_cm"] == 15 and cliente.datos["velocidad"] == 30
    c.avanzar(20, 100)
    assert cliente.datos["vigilar_cm"] == pytest.approx(32.5)
