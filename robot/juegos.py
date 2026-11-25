"""Juegos con el cuerpo del robot. Todos corren en este PC: no gastan créditos de Claude.

- Escondidas: tapa los ojos, cuenta hasta 20 y sale a buscar (con la búsqueda de caras).
- Estatuas: pone música; cuando para, "¡Estatuas!" y mira con la cámara si alguien se mueve.
- Simón dice: tú le das órdenes; sin "Simón dice" antes, no obedece (y se burla).
- Baile: se mueve, pita y cambia de cara.

Y en la pantalla del iPhone (se juegan tocando; el robot comenta y celebra con el cuerpo):
triqui, ahorcado, piedra-papel-tijera, memoria, atrapa la abeja y Simón de colores.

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
BAILE_MAX_MIN = 5  # el baile sigue hasta "¡para!"; por si acaso, se acaba solo después de esto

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
# Juegos de la pantalla del iPhone (los dibuja robot/celular/pagina.html)
PANTALLA = ("triqui", "ahorcado", "ppt", "memoria", "abeja", "colores")
INTRO_PANTALLA = {
    "triqui": "¡Juguemos triqui! Tú eres la X y empiezas.",
    "ahorcado": "¡Juguemos ahorcado! Toca las letras para adivinar mi palabra.",
    "ppt": "¡Piedra, papel o tijera! Gana el primero que llegue a tres.",
    "memoria": "¡Juguemos memoria! Encuentra todas las parejas.",
    "abeja": "¡Atrapa la abeja! Tócala todas las veces que puedas en veinte segundos.",
    "colores": "¡Simón de colores! Te muestro unas luces y tú las repites. Cada vez, una más.",
}
# Al terminar, según cómo le fue a la persona: (frases, emoción del robot, ¿el robot celebra?)
FIN_PANTALLA = {
    "gane": (("¡Me ganaste! ¡Eres muy bueno!", "¡No puede ser, ganaste tú!",
              "¡Bien jugado! La próxima no te dejo."), "sorprendido", False),
    "perdi": (("¡Gané yo! ¿La revancha?", "¡Ja! Esta vez gané. ¿Otra?",
               "¡Te gané! Pero estuvo reñido."), "feliz", True),
    "empate": (("¡Empate! Estamos parejos.", "Nadie ganó. ¿Otra?"), "pensando", False),
}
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
        self._abierto_por_voz: tuple[str, float] | None = None  # (juego, cuándo)
        if celular is not None and hasattr(celular, "abrir_juego"):
            celular.al_juego = self.en_pantalla

    # --- Encender y apagar ----------------------------------------------------------

    @property
    def activo(self) -> bool:
        return self._en_curso or self.en_la_pantalla is not None

    @property
    def _en_curso(self) -> bool:
        return (self._hilo is not None and self._hilo.is_alive()) or self.simon_activo

    @property
    def en_la_pantalla(self) -> str | None:
        return getattr(self.celular, "juego_en_pantalla", None)

    @property
    def simon_activo(self) -> bool:
        return self._reloj() < self.simon_hasta

    def jugar(self, juego: str) -> str:
        """Empieza un juego. Devuelve lo que dice al empezar."""
        juego = normalizar(juego)
        self.detener()
        if juego in PANTALLA:
            if self.celular is None or not hasattr(self.celular, "abrir_juego"):
                raise ErrorRobot("Los juegos de pantalla necesitan los ojos del iPhone conectados.")
            self.celular.abrir_juego(juego)
            self._abierto_por_voz = (juego, self._reloj())
            self.registro(f"Juego en la pantalla: {juego}.")
            return INTRO_PANTALLA[juego]
        if juego in ("simon", "simon dice"):
            self.juego = "simon"
            self.simon_hasta = self._reloj() + SIMON_MINUTOS * 60
            self.registro("Juego: Simón dice.")
            return ("¡Juguemos Simón dice! Dame órdenes, pero solo obedezco si empiezas con "
                    "«Simón dice». Por ejemplo: Simón dice gira.")
        tareas = {"escondidas": self._escondidas, "estatuas": self._estatuas,
                  "baile": self._baile, "bailar": self._baile}
        if juego not in tareas:
            raise ErrorRobot("Sé jugar escondidas, estatuas, Simón dice y bailar; en mi pantalla, "
                             "triqui, ahorcado, piedra papel o tijera, memoria, atrapa la abeja y Simón de "
                             "colores. "
                             "Y de palabras: adivinanzas, veinte preguntas, trivia o trabalenguas.")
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
                "baile": "¡A bailar! Dime «para» cuando quieras que pare."}[self.juego]

    def detener(self, pantalla: bool = True) -> bool:
        """Termina el juego que haya (pantalla=False deja abierto el de la pantalla: «¡para!» es
        para los motores). True si había uno."""
        habia = self.activo if pantalla else self._en_curso
        if pantalla and self.en_la_pantalla is not None:
            self.celular.abrir_juego(None)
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

    def _con_musica(self, si: bool) -> bool:
        """Mientras baila: el brick no narra ("Giro 35 grados") sino que toca una melodía
        animada por su bocina, y en la cara del iPhone salen notas musicales.
        Devuelve si la melodía quedó sonando en el cuerpo."""
        from robot.melodias import BAILE
        self._bailando = si
        try:
            self.cuerpo.callado = si
        except Exception:
            pass
        if self.celular is not None and hasattr(self.celular, "poner_baile"):
            self.celular.poner_baile(si)  # solo lo que se ve: notas y ojos al ritmo
        try:
            if si:
                self.cuerpo.melodia(BAILE, repetir=True)
            else:
                self.cuerpo.parar_melodia()
            self._melodia_ok = si and hasattr(self.cuerpo, "melodia")
        except Exception as e:
            self.registro(f"Baile: el cuerpo no pudo tocar la melodía ({e}).")
            self._melodia_ok = False
        return self._melodia_ok

    _bailando = False
    _melodia_ok = False

    def _pasos_de_baile(self, compases: int) -> None:
        """Unos compases de baile. Con la melodía sonando, el brick no pita encima
        (desafinaría); si no pudo ponerla, pita unas notas sueltas."""
        c = self.cuerpo
        caras = ("feliz", "sorprendido", "amor", "feliz")
        notas = (523, 587, 659, 698, 784, 880)
        ya_sonaba = self._bailando
        con_melodia = self._melodia_ok if ya_sonaba else self._con_musica(True)
        try:
            for i in range(compases):
                if self._parar.is_set():
                    return
                c.expresar(caras[i % len(caras)])
                if not con_melodia:
                    c.pitar(self.azar.choice(notas), 120)
                c.girar(35, 60)
                c.girar(-70, 60)
                c.girar(35, 60)
                if not con_melodia:
                    c.pitar(self.azar.choice(notas), 120)
                c.avanzar(5, 50)
                c.avanzar(-5, 50)
        finally:
            if not ya_sonaba:
                self._con_musica(False)

    # --- Juegos de la pantalla ------------------------------------------------------------

    def en_pantalla(self, datos: dict) -> None:
        """La página cuenta cómo va un juego: el robot lo comenta y celebra con el cuerpo."""
        juego, evento = datos.get("juego"), datos.get("evento")
        if juego not in PANTALLA:
            return
        if evento == "empezar":
            por_voz = self._abierto_por_voz
            reciente = (por_voz is not None and por_voz[0] == juego
                        and self._reloj() - por_voz[1] < 15)  # ya lo presentó al abrirlo
            frase = "" if reciente else INTRO_PANTALLA[juego]
            pista = datos.get("pista")
            if juego == "ahorcado" and isinstance(pista, str) and pista:
                frase = (frase + " " if frase else "") + f"Pista: {pista[:60]}."
            if frase:
                self.decir(frase)
            self._adorno("verde", "feliz")
        elif evento == "fin":
            resultado = datos.get("resultado")
            frase = self._frase_fin(juego, resultado, datos)
            if frase:
                self.decir(frase)
            if resultado in FIN_PANTALLA:
                _, emocion, robot_gana = FIN_PANTALLA[resultado]
                self._adorno("verde" if robot_gana else "naranja", emocion)
                if resultado != "empate":
                    self._fanfarria(robot_gana)
        elif evento == "cerrar":
            self._adorno("apagada", "neutral")
        self.registro(f"Pantalla: {juego} {evento} {datos.get('resultado') or ''}".rstrip())

    def _frase_fin(self, juego: str, resultado, datos: dict) -> str:
        detalle = datos.get("detalle")
        if juego == "ahorcado" and isinstance(detalle, str):
            palabra = detalle[:30].lower()
            return (f"¡Adivinaste! Era {palabra}." if resultado == "gane"
                    else f"¡Uy! Era {palabra}. ¿Otra palabra?")
        if juego == "memoria" and isinstance(datos.get("intentos"), int):
            n = datos["intentos"]
            return f"¡Encontraste todas las parejas en {n} intentos!" + (
                " ¡Qué memoria!" if n <= 12 else "")
        if juego == "colores" and isinstance(datos.get("puntos"), int):
            n = datos["puntos"]
            record = " ¡Es tu nuevo récord!" if datos.get("record") else ""
            if n == 0:
                return "¡Uy! Ese no era. ¿Lo intentamos otra vez?"
            return f"¡Llegaste al nivel {n}!{record}" + (" ¡Qué memoria!" if n >= 8 else "")
        if juego == "abeja" and isinstance(datos.get("puntos"), int):
            n = datos["puntos"]
            record = " ¡Es tu nuevo récord!" if datos.get("record") else ""
            return f"¡Atrapaste la abeja {n} {'vez' if n == 1 else 'veces'}!{record}"
        if resultado in FIN_PANTALLA:
            return self.azar.choice(FIN_PANTALLA[resultado][0])
        return ""

    def _fanfarria(self, robot_gana: bool) -> None:
        notas = (523, 659, 784, 1047) if robot_gana else (784, 659, 523, 659, 784)
        threading.Thread(target=self._tocar, args=(notas,), name="fanfarria", daemon=True).start()

    def _tocar(self, notas) -> None:
        for nota in notas:
            try:
                self.cuerpo.pitar(nota, 130)
            except Exception:
                return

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
        """Baila (con melodía y notas en la cara) hasta que le digan "¡para!"."""
        self._adorno("verde", "feliz")
        self._con_musica(True)
        fin = self._reloj() + BAILE_MAX_MIN * 60
        try:
            compas = 0
            while not self._parar.is_set() and self._reloj() < fin:
                self._pasos_de_baile(1)
                compas += 1
                if compas % 4 == 0 and not self._parar.is_set():
                    self.cuerpo.girar(360, 50)  # cada tanto, una vuelta completa
        finally:
            self._con_musica(False)
        if self._parar.is_set():
            return "parado"
        self.cuerpo.expresar("amor")
        self._hablar("¡Ta-dá! ¡Me cansé de bailar!", 3)
        return "listo"
