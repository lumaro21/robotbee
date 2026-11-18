"""Modo exploración: el robot anda solo por la casa esquivando obstáculos hasta que le digan
"¡para!". Todo lo decide este PC con el sensor de distancia: no gasta créditos de Claude.

Cómo se mueve:
- Avanza en pasos cortos y, antes de cada paso, mira la distancia al frente.
- Si hay algo cerca, mira a un lado y al otro y sigue por donde haya más espacio; si está
  todo cerrado, da media vuelta.
- Si choca con algo que el sensor no vio (las ruedas se atascan), retrocede un poco y gira.
- De vez en cuando gira un poco al azar, para no quedarse yendo y viniendo por el mismo camino.

Se detiene con "¡para!" (o cualquier movimiento a mano), con poca batería, si se queda
encerrado o después de max_minutos.
"""
from __future__ import annotations

import random
import threading
import time

from robot.config import ConfigExplorar
from robot.cuerpo.base import ErrorRobot

ANGULO_MIRAR = 60  # cuánto gira para mirar a cada lado cuando algo le cierra el paso
RETROCESO_CM = 8  # tras un choque: poco, porque no ve hacia atrás
MAX_FALLOS = 3  # errores seguidos hablando con el cuerpo antes de rendirse
MAX_ESQUIVES_SIN_AVANZAR = 5  # si da vueltas sin poder avanzar, está encerrado


def distancia_al_frente(sensores: dict) -> float | None:
    """La distancia al frente en cm, con el sensor que tenga (o None si no tiene)."""
    if sensores.get("ultrasonido_cm") is not None:
        return float(sensores["ultrasonido_cm"])
    if sensores.get("infrarrojo_proximidad_pct") is not None:
        return float(sensores["infrarrojo_proximidad_pct"]) * 0.7  # 100% son unos 70 cm
    return None


