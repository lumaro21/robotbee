"""El EV3 como cuerpo, por WiFi: le manda comandos HTTPS al servidor que corre en el EV3.

Las cuentas (centímetros a grados de rueda, giros) se hacen aquí en el PC; los reflejos
(frenar ante un obstáculo o un choque) los hace el EV3 solo, sin esperar a la red.
"""
from __future__ import annotations

import math
import threading
import time

from robot.config import Config
from robot.cuerpo.base import (
    COLORES_LUZ, EMOCIONES, MAX_AVANCE_CM, MAX_GIRO_GRADOS, Cuerpo, ErrorRobot, Movimiento,
    Odometria, validar_opcion, validar_rango,
)
from robot.ev3_red.cliente import ClienteEV3, ErrorEV3Red
from robot.ev3_red.llaves import CARPETA, asegurar_codigo

GRADOS_POR_SEG_AL_100 = 1000  # velocidad máxima aproximada de un motor grande
REBUSCAR_CADA_S = 20  # si el EV3 no contesta, buscarlo en la red como mucho cada tanto
# Si el EV3 no contestó, durante este rato las órdenes fallan enseguida en vez de esperar cada
# una su tiempo (con el WiFi caído, una respuesta de Claude llegó a tardar 3,5 minutos).
CAIDO_S = 15
ESPERA_S = 8  # lo que espera una orden rápida (sensores, pantalla); los movimientos, más


def distancia_de_frenado(base_cm: float, velocidad: int) -> float:
    """Más rápido, frena desde más lejos: a 30 % la de siempre; a 100 %, unos 17 cm más."""
    return base_cm + max(0, velocidad - 30) * 0.25


def _limitar(v: float, minimo: int, maximo: int) -> int:
    return int(max(minimo, min(maximo, abs(v))))


def _numero(x: float) -> str:
    """20.0 -> "20", 12.5 -> "12,5" (así lo lee bien la voz en español)."""
    x = abs(x)
    return str(round(x)) if abs(x - round(x)) < 0.05 else f"{x:.1f}".replace(".", ",")


def frase_avanzar(cm: float) -> str:
    unidad = "centímetro" if _numero(cm) == "1" else "centímetros"
    return f"{'Avanzo' if cm > 0 else 'Retrocedo'} {_numero(cm)} {unidad}"


def frase_girar(grados: float) -> str:
    lado = "derecha" if grados > 0 else "izquierda"
    return f"Giro {_numero(grados)} grados a la {lado}"


def pantalla_avanzar(cm: float) -> dict:
    """Lo que se ve en la pantalla del EV3 (corto: caben unos 20 caracteres)."""
    return {"texto": f"{'Avanzo' if cm > 0 else 'Retrocedo'} {_numero(cm)} cm",
            "icono": "adelante" if cm > 0 else "atras"}


def pantalla_girar(grados: float) -> dict:
    return {"texto": f"Giro {_numero(grados)}°", "icono": "derecha" if grados > 0 else "izquierda"}


