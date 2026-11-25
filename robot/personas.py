"""Lo que el robot sabe de cada persona de la casa, para cuando la vuelva a ver.

- Notas para preguntar después: «Lu tenía examen de matemáticas el lunes». Cuando reconoce su
  cara, la saluda por el nombre y le pregunta cómo le fue (eso lo dice Claude).
- Mensajes entre personas: «cuando veas a Ana, dile que la comida está en la nevera». Se
  entregan apenas reconoce su cara (eso lo hace el PC solo, sin gastar créditos).

Se guarda en datos/personas.json. Los nombres son los de las caras aprendidas.
"""
from __future__ import annotations

import json
import threading
from datetime import date, timedelta
from pathlib import Path
from typing import Any

import anyio
from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError

from robot.comandos import normalizar
from robot.config import RAIZ

ARCHIVO = RAIZ / "datos" / "personas.json"
MAX_LARGO = 200
MAX_NOTAS = 5  # por persona: las más viejas se van
MAX_MENSAJES = 10  # pendientes por persona
DIAS_NOTA = 14  # una nota de hace más de dos semanas ya no se pregunta


class ErrorPersonas(Exception):
    """Algo no cuadra con la nota o el mensaje."""


class Personas:
    def __init__(self, archivo: Path = ARCHIVO, caras=None, hoy=date.today) -> None:
        self.archivo = Path(archivo)
        self.caras = caras  # robot.vision.caras.Caras: para saber a quién conoce de cara
        self._hoy = hoy
        self._candado = threading.Lock()
        self._datos: dict[str, dict] = self._cargar()

    # --- Archivo ---------------------------------------------------------------

    def _cargar(self) -> dict[str, dict]:
        try:
            datos = json.loads(self.archivo.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}
        return {n: d for n, d in datos.items() if isinstance(d, dict)} if isinstance(datos, dict) else {}

    def _guardar(self) -> None:
        self.archivo.parent.mkdir(parents=True, exist_ok=True)
        self.archivo.write_text(json.dumps(self._datos, ensure_ascii=False, indent=1),
                                encoding="utf-8")

    def _persona(self, nombre: str) -> dict:
        return self._datos.setdefault(nombre, {"notas": [], "mensajes": []})

    def _nombre(self, nombre: str) -> str:
        """El nombre tal como está su cara aprendida ("maria" -> "María José")."""
        nombre = " ".join((nombre or "").split())
        if not nombre:
            raise ErrorPersonas("Falta el nombre de la persona.")
        if self.caras is None:
            return nombre
        conocidas = list(self.caras.conocidas())
        buscado = normalizar(nombre)
        for c in conocidas:
            n = normalizar(c)
            if buscado == n or buscado == n.split()[0]:
                return c
        lista = ", ".join(conocidas) or "ninguna todavía"
        raise ErrorPersonas(f"No conozco la cara de {nombre}, así que no sabría cuándo la veo. "
                            f"Las caras que conozco: {lista}. Si es un apodo («mamá»), usa el "
                            "nombre de su cara.")

    @staticmethod
    def _texto(texto: str) -> str:
        texto = " ".join((texto or "").split())
        if not texto:
            raise ErrorPersonas("No hay nada que anotar.")
        if len(texto) > MAX_LARGO:
            raise ErrorPersonas(f"Es muy largo: resúmelo en menos de {MAX_LARGO} caracteres.")
        return texto

    # --- Notas para preguntar después ------------------------------------------------

    def anotar(self, nombre: str, nota: str) -> dict:
        nombre, nota = self._nombre(nombre), self._texto(nota)
        with self._candado:
            p = self._persona(nombre)
            if not any(n["nota"].lower() == nota.lower() for n in p["notas"]):
                p["notas"] = (p["notas"] + [{"nota": nota, "fecha": self._hoy().isoformat()}])[-MAX_NOTAS:]
                self._guardar()
            return {"anotado": True, "persona": nombre, "notas": len(p["notas"])}

    def notas(self, nombre: str) -> list[str]:
        """Las notas vigentes de esa persona (las de hace más de dos semanas no cuentan)."""
        limite = (self._hoy() - timedelta(days=DIAS_NOTA)).isoformat()
        with self._candado:
            p = self._datos.get(nombre) or {}
            return [f"{n['nota']} (anotado el {n['fecha']})" for n in p.get("notas", [])
                    if n.get("fecha", "") >= limite]

    def ya_pregunte(self, nombre: str) -> None:
        """Después de saludarla preguntándole por sus cosas, las notas se borran."""
        with self._candado:
            p = self._datos.get(nombre)
            if p and p.get("notas"):
                p["notas"] = []
                self._guardar()

    # --- Mensajes entre personas ----------------------------------------------------------

    def dejar_mensaje(self, para: str, mensaje: str, de: str = "") -> dict:
        para, mensaje = self._nombre(para), self._texto(mensaje)
        de = " ".join((de or "").split())[:40]
        with self._candado:
            p = self._persona(para)
            if len(p["mensajes"]) >= MAX_MENSAJES:
                raise ErrorPersonas(f"{para} ya tiene {MAX_MENSAJES} mensajes esperando.")
            p["mensajes"].append({"de": de, "mensaje": mensaje, "fecha": self._hoy().isoformat()})
            self._guardar()
            return {"guardado": True, "para": para, "pendientes": len(p["mensajes"]),
                    "nota": f"Se lo digo apenas vea la cara de {para}."}

    def entregar(self, nombre: str) -> list[str]:
        """Los mensajes que tiene esa persona, listos para decir (y quedan entregados)."""
        with self._candado:
            p = self._datos.get(nombre)
            if not p or not p.get("mensajes"):
                return []
            mensajes, p["mensajes"] = p["mensajes"], []
            self._guardar()
        frases = []
        for i, m in enumerate(mensajes):
            de = f"{m['de']} te dejó" if m.get("de") else "Te dejaron"
            inicio = f"¡{nombre}! " if i == 0 else ""
            otro = "otro mensaje" if i else "un mensaje"
            frases.append(f"{inicio}{de} {otro}: {m['mensaje']}")
        return frases

    def resumen(self) -> dict:
        with self._candado:
            return {n: {"notas": [x["nota"] for x in d.get("notas", [])],
                        "mensajes_pendientes": [
                            {"de": m.get("de", ""), "mensaje": m["mensaje"]} for m in d.get("mensajes", [])]}
                    for n, d in self._datos.items() if d.get("notas") or d.get("mensajes")}


