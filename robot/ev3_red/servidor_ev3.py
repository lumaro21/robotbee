#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Servidor HTTPS que corre DENTRO del EV3 (ev3dev). El PC le manda comandos por WiFi.

Los reflejos viven aquí: mientras las ruedas giran, este programa revisa el sensor
ultrasónico y el de tacto unas 50 veces por segundo y frena solo, sin esperar a la red.

Solo usa la biblioteca estándar y es compatible con Python 3.5 (el de ev3dev-stretch):
por eso no hay f-strings ni anotaciones de tipos.

    python3 servidor_ev3.py --puerto 8444 --cert certificado.pem --clave clave.pem --codigo codigo.txt
"""
import argparse
import hmac
import json
import os
import re
import shutil
import ssl
import subprocess
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, HTTPServer
from socketserver import ThreadingMixIn
from urllib.parse import parse_qsl, urlsplit

VERSION = "7"  # súbela al cambiar este archivo: así el PC sabe que debe reinstalarlo
RAMPA_MS = 200  # aceleración y frenado suaves
# Con menos voltaje, el tirón de los motores apaga el EV3 de golpe y puede dañar la tarjeta SD.
# (Este EV3 se apagó al arrancar los motores con 6,8 V en reposo.)
VOLTAJE_MINIMO_PARA_MOVER = 7.0

CLASE_SENSOR = {
    "lego-ev3-us": "ultrasonido", "lego-nxt-us": "ultrasonido",
    "lego-ev3-touch": "tacto", "lego-nxt-touch": "tacto",
    "lego-ev3-color": "color", "lego-ev3-gyro": "giroscopio", "lego-ev3-ir": "infrarrojo",
}
MODO_SENSOR = {
    "lego-ev3-us": "US-DIST-CM", "lego-nxt-us": "NXT-US-CM", "lego-ev3-touch": "TOUCH",
    "lego-nxt-touch": "NXT-TOUCH", "lego-ev3-color": "COL-COLOR", "lego-ev3-gyro": "GYRO-ANG",
    "lego-ev3-ir": "IR-PROX",
}
NOMBRE_MOTOR = {"lego-ev3-l-motor": "motor grande", "lego-ev3-m-motor": "motor mediano",
                "lego-nxt-motor": "motor NXT"}
COLORES = {0: "ninguno", 1: "negro", 2: "azul", 3: "verde", 4: "amarillo", 5: "rojo",
           6: "blanco", 7: "café"}


def _leer(ruta):
    with open(ruta) as f:
        return f.read().strip()


def _escribir(ruta, valor):
    with open(ruta, "w") as f:
        f.write(str(valor))


# ----------------------------------------------------------------------------- hardware

class Motor(object):
    def __init__(self, ruta, puerto, driver):
        self.ruta, self.puerto, self.driver = ruta, puerto, driver
        self.max_speed = int(_leer(os.path.join(ruta, "max_speed")))

    def _a(self, nombre):
        return os.path.join(self.ruta, nombre)

    @property
    def posicion(self):
        return int(_leer(self._a("position")))

    @property
    def estado(self):
        return _leer(self._a("state")).split()

    def girar_relativo(self, grados, grados_por_segundo):
        # "hold" corrige la posición al llegar (sin él, la inercia lo pasa ~10%);
        # las rampas arrancan y frenan suave.
        _escribir(self._a("stop_action"), "hold")
        _escribir(self._a("ramp_up_sp"), RAMPA_MS)
        _escribir(self._a("ramp_down_sp"), RAMPA_MS)
        _escribir(self._a("speed_sp"), int(abs(grados_por_segundo)))
        _escribir(self._a("position_sp"), int(grados))
        _escribir(self._a("command"), "run-to-rel-pos")

    def parar(self):
        _escribir(self._a("stop_action"), "brake")
        _escribir(self._a("command"), "stop")


class Sensor(object):
    def __init__(self, ruta, puerto, driver, modo=None):
        self.ruta, self.puerto, self.driver = ruta, puerto, driver
        modo = modo or MODO_SENSOR.get(driver)
        if modo and _leer(os.path.join(ruta, "mode")) != modo:
            _escribir(os.path.join(ruta, "mode"), modo)

    def valor(self):
        crudo = int(_leer(os.path.join(self.ruta, "value0")))
        decimales = int(_leer(os.path.join(self.ruta, "decimals")))
        return crudo / (10.0 ** decimales)


class Hardware(object):
    """Motores, sensores, luces y sonido del EV3 a través de /sys/class (ev3dev)."""

    def __init__(self, raiz="/sys/class"):
        self.raiz = raiz
        self.motores = {}
        self.sensores = {}
        # Puertos con un sensor de color mirando al piso: se leen como luz reflejada
        # (casi 0 = no hay piso: un borde o una escalera).
        self.puertos_piso = set()
        self.escanear()

    def configurar_piso(self, puerto):
        """Ese puerto es el sensor del piso (o ninguno si puerto es vacío)."""
        nuevos = set([str(puerto)]) if puerto else set()
        if nuevos != self.puertos_piso:
            self.puertos_piso = nuevos
            self.escanear()

    def escanear(self):
        motores, sensores = {}, {}
        for ruta, patron, destino in (
                (os.path.join(self.raiz, "tacho-motor"), r"out([A-D])", motores),
                (os.path.join(self.raiz, "lego-sensor"), r"in([1-4])", sensores)):
            if not os.path.isdir(ruta):
                continue
            for nombre in sorted(os.listdir(ruta)):
                carpeta = os.path.join(ruta, nombre)
                try:
                    encontrado = re.search(patron, _leer(os.path.join(carpeta, "address")))
                    driver = _leer(os.path.join(carpeta, "driver_name"))
                    if not encontrado:
                        continue
                    puerto = encontrado.group(1)
                    if destino is motores:
                        destino[puerto] = Motor(carpeta, puerto, driver)
                    else:
                        modo = ("COL-REFLECT" if puerto in self.puertos_piso
                                and CLASE_SENSOR.get(driver) == "color" else None)
                        destino[puerto] = Sensor(carpeta, puerto, driver, modo)
                except (IOError, OSError, ValueError):
                    continue  # un aparato que se desconectó mientras leíamos
        self.motores, self.sensores = motores, sensores

    def motor(self, puerto):
        if puerto not in self.motores:
            self.escanear()
        if puerto not in self.motores:
            raise KeyError("No hay motor en el puerto {}".format(puerto))
        return self.motores[puerto]

    def sensor(self, clase):
        for s in sorted(self.sensores.values(), key=lambda s: s.puerto):
            if CLASE_SENSOR.get(s.driver) == clase:
                return s
        return None

    def puertos(self):
        datos = {}
        for p, m in self.motores.items():
            datos[p] = NOMBRE_MOTOR.get(m.driver, m.driver)
        for p, s in self.sensores.items():
            datos[p] = CLASE_SENSOR.get(s.driver, s.driver)
        return datos

    @staticmethod
    def _en_cm(s):
        if CLASE_SENSOR.get(s.driver) == "infrarrojo":
            return s.valor() * 0.7  # 100% de proximidad son unos 70 cm
        return s.valor()

    def distancia_cm(self, puerto=None):
        """Distancia al frente: la del sensor de ese puerto o, si no se dice, el primer
        ultrasónico (o el infrarrojo como aproximación)."""
        try:
            if puerto:
                s = self.sensores.get(str(puerto))
                if s is not None and CLASE_SENSOR.get(s.driver) in ("ultrasonido", "infrarrojo"):
                    return self._en_cm(s)
            s = self.sensor("ultrasonido") or self.sensor("infrarrojo")
            if s is not None:
                return self._en_cm(s)
        except (IOError, OSError, ValueError):
            pass
        return None

    def piso_pct(self, puerto):
        """Luz reflejada por el piso (0-100) en el sensor de color de ese puerto, o None."""
        s = self.sensores.get(str(puerto))
        if s is None or CLASE_SENSOR.get(s.driver) != "color":
            return None
        try:
            return s.valor()
        except (IOError, OSError, ValueError):
            return None

    def tacto(self):
        try:
            s = self.sensor("tacto")
            return s is not None and s.valor() >= 0.5
        except (IOError, OSError, ValueError):
            return False

    def leer_sensores(self):
        datos = {}
        distancias = {}
        # Al revés: si hay dos sensores iguales, el del puerto más bajo queda como principal
        for s in sorted(self.sensores.values(), key=lambda s: s.puerto, reverse=True):
            clase = CLASE_SENSOR.get(s.driver)
            try:
                v = s.valor()
            except (IOError, OSError, ValueError):
                continue
            if clase == "ultrasonido":
                datos["ultrasonido_cm"] = round(v, 1)
                distancias[s.puerto] = round(v, 1)
            elif clase == "infrarrojo":
                datos["infrarrojo_proximidad_pct"] = int(v)
                distancias[s.puerto] = round(v * 0.7, 1)
            elif clase == "tacto":
                datos["tacto_presionado"] = v >= 0.5
            elif clase == "color" and s.puerto in self.puertos_piso:
                datos["piso_reflejo_pct"] = int(v)
            elif clase == "color":
                datos["color"] = COLORES.get(int(v), "desconocido")
            elif clase == "giroscopio":
                datos["giroscopio_grados"] = round(v, 1)
        if distancias:
            datos["distancias_cm"] = distancias  # por puerto, para saber cuál es cuál
        datos["motores"] = {}
        for p, m in self.motores.items():
            try:
                datos["motores"][p] = m.posicion
            except (IOError, OSError, ValueError):
                pass
        return datos

    def bateria(self):
        try:
            voltios = int(_leer(os.path.join(
                self.raiz, "power_supply", "lego-ev3-battery", "voltage_now"))) / 1e6
        except (IOError, OSError, ValueError):
            return None, None
        # Aproximado: de 6.3 V (casi vacía) a 8.3 V (llena)
        pct = int(max(0, min(100, (voltios - 6.3) / 2.0 * 100)))
        return round(voltios, 2), pct

    def luz(self, color, parpadeo=False):
        carpeta = os.path.join(self.raiz, "leds")
        if not os.path.isdir(carpeta):
            return
        brillo = {"verde": ("green",), "roja": ("red",), "naranja": ("green", "red"),
                  "apagada": ()}[color]
        for nombre in os.listdir(carpeta):
            if "green" not in nombre and "red" not in nombre:
                continue
            ruta = os.path.join(carpeta, nombre)
            encendida = any(c in nombre for c in brillo)
            try:
                maximo = _leer(os.path.join(ruta, "max_brightness"))
                if encendida and parpadeo:
                    _escribir(os.path.join(ruta, "trigger"), "timer")
                else:
                    _escribir(os.path.join(ruta, "trigger"), "none")
                    _escribir(os.path.join(ruta, "brightness"), maximo if encendida else 0)
            except (IOError, OSError):
                pass

    def pitar(self, frecuencia, ms):
        try:
            subprocess.Popen(["beep", "-f", str(int(frecuencia)), "-l", str(int(ms))],
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        except OSError:
            pass


# ----------------------------------------------------------------------------- melodía

class Melodia(object):
    """Toca una melodía por la bocina del EV3 (en bucle, si se pide) mientras hace otras
    cosas, por ejemplo bailar. Cada vuelta es UN solo comando "beep" con todas las notas
    encadenadas: así suena pareja aunque el WiFi tenga retrasos."""

    MAX_NOTAS = 200

    def __init__(self, ejecutar=None):
        # ejecutar(argumentos) -> proceso con .wait() y .kill() (las pruebas ponen uno falso)
        self._ejecutar = ejecutar or (lambda args: subprocess.Popen(
            args, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL))
        self._candado = threading.Lock()
        self._parar = threading.Event()
        self._proceso = None
        self._hilo = None

    @staticmethod
    def argumentos(notas):
        """[[frecuencia, ms], ...] (frecuencia 0 = silencio) -> argumentos de "beep"."""
        args, espera_inicial = ["beep"], 0
        for frecuencia, ms in notas:
            frecuencia, ms = int(frecuencia), max(10, min(3000, int(ms)))
            if frecuencia <= 0:  # silencio: se alarga la pausa de la nota anterior
                if len(args) > 1:
                    args[-1] = str(int(args[-1]) + ms)
                else:
                    espera_inicial += ms
                continue
            if len(args) > 1:
                args.append("-n")
            sonido = max(10, int(ms * 0.88))
            args += ["-f", str(max(100, min(10000, frecuencia))), "-l", str(sonido),
                     "-D", str(ms - sonido)]
        return args, espera_inicial

    def tocar(self, notas, repetir=True):
        notas = list(notas)[:self.MAX_NOTAS]
        args, espera = self.argumentos(notas)
        self.parar()
        if len(args) == 1:
            return False
        self._parar.clear()

        def bucle():
            while not self._parar.is_set():
                if espera and self._parar.wait(espera / 1000.0):
                    return
                with self._candado:
                    if self._parar.is_set():
                        return
                    try:
                        self._proceso = self._ejecutar(args)
                    except OSError:
                        return
                self._proceso.wait()
                if not repetir:
                    return

        self._hilo = threading.Thread(target=bucle, name="melodia")
        self._hilo.daemon = True
        self._hilo.start()
        return True

    def parar(self):
        self._parar.set()
        with self._candado:
            if self._proceso is not None:
                try:
                    self._proceso.kill()
                except OSError:
                    pass
                self._proceso = None
        hilo = self._hilo
        if hilo is not None and hilo is not threading.current_thread():
            hilo.join(2)

    @property
    def sonando(self):
        return self._hilo is not None and self._hilo.is_alive()


# ----------------------------------------------------------------------------- voz

class Voz(object):
    """Habla por la bocina del EV3 con espeak, sin esperar a que termine la frase.

    El texto va por la entrada estándar en UTF-8: el Python del EV3 no tiene idioma
    configurado y no puede pasar tildes como argumento de un programa."""

    MAX_CARACTERES = 300

    def __init__(self, voz="es-la", lanzar=subprocess.Popen):
        self.voz = voz
        self._lanzar = lanzar
        self._procesos = []
        self._candado = threading.Lock()

    @property
    def disponible(self):
        return shutil.which("espeak") is not None and shutil.which("aplay") is not None

    def decir(self, texto):
        texto = " ".join(str(texto).split())[:self.MAX_CARACTERES]
        if not texto:
            return False
        with self._candado:
            self._callar()  # una frase nueva corta la anterior
            try:
                e = self._lanzar(["espeak", "-v", self.voz, "-a", "200", "-s", "150", "-b", "1",
                                  "--stdin", "--stdout"], stdin=subprocess.PIPE,
                                 stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
                a = self._lanzar(["aplay", "-q"], stdin=e.stdout, stderr=subprocess.DEVNULL)
                e.stdout.close()
                e.stdin.write(texto.encode("utf-8"))
                e.stdin.close()
            except (OSError, IOError):
                return False
            self._procesos = [e, a]
        return True

    def callar(self):
        with self._candado:
            self._callar()

    def _callar(self):
        for p in self._procesos:
            if p.poll() is None:
                try:
                    p.kill()
                except OSError:
                    pass
            try:
                p.wait(1)
            except Exception:
                pass
        self._procesos = []


# ----------------------------------------------------------------------------- pantalla

PANTALLA_ESTADO = "/dev/shm/robotbee_pantalla.json"
PANTALLA_VIVO = "/dev/shm/robotbee_pantalla.vivo"
EMOCIONES = ("neutral", "feliz", "triste", "sorprendido", "pensando", "dormido", "escuchando",
             "enojado", "confundido", "amor")
ICONOS = ("", "adelante", "atras", "derecha", "izquierda")


def _leer_json(ruta):
    try:
        # utf-8 explícito: el Python del EV3 no tiene idioma y por defecto solo sabe ASCII
        with open(ruta, encoding="utf-8") as f:
            datos = json.load(f)
        return datos if isinstance(datos, dict) else {}
    except (IOError, OSError, ValueError):
        return {}


class Pantalla(object):
    """Lo que muestra la pantalla del EV3: ojos, batería y lo que está haciendo.

    El dibujo lo hace pantalla_ev3.py, lanzado con brickrun para que el menú del EV3 le
    ceda la pantalla; aquí solo se escribe qué mostrar. Si la persona sale con el botón de
    atrás, se respeta: no se vuelve a abrir hasta que el robot se mueva o el PC lo pida."""

    ARRANQUE_S = 20  # el EV3 tarda unos 7 s en abrir el programa de dibujo

    def __init__(self, comando=None, estado=PANTALLA_ESTADO, vivo=PANTALLA_VIVO,
                 lanzar=subprocess.Popen, reloj=time.time):
        self.comando = comando
        self.ruta_estado, self.ruta_vivo = estado, vivo
        self._lanzar, self._reloj = lanzar, reloj
        self.datos = {"encendida": False, "emocion": "neutral", "texto": "", "icono": "",
                      "texto_hasta": 0}
        # Si el servidor se reinició con la pantalla abierta, sigue donde iba.
        self.datos.update(dict((k, v) for k, v in _leer_json(estado).items() if k in self.datos))
        self.cedida = False
        self._proceso, self._lanzada = None, 0
        self._candado = threading.Lock()

    def viva(self):
        try:
            if self._reloj() - os.path.getmtime(self.ruta_vivo) < 4:
                return True
        except OSError:
            pass
        return (self._proceso is not None and self._proceso.poll() is None
                and self._reloj() - self._lanzada < self.ARRANQUE_S)

    def resumen(self):
        return {"encendida": self.datos["encendida"], "viva": self.viva(), "cedida": self.cedida}

    def _guardar(self):
        temporal = self.ruta_estado + ".tmp"
        try:
            # utf-8 explícito: sin él, "Giro 90°" o una tilde fallan en el EV3 (solo sabe ASCII)
            with open(temporal, "w", encoding="utf-8") as f:
                json.dump(self.datos, f, ensure_ascii=False)
            os.replace(temporal, self.ruta_estado)
        except (IOError, OSError, ValueError):
            pass  # la pantalla es un adorno: nunca debe frenar un movimiento

    def actualizar(self, encendida=None, emocion=None, texto=None, icono=None, texto_hasta=None):
        """encendida=True la abre (aunque la persona haya salido); False devuelve el menú."""
        if emocion is not None and emocion not in EMOCIONES:
            raise ValueError("emoción desconocida: {}".format(emocion))
        if icono is not None and icono not in ICONOS:
            raise ValueError("icono desconocido: {}".format(icono))
        with self._candado:
            for clave, valor in (("emocion", emocion), ("texto", texto), ("icono", icono),
                                 ("texto_hasta", texto_hasta)):
                if valor is not None:
                    self.datos[clave] = valor
            if texto is not None and icono is None:
                self.datos["icono"] = ""
            if encendida is not None:
                self.datos["encendida"] = bool(encendida)
                self.cedida = False
            self._guardar()
            if self.datos["encendida"] and not self.cedida and self.comando:
                self._asegurar(forzar=bool(encendida))
            return self.resumen()

    def _asegurar(self, forzar):
        if self.viva():
            return
        termino = self._proceso is not None and self._proceso.poll() is not None
        if termino and not forzar:
            self.cedida = True  # salió con el botón de atrás (o se cerró): se respeta
            return
        try:
            self._proceso = self._lanzar(self.comando, stdin=subprocess.DEVNULL,
                                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            self._lanzada = self._reloj()
        except (OSError, IOError):
            self._proceso = None


def aviso_al_frenar(motivo):
    """Lo que dice el EV3 si tuvo que frenar solo (None si terminó bien)."""
    if "obstáculo" in motivo:
        return "¡Obstáculo!"
    if motivo.startswith("choque"):
        return "¡Choqué!"
    if "atascadas" in motivo:
        return "Me atoré."
    if "borde" in motivo:
        return "¡Cuidado, un borde!"
    return None


# ----------------------------------------------------------------------------- reflejos

class Cuerpo(object):
    """Mueve los motores y vigila los sensores mientras tanto (los reflejos)."""

    def __init__(self, hardware):
        self.hw = hardware
        self._parar = threading.Event()
        self._moviendo = threading.Lock()

    def detener(self):
        self._parar.set()
        for m in list(self.hw.motores.values()):
            try:
                m.parar()
            except (IOError, OSError):
                pass

    def mover(self, motores, velocidad_pct=40, vigilar_cm=None, vigilar_tacto=True,
              timeout_s=15.0, vigilar_piso=None, puerto_frente=None):
        """motores = {"B": grados, "C": grados}. Devuelve el motivo y cuánto giró cada uno."""
        voltios, _ = self.hw.bateria()
        if voltios is not None and voltios < VOLTAJE_MINIMO_PARA_MOVER:
            raise RuntimeError(
                "Batería muy baja ({:.1f} V): cambia las pilas antes de moverme. Con tan poca "
                "carga el EV3 se apaga de golpe y puede dañar su tarjeta SD.".format(voltios))
        if not self._moviendo.acquire(False):
            raise RuntimeError("Ya me estoy moviendo. Usa /detener primero.")
        try:
            return self._mover(motores, velocidad_pct, vigilar_cm, vigilar_tacto,
                               min(float(timeout_s), 60.0), vigilar_piso, puerto_frente)
        finally:
            self._moviendo.release()

    def _distancia(self, puerto_frente):
        return self.hw.distancia_cm(puerto_frente) if puerto_frente else self.hw.distancia_cm()

    def _sin_piso(self, vigilar_piso):
        """True si el sensor del piso ya no ve piso adelante (un borde o una escalera)."""
        if not vigilar_piso:
            return False
        reflejo = self.hw.piso_pct(vigilar_piso.get("puerto"))
        return reflejo is not None and reflejo < float(vigilar_piso.get("minimo", 3))

    def _mover(self, motores, velocidad_pct, vigilar_cm, vigilar_tacto, timeout_s,
               vigilar_piso=None, puerto_frente=None):
        lista = [(self.hw.motor(p), int(g)) for p, g in motores.items()]
        velocidad_pct = max(5, min(100, float(velocidad_pct)))
        quieto = dict((m.puerto, 0) for m, _ in lista)
        if self._sin_piso(vigilar_piso):
            return {"motivo": "hay un borde adelante (no veo piso), no avanzo",
                    "grados": quieto, "distancia_cm": None}
        if vigilar_cm is not None:
            d = self._distancia(puerto_frente)
            if d is not None and d < vigilar_cm:
                return {"motivo": "hay un obstáculo a {:.0f} cm, no avanzo".format(d),
                        "grados": quieto, "distancia_cm": d}
        inicio = dict((m.puerto, m.posicion) for m, _ in lista)
        self._parar.clear()
        for m, grados in lista:
            m.girar_relativo(grados, m.max_speed * velocidad_pct / 100.0)
        t0 = time.time()
        motivo, distancia, atascado_desde = "ok", None, None
        time.sleep(0.05)
        while True:
            if self._parar.is_set():
                motivo = "detenido por orden"
                break
            if self._sin_piso(vigilar_piso):
                motivo = "borde: no hay piso adelante"
                break
            if vigilar_cm is not None:
                distancia = self._distancia(puerto_frente)
                if distancia is not None and distancia < vigilar_cm:
                    motivo = "obstáculo a {:.0f} cm".format(distancia)
                    break
            if vigilar_tacto and self.hw.tacto():
                motivo = "choque: se presionó el sensor de tacto"
                break
            estados = [m.estado for m, _ in lista]
            if not any("running" in e for e in estados):
                break
            if any("stalled" in e for e in estados):
                atascado_desde = atascado_desde or time.time()
                if time.time() - atascado_desde > 0.6:
                    motivo = "las ruedas están atascadas"
                    break
            else:
                atascado_desde = None
            if time.time() - t0 > timeout_s:
                motivo = "tiempo agotado"
                break
            time.sleep(0.02)
        if motivo == "ok":
            time.sleep(0.15)  # que "hold" termine de acomodar la posición
        for m, _ in lista:
            m.parar()  # soltar el "hold" (frena sin gastar batería sosteniendo)
        time.sleep(0.05)
        grados = dict((m.puerto, m.posicion - inicio[m.puerto]) for m, _ in lista)
        return {"motivo": motivo, "grados": grados, "distancia_cm": distancia}


# ----------------------------------------------------------------------------- HTTPS

class _Servidor(ThreadingMixIn, HTTPServer):
    daemon_threads = True
    allow_reuse_address = True
    contexto_tls = None

    def get_request(self):
        sock, direccion = self.socket.accept()
        if self.contexto_tls is not None:
            # El saludo TLS se hace en el hilo de cada conexión (en el EV3 es lento).
            sock = self.contexto_tls.wrap_socket(sock, server_side=True,
                                                 do_handshake_on_connect=False)
        return sock, direccion

    def handle_error(self, request, client_address):
        pass


def crear_manejador(cuerpo, codigo, voz=None, pantalla=None, melodia=None):
    hw = cuerpo.hw
    voz = voz or Voz()
    pantalla = pantalla or Pantalla()
    melodia = melodia or Melodia()

    class Manejador(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"  # conexiones persistentes: un solo saludo TLS
        timeout = 120
        server_version = "CuerpoEV3/" + VERSION

        def setup(self):
            if isinstance(self.request, ssl.SSLSocket):
                self.request.settimeout(self.timeout)
                self.request.do_handshake()
            BaseHTTPRequestHandler.setup(self)

        def log_message(self, formato, *args):
            pass

        def _responder(self, estado, datos):
            cuerpo_http = json.dumps(datos, ensure_ascii=False).encode("utf-8")
            self.send_response(estado)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(cuerpo_http)))
            self.end_headers()
            self.wfile.write(cuerpo_http)

        def _autorizado(self):
            dado = self.headers.get("Authorization", "")
            esperado = "Bearer " + codigo
            return hmac.compare_digest(dado.encode("utf-8"), esperado.encode("utf-8"))

        def _datos(self):
            largo = int(self.headers.get("Content-Length") or 0)
            if not largo:
                return {}
            return json.loads(self.rfile.read(largo).decode("utf-8"))

        def _atender(self, metodo):
            if not self._autorizado():
                # Leer el cuerpo igual, para no romper la conexión persistente.
                self.rfile.read(int(self.headers.get("Content-Length") or 0))
                return self._responder(401, {"error": "Código de acceso inválido"})
            try:
                datos = self._datos() if metodo == "POST" else {}
                partes = urlsplit(self.path)
                ruta = partes.path
                respuesta = self._ruta(metodo, ruta, datos, dict(parse_qsl(partes.query)))
                if respuesta is None:
                    return self._responder(404, {"error": "No existe " + ruta})
                self._responder(200, respuesta)
            except KeyError as e:
                self._responder(400, {"error": str(e).strip("'\"")})
            except (ValueError, TypeError) as e:
                self._responder(400, {"error": "Datos inválidos: {}".format(e)})
            except RuntimeError as e:
                self._responder(409, {"error": str(e)})
            except (IOError, OSError) as e:
                self._responder(500, {"error": "Error del hardware: {}".format(e)})

        def _ruta(self, metodo, ruta, datos, consulta=None):
            consulta = consulta or {}
            if metodo == "GET" and ruta == "/estado":
                hw.escanear()
                voltios, pct = hw.bateria()
                return {"version": VERSION, "puertos": hw.puertos(), "bateria_v": voltios,
                        "bateria_pct": pct, "python": sys.version.split()[0],
                        "voz": voz.disponible, "pantalla": pantalla.resumen()}
            if metodo == "GET" and ruta == "/sensores":
                if hasattr(hw, "configurar_piso"):
                    hw.configurar_piso(consulta.get("piso", ""))
                hw.escanear()  # por si enchufaron algo nuevo
                datos = hw.leer_sensores()
                datos["bateria_v"], datos["bateria_pct"] = hw.bateria()
                return datos
            if metodo == "POST" and ruta == "/mover":
                if hasattr(hw, "configurar_piso"):
                    hw.configurar_piso((datos.get("vigilar_piso") or {}).get("puerto")
                                       or datos.get("piso", ""))
                hw.escanear()  # que los reflejos usen los sensores conectados ahora
                hablar = bool(datos.get("decir"))
                if hablar:
                    voz.decir(datos["decir"])  # habla mientras se mueve, sin esperar
                mostrar = datos.get("pantalla")
                if mostrar:  # moverse siempre abre la pantalla
                    pantalla.actualizar(encendida=True, texto=mostrar.get("texto", ""),
                                        icono=mostrar.get("icono", ""), texto_hasta=0)
                r = cuerpo.mover(datos["motores"], datos.get("velocidad", 40),
                                 datos.get("vigilar_cm"), datos.get("vigilar_tacto", True),
                                 datos.get("timeout_s", 15), datos.get("vigilar_piso"),
                                 datos.get("puerto_frente"))
                aviso = aviso_al_frenar(r["motivo"])
                if hablar and aviso:
                    voz.decir(aviso)
                if mostrar:  # el texto se queda unos segundos después de moverse
                    pantalla.actualizar(texto=aviso or mostrar.get("texto", ""),
                                        icono=mostrar.get("icono", ""),
                                        texto_hasta=time.time() + (6 if aviso else 4))
                return r
            if metodo == "POST" and ruta == "/pantalla":
                segundos = datos.get("segundos")
                hasta = None
                if "texto" in datos:
                    hasta = time.time() + float(segundos) if segundos else 0
                return pantalla.actualizar(datos.get("encendida"), datos.get("emocion"),
                                           datos.get("texto"), datos.get("icono"), hasta)
            if metodo == "POST" and ruta == "/decir":
                return {"ok": voz.decir(datos["texto"])}
            if metodo == "POST" and ruta == "/callar":
                voz.callar()
                return {"ok": True}
            if metodo == "POST" and ruta == "/detener":
                cuerpo.detener()
                melodia.parar()  # "¡para!" también calla la música
                return {"ok": True}
            if metodo == "POST" and ruta == "/melodia":
                if datos.get("detener"):
                    melodia.parar()
                    return {"ok": True, "sonando": False}
                notas = datos["notas"]
                if not isinstance(notas, list):
                    raise ValueError("notas debe ser una lista de [frecuencia, ms]")
                sonando = melodia.tocar([(n[0], n[1]) for n in notas],
                                        bool(datos.get("repetir", True)))
                return {"ok": True, "sonando": sonando}
            if metodo == "POST" and ruta == "/pitar":
                hw.pitar(datos.get("frecuencia", 880), datos.get("ms", 200))
                return {"ok": True}
            if metodo == "POST" and ruta == "/luz":
                hw.luz(datos.get("color", "verde"), bool(datos.get("parpadeo", False)))
                return {"ok": True}
            return None

        def do_GET(self):
            self._atender("GET")

        def do_POST(self):
            self._atender("POST")

    return Manejador


def crear_servidor(cuerpo, codigo, puerto, cert=None, clave=None, host="0.0.0.0", voz=None,
                   pantalla=None, melodia=None):
    servidor = _Servidor((host, puerto), crear_manejador(cuerpo, codigo, voz, pantalla, melodia))
    if cert:
        # PROTOCOL_TLS_SERVER no existe en Python 3.5; ahí se usa el nombre antiguo.
        contexto = ssl.SSLContext(getattr(ssl, "PROTOCOL_TLS_SERVER", ssl.PROTOCOL_SSLv23))
        contexto.load_cert_chain(cert, clave)
        servidor.contexto_tls = contexto
    return servidor


def main():
    aqui = os.path.dirname(os.path.abspath(__file__))
    p = argparse.ArgumentParser(description="Servidor HTTPS del cuerpo EV3")
    p.add_argument("--puerto", type=int, default=8444)
    p.add_argument("--cert", default=os.path.join(aqui, "certificado.pem"))
    p.add_argument("--clave", default=os.path.join(aqui, "clave.pem"))
    p.add_argument("--codigo", default=os.path.join(aqui, "codigo.txt"))
    p.add_argument("--voz", default="es-la", help="voz de espeak (es-la: español latino)")
    a = p.parse_args()
    cuerpo = Cuerpo(Hardware(os.environ.get("EV3_SYSFS", "/sys/class")))
    # brickrun: el menú del EV3 le cede la pantalla al programa de dibujo mientras corre.
    dibujar = ["brickrun", "-d", aqui, "--", "sh", "-c",
               "exec python3 pantalla_ev3.py >> pantalla.log 2>&1"]
    pantalla = Pantalla(dibujar if shutil.which("brickrun") else None)
    servidor = crear_servidor(cuerpo, _leer(a.codigo), a.puerto, a.cert, a.clave,
                              voz=Voz(a.voz), pantalla=pantalla)
    print("Cuerpo EV3 listo en https://0.0.0.0:{} | conectado: {}".format(
        a.puerto, json.dumps(cuerpo.hw.puertos(), ensure_ascii=False)))
    sys.stdout.flush()
    try:
        servidor.serve_forever()
    finally:
        cuerpo.detener()


if __name__ == "__main__":
    main()
