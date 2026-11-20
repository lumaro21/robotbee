"""Cambiar el modelo de Claude por voz, y que quede guardado en robot.toml."""
import tomllib

import pytest

from robot import modelos
from robot.cerebro import Cerebro
from robot.comandos import ComandosLocales, interpretar
from robot.config import ConfigBusqueda, guardar_valor


@pytest.mark.parametrize("frase, modelo", [
    ("cambia a Sonnet", "claude-sonnet-5-5"),
    ("Usa Haiku.", "claude-haiku-5-5"),
    ("ponte en modo opus", "claude-opus-5-5"),
    ("cambia el modelo a Claude Fable 5.2", "claude-fable-5-2"),
    ("pásate a soneto", "claude-sonnet-5-5"),  # como lo puede transcribir Whisper
    ("usa jaiku", "claude-haiku-5-5"),
    ("cambia tu cerebro a sonnet cinco punto cinco", "claude-sonnet-5-5"),
    ("usa el más barato", "claude-haiku-5-5"),
    ("usa el modelo más inteligente", "claude-fable-5-2"),
])
def test_entiende_a_que_modelo_cambiar(frase, modelo):
    assert interpretar(frase) == ("cambiar_modelo", modelo)


@pytest.mark.parametrize("frase", ["¿Qué modelo usas?", "cuál es tu modelo",
                                   "con qué modelo piensas"])
def test_entiende_la_pregunta(frase):
    assert interpretar(frase) == ("consultar_modelo", None)


@pytest.mark.parametrize("frase", ["usa la calculadora", "pon música de Soda Stereo",
                                   "cambia la canción", "usa sonnet para escribir un poema"])
def test_no_confunde_otras_ordenes(frase):
    assert (interpretar(frase) or ("", None))[0] != "cambiar_modelo"


class CerebroFalso:
    def __init__(self, modelo="claude-opus-5-5"):
        self.modelo = modelo

    def cambiar_modelo(self, modelo):
        self.modelo = modelo


def test_cambia_guarda_y_responde():
    cerebro, guardados = CerebroFalso(), []
    comandos = ComandosLocales(cerebro=cerebro, guardar_modelo=guardados.append)
    r = comandos.atender("cambia a Sonnet")
    assert cerebro.modelo == "claude-sonnet-5-5" and guardados == ["claude-sonnet-5-5"]
    assert r.startswith("Listo, ahora pienso con Claude Sonnet 5.5, y lo dejo así por defecto")
    assert comandos.atender("usa sonnet") == "Ya estoy pensando con Claude Sonnet 5.5."
    assert comandos.atender("qué modelo usas") == "Pienso con Claude Sonnet 5.5."


def test_si_no_puede_guardar_igual_cambia_y_lo_dice():
    def falla(_):
        raise OSError("sin permiso")

    cerebro = CerebroFalso()
    r = ComandosLocales(cerebro=cerebro, guardar_modelo=falla).atender("usa haiku")
    assert cerebro.modelo == "claude-haiku-5-5" and "no pude guardarlo" in r


def test_sin_clave_de_anthropic_lo_explica():
    class Eco:
        def responder(self, texto):
            return texto

    assert "clave de Anthropic" in ComandosLocales(cerebro=Eco()).atender("usa haiku")
    assert ComandosLocales().atender("usa haiku") is None  # sin cerebro: no lo atiende


def test_guardar_valor_cambia_solo_esa_linea(tmp_path):
    ruta = tmp_path / "robot.toml"
    ruta.write_text('nombre = "RobotBee"\n\n[voz]\n# Comentario que se queda\n'
                    'modelo_claude = "claude-opus-5-5"  # el de siempre\nesfuerzo = "low"\n\n'
                    '[musica]\nnavegador = "chrome"\n', encoding="utf-8")
    guardar_valor("voz", "modelo_claude", "claude-haiku-5-5", ruta)
    texto = ruta.read_text(encoding="utf-8")
    assert '# Comentario que se queda' in texto
    assert 'modelo_claude = "claude-haiku-5-5"  # el de siempre' in texto
    datos = tomllib.loads(texto)
    assert datos["voz"] == {"modelo_claude": "claude-haiku-5-5", "esfuerzo": "low"}
    assert datos["musica"] == {"navegador": "chrome"}


def test_guardar_valor_agrega_lo_que_falta(tmp_path):
    ruta = tmp_path / "robot.toml"
    ruta.write_text('[voz]\nesfuerzo = "low"\n\n[musica]\nnavegador = "chrome"\n',
                    encoding="utf-8")
    guardar_valor("voz", "modelo_claude", "claude-sonnet-5-5", ruta)
    guardar_valor("nueva", "clave", "valor", ruta)
    datos = tomllib.loads(ruta.read_text(encoding="utf-8"))
    assert datos["voz"]["modelo_claude"] == "claude-sonnet-5-5"
    assert datos["musica"] == {"navegador": "chrome"} and datos["nueva"] == {"clave": "valor"}


class Servidor:
    async def list_tools(self):
        return []


class Bloque:
    type, text = "text", "Hola"


class Respuesta:
    content, stop_reason, model, usage = [Bloque()], "end_turn", "x", None


class Cliente:
    def __init__(self):
        self.pedidos = []
        self.beta = self
        self.messages = self

    def create(self, **pedido):
        self.pedidos.append(pedido)
        return Respuesta()


def test_el_cerebro_usa_lo_que_acepta_cada_modelo():
    cliente = Cliente()
    c = Cerebro(Servidor(), "Robot", cliente=cliente, registro=lambda *_: None,
                busqueda=ConfigBusqueda())
    c.responder("hola")
    assert cliente.pedidos[-1]["fallbacks"] == "default"
    assert c.herramientas[-1]["type"] == "web_search_20260209"

    c.cambiar_modelo("claude-haiku-5-5")
    assert c.historial == []  # conversación nueva
    c.responder("hola")
    pedido = cliente.pedidos[-1]
    assert pedido["model"] == "claude-haiku-5-5"
    assert "fallbacks" not in pedido and "betas" not in pedido  # Haiku no tiene respaldo
    assert pedido["tools"][-1]["type"] == "web_search_20250305"  # Haiku: búsqueda básica

    with pytest.raises(ValueError):
        c.cambiar_modelo("gpt-9")


def test_todos_los_modelos_tienen_precio():
    from robot.gasto import PRECIOS
    assert set(modelos.MODELOS) <= set(PRECIOS)
