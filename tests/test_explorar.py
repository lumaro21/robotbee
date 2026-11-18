"""Modo exploración: anda solo esquivando obstáculos y se detiene cuando se le pide."""
import random
import threading
import time

import anyio
import pytest
from mcp import Client

from robot.asistente import Asistente
from robot.comandos import ComandosLocales, interpretar
from robot.config import Config, ConfigExplorar
from robot.cuerpo.base import ErrorRobot, Movimiento
from robot.cuerpo.simulado import CuerpoSimulado
from robot.explorar import Explorador, distancia_al_frente
from robot.servidor_mcp import crear_servidor


def esperar(condicion, segundos=5.0):
    limite = time.monotonic() + segundos
    while time.monotonic() < limite:
        if condicion():
            return True
        time.sleep(0.01)
    return False


def explorador(cuerpo, **kw):
    kw.setdefault("azar", random.Random(7))
    kw.setdefault("registro", lambda *_: None)
    return Explorador(cuerpo, ConfigExplorar(), **kw)


class CuerpoLento:
    """Un cuerpo falso: cada paso tarda un poco, como el de verdad."""
    callado = False

    def __init__(self, distancia=200.0, bateria=90, sensores_extra=None):
        self.distancia, self.bateria = distancia, bateria
        self.extra = sensores_extra
        self.parar = threading.Event()
        self.detenciones = 0
        self.callado_al_mover = []
        self.luces = []

    def sensores(self):
        if self.extra is not None:
            return dict(self.extra)
        return {"infrarrojo_proximidad_pct": self.distancia / 0.7, "bateria_pct": self.bateria}

    def avanzar(self, cm, velocidad=40):
        self.callado_al_mover.append(self.callado)
        self.parar.clear()
        if self.parar.wait(0.05):
            return Movimiento(False, "detenido por orden")
        return Movimiento(True, "ok", avance_cm=cm)

    def girar(self, grados, velocidad=30):
        return Movimiento(True, "ok", giro_grados=grados)

    def detener(self):
        self.detenciones += 1
        self.parar.set()

    def luz(self, color, parpadeo=False):
        self.luces.append(color)

    def expresar(self, emocion):
        pass

    def mostrar_actividad(self, texto):
        pass


def test_distancia_con_cualquier_sensor():
    assert distancia_al_frente({"ultrasonido_cm": 42}) == 42
    assert distancia_al_frente({"infrarrojo_proximidad_pct": 50}) == pytest.approx(35)
    assert distancia_al_frente({"tacto_presionado": False}) is None


def test_recorre_la_habitacion_simulada_sin_chocar():
    cuerpo = CuerpoSimulado()  # paredes y una mesa justo enfrente
    e = explorador(cuerpo, max_pasos=80)
    e.iniciar()
    assert esperar(lambda: not e.activo, 20)
    estado = e.estado()
    assert "pasos" in estado["por_que_paro"]
    assert estado["recorrido_cm"] > 300
    assert estado["obstaculos_esquivados"] > 0
    assert not cuerpo._choque
    assert cuerpo.callado is False  # al terminar vuelve a anunciar sus movimientos
    o = cuerpo.odometria
    assert 0 < o.x < 400 and 0 < o.y < 300  # sigue dentro de la habitación


def test_para_cuando_se_lo_piden_y_no_anuncia_cada_paso():
    cuerpo = CuerpoLento()
    e = explorador(cuerpo)
    e.iniciar()
    assert esperar(lambda: len(cuerpo.callado_al_mover) >= 3)
    assert e.detener() is True
    assert not e.activo and cuerpo.detenciones >= 1
    assert e.estado()["por_que_paro"] == "me pidieron parar"
    assert all(cuerpo.callado_al_mover) and cuerpo.callado is False
    assert cuerpo.luces[0] == "verde" and cuerpo.luces[-1] == "apagada"
    assert e.detener() is False  # ya no estaba explorando


def test_sin_sensor_de_distancia_no_arranca():
    cuerpo = CuerpoLento(sensores_extra={"tacto_presionado": False, "bateria_pct": 90})
    with pytest.raises(ErrorRobot, match="sensor de distancia"):
        explorador(cuerpo).iniciar()


