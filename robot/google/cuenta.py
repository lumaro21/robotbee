"""Conexión con tu cuenta de Google y operaciones sobre agenda, pendientes y correo.

La autorización es la oficial de Google (OAuth): apruebas los permisos en tu navegador
y la llave resultante queda en datos/google/token.json, solo en este PC.
"""
from __future__ import annotations

import base64
import html
import os
import re
import subprocess
import sys
import threading
from datetime import date, datetime, timedelta
from email.message import EmailMessage

from robot.config import RAIZ

CARPETA = RAIZ / "datos" / "google"
CREDENCIALES = CARPETA / "credenciales.json"  # el archivo que descargas de Google Cloud
TOKEN = CARPETA / "token.json"  # la llave que se crea al autorizar

# Solo lo necesario: leer correo, enviar correo, eventos, pendientes y LEER contactos.
PERMISO_CONTACTOS = "https://www.googleapis.com/auth/contacts.readonly"
PERMISOS = [
    "https://www.googleapis.com/auth/gmail.readonly",
    "https://www.googleapis.com/auth/gmail.send",
    "https://www.googleapis.com/auth/calendar.events",
    "https://www.googleapis.com/auth/tasks",
    PERMISO_CONTACTOS,
]
MAX_TEXTO_CORREO = 3000


class ErrorGoogle(Exception):
    """Mensaje claro para decirle a la persona qué pasó."""


def _proteger(ruta) -> None:
    """Que solo tu usuario de Windows pueda leer el archivo (como la llave SSH)."""
    if sys.platform == "win32":
        subprocess.run(["icacls", str(ruta), "/inheritance:r", "/grant:r",
                        f"{os.environ.get('USERNAME', '')}:F", "*S-1-5-18:F", "*S-1-5-32-544:F"],
                       capture_output=True)
    else:
        os.chmod(ruta, 0o600)


def autorizar() -> str:
    """Abre el navegador para que apruebes los permisos. Devuelve tu correo."""
    from google_auth_oauthlib.flow import InstalledAppFlow
    if not CREDENCIALES.exists():
        raise ErrorGoogle(f"Falta {CREDENCIALES}: descárgalo de Google Cloud (cliente de escritorio).")
    flujo = InstalledAppFlow.from_client_secrets_file(str(CREDENCIALES), PERMISOS)
    credenciales = flujo.run_local_server(
        port=0, authorization_prompt_message="Abriendo el navegador para autorizar al robot...",
        success_message="Listo: el robot ya tiene acceso. Puedes cerrar esta pestaña.")
    TOKEN.write_text(credenciales.to_json(), encoding="utf-8")
    _proteger(TOKEN)
    return CuentaGoogle(credenciales).correo


def cargar_cuenta() -> "CuentaGoogle | None":
    """La cuenta ya autorizada, o None si todavía no se autorizó."""
    if not TOKEN.exists():
        return None
    from google.auth.exceptions import RefreshError
    from google.auth.transport.requests import Request
    from google.oauth2.credentials import Credentials
    # Sin pedir permisos aquí: se usan los que ya diste (pedir más haría fallar la renovación).
    credenciales = Credentials.from_authorized_user_file(str(TOKEN))
    if not credenciales.valid:
        try:
            credenciales.refresh(Request())
        except RefreshError as e:
            raise ErrorGoogle("La autorización de Google venció. Corre de nuevo: "
                              "python -m robot.google autorizar") from e
        TOKEN.write_text(credenciales.to_json(), encoding="utf-8")
    return CuentaGoogle(credenciales)


# ----------------------------------------------------------------------------- fechas

def _zona_local():
    return datetime.now().astimezone().tzinfo


def fecha_iso(texto: str) -> str:
    """'2026-11-02T15:00' -> '2026-11-02T15:00:00-05:00' (con la zona horaria de este PC)."""
    try:
        momento = datetime.fromisoformat(texto.strip().replace("Z", "+00:00"))
    except ValueError as e:
        raise ErrorGoogle(f"Fecha inválida: {texto!r}. Usa el formato 2026-11-02T15:00") from e
    if momento.tzinfo is None:
        momento = momento.replace(tzinfo=_zona_local())
    return momento.isoformat()


def _es_solo_fecha(texto: str) -> bool:
    return bool(re.fullmatch(r"\d{4}-\d{2}-\d{2}", texto.strip()))


