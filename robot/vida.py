"""Que el robot se sienta vivo cuando nadie le habla. Todo lo hace el PC: no gasta créditos.

- Aburrirse: si nadie le habla en un rato (y hay alguien cerca, de día), mira alrededor,
  suspira o propone un juego. Si nadie le hace caso, espera cada vez más antes de insistir.
- Sonidos: unos aplausos lo hacen bailar un poquito; un golpe fuerte lo sorprende.
"""
from __future__ import annotations

import random
import threading
import time
from datetime import datetime

from robot.config import ConfigVida

PROPUESTAS = (
    "¿Jugamos triqui? Toca el control en mi pantalla.",
    "Estoy aburrido… ¿alguien quiere jugar Simón de colores?",
    "¿Y si jugamos veo veo? Díganme: juguemos veo veo.",
    "¿Les cuento un chiste? Solo díganme mi nombre y «cuéntame un chiste».",
    "¿Bailamos? Díganme: baila.",
    "¿Alguien quiere jugar a las estatuas? ¡Pongo la música!",
)
SUSPIROS = ("Aaay… qué silencio tan largo.", "Mmm… ¿será que alguien quiere hablar conmigo?",
            "Ay, me estoy aburriendo un poquito.")
GRACIAS_APLAUSO = ("¡Gracias, gracias!", "¡Uy, qué aplausos!", "¡Ay, me sonrojo!")
SUSTO = ("¡Uy! ¿Qué fue eso?", "¡Ay, qué susto!", "¡Uf! ¿Se cayó algo?")


class Vida:
    def __init__(self, cuerpo, decir, cfg: ConfigVida | None = None, registro=print,
                 ocupado=None, alguien_cerca=None, pausado=None,
                 azar: random.Random | None = None, reloj=time.monotonic,
                 hora=lambda: datetime.now().hour) -> None:
        self.cuerpo = cuerpo
        self.decir = decir
        self.cfg = cfg or ConfigVida()
        self.registro = registro
        self.ocupado = ocupado or (lambda: False)  # explorando, jugando, con música...
        self.alguien_cerca = alguien_cerca  # función(segundos) -> bool (la cámara vio a alguien)
        self.pausado = pausado or (lambda: False)
        self.azar = azar or random.Random()
        self._reloj = reloj
        self._hora = hora
        self.ultima_interaccion = reloj()
        self._espera = self.cfg.aburrirse_min * 60  # crece si nadie le hace caso
        self._ultimo_sonido = {"aplausos": -1e9, "golpe": -1e9}
        self._parar = threading.Event()
        self._candado = threading.Lock()  # una reacción a la vez

    # --- Lo llaman los demás -------------------------------------------------------------

    def hubo_interaccion(self) -> None:
        """Alguien le habló (o él respondió): vuelve a contar desde cero."""
        self.ultima_interaccion = self._reloj()
        self._espera = self.cfg.aburrirse_min * 60

    def iniciar(self) -> None:
        if self.cfg.aburrirse_min > 0:
            threading.Thread(target=self._bucle, name="vida", daemon=True).start()

    def detener(self) -> None:
        self._parar.set()

    # --- Aburrirse ---------------------------------------------------------------------------

    def _bucle(self) -> None:
        while not self._parar.wait(20):
            try:
                self.revisar()
            except Exception as e:
                self.registro(f"Vida: {type(e).__name__}: {e}")

    def puede_aburrirse(self) -> bool:
        if self.cfg.aburrirse_min <= 0:
            return False
        if not self.cfg.desde_hora <= self._hora() < self.cfg.hasta_hora:
            return False  # de noche no molesta
        if self.pausado() or self.ocupado():
            return False
        if self._reloj() - self.ultima_interaccion < self._espera:
            return False
        if self.alguien_cerca is not None and not self.alguien_cerca(self._espera + 600):
            return False  # no le habla a una pieza vacía
        return True

    def revisar(self) -> str | None:
        """Si toca, hace algo para llamar la atención. Devuelve qué hizo."""
        if not self.puede_aburrirse():
            return None
        que = self.azar.choice(("mirar", "suspirar", "proponer", "proponer"))
        self.registro(f"Me aburrí: {que}.")
        with self._candado:
            if que == "mirar":
                self._mirar_alrededor()
            elif que == "suspirar":
                self._expresar("triste")
                self.decir(self.azar.choice(SUSPIROS))
                self._despues(5, lambda: self._expresar("neutral"))
            else:
                self._expresar("feliz")
                self.decir(self.azar.choice(PROPUESTAS))
        # La próxima, más tarde (hasta 4 veces el rato normal) si nadie le hace caso
        self.ultima_interaccion = self._reloj()
        self._espera = min(self._espera * 2, self.cfg.aburrirse_min * 60 * 4)
        return que

    def _mirar_alrededor(self) -> None:
        self._expresar("pensando")
        for grados in (-30, 60, -30):
            try:
                self.cuerpo.girar(grados, 25)
            except Exception:
                break
        self._expresar("neutral")

    # --- Sonidos --------------------------------------------------------------------------------

    def al_sonido(self, tipo: str) -> str | None:
        """El iPhone oyó aplausos o un golpe. Devuelve cómo reaccionó (o None si no lo hizo)."""
        if not self.cfg.reaccionar_sonidos or self.pausado():
            return None
        ahora = self._reloj()
        if ahora - self._ultimo_sonido.get(tipo, -1e9) < self.cfg.espera_sonidos_s:
            return None
        if not self._candado.acquire(blocking=False):
            return None
        try:
            self._ultimo_sonido[tipo] = ahora
            self.registro(f"Oí {'aplausos' if tipo == 'aplausos' else 'un golpe'}.")
            if tipo == "golpe":
                self._expresar("sorprendido")
                self.decir(self.azar.choice(SUSTO))
                self._despues(4, lambda: self._expresar("neutral"))
                return "susto"
            self._expresar("feliz")
            self.decir(self.azar.choice(GRACIAS_APLAUSO))
            if not self.ocupado():  # bailecito (si no está andando por la casa), sin narrarlo
                try:
                    self.cuerpo.callado = True
                except Exception:
                    pass
                try:
                    for nota, grados in ((659, 25), (784, -50), (988, 25)):
                        self.cuerpo.pitar(nota, 120)
                        self.cuerpo.girar(grados, 60)
                except Exception:
                    pass
                finally:
                    try:
                        self.cuerpo.callado = False
                    except Exception:
                        pass
            self._despues(4, lambda: self._expresar("neutral"))
            return "baile"
        finally:
            self._candado.release()

    # --- Ayudas -------------------------------------------------------------------------------

    def _expresar(self, emocion: str) -> None:
        try:
            self.cuerpo.expresar(emocion)
        except Exception:
            pass

    @staticmethod
    def _despues(segundos: float, funcion) -> None:
        t = threading.Timer(segundos, funcion)
        t.daemon = True
        t.start()
