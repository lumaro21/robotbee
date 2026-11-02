"""Mensajes de WhatsApp con la app de escritorio de Windows.

1. Abre el chat con el mensaje ya escrito (enlace whatsapp://send).
2. Comprueba, con la accesibilidad de Windows, que la caja del chat tiene exactamente ese texto.
3. Toca el botón "Enviar" (sin teclado ni mouse: no depende de qué ventana esté al frente).
4. Comprueba que la caja quedó vacía, es decir, que el mensaje salió.

Con foto, después del mensaje (que confirma que es el chat correcto): Adjuntar > Fotos y
videos, escribe la ruta en la ventana "Abrir" de Windows, comprueba que el adjunto es ese
archivo y toca "Enviar". WhatsApp no deja escribir el pie de foto desde fuera; por eso el
texto va como mensaje aparte, justo antes.

Grupos (no tienen número): escribe el nombre en el buscador de WhatsApp, abre el resultado
y comprueba que el chat abierto se llama EXACTAMENTE así antes de adjuntar la foto. A los
grupos solo van fotos: la caja del chat no deja escribir texto desde fuera.

Todo esto solo ocurre después de que la persona confirmó (ver PendienteDeConfirmar).
"""
from __future__ import annotations

import os
import re
import unicodedata
from pathlib import Path
import threading
import time
from typing import Any
from urllib.parse import quote

import anyio
from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError

from robot.conversacion import Conversacion, PendienteDeConfirmar, SinConfirmar

MAX_TEXTO = 1000
PREFIJOS_CAJA = ("escribir un mensaje", "type a message", "escribe un mensaje")
NOMBRES_ENVIAR = ("enviar", "send")
NOMBRES_ADJUNTAR = ("adjuntar", "attach")
NOMBRES_FOTOS = ("fotos y videos", "photos & videos", "photos and videos")
NOMBRES_QUITAR = ("quitar archivo adjunto", "remove attachment")
TEXTO_FOTO = "Foto de RobotBee"


class ErrorWhatsApp(Exception):
    pass


def normalizar_telefono(numero: str, pais: str = "57") -> str:
    """'+57 300 123 4567' o '300 123 4567' -> '573001234567' (solo dígitos, con país)."""
    limpio = numero.strip()
    digitos = re.sub(r"\D", "", limpio)
    if limpio.startswith("00"):
        digitos = digitos[2:]
    elif not limpio.startswith("+") and len(digitos) <= 10:
        digitos = pais + digitos.lstrip("0")
    if not 10 <= len(digitos) <= 15:
        raise ErrorWhatsApp(f"Ese número no parece válido: {numero!r}. Búscalo con "
                            "buscar_contacto o pide que lo digan completo.")
    return digitos


def nombre_de_chat(texto: str) -> str:
    """Para comparar nombres de chats: sin tildes, mayúsculas, emojis ni "(Tú)"."""
    texto = re.sub(r"\((tu|tú|you)\)", " ", texto, flags=re.IGNORECASE)
    texto = re.sub(r"^\s*(el grupo|the group)\s+", "", texto, flags=re.IGNORECASE)
    sin_tildes = unicodedata.normalize("NFKD", texto).encode("ascii", "ignore").decode()
    return " ".join(re.sub(r"[^a-z0-9 ]+", " ", sin_tildes.lower()).split())


def _igual(a: str, b: str) -> bool:
    """Compara textos ignorando espacios y saltos de línea de más."""
    return " ".join(a.split()) == " ".join(b.split())


# ----------------------------------------------------------------------------- Windows

