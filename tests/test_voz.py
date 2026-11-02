import io
import wave

import numpy as np

from robot.voz.activacion import Activacion, es_orden_de_parar
from robot.voz.transcriptor import es_alucinacion, leer_wav


def wav(muestras: np.ndarray, frecuencia: int) -> bytes:
    salida = io.BytesIO()
    with wave.open(salida, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(frecuencia)
        w.writeframes((muestras * 32767).astype("<i2").tobytes())
    return salida.getvalue()


def test_leer_wav_baja_a_16khz():
    tono = np.sin(np.linspace(0, 2 * np.pi * 440, 48000)).astype(np.float32) * 0.5
    audio = leer_wav(wav(tono, 48000))
    assert len(audio) == 16000 and audio.dtype == np.float32
    assert 0.45 < np.abs(audio).max() <= 0.51


def test_alucinaciones_tipicas_de_whisper():
    assert es_alucinacion("Subtítulos realizados por la comunidad de Amara.org")
    assert es_alucinacion("...")
    assert not es_alucinacion("pon música por favor")
    assert not es_alucinacion("¿qué ves delante de ti?")


def test_nombre_al_principio_activa_y_se_quita():
    a = Activacion("Robot")
    assert a.revisar("Oye Robot, ¿qué ves?", ahora=0) == "¿qué ves?"
    assert a.revisar("robot avanza un poco", ahora=0) == "avanza un poco"
    assert a.revisar("Hola, Robot.", ahora=0) == ""  # solo lo llamaron


def test_tolera_errores_de_transcripcion_en_el_nombre():
    a = Activacion("Robi")
    assert a.revisar("Oye Robbie, gira a la derecha", ahora=0) == "gira a la derecha"
    a = Activacion("Robot")
    assert a.revisar("Oye, Robald, ¿qué ves?", ahora=0) == "¿qué ves?"  # error real de Whisper
    assert a.revisar("¿Robaste la galleta?", ahora=0) is None


def test_limpia_repeticiones_de_whisper():
    from robot.voz.transcriptor import limpiar_repeticiones
    assert limpiar_repeticiones("¿Qué ves? ¿Qué ves? ¿Qué ves? ¿Qué ves") == "¿Qué ves?"
    assert limpiar_repeticiones("hola hola hola hola amigo") == "hola amigo"
    assert limpiar_repeticiones("Avanza. Gira a la derecha.") == "Avanza. Gira a la derecha."


def test_hey_robotbee_aunque_whisper_lo_parta():
    a = Activacion("RobotBee")
    assert a.revisar("Hey RobotBee, ¿qué hora es?", ahora=0) == "¿qué hora es?"
    assert a.revisar("Hey, Robot B, ¿qué hora es?", ahora=0) == "¿qué hora es?"
    assert a.revisar("Hey robot bee qué tengo hoy", ahora=0) == "qué tengo hoy"
    assert a.revisar("Ey Robotbi, avanza", ahora=0) == "avanza"
    assert a.revisar("Oye robot vi, mira", ahora=0) == "mira"
    assert a.revisar("Hey RobotBee.", ahora=0) == ""  # solo lo llamaron
    assert a.revisar("hey qué hay de comer", ahora=0) is None


def test_nombres_de_dos_palabras():
    a = Activacion("Don Tornillo")
    assert a.revisar("oye don tornillo, ven acá", ahora=0) == "ven acá"


def test_sin_nombre_no_se_activa_salvo_en_conversacion_o_forzado():
    a = Activacion("Robot", ventana_s=20)
    assert a.revisar("¿qué hay de comer hoy?", ahora=0) is None
    assert a.revisar("¿qué hay de comer hoy?", forzado=True, ahora=0) == "¿qué hay de comer hoy?"
    a.abrir(ahora=100)
    assert a.revisar("¿y mañana?", ahora=110) == "¿y mañana?"
    assert a.revisar("¿y mañana?", ahora=130) is None


def test_la_ventana_se_mide_desde_que_hablaste():
    a = Activacion("Robot", ventana_s=30)
    a.abrir(ahora=100)
    # Dicho a los 128 s pero transcrito a los 133 s: vale, porque se mide desde que llegó.
    assert a.revisar("sí", ahora=128) == "sí"
    assert a.revisar("sí", ahora=133) is None


def test_orden_de_parar():
    assert es_orden_de_parar("¡Para!")
    assert es_orden_de_parar("alto ahí")
    assert es_orden_de_parar("Stop.")
    assert not es_orden_de_parar("para qué sirve esto que tienes aquí")
    assert not es_orden_de_parar("hola")


def test_whisper_usa_la_tarjeta_y_si_falla_vuelve_al_procesador(monkeypatch):
    import faster_whisper
    from robot.voz.transcriptor import Transcriptor
    creados = []

    class ModeloFalso:
        def __init__(self, nombre, device, compute_type, download_root):
            creados.append(device)
            if device == "cuda" and falla[0]:
                raise RuntimeError("Library cublas64_12.dll is not found")

        def transcribe(self, audio, **kw):
            return iter([]), None

    monkeypatch.setattr(faster_whisper, "WhisperModel", ModeloFalso)
    falla = [False]
    t = Transcriptor("small")
    t.cargar()
    assert t.dispositivo == "cuda" and creados == ["cuda"]
    falla[0], creados[:] = True, []
    t = Transcriptor("small")
    t.cargar()
    assert t.dispositivo == "cpu" and creados == ["cuda", "cpu"] and "cublas" in t.motivo_cpu
    creados[:] = []
    t = Transcriptor("small", dispositivo="cpu")
    t.cargar()
    assert creados == ["cpu"]
