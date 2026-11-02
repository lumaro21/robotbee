"""Comandos que atiende el PC sin Claude, y la emoción dentro de la respuesta."""
import time
from datetime import datetime

import pytest

from robot.asistente import Asistente
from robot.cerebro import separar_emocion
from robot.comandos import ComandosLocales, fecha_hablada, hora_hablada, interpretar
from robot.config import Config
from tests.test_asistente import Celular, Cuerpo, Transcriptor, esperar


@pytest.mark.parametrize("frase, esperado", [
    ("Pon música de Soda Stereo", ("musica", "soda stereo")),
    ("ponme la canción de música ligera", ("musica", "musica ligera")),
    ("reproduce despacito", ("musica", "despacito")),
    ("quiero escuchar música de los ochenta", ("musica", "los ochenta")),
    ("Siguiente canción", ("controlar", "siguiente")), ("otra canción", ("controlar", "siguiente")),
    ("pausa la música", ("controlar", "pausar")), ("sigue con la música", ("controlar", "seguir")),
    ("sube el volumen", ("volumen", ("+", None))), ("bájale el volumen", ("volumen", ("-", None))),
    ("pon el volumen al 40", ("volumen", ("=", 40))), ("volumen al cincuenta", ("volumen", ("=", 50))),
    ("¿Qué hora es?", ("hora", None)), ("¿Qué día es hoy?", ("fecha", None)),
    ("Muchas gracias", ("gracias", None)), ("chao", ("adios", None)),
    # dudosos o de otro tipo: van a Claude
    ("pon soda stereo", None), ("pon una alarma a las 6", None), ("pon música y mándale un correo a Ana", None),
    ("cuéntame un chiste", None), ("confirmo", None), ("gracias, y ahora qué tengo en la agenda", None),
])
def test_interpretar(frase, esperado):
    assert interpretar(frase) == esperado


def test_hora_y_fecha_habladas():
    assert hora_hablada(datetime(2026, 11, 2, 15, 20)) == "Son las 3 y 20 de la tarde."
    assert hora_hablada(datetime(2026, 11, 2, 13, 0)) == "Es la una en punto de la tarde."
    assert hora_hablada(datetime(2026, 11, 2, 7, 30)) == "Son las 7 y media de la mañana."
    assert fecha_hablada(datetime(2026, 11, 2)) == "Hoy es lunes 2 de noviembre de 2026."


class MusicaFalsa:
    def __init__(self):
        self.actual, self.hechos = None, []

    def poner(self, busqueda, mezcla=True):
        self.actual = {"titulo": busqueda}
        self.hechos.append(("poner", busqueda))
        return {"sonando": "De Música Ligera", "canal": "Soda Stereo"}

    def controlar(self, accion):
        self.hechos.append(accion)


def test_musica_y_volumen_sin_claude():
    m, vol = MusicaFalsa(), [50]
    c = ComandosLocales(m, volumen=(lambda: vol[0], lambda v: vol.__setitem__(0, v) or v))
    assert c.atender("siguiente canción") == "No hay música sonando."
    assert c.atender("pon música de soda stereo") == "Pongo De Música Ligera, de Soda Stereo."
    assert c.atender("siguiente canción") == "¡La siguiente!"
    assert c.atender("sube el volumen") == "Volumen al 65 por ciento."
    assert c.atender("volumen al 100") == "Volumen al 100 por ciento."
    assert m.hechos == [("poner", "soda stereo"), "siguiente"]
    assert c.atender("cuéntame un chiste") is None
    assert ComandosLocales(None).atender("pon música de salsa") is None  # sin música: a Claude


def test_emocion_dentro_de_la_respuesta():
    assert separar_emocion("[feliz] ¡Qué buena noticia!") == ("feliz", "¡Qué buena noticia!")
    assert separar_emocion("[ Triste ]Lo siento mucho.") == ("triste", "Lo siento mucho.")
    assert separar_emocion("Hola, ¿cómo estás?") == (None, "Hola, ¿cómo estás?")
    assert separar_emocion("Mira [nota] esto") == (None, "Mira [nota] esto")


class CerebroConEmocion:
    def __init__(self):
        self.pedidos = []

    def responder(self, texto):
        self.pedidos.append(texto)
        return "[feliz] ¡Claro que sí!"


def test_el_asistente_atiende_local_y_quita_la_etiqueta():
    cfg = Config()
    cfg.nombre = "Robot"
    cuerpo, celular, cerebro = Cuerpo(), Celular(), CerebroConEmocion()
    a = Asistente(cfg, cuerpo, celular, Transcriptor(), cerebro, lambda *_: None)
    a.iniciar()
    celular.al_recibir_voz(b"Robot, que hora es", False)
    assert esperar(lambda: celular.frases)
    assert celular.frases[0].startswith(("Son las", "Es la")) and cerebro.pedidos == []
    celular.al_recibir_voz(b"Robot, me gane la loteria", False)
    assert esperar(lambda: len(celular.frases) == 2)
    assert celular.frases[1] == "¡Claro que sí!"  # sin la etiqueta [feliz]
    assert celular.emocion == "feliz" and "feliz" in cuerpo.emociones
    a._mostrar_emocion("triste", 0.05)
    time.sleep(0.3)
    assert celular.emocion == "neutral"  # vuelve sola a neutral
    a.detener()
