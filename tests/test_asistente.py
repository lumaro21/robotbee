"""Prueba la cadena oír -> entender -> pensar -> responder con piezas falsas."""
import time

from robot.asistente import Asistente
from robot.config import Config


class Transcriptor:
    def transcribir(self, wav):
        return wav.decode()  # en la prueba, el "audio" ya es el texto


class Cerebro:
    def __init__(self):
        self.pedidos = []

    def responder(self, texto):
        self.pedidos.append(texto)
        return f"Respuesta a: {texto}"


class Celular:
    def __init__(self):
        self.emocion = "neutral"
        self.frases = []
        self.actividades = []
        self.oidos = []
        self.al_recibir_voz = None

    def decir(self, texto):
        self.frases.append(texto)

    def poner_actividad(self, estado, detalle=""):
        self.actividades.append((estado, detalle))

    def mostrar_oido(self, texto):
        self.oidos.append(texto)


class Cuerpo:
    def __init__(self):
        self.detenido = False
        self.pantalla = []
        self.emociones = []

    def mostrar_actividad(self, texto):
        self.pantalla.append(texto)

    def expresar(self, emocion):
        self.emociones.append(emocion)

    def detener(self):
        self.detenido = True


def armar():
    cfg = Config()
    cfg.nombre = "Robot"
    piezas = Cuerpo(), Celular(), Cerebro()
    a = Asistente(cfg, piezas[0], piezas[1], Transcriptor(), piezas[2], registro=lambda *_: None)
    a.iniciar()
    return (a, *piezas)


def esperar(condicion, segundos=2.0):
    limite = time.monotonic() + segundos
    while time.monotonic() < limite:
        if condicion():
            return True
        time.sleep(0.01)
    return False


def test_responde_cuando_dicen_su_nombre():
    a, _, celular, cerebro = armar()
    celular.al_recibir_voz(b"Oye Robot, cuentame un chiste", False)
    assert esperar(lambda: celular.frases)
    assert cerebro.pedidos == ["cuentame un chiste"]
    assert celular.frases == ["Respuesta a: cuentame un chiste"]
    a.detener()


def test_la_cara_muestra_entendiendo_pensando_y_lo_que_oyo():
    a, _, celular, _ = armar()
    celular.al_recibir_voz(b"Robot, cuentame un chiste", False)
    assert esperar(lambda: celular.frases)
    estados = [estado for estado, _ in celular.actividades]
    assert estados[0] == "transcribiendo" and "pensando" in estados and estados[-1] is None
    assert celular.oidos == ["Robot, cuentame un chiste"]
    celular.actividades.clear()
    a.activacion.cerrar()  # termina la conversación
    celular.al_recibir_voz(b"pasame la sal", False)  # no es para el robot: vuelve a esperar
    assert esperar(lambda: celular.actividades and celular.actividades[-1][0] is None)
    assert celular.oidos == ["Robot, cuentame un chiste"]
    a.detener()


def test_ignora_conversaciones_ajenas_y_sigue_la_propia():
    a, _, celular, cerebro = armar()
    celular.al_recibir_voz(b"pasame la sal", False)
    time.sleep(0.2)
    assert cerebro.pedidos == []
    celular.al_recibir_voz(b"Robot, hola", False)
    assert esperar(lambda: len(celular.frases) == 1)
    celular.al_recibir_voz(b"y como estas", False)  # sin nombre, pero en plena conversación
    assert esperar(lambda: len(celular.frases) == 2)
    assert cerebro.pedidos == ["hola", "y como estas"]
    a.detener()


def test_tocar_la_cara_no_necesita_nombre():
    a, _, celular, cerebro = armar()
    celular.al_recibir_voz(b"cuentame un chiste", True)
    assert esperar(lambda: celular.frases)
    assert cerebro.pedidos == ["cuentame un chiste"]
    a.detener()


def test_orden_de_parar_frena_sin_pasar_por_el_cerebro():
    a, cuerpo, celular, cerebro = armar()
    celular.al_recibir_voz("¡Para!".encode(), False)
    assert esperar(lambda: cuerpo.detenido)
    assert celular.frases == ["Me detengo."] and cerebro.pedidos == []
    a.detener()