def saludo_con_notas(nombre: str, notas: list[str]) -> str:
    """El pedido para Claude cuando vuelve a ver a alguien de quien anotó algo."""
    return (f"(Acabas de ver con la cámara a {nombre}, que acaba de llegar. Lo que anotaste para "
            f"preguntarle: {'; '.join(notas)}. Salúdale por su nombre en una o dos frases cortas "
            "y pregúntale con cariño cómo le fue con eso. No uses herramientas.)")


def agregar_herramientas_personas(servidor: MCPServer, personas: Personas) -> None:
    async def en_hilo(funcion, *args):
        try:
            return await anyio.to_thread.run_sync(funcion, *args)
        except ErrorPersonas as e:
            raise ToolError(str(e)) from e
        except OSError as e:
            raise ToolError(f"No pude guardar: {e}") from e

    @servidor.tool(structured_output=True)
    async def anotar_persona(nombre: str, nota: str) -> dict[str, Any]:
        """Anota algo que una persona te contó y por lo que conviene preguntarle la próxima vez
        que la veas (un examen, una cita médica, un viaje, un partido): «Tenía examen de
        matemáticas el lunes 24». nombre = el de su cara aprendida. Cuando la reconozcas, la
        saludarás preguntándole por eso. Para datos permanentes usa recordar()."""
        return await en_hilo(personas.anotar, nombre, nota)

    @servidor.tool(structured_output=True)
    async def dejar_mensaje(para: str, mensaje: str, de: str = "") -> dict[str, Any]:
        """«Cuando veas a Ana, dile que…»: guarda el mensaje y el robot se lo dice en voz alta
        apenas reconozca su cara. para = el nombre de su cara aprendida (si dicen «mamá», usa
        su nombre según tu memoria). de = quién lo deja, si lo sabes. Escribe el mensaje como
        se lo dirías a esa persona («la comida está en la nevera»)."""
        return await en_hilo(personas.dejar_mensaje, para, mensaje, de)

    @servidor.tool(structured_output=True)
    async def ver_personas() -> dict[str, Any]:
        """Las notas por preguntar y los mensajes que esperan ser entregados, por persona."""
        return {"personas": await en_hilo(personas.resumen)}
