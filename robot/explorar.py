"""Modo exploración: el robot anda solo por la casa esquivando obstáculos hasta que le digan
"¡para!". Todo lo decide este PC con el sensor de distancia: no gasta créditos de Claude.

Cómo se mueve:
- Avanza en pasos cortos y, antes de cada paso, mira la distancia al frente.
- Si hay algo cerca, mira a un lado y al otro y sigue por donde haya más espacio; si está
  todo cerrado, da media vuelta.
- Si choca con algo que el sensor no vio (las ruedas se atascan), retrocede un poco y gira.
- Si tiene sensor del piso y ve un borde (una escalera), retrocede y se da la vuelta.
- Si tiene sensores a los lados, los usa para elegir hacia dónde girar sin tener que mirar.
- De vez en cuando gira un poco al azar, para no quedarse yendo y viniendo por el mismo camino.

Se detiene con "¡para!" (o cualquier movimiento a mano), con poca batería, si se queda
encerrado o después de max_minutos.

"Vuelve a casa" (volver) lo lleva de regreso al punto donde arrancó el programa, con las
cuentas de lo que se ha movido (odometría) y esquivando lo que encuentre por el camino.
"""
from __future__ import annotations

import math
import random
import threading
import time

from robot.config import ConfigExplorar
from robot.cuerpo.base import ErrorRobot, normalizar_angulo
from robot.vision.lugares import a_lugar, con_articulo

ANGULO_MIRAR = 60  # cuánto gira para mirar a cada lado cuando algo le cierra el paso
RETROCESO_CM = 8  # tras un choque: poco, porque no ve hacia atrás
MAX_FALLOS = 3  # errores seguidos hablando con el cuerpo antes de rendirse
MAX_ESQUIVES_SIN_AVANZAR = 5  # si da vueltas sin poder avanzar, está encerrado
RETROCESO_BORDE_CM = 10  # ante un borde: hacia atrás es seguro, de ahí venía
LLEGADA_CM = 15  # al volver, tan cerca del punto de partida ya cuenta como llegar
LLEGADA_LUGAR_CM = 40  # un lugar (la cocina) es una zona, no un punto exacto
MAX_TRAMOS_VOLVER = 200
CORTE_CM = 25  # al volver: si el camino pasó dos veces por aquí, se salta la vuelta del medio


def distancia_al_frente(sensores: dict) -> float | None:
    """La distancia al frente en cm, con el sensor que tenga (o None si no tiene)."""
    if sensores.get("frente_cm") is not None:  # el que robot.toml dice que mira al frente
        return float(sensores["frente_cm"])
    if sensores.get("ultrasonido_cm") is not None:
        return float(sensores["ultrasonido_cm"])
    if sensores.get("infrarrojo_proximidad_pct") is not None:
        return float(sensores["infrarrojo_proximidad_pct"]) * 0.7  # 100% son unos 70 cm
    return None


