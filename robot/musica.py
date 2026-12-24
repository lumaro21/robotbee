"""Música de YouTube por el parlante del PC (por ejemplo, el Kalley por Bluetooth).

Busca con yt-dlp (sin descargar nada) y reproduce en el reproductor oficial de YouTube,
en una ventana aparte de Chrome (o Edge, según robot.toml):
- con TU perfil (perfil = "Default", "Profile 1"...): tu sesión de YouTube, sin anuncios si
  tienes Premium. Para detenerla se cierra solo esa ventana, que el robot recuerda.
- o con un perfil aparte (perfil = "aparte"): una instancia separada del navegador.
Pausa y "siguiente" usan las teclas multimedia de Windows.

En el Mac (MusicaMac) la ventana es siempre la del perfil aparte: pausar la cierra y seguir la
abre otra vez donde iba. "Siguiente" y "anterior" solo funcionan en Windows.
"""
from __future__ import annotations

import os
import subprocess
import sys
import threading
import time
from pathlib import Path

from robot.config import RAIZ

CARPETA_DATOS = RAIZ / "datos"
APPS_MAC = (Path("/Applications"), Path.home() / "Applications")
NAVEGADORES = {
    "chrome": [Path(os.environ.get("ProgramFiles", "")) / "Google/Chrome/Application/chrome.exe",
               Path(os.environ.get("ProgramFiles(x86)", "")) / "Google/Chrome/Application/chrome.exe",
               Path(os.environ.get("LOCALAPPDATA", "")) / "Google/Chrome/Application/chrome.exe",
               *(base / "Google Chrome.app/Contents/MacOS/Google Chrome" for base in APPS_MAC)],
    "edge": [Path(os.environ.get("ProgramFiles(x86)", "")) / "Microsoft/Edge/Application/msedge.exe",
             Path(os.environ.get("ProgramFiles", "")) / "Microsoft/Edge/Application/msedge.exe",
             *(base / "Microsoft Edge.app/Contents/MacOS/Microsoft Edge" for base in APPS_MAC)],
}
# Teclas multimedia de Windows (las que respeta YouTube en el navegador)
TECLAS = {"pausar": 0xB3, "seguir": 0xB3, "siguiente": 0xB0, "anterior": 0xB1}


class ErrorMusica(Exception):
    pass


def encontrar_navegador(preferido: str = "chrome") -> Path | None:
    """El navegador preferido ("chrome" o "edge"); si no está instalado, el otro."""
    orden = [preferido] + [n for n in NAVEGADORES if n != preferido]
    for nombre in orden:
        for ruta in NAVEGADORES.get(nombre, []):
            if ruta.is_file():
                return ruta
    return None


def carpeta_perfil(navegador: Path) -> Path:
    """Un perfil propio por navegador (Chrome y Edge no deben compartir perfil)."""
    return CARPETA_DATOS / f"navegador_musica_{navegador.stem.lower()}"


def _com(funcion):
    """pycaw usa COM de Windows, que hay que iniciar en cada hilo."""
    import comtypes
    try:
        comtypes.CoInitialize()
    except OSError:
        pass
    try:
        return funcion()
    finally:
        try:
            comtypes.CoUninitialize()
        except OSError:
            pass


def _osascript(orden: str) -> str:
    """Una orden de AppleScript en el Mac (el volumen no necesita permisos)."""
    r = subprocess.run(["osascript", "-e", orden], capture_output=True, text=True, timeout=10)
    if r.returncode != 0:
        raise ErrorMusica(f"El Mac no dejó cambiar el volumen: {r.stderr.strip()}")
    return r.stdout.strip()


def salida_de_audio() -> str:
    if sys.platform != "win32":
        return "el parlante de este computador"
    from pycaw.pycaw import AudioUtilities
    return _com(lambda: AudioUtilities.GetSpeakers().FriendlyName)


def poner_volumen(porcentaje: int) -> int:
    porcentaje = max(0, min(100, int(porcentaje)))
    if sys.platform == "darwin":
        _osascript(f"set volume output volume {porcentaje}")
        return porcentaje
    from pycaw.pycaw import AudioUtilities
    _com(lambda: AudioUtilities.GetSpeakers().EndpointVolume.SetMasterVolumeLevelScalar(
        porcentaje / 100, None))
    return porcentaje


