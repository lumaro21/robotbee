"""Juegos: escondidas, estatuas, Simón dice y baile (los maneja el PC, sin Claude)."""
import random
import time

import anyio
import numpy as np
from mcp import Client

from robot.comandos import ComandosLocales, interpretar
from robot.cuerpo.simulado import CuerpoSimulado
from robot.juegos import Juegos, orden_de_simon
from robot.servidor_mcp import crear_servidor

from tests.test_buscar import CarasEnLaHabitacion, CelularFalso, buscador


def esperar(condicion, segundos=20.0):
    limite = time.monotonic() + segundos
    while time.monotonic() < limite:
        if condicion():
            return True
        time.sleep(0.01)
    return False


class Reloj:
    """Tiempo de mentira: esperar no tarda nada."""
    def __init__(self):
        self.t = 0.0

    def __call__(self):
        return self.t

    def esperar(self, s):
        self.t += s
        return False


class CelularDeJuego(CelularFalso):
    """Fotos para las estatuas: quietas o con alguien moviéndose."""
    def __init__(self, reloj, se_mueven=()):
        super().__init__()
        self.reloj, self.se_mueven, self.dichas, self.n = reloj, list(se_mueven), [], 0
        self.ronda = -1

    def decir(self, texto):
        self.dichas.append(texto)
        if texto == "¡Estatuas!":
            self.ronda += 1
        return len(self.dichas)

    def esperar_dicho(self, n, timeout_s):
        return True

    def foto_nueva(self, timeout_s=4.0):
        self.reloj.t += 0.5
        self.n += 1
        foto = np.full((48, 64), 100.0, np.float32)
        if 0 <= self.ronda < len(self.se_mueven) and self.se_mueven[self.ronda]:
            x = (self.n * 9) % 40
            foto[10:40, x:x + 20] = 200.0  # alguien que se mueve de un lado a otro
        return foto


class MusicaFalsa:
    def __init__(self):
        self.actual, self.acciones = None, []

    def poner(self, busqueda, mezcla=True):
        self.actual = busqueda
        self.acciones.append("poner")

    def controlar(self, accion):
        self.acciones.append(accion)


def detector():
    from robot.vision.movimiento import DetectorMovimiento
    return DetectorMovimiento(calentamiento=2, adaptacion=0.02)


def juegos(cuerpo=None, **kw):
    reloj = kw.pop("reloj", Reloj())
    return Juegos(cuerpo or CuerpoSimulado(), kw.pop("decir", lambda t: None),
                  registro=lambda *_: None, azar=random.Random(1), reloj=reloj,
                  esperar=reloj.esperar, **kw)


# --- Simón dice -----------------------------------------------------------------------

def test_entiende_las_ordenes_de_simon():
    assert orden_de_simon("Simón dice gira a la izquierda.") == (True, "izquierda", None)
    assert orden_de_simon("simon dice pon cara triste") == (True, "cara", "triste")
    assert orden_de_simon("avanza") == (False, "avanzar", None)
    assert orden_de_simon("Simón dice vuela") == (True, None, None)
    assert orden_de_simon("qué hora es") == (False, None, None)


def test_simon_dice_solo_obedece_con_simon_dice():
    cuerpo = CuerpoSimulado()
    j = juegos(cuerpo)
    comandos = ComandosLocales(juegos=j)
    assert "Simón dice" in comandos.atender("juguemos Simón dice")
    rumbo = cuerpo.odometria.rumbo
    respuesta = comandos.atender("gira")  # sin "Simón dice": no se mueve y se burla
    assert "Simón dice" in respuesta and cuerpo.odometria.rumbo == rumbo
    assert comandos.atender("Simón dice gira") in ("¡Listo!", "¡Hecho!", "¡Ahí está!", "¡Fácil!")
    assert abs(((cuerpo.odometria.rumbo - rumbo) + 180) % 360 - 180 - 90) < 5
    comandos.atender("Simón dice pon cara de sorprendido")
    assert cuerpo.emocion == "sorprendido"
    assert comandos.atender("qué hora es").startswith(("Son", "Es"))  # lo demás sigue igual
    assert comandos.atender("ya no juguemos").startswith("Listo, se acabó")
    assert comandos.atender("gira") is None  # sin juego, "gira" es para Claude


def test_simon_se_acaba_solo_si_nadie_juega():
    reloj = Reloj()
    j = juegos(reloj=reloj)
    j.jugar("simon")
    assert j.simon_activo
    reloj.t += 11 * 60
    assert not j.simon_activo and j.simon("Simón dice gira") is None


# --- Escondidas ------------------------------------------------------------------------

def test_escondidas_cuenta_y_busca():
    cuerpo = CuerpoSimulado()
    dichos = []
    b = buscador(cuerpo, CelularFalso(), CarasEnLaHabitacion(cuerpo, 340, 50, nombre=None),
                 decir=dichos.append, max_pasos=300)
    j = juegos(cuerpo, decir=dichos.append, buscador=b)
    assert "escondidas" in j.jugar("escondidas")
    assert esperar(lambda: not j.activo)
    assert j.resultado == "encontrado"
    assert any("veinte" in d for d in dichos)
    assert dichos[-1] == "¡Te encontré! ¡Gané las escondidas!"
    assert b.frases_juego is None  # buscar normal vuelve a decir lo de siempre


