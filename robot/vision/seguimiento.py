"""Seguir a una persona con la cámara, aunque se dé la vuelta.

Al empezar ("sígueme") la persona mira al robot: se detecta su cara y se aprenden los
colores de su ropa, justo debajo. Después, en cada foto, se busca esa mancha de colores
(CamShift de OpenCV), que se sigue viendo aunque la persona camine de espaldas.
Todo corre en este PC, sin internet.
"""
from __future__ import annotations

import numpy as np

ANCHO = 320  # se achica la foto: para seguir colores no hace falta más
CALIDAD_MINIMA = 40  # qué tan parecida debe ser la zona (0-255) para creer que es la persona
AREA_MINIMA = 0.004  # una mancha más pequeña que esto (fracción de la foto) no es alguien


class ErrorSeguimiento(Exception):
    pass


class Seguimiento:
    def __init__(self) -> None:
        import cv2
        self._cv2 = cv2
        self._hist = None
        self._ventana = None  # (x, y, w, h) en la foto achicada

    def _imagen(self, jpeg: bytes):
        cv2 = self._cv2
        img = cv2.imdecode(np.frombuffer(jpeg, np.uint8), cv2.IMREAD_COLOR)
        if img is None:
            raise ErrorSeguimiento("La foto llegó dañada.")
        alto, ancho = img.shape[:2]
        return cv2.resize(img, (ANCHO, max(1, int(alto * ANCHO / ancho))))

    def _hsv_y_mascara(self, img):
        cv2 = self._cv2
        hsv = cv2.cvtColor(img, cv2.COLOR_BGR2HSV)
        # Fuera lo muy oscuro o muy gris: su color no dice nada
        mascara = cv2.inRange(hsv, np.array((0, 40, 40)), np.array((180, 255, 255)))
        return hsv, mascara

    @staticmethod
    def region_ropa(caja: list[float]) -> list[float]:
        """Debajo de la cara (en proporciones de la foto): el pecho, tres caras de ancho."""
        x, y, w, h = caja
        cx = x + w / 2
        x0, x1 = max(0.0, cx - 1.5 * w), min(1.0, cx + 1.5 * w)
        y0, y1 = min(1.0, y + 1.4 * h), min(1.0, y + 4.0 * h)
        if y1 - y0 < 0.05:  # la cara está muy abajo en la foto: se usa la cara misma
            return [x, y, w, h]
        return [x0, y0, x1 - x0, y1 - y0]

    def aprender(self, jpeg: bytes, caja: list[float]) -> None:
        """Aprende los colores de la ropa de la persona cuya cara está en `caja`."""
        cv2 = self._cv2
        img = self._imagen(jpeg)
        alto, ancho = img.shape[:2]
        x, y, w, h = self.region_ropa(caja)
        x0, y0 = int(x * ancho), int(y * alto)
        x1, y1 = max(x0 + 2, int((x + w) * ancho)), max(y0 + 2, int((y + h) * alto))
        hsv, mascara = self._hsv_y_mascara(img)
        hist = cv2.calcHist([hsv[y0:y1, x0:x1]], [0, 1], mascara[y0:y1, x0:x1],
                            [24, 16], [0, 180, 0, 256])
        if float(hist.sum()) < 20:
            raise ErrorSeguimiento("No distingo bien los colores de tu ropa: ponte frente a mí, "
                                   "con buena luz.")
        cv2.normalize(hist, hist, 0, 255, cv2.NORM_MINMAX)
        self._hist = hist
        self._ventana = (x0, y0, x1 - x0, y1 - y0)

    @property
    def listo(self) -> bool:
        return self._hist is not None

    def buscar(self, jpeg: bytes) -> dict | None:
        """Dónde está la persona: {"x": -1 a 1, "alto": fracción de la foto, "calidad"} o None."""
        if self._hist is None:
            raise ErrorSeguimiento("Primero hay que aprender a quién seguir.")
        cv2 = self._cv2
        img = self._imagen(jpeg)
        alto, ancho = img.shape[:2]
        hsv, mascara = self._hsv_y_mascara(img)
        proyeccion = cv2.calcBackProject([hsv], [0, 1], self._hist, [0, 180, 0, 256], 1)
        proyeccion &= mascara
        criterio = (cv2.TERM_CRITERIA_EPS | cv2.TERM_CRITERIA_COUNT, 10, 1)
        if self._ventana and self._ventana[2] > 1:
            # Empieza donde la vio la última vez, con margen: si se movió rápido, igual la alcanza
            px, py, pw, ph = self._ventana
            x0, y0 = max(0, px - pw), max(0, py - ph // 2)
            ventana = (x0, y0, min(ancho, px + 2 * pw) - x0, min(alto, py + ph + ph // 2) - y0)
        else:
            ventana = (0, 0, ancho, alto)
        _, ventana = cv2.CamShift(proyeccion, ventana, criterio)
        x, y, w, h = (int(v) for v in ventana)
        if w * h < AREA_MINIMA * ancho * alto:
            self._ventana = None  # la perdió: la próxima vez busca en toda la foto
            return None
        calidad = float(proyeccion[y:y + h, x:x + w].mean()) if w and h else 0.0
        if calidad < CALIDAD_MINIMA:
            self._ventana = None
            return None
        self._ventana = (x, y, w, h)
        return {"x": round((x + w / 2) / ancho * 2 - 1, 2), "alto": round(h / alto, 2),
                "calidad": round(calidad)}
