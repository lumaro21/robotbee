"""El vigía: mira las fotos que llegan del iPhone, saluda a quien conoce y, en modo vigilante,
avisa por WhatsApp si algo se mueve. Todo corre en este PC: no gasta créditos de Claude.

- Saludo: si reconoce una cara aprendida, dice "¡Hola, Ana!" (una vez cada pocas horas).
- Vigilante: si detecta movimiento, manda una foto al WhatsApp del dueño (robot.toml), con un
  rato de espera entre avisos y un máximo por hora. Si se queda sin cámara, también avisa.
"""
from __future__ import annotations

import threading
import time
from datetime import datetime

from robot import frases
from robot.config import ConfigCaras, ConfigVigilante
from robot.vision.movimiento import DetectorMovimiento, preparar

CADA_S_RECONOCER = 1.0  # reconocer caras es más pesado: una vez por segundo basta


class Vigia:
    def __init__(self, celular, caras=None, avisar=None, decir=None, sonreir=None,
                 registro=print, vigilante: ConfigVigilante | None = None,
                 cfg_caras: ConfigCaras | None = None, reloj=time.time) -> None:
        self.celular = celular
        self.caras = caras  # robot.vision.caras.Caras, o None si no hay modelos
        self.avisar = avisar  # función(texto, jpeg | None): manda el aviso al dueño
        self.decir = decir or (lambda texto: None)
        self.sonreir = sonreir or (lambda: None)
        self.registro = registro
        self.cfg = vigilante or ConfigVigilante()
        self.cfg_caras = cfg_caras or ConfigCaras()
        self._reloj = reloj
        self.detector = DetectorMovimiento()
        self.vigilando = False
        self._ultima_foto_hora = 0.0  # hora (del celular) de la última foto revisada
        self._ultima_foto_vista = 0.0  # hora (de este reloj) en que llegó
        self._ultimo_reconocer = 0.0
        self._ultimos_nombres: list | None = None  # lo último que reconoció (para los avisos)
        self._saludados: dict[str, float] = {}
        # A quién vio y cuándo (los que no conoce cuentan como "alguien"): para saber con
        # quién habla, entregar mensajes y no aburrirse solo en una pieza vacía.
        self.vistos: dict[str, float] = {}
        self.al_reconocer = None  # función(nombres conocidos): en cada foto que reconoce
        self.saludo_personal = None  # función(nombres) -> los que saludó a su manera
        self._avisos: list[float] = []
        self._aviso_sin_camara = False
        self._avisando = threading.Lock()
        self._parar = threading.Event()

    # --- Encender y apagar ----------------------------------------------------

    def vigilar(self, activar: bool) -> dict:
        if activar and not self.cfg.telefono:
            raise ValueError("Falta el número para los avisos: pon tu WhatsApp en robot.toml "
                             "([vigilante] telefono).")
        self.vigilando = bool(activar)
        self.celular.vigilando = self.vigilando  # la cara muestra "Vigilando"
        self.detector.reiniciar()
        self._aviso_sin_camara = False
        self._ultima_foto_vista = self._reloj()
        self.registro("Modo vigilante " + ("activado" if activar else "apagado") + ".")
        return {"vigilando": self.vigilando, "avisa_a": self.cfg.telefono,
                "camara_en_pausa": bool(getattr(self.celular, "pausado", False))}

    def iniciar(self) -> None:
        threading.Thread(target=self._bucle, name="vigia", daemon=True).start()

    def detener(self) -> None:
        self._parar.set()

    def _bucle(self) -> None:
        while not self._parar.is_set():
            try:
                self.revisar()
            except Exception as e:  # una foto rara no debe apagar al vigía
                self.registro(f"Vigía: {type(e).__name__}: {e}")
            self._parar.wait(0.25)

    # --- Cada foto ----------------------------------------------------------------

    def revisar(self) -> None:
        ahora = self._reloj()
        nueva = self.celular.foto_mas_nueva(self._ultima_foto_hora)
        if nueva is None:
            self._sin_camara(ahora)
            return
        jpeg, self._ultima_foto_hora = nueva
        self._ultima_foto_vista = ahora
        self._aviso_sin_camara = False
        nombres = None
        if self.caras is not None and ahora - self._ultimo_reconocer >= CADA_S_RECONOCER:
            self._ultimo_reconocer = ahora
            nombres = [c["nombre"] for c in self.caras.reconocer(jpeg)]
            self._ultimos_nombres = nombres
            for n in nombres:
                self.vistos[n or "alguien"] = ahora
            conocidos = [n for n in nombres if n]
            self._saludar(conocidos, ahora)
            if conocidos and self.al_reconocer is not None:
                self.al_reconocer(conocidos)
        elif ahora - self._ultimo_reconocer <= 2 * CADA_S_RECONOCER:
            nombres = self._ultimos_nombres  # lo de hace un momento sirve para el aviso
        if self.vigilando:
            chica = preparar(jpeg)
            if chica is not None and self.detector.ver(chica):
                self._avisar_movimiento(jpeg, nombres, ahora)

    def _saludar(self, conocidos: list[str], ahora: float) -> None:
        if not self.cfg_caras.saludar:
            return
        espera = self.cfg_caras.horas_entre_saludos * 3600
        nuevos = [n for n in dict.fromkeys(conocidos) if ahora - self._saludados.get(n, -1e12) > espera]
        if not nuevos:
            return
        for n in nuevos:
            self._saludados[n] = ahora
        self.registro(f"Reconocí a {', '.join(nuevos)}: saludo.")
        self.sonreir()
        if self.saludo_personal is not None:
            ya = set(self.saludo_personal(nuevos) or ())  # a quien tiene algo pendiente
            nuevos = [n for n in nuevos if n not in ya]
        if nuevos:
            self.decir(frases.saludo(nuevos))

    def quien_esta(self, segundos: float = 120) -> list[str]:
        """Las caras conocidas que vio hace poco (la más reciente primero)."""
        ahora = self._reloj()
        recientes = [(t, n) for n, t in self.vistos.items() if n != "alguien" and ahora - t <= segundos]
        return [n for _, n in sorted(recientes, reverse=True)]

    def alguien_cerca(self, segundos: float) -> bool:
        ahora = self._reloj()
        return any(ahora - t <= segundos for t in self.vistos.values())

    def _avisar_movimiento(self, jpeg: bytes, nombres: list | None, ahora: float) -> None:
        self._avisos = [t for t in self._avisos if ahora - t < 3600]
        if self._avisos and ahora - self._avisos[-1] < self.cfg.espera_entre_avisos_s:
            return
        if len(self._avisos) >= self.cfg.max_avisos_por_hora:
            return
        quien = ""
        if nombres:
            conocidos = [n for n in nombres if n]
            desconocidas = len(nombres) - len(conocidos)
            partes = ([f"reconocí a {' y '.join(conocidos)}"] if conocidos else []) + (
                [f"{desconocidas} persona{'s' if desconocidas > 1 else ''} que no conozco"]
                if desconocidas else [])
            quien = " (" + "; ".join(partes) + ")" if partes else ""
        texto = f"RobotBee: vi movimiento a las {datetime.now():%H:%M}{quien}."
        self._avisos.append(ahora)
        self.registro(texto)
        self._mandar(texto, jpeg)

    def _sin_camara(self, ahora: float) -> None:
        if (self.vigilando and not self._aviso_sin_camara
                and ahora - self._ultima_foto_vista > self.cfg.sin_camara_s):
            self._aviso_sin_camara = True
            texto = ("RobotBee: me quedé sin cámara (el iPhone está en pausa o se desconectó), "
                     "así que no estoy viendo nada.")
            self.registro(texto)
            self._mandar(texto, None)

    def _mandar(self, texto: str, jpeg: bytes | None) -> None:
        """En otro hilo (WhatsApp tarda unos segundos), y de a uno."""
        if self.avisar is None or not self._avisando.acquire(blocking=False):
            return

        def enviar():
            try:
                self.avisar(texto, jpeg)
            except Exception as e:
                self.registro(f"No pude mandar el aviso del vigilante: {e}")
            finally:
                self._avisando.release()

        threading.Thread(target=enviar, name="aviso-vigilante", daemon=True).start()
