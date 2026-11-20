"""Reconocer caras conocidas en las fotos del iPhone, en este PC (OpenCV), sin internet.

Una cara se aprende solo cuando la persona lo pide ("aprende mi cara, soy Luisa"). No se guarda
la foto: solo una huella de 128 números por muestra, en datos/caras/caras.json.

Modelos oficiales de OpenCV (github.com/opencv/opencv_zoo), en datos/modelos/caras:
YuNet encuentra las caras y SFace calcula la huella de cada una.
"""
from __future__ import annotations

import json
import threading
from pathlib import Path

import numpy as np

from robot.config import RAIZ

MODELOS = RAIZ / "datos" / "modelos" / "caras"
DETECTOR = MODELOS / "face_detection_yunet_2023mar.onnx"
RECONOCEDOR = MODELOS / "face_recognition_sface_2021dec.onnx"
ARCHIVO = RAIZ / "datos" / "caras" / "caras.json"
UMBRAL = 0.40  # parecido mínimo (coseno). SFace recomienda 0,363; un poco más estricto.
MAX_MUESTRAS = 8  # por persona: varias fotos (de frente, de lado, con otra luz) la reconocen mejor
LADO_MINIMO = 50  # caras más pequeñas (lejos) no se reconocen bien
ANCHO_MAX = 640  # se achica la foto para que sea rápido


class ErrorCaras(Exception):
    """Algo impide aprender o reconocer. El mensaje explica qué hacer."""


def parecido(a: np.ndarray, b: np.ndarray) -> float:
    return float(np.dot(a, b) / (np.linalg.norm(a) * np.linalg.norm(b) + 1e-9))


class Caras:
    def __init__(self, archivo: Path = ARCHIVO, detector: Path = DETECTOR,
                 reconocedor: Path = RECONOCEDOR, umbral: float = UMBRAL) -> None:
        import cv2
        for modelo in (detector, reconocedor):
            if not Path(modelo).exists():
                raise ErrorCaras(f"Falta el modelo {Path(modelo).name} en {Path(modelo).parent}.")
        self._cv2 = cv2
        self._detector = cv2.FaceDetectorYN.create(str(detector), "", (320, 320), 0.8, 0.3, 5000)
        self._reconocedor = cv2.FaceRecognizerSF.create(str(reconocedor), "")
        self.archivo = Path(archivo)
        self.umbral = umbral
        self._candado = threading.Lock()
        self._personas: dict[str, list[np.ndarray]] = self._cargar()

    # --- Guardar ---------------------------------------------------------------

    def _cargar(self) -> dict[str, list[np.ndarray]]:
        try:
            datos = json.loads(self.archivo.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}
        return {nombre: [np.array(m, dtype=np.float32) for m in muestras]
                for nombre, muestras in datos.items() if isinstance(muestras, list)}

    def _guardar(self) -> None:
        self.archivo.parent.mkdir(parents=True, exist_ok=True)
        datos = {n: [[round(float(x), 5) for x in m] for m in ms] for n, ms in self._personas.items()}
        self.archivo.write_text(json.dumps(datos, ensure_ascii=False), encoding="utf-8")

    # --- Ver -------------------------------------------------------------------

    def _imagen(self, jpeg: bytes):
        img = self._cv2.imdecode(np.frombuffer(jpeg, np.uint8), self._cv2.IMREAD_COLOR)
        if img is None:
            raise ErrorCaras("La foto llegó dañada.")
        alto, ancho = img.shape[:2]
        if ancho > ANCHO_MAX:
            escala = ANCHO_MAX / ancho
            img = self._cv2.resize(img, (ANCHO_MAX, int(alto * escala)))
        return img

    def _encontrar(self, img) -> list:
        alto, ancho = img.shape[:2]
        self._detector.setInputSize((ancho, alto))
        _, caras = self._detector.detect(img)
        if caras is None:
            return []
        return [c for c in caras if min(c[2], c[3]) >= LADO_MINIMO]

    def _huella(self, img, cara) -> np.ndarray:
        alineada = self._reconocedor.alignCrop(img, cara)
        return self._reconocedor.feature(alineada).flatten().astype(np.float32)

    def _quien(self, huella: np.ndarray) -> tuple[str | None, float]:
        mejor, puntos = None, 0.0
        for nombre, muestras in self._personas.items():
            for m in muestras:
                p = parecido(huella, m)
                if p > puntos:
                    mejor, puntos = nombre, p
        return (mejor if puntos >= self.umbral else None), puntos

    def reconocer(self, jpeg: bytes, con_posicion: bool = False) -> list[dict]:
        """Las caras de la foto: [{"nombre": "Luisa" o None si no la conoce, "parecido": 0.6}].

        con_posicion=True agrega dónde está cada una, para ir hacia ella: "x" de -1 (borde
        izquierdo de la foto) a 1 (borde derecho), y "tamano" = ancho de la cara / ancho de la
        foto (más grande = más cerca)."""
        img = self._imagen(jpeg)
        with self._candado:
            resultado = []
            for cara in self._encontrar(img):
                nombre, puntos = self._quien(self._huella(img, cara))
                r = {"nombre": nombre, "parecido": round(puntos, 2)}
                if con_posicion:
                    alto, ancho = img.shape[:2]
                    x, y, w, h = (float(v) for v in cara[:4])
                    r["x"] = round((x + w / 2) / ancho * 2 - 1, 2)
                    r["tamano"] = round(w / ancho, 2)
                    # La cara en proporciones de la foto (0 a 1): para seguir a la persona
                    r["caja"] = [round(x / ancho, 3), round(y / alto, 3),
                                 round(w / ancho, 3), round(h / alto, 3)]
                resultado.append(r)
            return resultado

    # --- Aprender y olvidar ----------------------------------------------------------

    def aprender(self, nombre: str, jpeg: bytes) -> dict:
        nombre = " ".join(nombre.split())
        if not nombre:
            raise ErrorCaras("Falta el nombre de la persona.")
        img = self._imagen(jpeg)
        with self._candado:
            caras = self._encontrar(img)
            if not caras:
                raise ErrorCaras("No veo ninguna cara: que la persona mire de frente al iPhone, "
                                 "cerca y con buena luz.")
            if len(caras) > 1:
                raise ErrorCaras(f"Veo {len(caras)} caras: que quede solo la persona que voy a "
                                 "aprender.")
            huella = self._huella(img, caras[0])
            otra, puntos = self._quien(huella)
            clave = next((n for n in self._personas if n.lower() == nombre.lower()), nombre)
            muestras = self._personas.setdefault(clave, [])
            muestras.append(huella)
            del muestras[:-MAX_MUESTRAS]
            self._guardar()
            r = {"aprendida": clave, "muestras": len(muestras)}
            if otra and otra != clave:
                r["aviso"] = f"Se parece mucho a {otra}: si es otra persona, revisa el nombre."
            return r

    def olvidar(self, nombre: str) -> dict:
        with self._candado:
            clave = next((n for n in self._personas if n.lower() == nombre.strip().lower()), None)
            if clave is None:
                raise ErrorCaras(f"No conozco la cara de {nombre}.")
            del self._personas[clave]
            self._guardar()
            return {"olvidada": clave}

    def conocidas(self) -> dict[str, int]:
        with self._candado:
            return {n: len(m) for n, m in self._personas.items()}
