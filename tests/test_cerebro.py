"""Prueba el cerebro con un Claude falso (sin gastar API) y el simulador como cuerpo."""
from types import SimpleNamespace as N

import pytest

from robot.cerebro import Cerebro
from robot.cuerpo.simulado import CuerpoSimulado
from robot.servidor_mcp import crear_servidor


def texto(t):
    return N(type="text", text=t)


def herramienta(nombre, entrada, id_="t1"):
    return N(type="tool_use", name=nombre, input=entrada, id=id_)


class ClaudeFalso:
    """Devuelve respuestas preparadas y guarda lo que le mandan."""

    def __init__(self, respuestas):
        self.respuestas = list(respuestas)
        self.pedidos = []
        self.beta = N(messages=N(create=self._crear))

    def _crear(self, **kwargs):
        self.pedidos.append({**kwargs, "messages": list(kwargs["messages"])})
        r = self.respuestas.pop(0)
        if isinstance(r, Exception):
            raise r
        return r


def cerebro_con(respuestas, cuerpo=None):
    cuerpo = cuerpo or CuerpoSimulado()
    claude = ClaudeFalso(respuestas)
    c = Cerebro(crear_servidor(cuerpo), "Robot", cliente=claude, registro=lambda *_: None)
    return c, claude, cuerpo


def test_respuesta_simple_y_parametros_del_pedido():
    c, claude, _ = cerebro_con([N(stop_reason="end_turn", content=[texto("¡Hola! ¿Cómo estás?")])])
    assert c.responder("hola") == "¡Hola! ¿Cómo estás?"
    pedido = claude.pedidos[0]
    assert pedido["model"] == "claude-opus-5-5"
    assert pedido["fallbacks"] == "default" and "server-side-fallback-2026-07-01" in pedido["betas"]
    assert pedido["output_config"] == {"effort": "low"}
    assert {"avanzar", "girar", "expresar"} <= {h["name"] for h in pedido["tools"]}
    assert "Robot" in pedido["system"]


def test_usa_las_herramientas_del_cuerpo():
    c, claude, cuerpo = cerebro_con([
        N(stop_reason="tool_use", content=[texto("Voy."), herramienta("avanzar", {"cm": 30})]),
        N(stop_reason="end_turn", content=[texto("Listo, avancé 30 centímetros.")]),
    ])
    assert c.responder("avanza un poco") == "Listo, avancé 30 centímetros."
    assert cuerpo.pose()["x_cm"] == 80.0
    resultado = claude.pedidos[1]["messages"][-1]["content"][0]
    assert resultado["type"] == "tool_result" and resultado["tool_use_id"] == "t1"
    assert not resultado["is_error"] and "completado" in resultado["content"][0]["text"]


def test_un_error_de_herramienta_vuelve_como_error():
    c, claude, _ = cerebro_con([
        N(stop_reason="tool_use", content=[herramienta("avanzar", {"cm": 999})]),
        N(stop_reason="end_turn", content=[texto("No puedo ir tan lejos de una vez.")]),
    ])
    c.responder("avanza diez metros")
    resultado = claude.pedidos[1]["messages"][-1]["content"][0]
    assert resultado["is_error"] and "Máximo" in resultado["content"]


def test_el_historial_solo_crece():
    c, claude, _ = cerebro_con([
        N(stop_reason="end_turn", content=[texto("Hola.")]),
        N(stop_reason="end_turn", content=[texto("Me llamo Robot.")]),
    ])
    c.responder("hola")
    c.responder("¿cómo te llamas?")
    primero, segundo = claude.pedidos[0]["messages"], claude.pedidos[1]["messages"]
    assert segundo[:len(primero)] == primero and len(segundo) == 3


def test_explica_los_errores_de_la_api_en_voz_alta():
    import anthropic
    import httpx2

    from robot.cerebro import explicar_error

    pedido = httpx2.Request("POST", "https://api.anthropic.com/v1/messages")

    def error(clase, codigo, mensaje):
        return clase(mensaje, response=httpx2.Response(codigo, request=pedido), body=None)

    sin_saldo = error(anthropic.BadRequestError, 400, "Your credit balance is too low to access")
    assert "sin saldo" in explicar_error(sin_saldo)
    assert "clave" in explicar_error(error(anthropic.AuthenticationError, 401, "invalid x-api-key"))
    assert "internet" in explicar_error(anthropic.APIConnectionError(request=pedido))
    assert "enredó" in explicar_error(ValueError("otra cosa"))


def test_negativa_y_error_de_red():
    c, _, _ = cerebro_con([N(stop_reason="refusal", content=[])])
    assert c.responder("algo raro") == "Prefiero no hacer eso."
    c, _, _ = cerebro_con([RuntimeError("sin internet")])
    with pytest.raises(RuntimeError):
        c.responder("hola")
    assert c.historial == []  # empieza de cero la próxima vez