class InterfazWhatsApp:
    """Lee y toca la ventana de WhatsApp con la accesibilidad de Windows (UI Automation)."""

    def __enter__(self):
        import uiautomation as auto
        self._hilo = auto.UIAutomationInitializerInThread()  # cada hilo necesita iniciar COM
        return self

    def __exit__(self, *exc):
        self._hilo.Uninitialize()

    def _ventanas(self):
        import uiautomation as auto
        return [v for v in auto.GetRootControl().GetChildren() if (v.Name or "").lower() == "whatsapp"]

    def _controles(self):
        import uiautomation as auto
        for ventana in self._ventanas():
            for control, _ in auto.WalkControl(ventana, maxDepth=40):
                yield control

    def caja(self):
        """(control, chat, texto) de la caja donde se escribe el mensaje, o None."""
        for c in self._controles():
            nombre = (c.Name or "")
            if c.ControlTypeName == "EditControl" and nombre.lower().startswith(PREFIJOS_CAJA):
                chat = re.sub(r"^.*?\b(para|to)\s+", "", nombre, flags=re.IGNORECASE)
                try:
                    texto = c.GetValuePattern().Value
                except Exception:
                    texto = ""
                return c, chat, texto
        return None

    def tocar_enviar(self) -> bool:
        for c in self._controles():
            if c.ControlTypeName == "ButtonControl" and (c.Name or "").lower() in NOMBRES_ENVIAR:
                c.GetInvokePattern().Invoke()
                return True
        return False

    def _boton(self, tipo: str, nombres=(), empieza=()):
        for c in self._controles():
            n = (c.Name or "").strip().lower()
            if c.ControlTypeName == tipo and (n in nombres or n.startswith(empieza or ("\0",))):
                return c
        return None

    def _seguros(self):
        """Los controles, saltando los que desaparecen mientras se leen."""
        for c in self._controles():
            try:
                yield c, c.ControlTypeName, (c.Name or "")
            except Exception:
                continue

    def buscar_chat(self, nombre: str) -> bool:
        """Escribe el nombre en "Buscar un chat o iniciar uno nuevo". False si no está el buscador.
        (Después de una búsqueda la caja pierde su nombre: entonces es la caja de texto que no
        es la del mensaje.)"""
        sin_nombre = None
        for c, tipo, n in self._seguros():
            if tipo != "EditControl":
                continue
            minuscula = n.lower()
            if minuscula.startswith(("buscar un chat", "search")):
                c.GetValuePattern().SetValue(nombre)
                return True
            if sin_nombre is None and not minuscula.startswith(PREFIJOS_CAJA) and not n.strip():
                sin_nombre = c
        if sin_nombre is not None:
            sin_nombre.GetValuePattern().SetValue(nombre)
            return True
        return False

    def resultados(self, nombre: str) -> list:
        """Resultados de la búsqueda que mencionan `nombre` (de a uno por chat). WhatsApp les
        pone cosas antes y después ("1 mensaje no leído Romeros de pura cepa 🤠 Ayer..."):
        por eso se busca el nombre en cualquier parte. El nombre exacto se comprueba después,
        con el chat ya abierto."""
        clave, vistos, lista = f" {nombre_de_chat(nombre)} ", set(), []
        for c, tipo, n in self._seguros():
            if tipo != "DataItemControl" or not c.GetPattern(_patron("SelectionItemPattern")):
                continue
            limpio = f" {nombre_de_chat(n)} "
            if clave in limpio and limpio not in vistos:
                vistos.add(limpio)
                lista.append(c)
        return lista

    def abrir(self, resultado) -> None:
        """WhatsApp solo abre un chat con un clic de verdad: trae la ventana al frente y hace
        clic sobre el resultado (mueve el puntero un instante)."""
        for ventana in self._ventanas():
            ventana.SetActive()
        time.sleep(0.3)
        resultado.Click(simulateMove=False)

    def chat_abierto(self) -> str:
        """Nombre del chat abierto ("Lu Romero", "Romeros de pura cepa 🤠"), sin "el grupo"."""
        encontrada = self.caja()
        if not encontrada:
            return ""
        return re.sub(r"^(el grupo|the group)\s+", "", encontrada[1], flags=re.IGNORECASE)

    def abrir_fotos(self) -> bool:
        """Adjuntar > Fotos y videos: abre la ventana "Abrir" de Windows."""
        adjuntar = self._boton("ButtonControl", NOMBRES_ADJUNTAR)
        if adjuntar is None:
            return False
        adjuntar.GetExpandCollapsePattern().Expand()
        for _ in range(10):
            time.sleep(0.3)
            opcion = self._boton("MenuItemControl", NOMBRES_FOTOS)
            if opcion is not None:
                opcion.GetInvokePattern().Invoke()
                return True
        return False

    def elegir_archivo(self, ruta: str) -> bool:
        """Escribe la ruta en la ventana "Abrir" y toca Abrir. False si la ventana no está."""
        import uiautomation as auto
        raiz = auto.GetRootControl()
        candidatas = list(raiz.GetChildren())
        for ventana in candidatas[:]:
            if (ventana.Name or "").lower() == "whatsapp":
                candidatas += ventana.GetChildren()  # a veces la ventana "Abrir" va adentro
        dialogo = next((w for w in candidatas if w.ClassName == "#32770"), None)
        if dialogo is None:
            return False
        caja = boton = None
        for c, _ in auto.WalkControl(dialogo, maxDepth=12):
            if c.ControlTypeName == "EditControl" and c.AutomationId == "1148":
                caja = c
            elif c.ControlTypeName == "SplitButtonControl" and c.AutomationId == "1":
                boton = c
        if caja is None or boton is None:
            return False
        caja.GetValuePattern().SetValue(ruta)
        boton.GetInvokePattern().Invoke()
        return True

    def adjunto(self) -> str:
        """Nombre del botón de la foto adjunta en la vista previa ("Abrir foto, x.jpg, ..."), o ""."""
        c = self._boton("ButtonControl", empieza=("abrir foto,", "open photo,"))
        return (c.Name or "") if c is not None else ""

    def tocar_enviar_adjunto(self) -> bool:
        c = self._boton("ButtonControl", empieza=("enviar 1", "send 1"))
        if c is None:
            return False
        c.GetInvokePattern().Invoke()
        return True

    def quitar_adjunto(self) -> None:
        c = self._boton("ButtonControl", NOMBRES_QUITAR)
        if c is not None:
            c.GetInvokePattern().Invoke()