def test_para_tambien_apaga_la_musica():
    from types import SimpleNamespace as N
    cfg = Config()
    cfg.nombre = "Robot"
    apagada = []
    musica = N(actual={"titulo": "x"}, detener=lambda: apagada.append(True))
    cuerpo, celular = Cuerpo(), Celular()
    a = Asistente(cfg, cuerpo, celular, Transcriptor(), Cerebro(), lambda *_: None, musica)
    a.iniciar()
    celular.al_recibir_voz("¡Alto ahí!".encode(), False)
    assert esperar(lambda: apagada) and cuerpo.detenido
    a.detener()


def test_solo_el_nombre():
    a, _, celular, cerebro = armar()
    celular.al_recibir_voz(b"Robot", False)
    assert esperar(lambda: celular.frases)
    from robot.frases import FRASES
    assert celular.frases[0] in FRASES["llamado"] and cerebro.pedidos == []
    a.detener()


def test_en_pausa_no_responde_y_al_volver_pide_el_nombre():
    a, _, celular, cerebro = armar()
    celular.al_recibir_voz(b"Robot, hola", False)
    assert esperar(lambda: celular.frases)
    assert a.activacion.revisar("y como estas") is not None  # conversación abierta
    a.activacion.abrir()
    celular.al_cambiar_pausa(True)
    assert a.activacion.revisar("y como estas") is None  # la pausa cierra la conversación
    celular.pausado = True
    celular.al_recibir_voz(b"Robot, cuentame un chiste", False)  # alcanzó a salir antes de pausar
    assert esperar(lambda: celular.actividades[-1][0] is None)
    time.sleep(0.1)
    assert cerebro.pedidos == ["hola"]
    a.detener()


def test_muestra_en_la_cara_lo_gastado_hoy():
    from types import SimpleNamespace as N
    a, _, celular, cerebro = armar()
    cerebro.gasto = N(hoy=lambda: {"usd": 0.07, "respuestas": 3})
    celular.al_recibir_voz(b"Robot, hola", False)
    assert esperar(lambda: getattr(celular, "gasto_hoy", None) == 0.07)
    a.detener()


class RecordatoriosFalsos:
    def __init__(self):
        self.sonando_ahora = False
        self.al_pedir = self.al_sonar = None

    def silenciar(self):
        habia, self.sonando_ahora = self.sonando_ahora, False
        return habia


def test_hablarle_apaga_la_alarma_y_los_pedidos_programados_llegan():
    cfg = Config()
    cfg.nombre = "Robot"
    cuerpo, celular, cerebro, rec = Cuerpo(), Celular(), Cerebro(), RecordatoriosFalsos()
    a = Asistente(cfg, cuerpo, celular, Transcriptor(), cerebro, lambda *_: None, None, rec)
    a.iniciar()
    rec.sonando_ahora = True
    celular.al_recibir_voz(b"ya voy, ya voy", False)
    assert esperar(lambda: not rec.sonando_ahora)
    rec.al_sonar()  # al sonar se le puede contestar sin decir su nombre
    celular.al_recibir_voz(b"pon salsa", False)
    assert esperar(lambda: cerebro.pedidos == ["pon salsa"])
    rec.al_pedir("Es la hora que programaste para esto: dame el resumen del día")
    assert esperar(lambda: len(cerebro.pedidos) == 2)
    a.detener()


def test_la_pantalla_del_cuerpo_muestra_lo_que_hace():
    a, cuerpo, celular, _ = armar()
    celular.al_recibir_voz(b"Robot, cuentame un chiste", False)
    assert esperar(lambda: celular.frases)
    assert cuerpo.pantalla[0] == "Entendiendo..." and "Pensando..." in cuerpo.pantalla
    assert cuerpo.pantalla[-1] == ""
    a._usando_herramienta("ver_agenda")
    assert cuerpo.pantalla[-1] == "Revisando tu agenda..."
    antes = len(cuerpo.pantalla)
    a._usando_herramienta("avanzar")  # al moverse, la flecha la pone el propio EV3
    assert len(cuerpo.pantalla) == antes
    celular.al_cambiar_pausa(True)
    celular.al_cambiar_pausa(False)
    assert cuerpo.emociones == ["dormido", "neutral"]
    a.detener()