# ----------------------------------------------------------------------------- correo

def _cabeceras(mensaje: dict) -> dict:
    return {c["name"].lower(): c["value"] for c in mensaje.get("payload", {}).get("headers", [])}


def _decodificar(datos: str) -> str:
    return base64.urlsafe_b64decode(datos + "=" * (-len(datos) % 4)).decode("utf-8", "replace")


def texto_del_correo(parte: dict) -> str:
    """Busca el texto plano del correo; si solo hay HTML, le quita las etiquetas."""
    def buscar(p, tipo):
        if p.get("mimeType") == tipo and p.get("body", {}).get("data"):
            return _decodificar(p["body"]["data"])
        for hija in p.get("parts", []) or []:
            if (encontrado := buscar(hija, tipo)) is not None:
                return encontrado
        return None

    texto = buscar(parte, "text/plain")
    if texto is None:
        crudo = buscar(parte, "text/html") or ""
        crudo = re.sub(r"(?is)<(script|style).*?</\1>", " ", crudo)
        texto = html.unescape(re.sub(r"<[^>]+>", " ", crudo))
    texto = re.sub(r"[ \t]+", " ", re.sub(r"\n\s*\n+", "\n\n", texto)).strip()
    if len(texto) > MAX_TEXTO_CORREO:
        texto = texto[:MAX_TEXTO_CORREO] + " [...]"
    return texto


