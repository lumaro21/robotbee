"""Seguir a una persona con la cámara, aunque se dé la vuelta.

Al empezar ("sígueme") la persona mira al robot: se detecta su cara y se aprenden los
colores de su ropa, de la cara para abajo (camisa y pantalón: la cámara va a ras del piso y,
de cerca, solo ve las piernas). Después, en cada foto, se busca esa mancha de colores
(CamShift de OpenCV), que se sigue viendo aunque la persona camine de espaldas.

- Con ropa de color se usan el tono y la saturación; con ropa gris, negra o blanca, la
  saturación y el brillo.
- Lo que ya había alrededor (el sofá, el piso) cuenta en contra: se busca lo que es más
  propio de la ropa que del fondo.
Todo corre en este PC, sin internet.
"""
from __future__ import annotations

import numpy as np

ANCHO = 320  # se achica la foto: para seguir colores no hace falta más
CALIDAD_MINIMA = 40  # qué tan parecida debe ser la zona (0-255) para creer que es la persona
AREA_MINIMA = 0.004  # una mancha más pequeña que esto (fracción de la foto) no es alguien
MIN_COLOR = 0.35  # si menos que esto de la ropa tiene color, se sigue por gris/brillo
PARECIDO_MINIMO = 0.6  # lo encontrado debe parecerse al menos esto a la ropa al aprenderla

# (canales de HSV, divisiones, rangos) para cada forma de mirar la ropa
MODOS = {
    "color": ([0, 1], [24, 16], [0, 180, 0, 256]),  # tono y saturación
    "gris": ([1, 2], [8, 16], [0, 256, 0, 256]),  # saturación y brillo
}


class ErrorSeguimiento(Exception):
    pass