def test_escondidas_sin_camara_lo_dice():
    j = juegos()
    try:
        j.jugar("escondidas")
    except Exception as e:
        assert "cámara" in str(e)
    else:
        raise AssertionError("debió avisar que no hay cámara")


# --- Estatuas ---------------------------------------------------------------------------

def test_estatuas_ve_quien_se_mueve():
    reloj = Reloj()
    celular = CelularDeJuego(reloj, se_mueven=[False, True, False, True, False])
    musica = MusicaFalsa()
    j = juegos(reloj=reloj, decir=celular.decir, celular=celular, musica=musica,
               detector=detector)
    j.jugar("estatuas")
    assert esperar(lambda: not j.activo)
    assert j.resultado == "pillados 2", celular.dichas
    assert celular.dichas.count("¡Estatuas!") == 5
    assert musica.acciones[0] == "poner" and "pausar" in musica.acciones
    assert "los pillé moviéndose en 2" in celular.dichas[-1]


def test_para_termina_el_juego():
    celular = CelularDeJuego(Reloj())
    j = Juegos(CuerpoSimulado(), celular.decir, registro=lambda *_: None, celular=celular,
               musica=MusicaFalsa(), detector=detector)  # tiempo real: queda con la música
    j.jugar("estatuas")
    assert j.activo
    assert j.detener() is True
    assert not j.activo and j.juego is None


# --- Baile y voz ----------------------------------------------------------------------------

class CelularQueBaila:
    def __init__(self):
        self.bailando, self.veces, self.dichas = False, [], []

    def poner_baile(self, si):
        self.bailando = si
        self.veces.append(si)

    def decir(self, texto):
        self.dichas.append(texto)


def test_baila_con_melodia_y_callado_hasta_que_le_dicen_para():
    cuerpo = CuerpoSimulado()
    pitidos = []
    cuerpo.pitar = lambda f=880, ms=200: pitidos.append(f)
    celular = CelularQueBaila()
    j = juegos(cuerpo, celular=celular, decir=celular.decir)
    comandos = ComandosLocales(juegos=j)
    assert comandos.atender("baila") == "¡A bailar! Dime «para» cuando quieras que pare."
    assert esperar(lambda: celular.bailando)  # melodía y notas en la cara
    time.sleep(0.3)
    from robot.melodias import BAILE
    assert j.activo and cuerpo.callado  # el brick no narra lo que hace
    assert cuerpo.melodia_sonando == BAILE  # la melodía suena en el cuerpo
    assert pitidos == []  # con la melodía sonando, el brick no pita encima
    assert comandos.atender("ya no bailes").startswith("Listo")
    assert not j.activo and j.resultado == "parado"
    assert celular.bailando is False and cuerpo.callado is False
    assert cuerpo.melodia_sonando is None  # se calló


def test_baila_un_rato_y_se_cansa():
    cuerpo = CuerpoSimulado()
    reloj = Reloj()

    def girar(grados, velocidad=30, _girar=cuerpo.girar):
        reloj.t += 20  # cada paso de baile "tarda" un rato
        return _girar(grados, velocidad)

    cuerpo.girar = girar
    j = juegos(cuerpo, reloj=reloj)
    j.jugar("baile")
    assert esperar(lambda: not j.activo)
    assert j.resultado == "listo" and reloj.t >= 5 * 60


def test_frases_para_jugar():
    assert interpretar("Juguemos a las escondidas") == ("jugar", "escondidas")
    assert interpretar("vamos a jugar congelados") == ("jugar", "estatuas")
    assert interpretar("juguemos Simón dice") == ("jugar", "simon")
    assert interpretar("se acabó el juego") == ("dejar_jugar", None)
    assert interpretar("juguemos adivinanzas") is None  # esas las juega Claude


def test_herramienta_jugar():
    cuerpo = CuerpoSimulado()
    j = juegos(cuerpo)
    servidor = crear_servidor(cuerpo, juegos=j)

    async def probar():
        async with Client(servidor) as c:
            r = await c.call_tool("jugar", {"juego": "simon"})
            assert "Simón dice" in r.content[0].text
            r = await c.call_tool("jugar", {"juego": "terminar"})
            assert r.content[0].text == "Juego terminado."

    anyio.run(probar)


# --- Juegos en la pantalla del iPhone ----------------------------------------------------------

class CelularConPantalla:
    def __init__(self):
        self.dichas, self.juego_en_pantalla, self.abiertos, self.al_juego = [], None, [], None

    def decir(self, texto):
        self.dichas.append(texto)
        return len(self.dichas)

    def abrir_juego(self, juego):
        self.abiertos.append(juego)
        self.juego_en_pantalla = juego