class CuentaGoogle:
    def __init__(self, credenciales) -> None:
        from googleapiclient.discovery import build
        self._gmail = build("gmail", "v1", credentials=credenciales, cache_discovery=False)
        self._calendario = build("calendar", "v3", credentials=credenciales, cache_discovery=False)
        self._tareas = build("tasks", "v1", credentials=credenciales, cache_discovery=False)
        self._personas = build("people", "v1", credentials=credenciales, cache_discovery=False)
        self._contactos_listos = False
        self._candado = threading.Lock()  # el cliente de Google no es seguro entre hilos
        self.permisos = set(credenciales.scopes or [])
        self.correo = self._gmail.users().getProfile(userId="me").execute()["emailAddress"]

    # --- Contactos ------------------------------------------------------------

    def buscar_contactos(self, nombre: str, maximo: int = 5) -> list[dict]:
        if PERMISO_CONTACTOS not in self.permisos:
            raise ErrorGoogle("Todavía no tengo permiso para leer tus contactos. Hay que activar "
                              "la API de People y autorizar de nuevo: python -m robot.google autorizar")
        with self._candado:
            if not self._contactos_listos:
                # Google pide una búsqueda vacía primero para preparar el índice de contactos.
                self._personas.people().searchContacts(query="", readMask="names").execute()
                self._contactos_listos = True
            r = self._personas.people().searchContacts(
                query=nombre, readMask="names,phoneNumbers", pageSize=maximo).execute()
        resultado = []
        for item in r.get("results", []):
            persona = item.get("person", {})
            nombres = persona.get("names") or [{}]
            telefonos = [t.get("canonicalForm") or t.get("value", "")
                         for t in persona.get("phoneNumbers", [])]
            resultado.append({"nombre": nombres[0].get("displayName", ""),
                              "telefonos": [t for t in telefonos if t]})
        return resultado

    # --- Agenda ---------------------------------------------------------------

    def eventos(self, desde: str, hasta: str, maximo: int = 20) -> list[dict]:
        with self._candado:
            r = self._calendario.events().list(
                calendarId="primary", timeMin=fecha_iso(desde), timeMax=fecha_iso(hasta),
                singleEvents=True, orderBy="startTime", maxResults=maximo).execute()
        return [{"titulo": e.get("summary", "(sin título)"),
                 "inicio": e["start"].get("dateTime") or e["start"].get("date"),
                 "fin": e["end"].get("dateTime") or e["end"].get("date"),
                 "todo_el_dia": "date" in e["start"], "lugar": e.get("location", "")}
                for e in r.get("items", [])]

    def crear_evento(self, titulo: str, inicio: str, fin: str = "", descripcion: str = "",
                     lugar: str = "") -> dict:
        if _es_solo_fecha(inicio):  # evento de todo el día
            dia = date.fromisoformat(inicio.strip())
            ultimo = date.fromisoformat(fin.strip()) if fin and _es_solo_fecha(fin) else dia
            cuando = {"start": {"date": dia.isoformat()},
                      "end": {"date": (ultimo + timedelta(days=1)).isoformat()}}
        else:
            comienzo = fecha_iso(inicio)
            final = fecha_iso(fin) if fin else (
                datetime.fromisoformat(comienzo) + timedelta(hours=1)).isoformat()
            cuando = {"start": {"dateTime": comienzo}, "end": {"dateTime": final}}
        # Sin invitados a propósito: el robot no manda invitaciones a nadie.
        cuerpo = {"summary": titulo, "description": descripcion, "location": lugar, **cuando}
        with self._candado:
            e = self._calendario.events().insert(calendarId="primary", body=cuerpo).execute()
        return {"creado": True, "titulo": titulo,
                "inicio": e["start"].get("dateTime") or e["start"].get("date")}

    # --- Pendientes -----------------------------------------------------------

    def pendientes(self) -> list[dict]:
        with self._candado:
            r = self._tareas.tasks().list(tasklist="@default", showCompleted=False,
                                          maxResults=50).execute()
        return [{"id": t["id"], "titulo": t.get("title", ""), "vence": (t.get("due") or "")[:10],
                 "notas": t.get("notes", "")} for t in r.get("items", []) if t.get("title")]

    def agregar_pendiente(self, titulo: str, vence: str = "", notas: str = "") -> dict:
        cuerpo = {"title": titulo, "notes": notas}
        if vence:
            # Google Tasks solo guarda el día.
            cuerpo["due"] = date.fromisoformat(vence.strip()[:10]).isoformat() + "T00:00:00.000Z"
        with self._candado:
            t = self._tareas.tasks().insert(tasklist="@default", body=cuerpo).execute()
        return {"creado": True, "id": t["id"], "titulo": titulo}

    def completar_pendiente(self, id_tarea: str) -> dict:
        with self._candado:
            t = self._tareas.tasks().patch(tasklist="@default", task=id_tarea,
                                           body={"status": "completed"}).execute()
        return {"completado": True, "titulo": t.get("title", "")}

    # --- Correo ---------------------------------------------------------------

    def buscar_correos(self, consulta: str, maximo: int = 5) -> list[dict]:
        with self._candado:
            r = self._gmail.users().messages().list(userId="me", q=consulta,
                                                    maxResults=maximo).execute()
            resultado = []
            for m in r.get("messages", []):
                datos = self._gmail.users().messages().get(
                    userId="me", id=m["id"], format="metadata",
                    metadataHeaders=["From", "Subject", "Date"]).execute()
                c = _cabeceras(datos)
                resultado.append({"id": m["id"], "de": c.get("from", ""),
                                  "asunto": c.get("subject", "(sin asunto)"),
                                  "fecha": c.get("date", ""),
                                  "resumen": html.unescape(datos.get("snippet", ""))})
        return resultado

    def leer_correo(self, id_correo: str) -> dict:
        with self._candado:
            m = self._gmail.users().messages().get(userId="me", id=id_correo,
                                                   format="full").execute()
        c = _cabeceras(m)
        return {"id": id_correo, "de": c.get("from", ""), "para": c.get("to", ""),
                "asunto": c.get("subject", ""), "fecha": c.get("date", ""),
                "texto": texto_del_correo(m.get("payload", {}))}

    def enviar(self, para: str, asunto: str, texto: str, responder_a: str = "",
               foto: bytes | None = None) -> dict:
        mensaje = EmailMessage()
        mensaje["To"] = para
        mensaje["Subject"] = asunto
        mensaje.set_content(texto)
        if foto:
            mensaje.add_attachment(foto, maintype="image", subtype="jpeg",
                                   filename="foto_robotbee.jpg")
        cuerpo: dict = {}
        with self._candado:
            if responder_a:
                original = self._gmail.users().messages().get(
                    userId="me", id=responder_a, format="metadata",
                    metadataHeaders=["Message-ID", "References"]).execute()
                c = _cabeceras(original)
                if c.get("message-id"):
                    mensaje["In-Reply-To"] = c["message-id"]
                    mensaje["References"] = (c.get("references", "") + " " + c["message-id"]).strip()
                cuerpo["threadId"] = original["threadId"]
            cuerpo["raw"] = base64.urlsafe_b64encode(mensaje.as_bytes()).decode()
            r = self._gmail.users().messages().send(userId="me", body=cuerpo).execute()
        return {"enviado": True, "id": r.get("id")}