class Seguimiento:
    def __init__(self) -> None:
        import cv2
        self._cv2 = cv2
        self._hist = None
        self.modo = "color"
        self._ventana = None  # (x, y, w, h) en la foto achicada
        self._ancho_ropa = 0
        self._referencia = 1.0

    def _imagen(self, jpeg: bytes):
        cv2 = self._cv2
        img = cv2.imdecode(np.frombuffer(jpeg, np.uint8), cv2.IMREAD_COLOR)
        if img is None:
            raise ErrorSeguimiento("La foto llegó dañada.")
        alto, ancho = img.shape[:2]
        return cv2.resize(img, (ANCHO, max(1, int(alto * ANCHO / ancho))))

    def _mascara(self, hsv):
        """En modo color, fuera lo muy oscuro o muy gris (su tono no dice nada)."""
        if self.modo != "color":
            return None
        return self._cv2.inRange(hsv, np.array((0, 40, 40)), np.array((180, 255, 255)))

    @staticmethod
    def region_ropa(caja: list[float]) -> list[float]:
        """De la cara para abajo hasta el borde de la foto (en proporciones), tres caras de
        ancho: camisa y pantalón."""
        x, y, w, h = caja
        cx = x + w / 2
        x0, x1 = max(0.0, cx - 1.5 * w), min(1.0, cx + 1.5 * w)
        y0 = min(1.0, y + 1.3 * h)
        if 1.0 - y0 < 0.05:  # la cara está muy abajo en la foto: se usa la cara misma
            return [x, y, w, h]
        return [x0, y0, x1 - x0, 1.0 - y0]

    def aprender(self, jpeg: bytes, caja: list[float]) -> None:
        """Aprende los colores de la ropa de la persona cuya cara está en `caja`."""
        cv2 = self._cv2
        img = self._imagen(jpeg)
        alto, ancho = img.shape[:2]
        x, y, w, h = self.region_ropa(caja)
        x0, y0 = int(x * ancho), int(y * alto)
        x1, y1 = max(x0 + 2, int((x + w) * ancho)), max(y0 + 2, int((y + h) * alto))
        hsv = cv2.cvtColor(img, cv2.COLOR_BGR2HSV)
        ropa = hsv[y0:y1, x0:x1]
        con_color = cv2.inRange(ropa, np.array((0, 40, 40)), np.array((180, 255, 255)))
        self.modo = "color" if float((con_color > 0).mean()) >= MIN_COLOR else "gris"
        canales, divisiones, rangos = MODOS[self.modo]
        mascara = self._mascara(hsv)
        en_ropa = np.zeros((alto, ancho), np.uint8)
        en_ropa[y0:y1, x0:x1] = 255
        if mascara is not None:
            en_ropa &= mascara
        hist = cv2.calcHist([hsv], canales, en_ropa, divisiones, rangos)
        if float(hist.sum()) < 20:
            raise ErrorSeguimiento("No distingo bien tu ropa: ponte frente a mí, con buena luz.")
        # Lo de alrededor (sofá, piso, pared) cuenta en contra: proporción ropa / fondo
        fondo_m = 255 - np.zeros((alto, ancho), np.uint8)
        fondo_m[y0:y1, x0:x1] = 0
        if mascara is not None:
            fondo_m &= mascara
        fondo = cv2.calcHist([hsv], canales, fondo_m, divisiones, rangos)
        hist = hist / max(1.0, float(hist.sum()))
        fondo = fondo / max(1.0, float(fondo.sum()))
        propio = np.clip(hist / (fondo + hist + 1e-6), 0, 1) * (hist > 0)
        propio = (propio * 255).astype(np.float32)
        if float(propio.max()) < 1:
            raise ErrorSeguimiento("Tu ropa se parece demasiado a lo que hay detrás: muévete "
                                   "a otro lugar o con más luz.")
        cv2.normalize(propio, propio, 0, 255, cv2.NORM_MINMAX)
        self._hist = propio
        self._ventana = (x0, y0, x1 - x0, y1 - y0)
        self._ancho_ropa = x1 - x0
        # Qué tanto se parece la ropa a sí misma: lo que se encuentre después se compara con esto
        proyeccion = self._proyectar(hsv)
        self._referencia = max(1.0, float(proyeccion[y0:y1, x0:x1].mean()))

    @property
    def listo(self) -> bool:
        return self._hist is not None

    def buscar(self, jpeg: bytes) -> dict | None:
        """Dónde está la persona: {"x": -1 a 1, "alto" y "ancho": fracción de la foto (más
        ancho = más cerca), "calidad"} o None."""
        if self._hist is None:
            raise ErrorSeguimiento("Primero hay que aprender a quién seguir.")
        cv2 = self._cv2
        img = self._imagen(jpeg)
        alto, ancho = img.shape[:2]
        hsv = cv2.cvtColor(img, cv2.COLOR_BGR2HSV)
        proyeccion = self._proyectar(hsv)
        # Empieza por la franja vertical (del ancho de la ropa) que más se le parece en toda la
        # foto: así la alcanza aunque se haya movido mucho entre una foto y otra.
        franja = min(ancho, max(8, self._ancho_ropa))
        columnas = np.convolve(proyeccion.sum(axis=0, dtype=np.float64), np.ones(franja), "valid")
        x0 = int(np.argmax(columnas))
        criterio = (cv2.TERM_CRITERIA_EPS | cv2.TERM_CRITERIA_COUNT, 10, 1)
        _, ventana = cv2.CamShift(proyeccion, (x0, 0, franja, alto), criterio)
        x, y, w, h = (int(v) for v in ventana)
        if w * h < AREA_MINIMA * ancho * alto:
            self._ventana = None
            return None
        calidad = float(proyeccion[y:y + h, x:x + w].mean()) if w and h else 0.0
        if calidad < max(CALIDAD_MINIMA * 0.5, PARECIDO_MINIMO * self._referencia):
            self._ventana = None
            return None
        self._ventana = (x, y, w, h)
        return {"x": round((x + w / 2) / ancho * 2 - 1, 2), "alto": round(h / alto, 2),
                "ancho": round(w / ancho, 2), "calidad": round(calidad)}

    def _proyectar(self, hsv):
        """Cada píxel: qué tanto se parece a la ropa (0-255)."""
        canales, _, rangos = MODOS[self.modo]
        proyeccion = self._cv2.calcBackProject([hsv], canales, self._hist, rangos, 1)
        mascara = self._mascara(hsv)
        if mascara is not None:
            proyeccion &= mascara
        return proyeccion