class _SinCamino(Exception):
    """Algo obliga a dejar de volver (por ejemplo, poca batería)."""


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
        self.modo = "explorar"  # o "volver" (al punto de partida)
        self.llego = False
        self._ultimos: dict = {}  # los últimos sensores leídos
        self.destino: dict | None = None  # al ir a un lugar: {"lugar", "x_cm", "y_cm"}
        self.velocidad = self.cfg.velocidad  # la de la orden de ahora (de 5 a 100)
        self._velocidad_pedida: int | None = None

    # --- Encender y apagar ----------------------------------------------------

    @property
    def activo(self) -> bool:
        return self._hilo is not None and self._hilo.is_alive()

    def explorar(self, activar: bool, velocidad: int | None = None) -> dict:
        """Lo que usa la herramienta de Claude: True empieza, False detiene."""
        if activar:
            return self.iniciar(velocidad)
        self.detener()
        return self.estado()

    def _pedir_velocidad(self, velocidad: int | None) -> None:
        if velocidad is not None:
            self._velocidad_pedida = velocidad

    def iniciar(self, velocidad: int | None = None) -> dict:
        """Explorar: andar solo hasta que le digan que pare."""
        self._pedir_velocidad(velocidad)
        return self._arrancar("explorar")

    def volver(self, velocidad: int | None = None) -> dict:
        """Volver al punto donde arrancó (si estaba explorando, deja de explorar)."""
        self._pedir_velocidad(velocidad)
        if self.activo and self.modo != "volver":
            self.detener()
        return self._arrancar("volver")

    def ir_a(self, lugar: str, velocidad: int | None = None) -> dict:
        """Ir a un lugar del mapa de la casa ("cocina"). Necesita el mapa (robot.mapa_casa)."""
        self._pedir_velocidad(velocidad)
        mapa = getattr(self.cuerpo, "mapa_casa", None)
        if mapa is None:
            raise ErrorRobot("No tengo el mapa de la casa activado.")
        from robot.vision.lugares import interpretar
        nombre = interpretar(lugar) or " ".join(lugar.lower().split())
        o = self.cuerpo.odometria
        destino = mapa.donde_esta(nombre, (o.x, o.y))
        if destino is None:
            conocidos = sorted({l["lugar"] for l in mapa.lugares})
            raise ErrorRobot(f"Todavía no sé dónde queda {con_articulo(nombre)}. " + (
                f"En el mapa tengo: {', '.join(conocidos)}." if conocidos
                else "Pídeme primero que explore la casa para aprenderla."))
        if self.activo:
            self.detener()
        self.destino = destino
        return self._arrancar("ir")

    def distancia_al_inicio(self) -> float:
        o = self.cuerpo.odometria
        x0, y0 = o.rastro[0]
        return math.hypot(o.x - x0, o.y - y0)

    def _velocidad_de(self, modo: str) -> int:
        """La pedida en la orden o, si no se dijo, la de siempre (al seguir, rápido)."""
        pedida = self._velocidad_pedida
        if pedida is None:
            pedida = (getattr(self.cfg, "velocidad_seguir", 100) if modo == "seguir"
                      else self.cfg.velocidad)
        return int(max(5, min(100, pedida)))

    def _arrancar(self, modo: str) -> dict:
        try:
            return self._arrancar_con(modo)
        finally:
            self._velocidad_pedida = None  # la próxima orden empieza otra vez sin pedido

    def _arrancar_con(self, modo: str) -> dict:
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
            self.modo, self.llego = modo, False
            self.velocidad = self._velocidad_de(modo)
            self._inicio = self._fin = self._reloj()
            self._hilo = threading.Thread(target=self._bucle, name="explorar", daemon=True)
            self._hilo.start()
        self.registro({"explorar": "Explorando: ando solo hasta que me digan «para».",
                       "volver": "Vuelvo al punto de partida.",
                       "seguir": "Siguiendo a una persona.",
                       "ir": f"Voy {a_lugar((self.destino or {}).get('lugar', '?'))}."
                       }.get(modo, f"Modo {modo}."))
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
            "modo": {"volver": "volviendo al punto de partida",
                     "ir": f"yendo {a_lugar((self.destino or {}).get('lugar', '?'))}"
                     }.get(self.modo, "explorando"),
            "llego": self.llego if self.modo in ("volver", "ir") else None,
            "velocidad_pct": self.velocidad,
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
            tareas = {"explorar": self._pasear, "volver": self._volver, "ir": self._ir,
                      **self._otras_tareas()}
            motivo = tareas[self.modo]()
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
            que = {"volver": "volver", "seguir": "seguir", "ir": "ir"}.get(self.modo, "explorar")
            self.registro(f"Dejé de {que} ({self.motivo_fin}): {self.pasos} pasos, "
                          f"{round(self.recorrido_cm)} cm, {self.esquivados} obstáculos esquivados.")
            if not pedido:
                self.decir(self._frase_final(self.motivo_fin))

    # --- Ganchos para los modos que andan buscando algo (robot.buscar) --------

    def _otras_tareas(self) -> dict:
        """Modos extra de las clases hijas: {"seguir": self._seguir}."""
        return {}

    def _preparar(self) -> None:
        """Justo antes de arrancar (puede lanzar ErrorRobot para no arrancar)."""

    def _revisar(self) -> str | None:
        """Antes de cada paso: un motivo para terminar (por ejemplo, "encontré a Lu") o None."""
        return None

    def _frase_final(self, motivo: str) -> str:
        if self.modo == "ir":
            lugar = a_lugar((self.destino or {}).get("lugar", "?"))
            return (f"Llegué {lugar}." if self.llego
                    else f"No pude llegar {lugar}: {motivo}.")
        if self.modo == "volver":
            return ("Llegué al punto de partida." if self.llego
                    else f"No pude volver al punto de partida: {motivo}.")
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
                self._ultimos = sensores
                bateria = sensores.get("bateria_pct")
                if bateria is not None and bateria < cfg.bateria_min_pct:
                    return f"me queda poca batería ({bateria}%)"
                d = distancia_al_frente(sensores)
                if d is None:
                    raise ErrorRobot("no pude leer el sensor de distancia")
                if self._parar.is_set():
                    break
                if sensores.get("borde_adelante"):
                    self._alejarse_del_borde()
                    esquives_sin_avanzar += 1
                    rectos = 0
                elif d < cfg.distancia_giro_cm:
                    self._esquivar()
                    esquives_sin_avanzar += 1
                    rectos = 0
                elif rectos >= desvio_en:  # un pequeño desvío al azar para recorrer más
                    self._girar(self.azar.choice((-1, 1)) * self.azar.uniform(20, 45))
                    rectos, desvio_en = 0, self.azar.randint(3, 6)
                else:
                    paso = min(cfg.paso_cm, max(5.0, d - cfg.distancia_giro_cm + 5))
                    m = self.cuerpo.avanzar(paso, self.velocidad)
                    self.pasos += 1
                    self.recorrido_cm += max(0.0, m.avance_cm)
                    if m.avance_cm > 5:
                        esquives_sin_avanzar = 0
                    if m.completado:
                        rectos += 1
                    elif "detenido" in m.motivo:
                        break
                    elif "me caí" in m.motivo:
                        return m.motivo
                    elif "borde" in m.motivo:
                        self._alejarse_del_borde()
                        esquives_sin_avanzar += 1
                        rectos = 0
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
            # Los giros, sin pasarse de 50: rápidos se pasan de largo y el rumbo se corre
            self.cuerpo.girar(grados, min(max(self.velocidad, 20), 50))

    def _esquivar(self) -> None:
        """Mira a un lado y al otro, y sigue por donde haya más espacio."""
        self.esquivados += 1
        libre = self.cfg.distancia_giro_cm + 10
        lado = self.azar.choice((-1, 1))
        izq, der = self._ultimos.get("izquierda_cm"), self._ultimos.get("derecha_cm")
        if izq is not None and der is not None:
            # Con sensores a los lados ya sabe hacia dónde hay espacio, sin girar a mirar
            lado = 1 if der >= izq else -1
            if max(izq, der) >= libre:
                self._girar(lado * 80)
                return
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

    def _alejarse_del_borde(self) -> None:
        """Un borde adelante (una escalera): retrocede y se da la vuelta."""
        self.esquivados += 1
        self.registro("¡Un borde! Me alejo.")
        if self._parar.is_set():
            return
        self.cuerpo.avanzar(-RETROCESO_BORDE_CM, self.velocidad)
        self._girar(self.azar.choice((-1, 1)) * self.azar.uniform(120, 180))

    def _rodear(self) -> None:
        """Tras esquivar algo: avanza un poco por el lado libre antes de volver a apuntar."""
        if self._parar.is_set():
            return
        s = self.cuerpo.sensores()
        self._ultimos = s
        d = distancia_al_frente(s)
        if s.get("borde_adelante") or d is None or d <= self.cfg.distancia_giro_cm:
            return
        m = self.cuerpo.avanzar(min(self.cfg.paso_cm, d - self.cfg.distancia_giro_cm + 5),
                                self.velocidad)
        self.pasos += 1
        self.recorrido_cm += max(0.0, m.avance_cm)

    def _migas(self) -> list[tuple[float, float]]:
        """El camino de vuelta: el recorrido al revés (por ahí ya pasó, así que está libre),
        sin las vueltas del medio cuando pasó dos veces cerca del mismo lugar."""
        puntos = list(self.cuerpo.odometria.rastro)
        camino, k = [], len(puntos) - 1
        while k > 0:
            # El punto más antiguo cerca de este: lo que hizo entre medio era una vuelta
            k = next(j for j in range(k) if math.dist(puntos[j], puntos[k]) <= CORTE_CM
                     or j == k - 1)
            camino.append(puntos[k])
        return camino or [puntos[0]]

    def _volver(self) -> str:
        """Va al punto de partida siguiendo sus pasos al revés, esquivando lo que encuentre.
        Si ve el camino directo despejado, va derecho."""
        x0, y0 = self.cuerpo.odometria.rastro[0]
        return self._navegar(x0, y0, self._migas(), LLEGADA_CM, "llegué al punto de partida",
                             "no encontré el camino de vuelta")

    def _ir(self) -> str:
        """Va a un lugar del mapa (la cocina...) por la ruta que calcula el mapa; si algo le
        cierra el paso, el mapa lo aprende y calcula otra ruta."""
        x, y = self.destino["x_cm"], self.destino["y_cm"]
        mapa, o = self.cuerpo.mapa_casa, self.cuerpo.odometria

        def ruta():
            return mapa.ruta((o.x, o.y), (x, y)) or [(x, y)]

        return self._navegar(x, y, ruta(), LLEGADA_LUGAR_CM,
                             f"llegué {a_lugar(self.destino['lugar'])}",
                             "no encontré el camino", replanear=ruta)

    def _navegar(self, x0: float, y0: float, migas: list, llegada: float, al_llegar: str,
                 sin_camino: str, replanear=None) -> str:
        """Va a (x0, y0) pasando por las migas (puntos intermedios). Con replanear, cada vez
        que algo le cierra el paso pide puntos nuevos."""
        cfg, o = self.cfg, self.cuerpo.odometria
        i, fallos = 0, 0
        for _ in range(MAX_TRAMOS_VOLVER):
            if self._parar.is_set():
                return "me pidieron parar"
            if cfg.max_minutos and self._reloj() - self._inicio > cfg.max_minutos * 60:
                return f"ya llevaba {cfg.max_minutos:g} minutos intentándolo"
            falta = math.hypot(x0 - o.x, y0 - o.y)
            if falta <= llegada:
                self.llego = True
                return al_llegar
            while i < len(migas) - 1 and math.dist(migas[i], (o.x, o.y)) <= LLEGADA_CM:
                i += 1  # esa miga ya quedó atrás
            bloqueado = False
            try:
                # ¿Se ve el destino, sin nada en medio? Entonces va directo.
                directo = self._apuntar(x0, y0)
                d = self._leer_frente()
                if d is not None and not (directo and d >= falta + 5):
                    tx, ty = migas[i]
                    self._apuntar(tx, ty)
                    d = self._leer_frente()
                    objetivo = math.dist((tx, ty), (o.x, o.y))
                else:
                    objetivo = falta
                if d is None:  # había un borde: ya se alejó
                    bloqueado = True
                elif d < min(cfg.distancia_giro_cm, objetivo):
                    self._esquivar()
                    self._rodear()
                    bloqueado = True
                else:
                    m = self.cuerpo.avanzar(min(objetivo, cfg.paso_cm,
                                                max(5.0, d - cfg.distancia_giro_cm + 5)),
                                            self.velocidad)
                    self.pasos += 1
                    self.recorrido_cm += max(0.0, m.avance_cm)
                    if not m.completado:
                        if "detenido" in m.motivo:
                            return "me pidieron parar"
                        if "me caí" in m.motivo:
                            return m.motivo
                        if "borde" in m.motivo:
                            self._alejarse_del_borde()
                        elif "obstáculo" in m.motivo:
                            self._esquivar()
                        else:
                            self._desatascar()
                        self._rodear()
                        bloqueado = True
                fallos = 0
            except _SinCamino as e:
                return str(e)
            except ErrorRobot as e:
                fallos += 1
                if fallos >= MAX_FALLOS:
                    return f"no logro comunicarme con mi cuerpo ({e})"
                self._parar.wait(1.0)
            if bloqueado and replanear is not None:
                migas, i = replanear(), 0
        return sin_camino

    def _apuntar(self, x: float, y: float) -> bool:
        """Gira hacia ese punto. False si ya está encima de él."""
        o = self.cuerpo.odometria
        if math.hypot(x - o.x, y - o.y) < 1:
            return False
        giro = normalizar_angulo(math.degrees(math.atan2(y - o.y, x - o.x)) - o.rumbo)
        if abs(giro) > 5:
            self._girar(giro)
        return True

    def _leer_frente(self) -> float | None:
        """Lee los sensores: la distancia al frente, o None si hay un borde (ya se alejó)."""
        sensores = self.cuerpo.sensores()
        self._ultimos = sensores
        bateria = sensores.get("bateria_pct")
        if bateria is not None and bateria < self.cfg.bateria_min_pct:
            raise _SinCamino(f"me queda poca batería ({bateria}%)")
        if sensores.get("borde_adelante"):
            self._alejarse_del_borde()
            self._rodear()
            return None
        d = distancia_al_frente(sensores)
        if d is None:
            raise ErrorRobot("no pude leer el sensor de distancia")
        return d

    def _desatascar(self) -> None:
        if self._parar.is_set():
            return
        self.cuerpo.avanzar(-RETROCESO_CM, self.velocidad)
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
