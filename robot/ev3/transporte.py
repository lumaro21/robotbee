"""Cómo llegan los bytes al EV3: cable USB o Bluetooth."""
from __future__ import annotations


class EV3NoEncontrado(ConnectionError):
    """No se pudo conectar con el EV3. El mensaje explica qué revisar."""


class TransporteUSB:
    """El EV3 aparece en Windows como un dispositivo HID; no necesita drivers."""

    VID = 0x0694  # LEGO
    PID = 0x0005  # EV3
    TAM_REPORTE = 1024

    def __init__(self) -> None:
        try:
            import hid
        except ImportError as e:
            raise EV3NoEncontrado("Falta la librería hidapi (pip install hidapi)") from e
        if not hid.enumerate(self.VID, self.PID):
            raise EV3NoEncontrado(
                "No encuentro el EV3 por USB. Conéctalo con el cable al puerto de la "
                "parte de arriba del ladrillo (el que dice PC) y enciéndelo.")
        self._d = hid.device()
        try:
            self._d.open(self.VID, self.PID)
        except OSError as e:
            raise EV3NoEncontrado(
                f"Vi el EV3 por USB pero no pude abrirlo ({e}). "
                "¿Lo tiene abierto otro programa, como el software de LEGO?") from e

    def enviar(self, datos: bytes) -> None:
        # El primer byte es el número de reporte HID (0 = sin número).
        if self._d.write(b"\x00" + datos) < 0:
            raise ConnectionError("Se perdió la conexión USB con el EV3")

    def recibir(self, timeout_s: float) -> bytes:
        datos = bytes(self._d.read(self.TAM_REPORTE, max(1, int(timeout_s * 1000))))
        if len(datos) < 2:
            raise TimeoutError("El EV3 no respondió a tiempo")
        largo = datos[0] | (datos[1] << 8)
        return datos[:2 + largo]

    def cerrar(self) -> None:
        self._d.close()


class TransporteSerial:
    """Bluetooth: al emparejar el EV3, Windows crea un puerto COM."""

    def __init__(self, puerto: str) -> None:
        if not puerto:
            raise EV3NoEncontrado(
                "Para usar Bluetooth pon el puerto COM del EV3 en robot.toml (puerto_bluetooth).")
        import serial
        try:
            self._s = serial.Serial(puerto, 115200, timeout=2, write_timeout=2)
        except serial.SerialException as e:
            raise EV3NoEncontrado(
                f"No pude abrir {puerto} ({e}). ¿El EV3 está encendido, con Bluetooth "
                "activado y emparejado con el PC?") from e

    def enviar(self, datos: bytes) -> None:
        self._s.write(datos)

    def recibir(self, timeout_s: float) -> bytes:
        self._s.timeout = timeout_s
        cabecera = self._s.read(2)
        if len(cabecera) < 2:
            raise TimeoutError("El EV3 no respondió a tiempo")
        largo = cabecera[0] | (cabecera[1] << 8)
        resto = self._s.read(largo)
        if len(resto) < largo:
            raise TimeoutError("Respuesta incompleta del EV3")
        return cabecera + resto

    def cerrar(self) -> None:
        self._s.close()


def abrir_transporte(conexion: str, puerto_bluetooth: str = ""):
    if conexion == "usb":
        return TransporteUSB()
    if conexion == "bluetooth":
        return TransporteSerial(puerto_bluetooth)
    raise ValueError(f'conexion debe ser "usb" o "bluetooth", no "{conexion}"')
