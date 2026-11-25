"""Prueba el servidor del EV3 y el cuerpo por WiFi juntos, con HTTPS real y motores falsos."""
import io
import math
import threading
import time

import pytest

from robot.celular.certificado import asegurar_certificado
from robot.config import Config
from robot.cuerpo.base import ErrorRobot
from robot.cuerpo.ev3_red import CuerpoEV3Red
from robot.ev3_red import servidor_ev3 as srv
from robot.ev3_red.cliente import ClienteEV3

ACELERAR = 5  # los motores falsos giran 5 veces más rápido para que la prueba sea corta


class MotorFalso:
    driver = "lego-ev3-l-motor"

    def __init__(self, puerto):
        self.puerto, self.max_speed = puerto, 1050
        self._pos, self._objetivo, self._vel, self._t = 0.0, 0.0, 0.0, None
        self._candado = threading.Lock()

    def _actualizar(self):
        if self._t is None:
            return
        ahora = time.monotonic()
        paso, self._t = self._vel * (ahora - self._t), ahora
        falta = self._objetivo - self._pos
        if abs(falta) <= paso:
            self._pos, self._t = self._objetivo, None
        else:
            self._pos += math.copysign(paso, falta)

    @property
    def posicion(self):
        with self._candado:
            self._actualizar()
            return int(round(self._pos))

    @property
    def estado(self):
        with self._candado:
            self._actualizar()
            return ["running"] if self._t is not None else []

    def girar_relativo(self, grados, grados_por_segundo):
        with self._candado:
            self._actualizar()
            self._objetivo = self._pos + grados
            self._vel = grados_por_segundo * ACELERAR
            self._t = time.monotonic()

    def parar(self):
        with self._candado:
            self._actualizar()
            self._t = None


class HardwareFalso:
    def __init__(self, pared_cm=None, voltios=7.9):
        self.motores = {"B": MotorFalso("B"), "C": MotorFalso("C")}
        self.pared_cm = pared_cm  # pared delante, a esta distancia del punto de partida
        self.voltios = voltios
        self.luces, self.pitidos = [], []

    def escanear(self):
        pass

    def motor(self, puerto):
        if puerto not in self.motores:
            raise KeyError("No hay motor en el puerto {}".format(puerto))
        return self.motores[puerto]

    def puertos(self):
        return {"B": "motor grande", "C": "motor grande", "1": "ultrasonido", "2": "tacto"}

    def distancia_cm(self):
        if self.pared_cm is None:
            return 255.0
        avance = self.motores["B"].posicion / 360 * math.pi * 5.6
        return self.pared_cm - avance

    def tacto(self):
        return False

    def leer_sensores(self):
        return {"ultrasonido_cm": round(self.distancia_cm(), 1), "tacto_presionado": False,
                "motores": {p: m.posicion for p, m in self.motores.items()}}

    def bateria(self):
        return self.voltios, 80

    def luz(self, color, parpadeo=False):
        self.luces.append((color, parpadeo))

    def pitar(self, frecuencia, ms):
        self.pitidos.append((frecuencia, ms))


class VozFalsa:
    disponible = True

    def __init__(self):
        self.dichos = []

    def decir(self, texto):
        self.dichos.append(texto)
        return True

    def callar(self):
        self.dichos.append("(silencio)")


@pytest.fixture
def ev3(tmp_path):
    """Levanta el servidor del EV3 (HTTPS en localhost) y devuelve una función para armar cuerpos."""
    cert, clave = asegurar_certificado(tmp_path, "127.0.0.1")
    servidores = []

    def armar(hardware=None, codigo_cliente="secreto"):
        hw = hardware or HardwareFalso()
        hw.voz = VozFalsa()  # lo que diría la bocina del EV3
        hw.pantalla = srv.Pantalla(None, estado=str(tmp_path / "pantalla.json"),
                                   vivo=str(tmp_path / "pantalla.vivo"))
        servidor = srv.crear_servidor(srv.Cuerpo(hw), "secreto", 0, str(cert), str(clave),
                                      host="127.0.0.1", voz=hw.voz, pantalla=hw.pantalla)
        threading.Thread(target=servidor.serve_forever, daemon=True).start()
        servidores.append(servidor)
        cliente = ClienteEV3("127.0.0.1", servidor.server_address[1], cert, codigo_cliente)
        cfg = Config()
        cfg.ev3.conexion, cfg.ev3.ip = "red", "127.0.0.1"
        return CuerpoEV3Red(cfg, cliente=cliente), hw

    yield armar
    for s in servidores:
        s.shutdown()
        s.server_close()


