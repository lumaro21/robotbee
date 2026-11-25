"""Carga la configuración desde robot.toml (en la raíz del proyecto)."""
from __future__ import annotations

import re
import tomllib
from dataclasses import dataclass, field, fields
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
ARCHIVO = RAIZ / "robot.toml"
EJEMPLO = RAIZ / "robot.ejemplo.toml"  # el del repo; robot.toml (tus datos) no se sube


@dataclass
class ConfigEV3:
    conexion: str = "usb"  # "red" (WiFi, ev3dev), "usb" o "bluetooth" (firmware de LEGO)
    ip: str = ""
    puerto_red: int = 8444
    usuario_ssh: str = "robot"
    puerto_bluetooth: str = ""
    motor_izquierdo: str = "B"
    motor_derecho: str = "C"
    invertir_motores: bool = False
    diametro_rueda_cm: float = 5.6
    distancia_entre_ruedas_cm: float = 12.0
    hablar: bool = True  # el EV3 dice por su bocina lo que hace ("Avanzo 20 centímetros")
    pantalla: bool = True  # ojos y lo que está haciendo en la pantalla del EV3
    # Sensores opcionales (el puerto, "1" a "4"; vacío = no hay):
    sensor_frente: str = ""  # cuál sensor de distancia mira al frente, si hay más de uno
    sensor_izquierda: str = ""  # un sensor de distancia mirando a la izquierda
    sensor_derecha: str = ""  # y otro mirando a la derecha
    sensor_piso: str = ""  # un sensor de color mirando al piso, al frente: frena ante bordes
    piso_minimo_pct: int = 3  # luz reflejada por debajo de esto = no hay piso (un borde)


@dataclass
class ConfigCelular:
    activado: bool = True
    puerto: int = 8443
    camara: str = "frontal"  # "frontal" (la de la pantalla) o "trasera"
    fps: float = 2.0
    ancho_max: int = 800
    # Voz del iPhone: parte de su nombre ("Paulina", "Mónica"). Vacío = la elige la página
    # (una de mujer, mejor si es "mejorada"). En el iPhone también se cambia en los ajustes.
    voz_iphone: str = ""
    # Voz natural generada en el PC (Piper): "daniela" o "claude". Vacío = la voz del iPhone.
    # En el iPhone se puede cambiar en cualquier momento desde el engranaje.
    voz_pc: str = "daniela"
    # Interrumpirlo: si le hablas mientras habla, se calla y te escucha. Ojo: con el
    # micrófono encendido el iPhone puede sonar un poco más bajito.
    interrumpir: bool = True


@dataclass
class ConfigVoz:
    # Whisper corre en el PC: "base" es rápido, "small" entiende mejor el español.
    modelo_whisper: str = "small"
    # Dónde corre Whisper: "auto" = la tarjeta gráfica NVIDIA si se puede (mucho más rápido),
    # si no, el procesador. "cpu" para forzar el procesador.
    dispositivo_whisper: str = "auto"
    modelo_claude: str = "claude-opus-5-5"
    esfuerzo: str = "low"  # low | medium | high: más alto = piensa más, tarda más
    # Después de que el robot responde, puedes seguir hablando sin decir su nombre
    ventana_conversacion_s: float = 30.0
    # Si nadie habla en este tiempo, empieza una conversación nueva
    olvidar_tras_min: float = 10.0
    # Conversaciones de fondo: sin el nombre, solo le hace caso a una voz casi tan fuerte como
    # la de quien lo llamó (no más de tantos dB más bajita). 0 = no filtrar por volumen.
    margen_fondo_db: float = 10.0
    nivel_minimo_db: float = -36.0  # sin el nombre, una voz más bajita que esto es de fondo


@dataclass
class ConfigMusica:
    navegador: str = "chrome"  # "chrome" o "edge": dónde se abre YouTube
    perfil: str = "aparte"  # tu perfil ("Default", "Profile 1"...) o "aparte"


@dataclass
class ConfigWhatsApp:
    activado: bool = True
    pais: str = "57"  # código de país para números sin "+" (57 = Colombia)


