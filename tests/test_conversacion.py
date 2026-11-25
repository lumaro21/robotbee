"""Conversación más natural: filtrar ruido y conversaciones de fondo, hablar frase por frase
y callarse cuando lo interrumpen."""
import json
import time
import urllib.request

import numpy as np

from robot.asistente import Asistente
from robot.cerebro import Cerebro, soltar_frases
from robot.config import Config
from robot.voz.nivel import medir


def esperar(condicion, segundos=3.0):
    limite = time.monotonic() + segundos
    while time.monotonic() < limite:
        if condicion():
            return True
        time.sleep(0.01)
    return False


class Transcriptor:
    def transcribir(self, wav):
        return wav.decode()  # en la prueba, el "audio" ya es el texto


class Celular:
    def __init__(self):
        self.emocion, self.frases, self.al_recibir_voz = "neutral", [], None
        self.actividades = []

    def decir(self, texto):
        self.frases.append(texto)

    def poner_actividad(self, estado, detalle=""):
        self.actividades.append(estado)

    def mostrar_oido(self, texto):
        pass


class Cuerpo:
    def expresar(self, e):
        pass

    def mostrar_actividad(self, t):
        pass

    def detener(self):
        pass


class CerebroEnVivo:
    """Contesta frase por frase, como Claude en vivo."""
    def __init__(self, partes=("[feliz] ¡Hola!", "Hoy hace sol.", "Mañana llueve.")):
        self.partes, self.pedidos = list(partes), []
        self.antes_de_cada = None

    def responder(self, texto, al_frase=None, sin_nombre=False):
        self.pedidos.append((texto, sin_nombre))
        for p in self.partes:
            if self.antes_de_cada:
                self.antes_de_cada(p)
            if al_frase:
                al_frase(p)
        return " ".join(self.partes)


def armar(cerebro=None, niveles=None):
    cfg = Config()
    cfg.nombre = "Robot"
    celular, cerebro = Celular(), cerebro or CerebroEnVivo()
    a = Asistente(cfg, Cuerpo(), celular, Transcriptor(), cerebro, registro=lambda *_: None)
    # Qué tan fuerte "suena" cada frase de la prueba (en vez de medir audio de verdad)
    niveles = niveles or {}
    a._medir = lambda wav: {"voz_s": niveles.get(wav.decode(), (2.0, -22.0))[0],
                            "nivel_db": niveles.get(wav.decode(), (2.0, -22.0))[1]}
    a.iniciar()
    return a, celular, cerebro


# --- Frase por frase --------------------------------------------------------------------

def test_dice_cada_frase_apenas_llega_y_no_la_repite_al_final():
    a, celular, cerebro = armar()
    celular.al_recibir_voz(b"Robot, que tal el clima", False)
    assert esperar(lambda: len(celular.frases) == 3)
    time.sleep(0.1)
    assert celular.frases == ["¡Hola!", "Hoy hace sol.", "Mañana llueve."]
    assert celular.emocion == "feliz"
    a.detener()


def test_soltar_frases_espera_las_etiquetas_y_no_suelta_pedacitos():
    dichas, resto = [], ""
    for p in ["[ign", "orar]"]:
        resto = soltar_frases(resto + p, dichas.append)
    assert dichas == [] and resto == "[ignorar]"
    dichas, resto = [], ""
    for p in ["Sí. ", "Ya voy para allá. ", "Espera"]:
        resto = soltar_frases(resto + p, dichas.append)
    assert dichas == ["Sí. Ya voy para allá."] and resto == "Espera"


class Flujo:
    def __init__(self, pedazos, final):
        self.text_stream, self._final = iter(pedazos), final

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def get_final_message(self):
        return self._final


class ClienteEnVivo:
    def __init__(self):
        self.beta = self
        self.messages = self
        self.pedidos = []

    def stream(self, **pedido):
        self.pedidos.append(pedido)

        class Bloque:
            type, text = "text", "Hola, Lu querida. ¿Cómo estás hoy?"

        class Final:
            content, stop_reason, model, usage = [Bloque()], "end_turn", "x", None
        return Flujo(["Hola, ", "Lu querida. ¿Cómo", " estás hoy?"], Final())

    def create(self, **pedido):
        raise AssertionError("con al_frase debe ir en vivo")


class Servidor:
    async def list_tools(self):
        return []


def test_el_cerebro_en_vivo_y_marca_lo_oido_sin_nombre():
    cliente = ClienteEnVivo()
    c = Cerebro(Servidor(), "Robot", cliente=cliente, registro=lambda *_: None)
    dichas = []
    assert c.responder("hola", al_frase=dichas.append, sin_nombre=True) ==         "Hola, Lu querida. ¿Cómo estás hoy?"
    assert dichas == ["Hola, Lu querida.", "¿Cómo estás hoy?"]
    assert "Oído sin tu nombre" in cliente.pedidos[0]["messages"][0]["content"]


