"""El iPhone como cara del robot: muestra los ojos, ve con su cámara, oye y habla.

El PC sirve una página web por HTTPS. El iPhone la abre en Safari, enciende la
cámara y envía fotos (JPEG) varias veces por segundo. En la respuesta a cada foto
recibe qué emoción mostrar y qué frases decir en voz alta. Cuando detecta que
alguien habla, manda ese audio (WAV) aparte. No hace falta instalar ninguna app.

En pausa (botón en la pantalla), el iPhone apaga la cámara y el micrófono y solo
pregunta cada segundo, sin foto, si hay algo que decir o mostrar.
"""
from __future__ import annotations

import hashlib
import json
import secrets
import ssl
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from robot.celular.certificado import asegurar_certificado, ip_local
from robot.config import RAIZ, ConfigCelular
from robot.cuerpo.base import EMOCIONES, ErrorRobot

CARPETA_DATOS = RAIZ / "datos" / "celular"
PAGINA = Path(__file__).with_name("pagina.html")
MAX_FOTO = 5 * 1024 * 1024
MAX_AUDIO = 2 * 1024 * 1024  # ~60 s de voz a 16 kHz
MAX_VOCES = 64 * 1024
MAX_TTS = 4 * 1024  # una frase
VIGENCIA_FRASE_S = 30  # una frase que el iPhone no alcanzó a pedir en este tiempo se descarta
RECONECTADO_S = 600  # si el iPhone vuelve tras este rato sin contacto, se avisa (para saludar)
LOCAL = ("127.0.0.1", "::1")


def version_pagina() -> str:
    """Huella de pagina.html: si cambia, el iPhone ofrece recargar para usar la nueva."""
    return hashlib.sha1(PAGINA.read_bytes()).hexdigest()[:10]


class SinImagen(ErrorRobot):
    """No hay foto reciente del iPhone. El mensaje explica qué hacer."""


