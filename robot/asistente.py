"""Une las piezas: oír -> transcribir -> ¿me hablan a mí? -> pensar -> responder.

Dos hilos: uno transcribe todo lo que oye (y frena el robot si alguien grita
"¡para!"), y otro piensa las respuestas. Así una orden de parar llega aunque el
cerebro esté ocupado.
"""
from __future__ import annotations

import queue
import threading
import time

from robot import frases
from robot.cerebro import es_ignorar, explicar_error, separar_emocion
from robot.comandos import normalizar
from robot.comandos import ComandosLocales
from robot.config import RAIZ, Config
from robot.cuerpo.base import ErrorRobot
from robot.voz.activacion import Activacion, es_orden_de_parar

CARACTERES_POR_SEGUNDO = 14  # para estimar cuánto tarda en decir una frase
CARPETA_AUDIOS = RAIZ / "datos" / "audios"
VOZ_MINIMA_S = 0.25  # menos voz que esto (según el detector de voz) es ruido
# Lo que Whisper suele "oír" en el ruido: solo se cree si suena fuerte, como alguien cerca
FANTASMAS = {"gracias", "muchas gracias", "gracias gracias", "eh", "mm", "mmm", "hmm", "ah",
             "uh", "oh", "ay", "ok", "okay", "chao", "adios", "bye", "hola hola"}
NIVEL_FANTASMA_DB = -30.0
NIVEL_REFERENCIA_DB = -24.0  # cómo suena quien le habla de cerca (se ajusta al llamarlo)
AUDIOS_GUARDADOS = 10

# Lo que se ve en la cara del iPhone mientras usa cada herramienta.
QUE_ESTOY_HACIENDO = {
    "ver_agenda": "Revisando tu agenda", "crear_evento": "Anotando en tu agenda",
    "ver_pendientes": "Revisando tus pendientes", "agregar_pendiente": "Anotando el pendiente",
    "completar_pendiente": "Marcando como hecho", "buscar_correos": "Revisando tu correo",
    "leer_correo": "Leyendo el correo", "preparar_correo": "Escribiendo el correo",
    "enviar_correo_preparado": "Enviando el correo", "buscar_contacto": "Buscando en tus contactos",
    "preparar_whatsapp": "Escribiendo el WhatsApp", "enviar_whatsapp_preparado": "Enviando el WhatsApp",
    "preparar_foto_para_grupo": "Preparando la foto para el grupo",
    "mirar": "Mirando", "camara": "Revisando la cámara", "avanzar": "Moviéndome",
    "girar": "Girando", "detener": "Deteniéndome", "sensores": "Revisando mis sensores",
    "estado": "Revisando cómo estoy", "posicion": "Ubicándome", "mapa": "Revisando el mapa",
    "poner_musica": "Buscando la música", "controlar_musica": "Ajustando la música",
    "volumen_musica": "Ajustando el volumen",
    "crear_recordatorio": "Anotando el recordatorio", "ver_recordatorios": "Revisando tus recordatorios",
    "borrar_recordatorio": "Borrando el recordatorio", "recordar": "Guardándolo en mi memoria",
    "olvidar": "Olvidándolo", "ver_memoria": "Revisando mi memoria",
    "resumen_del_dia": "Preparando tu resumen del día",
    "vigilar": "Ajustando el modo vigilante", "aprender_cara": "Aprendiendo tu cara",
    "quien_esta": "Mirando quién está", "ver_caras": "Revisando las caras que conozco",
    "olvidar_cara": "Olvidando esa cara", "explorar": "Preparándome para explorar",
    "buscar_persona": "Preparándome para buscar",
    "volver_al_inicio": "Preparándome para volver",
    "seguir_persona": "Preparándome para seguirte", "ir_a": "Calculando el camino", "lugares_vistos": "Recordando la casa",
}