def test_avanza_y_calcula_la_distancia(ev3):
    cuerpo, hw = ev3()
    m = cuerpo.avanzar(30)
    assert m.completado and abs(m.avance_cm - 30) < 0.5
    assert abs(cuerpo.pose()["x_cm"] - 30) < 0.5
    assert hw.motores["B"].posicion == hw.motores["C"].posicion > 0


def test_el_ev3_frena_solo_ante_una_pared(ev3):
    cuerpo, _ = ev3(HardwareFalso(pared_cm=60))
    m = cuerpo.avanzar(100)
    assert not m.completado and "obstáculo" in m.motivo
    assert 40 < m.avance_cm < 50  # paró a unos 15 cm de la pared


def test_no_arranca_con_una_pared_encima(ev3):
    cuerpo, _ = ev3(HardwareFalso(pared_cm=10))
    m = cuerpo.avanzar(50)
    assert not m.completado and "no avanzo" in m.motivo and m.avance_cm == 0


def test_retroceder_no_mira_el_ultrasonido(ev3):
    cuerpo, _ = ev3(HardwareFalso(pared_cm=10))
    assert cuerpo.avanzar(-20).completado


def test_gira_sobre_su_eje(ev3):
    cuerpo, hw = ev3()
    m = cuerpo.girar(90)
    assert m.completado and abs(m.giro_grados - 90) < 1
    assert hw.motores["B"].posicion > 0 > hw.motores["C"].posicion
    assert abs(cuerpo.pose()["rumbo_grados"] - 90) < 1


def test_detener_corta_un_movimiento_en_curso(ev3):
    cuerpo, _ = ev3()
    resultado = {}
    hilo = threading.Thread(target=lambda: resultado.update(m=cuerpo.avanzar(200)))
    hilo.start()
    time.sleep(0.3)
    cuerpo.detener()
    hilo.join(timeout=10)
    assert resultado["m"].motivo == "detenido por orden" and 0 < resultado["m"].avance_cm < 200


def test_sensores_estado_luz_y_pitido(ev3):
    cuerpo, hw = ev3()
    assert cuerpo.sensores()["ultrasonido_cm"] == 255.0
    info = cuerpo.info()
    assert info["bateria_pct"] == 80 and info["avisos"] == []
    cuerpo.luz("naranja", parpadeo=True)
    cuerpo.pitar(660, 100)
    assert hw.luces == [("naranja", True)] and hw.pitidos == [(660, 100)]


def test_no_se_mueve_con_la_bateria_baja(ev3):
    cuerpo, hw = ev3(HardwareFalso(voltios=5.6))
    with pytest.raises(ErrorRobot, match="Batería muy baja \\(5.6 V\\)"):
        cuerpo.avanzar(10)
    assert hw.motores["B"].posicion == 0  # no se movió
    cuerpo.pitar(440, 100)  # lo demás sigue funcionando
    assert hw.pitidos


def test_codigo_equivocado(ev3):
    cuerpo, _ = ev3(codigo_cliente="otro")
    with pytest.raises(ErrorRobot, match="Código de acceso"):
        cuerpo.sensores()


def test_rechaza_un_certificado_que_no_es_el_nuestro(ev3, tmp_path):
    cuerpo, _ = ev3()
    puerto = cuerpo._c().puerto
    otro, _ = asegurar_certificado(tmp_path / "otro", "127.0.0.1")
    impostor = Config()
    impostor.ev3.ip = "127.0.0.1"
    falso = CuerpoEV3Red(impostor, cliente=ClienteEV3("127.0.0.1", puerto, otro, "secreto"))
    with pytest.raises(ErrorRobot, match="No pude hablar"):
        falso.sensores()


