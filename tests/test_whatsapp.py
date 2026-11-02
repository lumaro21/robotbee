"""WhatsApp y contactos con piezas falsas: no abre WhatsApp ni manda mensajes reales."""
import threading
from types import SimpleNamespace as N

import anyio
import pytest
from mcp import Client

from robot.conversacion import Conversacion
from robot.cuerpo.simulado import CuerpoSimulado
from robot.google.cuenta import PERMISO_CONTACTOS, CuentaGoogle, ErrorGoogle
from robot.servidor_mcp import crear_servidor
from robot.whatsapp import ErrorWhatsApp, WhatsApp, normalizar_telefono


@pytest.mark.parametrize("numero, esperado", [
    ("+57 300 123 4567", "573001234567"), ("300 123 4567", "573001234567"),
    ("0057 300-123-4567", "573001234567"), ("+1 (415) 555-0100", "14155550100"),
])
def test_normalizar_telefono(numero, esperado):
    assert normalizar_telefono(numero) == esperado


def test_numero_invalido():
    with pytest.raises(ErrorWhatsApp, match="no parece válido"):
        normalizar_telefono("123")


class WhatsAppFalso:
    """Imita la ventana de WhatsApp: la caja muestra el texto del enlace y se vacía al enviar."""

    def __init__(self, muestra_texto=True, hay_boton=True, se_vacia=True, chat="Ana Pérez"):
        self.muestra_texto, self.hay_boton, self.se_vacia, self.chat = (
            muestra_texto, hay_boton, se_vacia, chat)
        self.texto_caja, self.toques = "\n", 0

    def abrir(self, url):
        from urllib.parse import parse_qs, urlparse
        if self.muestra_texto:
            self.texto_caja = parse_qs(urlparse(url).query)["text"][0]

    def __call__(self):  # se usa como "interfaz" (with ... as ui)
        return self

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def caja(self):
        return (None, self.chat, self.texto_caja)

    def tocar_enviar(self):
        if not self.hay_boton:
            return False
        self.toques += 1
        if self.se_vacia:
            self.texto_caja = "\n"
        return True


def armar(**opciones):
    falso = WhatsAppFalso(**opciones)
    abiertos = []

    def abrir(url):
        abiertos.append(url)
        falso.abrir(url)

    return WhatsApp(abrir=abrir, interfaz=falso, esperar=lambda s: None), abiertos, falso


def test_abre_el_chat_comprueba_el_texto_y_toca_enviar():
    w, abiertos, falso = armar()
    assert w.enviar("+57 300 123 4567", "Llego tarde, ¿ok?") == {
        "enviado": True, "chat": "Ana Pérez", "numero": "+573001234567"}
    assert abiertos == ["whatsapp://send?phone=573001234567&text=Llego%20tarde%2C%20%C2%BFok%3F"]
    assert falso.toques == 1


def test_no_toca_enviar_si_el_texto_no_aparece():
    w, _, falso = armar(muestra_texto=False)
    with pytest.raises(ErrorWhatsApp, match="no envié nada"):
        w.enviar("3001234567", "hola")
    assert falso.toques == 0


def test_avisa_si_no_hay_boton_o_si_el_mensaje_no_salio():
    w, _, _ = armar(hay_boton=False)
    with pytest.raises(ErrorWhatsApp, match="No encontré el botón Enviar"):
        w.enviar("3001234567", "hola")
    w, _, falso = armar(se_vacia=False)
    with pytest.raises(ErrorWhatsApp, match="sigue en la caja"):
        w.enviar("3001234567", "hola")
    assert falso.toques == 1


class CuentaConContactos:
    correo = "yo@gmail.com"

    def buscar_contactos(self, nombre, maximo=5):
        return [{"nombre": "Mamá", "telefonos": ["+573001234567"]}]

    def __getattr__(self, nombre):  # el resto de Google no se usa aquí
        raise AttributeError(nombre)


def llamar(pasos, whatsapp):
    conv = Conversacion()

    async def correr():
        servidor = crear_servidor(CuerpoSimulado(), google=CuentaConContactos(),
                                  conversacion=conv, whatsapp=whatsapp)
        resultados = []
        async with Client(servidor) as c:
            for nombre, args in pasos:
                if nombre == "dice":
                    conv.registrar(args)
                    continue
                r = await c.call_tool(nombre, args)
                texto = " ".join(getattr(b, "text", "") for b in r.content)
                resultados.append((r.is_error, r.structured_content, texto))
        return resultados
    return anyio.run(correr)


