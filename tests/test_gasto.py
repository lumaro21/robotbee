"""Cuánto cuesta cada respuesta de Claude y cuánto va del día."""
from datetime import date
from types import SimpleNamespace as N

import pytest

from robot.cerebro import Cerebro
from robot.cuerpo.simulado import CuerpoSimulado
from robot.gasto import Gasto, costo
from robot.servidor_mcp import crear_servidor


def uso(entrada=0, salida=0, de_cache=0, a_cache=0):
    return N(input_tokens=entrada, output_tokens=salida, cache_read_input_tokens=de_cache,
             cache_creation_input_tokens=a_cache)


def test_costo_con_los_precios_de_opus_5_5():
    # $4 entrada, $20 salida, $0.20 leer de la caché, $5 escribir en ella (por millón)
    assert costo("claude-opus-5-5", uso(entrada=1_000_000)) == pytest.approx(4.0)
    assert costo("claude-opus-5-5", uso(salida=1000)) == pytest.approx(0.02)
    assert costo("claude-opus-5-5", uso(de_cache=10_000, a_cache=2000, entrada=50, salida=60)) \
        == pytest.approx((10_000 * 0.2 + 2000 * 5 + 50 * 4 + 60 * 20) / 1e6)
    assert costo("un-modelo-raro", uso(salida=1000)) == pytest.approx(0.02)  # como Opus 5.5
    assert costo("claude-opus-5-5", None) == 0


def test_suma_por_dia_y_lo_recuerda(tmp_path):
    archivo = tmp_path / "gasto.json"
    dia = [date(2026, 11, 1)]
    g = Gasto(archivo, hoy=lambda: dia[0])
    g.sumar(0.01)
    assert g.sumar(0.02) == {"usd": 0.03, "respuestas": 2}
    assert Gasto(archivo, hoy=lambda: dia[0]).hoy() == {"usd": 0.03, "respuestas": 2,
                                                         "limite_usd": 0.0}
    dia[0] = date(2026, 11, 2)
    assert g.hoy()["usd"] == 0.0 and g.hoy()["respuestas"] == 0  # día nuevo, cuenta nueva


def test_un_archivo_danado_no_tumba_al_robot(tmp_path):
    archivo = tmp_path / "gasto.json"
    archivo.write_text("{esto no es json", encoding="utf-8")
    assert Gasto(archivo).hoy() == {"usd": 0.0, "respuestas": 0, "limite_usd": 0.0}


def test_el_cerebro_anota_cada_respuesta(tmp_path):
    respuestas = [
        N(stop_reason="tool_use", model="claude-opus-5-5", usage=uso(entrada=100, salida=50,
                                                                     de_cache=9000),
          content=[N(type="tool_use", name="estado", input={}, id="t1")]),
        N(stop_reason="end_turn", model="claude-opus-5-5", usage=uso(entrada=200, salida=20,
                                                                     de_cache=9100),
          content=[N(type="text", text="Estoy bien.")]),
    ]
    claude = N(beta=N(messages=N(create=lambda **kw: respuestas.pop(0))))
    lineas = []
    g = Gasto(tmp_path / "gasto.json")
    c = Cerebro(crear_servidor(CuerpoSimulado()), "Robot", cliente=claude,
                registro=lineas.append, gasto=g)
    assert c.responder("¿cómo estás?") == "Estoy bien."
    esperado = (300 * 4 + 70 * 20 + 18_100 * 0.2) / 1e6
    assert g.hoy()["usd"] == pytest.approx(esperado, abs=1e-6) and g.hoy()["respuestas"] == 1
    linea = [x for x in lineas if "costo" in x][0]
    assert "2 llamadas" in linea and "18.1k de la caché" in linea and "hoy: $0.01" in linea
