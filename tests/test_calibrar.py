"""Que el robot no se pierda: calibrar ruedas, usar el giroscopio, letras del mapa."""
import pytest

from robot.cli import calibrar
from robot.config import Config
from robot.cuerpo.base import Movimiento
from robot.cuerpo.ev3_red import CuerpoEV3Red
from robot.mapa_casa import MapaCasa, letras_unicas


# --- Calibrar ------------------------------------------------------------------------------

class CuerpoQuePatina:
    """Avanza un 10 % de menos y gira 20° de más por vuelta: unas medidas mal puestas."""
    def __init__(self):
        self.movimientos = []

    def avanzar(self, cm, velocidad=40):
        self.movimientos.append(("avanzar", cm))
        return Movimiento(True, "ok", avance_cm=cm)

    def girar(self, grados, velocidad=30):
        self.movimientos.append(("girar", grados))
        return Movimiento(True, "ok", giro_grados=grados)


def test_calibrar_corrige_diametro_y_separacion():
    cfg = Config()
    respuestas = iter(["", "90", "", "20"])  # Enter, avanzó 90 cm, Enter, giró 20° de más
    guardados = {}
    r = calibrar(CuerpoQuePatina(), cfg, preguntar=lambda _: next(respuestas),
                 guardar=lambda clave, valor: guardados.__setitem__(clave, valor))
    assert r["diametro_rueda_cm"] == pytest.approx(5.6 * 0.9, abs=0.001)
    assert r["distancia_entre_ruedas_cm"] == pytest.approx(12 * 360 / 380, abs=0.001)
    assert guardados == r
    assert cfg.ev3.diametro_rueda_cm == r["diametro_rueda_cm"]


def test_calibrar_acepta_coma_y_enter():
    cfg = Config()
    respuestas = iter(["", "101,5", "", ""])
    r = calibrar(CuerpoQuePatina(), cfg, preguntar=lambda _: next(respuestas),
                 guardar=lambda *_: None)
    assert r["diametro_rueda_cm"] == pytest.approx(5.6 * 1.015, abs=0.001)
    assert r["distancia_entre_ruedas_cm"] == 12


def test_si_algo_lo_frena_no_guarda_nada():
    class Frenado(CuerpoQuePatina):
        def avanzar(self, cm, velocidad=40):
            return Movimiento(False, "obstáculo a 12 cm", avance_cm=30)

    guardados = []
    assert calibrar(Frenado(), Config(), preguntar=lambda _: "",
                    guardar=lambda *a: guardados.append(a)) == {}
    assert guardados == []


# --- Giroscopio ------------------------------------------------------------------------------

class ClienteConGiroscopio:
    """El EV3 de mentira: las ruedas creen girar lo pedido; el giroscopio dice lo real."""
    def __init__(self, real_por_grado=0.8, con_giroscopio=True, signo=1):
        self.angulo = 0.0
        self.real_por_grado, self.con, self.signo = real_por_grado, con_giroscopio, signo

    def pedir(self, metodo, ruta, datos=None, timeout_s=None, reintentar=True):
        if ruta.startswith("/sensores"):
            d = {"infrarrojo_proximidad_pct": 80}
            if self.con:
                d["giroscopio_grados"] = self.angulo * self.signo
            return d
        if ruta == "/mover":
            izq, der = list(datos["motores"].values())
            if izq == -der:  # un giro: las ruedas patinan y gira menos de lo que creen
                self.angulo += izq * 5.6 / 12 * self.real_por_grado
            else:  # avanza y se tuerce 3° a la derecha
                self.angulo += 3
            return {"motivo": "ok", "grados": datos["motores"]}
        return {}

    def cerrar(self):
        pass


def cuerpo(cliente):
    cfg = Config()
    cfg.ev3.pantalla = False
    c = CuerpoEV3Red(cfg, cliente=cliente)
    c.registro = lambda *_: None
    return c


def test_con_giroscopio_el_rumbo_es_el_de_verdad():
    c = cuerpo(ClienteConGiroscopio(real_por_grado=0.8))
    m = c.girar(90)
    assert m.giro_grados == pytest.approx(72, abs=0.5)  # giró 72°, no los 90 que creen las ruedas
    assert c.odometria.rumbo == pytest.approx(72, abs=0.5)
    c.avanzar(50)
    assert c.odometria.rumbo == pytest.approx(75, abs=0.5)  # se torció al avanzar


def test_giroscopio_montado_al_reves():
    c = cuerpo(ClienteConGiroscopio(real_por_grado=1.0, signo=-1))
    c.girar(90)
    assert c.odometria.rumbo == pytest.approx(90, abs=0.5)
    c.girar(-45)
    assert c.odometria.rumbo == pytest.approx(45, abs=0.5)


def test_sin_giroscopio_usa_las_ruedas_y_no_pregunta_mas():
    cliente = ClienteConGiroscopio(real_por_grado=0.8, con_giroscopio=False)
    preguntas = []
    original = cliente.pedir

    def contar(metodo, ruta, *a, **k):
        preguntas.append(ruta)
        return original(metodo, ruta, *a, **k)

    cliente.pedir = contar
    c = cuerpo(cliente)
    c.girar(90)
    c.girar(90)
    assert abs(c.odometria.rumbo) == pytest.approx(180, abs=0.5)  # -180 y 180: lo mismo
    assert preguntas.count("/sensores") == 1  # lo averiguó una vez y no volvió a preguntar


# --- Letras del mapa ---------------------------------------------------------------------------

def test_cada_lugar_tiene_su_letra():
    letras = letras_unicas(["comedor", "patio", "pasillo", "cocina", "lavandería", "baño"])
    assert len(set(letras.values())) == len(letras)
    assert "B" not in letras.values()  # la B es la base
    mapa = MapaCasa(None)
    mapa.recorrer(0, 0, 200, 0)
    mapa.anotar_lugar("cocina", 50, 0)
    mapa.anotar_lugar("comedor", 180, 0)
    dibujo = mapa.dibujar()
    assert "C = cocina" in dibujo and "O = comedor" in dibujo
