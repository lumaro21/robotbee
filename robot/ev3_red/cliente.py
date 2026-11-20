"""Cliente HTTPS para el servidor del EV3.

- Solo confía en el certificado de NUESTRO EV3 (no en cualquiera). No mira la IP: solo
  nuestro EV3 tiene la clave de ese certificado, así que sigue valiendo si la IP cambia.
- Reusa conexiones abiertas: en el EV3 cada saludo TLS tarda.
- Varias conexiones a la vez, para que "detener" llegue aunque haya un movimiento en curso.
"""
from __future__ import annotations

import http.client
import json
import ssl
import threading
import time
from pathlib import Path

INACTIVA_MAX_S = 60  # el servidor cierra conexiones quietas a los 120 s


class ErrorEV3Red(Exception):
    def __init__(self, mensaje: str, estado: int = 0) -> None:
        super().__init__(mensaje)
        self.estado = estado


def contexto_ev3(certificado: Path) -> ssl.SSLContext:
    """TLS que solo acepta el certificado de nuestro EV3, esté en la IP que esté."""
    contexto = ssl.create_default_context(cafile=str(certificado))  # solo este, no los del sistema
    contexto.check_hostname = False  # la IP cambia con la red; la identidad la da el certificado
    return contexto


class ClienteEV3:
    def __init__(self, ip: str, puerto: int, certificado: Path, codigo: str,
                 timeout_s: float = 20) -> None:
        self.ip, self.puerto, self.timeout_s = ip, puerto, timeout_s
        self._contexto = contexto_ev3(certificado)
        self._cabeceras = {"Authorization": f"Bearer {codigo}",
                           "Content-Type": "application/json"}
        self._libres: list[tuple[http.client.HTTPSConnection, float]] = []
        self._candado = threading.Lock()

    def _tomar(self) -> tuple[http.client.HTTPSConnection, bool]:
        """Devuelve (conexión, ¿es reusada?)."""
        with self._candado:
            while self._libres:
                conexion, ultima = self._libres.pop()
                if time.monotonic() - ultima < INACTIVA_MAX_S:
                    return conexion, True
                conexion.close()
        return http.client.HTTPSConnection(self.ip, self.puerto, context=self._contexto,
                                           timeout=self.timeout_s), False

    def _devolver(self, conexion: http.client.HTTPSConnection) -> None:
        with self._candado:
            self._libres.append((conexion, time.monotonic()))

    def pedir(self, metodo: str, ruta: str, datos: dict | None = None,
              timeout_s: float | None = None, reintentar: bool = True) -> dict:
        cuerpo = json.dumps(datos).encode("utf-8") if datos is not None else None
        for intento in (1, 2):
            conexion, reusada = self._tomar()
            conexion.timeout = timeout_s or self.timeout_s
            if conexion.sock is not None:
                conexion.sock.settimeout(conexion.timeout)
            try:
                conexion.request(metodo, ruta, body=cuerpo, headers=self._cabeceras)
                respuesta = conexion.getresponse()
                texto = respuesta.read()
            except (OSError, http.client.HTTPException) as e:
                conexion.close()
                # Una conexión reusada pudo haberla cerrado el EV3: un reintento con una nueva.
                # Los movimientos no se reintentan (podrían repetirse).
                if intento == 1 and reusada and reintentar:
                    continue
                raise ConnectionError(f"No pude hablar con el EV3 en {self.ip}: {e}") from e
            self._devolver(conexion)
            try:
                resultado = json.loads(texto) if texto else {}
            except ValueError:
                resultado = {"error": texto[:200].decode("utf-8", "replace")}
            if respuesta.status != 200:
                raise ErrorEV3Red(resultado.get("error", f"HTTP {respuesta.status}"),
                                  respuesta.status)
            return resultado
        raise AssertionError("inalcanzable")

    def cerrar(self) -> None:
        with self._candado:
            for conexion, _ in self._libres:
                conexion.close()
            self._libres.clear()