class Celular:
    def __init__(self, cfg: ConfigCelular | None = None, nombre: str = "Robot",
                 carpeta: Path = CARPETA_DATOS, https: bool = True, host: str = "0.0.0.0") -> None:
        self.cfg = cfg or ConfigCelular()
        self.nombre = nombre
        self.carpeta = Path(carpeta)
        self.https = https
        self.host = host
        self.ip = ip_local()
        self.puerto = self.cfg.puerto
        self.token = self._cargar_token()
        self.emocion = "neutral"
        self.fotos_recibidas = 0
        self._foto: bytes | None = None
        self._hora_foto = 0.0
        self._cambio = threading.Condition()
        self._servidor: _ServidorHTTP | None = None
        # Voz: quién recibe el audio que manda el iPhone, y frases pendientes por decir
        self.al_recibir_voz = None  # función(wav: bytes, forzado: bool)
        self._frases: list[dict] = []
        # Los números de frase siguen creciendo aunque el robot se reinicie (parten de la hora):
        # así una página que no se recargó no confunde las frases nuevas con las viejas.
        self._id_frase = int(time.time() * 1000)
        self._candado_frases = threading.Lock()
        # Qué está haciendo el robot (para los indicadores de la cara) y qué entendió
        self._actividad: dict | None = None
        self._oido = {"id": 0, "texto": ""}
        # Pausa: cámara y micrófono apagados desde el iPhone
        self.pausado = False
        self.al_cambiar_pausa = None  # función(pausado: bool)
        self._hora_contacto = 0.0
        # Lo gastado hoy en Claude (dólares), para mostrarlo abajo en la pantalla
        self.gasto_hoy: float | None = None
        # Voces que tiene el iPhone y cuál usa; y si el modo vigilante está activo
        self.voces_iphone: dict = {}
        self.al_informar_voces = None  # función(datos)
        self.vigilando = False
        self.voces_pc = None  # robot.voz.voz_natural.VocesPC: voces naturales generadas en el PC
        self.al_ajustar = None  # función(dict): ajustes del engranaje (ElevenLabs: cambiar sola)
        self.al_interrumpir = None  # función(): le hablaron mientras hablaba: se calla
        # Juegos en la pantalla (triqui, ahorcado...): el PC pide abrir uno, la página avisa
        # cómo va (al_juego(dict)) y en cuál está.
        self._pantalla = {"id": 0, "juego": None}
        self.juego_en_pantalla: str | None = None
        self.al_juego = None
        # Marcador del concurso de preguntas ({"titulo", "jugadores": [...]}) o None
        self.marcador: dict | None = None
        # Karaoke: hasta cuándo los ojos bailan con la música (time.monotonic)
        self.karaoke_hasta = 0.0
        # Bailando: el iPhone pone una melodía animada y salen notas musicales en la cara
        self.bailando = False
        # Aplausos y golpes que oye el iPhone: al_sonido("aplausos" | "golpe")
        self.reaccionar_sonidos = False
        self.al_sonido = None
        # La última frase que el iPhone terminó de decir (para sincronizar, p. ej. la foto
        # con el "¡Whiskey!"), el destello de la cámara y el aviso de que se conectó.
        self._hablado = 0
        self._destello = 0
        self.al_conectar = None  # función(): el iPhone volvió después de un buen rato

    def _cargar_token(self) -> str:
        """Código de acceso que va en la dirección. Se guarda para que el QR no cambie."""
        ruta = self.carpeta / "codigo.txt"
        if ruta.exists() and (token := ruta.read_text(encoding="utf-8").strip()):
            return token
        self.carpeta.mkdir(parents=True, exist_ok=True)
        token = secrets.token_urlsafe(9)
        ruta.write_text(token, encoding="utf-8")
        return token

    @property
    def url(self) -> str:
        esquema = "https" if self.https else "http"
        host = self.ip if self.host == "0.0.0.0" else self.host
        return f"{esquema}://{host}:{self.puerto}/?t={self.token}"

    # --- Servidor -------------------------------------------------------------

    def iniciar(self) -> str:
        servidor = _ServidorHTTP((self.host, self.cfg.puerto), _Manejador)
        servidor.celular = self
        if self.https:
            cert, clave = asegurar_certificado(self.carpeta, self.ip)
            contexto = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
            contexto.load_cert_chain(cert, clave)
            servidor.contexto_tls = contexto
        self.puerto = servidor.server_address[1]
        self._servidor = servidor
        threading.Thread(target=servidor.serve_forever, name="celular", daemon=True).start()
        return self.url

    def detener(self) -> None:
        if self._servidor is not None:
            self._servidor.shutdown()
            self._servidor.server_close()
            self._servidor = None

    # --- Fotos ----------------------------------------------------------------

    def _recibir(self, foto: bytes) -> None:
        self._poner_pausa(False)  # llegan fotos: la cámara está encendida
        with self._cambio:
            self._foto = foto
            self._contacto()
            self._hora_foto = self._hora_contacto
            self.fotos_recibidas += 1
            self._cambio.notify_all()

    def _contacto(self) -> None:
        """Cada vez que el iPhone se comunica. Avisa si volvió después de un buen rato."""
        ahora = time.monotonic()
        volvio = self._hora_contacto == 0 or ahora - self._hora_contacto > RECONECTADO_S
        self._hora_contacto = ahora
        if volvio and self.al_conectar is not None:
            threading.Thread(target=self.al_conectar, daemon=True).start()

    def _marcar_hablado(self, hasta: int) -> None:
        with self._cambio:
            if hasta > self._hablado:
                self._hablado = hasta
                self._cambio.notify_all()

    def esperar_dicho(self, id_frase: int, timeout_s: float) -> bool:
        """Espera a que el iPhone termine de decir esa frase. False si no avisó a tiempo."""
        with self._cambio:
            return self._cambio.wait_for(lambda: self._hablado >= id_frase, timeout_s)

    @property
    def karaoke(self) -> bool:
        return time.monotonic() < self.karaoke_hasta

    def poner_karaoke(self, minutos: float) -> None:
        self.karaoke_hasta = time.monotonic() + minutos * 60 if minutos > 0 else 0.0

    def poner_baile(self, si: bool) -> None:
        self.bailando = bool(si)

    def abrir_juego(self, juego: str | None) -> None:
        """La página abre ese juego en la pantalla (None: lo cierra y vuelve a la cara)."""
        self._pantalla = {"id": self._pantalla["id"] + 1, "juego": juego}
        self.juego_en_pantalla = juego

    def _evento_juego(self, datos: dict) -> None:
        juego = datos.get("juego")
        evento = datos.get("evento")
        if evento == "cerrar":
            self.juego_en_pantalla = None
        elif isinstance(juego, str):
            self.juego_en_pantalla = juego
        if self.al_juego is not None:
            self.al_juego(datos)

    def destello(self) -> None:
        """La pantalla hace un destello blanco, como el flash de una cámara."""
        self._destello += 1

    def _poner_pausa(self, pausado: bool) -> None:
        with self._cambio:
            self._contacto()
            if pausado == self.pausado:
                return
            self.pausado = pausado
            if pausado:
                self._foto = None  # que nadie vea una foto vieja mientras está en pausa
            self._cambio.notify_all()
        if self.al_cambiar_pausa is not None:
            self.al_cambiar_pausa(pausado)

    def foto_mas_nueva(self, despues_de: float) -> tuple[bytes, float] | None:
        """(foto, hora) si llegó una foto después de `despues_de`; si no, None. Para el vigía."""
        with self._cambio:
            if self.pausado or self._foto is None or self._hora_foto <= despues_de:
                return None
            return self._foto, self._hora_foto

    def _en_pausa(self) -> SinImagen:
        return SinImagen("La cámara está en pausa: la apagaron desde la pantalla del iPhone. "
                         "Para volver a ver, hay que tocar Reanudar en el iPhone.")

    def _ayuda(self) -> str:
        return (f"Abre {self.url} en Safari del iPhone, toca 'Encender ojos' y deja la "
                "pantalla encendida con esa página abierta.")

    def ultima_foto(self, max_edad_s: float = 5.0) -> bytes:
        with self._cambio:
            if self.pausado:
                raise self._en_pausa()
            if self._foto is None:
                raise SinImagen("El iPhone todavía no ha mandado ninguna foto. " + self._ayuda())
            edad = time.monotonic() - self._hora_foto
            if edad > max_edad_s:
                raise SinImagen(f"La última foto del iPhone es de hace {edad:.0f} s. " + self._ayuda())
            return self._foto

    def foto_nueva(self, timeout_s: float = 4.0) -> bytes:
        """Espera una foto que llegue después de este momento, para que no salga movida."""
        desde = time.monotonic()
        with self._cambio:
            if self._cambio.wait_for(lambda: self.pausado or self._hora_foto > desde, timeout_s):
                if self.pausado:
                    raise self._en_pausa()
                return self._foto
            if self._foto is None:
                raise SinImagen("El iPhone todavía no ha mandado ninguna foto. " + self._ayuda())
            raise SinImagen(f"El iPhone dejó de mandar fotos hace "
                            f"{time.monotonic() - self._hora_foto:.0f} s. " + self._ayuda())

    def estado(self) -> dict:
        with self._cambio:
            edad = None if self._foto is None else round(time.monotonic() - self._hora_foto, 1)
            conectado = self._hora_contacto > 0 and time.monotonic() - self._hora_contacto < 5
        return {"url": self.url, "conectado": conectado, "en_pausa": self.pausado,
                "fotos_recibidas": self.fotos_recibidas, "ultima_foto_hace_s": edad,
                "emocion": self.emocion}

    # --- Habla ----------------------------------------------------------------

    def decir(self, texto: str) -> int:
        """Pone una frase en la cola; el iPhone la dirá en voz alta. Devuelve su número."""
        texto = texto.strip()
        with self._candado_frases:
            self._id_frase += 1
            ahora = time.monotonic()
            self._frases = [f for f in self._frases if ahora - f["hora"] < VIGENCIA_FRASE_S]
            self._frases.append({"id": self._id_frase, "texto": texto, "hora": ahora})
            return self._id_frase

    def frases_desde(self, ultimo: int) -> list[dict]:
        ahora = time.monotonic()
        with self._candado_frases:
            return [{"id": f["id"], "texto": f["texto"]} for f in self._frases
                    if f["id"] > ultimo and ahora - f["hora"] < VIGENCIA_FRASE_S]

    # --- Indicadores -----------------------------------------------------------

    def poner_actividad(self, estado: str | None, detalle: str = "") -> None:
        """estado: "transcribiendo", "pensando" o None. detalle: p. ej. "Revisando tu agenda"."""
        self._actividad = None if estado is None else {
            "estado": estado, "detalle": detalle, "hora": time.monotonic()}

    def mostrar_oido(self, texto: str) -> None:
        """Lo que el robot entendió, para mostrarlo un momento en la pantalla."""
        self._oido = {"id": self._oido["id"] + 1, "texto": texto}

    def _actividad_vigente(self) -> dict | None:
        a = self._actividad
        if a is None or time.monotonic() - a["hora"] > 90:  # que nunca quede pegado
            return None
        return {"estado": a["estado"], "detalle": a["detalle"]}

    def config_pagina(self, ultimo_dicho: int | None = None) -> dict:
        datos = {"version": version_pagina(), "emocion": self.emocion, "fps": self.cfg.fps, "ancho_max": self.cfg.ancho_max,
                 "camara": "environment" if self.cfg.camara == "trasera" else "user",
                 "nombre": self.nombre, "voz": self.al_recibir_voz is not None,
                 "ultima_frase": self._id_frase, "actividad": self._actividad_vigente(),
                 "oido": self._oido, "gasto_hoy": self.gasto_hoy,
                 "voz_iphone": self.cfg.voz_iphone, "vigilando": self.vigilando,
                 "voces_pc": self.voces_pc.disponibles() if self.voces_pc else [],
                 "voz_pc": self.cfg.voz_pc, "destello": self._destello,
                 "pantalla": self._pantalla, "marcador": self.marcador,
                 "karaoke": self.karaoke, "baile": self.bailando,
                 "sonidos": bool(self.reaccionar_sonidos and self.al_sonido is not None),
                 "interrumpir": bool(getattr(self.cfg, "interrumpir", True)),
                 "elevenlabs": (self.voces_pc.estado()
                                if self.voces_pc is not None and hasattr(self.voces_pc, "estado")
                                else None)}
        if ultimo_dicho is not None:
            datos["decir"] = self.frases_desde(ultimo_dicho)
        return datos


