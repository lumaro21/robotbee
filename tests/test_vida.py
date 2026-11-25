"""Personas, mensajes, lista de compras, concurso, karaoke, aburrirse y reaccionar a sonidos."""
import json
import random
import urllib.error
import urllib.request
from datetime import date

import pytest

from robot.comandos import ComandosLocales, interpretar
from robot.compras import Compras, interpretar as compra, separar
from robot.concurso import Concurso, ErrorConcurso
from robot.config import ConfigVida
from robot.personas import ErrorPersonas, Personas, saludo_con_notas
from robot.vida import PROPUESTAS, Vida
from robot.vision.vigia import Vigia


class Caras:
    def __init__(self, vistas=()):
        self.vistas = list(vistas)

    def conocidas(self):
        return {"Lu": 3, "Ana María": 2}

    def reconocer(self, jpeg, con_posicion=False):
        return [{"nombre": n} for n in self.vistas]


# --- Personas: notas para preguntar después y mensajes ----------------------------------------

def test_anota_y_saluda_preguntando(tmp_path):
    p = Personas(tmp_path / "p.json", caras=Caras(), hoy=lambda: date(2026, 11, 25))
    p.anotar("lu", "Tenía examen de matemáticas el lunes")
    assert p.notas("Lu") == ["Tenía examen de matemáticas el lunes (anotado el 2026-11-25)"]
    assert "matemáticas" in saludo_con_notas("Lu", p.notas("Lu"))
    p.ya_pregunte("Lu")
    assert p.notas("Lu") == []
    # Se guarda en el archivo
    p.anotar("Ana", "Iba al médico el martes")
    otra = Personas(tmp_path / "p.json", caras=Caras(), hoy=lambda: date(2026, 11, 25))
    assert otra.notas("Ana María")


def test_las_notas_viejas_no_se_preguntan(tmp_path):
    hoy = [date(2026, 11, 1)]
    p = Personas(tmp_path / "p.json", caras=Caras(), hoy=lambda: hoy[0])
    p.anotar("Lu", "Tenía un partido")
    hoy[0] = date(2026, 11, 25)
    assert p.notas("Lu") == []


def test_mensajes_se_entregan_una_vez(tmp_path):
    p = Personas(tmp_path / "p.json", caras=Caras())
    p.dejar_mensaje("ana", "la comida está en la nevera", de="Lu")
    p.dejar_mensaje("Ana María", "llamó la abuela")
    assert p.entregar("Ana María") == [
        "¡Ana María! Lu te dejó un mensaje: la comida está en la nevera",
        "Te dejaron otro mensaje: llamó la abuela"]
    assert p.entregar("Ana María") == []
    with pytest.raises(ErrorPersonas, match="No conozco la cara de Pedro"):
        p.dejar_mensaje("Pedro", "hola")


def test_el_vigia_entrega_mensajes_y_saluda_a_su_manera():
    class Celular:
        def __init__(self):
            self.n = 0

        def foto_mas_nueva(self, despues):
            self.n += 1
            return b"jpeg", float(self.n)

    dichos, reloj = [], [100.0]
    v = Vigia(Celular(), Caras(["Lu", None]), decir=dichos.append, registro=lambda *_: None,
              reloj=lambda: reloj[0])
    reconocidos = []
    v.al_reconocer = reconocidos.append
    v.saludo_personal = lambda nombres: ["Lu"]  # Lu tenía algo anotado: la saluda Claude
    v.revisar()
    assert reconocidos == [["Lu"]]
    assert dichos == []  # el saludo de siempre no, para no repetir
    assert v.quien_esta() == ["Lu"] and v.alguien_cerca(10)
    reloj[0] += 500
    assert v.quien_esta() == [] and not v.alguien_cerca(60)


# --- Lista de compras ------------------------------------------------------------------------

def test_entiende_la_lista_de_compras():
    assert compra("Agrega leche, pan y dos libras de arroz a la lista") == \
        ("agregar", ["leche", "pan", "dos libras de arroz"])
    assert compra("anota los huevos en la lista del mercado") == ("agregar", ["huevos"])
    assert compra("quita el pan de la lista de compras") == ("quitar", ["pan"])
    assert compra("¿Qué hay en la lista?") == ("ver", [])
    assert compra("qué tengo que comprar") == ("ver", [])
    assert compra("mándame la lista por WhatsApp") == ("enviar", [])
    assert compra("borra la lista") == ("borrar", [])
    assert compra("pon música de Shakira") is None
    assert separar("la leche e higos") == ["leche", "higos"]


