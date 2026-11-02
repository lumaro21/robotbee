"""Comandos sencillos que el PC atiende solo, sin preguntarle a Claude (no gastan créditos).

Música ("pon música de Soda Stereo", "siguiente", "sube el volumen"), la hora, la fecha y
frases como "gracias". Solo frases claras: si hay duda, el pedido sigue a Claude como siempre.
"""
from __future__ import annotations

import re
import unicodedata
from datetime import datetime

from robot import frases

DIAS = ("lunes", "martes", "miércoles", "jueves", "viernes", "sábado", "domingo")
MESES = ("enero", "febrero", "marzo", "abril", "mayo", "junio", "julio", "agosto",
         "septiembre", "octubre", "noviembre", "diciembre")
NUMEROS = {"diez": 10, "veinte": 20, "treinta": 30, "cuarenta": 40, "cincuenta": 50,
           "sesenta": 60, "setenta": 70, "ochenta": 80, "noventa": 90, "cien": 100,
           "maximo": 100, "minimo": 10}
# Si el pedido de música trae estas palabras, no es música: va a Claude
NO_ES_MUSICA = ("alarma", "recordatorio", "temporizador", "correo", "whatsapp", "mensaje",
                "agenda", "evento", "pendiente", "foto", "volumen")

_MUSICA = re.compile(
    r"^(?:por favor\s+)?(?:pon(?:me|nos)?|reproduce|reproduceme|toca|quiero (?:oir|escuchar)|"
    r"ponme a sonar)\s+(?:(?:un poco de|algo de|la|una|unas)\s+)?"
    r"(?P<tipo>musica|cancion|canciones|tema|temas)?\s*(?:de\s+)?(?P<que>.+)$")
_CONTROLES = {
    "pausar": re.compile(r"^(?:pausa|pausar|pon pausa a|deten|para|detén|quita|apaga)\s+(?:la\s+)?(?:musica|cancion)$"
                         r"|^(?:pausa|pausala)$"),
    "seguir": re.compile(r"^(?:sigue|continua|reanuda|dale play a|quita la pausa a)\s+(?:con\s+)?(?:la\s+)?(?:musica|cancion)$"),
    "siguiente": re.compile(r"^(?:(?:pon\s+)?(?:la\s+)?siguiente(?:\s+cancion)?|otra cancion|pon otra(?:\s+cancion)?|"
                            r"cambia(?:\s+(?:de|la))?\s+cancion|salta(?:\s+(?:esta|la))?\s+cancion)$"),
    "anterior": re.compile(r"^(?:(?:pon\s+)?(?:la\s+)?(?:cancion\s+)?anterior|la de antes)$"),
}
_VOLUMEN = re.compile(r"^(?P<dir>sube|subele|baja|bajale)\s+(?:el\s+|un poco el\s+|un poco\s+)?(?:volumen|musica)"
                      r"(?:\s+(?:a|al)\s+(?P<n>\w+)(?:\s+por\s*ciento)?)?$"
                      r"|^(?:pon\s+)?(?:el\s+)?volumen\s+(?:a|al|en)\s+(?P<n2>\w+)(?:\s+por\s*ciento)?$")
_HORA = re.compile(r"^(?:que hora es|me dices la hora|dime la hora|que horas son|la hora)$")
_FECHA = re.compile(r"^(?:que dia es hoy|que fecha es hoy|que dia es|a cuanto estamos|que fecha es)$")
_GRACIAS = re.compile(r"^(?:muchas\s+|mil\s+)?gracias(?:\s+por\s+todo)?$")
_ADIOS = re.compile(r"^(?:adios|chao|hasta luego|nos vemos|hasta manana|buenas noches)$")

FRASES_LOCALES = {
    "gracias": ["¡Con gusto!", "¡De nada! Para eso estoy.", "¡Con mucho gusto!", "¡A la orden!"],
    "adios": ["¡Hasta luego!", "¡Chao! Aquí estaré.", "¡Nos vemos!"],
}


def normalizar(texto: str) -> str:
    """Sin tildes, sin signos y en minúsculas: «¿Qué hora es?» -> «que hora es»."""
    sin_tildes = unicodedata.normalize("NFKD", texto).encode("ascii", "ignore").decode()
    return " ".join(re.sub(r"[^a-z0-9 ]+", " ", sin_tildes.lower()).split())