def leer_volumen() -> int:
    if sys.platform == "darwin":
        volumen = _osascript("output volume of (get volume settings)")
        if not volumen.isdigit():  # "missing value": un parlante sin volumen propio (HDMI)
            raise ErrorMusica("El parlante que usa el Mac no deja leer su volumen.")
        return int(volumen)
    from pycaw.pycaw import AudioUtilities
    return _com(lambda: round(
        AudioUtilities.GetSpeakers().EndpointVolume.GetMasterVolumeLevelScalar() * 100))


def ventanas_de(programa: str) -> set[int]:
    """Ventanas visibles (de primer nivel) de un programa, p. ej. "chrome.exe"."""
    import ctypes
    import ctypes.wintypes as w

    import psutil
    user32 = ctypes.windll.user32
    encontradas: set[int] = set()

    @ctypes.WINFUNCTYPE(w.BOOL, w.HWND, w.LPARAM)
    def cada(hwnd, _):
        if user32.IsWindowVisible(hwnd) and user32.GetWindowTextLengthW(hwnd) > 0:
            pid = w.DWORD()
            user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
            try:
                if psutil.Process(pid.value).name().lower() == programa.lower():
                    encontradas.add(hwnd)
            except psutil.Error:
                pass
        return True

    user32.EnumWindows(cada, 0)
    return encontradas


def cerrar_ventana(hwnd: int, programa: str) -> bool:
    """Pide cerrar UNA ventana (como tocar su X), solo si sigue siendo de ese programa."""
    if hwnd not in ventanas_de(programa):
        return False
    import ctypes
    ctypes.windll.user32.PostMessageW(hwnd, 0x0010, 0, 0)  # WM_CLOSE
    return True


def _pulsar_tecla(codigo: int) -> None:
    import ctypes
    teclado = ctypes.windll.user32
    teclado.keybd_event(codigo, 0, 0, 0)
    teclado.keybd_event(codigo, 0, 2, 0)  # 2 = soltar la tecla


def buscar_en_youtube(consulta: str, cantidad: int = 1) -> list[dict]:
    import yt_dlp
    opciones = {"quiet": True, "no_warnings": True, "extract_flat": True, "skip_download": True}
    with yt_dlp.YoutubeDL(opciones) as y:
        r = y.extract_info(f"ytsearch{cantidad}:{consulta}", download=False)
    return [{"id": e["id"], "titulo": e.get("title", ""),
             "canal": e.get("channel") or e.get("uploader") or "", "duracion_s": e.get("duration")}
            for e in r.get("entries", []) if e.get("id")]