def test_la_lista_por_voz_y_por_whatsapp(tmp_path):
    enviados = []

    class WhatsApp:
        def enviar(self, numero, texto):
            enviados.append((numero, texto))

    c = Compras(tmp_path / "c.json", WhatsApp(), "3001234567", registro=lambda *_: None)
    comandos = ComandosLocales(compras=c)
    assert comandos.atender("agrega leche y pan a la lista") == "Listo, anoté leche y pan."
    assert comandos.atender("agrega leche a la lista") == "Leche ya estaba en la lista."
    assert comandos.atender("qué hay en la lista") == "En la lista hay 2 cosas: leche y pan."
    assert comandos.atender("quita el pan de la lista") == "Listo, quité pan."
    assert comandos.atender("mándame la lista").startswith("Te mando la lista por WhatsApp: 1 cosa")
    import time
    limite = time.monotonic() + 3
    while not enviados and time.monotonic() < limite:
        time.sleep(0.01)
    assert enviados == [("3001234567", "🛒 Lista de compras:\n• leche")]
    assert json.loads((tmp_path / "c.json").read_text(encoding="utf-8")) == ["leche"]
    assert comandos.atender("borra la lista") == "Listo, borré la lista de compras."
    assert Compras(tmp_path / "c.json").enviar() == "La lista de compras está vacía."


def test_sin_numero_dice_donde_ponerlo(tmp_path):
    c = Compras(tmp_path / "c.json", whatsapp=object(), telefono="")
    c.agregar(["café"])
    assert "robot.toml" in c.enviar()


# --- Concurso ----------------------------------------------------------------------------------

def test_concurso_lleva_los_puntos_y_los_muestra():
    class Celular:
        marcador = None

    cel = Celular()
    c = Concurso(cel)
    c.empezar(["lu", "Ana"], "Trivia")
    c.punto("Lu")
    c.punto("lu", 2)
    c.punto("Pedro")  # se unió a la mitad
    assert cel.marcador == {"titulo": "Trivia", "jugadores": [
        {"nombre": "Lu", "puntos": 3}, {"nombre": "Ana", "puntos": 0},
        {"nombre": "Pedro", "puntos": 1}]}
    assert c.marcador()["va_ganando"] == ["Lu"]
    final = c.terminar()
    assert final["ganadores"] == ["Lu"] and cel.marcador is None
    with pytest.raises(ErrorConcurso):
        c.punto("Lu")


# --- Karaoke -----------------------------------------------------------------------------------

def test_karaoke_pone_la_cancion_y_los_ojos_bailan():
    class Musica:
        actual = None

        def poner(self, busqueda, mezcla=True):
            self.actual = busqueda
            return {"sonando": busqueda}

        def controlar(self, accion):
            pass

    class Celular:
        minutos = None

        def poner_karaoke(self, minutos):
            self.minutos = minutos

    m, cel = Musica(), Celular()
    comandos = ComandosLocales(m, celular=cel, minutos_karaoke=8)
    assert interpretar("Karaoke de Soda Stereo") == ("karaoke", "soda stereo")
    assert interpretar("cantemos la bamba") == ("karaoke", "la bamba")
    assert comandos.atender("karaoke de la bamba").startswith("¡A cantar!")
    assert m.actual == "la bamba karaoke con letra" and cel.minutos == 8
    comandos.atender("pausa la música")
    assert cel.minutos == 0


# --- Aburrirse y sonidos -----------------------------------------------------------------------

class Cuerpo:
    def __init__(self):
        self.emociones, self.giros, self.pitidos = [], [], []

    def expresar(self, e):
        self.emociones.append(e)

    def girar(self, g, v=30):
        self.giros.append(g)

    def pitar(self, f, ms=200):
        self.pitidos.append(f)


def vida(**kw):
    reloj = kw.pop("reloj", [0.0])
    dichos = []
    v = Vida(kw.pop("cuerpo", Cuerpo()), dichos.append, kw.pop("cfg", ConfigVida(aburrirse_min=10)),
             registro=lambda *_: None, azar=random.Random(2), reloj=lambda: reloj[0],
             hora=kw.pop("hora", lambda: 15), **kw)
    return v, dichos, reloj