@dataclass
class ConfigBusqueda:
    activada: bool = True  # buscar en internet (noticias, clima, resultados...)
    lugar: str = "Colombia"  # dónde vive la persona (se lo dice a Claude)
    ciudad: str = ""  # opcional: mejora el clima y lo local
    # Código de país para el buscador (2 letras). Vacío: el buscador no acepta todos los
    # países (con "CO" responde que Colombia no está soportada).
    pais: str = ""
    zona_horaria: str = "America/Bogota"
    max_por_respuesta: int = 3  # búsquedas máximas por respuesta (cada una cuesta ~1 centavo)


@dataclass
class ConfigVigilante:
    telefono: str = ""  # tu WhatsApp: a este número llegan los avisos con foto
    espera_entre_avisos_s: float = 60.0
    max_avisos_por_hora: int = 10
    sin_camara_s: float = 60.0  # si vigilando se queda este tiempo sin fotos, avisa


@dataclass
class ConfigCaras:
    saludar: bool = True  # saluda por el nombre a las caras que aprendió
    horas_entre_saludos: float = 3.0
    umbral: float = 0.40  # qué tan parecida debe ser una cara (más alto = más estricto)


@dataclass
class ConfigExplorar:
    # "RobotBee, explora la casa": anda solo esquivando obstáculos hasta que le digas "¡para!"
    paso_cm: float = 30.0  # cuánto avanza de una vez antes de volver a mirar
    # Velocidad (de 5 a 100) si no se dice otra en la orden ("explora la casa al 60 %").
    velocidad: int = 30  # despacio por defecto, para que el sensor alcance a frenar
    velocidad_seguir: int = 100  # al seguir a alguien: rápido, para no quedarse atrás
    distancia_giro_cm: float = 30.0  # si ve algo más cerca que esto, busca otro camino
    max_minutos: float = 30.0  # por seguridad se detiene solo después de este rato (0 = nunca)
    bateria_min_pct: int = 15  # con menos batería que esto, deja de explorar
    # Cada tantos pasos le muestra una foto a Claude Haiku para anotar en qué parte de la
    # casa está (cocina, sala...). Cuesta una fracción de centavo por foto. 0 = no.
    reconocer_lugares_cada_pasos: int = 10


@dataclass
class ConfigBuscar:
    # "RobotBee, busca a Lu": explora mirando con la cámara hasta encontrar esa cara
    max_minutos: float = 10.0  # si no la encuentra en este rato, se rinde
    vuelta_cada_pasos: int = 4  # cada tantos pasos da una vuelta completa mirando
    distancia_llegada_cm: float = 50.0  # se detiene a esta distancia de la persona
    campo_vision_grados: float = 60.0  # lo que abarca la cámara del iPhone de lado a lado
    # Pon true si al ver a la persona gira para el lado contrario (la foto llega en espejo)
    camara_espejo: bool = False


@dataclass
class ConfigElevenLabs:
    # Voz de ElevenLabs (la clave va en datos/clave_elevenlabs.txt). Las voces de tu cuenta
    # salen en el engranaje del iPhone; para usarla siempre: [celular] voz_pc = "eleven:<voice_id>".
    modelo: str = "eleven_flash_v2_5"  # el más rápido; "eleven_multilingual_v2" suena un poco mejor
    # Una voz puesta a mano (su Voice ID de ElevenLabs), por si la clave no puede listar tus voces
    voz_id: str = ""
    nombre_voz: str = "Mi voz"
    respaldo: str = "daniela"  # la voz del PC cuando ElevenLabs no puede
    cambiar_solo: bool = True  # si se acaban los créditos, pasa sola a la de respaldo


@dataclass
class ConfigGasto:
    # Hoy no gasto más que esto en Claude (dólares; 0 = sin límite). Al llegar, deja de
    # pensar con Claude hasta mañana; las órdenes sencillas (parar, música...) siguen.
    limite_diario_usd: float = 3.0
    avisar_al_pct: float = 80  # avisa una vez al pasar de este porcentaje del límite
    # Las preguntas cortas y sencillas las responde el modelo económico (unas 40 veces más
    # barato); si la conversación pide más (correo, agenda, cámara...), pasa al principal.
    modelo_automatico: bool = True
    modelo_economico: str = "claude-haiku-5-5"


