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
from robot.cerebro import explicar_error, separar_emocion
from robot.comandos import ComandosLocales
from robot.config import RAIZ, Config
from robot.cuerpo.base import ErrorRobot
from robot.voz.activacion import Activacion, es_orden_de_parar

CARACTERES_POR_SEGUNDO = 14  # para estimar cuánto tarda en decir una frase
CARPETA_AUDIOS = RAIZ / "datos" / "audios"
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
                 musica=None, recordatorios=None, explorador=None) -> None:
        self.cfg = cfg
        self.recordatorios = recordatorios
        self.explorador = explorador  # robot.explorar.Explorador: "¡para!" también lo detiene
        # Música, volumen, hora, fecha, explorar, "gracias": los atiende el PC sin Claude (gratis)
        self.comandos = ComandosLocales(musica, explorador=explorador, cerebro=cerebro)
        self._volver_a_neutral: threading.Timer | None = None
        self.cuerpo = cuerpo
        self.musica = musica
        self.celular = celular
        self.transcriptor = transcriptor
        self.cerebro = cerebro
        self.registro = registro
        self.activacion = Activacion(cfg.nombre, cfg.voz.ventana_conversacion_s)
        self._audios: queue.Queue = queue.Queue(maxsize=3)
        self._pedidos: queue.Queue = queue.Queue()
        self._hilos: list[threading.Thread] = []
        self._contador_audios = 0
        self._pensando = False

    def iniciar(self) -> None:
        self.celular.al_recibir_voz = self.recibir
        self.celular.al_cambiar_pausa = self._al_cambiar_pausa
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
            if getattr(self.celular, "pausado", False):
                self.registro("  (en pausa: no le respondo)")
                self._volver_a_esperar()
                continue
            # La ventana de conversación se mide desde que la persona habló: si Whisper tarda,
            # un "sí" dicho a tiempo no se pierde.
            pedido = self.activacion.revisar(texto, forzado, ahora=llego)
            if pedido is None:
                self._volver_a_esperar()
                continue
            self.celular.mostrar_oido(texto)  # la cara muestra lo que entendió
            self._actividad("pensando")
            self.activacion.abrir()
            self._pedidos.put(pedido)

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
        if self.explorador is not None and self.explorador.detener():
            self.registro("Dejo de explorar.")
        try:
            self.cuerpo.detener()
        except ErrorRobot as e:
            self.registro(f"No pude detener el cuerpo: {e}")
        if self.musica is not None and self.musica.actual is not None:
            self.musica.detener()  # "¡para!" también apaga la música
        self.celular.decir("Me detengo.")

    def _bucle_pensar(self) -> None:
        while True:
            pedido = self._pedidos.get()
            if pedido is None:
                return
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
                try:
                    respuesta = self.cerebro.responder(pedido)
                except Exception as e:
                    self.registro(f"Error del cerebro: {type(e).__name__}: {e}")
                    respuesta = explicar_error(e)
                finally:
                    self._pensando = False
                self.registro(f"Pensé {time.monotonic() - inicio:.1f} s")
                emocion, respuesta = separar_emocion(respuesta)
                if emocion:
                    self._mostrar_emocion(emocion, 6 + len(respuesta) / CARACTERES_POR_SEGUNDO)
                gasto = getattr(self.cerebro, "gasto", None)
                if gasto is not None:
                    self.celular.gasto_hoy = gasto.hoy()["usd"]
            self._actividad(None)
            if respuesta:
                self.registro(f"Respondo: «{respuesta}»")
                self.celular.decir(respuesta)
            self.activacion.abrir(self.cfg.voz.ventana_conversacion_s
                                  + len(respuesta) / CARACTERES_POR_SEGUNDO)