def test_whatsapp_solo_sale_con_un_si_posterior():
    w, abiertos, falso = armar()
    r = llamar([
        ("dice", "mándale un WhatsApp a mamá que llego tarde"),
        ("buscar_contacto", {"nombre": "mamá"}),
        ("preparar_whatsapp", {"para": "Mamá", "telefono": "+573001234567",
                               "texto": "Llego tarde"}),
        ("enviar_whatsapp_preparado", {}),  # mismo turno: no
        ("dice", "sí, mándalo"),
        ("enviar_whatsapp_preparado", {}),
    ], w)
    assert r[0][1]["contactos"][0]["telefonos"] == ["+573001234567"]
    assert r[1][1]["numero"] == "+573001234567"
    assert r[2][0] and "todavía no ha confirmado" in r[2][2]
    assert not r[3][0] and r[3][1]["enviado"] and r[3][1]["para"] == "Mamá"
    assert len(abiertos) == 1 and falso.toques == 1


def test_un_no_cancela_el_whatsapp():
    w, abiertos, falso = armar()
    r = llamar([
        ("preparar_whatsapp", {"para": "Ana", "telefono": "3001234567", "texto": "Hola"}),
        ("dice", "no, espera"),
        ("enviar_whatsapp_preparado", {}),
        ("dice", "sí"),
        ("enviar_whatsapp_preparado", {}),
    ], w)
    assert r[1][0] and "no confirmó" in r[1][2]
    assert r[2][0] and "No hay ningún mensaje" in r[2][2]
    assert abiertos == [] and falso.toques == 0


def test_un_hola_en_medio_no_cancela_y_el_si_posterior_envia():
    # Lo que pasó en la prueba real: "Hola" antes del "Envíalo".
    w, abiertos, falso = armar()
    r = llamar([
        ("preparar_whatsapp", {"para": "Mamá", "telefono": "+573004445566", "texto": "Hola mamá"}),
        ("dice", "Hola"),
        ("enviar_whatsapp_preparado", {}),
        ("dice", "Envíalo."),
        ("enviar_whatsapp_preparado", {}),
    ], w)
    assert r[1][0] and "sigue preparado" in r[1][2]
    assert not r[2][0] and r[2][1]["enviado"] and falso.toques == 1


def test_el_cerebro_sabe_de_whatsapp():
    from robot.cerebro import Cerebro
    pedidos = []

    def crear(**kw):
        pedidos.append(kw)
        return N(stop_reason="end_turn", content=[N(type="text", text="Listo.")])

    w, _, _ = armar()
    servidor = crear_servidor(CuerpoSimulado(), whatsapp=w)
    Cerebro(servidor, "RobotBee", cliente=N(beta=N(messages=N(create=crear))),
            registro=lambda *_: None).responder("hola")
    assert "enviar_whatsapp_preparado" in pedidos[0]["system"]


def test_contactos_de_google():
    class Llamada:
        def __init__(self, r):
            self.r = r

        def execute(self):
            return self.r

    class Personas:
        def __init__(self):
            self.consultas = []

        def people(self):
            return self

        def searchContacts(self, **kw):
            self.consultas.append(kw["query"])
            return Llamada({"results": [{"person": {
                "names": [{"displayName": "Mamá"}],
                "phoneNumbers": [{"value": "300 123 4567", "canonicalForm": "+573001234567"}]}}]})

    cuenta = CuentaGoogle.__new__(CuentaGoogle)
    cuenta._personas, cuenta._candado = Personas(), threading.Lock()
    cuenta._contactos_listos, cuenta.permisos = False, {PERMISO_CONTACTOS}
    assert cuenta.buscar_contactos("mamá") == [{"nombre": "Mamá", "telefonos": ["+573001234567"]}]
    assert cuenta._personas.consultas == ["", "mamá"]  # primero la búsqueda vacía que pide Google
    cuenta.permisos = set()
    with pytest.raises(ErrorGoogle, match="permiso para leer tus contactos"):
        cuenta.buscar_contactos("mamá")


@pytest.mark.parametrize("nombre, esperado", [
    ("el grupo Romeros de pura cepa 🤠🤠", "romeros de pura cepa"),
    ("Romeros de pura cepa 🤠 🤠", "romeros de pura cepa"), ("Lu Romero (Tú)", "lu romero"),
    ("Familia Pérez", "familia perez"),
])
def test_nombre_de_chat(nombre, esperado):
    from robot.whatsapp import nombre_de_chat
    assert nombre_de_chat(nombre) == esperado
