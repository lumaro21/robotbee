"""Concurso de preguntas para varios jugadores: Claude hace las preguntas y este marcador lleva
los puntos de cada uno. El marcador se ve en la pantalla de los ojos."""
from __future__ import annotations

import threading
from typing import Any, Literal

from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError

from robot.comandos import normalizar

MAX_JUGADORES = 8


class ErrorConcurso(Exception):
    pass


def _mayuscula(nombre: str) -> str:
    """«lu» -> «Lu», pero «RobotBee» se queda igual."""
    n = " ".join(nombre.split())
    return n[:1].upper() + n[1:]


class Concurso:
    def __init__(self, celular=None, titulo: str = "Concurso") -> None:
        self.celular = celular  # muestra el marcador (celular.marcador)
        self.titulo = titulo
        self._candado = threading.Lock()
        self.puntos: dict[str, int] | None = None  # None: no hay concurso

    def _mostrar(self) -> None:
        if self.celular is None:
            return
        self.celular.marcador = None if self.puntos is None else {
            "titulo": self.titulo,
            "jugadores": [{"nombre": n, "puntos": p} for n, p in self.puntos.items()]}

    def _jugador(self, nombre: str) -> str:
        buscado = normalizar(nombre)
        for n in self.puntos:
            if normalizar(n) == buscado or normalizar(n).split()[:1] == buscado.split()[:1]:
                return n
        raise ErrorConcurso(f"{nombre} no está jugando. Jugadores: {', '.join(self.puntos)}.")

    def empezar(self, jugadores: list[str], titulo: str = "Concurso") -> dict:
        nombres = list(dict.fromkeys(_mayuscula(j) for j in jugadores if j and j.strip()))
        if not nombres:
            raise ErrorConcurso("Dime quiénes juegan.")
        if len(nombres) > MAX_JUGADORES:
            raise ErrorConcurso(f"Máximo {MAX_JUGADORES} jugadores.")
        with self._candado:
            self.titulo = (titulo or "Concurso")[:40]
            self.puntos = {n: 0 for n in nombres}
            self._mostrar()
            return self.marcador()

    def punto(self, jugador: str, puntos: int = 1) -> dict:
        with self._candado:
            if self.puntos is None:
                raise ErrorConcurso("No hay un concurso empezado: usa empezar.")
            try:
                n = self._jugador(jugador)
            except ErrorConcurso:  # alguien que se unió a la mitad
                n = _mayuscula(jugador or "")
                if not n:
                    raise ErrorConcurso("¿Para quién es el punto?") from None
                if len(self.puntos) >= MAX_JUGADORES:
                    raise
                self.puntos[n] = 0
            self.puntos[n] = max(0, self.puntos[n] + max(-5, min(5, int(puntos))))
            self._mostrar()
            return self.marcador()

    def marcador(self) -> dict:
        if self.puntos is None:
            return {"jugando": False}
        orden = sorted(self.puntos.items(), key=lambda x: -x[1])
        mejor = orden[0][1] if orden else 0
        return {"jugando": True, "puntos": dict(orden),
                "va_ganando": [n for n, p in orden if p == mejor and mejor > 0]}

    def terminar(self) -> dict:
        with self._candado:
            final = self.marcador()
            self.puntos = None
            self._mostrar()
            final["jugando"] = False
            final["ganadores"] = final.pop("va_ganando", [])
            return final


def agregar_herramientas_concurso(servidor: MCPServer, concurso: Concurso) -> None:
    @servidor.tool(structured_output=True)
    async def concurso_preguntas(accion: Literal["empezar", "punto", "marcador", "terminar"],
                                 jugadores: list[str] | None = None, jugador: str = "",
                                 puntos: int = 1, titulo: str = "Concurso") -> dict[str, Any]:
        """Marcador del concurso de preguntas (se ve en tu pantalla). empezar: jugadores =
        ["Lu", "Ana"] (si juega una sola persona, agrégate tú: "RobotBee"). punto: suma
        `puntos` (1 por defecto, negativo para quitar) a `jugador`; si es alguien nuevo, entra
        al juego. marcador: cómo van. terminar: cierra el concurso y dice quién ganó."""
        try:
            if accion == "empezar":
                return concurso.empezar(jugadores or [], titulo)
            if accion == "punto":
                return concurso.punto(jugador, puntos)
            if accion == "terminar":
                return concurso.terminar()
            return concurso.marcador()
        except ErrorConcurso as e:
            raise ToolError(str(e)) from e
