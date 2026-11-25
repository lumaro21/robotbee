"""La lista de compras: se arma por voz y se manda al WhatsApp del dueño.

«Agrega leche y pan a la lista», «quita el pan de la lista», «¿qué hay en la lista?»,
«mándame la lista», «borra la lista». Lo atiende el PC solo (sin gastar créditos); Claude
también puede usarla con la herramienta lista_compras(). Se guarda en datos/compras.json.
"""
from __future__ import annotations

import json
import re
import threading
from pathlib import Path
from typing import Any, Literal

import anyio
from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError

from robot.comandos import normalizar
from robot.config import RAIZ

ARCHIVO = RAIZ / "datos" / "compras.json"
MAX_COSAS = 60
MAX_LARGO = 60

_LISTA = r"(?:la\s+)?lista(?:\s+de(?:l)?\s+(?:las?\s+)?(?:compras?|mercado|supermercado))?"
_AGREGAR = re.compile(r"^(?:agrega|agregale|agregar|anota|anotale|apunta|pon|ponle|anade|mete|"
                      r"incluye)\s+(?P<cosas>.+?)\s+(?:a|en)\s+" + _LISTA + r"$")
_QUITAR = re.compile(r"^(?:quita|quitale|borra|saca|tacha|elimina)\s+(?P<cosas>.+?)\s+de\s+"
                     + _LISTA + r"$")
_VER = re.compile(r"^(?:que\s+(?:hay|tiene|tenemos)\s+en|leeme|lee|dime|repiteme)\s+" + _LISTA + r"$"
                  r"|^que\s+(?:hay|tengo|tenemos)\s+que\s+comprar$")
_ENVIAR = re.compile(r"^(?:manda|mandame|envia|enviame|pasame|comparteme)\s+" + _LISTA
                     + r"(?:\s+(?:al|por)\s+(?:whatsapp|wasap|celular))?$")
_BORRAR = re.compile(r"^(?:borra|vacia|limpia|borrame)\s+(?:toda\s+)?" + _LISTA + r"(?:\s+entera)?$")
_ARTICULOS = re.compile(r"^(?:el|la|los|las|un|una|unos|unas|de|del|mas|más|otra|otro)\s+")


def interpretar(texto: str) -> tuple[str, list[str]] | None:
    """("agregar", ["leche", "pan"]), ("quitar", [...]), ("ver", []), ("enviar", []),
    ("borrar", []); o None si no es de la lista de compras."""
    t = normalizar(texto)
    if _BORRAR.match(t):
        return "borrar", []
    for accion, patron in (("agregar", _AGREGAR), ("quitar", _QUITAR)):
        m = patron.match(t)
        if m:
            return accion, separar(_como_se_dijo(texto, t, m.start("cosas"), m.end("cosas")))
    if _VER.match(t):
        return "ver", []
    if _ENVIAR.match(t):
        return "enviar", []
    return None


def _como_se_dijo(texto: str, t: str, inicio: int, fin: int) -> str:
    """Ese pedazo del texto normalizado, pero como se dijo: con tildes, eñes y comas
    («piña, café» y no «pina cafe»)."""
    tokens = texto.split()
    dueno = [k for k, tok in enumerate(tokens) for _ in normalizar(tok).split()]
    a, b = len(t[:inicio].split()), len(t[:fin].split())
    if not 0 <= a < b <= len(dueno):
        return t[inicio:fin]
    trozo = " ".join(tokens[dueno[a]:dueno[b - 1] + 1]).lower()
    return re.sub(r"[¿?¡!.;:\"«»]+", " ", trozo)


def separar(cosas: str) -> list[str]:
    """«leche, pan y dos libras de arroz» -> ["leche", "pan", "dos libras de arroz"]."""
    partes = re.split(r"\s*,\s*|\s+y\s+|\s+e\s+", cosas.strip())
    limpias = []
    for p in partes:
        p = p.strip()
        while _ARTICULOS.match(p) and len(p.split()) > 1:
            p = _ARTICULOS.sub("", p, count=1)
        if p:
            limpias.append(p[:MAX_LARGO])
    return limpias


def en_voz(cosas: list[str]) -> str:
    if not cosas:
        return ""
    return cosas[0] if len(cosas) == 1 else ", ".join(cosas[:-1]) + " y " + cosas[-1]


