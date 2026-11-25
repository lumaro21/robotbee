"""Juegos con el cuerpo del robot. Todos corren en este PC: no gastan créditos de Claude.

- Escondidas: tapa los ojos, cuenta hasta 20 y sale a buscar (con la búsqueda de caras).
- Estatuas: pone música; cuando para, "¡Estatuas!" y mira con la cámara si alguien se mueve.
- Simón dice: tú le das órdenes; sin "Simón dice" antes, no obedece (y se burla).
- Baile: se mueve, pita y cambia de cara.

"¡Para!" o "ya no juguemos" terminan cualquier juego. Los juegos de palabras (adivinanzas,
20 preguntas, trivia...) los lleva Claude en la conversación.
"""
from __future__ import annotations

import random
import re
import threading
import time

from robot.comandos import normalizar
from robot.cuerpo.base import ErrorRobot

NUMEROS = ("uno", "dos", "tres", "cuatro", "cinco", "seis", "siete", "ocho", "nueve", "diez",
           "once", "doce", "trece", "catorce", "quince", "dieciséis", "diecisiete",
           "dieciocho", "diecinueve", "veinte")
RONDAS_ESTATUAS = 5
SIMON_MINUTOS = 10  # Simón dice se acaba solo si nadie juega en este rato
MUSICA_ESTATUAS = "música infantil para bailar"

# Simón dice: lo que sabe hacer el robot (texto normalizado -> acción)
_SIMON = re.compile(r"^(?:simon|si mon|simona)\s*dice\s+(?P<orden>.+)$")
_ORDENES = [
    (re.compile(r"^(?:avanza|camina|ve adelante|adelante|muevete adelante)"), "avanzar"),
    (re.compile(r"^(?:retrocede|atras|ve para atras|reversa)"), "retroceder"),
    (re.compile(r"^(?:gira|voltea|da la vuelta)\s+(?:a\s+)?(?:la\s+)?izquierda"), "izquierda"),
    (re.compile(r"^(?:gira|voltea|da la vuelta)\s+(?:a\s+)?(?:la\s+)?derecha"), "derecha"),
    (re.compile(r"^(?:gira|voltea)$"), "derecha"),
    (re.compile(r"^(?:da una vuelta|da la vuelta|da vueltas|gira en circulo|vuelta completa)"), "vuelta"),
    (re.compile(r"^(?:baila|bailen|ponte a bailar)"), "bailar"),
    (re.compile(r"^(?:pita|suena|haz ruido|canta)"), "pitar"),
    (re.compile(r"^(?:saluda|di hola)"), "saludar"),
    (re.compile(r"^(?:(?:pon|haz)(?: una)? cara(?: de)?\s+|ponte\s+|estate\s+)?(?P<emo>feliz|triste|enojado|"
                r"sorprendido|confundido|dormido|enamorado)"), "cara"),
]
EMOCION = {"feliz": "feliz", "triste": "triste", "enojado": "enojado", "sorprendido": "sorprendido",
           "confundido": "confundido", "dormido": "dormido", "enamorado": "amor"}
BURLAS = ("¡Ja! No dijiste «Simón dice». ¡Casi me engañas!",
          "¡Uy no! Sin «Simón dice» no me muevo.",
          "¡Te pillé! Faltó el «Simón dice».")


def orden_de_simon(texto: str) -> tuple[bool, str | None, str | None]:
    """«Simón dice gira» -> (True, "derecha", None). Sin "Simón dice": (False, acción, emoción).
    Si no es una orden que conozca: (con_simon, None, None)."""
    t = normalizar(texto)
    m = _SIMON.match(t)
    con_simon = m is not None
    if m:
        t = m.group("orden").strip()
    for patron, accion in _ORDENES:
        o = patron.match(t)
        if o:
            emocion = EMOCION.get(o.groupdict().get("emo") or "") if accion == "cara" else None
            return con_simon, accion, emocion
    return con_simon, None, None