class Explorador:
    def __init__(self, cuerpo, cfg: ConfigExplorar | None = None, registro=print, decir=None,
                 azar: random.Random | None = None, reloj=time.monotonic,
                 max_pasos: int | None = None) -> None:
        self.cuerpo = cuerpo
        self.cfg = cfg or ConfigExplorar()
        self.registro = registro
        self.decir = decir or (lambda texto: None)  # para avisar si para por su cuenta
        self.azar = azar or random.Random()
        self._reloj = reloj
        self.max_pasos = max_pasos  # para pruebas y para el robot simulado
        self._parar = threading.Event()
        self._hilo: threading.Thread | None = None
        self._candado = threading.Lock()
        self._inicio = 0.0
        self._fin = 0.0
        self.pasos = 0
        self.recorrido_cm = 0.0
        self.esquivados = 0
        self.motivo_fin = ""

    # --- Encender y apagar ----------------------------------------------------

    @property
    def activo(self) -> bool:
        return self._hilo is not None and self._hilo.is_alive()

    def explorar(self, activar: bool) -> dict:
        """Lo que usa la herramienta de Claude: True empieza, False detiene."""
        if activar:
            return self.iniciar()
        self.detener()
        return self.estado()

    def iniciar(self) -> dict:
        with self._candado:
            if self.activo:
                return self.estado()
            sensores = self.cuerpo.sensores()  # si el cuerpo no responde, el error sube
            if distancia_al_frente(sensores) is None:
                raise ErrorRobot("No tengo sensor de distancia al frente: no puedo andar solo "
                                 "sin chocar. Conecta el sensor infrarrojo o el ultrasónico.")
            bateria = sensores.get("bateria_pct")
            if bateria is not None and bateria < self.cfg.bateria_min_pct:
                raise ErrorRobot(f"Tengo poca batería ({bateria}%): mejor cárgame antes de "
                                 "explorar.")
            self._preparar()
            self._parar.clear()
            self.pasos, self.recorrido_cm, self.esquivados = 0, 0.0, 0
            self.motivo_fin = ""
            self._inicio = self._fin = self._reloj()
            self._hilo = threading.Thread(target=self._bucle, name="explorar", daemon=True)
            self._hilo.start()
        self.registro("Explorando: ando solo hasta que me digan «para».")
        return self.estado()

    def detener(self, esperar_s: float = 5.0) -> bool:
        """Para la exploración. Devuelve True si estaba explorando."""
        hilo = self._hilo
        if hilo is None or not hilo.is_alive():
            return False
        self._parar.set()
        limite = time.monotonic() + esperar_s
        while True:
            # Se repite: si un paso empezó justo después del primer "detener", también se frena.
            try:
                self.cuerpo.detener()
            except ErrorRobot:
                pass
            if hilo is threading.current_thread():
                break
            hilo.join(0.5)
            if not hilo.is_alive() or time.monotonic() > limite:
                break
        return True

    def estado(self) -> dict:
        fin = self._reloj() if self.activo else self._fin
        return {
            "explorando": self.activo,
            "minutos": round(max(0.0, fin - self._inicio) / 60, 1) if self._inicio else 0.0,
            "pasos": self.pasos,
            "recorrido_cm": round(self.recorrido_cm),
            "obstaculos_esquivados": self.esquivados,
            "por_que_paro": self.motivo_fin,
            "como_detenerlo": "decir «para» o «alto», o explorar(false)",
        }

    # --- El paseo -------------------------------------------------------------

    def _bucle(self) -> None:
        c = self.cuerpo
        c.callado = True  # que no anuncie "Avanzo 30 centímetros" en cada paso
        motivo = ""
        try:
            self._adornos(empezando=True)
            motivo = self._pasear()
        except Exception as e:  # nunca dejar los motores andando por un error raro
            motivo = f"tuve un problema: {e}"
        finally:
            c.callado = False
            pedido = self._parar.is_set()
            self.motivo_fin = "me pidieron parar" if pedido else motivo
            self._fin = self._reloj()
            if not pedido:
                try:
                    c.detener()
                except ErrorRobot:
                    pass
            self._adornos(empezando=False)
            self.registro(f"Dejé de explorar ({self.motivo_fin}): {self.pasos} pasos, "
                          f"{round(self.recorrido_cm)} cm, {self.esquivados} obstáculos esquivados.")
            if not pedido:
                self.decir(self._frase_final(self.motivo_fin))

    # --- Ganchos para los modos que andan buscando algo (robot.buscar) --------

    def _preparar(self) -> None:
        """Justo antes de arrancar (puede lanzar ErrorRobot para no arrancar)."""

    def _revisar(self) -> str | None:
        """Antes de cada paso: un motivo para terminar (por ejemplo, "encontré a Lu") o None."""
        return None

    def _frase_final(self, motivo: str) -> str:
        return f"Dejo de explorar: {motivo}."

    def _pasear(self) -> str:
        """Anda hasta que algo lo detenga. Devuelve el motivo."""
        cfg = self.cfg
        rectos, desvio_en = 0, self.azar.randint(3, 6)
        fallos, esquives_sin_avanzar = 0, 0
        while not self._parar.is_set():
            if cfg.max_minutos and self._reloj() - self._inicio > cfg.max_minutos * 60:
                return f"ya llevaba {cfg.max_minutos:g} minutos explorando"
            if self.max_pasos is not None and self.pasos >= self.max_pasos:
                return f"ya di {self.pasos} pasos"
            if esquives_sin_avanzar >= MAX_ESQUIVES_SIN_AVANZAR:
                return "estoy encerrado y no encuentro por dónde seguir"
            try:
                fin = self._revisar()
                if fin:
                    return fin
                sensores = self.cuerpo.sensores()
                bateria = sensores.get("bateria_pct")
                if bateria is not None and bateria < cfg.bateria_min_pct:
                    return f"me queda poca batería ({bateria}%)"
                d = distancia_al_frente(sensores)
                if d is None:
                    raise ErrorRobot("no pude leer el sensor de distancia")
                if self._parar.is_set():
                    break
                if d < cfg.distancia_giro_cm:
                    self._esquivar()
                    esquives_sin_avanzar += 1
                    rectos = 0
                elif rectos >= desvio_en:  # un pequeño desvío al azar para recorrer más
                    self._girar(self.azar.choice((-1, 1)) * self.azar.uniform(20, 45))
                    rectos, desvio_en = 0, self.azar.randint(3, 6)
                else:
                    paso = min(cfg.paso_cm, max(5.0, d - cfg.distancia_giro_cm + 5))
                    m = self.cuerpo.avanzar(paso, cfg.velocidad)
                    self.pasos += 1
                    self.recorrido_cm += max(0.0, m.avance_cm)
                    if m.avance_cm > 5:
                        esquives_sin_avanzar = 0
                    if m.completado:
                        rectos += 1
                    elif "detenido" in m.motivo:
                        break
                    elif "obstáculo" in m.motivo:
                        self._esquivar()
                        esquives_sin_avanzar += 1
                        rectos = 0
                    else:  # chocó con algo que el sensor no vio o las ruedas se atascaron
                        self._desatascar()
                        esquives_sin_avanzar += 1
                        rectos = 0
                fallos = 0
            except ErrorRobot as e:
                fallos += 1
                if fallos >= MAX_FALLOS:
                    return f"no logro comunicarme con mi cuerpo ({e})"
                self._parar.wait(1.0)
        return "me pidieron parar"

    def _medir(self) -> float:
        d = distancia_al_frente(self.cuerpo.sensores())
        return 0.0 if d is None else d

    def _girar(self, grados: float) -> None:
        if not self._parar.is_set():
            self.cuerpo.girar(grados, 30)

    def _esquivar(self) -> None:
        """Mira a un lado y al otro, y sigue por donde haya más espacio."""
        self.esquivados += 1
        libre = self.cfg.distancia_giro_cm + 10
        lado = self.azar.choice((-1, 1))
        self._girar(lado * ANGULO_MIRAR)
        primero = self._medir()
        if primero >= libre or self._parar.is_set():
            return
        self._girar(-2 * lado * ANGULO_MIRAR)
        segundo = self._medir()
        if segundo >= libre or self._parar.is_set():
            return
        if primero > segundo and primero >= self.cfg.distancia_giro_cm:
            self._girar(2 * lado * ANGULO_MIRAR)  # el primer lado era mejor: vuelve allá
        elif segundo < self.cfg.distancia_giro_cm:
            self._girar(-lado * (180 - ANGULO_MIRAR))  # todo cerrado: media vuelta

    def _desatascar(self) -> None:
        if self._parar.is_set():
            return
        self.cuerpo.avanzar(-RETROCESO_CM, self.cfg.velocidad)
        self._girar(self.azar.choice((-1, 1)) * self.azar.uniform(90, 150))

    def _adornos(self, empezando: bool) -> None:
        """Luz, ojos y pantalla: que se note que anda solo. Si fallan, no pasa nada."""
        c = self.cuerpo
        for accion in ((lambda: c.luz("verde", parpadeo=True), lambda: c.expresar("feliz"),
                        lambda: c.mostrar_actividad("Explorando..."))
                       if empezando else
                       (lambda: c.luz("apagada"), lambda: c.expresar("neutral"),
                        lambda: c.mostrar_actividad(""))):
            try:
                accion()
            except Exception:
                pass
