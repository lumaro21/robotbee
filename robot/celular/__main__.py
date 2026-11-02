"""Arranca solo la parte del iPhone (sin EV3), para probar la cámara y la cara.

    python -m robot.celular            # HTTPS, para abrir en el iPhone
    python -m robot.celular --http     # sin HTTPS, solo para probar en el mismo PC
"""
from __future__ import annotations

import argparse
import time

from robot.celular.qr import guardar_qr
from robot.celular.servidor import Celular
from robot.config import cargar_config


def main(argv=None) -> None:
    p = argparse.ArgumentParser(prog="python -m robot.celular")
    p.add_argument("--http", action="store_true", help="sin HTTPS, solo en este PC")
    a = p.parse_args(argv)

    cfg = cargar_config()
    celular = Celular(cfg.celular, nombre=cfg.nombre, https=not a.http,
                      host="127.0.0.1" if a.http else "0.0.0.0")
    url = celular.iniciar()
    qr = celular.carpeta / "qr.svg"
    guardar_qr(url, qr)
    print(f"Abre en el iPhone: {url}", flush=True)
    print(f"Código QR: {qr}", flush=True)
    vistas = -1
    try:
        while True:
            time.sleep(5)
            e = celular.estado()
            if e["fotos_recibidas"] != vistas:
                vistas = e["fotos_recibidas"]
                print(f"Fotos recibidas: {vistas} (la última hace {e['ultima_foto_hace_s']} s)",
                      flush=True)
    except KeyboardInterrupt:
        pass
    finally:
        celular.detener()


if __name__ == "__main__":
    main()