class Compras:
    def __init__(self, archivo: Path = ARCHIVO, whatsapp=None, telefono: str = "",
                 registro=print) -> None:
        self.archivo = Path(archivo)
        self.whatsapp = whatsapp  # robot.whatsapp.WhatsApp
        self.telefono = telefono  # a dónde llega la lista
        self.registro = registro
        self._candado = threading.Lock()
        self._cosas: list[str] = self._cargar()

    def _cargar(self) -> list[str]:
        try:
            datos = json.loads(self.archivo.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return []
        return [str(c) for c in datos if str(c).strip()] if isinstance(datos, list) else []

    def _guardar(self) -> None:
        self.archivo.parent.mkdir(parents=True, exist_ok=True)
        self.archivo.write_text(json.dumps(self._cosas, ensure_ascii=False, indent=1),
                                encoding="utf-8")

    def cosas(self) -> list[str]:
        with self._candado:
            return list(self._cosas)

    def agregar(self, cosas: list[str]) -> list[str]:
        """Devuelve las que de verdad agregó (las repetidas no)."""
        nuevas = []
        with self._candado:
            ya = {normalizar(c) for c in self._cosas}
            for c in cosas:
                c = " ".join(c.split())[:MAX_LARGO]
                if c and normalizar(c) not in ya and len(self._cosas) < MAX_COSAS:
                    self._cosas.append(c)
                    ya.add(normalizar(c))
                    nuevas.append(c)
            if nuevas:
                self._guardar()
        return nuevas

    def quitar(self, cosas: list[str]) -> list[str]:
        quitadas = []
        with self._candado:
            for c in cosas:
                buscada = normalizar(c)
                igual = next((x for x in self._cosas if normalizar(x) == buscada), None)
                igual = igual or next((x for x in self._cosas if buscada and buscada in normalizar(x)), None)
                if igual is not None:
                    self._cosas.remove(igual)
                    quitadas.append(igual)
            if quitadas:
                self._guardar()
        return quitadas

    def borrar(self) -> int:
        with self._candado:
            n = len(self._cosas)
            self._cosas = []
            self._guardar()
        return n

    def texto_whatsapp(self) -> str:
        return "🛒 Lista de compras:\n" + "\n".join(f"• {c}" for c in self.cosas())

    def enviar(self) -> str:
        """Manda la lista al WhatsApp del dueño (tarda unos segundos: va en otro hilo)."""
        cosas = self.cosas()
        if not cosas:
            return "La lista de compras está vacía."
        if self.whatsapp is None:
            return "No tengo WhatsApp activado para mandarte la lista. Actívalo en robot.toml."
        if not self.telefono:
            return ("No sé a qué número mandártela: pon tu WhatsApp en robot.toml, en "
                    "[compras] telefono o en [vigilante] telefono.")
        texto = self.texto_whatsapp()

        def mandar():
            try:
                self.whatsapp.enviar(self.telefono, texto)
                self.registro("Lista de compras enviada por WhatsApp.")
            except Exception as e:
                self.registro(f"No pude mandar la lista de compras: {e}")

        threading.Thread(target=mandar, name="lista-compras", daemon=True).start()
        n = len(cosas)
        return f"Te mando la lista por WhatsApp: {n} cosa{'s' if n != 1 else ''}."

    def atender(self, texto: str) -> str | None:
        """La respuesta en voz alta para una orden de la lista, o None si no es de la lista."""
        orden = interpretar(texto)
        if orden is None:
            return None
        accion, cosas = orden
        if accion == "agregar":
            nuevas = self.agregar(cosas)
            if not nuevas:
                return f"{en_voz(cosas).capitalize()} ya estaba en la lista."
            return f"Listo, anoté {en_voz(nuevas)}."
        if accion == "quitar":
            quitadas = self.quitar(cosas)
            return (f"Listo, quité {en_voz(quitadas)}." if quitadas
                    else f"No encontré {en_voz(cosas)} en la lista.")
        if accion == "ver":
            lista = self.cosas()
            if not lista:
                return "La lista de compras está vacía."
            return f"En la lista hay {len(lista)} cosa{'s' if len(lista) != 1 else ''}: {en_voz(lista)}."
        if accion == "enviar":
            return self.enviar()
        n = self.borrar()
        return "Listo, borré la lista de compras." if n else "La lista ya estaba vacía."


def agregar_herramientas_compras(servidor: MCPServer, compras: Compras) -> None:
    @servidor.tool(structured_output=True)
    async def lista_compras(accion: Literal["ver", "agregar", "quitar", "enviar", "borrar"],
                            cosas: list[str] | None = None) -> dict[str, Any]:
        """La lista de compras de la casa. agregar/quitar: cosas = ["leche", "2 libras de
        arroz"]. enviar: la manda al WhatsApp del dueño. borrar: la vacía entera (solo si lo
        piden claramente)."""
        def hacer():
            if accion == "agregar":
                return {"agregadas": compras.agregar(cosas or []), "lista": compras.cosas()}
            if accion == "quitar":
                return {"quitadas": compras.quitar(cosas or []), "lista": compras.cosas()}
            if accion == "enviar":
                return {"resultado": compras.enviar()}
            if accion == "borrar":
                return {"borradas": compras.borrar()}
            return {"lista": compras.cosas()}
        try:
            return await anyio.to_thread.run_sync(hacer)
        except OSError as e:
            raise ToolError(f"No pude guardar la lista: {e}") from e