def test_se_aburre_si_nadie_le_habla_y_hay_alguien():
    cerca = [True]
    v, dichos, reloj = vida(alguien_cerca=lambda s: cerca[0])
    assert v.revisar() is None  # recién empieza
    reloj[0] += 11 * 60
    assert v.revisar() in ("mirar", "suspirar", "proponer")
    reloj[0] += 11 * 60
    assert v.revisar() is None  # nadie le hizo caso: ahora espera el doble
    reloj[0] += 10 * 60
    assert v.revisar() is not None
    v.hubo_interaccion()
    reloj[0] += 9 * 60
    assert v.revisar() is None
    cerca[0] = False
    reloj[0] += 60 * 60
    assert v.revisar() is None  # no le habla a una pieza vacía


def test_de_noche_ocupado_o_en_pausa_no_se_aburre():
    for kw in ({"hora": lambda: 23}, {"ocupado": lambda: True}, {"pausado": lambda: True},
               {"cfg": ConfigVida(aburrirse_min=0)}):
        v, dichos, reloj = vida(**kw)
        reloj[0] += 3 * 3600
        assert v.revisar() is None


def test_propone_juegos():
    v, dichos, reloj = vida(azar=None) if False else vida()
    v.azar = random.Random(0)
    hechos = set()
    for _ in range(12):
        reloj[0] += 10 * 3600
        hechos.add(v.revisar())
    assert "proponer" in hechos and any(d in PROPUESTAS for d in dichos)


def test_aplausos_y_golpes():
    cuerpo = Cuerpo()
    v, dichos, reloj = vida(cuerpo=cuerpo)
    assert v.al_sonido("aplausos") == "baile"
    assert cuerpo.giros and cuerpo.pitidos and cuerpo.emociones[0] == "feliz"
    assert v.al_sonido("aplausos") is None  # no otra vez enseguida
    assert v.al_sonido("golpe") == "susto" and "sorprendido" in cuerpo.emociones
    reloj[0] += 61
    assert v.al_sonido("aplausos") == "baile"
    sin, _, _ = vida(cfg=ConfigVida(reaccionar_sonidos=False))
    assert sin.al_sonido("golpe") is None


def test_el_iphone_avisa_los_sonidos():
    from robot.celular.servidor import Celular
    from robot.config import ConfigCelular
    c = Celular(ConfigCelular(), nombre="Robot", https=False, host="127.0.0.1")
    oidos = []
    c.al_sonido = oidos.append
    c.reaccionar_sonidos = True
    url = c.iniciar()
    token = url.split("t=")[1]
    puerto = url.split(":")[2].split("/")[0]
    try:
        assert c.config_pagina()["sonidos"] is True
        c.marcador = {"titulo": "X", "jugadores": []}
        c.poner_karaoke(1)
        datos = c.config_pagina()
        assert datos["karaoke"] is True and datos["marcador"]["titulo"] == "X"
        for tipo in ("aplausos", "golpe"):
            pedido = urllib.request.Request(f"http://127.0.0.1:{puerto}/sonido?t={token}&tipo={tipo}",
                                            data=b"", method="POST")
            urllib.request.urlopen(pedido, timeout=5).close()
        assert oidos == ["aplausos", "golpe"]
        malo = urllib.request.Request(f"http://127.0.0.1:{puerto}/sonido?t={token}&tipo=grito",
                                      data=b"", method="POST")
        with pytest.raises(urllib.error.HTTPError):
            urllib.request.urlopen(malo, timeout=5)
    finally:
        c.detener()


def test_el_cerebro_sabe_a_quien_ve():
    from tests.test_conversacion import ClienteEnVivo, Servidor
    from robot.cerebro import Cerebro
    cliente = ClienteEnVivo()
    c = Cerebro(Servidor(), "Robot", cliente=cliente, registro=lambda *_: None)
    c.quien_esta = lambda: ["Lu"]
    c.responder("hola", al_frase=lambda f: None)
    assert "[Ves a: Lu]" in cliente.pedidos[0]["messages"][0]["content"]


def test_robot_toml_con_las_secciones_nuevas(tmp_path):
    from robot.config import ConfigCompras, ConfigKaraoke, cargar_config
    ruta = tmp_path / "robot.toml"
    ruta.write_text('[vida]\naburrirse_min = 0\n[compras]\ntelefono = "300"\n'
                    "[karaoke]\nminutos = 3\n", encoding="utf-8")
    cfg = cargar_config(ruta)
    assert isinstance(cfg.vida, ConfigVida) and cfg.vida.aburrirse_min == 0
    assert cfg.compras == ConfigCompras("300") and cfg.karaoke == ConfigKaraoke(3)