def _numero(palabra: str | None) -> int | None:
    if not palabra:
        return None
    if palabra.isdigit():
        return int(palabra)
    return NUMEROS.get(palabra)


def interpretar(texto: str) -> tuple[str, object] | None:
    """("musica", "soda stereo"), ("controlar", "siguiente"), ("volumen", ("+", None)),
    ("hora", None), ("fecha", None), ("gracias", None), ("adios", None); o None (va a Claude)."""
    t = normalizar(texto)
    if not t:
        return None
    for accion, patron in _CONTROLES.items():
        if patron.match(t):
            return "controlar", accion
    m = _VOLUMEN.match(t)
    if m:
        n = _numero(m.group("n") or m.group("n2"))
        if m.group("dir"):
            signo = "+" if m.group("dir").startswith("sub") else "-"
            return "volumen", (signo, n)
        return ("volumen", ("=", n)) if n is not None else None
    if _HORA.match(t):
        return "hora", None
    if _FECHA.match(t):
        return "fecha", None
    if _GRACIAS.match(t):
        return "gracias", None
    if _ADIOS.match(t):
        return "adios", None
    m = _MUSICA.match(t)
    if m:
        que = m.group("que").strip()
        verbo_claro = not t.startswith("pon")  # "reproduce X", "quiero escuchar X"
        if (m.group("tipo") or verbo_claro) and que and not any(p in t for p in NO_ES_MUSICA):
            return "musica", que
    return None


def hora_hablada(ahora: datetime) -> str:
    h, m = ahora.hour, ahora.minute
    parte = "de la mañana" if 5 <= h < 12 else "de la tarde" if 12 <= h < 19 else "de la noche"
    h12 = h % 12 or 12
    inicio = "Es la una" if h12 == 1 else f"Son las {h12}"
    if m == 0:
        return f"{inicio} en punto {parte}."
    minutos = {15: "y cuarto", 30: "y media"}.get(m, f"y {m}")
    return f"{inicio} {minutos} {parte}."


def fecha_hablada(ahora: datetime) -> str:
    return f"Hoy es {DIAS[ahora.weekday()]} {ahora.day} de {MESES[ahora.month - 1]} de {ahora.year}."


class ComandosLocales:
    def __init__(self, musica=None, volumen=None, reloj=datetime.now) -> None:
        self.musica = musica
        # (leer, poner): funciones del volumen del PC; por defecto, las de robot.musica
        self._volumen = volumen
        self._reloj = reloj

    def atender(self, texto: str) -> str | None:
        """La respuesta para decir en voz alta, o None si este pedido es para Claude."""
        orden = interpretar(texto)
        if orden is None:
            return None
        accion, dato = orden
        if accion in ("musica", "controlar", "volumen") and self.musica is None:
            return None
        try:
            if accion == "hora":
                return hora_hablada(self._reloj())
            if accion == "fecha":
                return fecha_hablada(self._reloj())
            if accion in FRASES_LOCALES:
                return frases._elegir(accion, FRASES_LOCALES[accion])
            if accion == "musica":
                r = self.musica.poner(dato)
                return f"Pongo {r.get('sonando', dato)}" + (f", de {r['canal']}." if r.get("canal") else ".")
            if accion == "controlar":
                if self.musica.actual is None:
                    return "No hay música sonando."
                self.musica.controlar(dato)
                return {"pausar": "Listo, en pausa.", "seguir": "¡Sigue la música!",
                        "siguiente": "¡La siguiente!", "anterior": "Vuelvo a la anterior."}[dato]
            if accion == "volumen":
                leer, poner = self._volumen or _volumen_del_pc()
                signo, n = dato
                if signo == "=":
                    nuevo = n
                else:
                    nuevo = leer() + (n or 15) * (1 if signo == "+" else -1)
                nuevo = poner(max(0, min(100, nuevo)))
                return f"Volumen al {nuevo} por ciento."
        except Exception as e:  # la música o el volumen fallaron: se dice qué pasó
            return f"No pude hacerlo: {e}"
        return None


def _volumen_del_pc():
    from robot.musica import leer_volumen, poner_volumen
    return leer_volumen, poner_volumen
