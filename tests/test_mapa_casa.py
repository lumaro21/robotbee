"""El mapa de la casa: aprender, guardar, planear rutas e ir a un lugar."""
import math
import random
import time

import pytest

from robot.buscar import Buscador
from robot.comandos import ComandosLocales
from robot.config import ConfigExplorar
from robot.cuerpo.base import ErrorRobot
from robot.cuerpo.simulado import CuerpoSimulado, _caja
from robot.explorar import LLEGADA_LUGAR_CM, Explorador
from robot.mapa_casa import CuerpoConMapa, MapaCasa

MESA = (200, 120, 260, 180)  # la mesa de la habitación simulada


def esperar(condicion, segundos=40.0):
    limite = time.monotonic() + segundos
    while time.monotonic() < limite:
        if condicion():
            return True
        time.sleep(0.01)
    return False


def explorada(semilla=2, pasos=150, **kw_sim):
    """Una habitación simulada que el robot ya exploró: (cuerpo con mapa, explorador)."""
    cuerpo = CuerpoConMapa(CuerpoSimulado(**kw_sim), MapaCasa(None))
    e = Explorador(cuerpo, ConfigExplorar(), registro=lambda *_: None,
                   azar=random.Random(semilla), max_pasos=pasos)
    e.iniciar()
    assert esperar(lambda: not e.activo)
    e.max_pasos = None
    return cuerpo, e


def toca(ruta, desde, caja, margen=8):
    x0, y0, x1, y1 = caja
    puntos = [desde] + list(ruta)
    for (ax, ay), (bx, by) in zip(puntos, puntos[1:]):
        for i in range(21):
            x, y = ax + (bx - ax) * i / 20, ay + (by - ay) * i / 20
            if x0 - margen <= x <= x1 + margen and y0 - margen <= y <= y1 + margen:
                return True
    return False


def test_aprende_la_habitacion_y_la_ruta_rodea_la_mesa():
    cuerpo, _ = explorada()
    mapa = cuerpo.mapa_casa
    assert len(mapa.libre) > 200
    assert any(mapa.bloqueada((x // 10, y // 10)) for x in range(200, 261, 10)
               for y in range(120, 181, 10))  # vio la mesa
    ruta = mapa.ruta((50, 150), (330, 150))
    assert ruta and math.dist(ruta[-1], (330, 150)) < 15
    # No la atraviesa. (Puede pasar pegada a los lados que el sensor no vio: al recorrerla,
    # el sensor de distancia frena y el mapa recalcula; eso lo prueba test_va_a_la_cocina.)
    assert not toca(ruta, (50, 150), MESA, margen=0)


def test_guarda_y_carga(tmp_path):
    archivo = tmp_path / "mapa.json"
    mapa = MapaCasa(archivo)
    mapa.recorrer(0, 0, 100, 0)
    mapa.ver(100, 0, 0, 40, 250)
    mapa.marcar_adelante(100, 0, 90, "borde")
    mapa.anotar_lugar("cocina", 100, 0)
    mapa.guardar()
    otro = MapaCasa(archivo)
    assert otro.libre == mapa.libre and otro.huecos == mapa.huecos
    assert otro.lugares == [{"lugar": "cocina", "x_cm": 100, "y_cm": 0}]
    assert otro.bloqueada(otro._c(100 + 8 + 40, 0))  # lo que vio el sensor
    otro.borrar()
    assert MapaCasa(archivo).lugares == [] and not MapaCasa(archivo).libre


def test_nunca_planea_por_un_borde():
    mapa = MapaCasa(None)
    for y in range(-60, 61, 10):
        mapa.recorrer(0, y, 200, y)  # un pasillo ancho, todo conocido
    for y in range(-60, 30, 10):
        mapa.huecos.add(mapa._c(100, y))  # una escalera que corta casi todo el pasillo
    ruta = mapa.ruta((0, 0), (200, 0))
    assert ruta and not toca(ruta, (0, 0), (90, -70, 110, 30), margen=0)


@pytest.mark.parametrize("semilla", range(5))
def test_va_a_la_cocina(semilla):
    cuerpo, e = explorada(semilla)
    cuerpo.mapa_casa.anotar_lugar("cocina", 340, 250)
    cuerpo.mapa_casa.anotar_lugar("sala", 80, 60)
    for lugar, punto in (("cocina", (340, 250)), ("sala", (80, 60))):
        dichos = []
        e.decir = dichos.append
        e.ir_a(lugar)
        assert esperar(lambda: not e.activo)
        o = cuerpo.odometria
        assert e.llego, (semilla, lugar, e.estado())
        assert math.dist((o.x, o.y), punto) <= LLEGADA_LUGAR_CM + 1
        assert dichos == [f"Llegué a la {lugar}."]
    assert not cuerpo._choque


def test_si_aparece_algo_nuevo_en_el_camino_busca_otra_ruta():
    cuerpo, e = explorada(3)
    cuerpo.mapa_casa.anotar_lugar("cocina", 340, 150)
    # Alguien dejó una caja grande entre el robot y la cocina, que el mapa no conoce
    cuerpo.odometria.x, cuerpo.odometria.y, cuerpo.odometria.rumbo = 60, 150, 0
    cuerpo._cuerpo.paredes += _caja(120, 100, 160, 230)
    e.ir_a("cocina")
    assert esperar(lambda: not e.activo)
    assert e.llego, e.estado()
    assert not cuerpo._choque


def test_si_no_conoce_el_lugar_lo_dice():
    cuerpo = CuerpoConMapa(CuerpoSimulado(), MapaCasa(None))
    e = Explorador(cuerpo, ConfigExplorar(), registro=lambda *_: None)
    with pytest.raises(ErrorRobot, match="Todavía no sé dónde queda la cocina.*explore"):
        e.ir_a("cocina")
    cuerpo.mapa_casa.anotar_lugar("baño", 100, 100)
    with pytest.raises(ErrorRobot, match="En el mapa tengo: baño"):
        e.ir_a("cocina")


def test_ve_a_la_cocina_por_voz():
    cuerpo, e = explorada(1, pasos=80)
    b = Buscador(cuerpo, registro=lambda *_: None)
    cuerpo.mapa_casa.anotar_lugar("cocina", 300, 60)
    comandos = ComandosLocales(explorador=b)
    assert comandos.atender("ve a la cocina") == "¡Voy a la cocina! Dime «para» si quieres que me detenga."
    assert esperar(lambda: not b.activo)
    assert b.llego and b.lugares == cuerpo.mapa_casa.lugares
    assert comandos.atender("ve al baño").startswith("Todavía no sé dónde queda el baño")
    assert comandos.atender("olvida el mapa").startswith("Listo, olvidé el mapa")
    assert not cuerpo.mapa_casa.lugares and not cuerpo.mapa_casa.libre


def test_el_cuerpo_con_mapa_pasa_todo_al_de_verdad():
    real = CuerpoSimulado()
    cuerpo = CuerpoConMapa(real, MapaCasa(None))
    cuerpo.callado = True
    assert real.callado is True and cuerpo.tipo == "simulado"
    cuerpo.avanzar(50)
    dibujo = cuerpo.mapa()
    assert "B" in dibujo and "·" in dibujo
