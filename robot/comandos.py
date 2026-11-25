"""Comandos sencillos que el PC atiende solo, sin preguntarle a Claude (no gastan créditos).

Música ("pon música de Soda Stereo", "siguiente", "sube el volumen"), la hora, la fecha,
explorar ("explora la casa", "deja de explorar"), el modelo de Claude ("cambia a Sonnet",
"¿qué modelo usas?") y frases como "gracias". Solo frases claras: si hay duda, el pedido sigue a Claude como siempre.
"""
from __future__ import annotations

import re
import unicodedata
from datetime import datetime

from robot import frases, modelos
from robot.cuerpo.base import ErrorRobot

DIAS = ("lunes", "martes", "miércoles", "jueves", "viernes", "sábado", "domingo")
MESES = ("enero", "febrero", "marzo", "abril", "mayo", "junio", "julio", "agosto",
         "septiembre", "octubre", "noviembre", "diciembre")
NUMEROS = {"uno": 1, "un": 1, "dos": 2, "tres": 3, "cuatro": 4, "cinco": 5, "seis": 6,
           "siete": 7, "ocho": 8, "nueve": 9, "quince": 15, "diez": 10,
           "veinticinco": 25, "setentaicinco": 75, "veinte": 20, "treinta": 30, "cuarenta": 40, "cincuenta": 50,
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
_LUGAR = (r"(?:(?:la|el|mi|tu|toda la|todo el|por la|por el|por toda la|por todo el)\s+)?"
          r"(?:casa|cuarto|habitacion|sala|apartamento|apto|lugar|piso|zona)")
_EXPLORAR = re.compile(
    r"^(?:por favor\s+)?(?:(?:ponte a|sal a|vamos a|vete a|ve a|puedes|quiero que)\s+)?"
    r"(?:explora|explorar|explores|recorre|recorrer|recorras|pasea|pasear|pasees|"
    r"anda|andar|andes|camina|caminar|camines|muevete|moverte|te muevas|da una vuelta|"
    r"dar una vuelta|des una vuelta|date una vuelta|darte una vuelta)"
    r"(?:\s+(?:tu\s+)?sol[oa])?(?:\s+(?:por\s+)?" + _LUGAR + r")?(?:\s+(?:tu\s+)?sol[oa])?"
    r"(?:\s+por favor)?$")
_DEJAR_EXPLORAR = re.compile(
    r"^(?:ya\s+)?(?:deja de|para de|termina de|no sigas|ya no|basta de|suficiente de)\s+"
    r"(?:explorar|explores|recorrer|recorras|pasear|pasees|andar|andes|caminar|camines|"
    r"moverte|te muevas|seguirme|me sigas|seguir|seguirla|seguirlo|perseguirme)(?:\s+(?:por\s+)?" + _LUGAR + r")?(?:\s+sol[oa])?(?:\s+por favor)?$")
_VOLVER = re.compile(
    r"^(?:por favor\s+)?(?:(?:puedes|quiero que)\s+)?"
    r"(?:vuelve|vuelvete|vuelvas|volver|regresa|regresate|regreses|regresar|devuelvete)"
    r"(?:\s+(?:a casa|a tu casa|al inicio|al principio|al punto de partida|a la base|"
    r"a donde empezaste|a donde saliste|de donde saliste|a donde estabas|a tu sitio|"
    r"a tu lugar|al comienzo))?(?:\s+por favor)?$")
_SEGUIRME = re.compile(
    r"^(?:por favor\s+)?(?:(?:puedes|quiero que)\s+)?(?:sigueme|sigame|me sigas|seguirme|"
    r"ven conmigo|vente conmigo|acompaname|me acompanes|ven detras de mi|ven tras de mi)"
    r"(?:\s+por favor)?$")
_SEGUIR_A = re.compile(
    r"^(?:por favor\s+)?(?:sigue a|sigas a|seguir a|acompana a|acompanes a)\s+"
    r"(?P<quien>[a-z]+(?: [a-z]+)?)(?:\s+por favor)?$")
_IR = re.compile(
    r"^(?:por favor\s+)?(?:(?:puedes|quiero que)\s+)?"
    r"(?:ve|vete|anda|andate|vayas|ir|llevame|lleveme|camina|dirigete|vamos)\s+"
    r"(?:a|al|hasta|hasta el|hasta la|para|pa)\s+(?:(?:la|el|los|las|mi|tu)\s+)?"
    r"(?P<lugar>[a-z]+)(?:\s+por favor)?$")
_OLVIDAR_MAPA = re.compile(
    r"^(?:olvida|borra|olvidate de|borra todo)\s+(?:el|tu)\s+mapa(?:\s+de\s+la\s+casa)?$")
_BUSCAR = re.compile(
    r"^(?:por favor\s+)?(?:(?:puedes|quiero que|ve a|anda a|vete a|sal a)\s+)?"
    r"(?:busca|buscar|busques|buscame|encuentra|encontrar|encuentres|encuentrame)\s+a\s+"
    r"(?P<quien>[a-z]+(?: [a-z]+)?)(?:\s+por favor)?$")
_LIMITE = re.compile(
    r"^(?:por favor\s+)?(?:sube|subele|baja|bajale|pon|cambia|aumenta|deja)\s+(?:el\s+|mi\s+|tu\s+)?"
    r"limite(?:\s+(?:de\s+gasto|diario|del\s+dia))?\s+(?:a|en)\s+(?P<n>\w+)"
    r"(?:\s+(?:dolares|dolar|usd))?$")
_GASTADO = re.compile(
    r"^(?:cuanto|que tanto)\s+(?:llevas\s+|has\s+)?(?:gastado|gastaste|has gastado|llevas)"
    r"(?:\s+hoy)?(?:\s+en\s+claude)?$|^cuanto llevo gastado(?:\s+hoy)?$")
# La velocidad dicha al final de una orden de moverse: "explora la casa al 60 por ciento",
# "ve a la cocina rápido", "sígueme despacio"
_VEL_NUMERO = re.compile(
    r"\s+(?:a|al|con|en)\s+(?:(?:una|la)\s+)?(?:velocidad\s+(?:de\s+|del\s+)?)?(?:el\s+)?"
    r"(?P<n>\w+)(?:\s*(?:por\s*ciento|porciento))?$")
_VEL_PALABRAS = [
    (re.compile(r"\s+(?:a toda velocidad|a maxima velocidad|a tope|a fondo|lo mas rapido(?: que puedas)?"
                r"|muy rapido|rapidisimo)$"), 100),
    (re.compile(r"\s+(?:rapido|rapidito|deprisa|aprisa)$"), 60),
    (re.compile(r"\s+(?:muy despacio|muy lento|despacito)$"), 15),
    (re.compile(r"\s+(?:despacio|lento|lentamente|con calma|suave)$"), 20),
]
# Cambiar la velocidad de lo que ya está haciendo: "más rápido", "velocidad al 80"
_VEL_CAMBIO = re.compile(
    r"^(?:(?:ve|anda|camina|muevete|sigue)\s+)?(?:un\s+poco\s+)?mas\s+"
    r"(?P<dir>rapido|deprisa|aprisa|despacio|lento)$")
_VEL_FIJAR = re.compile(
    r"^(?:(?:pon|cambia|sube|baja|ponte)\s+)?(?:la\s+|tu\s+|a\s+)?velocidad\s+(?:a|al|en|de)\s+"
    r"(?P<n>\w+)(?:\s*(?:por\s*ciento|porciento))?$|^(?:ve|anda)\s+a\s+toda\s+velocidad$")
ORDENES_DE_MOVERSE = ("explorar", "volver", "ir", "buscar", "seguir")
# Juegos (robot.juegos). Los de palabras (adivinanzas, trivia...) los juega Claude.
_JUGAR = re.compile(r"^(?:juguemos|jugamos|vamos a jugar|quiero jugar|juega|juegas|podemos jugar|"
                    r"(?:quieres|te gustaria) jugar)\s+(?:al\s+|a\s+)?(?:las?\s+|el\s+|los\s+)?"
                    r"(?P<juego>escondidas|escondite|esconderse|estatuas|estatua|congelados|"
                    r"congelado|simon de colores|los colores|colores|simon dice|simon|baile|triqui|tres en raya|tres en linea|"
                    r"tic tac toe|gato|ahorcado|ahorcados|piedra papel (?:o |y )?tijeras?|"
                    r"memoria|parejas|atrapa la abeja|la abeja|abeja)$")
_KARAOKE = re.compile(r"^(?:pon\s+|ponme\s+|hagamos\s+)?(?:un\s+|el\s+)?karaoke(?:\s+(?:de|con))?\s+(?P<que>.+)$"
                      r"|^(?:cantemos|quiero cantar|vamos a cantar)\s+(?P<que2>.+)$")
_BAILAR = re.compile(r"^(?:baila|bailate algo|ponte a bailar|a bailar|haz un baile|bailemos)$")
_DEJAR_JUGAR = re.compile(r"^(?:ya no juguemos|ya no quiero jugar|no juguemos mas|se acabo el juego|"
                          r"termina el juego|terminemos el juego|deja de jugar|fin del juego|"
                          r"ya no mas juego|ya no bailes|deja de bailar|para de bailar|"
                          r"no bailes mas|ya no mas baile|basta de bailar)$")
JUEGO_DE = {"escondidas": "escondidas", "escondite": "escondidas", "esconderse": "escondidas",
            "estatuas": "estatuas", "estatua": "estatuas", "congelados": "estatuas",
            "congelado": "estatuas", "simon dice": "simon", "simon": "simon", "baile": "baile",
            "triqui": "triqui", "tres en raya": "triqui", "tres en linea": "triqui",
            "tic tac toe": "triqui", "gato": "triqui", "ahorcado": "ahorcado",
            "ahorcados": "ahorcado", "memoria": "memoria", "parejas": "memoria",
            "atrapa la abeja": "abeja", "la abeja": "abeja", "abeja": "abeja",
            "simon de colores": "colores", "los colores": "colores", "colores": "colores"}


def extraer_velocidad(t: str) -> tuple[str, int | None]:
    """«explora la casa al 60» -> («explora la casa», 60). Sin velocidad: (t, None)."""
    m = _VEL_NUMERO.search(t)
    if m and _numero(m.group("n")) is not None:
        return t[:m.start()], max(5, min(100, _numero(m.group("n"))))
    for patron, velocidad in _VEL_PALABRAS:
        m = patron.search(t)
        if m:
            return t[:m.start()], velocidad
    return t, None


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
    ("hora", None), ("fecha", None), ("gracias", None), ("adios", None), ("explorar", None),
    ("dejar_explorar", None), ("buscar", "lu"), ("cambiar_modelo", "claude-sonnet-5-5"),
    ("consultar_modelo", None); o None (va a Claude)."""
    t = normalizar(texto)
    if not t:
        return None
    if _DEJAR_EXPLORAR.match(t):
        return "dejar_explorar", None
    m = _JUGAR.match(t)
    if m:
        juego = m.group("juego")
        return "jugar", "ppt" if juego.startswith("piedra") else JUEGO_DE[juego]
    if _BAILAR.match(t):
        return "jugar", "baile"
    if _DEJAR_JUGAR.match(t):
        return "dejar_jugar", None
    m = _KARAOKE.match(t)
    if m:
        return "karaoke", (m.group("que") or m.group("que2")).strip()
    m = _VEL_CAMBIO.match(t)
    if m:
        return "velocidad", ("+" if m.group("dir") in ("rapido", "deprisa", "aprisa") else "-", None)
    m = _VEL_FIJAR.match(t)
    if m:
        n = 100 if m.group("n") is None else _numero(m.group("n"))
        if n is not None:
            return "velocidad", ("=", max(5, min(100, n)))
    m = _LIMITE.match(t)
    if m and _numero(m.group("n")) is not None:
        return "limite", _numero(m.group("n"))
    if _GASTADO.match(t):
        return "gastado", None
    if _VOLVER.match(t):
        return "volver", None
    m = _IR.match(t)
    if m:
        from robot.vision.lugares import interpretar as lugar_de
        lugar = lugar_de(m.group("lugar"))
        if lugar is not None:
            return "ir", lugar
    if _OLVIDAR_MAPA.match(t):
        return "olvidar_mapa", None
    orden_modelo = modelos.interpretar(t)
    if orden_modelo is not None:
        return orden_modelo
    m = _BUSCAR.match(t)
    if m:
        return "buscar", m.group("quien")
    if _SEGUIRME.match(t):
        return "seguir", None
    m = _SEGUIR_A.match(t)
    if m:
        return "seguir", m.group("quien")
    if _EXPLORAR.match(t):
        # "anda" o "camina" solos son ambiguos; con "solo" o un lugar sí es explorar
        if not re.match(r"^(?:anda|andar|camina|caminar|muevete|moverte)$", t):
            return "explorar", None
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
    def __init__(self, musica=None, volumen=None, reloj=datetime.now, explorador=None,
                 cerebro=None, guardar_modelo=None, guardar_limite=None, juegos=None,
                 compras=None, celular=None, minutos_karaoke: float = 8.0) -> None:
        self.musica = musica
        self.compras = compras  # robot.compras.Compras: la lista de compras
        self.celular = celular  # para el karaoke: los ojos bailan con la música
        self.minutos_karaoke = minutos_karaoke
        self.juegos = juegos  # robot.juegos.Juegos
        self.explorador = explorador  # robot.explorar.Explorador
        self.cerebro = cerebro  # robot.cerebro.Cerebro: para cambiarle el modelo
        # Deja el modelo elegido en robot.toml, para que siga al reiniciar
        self._guardar_modelo = guardar_modelo or _guardar_modelo_en_config
        self._guardar_limite = guardar_limite or _guardar_limite_en_config
        # (leer, poner): funciones del volumen del PC; por defecto, las de robot.musica
        self._volumen = volumen
        self._reloj = reloj

    def atender(self, texto: str) -> str | None:
        """La respuesta para decir en voz alta, o None si este pedido es para Claude."""
        if self.compras is not None:
            respuesta = self.compras.atender(texto)
            if respuesta is not None:
                return respuesta
        if self.juegos is not None and self.juegos.simon_activo:
            respuesta = self.juegos.simon(texto)  # en Simón dice, las órdenes son del juego
            if respuesta is not None:
                return respuesta
        # "explora la casa al 60 por ciento": la velocidad se separa de la orden
        sin_velocidad, velocidad = extraer_velocidad(normalizar(texto))
        orden = interpretar(sin_velocidad) if velocidad is not None else None
        if orden is None or orden[0] not in ORDENES_DE_MOVERSE:
            orden, velocidad = interpretar(texto), None
        if orden is None:
            return None
        accion, dato = orden
        self._velocidad = velocidad
        if accion == "velocidad":
            return self._cambiar_velocidad(dato)
        if accion in ("musica", "controlar", "volumen", "karaoke") and self.musica is None:
            return None
        if accion in ("explorar", "dejar_explorar", "volver", "ir", "olvidar_mapa") \
                and self.explorador is None:
            return None
        if accion in ("cambiar_modelo", "consultar_modelo"):
            return self._modelo(accion, dato)
        if accion in ("jugar", "dejar_jugar"):
            if self.juegos is None:
                return None
            if accion == "dejar_jugar":
                return "Listo, se acabó el juego. ¡Fue divertido!" if self.juegos.detener()                     else "No estábamos jugando a nada."
            try:
                return self.juegos.jugar(dato)
            except ErrorRobot as e:
                return str(e)
        if accion in ("limite", "gastado"):
            gasto = getattr(self.cerebro, "gasto", None)
            if gasto is None:
                return None
            if accion == "gastado":
                return gasto.resumen()
            from robot.gasto import dolares
            if dato <= 0 or dato > 100:
                return "El límite tiene que estar entre 1 y 100 dólares."
            gasto.limite_usd = float(dato)
            try:
                self._guardar_limite(float(dato))
                guardado = ", y lo dejo guardado"
            except OSError:
                guardado = ", solo por hoy: no pude guardarlo en robot.toml"
            return f"Listo, mi límite del día ahora es {dolares(dato)}{guardado}."
        if accion in ("buscar", "seguir"):
            b = self.explorador
            if b is None or not hasattr(b, accion):
                return None
            if not b.es_cualquiera(dato) and b.conoce(dato) is None:
                return None  # no es una cara que conozca: quizá es otra cosa, que lo vea Claude
        try:
            if accion == "seguir":
                b.seguir(dato, self._velocidad)
                if b.seguir_a:
                    return (f"¡Voy a seguir a {b.seguir_a}! Que me mire un momento para "
                            "reconocer su ropa.")
                return ("¡Te sigo! Mírame un momento para reconocer tu ropa, y dime «para» "
                        "cuando quieras que me detenga.")
            if accion == "buscar":
                b.buscar(dato, self._velocidad)
                quien = "a alguien" if b.objetivo is None else f"a {b.objetivo}"
                return f"¡Voy a buscar {quien}! Dime «para» si quieres que me detenga."
            if accion == "explorar":
                if self.explorador.activo:
                    return "Ya estoy explorando. Dime «para» cuando quieras que me detenga."
                self.explorador.iniciar(self._velocidad)
                return ("¡Me voy a explorar" + self._a_velocidad() +
                        "! Dime «para» cuando quieras que me detenga.")
            if accion == "ir":
                try:
                    self.explorador.ir_a(dato, self._velocidad)
                except ErrorRobot as e:
                    return str(e)
                from robot.vision.lugares import a_lugar
                return (f"¡Voy {a_lugar(dato)}{self._a_velocidad()}! Dime «para» si "
                        "quieres que me detenga.")
            if accion == "olvidar_mapa":
                mapa = getattr(self.explorador.cuerpo, "mapa_casa", None)
                if mapa is None:
                    return "No tengo mapa de la casa."
                mapa.borrar()
                return "Listo, olvidé el mapa de la casa. Lo vuelvo a aprender al moverme."
            if accion == "volver":
                from robot.explorar import LLEGADA_CM
                if self.explorador.distancia_al_inicio() <= LLEGADA_CM:
                    return "Ya estoy en el punto de partida."
                self.explorador.volver(self._velocidad)
                return ("¡Vuelvo al punto de partida" + self._a_velocidad() +
                        "! Dime «para» si quieres que me detenga.")
            if accion == "dejar_explorar":
                modo = getattr(self.explorador, "modo", "explorar")
                if not self.explorador.detener():
                    return "No estaba explorando."
                return {"seguir": "Listo, dejo de seguirte.", "ir": "Listo, me quedo aquí.",
                        "volver": "Listo, me quedo aquí."}.get(modo, "Listo, dejo de explorar.")
            if accion == "hora":
                return hora_hablada(self._reloj())
            if accion == "fecha":
                return fecha_hablada(self._reloj())
            if accion in FRASES_LOCALES:
                return frases._elegir(accion, FRASES_LOCALES[accion])
            if accion == "karaoke":
                r = self.musica.poner(f"{dato} karaoke con letra")
                if self.celular is not None and hasattr(self.celular, "poner_karaoke"):
                    self.celular.poner_karaoke(self.minutos_karaoke)
                return (f"¡A cantar! Pongo {dato} en karaoke. Mira la letra en la pantalla del PC, "
                        "y dime «para» cuando quieras terminar.")
            if accion == "musica":
                r = self.musica.poner(dato)
                return f"Pongo {r.get('sonando', dato)}" + (f", de {r['canal']}." if r.get("canal") else ".")
            if accion == "controlar":
                if self.musica.actual is None:
                    return "No hay música sonando."
                self.musica.controlar(dato)
                if dato == "pausar" and self.celular is not None and hasattr(self.celular, "poner_karaoke"):
                    self.celular.poner_karaoke(0)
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
        except Exception as e:  # la música, el volumen o el cuerpo fallaron: se dice qué pasó
            return f"No pude hacerlo: {e}"
        return None


    _velocidad: int | None = None

    def _a_velocidad(self) -> str:
        return f" al {self._velocidad} por ciento" if self._velocidad is not None else ""

    def _cambiar_velocidad(self, dato) -> str | None:
        """Cambia la velocidad de lo que está haciendo ahora ("más rápido", "velocidad al 80")."""
        e = self.explorador
        if e is None or not hasattr(e, "velocidad"):
            return None
        if not e.activo:
            return ("Ahora estoy quieto. Dímelo junto con la orden, por ejemplo: explora la casa "
                    "al 60 por ciento.")
        signo, n = dato
        nueva = n if signo == "=" else e.velocidad + (20 if signo == "+" else -15)
        e.velocidad = int(max(5, min(100, nueva)))
        return f"Listo, voy al {e.velocidad} por ciento."

    def _modelo(self, accion: str, modelo: str | None) -> str | None:
        if self.cerebro is None:
            return None
        if not hasattr(self.cerebro, "cambiar_modelo"):
            return "Ahora no estoy usando a Claude: falta la clave de Anthropic."
        actual = modelos.MODELOS.get(self.cerebro.modelo)
        nombre_actual = actual.nombre if actual else self.cerebro.modelo
        if accion == "consultar_modelo":
            return f"Pienso con {nombre_actual}."
        elegido = modelos.MODELOS[modelo]
        if self.cerebro.modelo == modelo:
            return f"Ya estoy pensando con {elegido.nombre}."
        self.cerebro.cambiar_modelo(modelo)
        try:
            self._guardar_modelo(modelo)
            guardado = ", y lo dejo así por defecto"
        except OSError:
            guardado = (", pero no pude guardarlo en robot.toml: al reiniciar volveré a "
                        f"{nombre_actual}")
        return f"Listo, ahora pienso con {elegido.nombre}{guardado}. Es {elegido.nota}."


def _guardar_limite_en_config(usd: float) -> None:
    from robot.config import guardar_valor
    guardar_valor("gasto", "limite_diario_usd", float(usd))


def _guardar_modelo_en_config(modelo: str) -> None:
    from robot.config import guardar_valor
    guardar_valor("voz", "modelo_claude", modelo)


def _volumen_del_pc():
    from robot.musica import leer_volumen, poner_volumen
    return leer_volumen, poner_volumen