class Asistente:
    def __init__(self, cfg: Config, cuerpo, celular, transcriptor, cerebro, registro=print,
                 musica=None, recordatorios=None, explorador=None, juegos=None,
                 compras=None, vida=None) -> None:
        self.cfg = cfg
        self.recordatorios = recordatorios
        self.explorador = explorador  # robot.explorar.Explorador: "¡para!" también lo detiene
        # Música, volumen, hora, fecha, explorar, "gracias": los atiende el PC sin Claude (gratis)
        self.juegos = juegos  # robot.juegos.Juegos: "¡para!" también termina el juego
        self.vida = vida  # robot.vida.Vida: se aburre si nadie le habla
        self.comandos = ComandosLocales(musica, explorador=explorador, cerebro=cerebro,
                                        juegos=juegos, compras=compras, celular=celular,
                                        minutos_karaoke=cfg.karaoke.minutos)
        self._volver_a_neutral: threading.Timer | None = None
        self.cuerpo = cuerpo
        self.musica = musica
        self.celular = celular
        self.transcriptor = transcriptor
        self.cerebro = cerebro
        self.registro = registro
        self.activacion = Activacion(cfg.nombre, cfg.voz.ventana_conversacion_s,
                                     apodos=getattr(cfg, "apodos", ()))
        self._audios: queue.Queue = queue.Queue(maxsize=3)
        self._pedidos: queue.Queue = queue.Queue()
        self._hilos: list[threading.Thread] = []
        self._contador_audios = 0
        self._pensando = False
        # Para no hacerle caso a conversaciones de fondo: qué tan fuerte sonó quien lo llamó
        self._nivel_ref = NIVEL_REFERENCIA_DB
        # Respuestas en vivo e interrupciones
        self._respuesta_n = 0
        self._cortada = False
        self._dichas: list[str] = []  # lo que va diciendo de la respuesta de ahora
        self._nota_interrupcion = ""

    def iniciar(self) -> None:
        self.celular.al_recibir_voz = self.recibir
        self.celular.al_cambiar_pausa = self._al_cambiar_pausa
        self.celular.al_interrumpir = self._interrumpido
        # El iPhone volvió después de un buen rato: un saludo para avisar que ya está listo
        self.celular.al_conectar = lambda: self.celular.decir(frases.elegir("conectado"))
        if hasattr(self.cerebro, "al_usar_herramienta"):
            self.cerebro.al_usar_herramienta = self._usando_herramienta
        if self.recordatorios is not None:
            self.recordatorios.al_pedir = self.pedir
            # Cuando suena un recordatorio, se le puede contestar sin decir su nombre.
            self.recordatorios.al_sonar = self.activacion.abrir
        for nombre, funcion in (("oir", self._bucle_oir), ("pensar", self._bucle_pensar)):
            hilo = threading.Thread(target=funcion, name=nombre, daemon=True)
            hilo.start()
            self._hilos.append(hilo)

    def detener(self) -> None:
        self.celular.al_recibir_voz = None
        self._audios.put((None, False, 0.0))
        self._pedidos.put(None)

    def pedir(self, texto: str) -> None:
        """Un pedido que no llega por la voz (por ejemplo, uno programado a cierta hora)."""
        self.registro(f"Pedido programado: «{texto}»")
        self._actividad("pensando")
        self._pedidos.put(texto)

    def recibir(self, wav: bytes, forzado: bool) -> None:
        """Lo llama el servidor del iPhone cada vez que llega una frase grabada."""
        self._guardar_para_revisar(wav)
        if not self._pensando:
            self._actividad("transcribiendo")  # la cara muestra "Entendiendo…"
        # La hora de llegada = cuando la persona terminó de hablar (no cuando se transcribió).
        elemento = (wav, forzado, time.monotonic())
        try:
            self._audios.put_nowait(elemento)
        except queue.Full:
            # Si vamos atrasados, lo más nuevo importa más: se descarta el audio más viejo.
            try:
                self._audios.get_nowait()
            except queue.Empty:
                pass
            self._audios.put_nowait(elemento)
            self.registro("Voy atrasado transcribiendo: descarto el audio más viejo.")

    def _guardar_para_revisar(self, wav: bytes) -> None:
        """Guarda los últimos audios en datos/audios para poder revisar qué oyó."""
        try:
            CARPETA_AUDIOS.mkdir(parents=True, exist_ok=True)
            self._contador_audios += 1
            (CARPETA_AUDIOS / f"audio_{self._contador_audios % AUDIOS_GUARDADOS}.wav").write_bytes(wav)
        except OSError:
            pass

    def _bucle_oir(self) -> None:
        while True:
            wav, forzado, llego = self._audios.get()
            if wav is None:
                return
            inicio = time.monotonic()
            duracion = max(0, len(wav) - 44) / 32000  # WAV de 16 kHz y 16 bits
            try:
                texto = self.transcriptor.transcribir(wav)
            except Exception as e:  # un audio raro no debe tumbar al robot
                self.registro(f"No pude transcribir: {e}")
                continue
            tardo = time.monotonic() - inicio
            if not texto:
                self.registro(f"Audio de {duracion:.1f} s sin palabras ({tardo:.1f} s)")
                self._volver_a_esperar()
                continue
            self.registro(f"Oí: «{texto}» (audio {duracion:.1f} s, transcrito en {tardo:.1f} s)")
            if self.recordatorios is not None and self.recordatorios.silenciar():
                self.registro("Alarma apagada: ya te oí.")
            if es_orden_de_parar(texto):
                self._volver_a_esperar()
                self._parar()
                continue
            medida = self._medir(wav)
            if medida is not None and medida["voz_s"] < VOZ_MINIMA_S:
                self.registro("  (casi no había voz: era ruido)")
                self._volver_a_esperar()
                continue
            if getattr(self.celular, "pausado", False):
                self.registro("  (en pausa: no le respondo)")
                self._volver_a_esperar()
                continue
            # La ventana de conversación se mide desde que la persona habló: si Whisper tarda,
            # un "sí" dicho a tiempo no se pierde.
            pedido = self.activacion.revisar(texto, forzado, ahora=llego)
            if pedido is None:
                self.registro("  (no oí mi nombre: no era para mí)")
                self._volver_a_esperar()
                continue
            if not pedido and self._pensando:
                # Solo lo llamaron mientras está ocupado en otra cosa (por ejemplo, esperando
                # al EV3): contesta ya, en vez de hacer fila detrás de lo que está haciendo.
                self.registro("  (me llamaron mientras pensaba: aviso que sigo en eso)")
                self.celular.decir(frases.elegir("ocupado"))
                self.activacion.abrir()
                self._volver_a_esperar()
                continue
            via = getattr(self.activacion, "via", None)
            if via == "ventana" and getattr(self.celular, "karaoke", False) is True:
                self.registro("  (karaoke: sin mi nombre es la canción, no le hago caso)")
                self._volver_a_esperar()
                continue
            if self.vida is not None:
                self.vida.hubo_interaccion()
            if medida is not None:
                motivo = self._es_de_fondo(texto, via, medida["nivel_db"])
                if motivo:
                    self.registro(f"  ({motivo}: no le hago caso)")
                    self._volver_a_esperar()
                    continue
                if via in ("nombre", "forzado"):
                    self._nivel_ref = medida["nivel_db"]  # así suena quien me habla
            self.celular.mostrar_oido(texto)  # la cara muestra lo que entendió
            self._actividad("pensando")
            self.activacion.abrir()
            self._pedidos.put((pedido, via == "ventana"))

    @staticmethod
    def _medir(wav: bytes) -> dict | None:
        try:
            from robot.voz.nivel import medir
            from robot.voz.transcriptor import leer_wav
            return medir(leer_wav(wav))
        except Exception:  # un audio raro: no se filtra por nivel
            return None

    def _es_de_fondo(self, texto: str, via: str | None, nivel_db: float) -> str:
        """Por qué no hacerle caso a esto (o "" si es para él)."""
        t = normalizar(texto)
        if via != "nombre" and t in FANTASMAS and nivel_db < NIVEL_FANTASMA_DB:
            return f"«{texto}» muy bajito ({nivel_db:.0f} dB): parece ruido"
        margen = self.cfg.voz.margen_fondo_db
        if via == "ventana" and margen > 0:
            minimo = max(self.cfg.voz.nivel_minimo_db, self._nivel_ref - margen)
            if nivel_db < minimo:
                return (f"sonó a {nivel_db:.0f} dB y quien me habla sonó a {self._nivel_ref:.0f}:"
                        " parece una conversación de fondo")
        return ""

    def _interrumpido(self) -> None:
        """Le hablaron mientras hablaba: se calla y escucha lo que le dicen."""
        self._cortada = True
        if self._dichas:
            dicho = " ".join(self._dichas)[-300:]
            self._nota_interrupcion = (f"(Te interrumpieron mientras hablabas; alcanzaste a "
                                       f"decir: «{dicho}».) ")
        self.activacion.abrir()
        self.registro("Me interrumpieron: me callo y escucho.")

    def _responder(self, pedido: str, sin_nombre: bool, al_frase) -> str:
        responder = self.cerebro.responder
        try:
            import inspect
            parametros = inspect.signature(responder).parameters
        except (TypeError, ValueError):
            parametros = {}
        if "al_frase" in parametros:
            return responder(pedido, al_frase=al_frase, sin_nombre=sin_nombre)
        return responder(pedido)

    def _al_cambiar_pausa(self, pausado: bool) -> None:
        try:  # los ojos del EV3 también duermen en la pausa
            self.cuerpo.expresar("dormido" if pausado else "neutral")
        except Exception:
            pass
        self.celular.decir(frases.elegir("pausa" if pausado else "reanudar"))
        if pausado:
            self.activacion.cerrar()  # al volver, hay que decir su nombre otra vez
            self.registro("En pausa: el iPhone apagó la cámara y el micrófono.")
        else:
            self.registro("Fin de la pausa: el iPhone vuelve a ver y oír.")

    def _mostrar_emocion(self, emocion: str, segundos: float) -> None:
        """La cara (iPhone y EV3) muestra la emoción y vuelve sola a neutral después."""
        def poner(e: str) -> None:
            self.celular.emocion = e
            try:
                self.cuerpo.expresar(e)
            except Exception:
                pass

        if self._volver_a_neutral is not None:
            self._volver_a_neutral.cancel()
        poner(emocion)
        if emocion != "neutral":
            self._volver_a_neutral = threading.Timer(
                segundos, lambda: poner("neutral") if self.celular.emocion == emocion else None)
            self._volver_a_neutral.daemon = True
            self._volver_a_neutral.start()

    def _volver_a_esperar(self) -> None:
        """Quita "Entendiendo…" de la cara (si no está pensando otra cosa)."""
        self._actividad("pensando" if self._pensando else None)

    def _usando_herramienta(self, nombre: str) -> None:
        # Al moverse, la pantalla del EV3 ya muestra su propia flecha ("Avanzo 20 cm").
        self._actividad("pensando", QUE_ESTOY_HACIENDO.get(nombre, "Pensando"),
                        en_cuerpo=nombre not in ("avanzar", "girar"))

    def _actividad(self, estado: str | None, detalle: str = "", en_cuerpo: bool = True) -> None:
        """Lo que está haciendo: en la cara del iPhone y, si tiene, en la pantalla del cuerpo."""
        self.celular.poner_actividad(estado, detalle)
        if en_cuerpo and hasattr(self.cuerpo, "mostrar_actividad"):
            texto = ("Entendiendo..." if estado == "transcribiendo" else
                     f"{detalle or 'Pensando'}..." if estado == "pensando" else "")
            try:
                self.cuerpo.mostrar_actividad(texto)
            except Exception:
                pass  # una pantalla que falle no debe frenar la conversación

    def _parar(self) -> None:
        self.registro("¡Orden de parar!")
        if self.juegos is not None and self.juegos.detener(pantalla=False):
            self.registro("Se acabó el juego.")
        if self.explorador is not None and self.explorador.detener():
            self.registro("Dejo de explorar.")
        try:
            self.cuerpo.detener()
        except ErrorRobot as e:
            self.registro(f"No pude detener el cuerpo: {e}")
        if self.musica is not None and self.musica.actual is not None:
            self.musica.detener()  # "¡para!" también apaga la música
        if hasattr(self.celular, "poner_karaoke"):
            self.celular.poner_karaoke(0)
        self.celular.decir("Me detengo.")

    def _bucle_pensar(self) -> None:
        while True:
            item = self._pedidos.get()
            if item is None:
                return
            pedido, sin_nombre = item if isinstance(item, tuple) else (item, False)
            en_vivo = False
            self._respuesta_n += 1
            self._cortada = False
            self._dichas = []
            local = self.comandos.atender(pedido) if pedido else None
            if not pedido:  # solo dijo el nombre
                respuesta = frases.elegir("llamado")
            elif local is not None:  # un comando sencillo: sin Claude, sin gastar
                self.registro(f"Sin Claude: «{pedido}»")
                respuesta = local
            else:
                self._pensando = True
                self._actividad("pensando")
                inicio = time.monotonic()
                numero = self._respuesta_n
                dichas = self._dichas

                def al_frase(frase: str) -> None:
                    """Cada frase se dice apenas Claude la termina (si no lo interrumpieron)."""
                    if self._cortada or numero != self._respuesta_n:
                        return
                    emocion, limpio = separar_emocion(frase)
                    if emocion:
                        self._mostrar_emocion(emocion, 8)
                    if not limpio or es_ignorar(limpio):
                        return
                    if not dichas:
                        self._actividad(None)  # empieza a hablar: la cara deja de "pensar"
                    dichas.append(limpio)
                    self.celular.decir(limpio)

                nota, self._nota_interrupcion = self._nota_interrupcion, ""
                try:
                    respuesta = self._responder(nota + pedido, sin_nombre, al_frase)
                except Exception as e:
                    self.registro(f"Error del cerebro: {type(e).__name__}: {e}")
                    respuesta = explicar_error(e)
                finally:
                    self._pensando = False
                self.registro(f"Pensé {time.monotonic() - inicio:.1f} s")
                emocion, respuesta = separar_emocion(respuesta)
                if es_ignorar(respuesta):
                    self.registro("  (no era para mí: no respondo)")
                    self._actividad(None)
                    continue
                en_vivo = bool(dichas)
                if emocion and not en_vivo:
                    self._mostrar_emocion(emocion, 6 + len(respuesta) / CARACTERES_POR_SEGUNDO)
                gasto = getattr(self.cerebro, "gasto", None)
                if gasto is not None:
                    self.celular.gasto_hoy = gasto.hoy()["usd"]
            self._actividad(None)
            if respuesta:
                self.registro(f"Respondo: «{respuesta}»" + (" (en vivo)" if en_vivo else ""))
                if not en_vivo:  # en vivo ya se fue diciendo frase por frase
                    self._dichas = [respuesta]
                    self.celular.decir(respuesta)
            self.activacion.abrir(self.cfg.voz.ventana_conversacion_s
                                  + len(respuesta) / CARACTERES_POR_SEGUNDO)
