"""Código QR con la dirección de la página, para abrirla con la cámara del iPhone."""
from __future__ import annotations

import qrcode
import qrcode.image.svg


def guardar_qr(url: str, ruta) -> None:
    qrcode.make(url, image_factory=qrcode.image.svg.SvgPathFillImage, box_size=12).save(str(ruta))
