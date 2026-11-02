"""Voces naturales del PC (Piper) y el envío del audio al iPhone."""
import io
import wave

import pytest

from robot.voz.voz_natural import ErrorVoz, VocesPC
from tests.test_celular import celular, pedir  # noqa: F401  (fixture del servidor del iPhone)


class ModeloFalso:
    def __init__(self):
        self.frases = []

    def synthesize_wav(self, texto, w):
        self.frases.append(texto)
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(22050)
        w.writeframes(b"\x00\x00" * 100)


@pytest.fixture
def voces(tmp_path):
    (tmp_path / "es_AR-daniela-high.onnx").write_bytes(b"x")
    modelo = ModeloFalso()
    cargados = []

    def cargar(ruta):
        cargados.append(ruta.name)
        return modelo

    v = VocesPC(tmp_path, cargar=cargar)
    v.modelo, v.cargados = modelo, cargados
    return v


def test_solo_ofrece_las_voces_descargadas(voces):
    assert voces.disponibles() == [{"id": "daniela", "nombre": "Daniela · Argentina"}]
    with pytest.raises(ErrorVoz, match="No tengo la voz"):
        voces.sintetizar("Hola", "claude")


def test_sintetiza_y_reutiliza_frases(voces):
    audio = voces.sintetizar("  Hola,   soy RobotBee. ", "daniela")
    assert audio[:4] == b"RIFF"
    with wave.open(io.BytesIO(audio)) as w:
        assert w.getframerate() == 22050
    voces.sintetizar("Hola, soy RobotBee.", "daniela")
    assert voces.modelo.frases == ["Hola, soy RobotBee."]  # la segunda vez no la vuelve a generar
    assert voces.cargados == ["es_AR-daniela-high.onnx"]  # el modelo se carga una sola vez
    with pytest.raises(ErrorVoz):
        voces.sintetizar("   ", "daniela")
    with pytest.raises(ErrorVoz, match="muy largo"):
        voces.sintetizar("a" * 700, "daniela")


def test_el_iphone_pide_el_audio_al_pc(celular, voces):  # noqa: F811
    assert pedir(celular, f"/tts?t={celular.token}&voz=daniela", "Hola".encode())[0] == 503
    celular.voces_pc = voces
    estado, audio = pedir(celular, f"/tts?t={celular.token}&voz=daniela", "Hola, ¿cómo estás?".encode())
    assert estado == 200 and audio[:4] == b"RIFF" and voces.modelo.frases == ["Hola, ¿cómo estás?"]
    assert pedir(celular, "/tts?t=malo&voz=daniela", b"Hola")[0] == 403
    assert pedir(celular, f"/tts?t={celular.token}&voz=nadie", b"Hola")[0] == 400
    import json
    _, cuerpo = pedir(celular, f"/pulso?t={celular.token}", b"")
    config = json.loads(cuerpo)
    assert config["voces_pc"] == [{"id": "daniela", "nombre": "Daniela · Argentina"}]
    assert config["voz_pc"] == "daniela"


def test_voz_real_de_piper():
    from robot.voz.voz_natural import CARPETA
    if not (CARPETA / "es_MX-claude-high.onnx").exists():
        pytest.skip("la voz no está descargada")
    audio = VocesPC().sintetizar("Hola.", "claude")
    with wave.open(io.BytesIO(audio)) as w:
        assert w.getnframes() / w.getframerate() > 0.3