# --- La parte que lee /sys/class en el EV3, con un sistema de archivos falso ---

def _archivos(carpeta, **valores):
    carpeta.mkdir(parents=True)
    for nombre, valor in valores.items():
        (carpeta / nombre).write_text(str(valor))


def test_hardware_lee_y_escribe_sysfs(tmp_path):
    _archivos(tmp_path / "tacho-motor" / "motor0", address="ev3-ports:outB",
              driver_name="lego-ev3-l-motor", max_speed=1050, position=120, state="",
              stop_action="coast", speed_sp=0, position_sp=0, command="")
    _archivos(tmp_path / "lego-sensor" / "sensor0", address="ev3-ports:in1",
              driver_name="lego-ev3-us", mode="US-DIST-IN", value0=253, decimals=1)
    _archivos(tmp_path / "lego-sensor" / "sensor1", address="ev3-ports:in2",
              driver_name="lego-ev3-touch", mode="TOUCH", value0=1, decimals=0)
    _archivos(tmp_path / "power_supply" / "lego-ev3-battery", voltage_now=7800000)
    # En el EV3 se llaman "led0:green:brick-status"; Windows no acepta ":" en carpetas.
    _archivos(tmp_path / "leds" / "led0-green-brick-status", max_brightness=255, brightness=0,
              trigger="none")
    _archivos(tmp_path / "leds" / "led0-red-brick-status", max_brightness=255, brightness=0,
              trigger="none")

    hw = srv.Hardware(str(tmp_path))
    assert hw.puertos() == {"B": "motor grande", "1": "ultrasonido", "2": "tacto"}
    assert (tmp_path / "lego-sensor" / "sensor0" / "mode").read_text() == "US-DIST-CM"
    assert hw.distancia_cm() == 25.3 and hw.tacto() is True
    assert hw.bateria() == (7.8, 75)
    assert hw.leer_sensores()["motores"] == {"B": 120}

    hw.motor("B").girar_relativo(-90, 400)
    motor = tmp_path / "tacho-motor" / "motor0"
    assert [(motor / a).read_text() for a in ("position_sp", "speed_sp", "command")] == \
        ["-90", "400", "run-to-rel-pos"]

    hw.luz("verde")
    leds = tmp_path / "leds"
    assert (leds / "led0-green-brick-status" / "brightness").read_text() == "255"
    assert (leds / "led0-red-brick-status" / "brightness").read_text() == "0"
    with pytest.raises(KeyError):
        hw.motor("D")


def test_el_ev3_dice_lo_que_hace_al_moverse(ev3):
    cuerpo, hw = ev3()
    cuerpo.avanzar(20)
    cuerpo.avanzar(-12.5)
    cuerpo.girar(90)
    cuerpo.girar(-45)
    assert hw.voz.dichos == ["Avanzo 20 centímetros", "Retrocedo 12,5 centímetros",
                             "Giro 90 grados a la derecha", "Giro 45 grados a la izquierda"]


def test_el_ev3_avisa_si_frena_por_un_obstaculo(ev3):
    cuerpo, hw = ev3(HardwareFalso(pared_cm=60))
    cuerpo.avanzar(100)
    assert hw.voz.dichos == ["Avanzo 100 centímetros", "¡Obstáculo!"]


def test_callado_si_no_debe_hablar(ev3):
    cuerpo, hw = ev3()
    cuerpo.cfg.ev3.hablar = False
    cuerpo.avanzar(10)
    assert hw.voz.dichos == []


def test_decir_y_callar_por_https(ev3):
    cuerpo, hw = ev3()
    assert cuerpo._pedir("POST", "/decir", {"texto": "Hola, soy RobotBee"}) == {"ok": True}
    cuerpo._pedir("POST", "/callar", {})
    assert hw.voz.dichos == ["Hola, soy RobotBee", "(silencio)"]
    assert cuerpo._pedir("GET", "/estado")["voz"] is True


class ProcesoFalso:
    def __init__(self, args, **kw):
        self.args, self.vivo, self.matado = args, True, False
        self.stdin = io.BytesIO()
        self.stdin.close = lambda: None  # para poder leer lo que se escribió
        self.stdout = io.BytesIO()

    def poll(self):
        return None if self.vivo else 0

    def kill(self):
        self.matado, self.vivo = True, False

    def wait(self, timeout=None):
        return 0


