"""Voz de ElevenLabs con respaldo automático (sin llamar a ElevenLabs de verdad)."""
import json
import wave
import io

import pytest

from robot.voz.elevenlabs import ElevenLabs, PREFIJO, REINTENTAR_S, SinCreditos, VocesMixtas, a_wav
from robot.voz.voz_natural import ErrorVoz


class Piper:
    def __init__(self):
        self.dichas = []

    def disponibles(self):
        return [{"id": "daniela", "nombre": "Daniela · Argentina"}]

    def sintetizar(self, texto, voz):
        self.dichas.append((voz, texto))
        return b"WAV-PIPER"

    def precargar(self, voz):
        pass


class ApiFalsa:
    """Responde como ElevenLabs: voces, audio, o "se acabaron los créditos"."""
    def __init__(self):
        self.creditos = 100
        self.pedidos = []
        self.caida = False

    def __call__(self, metodo, ruta, datos=None, timeout_s=20):
        self.pedidos.append((metodo, ruta, datos))
        if self.caida:
            raise ErrorVoz("No pude hablar con ElevenLabs: sin internet")
        if ruta == "/voices":
            return 200, json.dumps({"voices": [{"voice_id": "abc", "name": "Valentina"}]}).encode()
        if len(datos["text"]) > self.creditos:
            return 401, json.dumps({"detail": {"status": "quota_exceeded",
                                               "message": "This request exceeds your quota"}}).encode()
        self.creditos -= len(datos["text"])
        return 200, b"\x00\x01" * 100


@pytest.fixture
def voces(tmp_path):
    api, piper, registro = ApiFalsa(), Piper(), []
    v = VocesMixtas(piper, ElevenLabs("clave", pedir=api), respaldo="daniela",
                    registro=registro.append, carpeta=tmp_path / "guardadas")
    v.cargar_voces()
    return v, api, piper, registro


def test_lista_las_voces_de_la_cuenta_junto_a_las_del_pc(voces):
    v, *_ = voces
    assert v.disponibles() == [{"id": "eleven:abc", "nombre": "ElevenLabs · Valentina"},
                               {"id": "daniela", "nombre": "Daniela · Argentina"}]


def test_habla_con_elevenlabs_y_no_gasta_dos_veces_la_misma_frase(voces):
    v, api, piper, _ = voces
    audio = v.sintetizar("¿Sí? Dime.", "eleven:abc")
    with wave.open(io.BytesIO(audio)) as w:
        assert w.getframerate() == 22050 and w.getnchannels() == 1
    pedidos = len(api.pedidos)
    assert v.sintetizar("¿Sí?   Dime.", "eleven:abc") == audio  # guardada: no llama otra vez
    assert len(api.pedidos) == pedidos
    metodo, ruta, datos = api.pedidos[-1]
    assert ruta.startswith("/text-to-speech/abc?output_format=pcm_22050")
    assert datos == {"text": "¿Sí? Dime.", "model_id": "eleven_flash_v2_5"}
    assert piper.dichas == []


def test_sin_creditos_pasa_sola_a_daniela_y_lo_avisa(voces):
    v, api, piper, registro = voces
    api.creditos = 5
    assert v.sintetizar("Hola, ¿cómo estás hoy?", "eleven:abc") == b"WAV-PIPER"
    assert piper.dichas == [("daniela", "Hola, ¿cómo estás hoy?")]
    assert v.estado()["sin_creditos"] and "créditos" in v.estado()["motivo"]
    assert registro == ["ElevenLabs: Se acabaron los créditos de ElevenLabs. Sigo con la voz daniela."]
    pedidos = len(api.pedidos)
    v.sintetizar("Otra frase", "eleven:abc")  # no insiste: ni gasta tiempo ni avisa de nuevo
    assert len(api.pedidos) == pedidos and len(registro) == 1