class CuerpoEV3Red(Cuerpo):
    tipo = "ev3"

    def __init__(self, cfg: Config, cliente: ClienteEV3 | None = None) -> None:
        self.cfg = cfg
        e = cfg.ev3
        self._izq, self._der = e.motor_izquierdo.upper(), e.motor_derecho.upper()
        if self._izq == self._der:
            raise ValueError("motor_izquierdo y motor_derecho deben ser puertos distintos")
        self._signo = -1 if e.invertir_motores else 1
        self._cliente = cliente
        self._cliente_propio = cliente is None  # en las pruebas el cliente viene armado
        self._buscando = threading.Lock()
        self._ultima_busqueda = -REBUSCAR_CADA_S
        self._caido_hasta = 0.0  # hasta cuándo se da por caída la conexión
        self.registro = print
        # Giroscopio (si hay uno conectado): dice cuánto giró de verdad, sin que las ruedas
        # patinen. None = todavía no se sabe si hay; el signo se ajusta solo según cómo esté puesto.
        self._con_giroscopio: bool | None = None
        self._signo_giroscopio = 1
        self.odometria = Odometria()
        # La pantalla se actualiza en otro hilo: nunca hace esperar al robot.
        self._pantalla_pendiente: dict = {}
        self._pantalla_cambio = threading.Condition()
        self._pantalla_hilo: threading.Thread | None = None
        self._cerrando = False

    # --- Conexión -------------------------------------------------------------

    def _c(self) -> ClienteEV3:
        if self._cliente is None:
            e = self.cfg.ev3
            certificado = CARPETA / "certificado.pem"
            if not e.ip or not certificado.exists():
                raise ErrorRobot("Falta instalar el servidor en el EV3: "
                                 "python -m robot.ev3_red instalar")
            self._cliente = ClienteEV3(e.ip, e.puerto_red, certificado, asegurar_codigo(),
                                       timeout_s=ESPERA_S)
        return self._cliente

    def _pedir(self, metodo: str, ruta: str, datos: dict | None = None,
               timeout_s: float | None = None, reintentar: bool = True) -> dict:
        if time.monotonic() < self._caido_hasta:
            raise ErrorRobot(f"El EV3 ({self.cfg.ev3.ip}) no está respondiendo: se cayó la "
                             "conexión hace un momento (¿WiFi débil?). No intentes más "
                             "movimientos por ahora; avísale a la persona.")
        try:
            r = self._c().pedir(metodo, ruta, datos, timeout_s, reintentar)
            self._caido_hasta = 0.0
            return r
        except ErrorEV3Red as ex:
            raise ErrorRobot(f"El EV3 dijo: {ex}") from ex
        except ConnectionError as ex:
            ip_vieja = self.cfg.ev3.ip
            if self._reubicar():
                if not reintentar:  # un movimiento no se repite solo: podría hacerse dos veces
                    raise ErrorRobot(f"El EV3 cambió de IP ({ip_vieja} → {self.cfg.ev3.ip}) y ya "
                                     "me reconecté. Repite la orden.") from ex
                try:
                    return self._c().pedir(metodo, ruta, datos, timeout_s, reintentar)
                except ErrorEV3Red as ex2:
                    raise ErrorRobot(f"El EV3 dijo: {ex2}") from ex2
                except ConnectionError:
                    pass
            self._caido_hasta = time.monotonic() + CAIDO_S  # las próximas fallan enseguida
            raise ErrorRobot(f"No pude hablar con el EV3 ({self.cfg.ev3.ip}). ¿Está encendido, "
                             f"en el WiFi y con su servidor corriendo? Detalle: {ex}") from ex

    def _reubicar(self) -> bool:
        """El EV3 no contesta: lo busca en la red (quizá cambió de IP). True si lo encontró
        en otra dirección y ya quedó listo para seguir."""
        if not self._cliente_propio:
            return False
        with self._buscando:
            if time.monotonic() - self._ultima_busqueda < REBUSCAR_CADA_S:
                return False
            self._ultima_busqueda = time.monotonic()
            from robot.ev3_red import descubrir
            certificado = CARPETA / "certificado.pem"
            if not certificado.exists():
                return False
            # Sin la IP vieja: acaba de fallar ahí
            ip = descubrir.buscar_servidor("", self.cfg.ev3.puerto_red, certificado,
                                           registro=lambda *_: None)
            if ip is None or ip == self.cfg.ev3.ip:
                return False
            self.registro(f"El EV3 apareció en {ip} (antes {self.cfg.ev3.ip}): me reconecto.")
            self.cfg.ev3.ip = ip
            try:
                from robot.config import guardar_valor
                guardar_valor("ev3", "ip", ip)
            except OSError:
                pass
            viejo, self._cliente = self._cliente, None
            if viejo is not None:
                viejo.cerrar()
            return True

    def cerrar(self) -> None:
        with self._pantalla_cambio:
            self._cerrando = True
            self._pantalla_cambio.notify_all()
        if self._cliente is not None:
            self._cliente.cerrar()

    # --- Pantalla del EV3 -----------------------------------------------------

    def _a_pantalla(self, **cambios) -> None:
        """Manda cambios a la pantalla sin esperar. Si se juntan varios, gana lo último."""
        if not self.cfg.ev3.pantalla:
            return
        with self._pantalla_cambio:
            if self._cerrando:
                return
            self._pantalla_pendiente.update(cambios)
            self._pantalla_cambio.notify()
            if self._pantalla_hilo is None:
                self._pantalla_hilo = threading.Thread(target=self._enviar_pantalla,
                                                       name="pantalla-ev3", daemon=True)
                self._pantalla_hilo.start()

    def _enviar_pantalla(self) -> None:
        while True:
            with self._pantalla_cambio:
                while not self._pantalla_pendiente and not self._cerrando:
                    self._pantalla_cambio.wait()
                if self._cerrando:
                    return
                datos, self._pantalla_pendiente = self._pantalla_pendiente, {}
            try:
                r = self._pedir("POST", "/pantalla", datos, timeout_s=5)
                if not r.get("encendida") and not r.get("cedida") and "encendida" not in datos:
                    # El EV3 se reinició y volvió a su menú sin que nadie saliera: se reabre.
                    self._pedir("POST", "/pantalla", {"encendida": True}, timeout_s=5)
            except ErrorRobot:
                pass  # la pantalla es un adorno: si el EV3 no responde, no pasa nada

    def encender_pantalla(self, encendida: bool = True) -> None:
        if encendida:
            self._a_pantalla(encendida=True, emocion="neutral", texto="")
            return
        if not self.cfg.ev3.pantalla:
            return
        try:  # al apagar el robot: el EV3 vuelve a su menú
            self._pedir("POST", "/pantalla", {"encendida": False}, timeout_s=3)
        except ErrorRobot:
            pass

    def mostrar_actividad(self, texto: str) -> None:
        self._a_pantalla(texto=texto, icono="")

    # --- Información ----------------------------------------------------------

    def info(self) -> dict:
        estado = self._pedir("GET", "/estado")
        puertos = estado.get("puertos", {})
        avisos = []
        for lado, puerto in (("izquierda", self._izq), ("derecha", self._der)):
            if not str(puertos.get(puerto, "")).startswith("motor"):
                avisos.append(f"La rueda {lado} está configurada en el puerto {puerto}, pero ahí "
                              "no hay motor. Revisa robot.toml o los cables.")
        if not ({"ultrasonido", "infrarrojo"} & set(puertos.values())):
            avisos.append("No hay sensor ultrasónico ni infrarrojo: el robot no puede frenar "
                          "solo ante obstáculos.")
        e = self.cfg.ev3
        for nombre, puerto, clases in (
                ("del frente", e.sensor_frente, ("ultrasonido", "infrarrojo")),
                ("de la izquierda", e.sensor_izquierda, ("ultrasonido", "infrarrojo")),
                ("de la derecha", e.sensor_derecha, ("ultrasonido", "infrarrojo")),
                ("del piso", e.sensor_piso, ("color",))):
            if puerto and puertos.get(puerto) not in clases:
                avisos.append(f"El sensor {nombre} está configurado en el puerto {puerto}, pero "
                              f"ahí hay {puertos.get(puerto) or 'nada'}. Revisa robot.toml.")
        pct = estado.get("bateria_pct")
        if pct is not None and pct < 15:
            avisos.append(f"Batería baja ({pct}%).")
        return {
            "cuerpo": "ev3 por WiFi",
            "conectado": puertos,
            "bateria_pct": pct,
            "bateria_v": estado.get("bateria_v"),
            "ruedas": {"izquierda": self._izq, "derecha": self._der,
                       "diametro_cm": self.cfg.ev3.diametro_rueda_cm,
                       "separacion_cm": self.cfg.ev3.distancia_entre_ruedas_cm},
            "distancia_seguridad_cm": self.cfg.distancia_seguridad_cm,
            "avisos": avisos,
            "pose": self.pose(),
        }

    def sensores(self) -> dict:
        e = self.cfg.ev3
        datos = self._pedir("GET", "/sensores" + (f"?piso={e.sensor_piso}" if e.sensor_piso
                                                   else ""))
        datos.pop("motores", None)
        distancias = datos.pop("distancias_cm", {}) or {}
        for clave, puerto in (("frente_cm", e.sensor_frente), ("izquierda_cm", e.sensor_izquierda),
                              ("derecha_cm", e.sensor_derecha)):
            if puerto and puerto in distancias:
                datos[clave] = distancias[puerto]
        if e.sensor_piso and datos.get("piso_reflejo_pct") is not None:
            datos["borde_adelante"] = datos["piso_reflejo_pct"] < e.piso_minimo_pct
        return datos

    # --- Movimiento -----------------------------------------------------------

    def _mover(self, grados_izq: int, grados_der: int, velocidad: int,
               vigilar: bool, frase: str = "",
               pantalla: dict | None = None) -> tuple[str, float, float]:
        """Mueve las ruedas (grados de rueda, + = hacia adelante). Devuelve lo que giraron."""
        v = _limitar(velocidad, 5, 100)
        segundos = max(abs(grados_izq), abs(grados_der)) / (GRADOS_POR_SEG_AL_100 * v / 100)
        timeout = 3 * segundos + 3
        datos = {
            "motores": {self._izq: grados_izq * self._signo, self._der: grados_der * self._signo},
            "velocidad": v,
            "vigilar_cm": distancia_de_frenado(self.cfg.distancia_seguridad_cm, v) if vigilar else None,
            "vigilar_tacto": True,
            "timeout_s": timeout,
        }
        e = self.cfg.ev3
        if e.sensor_frente:
            datos["puerto_frente"] = e.sensor_frente
        if e.sensor_piso:
            datos["piso"] = e.sensor_piso  # para que el EV3 lo lea como luz reflejada
            if vigilar:  # solo hacia adelante: el sensor del piso va al frente
                datos["vigilar_piso"] = {"puerto": e.sensor_piso, "minimo": e.piso_minimo_pct}
        if frase and self.cfg.ev3.hablar and not self.callado:
            datos["decir"] = frase  # lo dice la bocina del EV3 mientras se mueve
        if pantalla and self.cfg.ev3.pantalla:
            datos["pantalla"] = pantalla  # y lo muestra con una flecha en su pantalla
        r = self._pedir("POST", "/mover", datos, timeout_s=timeout + 10, reintentar=False)
        girado = r.get("grados", {})
        return (r.get("motivo", "ok"), girado.get(self._izq, 0) * self._signo,
                girado.get(self._der, 0) * self._signo)

    def avanzar(self, cm: float, velocidad: int = 30) -> Movimiento:
        validar_rango(cm, MAX_AVANCE_CM, "cm")
        if abs(cm) < 0.5:
            return Movimiento(True, "nada que hacer")
        diametro = self.cfg.ev3.diametro_rueda_cm
        grados = round(cm / (math.pi * diametro) * 360)
        self._antes_del_giroscopio = self._leer_giroscopio()
        motivo, gi, gd = self._mover(grados, grados, velocidad, vigilar=cm > 0,
                                     frase=frase_avanzar(cm), pantalla=pantalla_avanzar(cm))
        recorrido = (gi + gd) / 2 / 360 * math.pi * diametro
        g0 = self._antes_del_giroscopio
        deriva = self._giro_medido(g0)
        if deriva is not None and abs(deriva) < 45:
            # Al avanzar "derecho" también se tuerce un poco: mitad antes, mitad después
            self.odometria.girar(deriva / 2)
            self.odometria.avanzar(recorrido)
            self.odometria.girar(deriva / 2)
        else:
            self.odometria.avanzar(recorrido)
        return Movimiento(motivo == "ok", motivo, avance_cm=round(recorrido, 1))

    def girar(self, grados: float, velocidad: int = 30) -> Movimiento:
        validar_rango(grados, MAX_GIRO_GRADOS, "grados")
        if abs(grados) < 0.5:
            return Movimiento(True, "nada que hacer")
        diametro = self.cfg.ev3.diametro_rueda_cm
        separacion = self.cfg.ev3.distancia_entre_ruedas_cm
        pasos = round(grados * separacion / diametro)
        g0 = self._leer_giroscopio()
        # Girar a la derecha = rueda izquierda adelante y derecha atrás.
        motivo, gi, gd = self._mover(pasos, -pasos, velocidad, vigilar=False,
                                     frase=frase_girar(grados), pantalla=pantalla_girar(grados))
        girado = (gi - gd) / 2 * diametro / separacion  # lo que dicen las ruedas
        medido = self._giro_medido(g0, girado)
        if medido is not None:
            girado = medido  # el giroscopio no se engaña si las ruedas patinan
        self.odometria.girar(girado)
        return Movimiento(motivo == "ok", motivo, giro_grados=round(girado, 1))

    def detener(self) -> None:
        self._pedir("POST", "/detener", {}, timeout_s=5)

    _antes_del_giroscopio: float | None = None

    def _leer_giroscopio(self) -> float | None:
        """El ángulo del giroscopio, o None si no hay (se averigua una sola vez)."""
        if self._con_giroscopio is False:
            return None
        try:
            g = self._pedir("GET", "/sensores").get("giroscopio_grados")
        except ErrorRobot:
            return None
        if self._con_giroscopio is None:
            self._con_giroscopio = g is not None
            if g is not None:
                self.registro("Giroscopio conectado: lo uso para saber hacia dónde miro.")
        return g

    def _giro_medido(self, antes: float | None, ruedas: float | None = None) -> float | None:
        """Cuánto giró según el giroscopio (+ = derecha), o None si no hay."""
        if antes is None:
            return None
        despues = self._leer_giroscopio()
        if despues is None:
            return None
        medido = (despues - antes) * self._signo_giroscopio
        # Si está montado al revés, mide al revés: las ruedas lo delatan en un giro claro
        if ruedas is not None and abs(ruedas) > 20 and abs(medido) > 10 and medido * ruedas < 0:
            self._signo_giroscopio *= -1
            medido = -medido
            self.registro("El giroscopio estaba al revés: ya lo tengo en cuenta.")
        return medido

    # --- Expresión ------------------------------------------------------------

    def pitar(self, frecuencia: int = 880, ms: int = 200) -> None:
        self._pedir("POST", "/pitar", {"frecuencia": _limitar(frecuencia, 250, 10000),
                                       "ms": _limitar(ms, 10, 3000)})

    def melodia(self, notas: list[tuple[int, int]], repetir: bool = True) -> None:
        """Toca la melodía por la bocina del EV3 (en bucle) mientras hace otras cosas."""
        self.parar_melodia()
        datos = {"notas": [[int(f), int(ms)] for f, ms in notas], "repetir": repetir}
        try:
            self._c().pedir("POST", "/melodia", datos, ESPERA_S, True)
            return
        except ErrorEV3Red as ex:
            if ex.estado != 404:
                raise ErrorRobot(f"El EV3 dijo: {ex}") from ex
        except ConnectionError:
            self._pedir("POST", "/melodia", datos)  # el manejo normal de la conexión caída
            return
        # El servidor del EV3 es de antes (sin /melodia): el PC le manda nota por nota.
        self.registro("El EV3 tiene el servidor viejo: la melodía va nota por nota. Para que "
                      "suene pareja, actualízalo: python -m robot.ev3_red instalar")
        self._melodia_pc = threading.Event()
        parar = self._melodia_pc

        def bucle() -> None:
            while not parar.is_set():
                for f, ms in notas:
                    if parar.is_set():
                        return
                    if f > 0:
                        try:
                            self.pitar(f, int(ms * 0.88))
                        except ErrorRobot:
                            parar.set()
                            return
                    parar.wait(ms / 1000)
                if not repetir:
                    return

        threading.Thread(target=bucle, name="melodia-pc", daemon=True).start()

    def parar_melodia(self) -> None:
        if self._melodia_pc is not None:
            self._melodia_pc.set()
            self._melodia_pc = None
            return
        try:
            self._pedir("POST", "/melodia", {"detener": True}, timeout_s=3)
        except ErrorRobot:
            pass  # viejo o caído: no hay nada sonando que parar

    _melodia_pc: threading.Event | None = None

    def expresar(self, emocion: str) -> None:
        validar_opcion(emocion, EMOCIONES, "Emoción")
        self._a_pantalla(emocion=emocion)  # los ojos del EV3 imitan a los del iPhone

    def luz(self, color: str, parpadeo: bool = False) -> None:
        validar_opcion(color, COLORES_LUZ, "Color")
        self._pedir("POST", "/luz", {"color": color, "parpadeo": parpadeo})