@dataclass
class ConfigMapa:
    # El robot aprende el mapa de la casa al moverse y lo guarda en datos/mapa_casa.json.
    # Para que sirva de un día para otro, enciéndelo siempre en el mismo sitio (su base) y
    # mirando hacia el mismo lado.
    activado: bool = True
    celda_cm: float = 10.0


@dataclass
class ConfigVida:
    # Si nadie le habla en este rato (minutos), mira alrededor, suspira o propone un juego.
    # Solo de día (desde_hora a hasta_hora) y si la cámara vio a alguien hace poco. 0 = nunca.
    aburrirse_min: float = 25.0
    desde_hora: int = 8
    hasta_hora: int = 21
    # Aplausos: baila un poquito. Golpe fuerte: se sorprende. Los oye el micrófono del iPhone.
    reaccionar_sonidos: bool = True
    espera_sonidos_s: float = 60.0  # no reacciona dos veces seguidas al mismo sonido


@dataclass
class ConfigCompras:
    # A este WhatsApp llega la lista de compras ("mándame la lista"). Vacío = el de [vigilante].
    telefono: str = ""


@dataclass
class ConfigPC:
    # Si el PC se queda con menos memoria libre que esto (MB) por un rato, lo dice en voz alta:
    # con poca memoria, Windows saca a Whisper de la RAM y el robot responde lento.
    avisar_memoria: bool = True
    memoria_minima_mb: int = 800
    repetir_aviso_min: float = 30.0  # no lo repite antes de este rato


@dataclass
class ConfigKaraoke:
    minutos: float = 8.0  # cuánto bailan los ojos con la música («karaoke de …»)


@dataclass
class Config:
    nombre: str = "Robot"
    # Otros nombres a los que responde ("Roberto", "Bee"). Los cortos, como "Bee", solo
    # cuentan al principio y seguidos de una pausa ("Bee, ¿qué hora es?") o después de
    # "hey/oye" ("oye Bee..."): así "vi una película" no lo despierta.
    apodos: list[str] = field(default_factory=list)
    distancia_seguridad_cm: float = 15.0
    # El robot ofrece sus herramientas a Claude Code en http://127.0.0.1:<puerto_mcp>/mcp
    puerto_mcp: int = 8765
    # El panel del robot en el navegador de este PC: http://127.0.0.1:<puerto_panel>
    puerto_panel: int = 8766
    abrir_panel: bool = False  # true = lo abre solo en el navegador al arrancar
    ev3: ConfigEV3 = field(default_factory=ConfigEV3)
    celular: ConfigCelular = field(default_factory=ConfigCelular)
    voz: ConfigVoz = field(default_factory=ConfigVoz)
    whatsapp: ConfigWhatsApp = field(default_factory=ConfigWhatsApp)
    musica: ConfigMusica = field(default_factory=ConfigMusica)
    busqueda: ConfigBusqueda = field(default_factory=ConfigBusqueda)
    vigilante: ConfigVigilante = field(default_factory=ConfigVigilante)
    caras: ConfigCaras = field(default_factory=ConfigCaras)
    explorar: ConfigExplorar = field(default_factory=ConfigExplorar)
    buscar: ConfigBuscar = field(default_factory=ConfigBuscar)
    mapa: ConfigMapa = field(default_factory=ConfigMapa)
    gasto: ConfigGasto = field(default_factory=ConfigGasto)
    elevenlabs: ConfigElevenLabs = field(default_factory=ConfigElevenLabs)
    vida: ConfigVida = field(default_factory=ConfigVida)
    compras: ConfigCompras = field(default_factory=ConfigCompras)
    karaoke: ConfigKaraoke = field(default_factory=ConfigKaraoke)
    pc: ConfigPC = field(default_factory=ConfigPC)


def _armar(clase, datos: dict):
    conocidos = {f.name for f in fields(clase)}
    desconocidos = set(datos) - conocidos
    if desconocidos:
        raise ValueError(f"Claves desconocidas en robot.toml: {', '.join(sorted(desconocidos))}")
    return clase(**datos)