def test_vuelve_a_probar_al_rato_por_si_hay_creditos(voces):
    v, api, piper, registro = voces
    ahora = [0.0]
    v._reloj = lambda: ahora[0]
    api.creditos = 0
    v.sintetizar("Hola", "eleven:abc")
    api.creditos = 1000  # se renovó el mes
    ahora[0] = REINTENTAR_S + 1
    assert v.sintetizar("Hola de nuevo", "eleven:abc") != b"WAV-PIPER"
    assert not v.estado()["sin_creditos"] and registro[-1] == "ElevenLabs: volvió a funcionar."


def test_sin_cambiar_sola_avisa_el_error(voces):
    v, api, *_ = voces
    v.cambiar_solo = False
    api.creditos = 0
    with pytest.raises(ErrorVoz, match="no disponible"):
        v.sintetizar("Hola", "eleven:abc")


def test_un_problema_pasajero_no_la_apaga(voces):
    v, api, piper, _ = voces
    api.caida = True
    assert v.sintetizar("Hola", "eleven:abc") == b"WAV-PIPER"
    assert not v.estado()["sin_creditos"]  # la próxima frase vuelve a intentar con ElevenLabs
    api.caida = False
    assert v.sintetizar("Chao", "eleven:abc") != b"WAV-PIPER"


def test_las_voces_del_pc_siguen_igual(voces):
    v, api, piper, _ = voces
    pedidos = len(api.pedidos)
    assert v.sintetizar("Hola", "daniela") == b"WAV-PIPER"
    assert len(api.pedidos) == pedidos


def test_clave_mala():
    def api(metodo, ruta, datos=None, timeout_s=20):
        return 401, json.dumps({"detail": {"status": "invalid_api_key", "message": "Invalid"}}).encode()

    v = VocesMixtas(Piper(), ElevenLabs("mala", pedir=api), registro=lambda *_: None)
    v.cargar_voces()
    assert v.estado()["sin_creditos"] and "clave" in v.estado()["motivo"]
    assert v.sintetizar("Hola", "eleven:x") == b"WAV-PIPER"


def test_sin_permiso_de_listar_igual_habla_con_la_voz_puesta_a_mano():
    def api(metodo, ruta, datos=None, timeout_s=20):
        if ruta == "/voices":
            return 401, json.dumps({"detail": {"status": "missing_permissions", "message":
                "The API key you used is missing the permission voices_read to execute this "
                "operation."}}).encode()
        return 200, b"\x00\x00" * 50

    registro = []
    v = VocesMixtas(Piper(), ElevenLabs("clave", pedir=api), registro=registro.append,
                    voces_extra=[{"id": "xyz", "nombre": "Valentina"}])
    v.cargar_voces()
    assert not v.estado()["sin_creditos"]  # no la apaga: solo no puede listar
    assert "Voices: Read" in registro[0]
    assert v.disponibles()[0] == {"id": "eleven:xyz", "nombre": "ElevenLabs · Valentina"}
    assert v.sintetizar("Hola", "eleven:xyz") != b"WAV-PIPER"


def test_a_wav():
    with wave.open(io.BytesIO(a_wav(b"\x00\x00" * 10))) as w:
        assert w.getnframes() == 10 and w.getsampwidth() == 2


def test_el_engranaje_cambia_el_ajuste(tmp_path):
    """La página del iPhone manda /ajustes y el PC lo aplica."""
    from robot.celular.servidor import Celular
    from robot.config import ConfigCelular
    recibidos = []
    c = Celular(ConfigCelular(), nombre="Robot", https=False, host="127.0.0.1")
    c.al_ajustar = recibidos.append
    import urllib.request
    url = c.iniciar()
    token = url.split("t=")[1]
    puerto = url.split(":")[2].split("/")[0]
    pedido = urllib.request.Request(f"http://127.0.0.1:{puerto}/ajustes?t={token}",
                                    data=json.dumps({"cambiar_solo": False}).encode(),
                                    method="POST", headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(pedido, timeout=5) as r:
            assert r.status == 200
    finally:
        c.detener()
    assert recibidos == [{"cambiar_solo": False}]
