"""Sígueme, reconocer habitaciones al explorar, y que buscar/volver no se pisen."""
import math
import random
import time

import cv2
import numpy as np

from robot.buscar import Buscador
from robot.comandos import ComandosLocales
from robot.config import ConfigBuscar, ConfigExplorar
from robot.cuerpo.simulado import CuerpoSimulado
from robot.vision import lugares
from robot.vision.seguimiento import Seguimiento


def esperar(condicion, segundos=20.0):
    limite = time.monotonic() + segundos
    while time.monotonic() < limite:
        if condicion():
            return True
        time.sleep(0.01)
    return False


# --- Seguir los colores de la ropa, con fotos de verdad (dibujadas) ----------------------

def foto(persona_x=None, con_cara=True, ancho=640, alto=360):
    """Una sala gris con una persona de camiseta roja y pantalón azul en persona_x (0-1)."""
    img = np.full((alto, ancho, 3), (120, 125, 118), np.uint8)
    cv2.rectangle(img, (0, 260), (ancho, alto), (90, 100, 110), -1)  # el piso
    if persona_x is not None:
        cx = int(persona_x * ancho)
        if con_cara:
            cv2.rectangle(img, (cx - 25, 40), (cx + 25, 100), (150, 180, 230), -1)
        cv2.rectangle(img, (cx - 70, 110), (cx + 70, 250), (30, 30, 210), -1)  # camiseta roja
        cv2.rectangle(img, (cx - 50, 250), (cx + 50, 350), (160, 60, 20), -1)  # pantalón
    return cv2.imencode(".jpg", img)[1].tobytes()


def test_sigue_la_ropa_aunque_la_persona_se_de_la_vuelta():
    s = Seguimiento()
    caja = [(320 - 25) / 640, 40 / 360, 50 / 640, 60 / 360]  # la cara, como la da Caras
    s.aprender(foto(0.5), caja)
    donde = s.buscar(foto(0.5))
    assert donde is not None and abs(donde["x"]) < 0.15
    donde = s.buscar(foto(0.75, con_cara=False))  # de espaldas y más a la derecha
    assert donde is not None and donde["x"] > 0.3
    assert s.buscar(foto(None)) is None  # se fue: no la ve


# --- Sígueme en el simulador -------------------------------------------------------------

class Persona:
    """Alguien que camina por la habitación simulada; el robot la ve si está delante."""
    def __init__(self, cuerpo, camino, velocidad_cm=6):
        self.cuerpo, self.camino, self.velocidad = cuerpo, list(camino), velocidad_cm
        self.x, self.y = self.camino[0]
        self.visible = True
        self.espejo = False  # la cámara manda la foto al revés

    def caminar(self):
        if len(self.camino) > 1:
            tx, ty = self.camino[1]
            d = math.hypot(tx - self.x, ty - self.y)
            if d <= self.velocidad:
                self.x, self.y = self.camino.pop(1)
            else:
                self.x += (tx - self.x) / d * self.velocidad
                self.y += (ty - self.y) / d * self.velocidad

    def vista(self):
        o = self.cuerpo.odometria
        d = math.hypot(self.x - o.x, self.y - o.y)
        angulo = (math.degrees(math.atan2(self.y - o.y, self.x - o.x)) - o.rumbo + 180) % 360 - 180
        if not self.visible or abs(angulo) > 30 or d > 400:
            return None
        x = angulo / 30
        return {"x": -x if self.espejo else x, "alto": 1.0, "ancho": min(1.0, 40 / d),
                "distancia": d}


class CelularFalso:
    def __init__(self, persona):
        self.persona = persona

    def ultima_foto(self, max_edad_s=5.0):
        return b"foto"

    def foto_nueva(self, timeout_s=4.0):
        self.persona.caminar()  # entre foto y foto, la persona camina
        return b"foto"


class CarasFalsas:
    def __init__(self, persona):
        self.persona = persona

    def conocidas(self):
        return {"Lu": 3}

    def reconocer(self, jpeg, con_posicion=False):
        v = self.persona.vista()
        if v is None:
            return []
        return [{"nombre": "Lu", "parecido": 0.7, "x": v["x"], "tamano": 15 / v["distancia"],
                 "caja": [0.45, 0.1, 0.1, 0.15]}]


def seguidor(cuerpo, persona, **kw):
    b = Buscador(cuerpo, CelularFalso(persona), CarasFalsas(persona), ConfigExplorar(),
                 ConfigBuscar(), registro=lambda *_: None, azar=random.Random(1), **kw)

    class SeguimientoSimulado:
        def aprender(self, jpeg, caja):
            pass

        def buscar(self, jpeg):
            return persona.vista()

    b.crear_seguimiento = SeguimientoSimulado
    return b