class Musica:
    def __init__(self, navegador: str | Path | None = "chrome", perfil: str = "aparte",
                 buscar=buscar_en_youtube, tecla=_pulsar_tecla, salida=salida_de_audio,
                 lanzar=subprocess.Popen, ventanas=ventanas_de, cerrar=cerrar_ventana,
                 esperar=time.sleep) -> None:
        # navegador: "chrome", "edge" o la ruta de un ejecutable.
        # perfil: carpeta de tu perfil ("Default", "Profile 1"...) o "aparte".
        if isinstance(navegador, Path):
            self.navegador = navegador
        else:
            self.navegador = encontrar_navegador(navegador or "chrome")
        self.perfil = perfil
        self._buscar, self._tecla, self._salida, self._lanzar = buscar, tecla, salida, lanzar
        self._ventanas, self._cerrar, self._esperar = ventanas, cerrar, esperar
        self._proceso: subprocess.Popen | None = None
        self._ventana: int | None = None  # la ventana de música abierta con tu perfil
        self.actual: dict | None = None
        self._candado = threading.Lock()

    @property
    def _programa(self) -> str:
        return self.navegador.name if self.navegador else ""

    def poner(self, busqueda: str, mezcla: bool = True) -> dict:
        if self.navegador is None:
            raise ErrorMusica("No encontré Chrome ni Edge en este computador.")
        resultados = self._buscar(busqueda)
        if not resultados:
            raise ErrorMusica(f"No encontré nada en YouTube para «{busqueda}».")
        video = resultados[0]
        url = f"https://www.youtube.com/watch?v={video['id']}"
        if mezcla:  # "Mix" de YouTube: sigue con canciones parecidas
            url += f"&list=RD{video['id']}"
        with self._candado:
            self._cerrar_ventana()
            antes = self._ventanas(self._programa)
            self._abrir(url)
            if self.perfil != "aparte":
                self._ventana = self._esperar_ventana_nueva(antes)
            self.actual = {**video, "url": url, "mezcla": mezcla}
        return {"sonando": video["titulo"], "canal": video["canal"], "mezcla": mezcla,
                "sale_por": self._salida()}

    def _abrir(self, url: str) -> None:
        """Abre el navegador en su propia ventana con esa dirección."""
        if self.perfil == "aparte":
            perfil = carpeta_perfil(self.navegador)
            perfil.mkdir(parents=True, exist_ok=True)
            opciones = [f"--user-data-dir={perfil}", "--no-first-run",
                        "--no-default-browser-check"]
        else:
            opciones = [f"--profile-directory={self.perfil}"]
        self._proceso = self._lanzar(
            [str(self.navegador), *opciones, f"--app={url}",
             "--autoplay-policy=no-user-gesture-required", "--window-size=640,400"],
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

    def controlar(self, accion: str) -> dict:
        if accion == "detener":
            self.detener()
            return {"detenida": True}
        if accion not in TECLAS:
            raise ErrorMusica(f"Acción desconocida: {accion}")
        if self.actual is None:
            raise ErrorMusica("No hay música sonando. Usa poner_musica primero.")
        self._tecla(TECLAS[accion])
        return {"hecho": accion}

    def detener(self) -> None:
        with self._candado:
            self._cerrar_ventana()
            self.actual = None

    def _esperar_ventana_nueva(self, antes: set[int]) -> int | None:
        """La ventana que apareció al abrir la música (la única que el robot cerrará)."""
        for _ in range(30):  # hasta ~9 s
            self._esperar(0.3)
            nuevas = self._ventanas(self._programa) - antes
            if nuevas:
                return min(nuevas)
        return None

    def _cerrar_ventana(self) -> None:
        """Cierra la ventana de música. Con tu perfil: solo la ventana que abrió el robot (tus
        otras ventanas siguen abiertas). Con perfil aparte: los procesos de ese perfil."""
        if self._ventana is not None:
            self._cerrar(self._ventana, self._programa)
            self._ventana = None
        elif self.actual is not None and self.perfil != "aparte":
            self._tecla(TECLAS["pausar"])  # no se encontró la ventana: al menos pausar
        import psutil
        perfil = str(CARPETA_DATOS / "navegador_musica").lower()
        for p in psutil.process_iter(["cmdline"]):
            try:
                if any(perfil in str(parte).lower() for parte in (p.info["cmdline"] or [])):
                    p.kill()
            except (psutil.NoSuchProcess, psutil.AccessDenied):
                continue
        self._proceso = None


class MusicaMac(Musica):
    """La música fuera de Windows, sin teclas multimedia ni ventanas de Windows.

    Usa siempre el perfil aparte, que se puede cerrar sin tocar tus otras ventanas."""

    def __init__(self, navegador: str | Path | None = "chrome", reloj=time.monotonic, **kw) -> None:
        super().__init__(navegador, "aparte", ventanas=lambda programa: set(), **kw)
        self._reloj = reloj
        self._inicio = 0.0  # cuándo empezó a sonar (descontando las pausas)
        self._pausada_en: float | None = None  # segundos que llevaba al pausarla

    def poner(self, busqueda: str, mezcla: bool = True) -> dict:
        r = super().poner(busqueda, mezcla)
        self._inicio, self._pausada_en = self._reloj(), None
        return r

    def controlar(self, accion: str) -> dict:
        if accion in ("siguiente", "anterior"):
            raise ErrorMusica("En el Mac no puedo cambiar de canción: pídeme otra por su nombre.")
        if accion not in ("pausar", "seguir"):
            return super().controlar(accion)
        with self._candado:
            if self.actual is None:
                raise ErrorMusica("No hay música sonando. Usa poner_musica primero.")
            if accion == "pausar" and self._pausada_en is None:
                self._pausada_en = self._reloj() - self._inicio
                self._cerrar_ventana()
            elif accion == "seguir" and self._pausada_en is not None:
                # En una mezcla, pasada la primera canción no se sabe por cuál iba: desde el inicio
                segundo = int(self._pausada_en)
                if segundo >= (self.actual.get("duracion_s") or float("inf")):
                    segundo = 0
                self._abrir(self.actual["url"] + (f"&t={segundo}s" if segundo else ""))
                self._inicio, self._pausada_en = self._reloj() - segundo, None
        return {"hecho": accion}


def crear_musica(navegador: str, perfil: str) -> Musica:
    return Musica(navegador, perfil) if sys.platform == "win32" else MusicaMac(navegador)
