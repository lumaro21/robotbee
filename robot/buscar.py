"""Modo buscar: "RobotBee, busca a Lu". Explora la casa mirando con la cámara del iPhone hasta
encontrar esa cara (o cualquier cara con "busca a alguien"), va hacia ella y la saluda.

Todo corre en este PC (las caras se reconocen con OpenCV): no gasta créditos de Claude.

- Al empezar y cada pocos pasos da una vuelta completa, mirando en 8 direcciones.
- Si ve a la persona, gira hasta tenerla al centro de la foto y se acerca en pasos cortos
  hasta quedar a medio metro (el sensor de distancia sigue frenándolo si algo está cerca).
- Si la pierde de vista, sigue buscando. Si no la encuentra en max_minutos, se rinde.
"""
from __future__ import annotations

import dataclasses
import math
import threading

from robot.comandos import normalizar
from robot.config import ConfigBuscar, ConfigExplorar
from robot.cuerpo.base import ErrorRobot
from robot.explorar import Explorador, distancia_al_frente
from robot.vision.seguimiento import ErrorSeguimiento, Seguimiento

VISTAS_POR_VUELTA = 8  # una vuelta completa = 8 giros de 45°
TAMANO_CERCA = 0.2  # una cara que ocupa la quinta parte de la foto está a menos de un metro
TAMANO_A_MANO = 0.1  # más pequeña que esto, está a más de metro y medio: lo de enfrente no es ella
MAX_FALLOS_CAMARA = 3
MAX_ACERCAMIENTOS = 8
ANCHO_CERCA = 0.55  # si su ropa ocupa tanto del ancho de la foto, ya está muy cerca: espera
ESPEJO_SEGUIDAS = 2  # tantas veces girando "hacia" la persona y alejándola = foto en espejo
MAX_VUELTAS_PERDIDO = 8  # perdida de vista: gira 45° cada vez, hasta dar una vuelta entera
MISMO_LUGAR_CM = 150  # dos anotaciones del mismo lugar a menos de esto son una sola
PALABRAS_ALGUIEN = {"alguien", "una persona", "personas", "gente", "quien sea", "cualquiera",
                    "alguna persona"}