def _patron(nombre: str):
    import uiautomation as auto
    return getattr(auto.PatternId, nombre)


class WhatsApp:
    def __init__(self, pais: str = "57", abrir=None, interfaz=InterfazWhatsApp,
                 esperar=time.sleep) -> None:
        self.pais = pais
        self._abrir = abrir or os.startfile
        self._interfaz, self._esperar = interfaz, esperar
        self._candado = threading.Lock()

    def enviar(self, numero: str, texto: str) -> dict:
        numero = normalizar_telefono(numero, self.pais)
        with self._candado, self._interfaz() as ui:
            self._abrir(f"whatsapp://send?phone={numero}&text={quote(texto)}")
            listo = None
            for _ in range(24):  # hasta ~12 s para que abra el chat con el texto
                self._esperar(0.5)
                encontrada = ui.caja()
                if encontrada and _igual(encontrada[2], texto):
                    listo = encontrada
                    break
            if listo is None:
                raise ErrorWhatsApp("WhatsApp no mostró el mensaje escrito en el chat, así que no "
                                    "envié nada. ¿Está abierto y con la sesión iniciada en este PC?")
            _, chat, _ = listo
            if not ui.tocar_enviar():
                raise ErrorWhatsApp(f"No encontré el botón Enviar. El mensaje quedó escrito en el "
                                    f"chat de {chat}: envíalo tú.")
            for _ in range(10):  # comprobar que salió: la caja se vacía
                self._esperar(0.5)
                despues = ui.caja()
                if despues is None or not _igual(despues[2], texto):
                    return {"enviado": True, "chat": chat, "numero": "+" + numero}
        raise ErrorWhatsApp(f"Toqué Enviar, pero el mensaje sigue en la caja del chat de {chat}. "
                            "Revisa WhatsApp en el PC.")

    def enviar_foto(self, numero: str, ruta: Path, texto: str = "") -> dict:
        """Manda el texto (eso abre y comprueba el chat) y justo después la foto."""
        resultado = self.enviar(numero, texto.strip() or TEXTO_FOTO)
        chat = resultado["chat"]
        with self._candado, self._interfaz() as ui:
            self._adjuntar_y_enviar(ui, Path(ruta), chat, f"Mandé el mensaje a {chat}, pero ")
        return {**resultado, "foto": True}

    def enviar_foto_a_chat(self, nombre: str, ruta: Path) -> dict:
        """Para grupos (o chats sin número): lo busca por su nombre, comprueba que el chat
        abierto se llama EXACTAMENTE así y le manda la foto (sin texto)."""
        buscado = nombre_de_chat(nombre)
        if not buscado:
            raise ErrorWhatsApp("Falta el nombre del grupo.")
        with self._candado, self._interfaz() as ui:
            if ui.caja() is None and not ui.buscar_chat(""):
                self._abrir("whatsapp:")  # WhatsApp cerrado: se abre
                self._esperar(4)
            vistos: list[str] = []
            chat = ""
            for intento in range(5):  # si hay varios parecidos, prueba uno por uno
                if not ui.buscar_chat(nombre):
                    raise ErrorWhatsApp("No encontré el buscador de WhatsApp. ¿Está abierto y "
                                        "con la sesión iniciada en este PC?")
                lista = []
                for _ in range(10):
                    self._esperar(0.5)
                    lista = ui.resultados(nombre)
                    if lista:
                        break
                if intento >= len(lista):
                    break
                antes = ui.chat_abierto()
                ui.abrir(lista[intento])
                for _ in range(15):  # esperar a que WhatsApp cambie de chat
                    self._esperar(0.4)
                    chat = ui.chat_abierto()
                    if chat and (chat != antes or nombre_de_chat(chat) == buscado):
                        break
                if nombre_de_chat(chat) == buscado:
                    break
                if chat and chat not in vistos:
                    vistos.append(chat)
                chat = ""
            if not chat:
                parecidos = f" Encontré estos parecidos: {', '.join(vistos)}." if vistos else ""
                raise ErrorWhatsApp(f"No encontré un chat que se llame exactamente «{nombre}».{parecidos} "
                                    "No envié nada.")
            self._adjuntar_y_enviar(ui, Path(ruta), chat, "")
        return {"enviado": True, "chat": chat, "foto": True}

    def _adjuntar_y_enviar(self, ui, ruta: Path, chat: str, antes: str) -> None:
        """Adjuntar > Fotos y videos, elegir el archivo, comprobarlo y enviar."""
        if not ui.abrir_fotos():
            raise ErrorWhatsApp(f"{antes}no pude abrir Adjuntar > Fotos y videos. La foto no "
                                "se envió.")
        for _ in range(20):  # la ventana "Abrir" tarda en aparecer
            self._esperar(0.5)
            if ui.elegir_archivo(str(ruta)):
                break
        else:
            raise ErrorWhatsApp(f"{antes}no apareció la ventana para elegir la foto. La foto no "
                                "se envió.")
        for _ in range(20):  # vista previa con ESE archivo
            self._esperar(0.5)
            if ruta.name.lower() in ui.adjunto().lower():
                break
        else:
            ui.quitar_adjunto()
            raise ErrorWhatsApp(f"{antes}WhatsApp no mostró la foto lista para enviar. La foto no "
                                "se envió.")
        if not ui.tocar_enviar_adjunto():
            ui.quitar_adjunto()
            raise ErrorWhatsApp(f"No encontré el botón para enviar la foto a {chat}; la quité sin "
                                "enviarla.")
        for _ in range(20):  # salió: la vista previa se cierra
            self._esperar(0.5)
            if not ui.adjunto():
                return
        raise ErrorWhatsApp(f"Toqué Enviar, pero la foto sigue en la vista previa del chat de "
                            f"{chat}. Revisa WhatsApp en el PC.")