def test_sigue_a_la_persona_por_la_habitacion():
    cuerpo = CuerpoSimulado()  # empieza en (50, 150) mirando hacia +x
    persona = Persona(cuerpo, [(150, 150), (150, 60), (330, 60), (330, 250)], velocidad_cm=15)
    b = seguidor(cuerpo, persona)
    assert b.seguir()["modo"] == "siguiendo a alguien"
    assert esperar(lambda: len(persona.camino) == 1, 60)  # llegó al final de su paseo
    assert esperar(lambda: math.dist((cuerpo.odometria.x, cuerpo.odometria.y),
                                     (persona.x, persona.y)) < 110, 10)
    assert b.activo and b.siguiendo == "Lu"
    b.detener()
    assert not cuerpo._choque and b.estado()["por_que_paro"] == "me pidieron parar"


def test_si_la_pierde_de_vista_la_busca_y_se_rinde():
    cuerpo = CuerpoSimulado()
    persona = Persona(cuerpo, [(150, 150)])
    dichos = []
    b = seguidor(cuerpo, persona, decir=dichos.append)
    b.seguir()
    assert esperar(lambda: b.siguiendo == "Lu")
    persona.visible = False  # se escondió
    assert esperar(lambda: not b.activo)
    assert dichos == ["Te perdí de vista."]


def test_sigueme_por_voz():
    cuerpo = CuerpoSimulado()
    persona = Persona(cuerpo, [(150, 150)])
    b = seguidor(cuerpo, persona)
    comandos = ComandosLocales(explorador=b)
    assert comandos.atender("sígueme").startswith("¡Te sigo!")
    assert esperar(lambda: b.siguiendo == "Lu")
    assert comandos.atender("deja de seguirme") == "Listo, dejo de seguirte."
    assert comandos.atender("sigue a Pedro") is None  # no conoce a Pedro: que lo vea Claude


# --- Que buscar no le cambie el comportamiento a volver -----------------------------------

def test_el_buscador_tambien_vuelve_a_casa():
    cuerpo = CuerpoSimulado()
    persona = Persona(cuerpo, [(9999, 9999)])
    b = seguidor(cuerpo, persona, max_pasos=60)
    b.iniciar()
    assert esperar(lambda: not b.activo)
    b.max_pasos = None
    b.volver()
    assert esperar(lambda: not b.activo)
    assert b.llego and not cuerpo._choque


# --- Reconocer habitaciones -----------------------------------------------------------------

def test_entiende_la_respuesta_de_claude():
    assert lugares.interpretar("Cocina.") == "cocina"
    assert lugares.interpretar("Parece una habitación") == "habitación"
    assert lugares.interpretar("No sé.") is None


class Bloque:
    type = "text"

    def __init__(self, texto):
        self.text = texto


class ClienteFalso:
    def __init__(self, respuesta="sala"):
        self.respuesta, self.pedidos = respuesta, []
        self.messages = self

    def create(self, **pedido):
        self.pedidos.append(pedido)

        class R:
            content = [Bloque(self.respuesta)]
            stop_reason, model, usage = "end_turn", "claude-haiku-5-5", None
        return R()


def test_anota_lugares_mientras_explora():
    cuerpo = CuerpoSimulado()
    persona = Persona(cuerpo, [(9999, 9999)])
    b = seguidor(cuerpo, persona, max_pasos=45)
    cliente = ClienteFalso("Esto es la sala.")
    b.etiquetador = lugares.Etiquetador(cliente)
    b.iniciar()
    assert esperar(lambda: not b.activo)
    assert esperar(lambda: not b._anotando)
    assert cliente.pedidos and cliente.pedidos[0]["model"] == "claude-haiku-5-5"
    assert cliente.pedidos[0]["messages"][0]["content"][0]["type"] == "image"
    assert b.lugares and all(l["lugar"] == "sala" for l in b.lugares)
    assert b.lugares_vistos()["lugares"] == b.lugares


def test_no_repite_el_mismo_lugar_cerca():
    b = Buscador(CuerpoSimulado(), registro=lambda *_: None)
    assert b.anotar_lugar("cocina", 100, 100)
    assert not b.anotar_lugar("cocina", 150, 120)  # la misma cocina
    assert b.anotar_lugar("cocina", 400, 100)  # otra parte
    assert b.anotar_lugar("sala", 110, 100)
    assert len(b.lugares) == 3


def test_si_la_camara_llega_en_espejo_lo_nota_y_se_corrige(monkeypatch):
    guardados = []
    monkeypatch.setattr("robot.config.guardar_valor",
                        lambda seccion, clave, valor: guardados.append((seccion, clave, valor)))
    cuerpo = CuerpoSimulado()
    persona = Persona(cuerpo, [(150, 150), (150, 60), (330, 60)], velocidad_cm=15)
    persona.espejo = True
    b = seguidor(cuerpo, persona)
    b.seguir()
    assert esperar(lambda: b.cfg_buscar.camara_espejo, 20)
    assert guardados == [("buscar", "camara_espejo", True)]
    assert esperar(lambda: len(persona.camino) == 1, 60)  # y ya la sigue bien
    assert esperar(lambda: math.dist((cuerpo.odometria.x, cuerpo.odometria.y),
                                     (persona.x, persona.y)) < 110, 15)
    b.detener()