def test_la_voz_manda_el_texto_en_utf8_por_la_entrada():
    lanzados = []

    def lanzar(args, **kw):
        lanzados.append(ProcesoFalso(args, **kw))
        return lanzados[-1]

    voz = srv.Voz("es-la", lanzar=lanzar)
    assert voz.decir("  Avanzo   veinte centímetros ")
    espeak, aplay = lanzados
    assert espeak.args[:3] == ["espeak", "-v", "es-la"] and "--stdin" in espeak.args
    assert "centímetros" not in " ".join(espeak.args)  # nada con tildes en los argumentos
    assert espeak.stdin.getvalue() == "Avanzo veinte centímetros".encode("utf-8")
    assert aplay.args == ["aplay", "-q"]
    voz.decir("¡Obstáculo!")  # la frase nueva corta la anterior
    assert espeak.matado and aplay.matado
    assert voz.decir("   ") is False
    assert srv.Voz(lanzar=lambda *a, **k: (_ for _ in ()).throw(OSError("sin espeak")))         .decir("hola") is False


def test_aviso_al_frenar():
    assert srv.aviso_al_frenar("obstáculo a 12 cm") == "¡Obstáculo!"
    assert srv.aviso_al_frenar("hay un obstáculo a 9 cm, no avanzo") == "¡Obstáculo!"
    assert srv.aviso_al_frenar("choque: se presionó el sensor de tacto") == "¡Choqué!"
    assert srv.aviso_al_frenar("las ruedas están atascadas") == "Me atoré."
    assert srv.aviso_al_frenar("ok") is None and srv.aviso_al_frenar("detenido por orden") is None


def esperar(condicion, segundos=3.0):
    limite = time.monotonic() + segundos
    while time.monotonic() < limite:
        if condicion():
            return True
        time.sleep(0.02)
    return False


def test_la_pantalla_muestra_el_movimiento_y_luego_lo_quita(ev3):
    cuerpo, hw = ev3()
    cuerpo.avanzar(20)
    d = hw.pantalla.datos
    assert d["encendida"] and d["texto"] == "Avanzo 20 cm" and d["icono"] == "adelante"
    assert d["texto_hasta"] > time.time()  # se queda unos segundos y se va solo
    cuerpo.girar(-90)
    assert hw.pantalla.datos["texto"] == "Giro 90°" and hw.pantalla.datos["icono"] == "izquierda"


def test_la_pantalla_avisa_el_obstaculo(ev3):
    cuerpo, hw = ev3(HardwareFalso(pared_cm=60))
    cuerpo.avanzar(100)
    assert hw.pantalla.datos["texto"] == "¡Obstáculo!"


def test_emociones_y_actividad_llegan_sin_hacer_esperar(ev3):
    cuerpo, hw = ev3()
    cuerpo.encender_pantalla(True)
    cuerpo.expresar("feliz")
    cuerpo.mostrar_actividad("Revisando tu agenda...")
    assert esperar(lambda: hw.pantalla.datos["texto"] == "Revisando tu agenda..."
                   and hw.pantalla.datos["emocion"] == "feliz")
    assert hw.pantalla.datos["encendida"] is True and hw.pantalla.datos["texto_hasta"] == 0
    cuerpo.encender_pantalla(False)
    assert hw.pantalla.datos["encendida"] is False
    with pytest.raises(ErrorRobot):
        cuerpo._pedir("POST", "/pantalla", {"emocion": "aburrido"})


def test_si_el_ev3_se_reinicio_la_pantalla_se_reabre(ev3):
    cuerpo, hw = ev3()
    hw.pantalla.datos["encendida"] = False  # como recién encendido: volvió a su menú
    cuerpo.expresar("triste")
    assert esperar(lambda: hw.pantalla.datos["encendida"] is True)