# ----------------------------------------------------------------------------- herramientas

def agregar_herramientas_whatsapp(servidor: MCPServer, whatsapp: WhatsApp,
                                  conversacion: Conversacion, fotos=None) -> None:
    pendiente = PendienteDeConfirmar("mensaje de WhatsApp")

    @servidor.tool(structured_output=True)
    async def preparar_whatsapp(para: str, telefono: str, texto: str = "",
                                con_foto: bool = False) -> dict[str, Any]:
        """Paso 1 para mandar un WhatsApp: lo deja listo SIN enviarlo. para: nombre de la
        persona; telefono: su número (búscalo con buscar_contacto, nunca lo inventes).
        con_foto=True manda también la última foto que miraste con mirar() (mírala antes y di
        qué se ve: se envía exactamente esa); el texto va justo antes de la foto.
        Después lee en voz alta a quién va y qué dice, y pregunta si lo envías."""
        try:
            numero = normalizar_telefono(telefono, whatsapp.pais)
        except ErrorWhatsApp as e:
            raise ToolError(str(e)) from e
        texto = texto.strip()
        if len(texto) > MAX_TEXTO or (not texto and not con_foto):
            raise ToolError(f"El mensaje debe tener entre 1 y {MAX_TEXTO} caracteres.")
        foto = None
        if con_foto:
            from robot.google.herramientas import _foto_mirada
            foto = _foto_mirada(fotos)
            texto = texto or TEXTO_FOTO
        pendiente.preparar({"para": para.strip(), "numero": numero, "texto": texto, "foto": foto})
        return {"preparado": True, "para": para.strip(), "numero": "+" + numero, "texto": texto,
                "con_foto": foto is not None,
                "siguiente_paso": "Lee en voz alta a quién va y qué dice"
                                  + (", y di qué se ve en la foto" if foto else "")
                                  + ", y pregunta si lo envías: para enviarlo debe decir "
                                  "«confirmo» u «okay». Solo si lo dice, llama a "
                                  "enviar_whatsapp_preparado."}

    @servidor.tool(structured_output=True)
    async def preparar_foto_para_grupo(grupo: str) -> dict[str, Any]:
        """Paso 1 para mandar una FOTO a un grupo de WhatsApp (o a un chat que no está en los
        contactos): la deja lista SIN enviarla. grupo: el nombre del grupo tal como aparece en
        WhatsApp. Manda la última foto que miraste o tomaste (mírala antes y di qué se ve).
        A los grupos solo se pueden mandar fotos, sin texto. Después pregunta si la envías."""
        from robot.google.herramientas import _foto_mirada
        grupo = " ".join(grupo.split())
        if not grupo:
            raise ToolError("Falta el nombre del grupo.")
        foto = _foto_mirada(fotos)
        pendiente.preparar({"para": grupo, "grupo": grupo, "numero": None, "texto": "",
                            "foto": foto})
        return {"preparado": True, "grupo": grupo, "con_foto": True,
                "siguiente_paso": "Di a qué grupo va y qué se ve en la foto, y pregunta si la "
                                  "envías: para enviarla debe decir «confirmo» u «okay». Solo si "
                                  "lo dice, llama a enviar_whatsapp_preparado."}

    @servidor.tool(structured_output=True)
    async def enviar_whatsapp_preparado() -> dict[str, Any]:
        """Paso 2: envía el WhatsApp preparado. Solo funciona si lo último que dijo la persona
        (después de oír el mensaje) es un sí. Devuelve el chat donde quedó enviado."""
        try:
            datos = pendiente.tomar(conversacion)
        except SinConfirmar as e:
            raise ToolError(str(e)) from e
        try:
            if datos.get("grupo"):
                ruta = fotos.a_archivo(datos["foto"])
                resultado = await anyio.to_thread.run_sync(whatsapp.enviar_foto_a_chat,
                                                           datos["grupo"], ruta)
            elif datos.get("foto"):
                ruta = fotos.a_archivo(datos["foto"])  # WhatsApp necesita un archivo
                resultado = await anyio.to_thread.run_sync(whatsapp.enviar_foto, datos["numero"],
                                                           ruta, datos["texto"])
            else:
                resultado = await anyio.to_thread.run_sync(whatsapp.enviar, datos["numero"],
                                                           datos["texto"])
        except ErrorWhatsApp as e:
            raise ToolError(str(e)) from e
        return {**resultado, "para": datos["para"]}
