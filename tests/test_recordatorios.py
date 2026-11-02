"""Recordatorios y alarmas con un reloj falso (no hay que esperar de verdad)."""
from datetime import datetime, timedelta, timezone

import anyio
import pytest
from mcp import Client

from robot.cuerpo.simulado import CuerpoSimulado
from robot.recordatorios import ErrorRecordatorio, Recordatorios
from robot.servidor_mcp import crear_servidor

ZONA = timezone(timedelta(hours=-5))  # Colombia
INICIO = datetime(2026, 11, 2, 8, 0, tzinfo=ZONA)  # lunes


def armar(tmp_path, ahora=INICIO):
    reloj = [ahora]
    dichos, pedidos, sonados = [], [], []
    r = Recordatorios(tmp_path / "recordatorios.json", decir=dichos.append,
                      registro=lambda *_: None, reloj=lambda: reloj[0])
    r.al_pedir = pedidos.append
    r.al_sonar = lambda: sonados.append(True)

    def avanzar(**cuanto):
        reloj[0] += timedelta(**cuanto)
        return r.revisar()

    return r, avanzar, dichos, pedidos, sonados


def test_avisa_a_la_hora_y_se_borra(tmp_path):
    r, avanzar, dichos, pedidos, sonados = armar(tmp_path)
    c = r.crear("Saca la ropa de la lavadora", "2026-11-02T08:20")
    assert c["creado"] and c["cuando"] == "lunes 2 de noviembre a las 08:20"
    assert 0 < avanzar(minutes=10) <= 30
    assert dichos == []
    avanzar(minutes=10)
    assert dichos == ["Saca la ropa de la lavadora"] and sonados == [True] and pedidos == []
    assert r.lista() == []
    avanzar(minutes=10)
    assert len(dichos) == 1  # una sola vez


def test_no_acepta_horas_pasadas_ni_vacios(tmp_path):
    r, *_ = armar(tmp_path)
    with pytest.raises(ErrorRecordatorio, match="ya pasó"):
        r.crear("Tarde", "2026-11-02T07:00")
    with pytest.raises(ErrorRecordatorio, match="Falta"):
        r.crear("  ", "2026-11-02T09:00")
    with pytest.raises(ErrorRecordatorio, match="inválida"):
        r.crear("Hola", "mañana a las 6")


def test_diario_y_entre_semana(tmp_path):
    r, avanzar, dichos, *_ = armar(tmp_path)
    r.crear("Toma la pastilla", "2026-11-02T09:00", repetir="diario")
    r.crear("A trabajar", "2026-11-02T07:00", repetir="entre_semana")  # hoy ya pasó: mañana
    proximas = {x["texto"]: x["cuando"] for x in r.lista()}
    assert proximas["A trabajar"] == "martes 3 de noviembre a las 07:00"
    avanzar(hours=1)
    assert dichos == ["Toma la pastilla"]
    assert {x["texto"]: x["cuando"] for x in r.lista()}["Toma la pastilla"] == \
        "martes 3 de noviembre a las 09:00"
    # Del viernes salta al lunes.
    r2, *_ = armar(tmp_path / "otro", ahora=datetime(2026, 11, 6, 8, 0, tzinfo=ZONA))
    r2.crear("A trabajar", "2026-11-06T07:00", repetir="entre_semana")
    assert r2.lista()[0]["cuando"] == "lunes 9 de noviembre a las 07:00"


def test_alarma_se_repite_hasta_que_le_hablan(tmp_path):
    r, avanzar, dichos, *_ = armar(tmp_path)
    r.crear("¡Buenos días! Son las 8 y 5", "2026-11-02T08:05", alarma=True)
    avanzar(minutes=5)
    assert r.sonando and len(dichos) == 1
    avanzar(seconds=61)
    avanzar(seconds=61)
    assert len(dichos) == 3
    assert r.silenciar() is True and not r.sonando
    avanzar(seconds=61)
    assert len(dichos) == 3
    assert r.silenciar() is False


def test_alarma_sin_respuesta_se_rinde(tmp_path):
    r, avanzar, dichos, *_ = armar(tmp_path)
    r.crear("Despierta", "2026-11-02T08:01", alarma=True)
    for _ in range(10):
        avanzar(seconds=61)
    assert len(dichos) == 5 and not r.sonando


def test_pedido_programado_va_a_robotbee(tmp_path):
    r, avanzar, dichos, pedidos, _ = armar(tmp_path)
    r.crear("", "2026-11-02T08:30", pedido="dame el resumen del día y pon salsa")
    avanzar(minutes=30)
    assert dichos == [] and pedidos == [
        "Es la hora que programaste para esto: dame el resumen del día y pon salsa"]


def test_si_estaba_apagado_avisa_lo_reciente_y_olvida_lo_viejo(tmp_path):
    r, *_ = armar(tmp_path)
    r.crear("Llama a mamá", "2026-11-02T09:00")
    r.crear("Algo de antes", "2026-11-02T08:30")
    # El robot estuvo apagado y vuelve a las 15:00: avisa los dos, en orden de hora.
    r2, avanzar, dichos, *_ = armar(tmp_path, ahora=datetime(2026, 11, 2, 15, 0, tzinfo=ZONA))
    avanzar(seconds=0)
    assert dichos == ["Tenía que recordarte a las 08:30: Algo de antes",
                      "Tenía que recordarte a las 09:00: Llama a mamá"]
    r3, avanzar3, dichos3, *_ = armar(tmp_path / "b")
    r3.crear("Viejo", "2026-11-02T09:00", alarma=True)
    r4, avanzar4, dichos4, *_ = armar(tmp_path / "b", ahora=datetime(2026, 11, 3, 9, 0, tzinfo=ZONA))
    avanzar4(seconds=0)
    assert dichos4 == [] and r4.lista() == [] and not r4.sonando


def test_se_guardan_y_se_pueden_borrar(tmp_path):
    r, *_ = armar(tmp_path)
    a = r.crear("Uno", "2026-11-02T10:00")
    r.crear("Dos", "2026-11-02T09:00")
    otro, *_ = armar(tmp_path)
    assert [x["texto"] for x in otro.lista()] == ["Dos", "Uno"]
    otro.borrar(a["id"])
    assert [x["texto"] for x in armar(tmp_path)[0].lista()] == ["Dos"]
    with pytest.raises(ErrorRecordatorio, match="No hay"):
        otro.borrar(999)


def test_herramientas(tmp_path):
    async def prueba():
        r, *_ = armar(tmp_path, ahora=datetime.now().astimezone())
        manana = (datetime.now() + timedelta(days=1)).strftime("%Y-%m-%dT06:00")
        async with Client(crear_servidor(CuerpoSimulado(), recordatorios=r)) as c:
            res = await c.call_tool("crear_recordatorio", {"texto": "Arriba", "cuando": manana,
                                                           "alarma": True})
            assert res.structured_content["alarma"] is True
            res = await c.call_tool("ver_recordatorios", {})
            assert len(res.structured_content["recordatorios"]) == 1
            res = await c.call_tool("crear_recordatorio", {"texto": "x", "cuando": "ayer"})
            assert res.is_error
            res = await c.call_tool("borrar_recordatorio", {"id": 1})
            assert res.structured_content["borrado"] is True
    anyio.run(prueba)
