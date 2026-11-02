"""Prueba el servidor MCP completo, conectado en memoria a un cliente MCP."""
import anyio
from mcp import Client

from robot.config import Config
from robot.cuerpo.ev3 import CuerpoEV3
from robot.cuerpo.simulado import CuerpoSimulado
from robot.ev3.transporte import EV3NoEncontrado
from robot.servidor_mcp import crear_servidor

HERRAMIENTAS = {"estado", "sensores", "avanzar", "girar", "detener", "posicion", "mapa",
                "pitar", "expresar", "luz"}


def _texto(resultado):
    return " ".join(getattr(b, "text", "") for b in resultado.content)


def test_herramientas_con_el_simulador():
    async def prueba():
        cuerpo = CuerpoSimulado()
        async with Client(crear_servidor(cuerpo)) as cliente:
            nombres = {h.name for h in (await cliente.list_tools()).tools}
            assert HERRAMIENTAS <= nombres

            r = await cliente.call_tool("avanzar", {"cm": 50})
            assert not r.is_error and r.structured_content["completado"] is True

            r = await cliente.call_tool("girar", {"grados": 90})
            assert not r.is_error

            r = await cliente.call_tool("posicion", {})
            assert r.structured_content["rumbo_grados"] == 90

            r = await cliente.call_tool("expresar", {"emocion": "feliz"})
            assert not r.is_error and cuerpo.emocion == "feliz"

            r = await cliente.call_tool("mapa", {})
            assert "##" in _texto(r)

            r = await cliente.call_tool("avanzar", {"cm": 999})
            assert r.is_error and "Máximo" in _texto(r)

    anyio.run(prueba)


class CelularFalso:
    def __init__(self, foto=b"\xff\xd8foto\xff\xd9"):
        self.foto, self.emocion = foto, "neutral"

    def foto_nueva(self):
        return self.foto

    def estado(self):
        return {"conectado": True, "url": "https://x/?t=y"}


def test_mirar_devuelve_una_imagen_y_expresar_cambia_la_cara():
    async def prueba():
        celular = CelularFalso()
        async with Client(crear_servidor(CuerpoSimulado(), celular=celular)) as cliente:
            nombres = {h.name for h in (await cliente.list_tools()).tools}
            assert {"mirar", "camara"} <= nombres

            r = await cliente.call_tool("mirar", {})
            assert not r.is_error
            assert r.content[0].type == "image" and r.content[0].mime_type == "image/jpeg"

            r = await cliente.call_tool("expresar", {"emocion": "sorprendido"})
            assert celular.emocion == "sorprendido" and "iPhone" in _texto(r)

    anyio.run(prueba)


def test_sin_camara_no_hay_herramienta_mirar():
    async def prueba():
        async with Client(crear_servidor(CuerpoSimulado())) as cliente:
            assert "mirar" not in {h.name for h in (await cliente.list_tools()).tools}

    anyio.run(prueba)


def test_error_claro_si_el_ev3_no_esta_conectado():
    def sin_ev3():
        raise EV3NoEncontrado("No encuentro el EV3 por USB.")

    async def prueba():
        cuerpo = CuerpoEV3(Config(), conectar=sin_ev3)
        async with Client(crear_servidor(cuerpo)) as cliente:
            r = await cliente.call_tool("estado", {})
            assert r.is_error and "No encuentro el EV3" in _texto(r)

    anyio.run(prueba)