def test_con_poca_bateria_no_arranca_y_si_se_descarga_para_y_avisa():
    with pytest.raises(ErrorRobot, match="batería"):
        explorador(CuerpoLento(bateria=5)).iniciar()
    cuerpo, dichos = CuerpoLento(bateria=50), []
    e = explorador(cuerpo, decir=dichos.append)
    e.iniciar()
    assert esperar(lambda: len(cuerpo.callado_al_mover) >= 2)
    cuerpo.bateria = 10
    assert esperar(lambda: not e.activo)
    assert "batería" in e.estado()["por_que_paro"]
    assert dichos and "batería" in dichos[0]


def test_si_esta_encerrado_se_rinde():
    cuerpo, dichos = CuerpoLento(distancia=5), []
    e = explorador(cuerpo, decir=dichos.append)
    e.iniciar()
    assert esperar(lambda: not e.activo)
    assert "encerrado" in e.estado()["por_que_paro"]
    assert cuerpo.callado_al_mover == []  # nunca avanzó contra la pared
    assert dichos


def test_para_solo_despues_del_tiempo_maximo():
    ahora = [0.0]
    cuerpo = CuerpoLento()
    e = Explorador(cuerpo, ConfigExplorar(max_minutos=1), registro=lambda *_: None,
                   reloj=lambda: ahora[0])
    e.iniciar()
    assert esperar(lambda: len(cuerpo.callado_al_mover) >= 2)
    ahora[0] = 61
    assert esperar(lambda: not e.activo)
    assert "minutos" in e.estado()["por_que_paro"]


def test_entiende_las_ordenes_de_explorar():
    for frase in ("explora la casa", "Explora", "date una vuelta por la casa", "anda solo",
                  "ponte a explorar", "camina sola por el cuarto", "recorre la casa"):
        assert interpretar(frase) == ("explorar", None), frase
    for frase in ("deja de explorar", "ya deja de andar solo", "para de explorar"):
        assert interpretar(frase) == ("dejar_explorar", None), frase
    for frase in ("anda", "camina", "explora el tema de los impuestos"):
        assert interpretar(frase) is None, frase


def test_comandos_locales_empiezan_y_paran_sin_claude():
    cuerpo = CuerpoLento()
    e = explorador(cuerpo)
    comandos = ComandosLocales(explorador=e)
    assert "explorar" in comandos.atender("explora la casa")
    assert e.activo
    assert "Ya estoy explorando" in comandos.atender("explora la casa")
    assert comandos.atender("deja de explorar") == "Listo, dejo de explorar."
    assert not e.activo
    assert comandos.atender("deja de explorar") == "No estaba explorando."
    assert ComandosLocales().atender("explora la casa") is None  # sin explorador, va a Claude


class Celular:
    def __init__(self):
        self.emocion, self.frases, self.al_recibir_voz = "neutral", [], None

    def decir(self, texto):
        self.frases.append(texto)

    def poner_actividad(self, estado, detalle=""):
        pass

    def mostrar_oido(self, texto):
        pass


class Transcriptor:
    def transcribir(self, wav):
        return wav.decode()


def test_decir_para_detiene_la_exploracion():
    cfg = Config()
    cfg.nombre = "Robot"
    cuerpo, celular = CuerpoLento(), Celular()
    e = explorador(cuerpo)
    a = Asistente(cfg, cuerpo, celular, Transcriptor(), object(), lambda *_: None,
                  explorador=e)
    a.iniciar()
    celular.al_recibir_voz(b"Robot, explora la casa", False)
    assert esperar(lambda: e.activo)
    celular.al_recibir_voz("¡Para!".encode(), False)
    assert esperar(lambda: not e.activo)
    assert esperar(lambda: "Me detengo." in celular.frases)
    a.detener()


def test_herramienta_explorar_y_mover_a_mano_la_detiene():
    async def prueba():
        cuerpo = CuerpoSimulado()
        e = explorador(cuerpo, max_pasos=100000)
        async with Client(crear_servidor(cuerpo, explorador=e)) as cliente:
            assert "explorar" in {h.name for h in (await cliente.list_tools()).tools}
            r = await cliente.call_tool("explorar", {"activar": True})
            assert not r.is_error and r.structured_content["explorando"] is True
            r = await cliente.call_tool("girar", {"grados": 10})
            assert not r.is_error and not e.activo
            r = await cliente.call_tool("explorar", {"activar": True})
            assert r.structured_content["explorando"] is True
            r = await cliente.call_tool("explorar", {"activar": False})
            assert r.structured_content["explorando"] is False
            assert r.structured_content["por_que_paro"] == "me pidieron parar"

    anyio.run(prueba)
