"""Prueba la lógica del cuerpo EV3 con un ladrillo falso (sin hardware)."""
import pytest

from robot.config import Config
from robot.cuerpo.base import ErrorRobot
from robot.cuerpo.ev3 import CuerpoEV3
from robot.ev3.transporte import EV3NoEncontrado

TIPOS_NORMALES = {"1": 30, "2": 16, "3": 126, "4": 126, "A": 126, "B": 7, "C": 7, "D": 126}


class BrickFalso:
    def __init__(self, tipos=None, sonar=None, distancia_inicial=100.0, giro_al_reves=False):
        self.tipos = dict(tipos or TIPOS_NORMALES)
        self.sonar = list(sonar or [])  # lecturas sucesivas del ultrasonido en movimiento
        self.distancia_inicial = distancia_inicial
        self.giro_al_reves = giro_al_reves
        self.orden = None
        self.detenido = False
        self.consultas = 0
        self.dibujos = []

    def escanear(self):
        return dict(self.tipos)

    def leer(self, lecturas):
        return [self.distancia_inicial if p == 0 else 0.0 for p, _ in lecturas]

    def bateria(self):
        return 7.8, 80

    def nombre(self):
        return "EV3"

    def firmware(self):
        return "V1.10E"

    def reset_tacho(self, motores):
        pass

    def mover_sync(self, motores, velocidad, giro, pasos, frenar=True):
        self.orden = (velocidad, giro, pasos)
        self.detenido = False
        self.consultas = 0

    def estado_movimiento(self, motores, lecturas):
        self.consultas += 1
        valores = [(self.sonar.pop(0) if self.sonar else 100.0) if p == 0 else 0.0
                   for p, _ in lecturas]
        return self.consultas < 8 and not self.detenido, valores

    def tachos(self, *indices):
        velocidad, giro, pasos = self.orden
        hecho = pasos // 2 if self.detenido else pasos
        s = 1 if velocidad >= 0 else -1
        if self.giro_al_reves:
            giro = -giro
        primero = s * hecho * (-1 if giro < 0 else 1)
        segundo = s * hecho * (1 if giro == 0 else (-1 if giro > 0 else 1))
        por_indice = {min(indices): primero, max(indices): segundo}
        return tuple(por_indice[i] for i in indices)

    def detener(self, motores=0x0F, frenar=True):
        self.detenido = True

    def tono(self, frecuencia, ms, volumen=50):
        pass

    def led(self, patron):
        pass

    def dibujar(self, ops):
        self.dibujos.append(ops)

    def cerrar(self):
        pass


def cuerpo_con(brick):
    return CuerpoEV3(Config(), conectar=lambda: brick)


def test_avanza_la_distancia_pedida():
    c = cuerpo_con(BrickFalso())
    m = c.avanzar(20)
    assert m.completado and abs(m.avance_cm - 20) < 0.2
    assert abs(c.pose()["x_cm"] - 20) < 0.2


def test_frena_ante_un_obstaculo():
    brick = BrickFalso(sonar=[80, 40, 12])
    m = cuerpo_con(brick).avanzar(100)
    assert not m.completado and "obstáculo a 12 cm" in m.motivo and brick.detenido


def test_no_arranca_si_ya_hay_un_obstaculo():
    m = cuerpo_con(BrickFalso(distancia_inicial=10)).avanzar(50)
    assert not m.completado and m.avance_cm == 0


def test_gira_a_la_derecha_y_a_la_izquierda():
    brick = BrickFalso()
    c = cuerpo_con(brick)
    assert brick.orden is None
    m = c.girar(90)
    assert brick.orden[1] == 200 and abs(m.giro_grados - 90) < 1
    m = c.girar(-45)
    assert brick.orden[1] == -200 and abs(m.giro_grados + 45) < 1
    assert abs(c.pose()["rumbo_grados"] - 45) < 1


def test_corrige_el_sentido_de_giro_si_salio_al_reves():
    brick = BrickFalso(giro_al_reves=True)
    c = cuerpo_con(brick)
    m = c.girar(90)
    assert "contrario" in m.motivo and m.giro_grados < 0
    m = c.girar(90)  # ya corregido: manda -200 y el ladrillo gira a la derecha
    assert brick.orden[1] == -200 and m.completado and abs(m.giro_grados - 90) < 1


def test_avisa_si_falta_un_motor():
    c = cuerpo_con(BrickFalso(tipos={**TIPOS_NORMALES, "C": 126}))
    with pytest.raises(ErrorRobot, match="puerto C"):
        c.avanzar(10)
    assert any("puerto C" in a for a in c.info()["avisos"])


def test_sensores():
    datos = cuerpo_con(BrickFalso()).sensores()
    assert datos["ultrasonido_cm"] == 100.0 and datos["tacto_presionado"] is False
    assert datos["bateria_pct"] == 80


def test_mensaje_claro_sin_ev3():
    def sin_ev3():
        raise EV3NoEncontrado("No encuentro el EV3 por USB.")
    with pytest.raises(ErrorRobot, match="No encuentro el EV3"):
        CuerpoEV3(Config(), conectar=sin_ev3).info()


def test_expresar_dibuja_y_valida():
    brick = BrickFalso()
    c = cuerpo_con(brick)
    c.expresar("feliz")
    assert brick.dibujos
    with pytest.raises(ErrorRobot):
        c.expresar("aburrido")


def test_limite_por_movimiento():
    with pytest.raises(ErrorRobot, match="Máximo"):
        cuerpo_con(BrickFalso()).avanzar(500)
