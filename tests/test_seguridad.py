"""Seguridad al andar solo: no caerse por escaleras, usar los sensores de los lados y volver
al punto de partida."""
import math
import random
import time

import pytest

from robot.comandos import ComandosLocales
from robot.config import Config, ConfigExplorar
from robot.cuerpo.ev3_red import CuerpoEV3Red
from robot.cuerpo.simulado import CuerpoSimulado
from robot.ev3_red import servidor_ev3 as srv
from robot.explorar import LLEGADA_CM, Explorador
from tests.test_ev3_red import HardwareFalso

ESCALERA = (260, 200, 400, 300)  # una esquina de la habitación sin piso


def esperar(condicion, segundos=30.0):
    limite = time.monotonic() + segundos
    while time.monotonic() < limite:
        if condicion():
            return True
        time.sleep(0.01)
    return False


def explorar(cuerpo, semilla, pasos):
    e = Explorador(cuerpo, ConfigExplorar(), registro=lambda *_: None,
                   azar=random.Random(semilla), max_pasos=pasos)
    e.iniciar()
    assert esperar(lambda: not e.activo)
    return e


def test_con_sensor_del_piso_nunca_se_cae():
    for semilla in range(10):
        cuerpo = CuerpoSimulado(huecos=[ESCALERA], sensor_piso=True)
        e = explorar(cuerpo, semilla, 120)
        assert not cuerpo.caido, (semilla, e.estado())
        assert not cuerpo._choque


def test_sin_sensor_del_piso_si_se_cae():
    """Para que la prueba de arriba signifique algo: sin el sensor, la escalera es un peligro."""
    caidas = 0
    for semilla in range(10):
        cuerpo = CuerpoSimulado(huecos=[ESCALERA])
        e = explorar(cuerpo, semilla, 120)
        caidas += cuerpo.caido
        if cuerpo.caido:
            assert "me caí" in e.estado()["por_que_paro"]
    assert caidas > 0


def test_frena_ante_un_borde_sin_avanzar():
    cuerpo = CuerpoSimulado(huecos=[(70, 0, 400, 300)], sensor_piso=True)  # borde enfrente
    m = cuerpo.avanzar(100)
    assert not m.completado and "borde" in m.motivo and not cuerpo.caido
    assert cuerpo.sensores()["borde_adelante"] is True


def test_con_sensores_a_los_lados_gira_hacia_el_espacio_libre():
    cuerpo = CuerpoSimulado(sensores_lados=True)
    e = Explorador(cuerpo, ConfigExplorar(), registro=lambda *_: None, azar=random.Random(1))
    e._ultimos = {"izquierda_cm": 20.0, "derecha_cm": 150.0}
    e._esquivar()
    assert cuerpo.odometria.rumbo == 80  # a la derecha, sin girar a mirar
    e._ultimos = {"izquierda_cm": 150.0, "derecha_cm": 20.0}
    e._esquivar()
    assert cuerpo.odometria.rumbo == 0


@pytest.mark.parametrize("semilla", range(8))
def test_vuelve_al_punto_de_partida(semilla):
    cuerpo = CuerpoSimulado(huecos=[ESCALERA], sensor_piso=True)
    dichos = []
    e = Explorador(cuerpo, ConfigExplorar(), registro=lambda *_: None, decir=dichos.append,
                   azar=random.Random(semilla), max_pasos=40)
    e.iniciar()
    assert esperar(lambda: not e.activo)
    assert e.distancia_al_inicio() > LLEGADA_CM  # se alejó
    e.max_pasos = None
    e.volver()
    assert esperar(lambda: not e.activo)
    assert e.llego, e.estado()
    assert e.distancia_al_inicio() <= LLEGADA_CM
    assert not cuerpo.caido and not cuerpo._choque
    assert dichos[-1] == "Llegué al punto de partida."


def test_vuelve_a_casa_por_voz():
    cuerpo = CuerpoSimulado()
    e = Explorador(cuerpo, ConfigExplorar(), registro=lambda *_: None)
    comandos = ComandosLocales(explorador=e)
    assert comandos.atender("vuelve a casa") == "Ya estoy en el punto de partida."
    cuerpo.girar(90)
    cuerpo.avanzar(80)
    assert comandos.atender("regresa al punto de partida").startswith("¡Vuelvo")
    assert esperar(lambda: not e.activo)
    assert e.llego


# --- En el EV3: el reflejo del borde y los sensores por puerto -------------------------

class HardwareConPiso(HardwareFalso):
    """Hay piso hasta que las ruedas giran cierto ángulo; después, un borde."""
    def __init__(self, borde_en_grados):
        super().__init__()
        self.borde_en_grados = borde_en_grados

    def piso_pct(self, puerto):
        return 0 if self.motores["B"].posicion >= self.borde_en_grados else 40


def test_el_ev3_frena_solo_ante_un_borde():
    cuerpo = srv.Cuerpo(HardwareConPiso(borde_en_grados=200))
    r = cuerpo.mover({"B": 1000, "C": 1000}, 50, vigilar_cm=None,
                     vigilar_piso={"puerto": "1", "minimo": 3})
    assert r["motivo"] == "borde: no hay piso adelante"
    assert r["grados"]["B"] < 1000
    assert srv.aviso_al_frenar(r["motivo"]) == "¡Cuidado, un borde!"
    r = cuerpo.mover({"B": 100, "C": 100}, 50, vigilar_piso={"puerto": "1", "minimo": 3})
    assert "no avanzo" in r["motivo"]  # ya está en el borde: ni arranca


class ClienteSensores:
    def pedir(self, metodo, ruta, datos=None, timeout_s=None, reintentar=True):
        self.ruta = ruta
        return {"infrarrojo_proximidad_pct": 50, "piso_reflejo_pct": 1,
                "distancias_cm": {"4": 35.0, "1": 12.5, "2": 70.0}, "motores": {}}

    def cerrar(self):
        pass


def test_el_pc_sabe_cual_sensor_es_cual():
    cfg = Config()
    cfg.ev3.pantalla = False
    cfg.ev3.sensor_frente, cfg.ev3.sensor_izquierda, cfg.ev3.sensor_derecha = "4", "1", "2"
    cfg.ev3.sensor_piso = "3"
    cliente = ClienteSensores()
    s = CuerpoEV3Red(cfg, cliente=cliente).sensores()
    assert cliente.ruta == "/sensores?piso=3"
    assert (s["frente_cm"], s["izquierda_cm"], s["derecha_cm"]) == (35.0, 12.5, 70.0)
    assert s["borde_adelante"] is True and "distancias_cm" not in s
