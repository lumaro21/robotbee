"""Recordatorios y alarmas: "recuérdame en 20 minutos sacar la ropa" o "despiértame a las 6".

Los lleva el PC, así que avisar no gasta créditos: a la hora, RobotBee dice la frase por el
iPhone (o por el parlante del PC si el iPhone no está conectado). Se guardan en
datos/recordatorios.json para que no se pierdan si el robot se reinicia.

- Una alarma se repite cada minuto (hasta 5 veces) hasta que alguien le hable.
- Un "pedido" es algo que RobotBee hará a esa hora (por ejemplo, el resumen del día):
  eso sí pasa por Claude y gasta créditos.
"""
from __future__ import annotations

import json
import threading
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Literal

import anyio
from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError

from robot.config import RAIZ

ARCHIVO = RAIZ / "datos" / "recordatorios.json"
REPETICIONES_ALARMA = 5
CADA_S_ALARMA = 60
TARDE_MAX_H = 12  # si el robot estuvo apagado, avisa lo que se perdió hasta 12 h antes
ALARMA_TARDE_MIN = 30  # una alarma con más retraso ya no suena: solo se avisa una vez
MAX_RECORDATORIOS = 50
Repetir = Literal["nunca", "diario", "entre_semana", "semanal"]
DIAS = ("lunes", "martes", "miércoles", "jueves", "viernes", "sábado", "domingo")
MESES = ("enero", "febrero", "marzo", "abril", "mayo", "junio", "julio", "agosto",
         "septiembre", "octubre", "noviembre", "diciembre")


class ErrorRecordatorio(Exception):
    """Algo no cuadra en el recordatorio. El mensaje explica qué."""


def _ahora() -> datetime:
    return datetime.now().astimezone()


def legible(m: datetime) -> str:
    return f"{DIAS[m.weekday()]} {m.day} de {MESES[m.month - 1]} a las {m:%H:%M}"


def leer_hora(texto: str, ahora: datetime) -> datetime:
    try:
        momento = datetime.fromisoformat(texto.strip())
    except ValueError as e:
        raise ErrorRecordatorio(f"Hora inválida: {texto!r}. Usa el formato 2026-11-02T06:00") from e
    if momento.tzinfo is None:
        momento = momento.replace(tzinfo=ahora.tzinfo)
    return momento


def _entre_semana(m: datetime) -> datetime:
    while m.weekday() >= 5:  # sábado o domingo: al lunes
        m += timedelta(days=1)
    return m


def siguiente(m: datetime, repetir: str) -> datetime | None:
    """La próxima vez que toca, o None si no se repite."""
    if repetir == "diario":
        return m + timedelta(days=1)
    if repetir == "semanal":
        return m + timedelta(days=7)
    if repetir == "entre_semana":
        return _entre_semana(m + timedelta(days=1))
    return None