class _ServidorHTTP(ThreadingHTTPServer):
    daemon_threads = True
    # Que falle si el puerto ya está ocupado. En Windows eso pide False; en Mac y Linux también
    # falla con True, y False impediría volver a arrancar el robot justo después de cerrarlo.
    allow_reuse_address = sys.platform != "win32"
    contexto_tls: ssl.SSLContext | None = None
    celular: Celular

    def get_request(self):
        sock, direccion = self.socket.accept()
        if self.contexto_tls is not None:
            # El saludo TLS se hace en el hilo de cada conexión, no aquí.
            sock = self.contexto_tls.wrap_socket(sock, server_side=True,
                                                 do_handshake_on_connect=False)
        return sock, direccion

    def handle_error(self, request, client_address):
        # Normal la primera vez: Safari corta la conexión hasta que aceptas el certificado.
        pass


class _Manejador(BaseHTTPRequestHandler):
    server_version = "Robot"
    timeout = 15

    def setup(self):
        if isinstance(self.request, ssl.SSLSocket):
            self.request.settimeout(self.timeout)
            self.request.do_handshake()
        super().setup()

    def log_message(self, formato, *args):
        pass  # sin ruido en la consola (el servidor MCP usa la salida estándar)

    @property
    def celular(self) -> Celular:
        return self.server.celular

    def _consulta(self) -> dict:
        return parse_qs(urlparse(self.path).query)

    def _token_ok(self) -> bool:
        return secrets.compare_digest(self._consulta().get("t", [""])[0], self.celular.token)

    def _numero(self, nombre: str) -> int:
        try:
            return int(self._consulta().get(nombre, ["0"])[0])
        except ValueError:
            return 0

    def _ultimo(self) -> int:
        """La última frase que el iPhone ya recibió (y de paso, la última que terminó de decir)."""
        self.celular._marcar_hablado(self._numero("hablado"))
        return self._numero("ultimo")

    def _es_local(self) -> bool:
        return self.client_address[0] in LOCAL

    def _responder(self, codigo: int, cuerpo: bytes, tipo: str) -> None:
        self.send_response(codigo)
        self.send_header("Content-Type", tipo)
        self.send_header("Content-Length", str(len(cuerpo)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(cuerpo)

    def _json(self, codigo: int, datos: dict) -> None:
        self._responder(codigo, json.dumps(datos, ensure_ascii=False).encode("utf-8"),
                        "application/json; charset=utf-8")

    def _texto(self, codigo: int, texto: str) -> None:
        self._responder(codigo, texto.encode("utf-8"), "text/plain; charset=utf-8")

    def do_GET(self):
        ruta = urlparse(self.path).path
        if ruta == "/":
            if not self._token_ok():
                return self._texto(403, "Falta el código de acceso. Escanea otra vez el QR del robot.")
            html = PAGINA.read_text(encoding="utf-8").replace(
                "__CONFIG__", json.dumps(self.celular.config_pagina(), ensure_ascii=False))
            return self._responder(200, html.encode("utf-8"), "text/html; charset=utf-8")
        if ruta == "/foto":  # para mirar desde el mismo PC
            if not self._es_local():
                return self._texto(403, "Solo se puede ver desde el PC.")
            try:
                return self._responder(200, self.celular.ultima_foto(), "image/jpeg")
            except SinImagen as e:
                return self._texto(404, str(e))
        if ruta == "/certificado":  # por si hay que instalarlo como confiable en el iPhone
            if not (self.celular.https and self._token_ok()):
                return self._texto(403, "No disponible.")
            return self._responder(200, (self.celular.carpeta / "certificado.pem").read_bytes(),
                                   "application/x-x509-ca-cert")
        self._texto(404, "No encontrado.")

    def do_POST(self):
        ruta = urlparse(self.path).path
        if ruta == "/cuadro":
            if not self._token_ok():
                return self._texto(403, "Código de acceso inválido.")
            largo = int(self.headers.get("Content-Length") or 0)
            if not 0 < largo <= MAX_FOTO:
                return self._texto(413, "Foto vacía o demasiado grande.")
            foto = self.rfile.read(largo)
            if not foto.startswith(b"\xff\xd8"):
                return self._texto(400, "Eso no es una foto JPEG.")
            self.celular._recibir(foto)
            return self._json(200, self.celular.config_pagina(self._ultimo()))
        if ruta == "/pulso":  # sin foto: en pausa, o la cámara todavía está arrancando
            if not self._token_ok():
                return self._texto(403, "Código de acceso inválido.")
            self.celular._poner_pausa(self._consulta().get("pausa", ["0"])[0] == "1")
            return self._json(200, self.celular.config_pagina(self._ultimo()))
        if ruta == "/voz":
            if not self._token_ok():
                return self._texto(403, "Código de acceso inválido.")
            manejar = self.celular.al_recibir_voz
            if manejar is None:
                return self._texto(503, "La voz no está activada en el PC.")
            largo = int(self.headers.get("Content-Length") or 0)
            if not 44 < largo <= MAX_AUDIO:
                return self._texto(413, "Audio vacío o demasiado largo.")
            audio = self.rfile.read(largo)
            if audio[:4] != b"RIFF" or audio[8:12] != b"WAVE":
                return self._texto(400, "Eso no es un audio WAV.")
            if self.celular.pausado:  # una frase que alcanzó a salir justo al pausar
                return self._json(202, {"recibido": False, "en_pausa": True})
            manejar(audio, self._consulta().get("forzado", ["0"])[0] == "1")
            return self._json(202, {"recibido": True})
        if ruta == "/tts":  # una frase -> audio con la voz natural del PC
            if not self._token_ok():
                return self._texto(403, "Código de acceso inválido.")
            if self.celular.voces_pc is None:
                return self._texto(503, "Las voces del PC no están activadas.")
            largo = int(self.headers.get("Content-Length") or 0)
            if not 0 < largo <= MAX_TTS:
                return self._texto(413, "Frase vacía o demasiado larga.")
            texto = self.rfile.read(largo).decode("utf-8", errors="replace")
            voz = self._consulta().get("voz", [self.celular.cfg.voz_pc])[0]
            from robot.voz.voz_natural import ErrorVoz
            try:
                audio = self.celular.voces_pc.sintetizar(texto, voz)
            except ErrorVoz as e:
                return self._texto(400, str(e))
            return self._responder(200, audio, "audio/wav")
        if ruta == "/interrumpido":  # le hablaron mientras hablaba: se calla y escucha
            if not self._token_ok():
                return self._texto(403, "Código de acceso inválido.")
            self.rfile.read(int(self.headers.get("Content-Length") or 0))
            with self.celular._candado_frases:  # lo que faltaba por decir ya no se dice
                self.celular._frases = []
            if self.celular.al_interrumpir is not None:
                self.celular.al_interrumpir()
            return self._json(200, {"ok": True})
        if ruta == "/sonido":  # el iPhone oyó aplausos o un golpe
            if not self._token_ok():
                return self._texto(403, "Código de acceso inválido.")
            self.rfile.read(int(self.headers.get("Content-Length") or 0))
            tipo = self._consulta().get("tipo", [""])[0]
            if tipo not in ("aplausos", "golpe"):
                return self._texto(400, "Sonido desconocido.")
            c = self.celular
            if c.al_sonido is not None and c.reaccionar_sonidos and not c.pausado:
                c.al_sonido(tipo)
            return self._json(200, {"ok": True})
        if ruta == "/juego":  # cómo va un juego de la pantalla: {"juego", "evento", ...}
            if not self._token_ok():
                return self._texto(403, "Código de acceso inválido.")
            largo = int(self.headers.get("Content-Length") or 0)
            if not 0 < largo <= 2000:
                return self._texto(413, "Evento vacío o demasiado grande.")
            try:
                datos = json.loads(self.rfile.read(largo).decode("utf-8"))
            except (ValueError, UnicodeDecodeError):
                return self._texto(400, "Eso no es JSON.")
            if not isinstance(datos, dict):
                return self._texto(400, "Se esperaba un objeto.")
            self.celular._evento_juego(datos)
            return self._json(200, {"ok": True})
        if ruta == "/ajustes":  # ajustes del engranaje (por ahora: ElevenLabs cambia sola o no)
            if not self._token_ok():
                return self._texto(403, "Código de acceso inválido.")
            largo = int(self.headers.get("Content-Length") or 0)
            if not 0 < largo <= 2000:
                return self._texto(413, "Ajustes vacíos o demasiado grandes.")
            try:
                datos = json.loads(self.rfile.read(largo).decode("utf-8"))
            except (ValueError, UnicodeDecodeError):
                return self._texto(400, "Eso no es JSON.")
            if not isinstance(datos, dict):
                return self._texto(400, "Se esperaba un objeto.")
            if self.celular.al_ajustar is not None:
                self.celular.al_ajustar(datos)
            return self._json(200, {"ok": True})
        if ruta == "/voces":  # qué voces tiene el iPhone y cuál eligió
            if not self._token_ok():
                return self._texto(403, "Código de acceso inválido.")
            largo = int(self.headers.get("Content-Length") or 0)
            if not 0 < largo <= MAX_VOCES:
                return self._texto(413, "Lista de voces vacía o demasiado grande.")
            try:
                datos = json.loads(self.rfile.read(largo).decode("utf-8"))
            except (ValueError, UnicodeDecodeError):
                return self._texto(400, "Eso no es JSON.")
            if not isinstance(datos, dict):
                return self._texto(400, "Se esperaba un objeto.")
            self.celular.voces_iphone = datos
            if self.celular.al_informar_voces is not None:
                self.celular.al_informar_voces(datos)
            return self._json(200, {"ok": True})
        if ruta == "/emocion":  # para probar la cara desde el PC
            if not self._es_local():
                return self._texto(403, "Solo desde el PC.")
            emocion = self._consulta().get("e", [""])[0]
            if emocion not in EMOCIONES:
                return self._texto(400, f"Emociones: {', '.join(EMOCIONES)}")
            self.celular.emocion = emocion
            return self._json(200, {"emocion": emocion})
        self._texto(404, "No encontrado.")
