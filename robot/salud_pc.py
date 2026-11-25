"""Vigila la memoria del PC y avisa por voz cuando se queda sin ella.

Con poca RAM libre, Windows saca de la memoria partes del robot (Whisper, sobre todo) y cada
respuesta tarda varios segundos más. Cada medio minuto mira cuánta memoria queda; si sigue
baja un rato, lo dice en voz alta (una vez cada tanto) y nombra los programas que más gastan.
También guarda la última lectura, para el panel.
"""
from __future__ import annotations

import os
import threading
import time

from robot.config import ConfigPC

# Nombres de proceso -> cómo se llaman para una persona
NOMBRES = {
    "chrome": "Chrome", "msedge": "Edge", "firefox": "Firefox", "code": "VS Code",
    "msedgewebview2": "Edge WebView (apps como Claude, Teams o Widgets)", "claude": "Claude",
    "chatgpt": "ChatGPT", "acrobat": "Acrobat", "acrord32": "Acrobat",
    "onedrive": "OneDrive", "onedrive.sync.service": "OneDrive", "teams": "Teams",
    "ms-teams": "Teams", "spotify": "Spotify", "discord": "Discord", "whatsapp": "WhatsApp",
    "winword": "Word", "excel": "Excel", "powerpnt": "PowerPoint", "outlook": "Outlook",
    "olk": "Outlook", "zoom": "Zoom", "steam": "Steam", "steamwebhelper": "Steam",
}
# Partes de Windows o del propio robot: no tiene sentido pedir que se cierren
NO_SE_CIERRAN = {"system", "memory compression", "registry", "svchost", "msmpeng", "dwm",
                 "explorer", "csrss", "lsass", "services", "wininit", "smss", "secure system",
                 "searchhost", "startmenuexperiencehost", "nvcontainer", "nvdisplay.container",
                 "python", "pythonw", "idle"}


def _leer_memoria() -> dict:
    import psutil
    m = psutil.virtual_memory()
    return {"libre_mb": round(m.available / 2**20), "total_mb": round(m.total / 2**20),
            "usado_pct": round(m.percent)}


def _programas_grandes(cuantos: int = 3) -> list[tuple[str, int]]:
    """Los programas que más memoria tienen reservada (sumando todos sus procesos), en MB."""
    import psutil
    yo = os.getpid()
    por_nombre: dict[str, int] = {}
    for p in psutil.process_iter(["name", "memory_info"]):
        try:
            if p.pid == yo or not p.info["memory_info"]:
                continue
            nombre = (p.info["name"] or "").lower().removesuffix(".exe")
            if not nombre or nombre in NO_SE_CIERRAN:
                continue
            mi = p.info["memory_info"]
            usado = getattr(mi, "private", 0) or mi.rss  # en Windows: lo reservado de verdad
            legible = NOMBRES.get(nombre, nombre)
            por_nombre[legible] = por_nombre.get(legible, 0) + usado
        except Exception:
            continue
    orden = sorted(por_nombre.items(), key=lambda x: -x[1])[:cuantos]
    return [(n, round(b / 2**20)) for n, b in orden]


def en_gb(mb: float) -> str:
    return f"{mb / 1024:.1f}".replace(".", ",")


class AvisoMemoria:
    def __init__(self, decir, registro=print, cfg: ConfigPC | None = None, cada_s: float = 30,
                 leer=_leer_memoria, programas=_programas_grandes,
                 reloj=time.monotonic) -> None:
        self.decir = decir
        self.registro = registro
        self.cfg = cfg or ConfigPC()
        self.cada_s = cada_s
        self._leer = leer
        self._programas = programas
        self._reloj = reloj
        self.ultima: dict = {}
        self.programas: list[tuple[str, int]] = []
        self._bajas_seguidas = 0
        self._ultimo_aviso = -1e12
        self._parar = threading.Event()

    def revisar(self) -> str | None:
        """Lee la memoria; si toca, avisa. Devuelve lo que dijo (o None)."""
        try:
            self.ultima = self._leer()
        except Exception as e:
            self.ultima = {}
            self.registro(f"No pude leer la memoria del PC: {e}")
            return None
        libre = self.ultima["libre_mb"]
        minimo = self.cfg.memoria_minima_mb
        self.ultima["baja"] = libre < minimo
        if libre >= minimo:
            self._bajas_seguidas = 0
            return None
        self._bajas_seguidas += 1
        # Un momento con poca memoria pasa solo (algo que abre y cierra): avisa si sigue baja
        if not self.cfg.avisar_memoria or self._bajas_seguidas < 2:
            return None
        if self._reloj() - self._ultimo_aviso < self.cfg.repetir_aviso_min * 60:
            return None
        self._ultimo_aviso = self._reloj()
        try:
            self.programas = self._programas()
        except Exception:
            self.programas = []
        detalle = ", ".join(f"{n} ({en_gb(mb)} GB)" for n, mb in self.programas)
        self.registro(f"Memoria del PC baja: quedan {libre} MB libres de {en_gb(self.ultima['total_mb'])} GB."
                      + (f" Lo que más gasta: {detalle}." if detalle else ""))
        nombres = [n.split(" (")[0] for n, _ in self.programas[:2]]
        cerrar = (f" Si puedes, cierra {' o '.join(nombres)}." if nombres
                  else " Si puedes, cierra algunos programas.")
        texto = ("Ojo: el computador se está quedando sin memoria, y por eso me demoro en "
                 "responder." + cerrar)
        self.decir(texto)
        return texto

    def resumen(self) -> str:
        """Para el registro al arrancar."""
        try:
            m = self._leer()
        except Exception:
            return "PC: no pude leer la memoria."
        aviso = " (poca: el robot puede ir lento)" if m["libre_mb"] < self.cfg.memoria_minima_mb else ""
        return f"PC: {en_gb(m['libre_mb'])} GB de memoria libres de {en_gb(m['total_mb'])} GB{aviso}"

    def iniciar(self) -> None:
        def bucle() -> None:
            while not self._parar.wait(self.cada_s):
                self.revisar()
        threading.Thread(target=bucle, name="memoria-pc", daemon=True).start()

    def detener(self) -> None:
        self._parar.set()
