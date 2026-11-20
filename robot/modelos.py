"""Los modelos de Claude que puede usar el cerebro, y cómo se llaman cuando se dicen en voz alta.

"Hey RobotBee, cambia a Sonnet", "usa Haiku", "ponte en modo Opus": el PC entiende la orden
solo (sin gastar créditos), cambia el modelo y lo deja guardado en robot.toml por defecto.
"""
from __future__ import annotations

import re
from dataclasses import dataclass


@dataclass(frozen=True)
class Modelo:
    id: str
    nombre: str  # como se dice en voz alta
    nota: str  # lo que conviene saber al elegirlo
    fallbacks: bool  # si la API acepta reintentar con otro modelo cuando este se niega
    busqueda: str  # la versión de la herramienta de búsqueda en internet que acepta


MODELOS = {m.id: m for m in (
    Modelo("claude-opus-5-5", "Claude Opus 5.5", "el equilibrado, el de siempre",
           True, "web_search_20260209"),
    Modelo("claude-sonnet-5-5", "Claude Sonnet 5.5", "más rápido y cuesta la mitad",
           True, "web_search_20260209"),
    Modelo("claude-haiku-5-5", "Claude Haiku 5.5", "el más rápido y barato, aunque menos listo",
           False, "web_search_20250305"),
    Modelo("claude-fable-5-2", "Claude Fable 5.2", "el más inteligente, pero cuesta el doble",
           True, "web_search_20260209"),
)}
POR_DEFECTO = "claude-opus-5-5"

# Lo que puede llegar de Whisper al decir cada nombre (ya sin tildes y en minúsculas)
ALIAS = {
    "claude-opus-5-5": {"opus", "opu", "opos", "opuz", "hopus", "obus"},
    "claude-sonnet-5-5": {"sonnet", "sonet", "soneto", "sonnett", "sone", "sonete", "sonit"},
    "claude-haiku-5-5": {"haiku", "jaiku", "aiku", "haicu", "jaicu", "jaiko", "haiko", "jaikus"},
    "claude-fable-5-2": {"fable", "feibol", "feible", "feibel", "fabel", "feibl", "faible"},
}
DESCRIPCIONES = {
    "claude-haiku-5-5": ("mas barato", "mas rapido", "economico", "barato", "rapido"),
    "claude-fable-5-2": ("mas inteligente", "mas listo", "mas potente", "mejor", "mas capaz"),
    "claude-opus-5-5": ("normal", "de siempre", "por defecto", "de antes"),
}
# Palabras que pueden acompañar al nombre sin cambiar de qué modelo se habla
RELLENO = {"claude", "modelo", "cinco", "punto", "dos", "5", "2", "55", "5 5", "5 2", "version",
           "por", "favor", "porfa", "ya", "ahora", "nuevo", "el", "la", "de"}

_CAMBIAR = re.compile(
    r"^(?:por favor\s+)?(?:(?:quiero que|puedes|podrias)\s+)?"
    r"(?:usa|uses|usar|utiliza|utilices|cambia|cambiate|cambies|cambiar|pasa|pasate|pases|"
    r"ponte|pon|piensa|pienses)\s+"
    r"(?:(?:el|tu|de)\s+)?(?:(?:modelo|cerebro)\s+)?(?:(?:a|al|en modo|con|por)\s+)?"
    r"(?:(?:el|la)\s+)?(?:(?:modelo|version)\s+)?(?P<que>.+)$")
_CONSULTAR = re.compile(
    r"^(?:(?:que|cual)\s+(?:es\s+)?(?:tu\s+)?(?:modelo|cerebro)\s*(?:usas|estas usando|tienes|eres)?"
    r"|con que (?:modelo|cerebro) (?:piensas|estas pensando|funcionas)"
    r"|que modelo de claude (?:usas|eres|tienes))$")


# Si la pregunta habla de esto, necesita al modelo principal (herramientas, cámara, escribir...)
PIDE_MAS = (
    "correo", "mail", "whatsapp", "mensaje", "agenda", "evento", "reunion", "calendario",
    "pendiente", "tarea", "recordatorio", "recuerdame", "alarma", "despiertame", "busca",
    "internet", "noticia", "clima", "tiempo hace", "va a llover", "precio", "cuanto cuesta",
    "mira", "ves", "foto", "camara", "explica", "por que", "como funciona", "ayudame", "escribe",
    "redacta", "resume", "resumen", "traduce", "calcula", "receta", "cuento", "historia",
    "poema", "compara", "analiza", "recuerda", "olvida", "aprende", "cara", "vigila", "musica",
    "cancion", "mueve", "avanza", "gira", "explora", "sigueme", "lleva", "envia", "manda",
    "codigo", "programa", "problema", "plan", "consejo", "contacto", "quien esta", "llama")
MAX_PALABRAS_SENCILLA = 14


def es_sencilla(texto: str) -> bool:
    """Una charla o un dato rápido: corta y sin nada que pida herramientas o pensar mucho."""
    from robot.comandos import normalizar
    t = f" {normalizar(texto)} "
    return (len(t.split()) <= MAX_PALABRAS_SENCILLA
            and not any(f" {p}" in t for p in PIDE_MAS))


def resolver(texto: str) -> str | None:
    """«sonnet», «el más barato», «claude haiku cinco punto cinco» -> id del modelo (o None)."""
    t = " ".join(texto.split())
    for modelo, frases in DESCRIPCIONES.items():
        if t in frases or t in {f"el {f}" for f in frases}:
            return modelo
    palabras = t.split()
    for i, palabra in enumerate(palabras):
        for modelo, alias in ALIAS.items():
            if palabra in alias:
                resto = palabras[:i] + palabras[i + 1:]
                return modelo if all(p in RELLENO for p in resto) else None
    return None


def interpretar(t: str) -> tuple[str, str | None] | None:
    """Texto ya normalizado -> ("cambiar_modelo", id) | ("consultar_modelo", None) | None."""
    if _CONSULTAR.match(t):
        return "consultar_modelo", None
    m = _CAMBIAR.match(t)
    if m:
        modelo = resolver(m.group("que"))
        if modelo is not None:
            return "cambiar_modelo", modelo
    return None