def _toml(valor) -> str:
    if isinstance(valor, bool):
        return "true" if valor else "false"
    if isinstance(valor, (int, float)):
        return f"{valor:g}" if isinstance(valor, float) else str(valor)
    return '"' + str(valor).replace("\\", "\\\\").replace('"', '\\"') + '"'


def guardar_valor(seccion: str, clave: str, valor, ruta: Path = ARCHIVO) -> None:
    """Cambia una línea de robot.toml (clave = "valor" en [seccion]) sin tocar lo demás:
    tus comentarios y el orden se quedan como están. Si no hay robot.toml, lo crea a partir
    del ejemplo."""
    if not ruta.exists():
        ruta.write_text(EJEMPLO.read_text(encoding="utf-8") if EJEMPLO.exists() else "",
                        encoding="utf-8")
    lineas = ruta.read_text(encoding="utf-8").splitlines()
    nueva = f"{clave} = {_toml(valor)}"
    inicio = next((i for i, l in enumerate(lineas) if l.strip() == f"[{seccion}]"), None)
    if inicio is None:  # no existe la sección: se agrega al final
        lineas += ["", f"[{seccion}]", nueva]
    else:
        fin = next((i for i in range(inicio + 1, len(lineas))
                    if lineas[i].strip().startswith("[")), len(lineas))
        actual = next((i for i in range(inicio + 1, fin)
                       if re.match(rf"\s*{re.escape(clave)}\s*=", lineas[i])), None)
        if actual is not None:
            comentario = re.search(r"\s+#.*$", lineas[actual])  # el comentario de esa línea
            lineas[actual] = nueva + (comentario.group(0) if comentario else "")
        else:  # después de la última línea con algo escrito de la sección
            ultima = max((i for i in range(inicio, fin) if lineas[i].strip()), default=inicio)
            lineas.insert(ultima + 1, nueva)
    ruta.write_text("\n".join(lineas) + "\n", encoding="utf-8")


def cargar_config(ruta: Path = ARCHIVO) -> Config:
    if not ruta.exists():
        if ruta == ARCHIVO and EJEMPLO.exists():
            ruta = EJEMPLO  # recién clonado: usa el ejemplo hasta que copies tu robot.toml
        else:
            return Config()
    datos = tomllib.loads(ruta.read_text(encoding="utf-8"))
    ev3 = _armar(ConfigEV3, datos.pop("ev3", {}))
    celular = _armar(ConfigCelular, datos.pop("celular", {}))
    voz = _armar(ConfigVoz, datos.pop("voz", {}))
    whatsapp = _armar(ConfigWhatsApp, datos.pop("whatsapp", {}))
    musica = _armar(ConfigMusica, datos.pop("musica", {}))
    busqueda = _armar(ConfigBusqueda, datos.pop("busqueda", {}))
    vigilante = _armar(ConfigVigilante, datos.pop("vigilante", {}))
    caras = _armar(ConfigCaras, datos.pop("caras", {}))
    explorar = _armar(ConfigExplorar, datos.pop("explorar", {}))
    buscar = _armar(ConfigBuscar, datos.pop("buscar", {}))
    mapa = _armar(ConfigMapa, datos.pop("mapa", {}))
    gasto = _armar(ConfigGasto, datos.pop("gasto", {}))
    elevenlabs = _armar(ConfigElevenLabs, datos.pop("elevenlabs", {}))
    vida = _armar(ConfigVida, datos.pop("vida", {}))
    compras = _armar(ConfigCompras, datos.pop("compras", {}))
    karaoke = _armar(ConfigKaraoke, datos.pop("karaoke", {}))
    pc = _armar(ConfigPC, datos.pop("pc", {}))
    return _armar(Config, {**datos, "ev3": ev3, "celular": celular, "voz": voz,
                           "whatsapp": whatsapp, "musica": musica, "busqueda": busqueda,
                           "vigilante": vigilante, "caras": caras, "explorar": explorar,
                           "buscar": buscar, "mapa": mapa, "gasto": gasto,
                           "elevenlabs": elevenlabs, "vida": vida, "compras": compras,
                           "karaoke": karaoke, "pc": pc})