def test_abre_triqui_por_voz_y_no_repite_la_presentacion():
    cuerpo, celular, reloj = CuerpoSimulado(), CelularConPantalla(), Reloj()
    j = juegos(cuerpo, decir=celular.decir, celular=celular, reloj=reloj)
    comandos = ComandosLocales(juegos=j)
    assert comandos.atender("juguemos triqui") == "¡Juguemos triqui! Tú eres la X y empiezas."
    assert celular.abiertos == ["triqui"] and j.activo
    celular.al_juego({"juego": "triqui", "evento": "empezar"})  # la página avisa que abrió
    assert celular.dichas == []  # la presentación ya la dijo el comando
    reloj.t += 60
    celular.al_juego({"juego": "triqui", "evento": "empezar"})  # "otra vez", tocando
    assert celular.dichas == ["¡Juguemos triqui! Tú eres la X y empiezas."]


def test_el_robot_celebra_y_comenta_el_final():
    cuerpo, celular = CuerpoSimulado(), CelularConPantalla()
    j = juegos(cuerpo, decir=celular.decir, celular=celular)
    celular.al_juego({"juego": "triqui", "evento": "fin", "resultado": "perdi"})
    assert cuerpo.emocion == "feliz" and "gané" in celular.dichas[-1].lower()
    celular.al_juego({"juego": "ahorcado", "evento": "fin", "resultado": "gane",
                      "detalle": "JIRAFA"})
    assert celular.dichas[-1] == "¡Adivinaste! Era jirafa."
    assert cuerpo.emocion == "sorprendido"
    celular.al_juego({"juego": "abeja", "evento": "fin", "resultado": "gane", "puntos": 1})
    assert celular.dichas[-1] == "¡Atrapaste la abeja 1 vez!"
    celular.al_juego({"juego": "memoria", "evento": "fin", "resultado": "gane", "intentos": 10})
    assert celular.dichas[-1] == "¡Encontraste todas las parejas en 10 intentos! ¡Qué memoria!"
    celular.al_juego({"juego": "colores", "evento": "fin", "resultado": "gane", "puntos": 5,
                      "record": True})
    assert celular.dichas[-1] == "¡Llegaste al nivel 5! ¡Es tu nuevo récord!"
    celular.al_juego({"juego": "otro", "evento": "fin", "resultado": "gane"})  # no es suyo
    assert len(celular.dichas) == 5


def test_ya_no_juguemos_cierra_la_pantalla_pero_para_no():
    celular = CelularConPantalla()
    j = juegos(celular=celular)
    j.jugar("ahorcado")
    assert j.detener(pantalla=False) is False  # «¡para!»: es para los motores
    assert celular.juego_en_pantalla == "ahorcado"
    assert ComandosLocales(juegos=j).atender("se acabó el juego").startswith("Listo")
    assert celular.juego_en_pantalla is None and celular.abiertos[-1] is None


def test_frases_para_los_juegos_de_pantalla():
    assert interpretar("juguemos triqui") == ("jugar", "triqui")
    assert interpretar("Juguemos tres en raya") == ("jugar", "triqui")
    assert interpretar("vamos a jugar al ahorcado") == ("jugar", "ahorcado")
    assert interpretar("juguemos piedra, papel o tijera") == ("jugar", "ppt")
    assert interpretar("juguemos memoria") == ("jugar", "memoria")
    assert interpretar("juguemos a atrapa la abeja") == ("jugar", "abeja")
    assert interpretar("juguemos Simón de colores") == ("jugar", "colores")
    assert interpretar("juguemos simón dice") == ("jugar", "simon")


def test_la_pagina_abre_juegos_y_cuenta_como_van():
    import json
    import urllib.request

    from robot.celular.servidor import Celular as CelularDeVerdad
    from robot.config import ConfigCelular
    c = CelularDeVerdad(ConfigCelular(), nombre="Robot", https=False, host="127.0.0.1")
    eventos = []
    c.al_juego = eventos.append
    url = c.iniciar()
    token = url.split("t=")[1]
    puerto = url.split(":")[2].split("/")[0]
    try:
        c.abrir_juego("triqui")
        assert c.config_pagina()["pantalla"] == {"id": 1, "juego": "triqui"}
        datos = json.dumps({"juego": "triqui", "evento": "fin", "resultado": "gane"}).encode()
        pedido = urllib.request.Request(f"http://127.0.0.1:{puerto}/juego?t={token}", data=datos,
                                        method="POST", headers={"Content-Type": "application/json"})
        with urllib.request.urlopen(pedido, timeout=5) as r:
            assert json.loads(r.read()) == {"ok": True}
        assert eventos == [{"juego": "triqui", "evento": "fin", "resultado": "gane"}]
        datos = json.dumps({"juego": "triqui", "evento": "cerrar"}).encode()
        pedido = urllib.request.Request(f"http://127.0.0.1:{puerto}/juego?t={token}", data=datos,
                                        method="POST")
        urllib.request.urlopen(pedido, timeout=5).close()
        assert c.juego_en_pantalla is None
        malo = urllib.request.Request(f"http://127.0.0.1:{puerto}/juego?t=malo", data=datos,
                                      method="POST")
        try:
            urllib.request.urlopen(malo, timeout=5)
            raise AssertionError("sin el código no debe dejar")
        except urllib.error.HTTPError as e:
            assert e.code == 403
    finally:
        c.detener()
