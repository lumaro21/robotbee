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

from robot.comandos import normalizar
from robot.config import ConfigBuscar, ConfigExplorar
from robot.cuerpo.base import ErrorRobot
from robot.explorar import Explorador

VISTAS_POR_VUELTA = 8  # una vuelta completa = 8 giros de 45°
TAMANO_CERCA = 0.2  # una cara que ocupa la quinta parte de la foto está a menos de un metro
TAMANO_A_MANO = 0.1  # más pequeña que esto, está a más de metro y medio: lo de enfrente no es ella
MAX_FALLOS_CAMARA = 3
MAX_ACERCAMIENTOS = 8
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

    def buscar(self, nombre: str | None = None) -> dict:
        """Empieza a buscar a esa persona (o a cualquiera si no se da nombre)."""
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

    def iniciar(self) -> dict:
        """Explorar a secas, sin buscar a nadie."""
        if not self.activo:
            self.buscando, self.objetivo, self.encontrado = False, None, None
            self.cfg = self._cfg_explorar
        return super().iniciar()

    def volver(self) -> dict:
        if not self.activo or self.modo != "volver":
            if self.activo:
                self.detener()
            self.buscando, self.objetivo, self.encontrado = False, None, None
            self.cfg = self._cfg_explorar
        return super().volver()

    def _preparar(self) -> None:
        if not self.buscando:
            return
        self.celular.ultima_foto(max_edad_s=10)  # sin cámara no tiene sentido salir a buscar
        self._ultima_vuelta = -self.cfg_buscar.vuelta_cada_pasos  # la primera vuelta, ya
        self._fallos_camara, self._motivo_camara = 0, ""

    def estado(self) -> dict:
        e = super().estado()
        if self.buscando:
            e["buscando_a"] = self.objetivo or "cualquier persona"
            e["encontrado"] = self.encontrado
        return e

    def _frase_final(self, motivo: str) -> str:
        if not self.buscando:
            return super()._frase_final(motivo)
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

    def _revisar(self) -> str | None:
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

    def _rodear(self) -> None:
        """Algo se interpone: lo esquiva y avanza un poco para buscarla desde otro lado."""
        self._esquivar()
        if not self._parar.is_set() and self._medir() > self.cfg.distancia_giro_cm:
            m = self.cuerpo.avanzar(self.cfg.paso_cm, self.cfg.velocidad)
            self.pasos += 1
            self.recorrido_cm += max(0.0, m.avance_cm)
            d = self._medir()
            if d <= llegada:
                if tamano >= TAMANO_A_MANO:
                    return True  # lo que tiene enfrente es la persona
                self._rodear()  # se ve lejos: hay algo en medio (una mesa, un sofá)
                return False
            m = self.cuerpo.avanzar(min(40.0, max(10.0, d - llegada + 10)), self.cfg.velocidad)
            self.pasos += 1
            self.recorrido_cm += max(0.0, m.avance_cm)
            if not m.completado:
                if "detenido" in m.motivo:
                    return False
                if "obstáculo" in m.motivo and tamano >= TAMANO_A_MANO:
                    return True  # frenó ante la persona
                self._rodear()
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

    def _rodear(self) -> None:
        """Algo se interpone: lo esquiva y avanza un poco para buscarla desde otro lado."""
        self._esquivar()
        if not self._parar.is_set() and self._medir() > self.cfg.distancia_giro_cm:
            m = self.cuerpo.avanzar(self.cfg.paso_cm, self.cfg.velocidad)
            self.pasos += 1
            self.recorrido_cm += max(0.0, m.avance_cm)
