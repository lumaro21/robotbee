"""¿Se movió algo? Compara cada foto con el fondo que la cámara venía viendo.

Corre en este PC y no gasta créditos. Trabaja con fotos diminutas (64x48 en grises) y
descuenta los cambios de luz de toda la imagen, que la cámara hace sola al ajustar el brillo.
"""
from __future__ import annotations

import numpy as np

TAMANO = (64, 48)


def preparar(jpeg: bytes) -> np.ndarray | None:
    """JPEG -> foto chiquita en grises y algo borrosa (así el ruido no cuenta como movimiento)."""
    import cv2
    img = cv2.imdecode(np.frombuffer(jpeg, np.uint8), cv2.IMREAD_GRAYSCALE)
    if img is None:
        return None
    return cv2.GaussianBlur(cv2.resize(img, TAMANO), (5, 5), 0).astype(np.float32)


class DetectorMovimiento:
    def __init__(self, umbral_pixel: float = 25, fraccion: float = 0.02, seguidas: int = 2,
                 calentamiento: int = 6, adaptacion: float = 0.1) -> None:
        self.umbral_pixel = umbral_pixel  # cuánto debe cambiar un punto para contar
        self.fraccion = fraccion  # qué parte de la imagen debe cambiar (2 %)
        self.seguidas = seguidas  # en cuántas fotos seguidas (descarta un destello)
        self.calentamiento = calentamiento  # fotos para aprender el fondo antes de avisar
        self.adaptacion = adaptacion  # qué tan rápido el fondo absorbe lo que se queda quieto
        self.reiniciar()

    def reiniciar(self) -> None:
        self._fondo: np.ndarray | None = None
        self._vistas = 0
        self._en_fila = 0
        self.cambio = 0.0

    def ver(self, foto: np.ndarray) -> bool:
        """True cuando hay movimiento (en `seguidas` fotos seguidas)."""
        if self._fondo is None:
            self._fondo, self._vistas = foto.copy(), 1
            return False
        diferencia = np.abs((foto - foto.mean()) - (self._fondo - self._fondo.mean()))
        self.cambio = float((diferencia > self.umbral_pixel).mean())
        self._fondo = (1 - self.adaptacion) * self._fondo + self.adaptacion * foto
        self._vistas += 1
        if self._vistas <= self.calentamiento:
            return False
        self._en_fila = self._en_fila + 1 if self.cambio > self.fraccion else 0
        return self._en_fila >= self.seguidas