class Buscador(Explorador):
    """Un Explorador que además sabe buscar caras. explorar(True) sigue siendo explorar a secas."""

    def __init__(self, cuerpo, celular=None, caras=None, cfg: ConfigExplorar | None = None,
                 cfg_buscar: ConfigBuscar | None = None, **kw) -> None:
        super().__init__(cuerpo, cfg, **kw)
        self.celular = celular
        self.caras = caras  # robot.vision.caras.Caras
        self.cfg_buscar = cfg_buscar or ConfigBuscar()
        self._cfg_explorar = self.cfg
        self.buscando = False
        self.objetivo: str | None = None  # el nombre, o None = cualquier persona
        self.encontrado: str | None = None
        self._ultima_vuelta = 0
        self._fallos_camara = 0
        self._motivo_camara = ""
        self.seguir_a: str | None = None  # a quién sigue (None = a quien lo mire primero)
        self.siguiendo: str | None = None  # a quién reconoció al empezar a seguir
        # Lugares de la casa que reconoció al explorar: [{"lugar": "cocina", "x_cm", "y_cm"}]
        self.etiquetador = None  # robot.vision.lugares.Etiquetador (se pone si hay clave)
        self.lugares: list[dict] = []
        self._candado_lugares = threading.Lock()
        self._ultimo_lugar = 0
        self._anotando = False

    # --- Encender -------------------------------------------------------------

    def conoce(self, nombre: str) -> str | None:
        """El nombre tal como lo aprendió ("María") a partir de lo que se dijo ("maria")."""
        if self.caras is None:
            return None
        buscado = normalizar(nombre)
        for conocido in self.caras.conocidas():
            n = normalizar(conocido)
            if buscado == n or buscado == n.split()[0]:
                return conocido
        return None

    @staticmethod
    def es_cualquiera(nombre: str | None) -> bool:
        return not nombre or normalizar(nombre) in PALABRAS_ALGUIEN

    def buscar(self, nombre: str | None = None, velocidad: int | None = None) -> dict:
        """Empieza a buscar a esa persona (o a cualquiera si no se da nombre)."""
        self._pedir_velocidad(velocidad)
        if self.caras is None or self.celular is None:
            raise ErrorRobot("Para buscar personas necesito la cámara del iPhone y los modelos "
                             "de caras de este PC.")
        objetivo = None
        if not self.es_cualquiera(nombre):
            objetivo = self.conoce(nombre)
            if objetivo is None:
                conocidas = ", ".join(self.caras.conocidas()) or "ninguna todavía"
                raise ErrorRobot(f"No conozco la cara de {nombre}. Las que conozco: {conocidas}. "
                                 "Para aprender una: «aprende mi cara, soy ...».")
        if self.activo:
            self.detener()  # si estaba explorando (o buscando a otra persona), empieza de nuevo
        self.buscando, self.objetivo, self.encontrado = True, objetivo, None
        self.cfg = dataclasses.replace(self._cfg_explorar,
                                       max_minutos=self.cfg_buscar.max_minutos)
        try:
            return super().iniciar()
        except ErrorRobot:
            self.buscando = False
            raise

    def iniciar(self, velocidad: int | None = None) -> dict:
        """Explorar a secas, sin buscar a nadie."""
        self._pedir_velocidad(velocidad)
        if not self.activo:
            self.buscando, self.objetivo, self.encontrado = False, None, None
            self.cfg = self._cfg_explorar
        return super().iniciar()

    def seguir(self, nombre: str | None = None, velocidad: int | None = None) -> dict:
        """Sigue a una persona: a esa (si se dice el nombre) o a la primera que lo mire.
        Por defecto va rápido (velocidad_seguir), para no quedarse atrás."""
        self._pedir_velocidad(velocidad)
        if self.caras is None or self.celular is None:
            raise ErrorRobot("Para seguir a alguien necesito la cámara del iPhone y los modelos "
                             "de caras de este PC.")
        objetivo = None
        if not self.es_cualquiera(nombre):
            objetivo = self.conoce(nombre)
            if objetivo is None:
                raise ErrorRobot(f"No conozco la cara de {nombre}, así que no sé a quién seguir.")
        if self.activo:
            self.detener()
        self.buscando, self.objetivo, self.encontrado = False, None, None
        self.seguir_a, self.siguiendo = objetivo, None
        self.cfg = self._cfg_explorar
        return self._arrancar("seguir")

    def _otras_tareas(self) -> dict:
        return {"seguir": self._seguir}

    def ir_a(self, lugar: str, velocidad: int | None = None) -> dict:
        self._pedir_velocidad(velocidad)
        if self.activo:
            self.detener()
        self.buscando, self.objetivo, self.encontrado = False, None, None
        self.cfg = self._cfg_explorar
        return super().ir_a(lugar)

    def volver(self, velocidad: int | None = None) -> dict:
        self._pedir_velocidad(velocidad)
        if not self.activo or self.modo != "volver":
            if self.activo:
                self.detener()
            self.buscando, self.objetivo, self.encontrado = False, None, None
            self.cfg = self._cfg_explorar
        return super().volver()

    def _preparar(self) -> None:
        if self.modo_pedido_seguir():
            self.celular.ultima_foto(max_edad_s=10)
            self._fallos_camara, self._motivo_camara = 0, ""
            return
        if not self.buscando:
            return
        self.celular.ultima_foto(max_edad_s=10)  # sin cámara no tiene sentido salir a buscar
        self._ultima_vuelta = -self.cfg_buscar.vuelta_cada_pasos  # la primera vuelta, ya
        self._fallos_camara, self._motivo_camara = 0, ""

    def modo_pedido_seguir(self) -> bool:
        # _preparar corre antes de que _arrancar fije self.modo: se mira lo que se pidió
        return self.seguir_a is not None or (not self.buscando and self._siguiente == "seguir")

    def _arrancar_con(self, modo: str) -> dict:
        self._siguiente = modo
        try:
            return super()._arrancar_con(modo)
        finally:
            self._siguiente = None

    _siguiente: str | None = None
    frases_juego: dict | None = None  # las pone robot.juegos durante las escondidas

    def estado(self) -> dict:
        e = super().estado()
        if self.modo == "seguir":
            e["modo"] = "siguiendo a alguien"
            e["siguiendo_a"] = self.siguiendo or self.seguir_a
        if self.lugares:
            e["lugares_vistos"] = list(self.lugares)
        if self.buscando:
            e["buscando_a"] = self.objetivo or "cualquier persona"
            e["encontrado"] = self.encontrado
        return e

    def _frase_final(self, motivo: str) -> str:
        if self.modo == "seguir":
            return "Te perdí de vista." if "perdí" in motivo else f"Dejo de seguirte: {motivo}."
        if not self.buscando:
            return super()._frase_final(motivo)
        if self.frases_juego:  # escondidas (robot.juegos): otra forma de celebrar
            return self.frases_juego["encontrado" if self.encontrado else "perdido"]
        if self.encontrado:
            return ("¡Encontré a alguien! Hola." if self.encontrado == "alguien"
                    else f"¡Te encontré, {self.encontrado}!")
        return f"No encontré a {self.objetivo or 'nadie'}: {motivo}."

    # --- Mirar ----------------------------------------------------------------

    def _ver(self) -> dict | None:
        """La cara que busca en una foto nueva (la más grande, si hay varias), o None."""
        try:
            jpeg = self.celular.foto_nueva(timeout_s=3)
        except ErrorRobot as e:  # el iPhone dejó de mandar fotos o está en pausa
            self._fallos_camara += 1
            if self._fallos_camara >= MAX_FALLOS_CAMARA:
                self._motivo_camara = f"me quedé sin cámara ({e})"
            return None
        self._fallos_camara = 0
        try:
            caras = self.caras.reconocer(jpeg, con_posicion=True)
        except Exception:
            return None  # una foto dañada: se ignora
        if self.objetivo is not None:
            caras = [c for c in caras if c.get("nombre") == self.objetivo]
        return max(caras, key=lambda c: c.get("tamano", 0), default=None)

    # --- Anotar en qué parte de la casa está ---------------------------------

    def _quizas_anotar_lugar(self) -> None:
        cada = self._cfg_explorar.reconocer_lugares_cada_pasos
        if (self.etiquetador is None or self.celular is None or not cada or self._anotando
                or self.pasos - self._ultimo_lugar < cada):
            return
        gasto = getattr(self.etiquetador, "gasto", None)
        if gasto is not None and gasto.excedido():
            return  # ya se gastó el límite de hoy
        self._ultimo_lugar = self.pasos
        try:
            jpeg = self.celular.ultima_foto(max_edad_s=3)
        except ErrorRobot:
            return
        o = self.cuerpo.odometria
        x, y = o.x, o.y
        self._anotando = True

        def reconocer() -> None:  # en otro hilo: el robot sigue andando mientras Claude mira
            try:
                lugar = self.etiquetador.lugar(jpeg)
                if lugar:
                    self.anotar_lugar(lugar, x, y)
            except Exception as e:
                self.registro(f"No pude reconocer el lugar: {e}")
            finally:
                self._anotando = False

        threading.Thread(target=reconocer, name="lugar", daemon=True).start()

    def anotar_lugar(self, lugar: str, x: float, y: float) -> bool:
        """Anota un lugar en esa posición (si no estaba ya anotado cerca). True si es nuevo.
        Con el mapa de la casa, queda guardado en él (y sirve otro día)."""
        mapa = getattr(self.cuerpo, "mapa_casa", None)
        if mapa is not None:
            nuevo = mapa.anotar_lugar(lugar, x, y)
            if nuevo:
                self.registro(f"Lugar reconocido: {lugar} ({round(x)}, {round(y)} cm).")
            return nuevo
        with self._candado_lugares:
            for l in self._lugares:
                if l["lugar"] == lugar and math.dist((l["x_cm"], l["y_cm"]), (x, y)) < MISMO_LUGAR_CM:
                    return False
            self._lugares.append({"lugar": lugar, "x_cm": round(x), "y_cm": round(y)})
        self.registro(f"Lugar reconocido: {lugar} ({round(x)}, {round(y)} cm).")
        return True

    @property
    def lugares(self) -> list[dict]:
        mapa = getattr(self.cuerpo, "mapa_casa", None)
        return mapa.lugares if mapa is not None else self._lugares

    @lugares.setter
    def lugares(self, valor) -> None:
        self._lugares = valor

    def lugares_vistos(self) -> dict:
        o = self.cuerpo.odometria
        mapa = getattr(self.cuerpo, "mapa_casa", None)
        cerca = mapa.lugar_cercano(o.x, o.y) if mapa is not None else None
        return {"lugares": list(self.lugares),
                "cerca_de": cerca,
                "estoy_en": {"x_cm": round(o.x), "y_cm": round(o.y)},
                "nota": "Posiciones en cm respecto a la base (donde arrancó el robot)."}

    def _revisar(self) -> str | None:
        if self.modo == "explorar":
            self._quizas_anotar_lugar()
        if not self.buscando:
            return None
        cara = self._ver()
        if cara is None and self.pasos - self._ultima_vuelta >= self.cfg_buscar.vuelta_cada_pasos:
            self._ultima_vuelta = self.pasos
            self.registro("Buscando: doy una vuelta mirando.")
            for _ in range(VISTAS_POR_VUELTA - 1):
                if self._parar.is_set() or self._motivo_camara:
                    break
                self._girar(360 / VISTAS_POR_VUELTA)
                cara = self._ver()
                if cara is not None:
                    break
        if self._motivo_camara:
            return self._motivo_camara
        if cara is None or self._parar.is_set():
            return None
        quien = cara.get("nombre") or "alguien"
        self.registro(f"¡Veo a {quien}! Voy hacia allá.")
        if self._acercarse(cara):
            self.encontrado = quien
            return f"encontré a {quien}"
        self.registro(f"Perdí de vista a {quien}: sigo buscando.")
        return None

    def _grados_hacia(self, cara: dict) -> float:
        grados = cara.get("x", 0.0) * self.cfg_buscar.campo_vision_grados / 2
        return -grados if self.cfg_buscar.camara_espejo else grados

    def _acercarse(self, cara: dict) -> bool:
        """Va hacia la cara. True si llegó cerca; False si la perdió de vista."""
        perdida = 0
        llegada = self.cfg_buscar.distancia_llegada_cm
        for _ in range(MAX_ACERCAMIENTOS):
            if self._parar.is_set():
                return False
            grados = self._grados_hacia(cara)
            if abs(grados) > 6:
                self._girar(grados)
            tamano = cara.get("tamano", 0)
            if tamano >= TAMANO_CERCA:
                return True
            d = self._medir()
            if d <= llegada:
                if tamano >= TAMANO_A_MANO:
                    return True  # lo que tiene enfrente es la persona
                self._rodear_obstaculo()  # se ve lejos: hay algo en medio (una mesa, un sofá)
                return False
            m = self.cuerpo.avanzar(min(40.0, max(10.0, d - llegada + 10)), self.velocidad)
            self.pasos += 1
            self.recorrido_cm += max(0.0, m.avance_cm)
            if not m.completado:
                if "detenido" in m.motivo:
                    return False
                if "obstáculo" in m.motivo and tamano >= TAMANO_A_MANO:
                    return True  # frenó ante la persona
                self._rodear_obstaculo()
                return False
            nueva = self._ver()
            if nueva is None:
                perdida += 1
                if perdida >= 2 or self._motivo_camara:
                    return False
                cara = {**cara, "x": 0.0}  # sigue derecho un poco más, por si reaparece
            else:
                cara, perdida = nueva, 0
        return True

    def _corregir_espejo(self) -> None:
        """La cámara llega en espejo: desde ahora gira al revés, y queda guardado."""
        self.cfg_buscar.camara_espejo = not self.cfg_buscar.camara_espejo
        self.registro("Seguir: la cámara llega en espejo (giraba al revés). Lo corrijo"
                      f" y lo guardo: camara_espejo = {str(self.cfg_buscar.camara_espejo).lower()}.")
        try:
            from robot.config import guardar_valor
            guardar_valor("buscar", "camara_espejo", self.cfg_buscar.camara_espejo)
        except OSError:
            pass

    def _rodear_obstaculo(self) -> None:
        """Algo se interpone: lo esquiva y avanza un poco para buscarla desde otro lado.
        (Otro nombre que Explorador._rodear, que usa la vuelta a casa.)"""
        self._esquivar()
        if not self._parar.is_set() and self._medir() > self.cfg.distancia_giro_cm:
            m = self.cuerpo.avanzar(self.cfg.paso_cm, self.velocidad)
            self.pasos += 1
            self.recorrido_cm += max(0.0, m.avance_cm)

    # --- Seguir a una persona ------------------------------------------------

    def _foto(self) -> bytes | None:
        try:
            jpeg = self.celular.foto_nueva(timeout_s=3)
        except ErrorRobot as e:
            self._fallos_camara += 1
            if self._fallos_camara >= MAX_FALLOS_CAMARA:
                self._motivo_camara = f"me quedé sin cámara ({e})"
            return None
        self._fallos_camara = 0
        return jpeg

    def _aprender_a_quien(self, seguimiento: Seguimiento, espera_s: float = 12) -> bool:
        """Espera a ver la cara (de quien sea, o de seguir_a) y aprende los colores de su ropa."""
        limite = self._reloj() + espera_s
        while not self._parar.is_set() and not self._motivo_camara and self._reloj() < limite:
            jpeg = self._foto()
            if jpeg is None:
                continue
            try:
                caras = self.caras.reconocer(jpeg, con_posicion=True)
            except Exception:
                continue
            if self.seguir_a is not None:
                caras = [c for c in caras if c.get("nombre") == self.seguir_a]
            cara = max(caras, key=lambda c: c.get("tamano", 0), default=None)
            if cara is None or "caja" not in cara:
                continue
            try:
                seguimiento.aprender(jpeg, cara["caja"])
            except ErrorSeguimiento as e:
                self.registro(f"Seguir: {e}")
                continue
            self.siguiendo = cara.get("nombre") or "alguien"
            self.registro(f"Te sigo, {self.siguiendo}: ya conozco los colores de tu ropa.")
            return True
        return False

    crear_seguimiento = Seguimiento  # las pruebas ponen uno que mira el simulador

    def _seguir(self) -> str:
        seguimiento = self.crear_seguimiento()
        if not self._aprender_a_quien(seguimiento):
            if self._parar.is_set():
                return "me pidieron parar"
            return self._motivo_camara or "no vi a nadie a quién seguir"
        cfg, llegada = self.cfg, self.cfg_buscar.distancia_llegada_cm
        perdida, lado = 0, 1
        antes, contrarias, fotos = None, 0, 0  # para notar si la cámara llega en espejo
        self.registro(f"Seguir: sigo tu ropa por {'sus colores' if getattr(seguimiento, 'modo', 'color') == 'color' else 'sus grises y brillos'}.")
        while not self._parar.is_set():
            if cfg.max_minutos and self._reloj() - self._inicio > cfg.max_minutos * 60:
                return f"ya llevaba {cfg.max_minutos:g} minutos siguiéndote"
            jpeg = self._foto()
            if self._motivo_camara:
                return self._motivo_camara
            if jpeg is None:
                continue
            try:
                donde = seguimiento.buscar(jpeg)
            except Exception:
                donde = None
            if donde is None:
                if antes is not None and abs(antes) >= 0.4:
                    # Giró hacia ella y desapareció de la foto: pista de que la foto va en espejo
                    contrarias += 1
                    if contrarias >= ESPEJO_SEGUIDAS:
                        self._corregir_espejo()
                        contrarias, lado = 0, -lado
                perdida += 1
                antes = None
                if perdida > 2 + MAX_VUELTAS_PERDIDO:
                    return "te perdí de vista"
                if perdida == 3:
                    self.registro("Seguir: no veo tu ropa; te busco girando hacia "
                                  f"{'la derecha' if lado > 0 else 'la izquierda'}.")
                if perdida > 2:  # la busca girando hacia donde la vio por última vez
                    self._girar(lado * 45)
                continue
            if perdida > 2:
                self.registro("Seguir: ¡te encontré otra vez!")
            perdida = 0
            fotos += 1
            if fotos % 10 == 1:
                self.registro(f"Seguir: te veo en x={donde['x']:+.2f}, ancho {donde.get('ancho', 0):.2f}.")
            # ¿Giró hacia la persona y en la foto siguiente quedó mucho más lejos, del mismo
            # lado? Con la foto en espejo el giro va al revés y la aleja el doble. Dos pistas
            # así y se corrige solo (y se guarda).
            if antes is not None and abs(antes) >= 0.25 and donde["x"] * antes > 0                     and abs(donde["x"]) >= 1.6 * abs(antes):
                contrarias += 1
                if contrarias >= ESPEJO_SEGUIDAS:
                    self._corregir_espejo()
                    contrarias = 0
            grados = self._grados_hacia(donde)
            if abs(grados) > 3:
                lado = 1 if grados > 0 else -1
            antes = None
            if abs(grados) > 8:
                self._girar(grados)
                antes = donde["x"]
            sensores = self.cuerpo.sensores()
            self._ultimos = sensores
            if sensores.get("borde_adelante"):
                return "hay un borde adelante y no puedo seguirte por ahí"
            d = distancia_al_frente(sensores)
            if d is None or d <= llegada or donde.get("ancho", 0) >= ANCHO_CERCA:
                self._parar.wait(0.3)  # ya está cerca: la espera
                continue
            m = self.cuerpo.avanzar(min(40.0, max(10.0, d - llegada + 10)), self.velocidad)
            self.pasos += 1
            self.recorrido_cm += max(0.0, m.avance_cm)
            if not m.completado:
                if "detenido" in m.motivo:
                    break
                if "borde" in m.motivo:
                    return "hay un borde adelante y no puedo seguirte por ahí"
        return "me pidieron parar"
