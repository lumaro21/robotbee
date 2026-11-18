#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Pantalla del EV3: los ojos de RobotBee, la batería y lo que está haciendo.

La lanza el servidor del cuerpo con brickrun, para que el menú del EV3 le ceda la pantalla.
Lee qué mostrar de /dev/shm/robotbee_pantalla.json (lo escribe el servidor) y se cierra
cuando ahí dice "encendida": false. Con el botón de atrás del EV3 también se cierra y
vuelve el menú.

Los archivos van en /dev/shm (memoria), no en la tarjeta SD, que se gasta con tanta escritura.
Compatible con Python 3.5 (el de ev3dev-stretch): sin f-strings.
"""
import json
import os
import random
import time

ESTADO = "/dev/shm/robotbee_pantalla.json"
VIVO = "/dev/shm/robotbee_pantalla.vivo"
BATERIA = "/sys/class/power_supply/lego-ev3-battery/voltage_now"
ANCHO, ALTO = 178, 128
CON_PARPADEO = ("neutral", "escuchando", "sorprendido", "pensando", "confundido", "enojado")
NEGRO, BLANCO = "black", "white"


def leer_estado(ruta=ESTADO):
    try:
        with open(ruta, encoding="utf-8") as f:  # el EV3 sin idioma leería en ASCII
            datos = json.load(f)
        return datos if isinstance(datos, dict) else {}
    except (IOError, OSError, ValueError):
        return {}


def bateria_pct(ruta=BATERIA):
    try:
        with open(ruta) as f:
            voltios = int(f.read().strip()) / 1e6
    except (IOError, OSError, ValueError):
        return None
    return int(max(0, min(100, (voltios - 6.3) / 2.0 * 100)))  # 6,3 V vacía, 8,3 V llena


def texto_visible(estado, ahora):
    texto = estado.get("texto") or ""
    hasta = estado.get("texto_hasta") or 0
    return texto if (not hasta or ahora < hasta) else ""


# ----------------------------------------------------------------------------- dibujo

def _ojo(d, cx, cy, emocion, lado, cerrado):
    """Un ojo centrado en (cx, cy). lado: -1 el izquierdo, +1 el derecho."""
    if cerrado or emocion == "dormido":
        d.rectangle((cx - 15, cy + 6, cx + 15, cy + 10), fill=NEGRO)
        return
    if emocion == "amor":
        r = 8
        d.ellipse((cx - 2 * r, cy - 12, cx, cy - 12 + 2 * r), fill=NEGRO)
        d.ellipse((cx, cy - 12, cx + 2 * r, cy - 12 + 2 * r), fill=NEGRO)
        d.polygon([(cx - 2 * r + 1, cy - 2), (cx + 2 * r - 1, cy - 2), (cx, cy + 18)], fill=NEGRO)
        return
    if emocion == "sorprendido":
        d.ellipse((cx - 19, cy - 19, cx + 19, cy + 19), fill=NEGRO)
        d.ellipse((cx - 9, cy - 12, cx - 1, cy - 4), fill=BLANCO)
        return
    alto = 22 if (emocion == "confundido" and lado < 0) else 44
    x0, y0, x1, y1 = cx - 15, cy - alto // 2, cx + 15, cy + alto // 2
    d.ellipse((x0, y0, x1, y1), fill=NEGRO)
    if emocion == "feliz":  # media luna: ojos sonrientes
        d.ellipse((x0 - 3, cy + 1, x1 + 3, y1 + 26), fill=BLANCO)
        return
    if emocion == "triste":  # el lado de afuera cae
        if lado < 0:
            d.polygon([(x0 - 2, y0 - 2), (x1 + 2, y0 - 2), (x1 + 2, y0 + 3), (x0 - 2, y0 + 22)], fill=BLANCO)
        else:
            d.polygon([(x0 - 2, y0 - 2), (x1 + 2, y0 - 2), (x1 + 2, y0 + 22), (x0 - 2, y0 + 3)], fill=BLANCO)
        return
    if emocion == "enojado":  # el lado de adentro cae
        if lado < 0:
            d.polygon([(x0 - 2, y0 - 2), (x1 + 2, y0 - 2), (x1 + 2, y0 + 22), (x0 - 2, y0 + 3)], fill=BLANCO)
        else:
            d.polygon([(x0 - 2, y0 - 2), (x1 + 2, y0 - 2), (x1 + 2, y0 + 3), (x0 - 2, y0 + 22)], fill=BLANCO)
        return
    if emocion == "pensando":  # párpado a medio cerrar
        d.rectangle((x0 - 2, y0 - 2, x1 + 2, y0 + 15), fill=BLANCO)
    d.ellipse((cx - 9, cy - 15, cx - 3, cy - 9), fill=BLANCO)  # brillo


def _flecha(d, icono, x, y):
    """Flecha de 14x14 con la esquina superior izquierda en (x, y)."""
    puntos = {
        "adelante": [(7, 0), (14, 7), (10, 7), (10, 14), (4, 14), (4, 7), (0, 7)],
        "atras": [(7, 14), (14, 7), (10, 7), (10, 0), (4, 0), (4, 7), (0, 7)],
        "derecha": [(14, 7), (7, 0), (7, 4), (0, 4), (0, 10), (7, 10), (7, 14)],
        "izquierda": [(0, 7), (7, 0), (7, 4), (14, 4), (14, 10), (7, 10), (7, 14)],
    }.get(icono)
    if puntos:
        d.polygon([(x + px, y + py) for px, py in puntos], fill=NEGRO)
        return True
    return False


def _ancho(d, texto, fuente):
    if hasattr(d, "textbbox"):  # Pillow nuevo (el del PC)
        caja = d.textbbox((0, 0), texto, font=fuente)
        return caja[2] - caja[0]
    return d.textsize(texto, font=fuente)[0]  # Pillow 4 (el del EV3)


def _ajustar(d, texto, fuentes, ancho_max):
    """La fuente más grande en la que cabe; si no cabe ni en la pequeña, lo recorta."""
    for fuente in fuentes:
        if _ancho(d, texto, fuente) <= ancho_max:
            return texto, fuente
    fuente = fuentes[-1]
    while texto and _ancho(d, texto + "...", fuente) > ancho_max:
        texto = texto[:-1]
    return texto.rstrip() + "...", fuente


def dibujar(d, estado, bateria, fuentes, cerrado=False, ahora=None):
    """Dibuja todo en `d` (un ImageDraw de 178x128). fuentes: {"grande", "normal", "chica"}."""
    ahora = time.time() if ahora is None else ahora
    emocion = estado.get("emocion") or "neutral"
    d.rectangle((0, 0, ANCHO - 1, ALTO - 1), fill=BLANCO)

    # Barra de arriba: nombre y batería
    d.text((3, 1), "RobotBee", font=fuentes["chica"], fill=NEGRO)
    if bateria is not None:
        d.rectangle((152, 3, 172, 11), outline=NEGRO)
        d.rectangle((173, 5, 174, 9), fill=NEGRO)
        lleno = int(18 * bateria / 100.0)
        if lleno > 0:
            d.rectangle((154, 5, 154 + lleno - 1, 9), fill=NEGRO)
        pct = "{}%".format(bateria)
        d.text((148 - _ancho(d, pct, fuentes["chica"]), 1), pct, font=fuentes["chica"], fill=NEGRO)

    # Ojos
    dx, dy = (8, -6) if emocion == "pensando" else (0, 0)
    for cx, lado in ((59, -1), (119, 1)):
        _ojo(d, cx + dx, 56 + dy, emocion, lado, cerrado)
    if emocion == "dormido":
        d.text((140, 22), "z", font=fuentes["normal"], fill=NEGRO)
        d.text((150, 14), "z", font=fuentes["grande"], fill=NEGRO)
    elif emocion == "confundido":
        d.text((150, 18), "?", font=fuentes["grande"], fill=NEGRO)
    elif emocion == "sorprendido":
        d.text((154, 18), "!", font=fuentes["grande"], fill=NEGRO)
    elif emocion == "escuchando":  # ondas a los lados
        for r in (0, 6):
            d.arc((8 - r, 38 - r, 30 + r, 76 + r), 110, 250, fill=NEGRO)
            d.arc((148 - r, 38 - r, 170 + r, 76 + r), 290, 70, fill=NEGRO)

    # Lo que está haciendo
    texto = texto_visible(estado, ahora)
    if texto:
        d.line((0, 101, ANCHO - 1, 101), fill=NEGRO)
        x = 22 if _flecha(d, estado.get("icono"), 4, 108) else 4
        texto, fuente = _ajustar(d, texto, [fuentes["normal"], fuentes["chica"]], ANCHO - x - 3)
        d.text((x, 106), texto, font=fuente, fill=NEGRO)


def cargar_fuentes():
    try:
        from ev3dev2 import fonts
        return {"grande": fonts.load("helvB18"), "normal": fonts.load("helvB12"),
                "chica": fonts.load("helvB10")}
    except Exception:
        from PIL import ImageFont
        f = ImageFont.load_default()
        return {"grande": f, "normal": f, "chica": f}


# ----------------------------------------------------------------------------- bucle

def main():
    from ev3dev2.display import Display  # tarda unos segundos en el EV3
    pantalla = Display()
    fuentes = cargar_fuentes()
    ultimo, bateria, revisar_bateria = None, None, 0
    proximo_parpadeo = time.time() + random.uniform(3, 6)
    latido = 0
    while True:
        estado = leer_estado()
        if estado.get("encendida") is False:
            break
        ahora = time.time()
        if ahora - latido >= 1:  # "sigo viva", para el servidor
            with open(VIVO, "w"):
                pass
            latido = ahora
        if ahora >= revisar_bateria:
            bateria, revisar_bateria = bateria_pct(), ahora + 20
        clave = (estado.get("emocion"), texto_visible(estado, ahora), estado.get("icono"), bateria)
        if clave != ultimo:
            dibujar(pantalla.draw, estado, bateria, fuentes, ahora=ahora)
            pantalla.update()
            ultimo = clave
        elif ahora >= proximo_parpadeo:
            if (estado.get("emocion") or "neutral") in CON_PARPADEO:
                dibujar(pantalla.draw, estado, bateria, fuentes, cerrado=True, ahora=ahora)
                pantalla.update()
                time.sleep(0.15)
                dibujar(pantalla.draw, estado, bateria, fuentes, ahora=ahora)
                pantalla.update()
            proximo_parpadeo = ahora + random.uniform(3, 6)
        time.sleep(0.1)
    try:
        os.remove(VIVO)
    except OSError:
        pass


if __name__ == "__main__":
    main()