class Juegos:
    def __init__(self, cuerpo, decir, registro=print, buscador=None, celular=None, musica=None,
                 detector=None, azar: random.Random | None = None, reloj=time.monotonic,
                 esperar=None) -> None:
        self.cuerpo = cuerpo
        self.decir = decir  # función(texto) -> id de la frase (o None)
        self.registro = registro
        self.buscador = buscador  # robot.buscar.Buscador (escondidas)
        self.celular = celular  # fotos para estatuas, y esperar a que termine de hablar
        self.musica = musica  # robot.musica.Musica (estatuas)
        self.crear_detector = detector  # () -> DetectorMovimiento (las pruebas ponen uno falso)
        self.azar = azar or random.Random()
        self._reloj = reloj
        self._esperar_s = esperar or (lambda s: self._parar.wait(s))
        self._parar = threading.Event()
        self._hilo: threading.Thread | None = None
        self.juego: str | None = None  # el que está en curso
        self.simon_hasta = 0.0
        self.resultado = ""

    # --- Encender y apagar ----------------------------------------------------------

    @property
    def activo(self) -> bool:
        return (self._hilo is not None and self._hilo.is_alive()) or self.simon_activo

    @property
    def simon_activo(self) -> bool:
        return self._reloj() < self.simon_hasta

    def jugar(self, juego: str) -> str:
        """Empieza un juego. Devuelve lo que dice al empezar."""
        juego = normalizar(juego)
        self.detener()
        if juego in ("simon", "simon dice"):
            self.juego = "simon"
            self.simon_hasta = self._reloj() + SIMON_MINUTOS * 60
            self.registro("Juego: Simón dice.")
            return ("¡Juguemos Simón dice! Dame órdenes, pero solo obedezco si empiezas con "
                    "«Simón dice». Por ejemplo: Simón dice gira.")
        tareas = {"escondidas": self._escondidas, "estatuas": self._estatuas,
                  "baile": self._baile, "bailar": self._baile}
        if juego not in tareas:
            raise ErrorRobot("Sé jugar escondidas, estatuas, Simón dice y bailar. Y de palabras: "
                             "adivinanzas, veinte preguntas, trivia o trabalenguas.")
        if juego == "escondidas" and getattr(self.buscador, "caras", None) is None:
            raise ErrorRobot("Para las escondidas necesito la cámara del iPhone y reconocer caras.")
        if juego == "estatuas" and (self.celular is None or self.crear_detector is None):
            raise ErrorRobot("Para las estatuas necesito la cámara del iPhone.")
        self.juego = "baile" if juego == "bailar" else juego
        self.resultado = ""
        self._parar.clear()
        self._hilo = threading.Thread(target=self._correr, args=(tareas[juego],),
                                      name="juego", daemon=True)
        self._hilo.start()
        self.registro(f"Juego: {self.juego}.")
        return {"escondidas": "¡Juguemos a las escondidas! Me tapo los ojos y cuento hasta veinte.",
                "estatuas": "¡Juguemos a las estatuas! Bailen mientras suene la música, y "
                            "cuando pare, ¡quietos como estatuas!",
                "baile": "¡A bailar!"}[self.juego]

    def detener(self) -> bool:
        """Termina el juego que haya. True si había uno."""
        habia = self.activo
        self.simon_hasta = 0.0
        self._parar.set()
        if self.buscador is not None and self.juego == "escondidas":
            self.buscador.detener()
        if self.musica is not None and self.juego == "estatuas":
            try:
                self.musica.controlar("pausar")
            except Exception:
                pass
        hilo = self._hilo
        if hilo is not None and hilo is not threading.current_thread():
            hilo.join(5)
        if habia:
            self.registro("Juego terminado.")
        self.juego = None
        return habia

    def _correr(self, tarea) -> None:
        try:
            self.resultado = tarea() or ""
        except Exception as e:  # que un error raro no deje el juego a medias
            self.registro(f"Juego: {type(e).__name__}: {e}")
            self.resultado = "error"
        finally:
            self._adorno("apagada", "neutral")

    # --- Ayudas -------------------------------------------------------------------------

    def _hablar(self, texto: str, esperar_s: float | None = None) -> None:
        """Lo dice y espera a que el iPhone termine de decirlo (o un rato razonable)."""
        n = self.decir(texto)
        limite = esperar_s if esperar_s is not None else 2 + len(texto) / 14
        if n and self.celular is not None and hasattr(self.celular, "esperar_dicho"):
            fin = self._reloj() + limite
            while not self._parar.is_set() and self._reloj() < fin:
                if self.celular.esperar_dicho(n, 0.3):
                    return
        else:
            self._esperar_s(limite)

    def _adorno(self, luz: str, cara: str) -> None:
        for accion in (lambda: self.cuerpo.luz(luz, parpadeo=luz != "apagada"),
                       lambda: self.cuerpo.expresar(cara)):
            try:
                accion()
            except Exception:
                pass

    def _mover(self, accion: str) -> None:
        c = self.cuerpo
        if accion == "avanzar":
            c.avanzar(20, 40)
        elif accion == "retroceder":
            c.avanzar(-15, 40)
        elif accion == "derecha":
            c.girar(90, 40)
        elif accion == "izquierda":
            c.girar(-90, 40)
        elif accion == "vuelta":
            c.girar(360, 50)
        elif accion == "pitar":
            for nota in (523, 659, 784):
                c.pitar(nota, 150)
        elif accion == "saludar":
            c.expresar("feliz")
            c.girar(-20, 50)
            c.girar(40, 50)
            c.girar(-20, 50)
            c.pitar(880, 200)
        elif accion == "bailar":
            self._pasos_de_baile(3)

    def _pasos_de_baile(self, compases: int) -> None:
        c = self.cuerpo
        caras = ("feliz", "sorprendido", "amor", "feliz")
        notas = (523, 587, 659, 698, 784, 880)
        for i in range(compases):
            if self._parar.is_set():
                return
            c.expresar(caras[i % len(caras)])
            c.pitar(self.azar.choice(notas), 120)
            c.girar(35, 60)
            c.girar(-70, 60)
            c.girar(35, 60)
            c.pitar(self.azar.choice(notas), 120)
            c.avanzar(5, 50)
            c.avanzar(-5, 50)

    # --- Simón dice ------------------------------------------------------------------------

    def simon(self, texto: str) -> str | None:
        """Durante Simón dice: la respuesta a una orden (o None si no es una orden del juego)."""
        if not self.simon_activo:
            return None
        con_simon, accion, emocion = orden_de_simon(texto)
        if accion is None:
            return "Esa no me la sé. Prueba con: gira, avanza, baila, saluda o pon cara feliz." \
                if con_simon else None
        self.simon_hasta = self._reloj() + SIMON_MINUTOS * 60  # sigue el juego
        if not con_simon:
            self.cuerpo.expresar("feliz")
            return self.azar.choice(BURLAS)
        try:
            if accion == "cara":
                self.cuerpo.expresar(emocion or "feliz")
            else:
                self._mover(accion)
        except ErrorRobot as e:
            return f"Quise hacerlo, pero: {e}"
        return self.azar.choice(("¡Listo!", "¡Hecho!", "¡Ahí está!", "¡Fácil!"))

    # --- Escondidas --------------------------------------------------------------------------

    def _escondidas(self) -> str:
        self._adorno("naranja", "dormido")  # se tapa los ojos
        self._hablar("Escóndete. " + ", ".join(NUMEROS) + ". ¡Listos o no, allá voy!", 20)
        if self._parar.is_set():
            return "cancelado"
        self.cuerpo.expresar("pensando")
        b = self.buscador
        b.frases_juego = {"encontrado": "¡Te encontré! ¡Gané las escondidas!",
                          "perdido": "¡Me rindo! ¡Ganaste! ¿Dónde estabas escondido?"}
        try:
            b.buscar(None)
            while b.activo and not self._parar.is_set():
                self._parar.wait(0.5)
        finally:
            b.frases_juego = None
        if self._parar.is_set():
            return "cancelado"
        if b.encontrado:
            self._adorno("verde", "feliz")
            return "encontrado"
        self._adorno("apagada", "triste")
        return "perdido"

    # --- Estatuas ------------------------------------------------------------------------------

    def _fotos_quietas(self, segundos: float) -> bool:
        """Mira con la cámara un rato: True si alguien se movió."""
        detector = self.crear_detector()
        fin = self._reloj() + segundos
        while self._reloj() < fin and not self._parar.is_set():
            try:
                jpeg = self.celular.foto_nueva(timeout_s=2)
            except ErrorRobot:
                continue
            from robot.vision.movimiento import preparar
            foto = preparar(jpeg) if isinstance(jpeg, (bytes, bytearray)) else jpeg
            if foto is not None and detector.ver(foto):
                return True
        return False

    def _musica(self, accion: str) -> None:
        if self.musica is None:
            return
        try:
            if accion == "seguir" and self.musica.actual is None:
                self.musica.poner(MUSICA_ESTATUAS)
            else:
                self.musica.controlar(accion)
        except Exception as e:
            self.registro(f"Estatuas: la música no respondió ({e}).")

    def _estatuas(self) -> str:
        self._hablar("¡Prepárense!", 3)
        perdidas = 0
        for ronda in range(1, RONDAS_ESTATUAS + 1):
            if self._parar.is_set():
                return "cancelado"
            self._adorno("verde", "feliz")
            self._musica("seguir")
            if self.musica is None:  # sin música: el robot baila y pita mientras tanto
                self._pasos_de_baile(2)
            self._esperar_s(self.azar.uniform(6, 12))
            if self._parar.is_set():
                return "cancelado"
            self._musica("pausar")
            self._adorno("roja", "sorprendido")
            self._hablar("¡Estatuas!", 3)
            self._esperar_s(1.0)  # un momentico para quedarse quietos
            if self._fotos_quietas(4.0):
                perdidas += 1
                self.cuerpo.expresar("feliz")
                self._hablar(self.azar.choice(("¡Te moviste! ¡Te vi!", "¡Alguien se movió! ¡Ja!",
                                               "¡Uy! Vi movimiento.")))
            else:
                self.cuerpo.expresar("amor")
                self._hablar(self.azar.choice(("¡Muy bien, nadie se movió!", "¡Qué estatuas tan buenas!",
                                               "¡Perfectos, ni un pelo se movió!")))
        self._musica("pausar")
        self._hablar(f"¡Se acabó! De {RONDAS_ESTATUAS} rondas, los pillé moviéndose en {perdidas}."
                     + (" ¡Son unas estatuas campeonas!" if perdidas == 0 else ""))
        return f"pillados {perdidas}"

    # --- Baile ------------------------------------------------------------------------------------

    def _baile(self) -> str:
        self._adorno("verde", "feliz")
        self._pasos_de_baile(4)
        if not self._parar.is_set():
            self.cuerpo.girar(360, 50)
            self.cuerpo.expresar("amor")
            self._hablar("¡Ta-dá!", 2)
        return "listo"
