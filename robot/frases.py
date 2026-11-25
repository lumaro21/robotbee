"""Frases amables para los momentos de siempre: saludar, contestar cuando lo llaman, la pausa,
la foto con conteo... Las dice el robot solo, sin pasar por Claude (no gastan créditos).

Para que no suene repetido, cada vez elige una al azar y nunca repite la última de cada tipo.
Están escritas sin género ("ya estoy aquí", no "listo/lista"), sirvan con la voz que sirvan.
Agregar o cambiar frases: basta con editar las listas de abajo.
"""
from __future__ import annotations

import random
import threading
from datetime import datetime

FRASES = {
    # Lo llamaron por su nombre, sin pedir nada más
    "ocupado": ["Un momento, estoy terminando algo.", "¡Ya voy! Estoy en otra cosa, dame un segundo.",
                "Sigo en lo anterior, ya te atiendo."],
    "llamado": ["¿Sí? Dime.", "¡Aquí estoy! ¿Qué necesitas?", "Te escucho.", "¿En qué te ayudo?",
                "¡Dime!", "¿Sí? Cuéntame."],
    # Pausa (cámara y micrófono apagados) y fin de la pausa
    "pausa": ["Me tomo un descanso. Toca Reanudar cuando me necesites.",
              "Cierro los ojos un ratito. Aquí estaré.", "Modo descanso. ¡Hasta pronto!"],
    "reanudar": ["¡Ya volví! Te veo y te escucho.", "¡De vuelta! ¿Qué hacemos?",
                 "¡Hola otra vez! Ya tengo los ojos abiertos."],
    # El iPhone se conectó después de un buen rato
    "conectado": ["¡Hola! Ya estoy aquí.", "¡Buenas! Ojos y oídos listos.",
                  "¡Hola! Qué bueno verte. Aquí estoy para lo que necesites."],
    # Foto con conteo
    "foto_aviso": ["¡Mira a la cámara!", "¡Sonríe!", "¡A posar!", "¡Foto! Mira hacia acá."],
    "foto_conteo": ["Tres... dos... uno..."],
    "foto_disparo": ["¡Whiskey!"],
    "cara_aviso": ["Mírame de frente, sin moverte.", "Mírame fijo, voy a aprender tu cara.",
                   "No te muevas un momento y mírame."],
}

# Saludos a caras conocidas, según la hora. {nombre} = "Lu" o "Lu y Ana".
SALUDOS = {
    "manana": ["¡Buenos días, {nombre}!", "¡Buenos días, {nombre}! ¿Dormiste bien?",
               "¡{nombre}! Buenos días, qué gusto verte."],
    "tarde": ["¡Buenas tardes, {nombre}!", "¡Hola, {nombre}! ¿Cómo va tu día?",
              "¡{nombre}! Qué gusto verte."],
    "noche": ["¡Buenas noches, {nombre}!", "¡Hola, {nombre}! ¿Qué tal tu día?",
              "¡{nombre}! Qué bueno verte por aquí."],
    "siempre": ["¡Hola, {nombre}!", "¡Hola de nuevo, {nombre}!", "¡{nombre}! Te estaba esperando."],
}

_ultima: dict[str, str] = {}
_candado = threading.Lock()


def _elegir(clave: str, opciones: list[str], azar=random) -> str:
    with _candado:
        posibles = [f for f in opciones if f != _ultima.get(clave)] or opciones
        frase = azar.choice(posibles)
        _ultima[clave] = frase
        return frase


def elegir(tipo: str, azar=random) -> str:
    """Una frase del tipo pedido ("llamado", "pausa"...), distinta de la última vez."""
    return _elegir(tipo, FRASES[tipo], azar)


def momento_del_dia(hora: int) -> str:
    if 5 <= hora < 12:
        return "manana"
    if 12 <= hora < 19:
        return "tarde"
    return "noche"


def saludo(nombres: list[str], ahora: datetime | None = None, azar=random) -> str:
    """"¡Buenos días, Lu!" o "¡Hola, Lu y Ana!", según la hora."""
    nombre = " y ".join(nombres) if len(nombres) <= 2 else ", ".join(nombres[:-1]) + " y " + nombres[-1]
    momento = momento_del_dia((ahora or datetime.now()).hour)
    return _elegir("saludo", SALUDOS[momento] + SALUDOS["siempre"], azar).format(nombre=nombre)
