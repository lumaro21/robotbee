"""Cuidar el gasto: límite diario, aviso al 80 % y modelo automático."""
import tomllib
from datetime import date

from robot.cerebro import Cerebro
from robot.comandos import ComandosLocales, interpretar
from robot.config import ConfigBusqueda, guardar_valor
from robot.gasto import Gasto, dolares
from robot.modelos import es_sencilla


def gasto(tmp_path, limite=2.0):
    return Gasto(tmp_path / "gasto.json", hoy=lambda: date(2026, 11, 20), limite_usd=limite)


def test_avisa_una_sola_vez_al_pasar_del_80(tmp_path):
    g = gasto(tmp_path)
    g.sumar(1.0)
    assert g.aviso() is None
    g.sumar(0.7)  # 1,70 de 2: 85 %
    assert g.aviso() == "Ojo: hoy ya gasté 1,70 dólares de mi límite de 2,00 dólares."
    assert g.aviso() is None
    assert gasto(tmp_path).aviso() is None  # también tras reiniciar el programa
    assert not g.excedido()
    g.sumar(0.3)
    assert g.excedido()
    assert Gasto(tmp_path / "otro.json").excedido() is False  # sin límite, nunca


def test_dolares_en_palabras():
    assert dolares(1) == "1,00 dólar" and dolares(2.5) == "2,50 dólares"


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


def cerebro(tmp_path, limite=2.0, economico="claude-haiku-5-5"):
    cliente = Cliente()
    c = Cerebro(Servidor(), "Robot", cliente=cliente, registro=lambda *_: None,
                gasto=gasto(tmp_path, limite), busqueda=ConfigBusqueda(),
                modelo_economico=economico)
    return c, cliente


def test_al_llegar_al_limite_no_llama_a_claude(tmp_path):
    c, cliente = cerebro(tmp_path)
    c.gasto.sumar(2.0)
    r = c.responder("cuéntame algo")
    assert "límite del día" in r and "sube el límite" in r
    assert cliente.pedidos == []


def test_el_aviso_va_al_final_de_la_respuesta(tmp_path):
    c, _ = cerebro(tmp_path)
    c.gasto.sumar(1.8)
    assert c.responder("hola").endswith("de mi límite de 2,00 dólares.")
    assert c.responder("hola otra vez") == "Hola"


def test_lo_sencillo_lo_responde_el_economico_y_luego_sube_si_hace_falta(tmp_path):
    c, cliente = cerebro(tmp_path)
    c.responder("hola, ¿cómo estás?")
    p = cliente.pedidos[-1]
    assert p["model"] == "claude-haiku-5-5" and "fallbacks" not in p
    assert p["tools"][-1]["type"] == "web_search_20250305"  # la búsqueda que acepta Haiku
    c.responder("¿qué dice mi agenda de mañana?")  # la conversación se puso seria
    p = cliente.pedidos[-1]
    assert p["model"] == "claude-opus-5-5" and p["fallbacks"] == "default"
    assert p["tools"][-1]["type"] == "web_search_20260209"
    # sigue la misma conversación, con lo que ya se dijo
    assert p["messages"][0]["content"].endswith("hola, ¿cómo estás?")
    c.responder("gracias, eso es todo")
    assert cliente.pedidos[-1]["model"] == "claude-opus-5-5"  # no vuelve a bajar a medias


def test_una_conversacion_seria_empieza_con_el_principal(tmp_path):
    c, cliente = cerebro(tmp_path)
    c.responder("léeme el último correo de Ana")
    assert cliente.pedidos[-1]["model"] == "claude-opus-5-5"


def test_sin_modelo_automatico_siempre_el_principal(tmp_path):
    c, cliente = cerebro(tmp_path, economico=None)
    c.responder("hola")
    assert cliente.pedidos[-1]["model"] == "claude-opus-5-5"


def test_que_es_sencillo():
    for frase in ("hola", "¿cuál es la capital de Francia?", "cuéntame un chiste",
                  "¿cuántas patas tiene una araña?"):
        assert es_sencilla(frase), frase
    for frase in ("léeme mis correos", "¿qué ves?", "explícame la fotosíntesis",
                  "recuérdame comprar pan", "manda un whatsapp a Juan",
                  "uno dos tres cuatro cinco seis siete ocho nueve diez once doce trece catorce quince"):
        assert not es_sencilla(frase), frase


def test_subir_el_limite_por_voz(tmp_path):
    c, _ = cerebro(tmp_path)
    guardados = []
    comandos = ComandosLocales(cerebro=c, guardar_limite=guardados.append)
    assert interpretar("sube el límite a cinco dólares") == ("limite", 5)
    assert comandos.atender("sube el límite a cinco dólares") == \
        "Listo, mi límite del día ahora es 5,00 dólares, y lo dejo guardado."
    assert c.gasto.limite_usd == 5.0 and guardados == [5.0]
    c.gasto.sumar(0.5)
    assert comandos.atender("cuánto llevas gastado hoy") == \
        "Hoy llevo 0,50 dólares en 1 respuestas, de un límite de 5,00 dólares."


def test_guardar_valor_con_numeros(tmp_path):
    ruta = tmp_path / "robot.toml"
    ruta.write_text("[gasto]\nlimite_diario_usd = 3.0\n", encoding="utf-8")
    guardar_valor("gasto", "limite_diario_usd", 5.0, ruta)
    guardar_valor("gasto", "modelo_automatico", False, ruta)
    datos = tomllib.loads(ruta.read_text(encoding="utf-8"))
    assert datos["gasto"] == {"limite_diario_usd": 5.0, "modelo_automatico": False}
