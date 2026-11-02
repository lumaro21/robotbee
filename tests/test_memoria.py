"""Memoria a largo plazo, búsqueda en internet y resumen del día (con un Claude falso)."""
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace as N

import anyio
import pytest
from mcp import Client

from robot.cerebro import Cerebro
from robot.config import ConfigBusqueda
from robot.cuerpo.simulado import CuerpoSimulado
from robot.google.herramientas import resumen_del_dia
from robot.memoria import ErrorMemoria, Memoria
from robot.servidor_mcp import crear_servidor


def test_recuerda_olvida_y_no_repite(tmp_path):
    m = Memoria(tmp_path / "memoria.json")
    a = m.recordar("Su mamá se llama Ana")
    m.recordar("Toma el café   sin azúcar")
    assert m.recordar("su mamá se llama ana") == {"guardado": True, "id": a["id"],
                                                    "ya_lo_sabia": True}
    assert Memoria(tmp_path / "memoria.json").texto() == \
        "[1] Su mamá se llama Ana\n[2] Toma el café sin azúcar"
    assert m.olvidar(1)["dato"] == "Su mamá se llama Ana"
    assert m.texto() == "[2] Toma el café sin azúcar"
    with pytest.raises(ErrorMemoria):
        m.olvidar(1)
    with pytest.raises(ErrorMemoria, match="largo"):
        m.recordar("x" * 400)


def test_herramientas_de_memoria(tmp_path):
    async def prueba():
        m = Memoria(tmp_path / "memoria.json")
        async with Client(crear_servidor(CuerpoSimulado(), memoria=m)) as c:
            r = await c.call_tool("recordar", {"dato": "Vive en Medellín"})
            assert r.structured_content["guardado"]
            r = await c.call_tool("ver_memoria", {})
            assert r.structured_content["memoria"][0]["dato"] == "Vive en Medellín"
            r = await c.call_tool("olvidar", {"id": 99})
            assert r.is_error
    anyio.run(prueba)


def fin(texto="Listo."):
    return N(stop_reason="end_turn", content=[N(type="text", text=texto)])


class ClaudeFalso:
    def __init__(self, respuestas):
        self.respuestas = list(respuestas)
        self.pedidos = []
        self.beta = N(messages=N(create=self._crear))

    def _crear(self, **kw):
        self.pedidos.append({**kw, "messages": list(kw["messages"])})
        return self.respuestas.pop(0)


def test_la_memoria_llega_al_empezar_cada_conversacion(tmp_path):
    m = Memoria(tmp_path / "memoria.json")
    m.recordar("Su mamá se llama Ana")
    claude = ClaudeFalso([fin(), fin(), fin()])
    c = Cerebro(crear_servidor(CuerpoSimulado(), memoria=m), "Robot", cliente=claude,
                registro=lambda *_: None, memoria=m, olvidar_tras_s=600)
    c.responder("hola")
    assert "[1] Su mamá se llama Ana" in claude.pedidos[0]["system"]
    assert "recordar()" in claude.pedidos[0]["system"]
    m.recordar("Vive en Medellín")
    c.responder("¿y qué más?")
    # En medio de la conversación el inicio no cambia (la caché y el historial siguen igual).
    assert claude.pedidos[1]["system"] == claude.pedidos[0]["system"]
    c.historial = []  # conversación nueva
    c.responder("hola otra vez")
    assert "[2] Vive en Medellín" in claude.pedidos[2]["system"]


def test_busqueda_en_internet_con_ubicacion_y_pausas(tmp_path):
    uso = N(input_tokens=100, output_tokens=40, cache_read_input_tokens=0,
            cache_creation_input_tokens=0, server_tool_use=N(web_search_requests=2))
    pausa = N(stop_reason="pause_turn", usage=uso, model="claude-opus-5-5",
              content=[N(type="server_tool_use", name="web_search", id="s1", input={})])
    final = N(stop_reason="end_turn", usage=uso, model="claude-opus-5-5",
              content=[N(type="text", text="Ganó Nacional"), N(type="text", text="dos a uno.")])
    claude = ClaudeFalso([pausa, final])
    lineas = []
    c = Cerebro(crear_servidor(CuerpoSimulado()), "Robot", cliente=claude, registro=lineas.append,
                busqueda=ConfigBusqueda(ciudad="Medellín"))
    assert c.responder("¿cómo quedó Nacional?") == "Ganó Nacional dos a uno."
    herramienta = [h for h in claude.pedidos[0]["tools"] if h["name"] == "web_search"][0]
    assert herramienta["type"] == "web_search_20260209" and herramienta["max_uses"] == 3
    # Sin país: el buscador no acepta "CO". Se lo decimos a Claude en palabras.
    assert herramienta["user_location"] == {"type": "approximate", "city": "Medellín",
                                            "timezone": "America/Bogota"}
    assert "web_search" in claude.pedidos[0]["system"]
    assert "vive en Medellín, Colombia" in claude.pedidos[0]["system"]
    # Tras la pausa se reenvía igual, sin agregar un mensaje de la persona.
    segundo = claude.pedidos[1]["messages"]
    assert [m["role"] for m in segundo] == ["user", "assistant"]
    linea = [x for x in lineas if "costo" in x][0]
    assert "4 búsquedas en internet" in linea


def test_resumen_del_dia_aunque_falle_una_parte():
    ahora = datetime(2026, 11, 2, 7, 0, tzinfo=timezone(timedelta(hours=-5)))
    pedidos = []

    def eventos(desde, hasta):
        pedidos.append((desde, hasta))
        return [{"titulo": "Médico", "inicio": "2026-11-02T10:00:00-05:00"}]

    def correos(consulta, maximo):
        raise RuntimeError("Gmail no responde")

    cuenta = N(eventos=eventos, pendientes=lambda: [{"titulo": f"t{i}"} for i in range(15)],
               buscar_correos=correos)
    r = resumen_del_dia(cuenta, ahora)
    assert pedidos == [("2026-11-02T00:00:00-05:00", "2026-11-03T00:00:00-05:00")]
    assert r["agenda_de_hoy"][0]["titulo"] == "Médico"
    assert len(r["pendientes"]) == 10
    assert r["correos_sin_leer"] == {"error": "Gmail no responde"}