class Recordatorios:
    def __init__(self, archivo: Path = ARCHIVO, decir=print, registro=print, reloj=_ahora) -> None:
        self.archivo = Path(archivo)
        self.decir = decir  # función(texto): lo dice en voz alta
        self.registro = registro
        self.al_pedir = None  # función(texto): le pide algo a RobotBee (gasta créditos)
        self.al_sonar = None  # función(): para poder contestarle sin decir su nombre
        self._reloj = reloj
        self._candado = threading.Lock()
        self._cambio = threading.Event()
        self._parar = threading.Event()
        self._hilo: threading.Thread | None = None
        self._lista: list[dict] = self._cargar()
        self._ultimo_id = max((r["id"] for r in self._lista), default=0)
        self._alarma: dict | None = None  # la que está sonando

    # --- Guardar --------------------------------------------------------------

    def _cargar(self) -> list[dict]:
        try:
            datos = json.loads(self.archivo.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return []
        return [r for r in datos if isinstance(r, dict) and "id" in r and "cuando" in r] \
            if isinstance(datos, list) else []

    def _guardar(self) -> None:
        try:
            self.archivo.parent.mkdir(parents=True, exist_ok=True)
            self.archivo.write_text(json.dumps(self._lista, ensure_ascii=False, indent=1),
                                    encoding="utf-8")
        except OSError as e:
            self.registro(f"No pude guardar los recordatorios: {e}")

    # --- Lo que usa Claude ----------------------------------------------------

    def crear(self, texto: str, cuando: str, repetir: str = "nunca", alarma: bool = False,
              pedido: str = "") -> dict:
        texto, pedido = texto.strip(), pedido.strip()
        if not texto and not pedido:
            raise ErrorRecordatorio("Falta qué decir (texto) o qué hacer (pedido).")
        if repetir not in ("nunca", "diario", "entre_semana", "semanal"):
            raise ErrorRecordatorio("repetir debe ser nunca, diario, entre_semana o semanal.")
        ahora = self._reloj()
        momento = leer_hora(cuando, ahora)
        if repetir == "entre_semana":
            momento = _entre_semana(momento)
        if momento <= ahora:
            if repetir == "nunca":
                raise ErrorRecordatorio(f"Esa hora ya pasó ({legible(momento)}). Revisa la fecha.")
            while momento <= ahora:
                momento = siguiente(momento, repetir)
        with self._candado:
            if len(self._lista) >= MAX_RECORDATORIOS:
                raise ErrorRecordatorio(f"Ya hay {MAX_RECORDATORIOS} recordatorios: borra alguno.")
            self._ultimo_id += 1
            r = {"id": self._ultimo_id, "texto": texto, "cuando": momento.isoformat(),
                 "repetir": repetir, "alarma": bool(alarma), "pedido": pedido}
            self._lista.append(r)
            self._guardar()
        self._cambio.set()
        return {"creado": True, **self._para_mostrar(r)}

    def lista(self) -> list[dict]:
        with self._candado:
            orden = sorted(self._lista, key=lambda r: r["cuando"])
            return [self._para_mostrar(r) for r in orden]

    def borrar(self, id_: int) -> dict:
        with self._candado:
            r = next((r for r in self._lista if r["id"] == id_), None)
            if r is None:
                raise ErrorRecordatorio(f"No hay un recordatorio con id {id_}. Mira ver_recordatorios.")
            self._lista.remove(r)
            self._guardar()
        self._cambio.set()
        return {"borrado": True, **self._para_mostrar(r)}

    @staticmethod
    def _para_mostrar(r: dict) -> dict:
        return {"id": r["id"], "cuando": legible(datetime.fromisoformat(r["cuando"])),
                "texto": r["texto"], "repetir": r["repetir"], "alarma": r["alarma"],
                "pedido": r["pedido"]}

    # --- Alarma sonando ------------------------------------------------------

    @property
    def sonando(self) -> bool:
        return self._alarma is not None

    def silenciar(self) -> bool:
        """Apaga la alarma que está sonando. Devuelve True si había una."""
        with self._candado:
            habia, self._alarma = self._alarma is not None, None
        return habia

    # --- El reloj -------------------------------------------------------------

    def iniciar(self) -> None:
        self._hilo = threading.Thread(target=self._bucle, name="recordatorios", daemon=True)
        self._hilo.start()

    def detener(self) -> None:
        self._parar.set()
        self._cambio.set()

    def _bucle(self) -> None:
        while not self._parar.is_set():
            try:
                espera = self.revisar()
            except Exception as e:  # un aviso que falle no debe parar el reloj
                self.registro(f"Error en los recordatorios: {e}")
                espera = 30
            self._cambio.wait(espera)
            self._cambio.clear()

    def revisar(self) -> float:
        """Avisa lo que ya tocó. Devuelve cuántos segundos esperar para revisar otra vez."""
        ahora = self._reloj()
        avisos, pedidos, sono = [], [], False
        with self._candado:
            for r in sorted(self._lista, key=lambda r: datetime.fromisoformat(r["cuando"])):
                momento = datetime.fromisoformat(r["cuando"])
                if momento > ahora:
                    continue
                tarde = ahora - momento
                if tarde <= timedelta(hours=TARDE_MAX_H):
                    frase = r["texto"]
                    if tarde > timedelta(minutes=2) and frase:  # el robot estaba apagado
                        frase = f"Tenía que recordarte a las {momento:%H:%M}: {frase}"
                    if frase:
                        avisos.append(frase)
                    if r["pedido"]:
                        pedidos.append(r["pedido"])
                    if r["alarma"] and tarde <= timedelta(minutes=ALARMA_TARDE_MIN):
                        self._alarma = {"texto": r["texto"] or "¡Es hora!", "veces": 1,
                                        "proxima": ahora + timedelta(seconds=CADA_S_ALARMA)}
                    sono = True
                    self.registro(f"Recordatorio {r['id']}: «{r['texto'] or r['pedido']}»")
                else:
                    self.registro(f"Recordatorio {r['id']} se perdió (el robot estaba apagado).")
                proxima = siguiente(momento, r["repetir"])
                while proxima is not None and proxima <= ahora:
                    proxima = siguiente(proxima, r["repetir"])
                if proxima is None:
                    self._lista.remove(r)
                else:
                    r["cuando"] = proxima.isoformat()
            if sono:
                self._guardar()
            a = self._alarma
            if a is not None and not sono and ahora >= a["proxima"]:
                if a["veces"] >= REPETICIONES_ALARMA:
                    self._alarma = None
                    self.registro("La alarma dejó de sonar: nadie respondió.")
                else:
                    a["veces"] += 1
                    a["proxima"] = ahora + timedelta(seconds=CADA_S_ALARMA)
                    avisos.append(a["texto"])
            pendientes = [datetime.fromisoformat(r["cuando"]) for r in self._lista]
            if self._alarma is not None:
                pendientes.append(self._alarma["proxima"])
        for frase in avisos:
            self.decir(frase)
        for pedido in pedidos:
            if self.al_pedir is not None:
                self.al_pedir(f"Es la hora que programaste para esto: {pedido}")
        if sono and self.al_sonar is not None:
            self.al_sonar()
        if not pendientes:
            return 30.0
        return max(0.2, min(30.0, (min(pendientes) - self._reloj()).total_seconds()))


def agregar_herramientas_recordatorios(servidor: MCPServer, recordatorios: Recordatorios) -> None:
    async def en_hilo(funcion, *args):
        try:
            return await anyio.to_thread.run_sync(funcion, *args)
        except ErrorRecordatorio as e:
            raise ToolError(str(e)) from e

    @servidor.tool(structured_output=True)
    async def crear_recordatorio(texto: str, cuando: str, repetir: Repetir = "nunca",
                                 alarma: bool = False, pedido: str = "") -> dict[str, Any]:
        """Programa un recordatorio o una alarma. A esa hora dirás `texto` en voz alta.

        cuando: fecha y hora local en ISO 8601 (2026-11-02T06:00). Calcúlala con la fecha y
        hora del inicio del mensaje ("en 20 minutos", "mañana a las 6").
        texto: la frase completa que dirás, p. ej. "Es hora de sacar la ropa de la lavadora".
        repetir: "diario", "entre_semana" (lunes a viernes) o "semanal".
        alarma: True para despertar a alguien; se repite cada minuto hasta que te hablen.
        pedido: opcional, algo que harás tú a esa hora, como "dame el resumen del día y pon
        música de salsa". Cumplirlo gasta créditos; avisar solo con el texto es gratis."""
        return await en_hilo(recordatorios.crear, texto, cuando, repetir, alarma, pedido)

    @servidor.tool(structured_output=True)
    async def ver_recordatorios() -> dict[str, Any]:
        """Recordatorios y alarmas programados, del más próximo al más lejano."""
        return {"recordatorios": await en_hilo(recordatorios.lista)}

    @servidor.tool(structured_output=True)
    async def borrar_recordatorio(id: int) -> dict[str, Any]:
        """Borra un recordatorio o alarma (el id sale de ver_recordatorios)."""
        return await en_hilo(recordatorios.borrar, id)