# --- Ruido y conversaciones de fondo ------------------------------------------------------

def test_sin_voz_real_no_hace_nada():
    a, celular, cerebro = armar(niveles={"Robot, hola": (0.1, -20.0)})
    celular.al_recibir_voz(b"Robot, hola", False)
    time.sleep(0.3)
    assert cerebro.pedidos == []
    a.detener()


def test_el_gracias_inventado_en_el_ruido_no_cuenta():
    a, celular, cerebro = armar(niveles={"Gracias.": (1.0, -35.0), "Robot, gracias": (1.0, -35.0)})
    a.activacion.abrir()  # en plena conversación
    celular.al_recibir_voz("Gracias.".encode(), False)
    time.sleep(0.3)
    assert cerebro.pedidos == []
    assert celular.frases == []
    celular.al_recibir_voz("Robot, gracias".encode(), False)  # con el nombre, sí
    assert esperar(lambda: celular.frases)  # (lo contesta el PC solo: "¡Con gusto!")
    a.detener()


def test_una_conversacion_de_fondo_bajita_no_cuenta_y_la_de_cerca_si():
    niveles = {"Robot, cuentame un chiste": (1.5, -20.0), "y entonces le dije": (2.0, -36.0),
               "y manana que": (1.5, -24.0)}
    a, celular, cerebro = armar(niveles=niveles)
    celular.al_recibir_voz(b"Robot, cuentame un chiste", False)
    assert esperar(lambda: len(cerebro.pedidos) == 1)
    celular.al_recibir_voz(b"y entonces le dije", False)  # alguien lejos, más bajito
    time.sleep(0.3)
    assert len(cerebro.pedidos) == 1
    celular.al_recibir_voz(b"y manana que", False)  # la misma persona, de cerca
    assert esperar(lambda: len(cerebro.pedidos) == 2)
    assert cerebro.pedidos[1] == ("y manana que", True)  # va marcado: sin el nombre
    a.detener()


def test_si_claude_dice_ignorar_no_habla():
    a, celular, cerebro = armar(cerebro=CerebroEnVivo(["[ignorar]"]))
    a.activacion.abrir()
    celular.al_recibir_voz(b"juan pasame la sal", False)
    assert esperar(lambda: cerebro.pedidos)
    time.sleep(0.2)
    assert celular.frases == []
    a.detener()


def test_medir_un_audio():
    t = np.arange(16000) / 16000
    fuerte = medir((0.3 * np.sin(2 * np.pi * 200 * t)).astype(np.float32), con_vad=False)
    bajito = medir((0.01 * np.sin(2 * np.pi * 200 * t)).astype(np.float32), con_vad=False)
    assert fuerte["nivel_db"] > bajito["nivel_db"] + 25


# --- Interrumpirlo ---------------------------------------------------------------------------

def test_al_interrumpirlo_se_calla_y_lo_siguiente_lleva_la_nota():
    cerebro = CerebroEnVivo(["Primero esto.", "Luego aquello.", "Y al final lo otro."])
    a, celular, _ = armar(cerebro=cerebro)

    def antes(parte):
        if parte == "Luego aquello.":
            a._interrumpido()  # alguien le habla encima justo aquí

    cerebro.antes_de_cada = antes
    celular.al_recibir_voz(b"Robot, cuentame algo", False)
    assert esperar(lambda: len(cerebro.pedidos) == 1)
    time.sleep(0.2)
    assert celular.frases == ["Primero esto."]  # lo demás ya no lo dice
    cerebro.antes_de_cada = None
    celular.al_recibir_voz(b"mejor dime la hora", True)  # lo que dijo al interrumpir
    assert esperar(lambda: len(cerebro.pedidos) == 2)
    texto, _ = cerebro.pedidos[1]
    assert texto.startswith("(Te interrumpieron mientras hablabas; alcanzaste a decir: "
                            "«Primero esto.».) mejor dime la hora")
    a.detener()


def test_el_iphone_avisa_la_interrupcion_y_se_borra_lo_pendiente():
    from robot.celular.servidor import Celular as CelularDeVerdad
    from robot.config import ConfigCelular
    c = CelularDeVerdad(ConfigCelular(), nombre="Robot", https=False, host="127.0.0.1")
    avisos = []
    c.al_interrumpir = lambda: avisos.append(1)
    url = c.iniciar()
    token = url.split("t=")[1]
    puerto = url.split(":")[2].split("/")[0]
    c.decir("Una frase que ya no hace falta.")
    try:
        pedido = urllib.request.Request(f"http://127.0.0.1:{puerto}/interrumpido?t={token}",
                                        data=b"", method="POST")
        with urllib.request.urlopen(pedido, timeout=5) as r:
            assert json.loads(r.read()) == {"ok": True}
        assert c.frases_desde(0) == [] and avisos == [1]
        assert c.config_pagina()["interrumpir"] is True
    finally:
        c.detener()