def test_sin_pantalla_si_se_desactiva(ev3):
    cuerpo, hw = ev3()
    cuerpo.cfg.ev3.pantalla = False
    cuerpo.expresar("feliz")
    cuerpo.avanzar(10)
    time.sleep(0.2)
    assert hw.pantalla.datos["emocion"] == "neutral" and hw.pantalla.datos["texto"] == ""


def test_si_el_ev3_se_cae_las_ordenes_fallan_enseguida(ev3):
    """Con el WiFi caído, no espera ni busca el EV3 en la red en cada orden."""
    import time as _time

    from robot.cuerpo import ev3_red as modulo
    cuerpo, _ = ev3()
    assert cuerpo.sensores()  # funciona

    llamadas = []

    class ClienteCaido:
        def pedir(self, *a, **k):
            llamadas.append(a[1])
            _time.sleep(0.2)  # como si esperara la red
            raise ConnectionError("timed out")

        def cerrar(self):
            pass

    cuerpo._cliente = ClienteCaido()
    with pytest.raises(ErrorRobot, match="No pude hablar con el EV3"):
        cuerpo.sensores()
    inicio = _time.monotonic()
    for _ in range(5):  # Claude insiste: cada orden falla ya, sin tocar la red
        with pytest.raises(ErrorRobot, match="no está respondiendo"):
            cuerpo.avanzar(10)
    assert _time.monotonic() - inicio < 0.5 and len(llamadas) == 1
    cuerpo._caido_hasta = _time.monotonic() - 1  # pasaron los 15 s: vuelve a intentar
    with pytest.raises(ErrorRobot, match="No pude hablar"):
        cuerpo.sensores()
    assert len(llamadas) == 2 and modulo.CAIDO_S == 15


def test_la_melodia_se_arma_como_un_solo_beep():
    args, espera = srv.Melodia.argumentos([(0, 100), (440, 200), (0, 100), (523, 200)])
    assert espera == 100  # el silencio del principio se espera antes
    assert args == ["beep", "-f", "440", "-l", "176", "-D", "124",
                    "-n", "-f", "523", "-l", "176", "-D", "24"]


def test_el_cuerpo_toca_la_melodia_en_bucle_y_para_se_calla(tmp_path):
    import time as _time

    from robot.melodias import BAILE
    procesos = []

    class Proceso:
        def __init__(self, args):
            self.args, self.vivo = args, True
            procesos.append(self)

        def wait(self):
            while self.vivo:
                _time.sleep(0.01)

        def kill(self):
            self.vivo = False

    melodia = srv.Melodia(ejecutar=Proceso)
    cert, clave = asegurar_certificado(tmp_path, "127.0.0.1")
    hw = HardwareFalso()
    hw.voz = VozFalsa()
    hw.pantalla = srv.Pantalla(None, estado=str(tmp_path / "p.json"), vivo=str(tmp_path / "p.vivo"))
    servidor = srv.crear_servidor(srv.Cuerpo(hw), "secreto", 0, str(cert), str(clave),
                                  host="127.0.0.1", voz=hw.voz, pantalla=hw.pantalla,
                                  melodia=melodia)
    threading.Thread(target=servidor.serve_forever, daemon=True).start()
    try:
        cfg = Config()
        cfg.ev3.conexion, cfg.ev3.ip = "red", "127.0.0.1"
        cuerpo = CuerpoEV3Red(cfg, cliente=ClienteEV3("127.0.0.1", servidor.server_address[1],
                                                       cert, "secreto"))
        cuerpo.melodia(BAILE)
        limite = _time.monotonic() + 3
        while not procesos and _time.monotonic() < limite:
            _time.sleep(0.01)
        assert procesos and procesos[0].args[0] == "beep" and melodia.sonando
        procesos[0].kill()  # se acabó una vuelta: vuelve a empezar sola
        limite = _time.monotonic() + 3
        while len(procesos) < 2 and _time.monotonic() < limite:
            _time.sleep(0.01)
        assert len(procesos) == 2
        cuerpo.detener()  # "¡para!" también la calla
        assert not melodia.sonando and not procesos[-1].vivo
        cuerpo.melodia(BAILE)
        cuerpo.parar_melodia()
        assert not melodia.sonando
    finally:
        servidor.shutdown()
        servidor.server_close()
