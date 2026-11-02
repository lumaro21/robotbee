"""Enviar la foto que Claude miró, por correo o por WhatsApp (con piezas falsas)."""
import base64
import email
import threading

import anyio
import pytest
from mcp import Client

from robot.conversacion import Conversacion
from robot.cuerpo.simulado import CuerpoSimulado
from robot.fotos import ErrorFoto, Fotos
from robot.google.cuenta import CuentaGoogle
from robot.servidor_mcp import crear_servidor
from robot.whatsapp import ErrorWhatsApp, WhatsApp
from tests.test_google import CuentaFalsa
from tests.test_whatsapp import WhatsAppFalso

JPEG = b"\xff\xd8\xff\xe0" + b"foto de la sala" + b"\xff\xd9"


class CelularFalso:
    emocion = "neutral"

    def foto_nueva(self):
        return JPEG

    def decir(self, texto):
        return 1

    def estado(self):
        return {"conectado": True}

    def ultima_foto(self):
        return JPEG

    def esperar_dicho(self, id_frase, timeout_s):
        return True

    def destello(self):
        pass


# ----------------------------------------------------------------- la foto mirada

def test_sin_mirar_no_hay_foto_y_una_vieja_no_sirve(tmp_path):
    reloj = [0.0]
    f = Fotos(tmp_path, reloj=lambda: reloj[0])
    with pytest.raises(ErrorFoto, match="mirar"):
        f.ultima()
    f.recordar(JPEG)
    assert f.ultima() == JPEG
    reloj[0] = 11 * 60
    with pytest.raises(ErrorFoto, match="hace 11 minutos"):
        f.ultima()


def test_guarda_solo_las_ultimas_fotos(tmp_path):
    f = Fotos(tmp_path)
    rutas = [f.a_archivo(JPEG) for _ in range(13)]
    quedan = sorted(tmp_path.glob("foto_*.jpg"))
    assert len(quedan) == 10 and quedan[-1] == rutas[-1] and rutas[-1].read_bytes() == JPEG


# ----------------------------------------------------------------- por correo

def llamar(pasos, conversacion, **piezas):
    async def correr():
        servidor = crear_servidor(CuerpoSimulado(), celular=CelularFalso(),
                                  conversacion=conversacion, **piezas)
        resultados = []
        async with Client(servidor) as c:
            for nombre, args in pasos:
                if nombre == "dice":
                    conversacion.registrar(args)
                    continue
                r = await c.call_tool(nombre, args)
                texto = " ".join(getattr(b, "text", "") for b in r.content)
                resultados.append((r.is_error, r.structured_content, texto))
        return resultados
    return anyio.run(correr)


def test_correo_con_la_foto_que_miro(tmp_path):
    cuenta = CuentaFalsa()
    correo = {"para": "persona@gmail.com", "asunto": "Mira", "texto": "Así está la sala",
              "con_foto": True}
    r = llamar([
        ("dice", "mándame por correo una foto de la sala"),
        ("preparar_correo", correo),  # todavía no miró: no hay foto
        ("mirar", {}),
        ("preparar_correo", correo),
        ("dice", "sí, envíalo"),
        ("enviar_correo_preparado", {}),
    ], Conversacion(), google=cuenta, fotos=Fotos(tmp_path))
    assert r[0][0] and "mirar()" in r[0][2]
    assert r[2][1]["con_foto"] is True and "di qué se ve en la foto" in r[2][1]["siguiente_paso"]
    assert not r[3][0] and r[3][1]["con_foto"] is True
    assert cuenta.foto == JPEG


def test_el_correo_lleva_la_foto_adjunta():
    class Llamada:
        def __init__(self, resultado):
            self.resultado = resultado

        def execute(self):
            return self.resultado

    class Gmail:
        enviado = None

        def users(self):
            return self

        def messages(self):
            return self

        def send(self, **kw):
            Gmail.enviado = kw["body"]
            return Llamada({"id": "s1"})

    cuenta = CuentaGoogle.__new__(CuentaGoogle)
    cuenta._gmail, cuenta._candado = Gmail(), threading.Lock()
    cuenta.enviar("ana@ejemplo.com", "Foto", "Mira esto", foto=JPEG)
    mensaje = email.message_from_bytes(base64.urlsafe_b64decode(Gmail.enviado["raw"]))
    adjuntos = [p for p in mensaje.walk() if p.get_content_type() == "image/jpeg"]
    assert len(adjuntos) == 1 and adjuntos[0].get_payload(decode=True) == JPEG
    assert adjuntos[0].get_filename() == "foto_robotbee.jpg"


# ----------------------------------------------------------------- por WhatsApp

class WhatsAppConFotos(WhatsAppFalso):
    """Además del texto, imita Adjuntar > Fotos y videos, la ventana "Abrir" y la vista previa."""

    def __init__(self, hay_menu=True, hay_dialogo=True, muestra_archivo=None, sale=True, **kw):
        super().__init__(**kw)
        self.hay_menu, self.hay_dialogo, self.sale = hay_menu, hay_dialogo, sale
        self.muestra_archivo = muestra_archivo  # None = el que se eligió
        self.elegido, self.vista, self.fotos_enviadas, self.quitadas = None, "", [], 0

    def abrir_fotos(self):
        return self.hay_menu

    def elegir_archivo(self, ruta):
        if not self.hay_dialogo:
            return False
        self.elegido = ruta
        nombre = self.muestra_archivo or ruta.replace("\\", "/").split("/")[-1]
        self.vista = f"Abrir foto, {nombre}, elemento 1 de 1"
        return True

    def adjunto(self):
        return self.vista

    def tocar_enviar_adjunto(self):
        if self.sale:
            self.fotos_enviadas.append(self.elegido)
            self.vista = ""
        return True

    def quitar_adjunto(self):
        self.quitadas += 1
        self.vista = ""


def armar_wa(**opciones):
    falso = WhatsAppConFotos(**opciones)
    abiertos = []

    def abrir(url):
        abiertos.append(url)
        falso.abrir(url)

    return WhatsApp(abrir=abrir, interfaz=falso, esperar=lambda s: None), abiertos, falso


def test_whatsapp_manda_el_texto_y_luego_esa_foto(tmp_path):
    w, abiertos, falso = armar_wa()
    ruta = Fotos(tmp_path).a_archivo(JPEG)
    r = w.enviar_foto("+57 300 111 2233", ruta, "Mira la sala")
    assert r["enviado"] and r["foto"] is True and r["chat"] == "Ana Pérez"
    assert abiertos == ["whatsapp://send?phone=573001112233&text=Mira%20la%20sala"]
    assert falso.toques == 1 and falso.fotos_enviadas == [str(ruta)]


def test_whatsapp_no_envia_una_foto_que_no_es_la_suya(tmp_path):
    w, _, falso = armar_wa(muestra_archivo="otra_cosa.jpg")
    ruta = Fotos(tmp_path).a_archivo(JPEG)
    with pytest.raises(ErrorWhatsApp, match="no mostró la foto"):
        w.enviar_foto("3001112233", ruta, "Hola")
    assert falso.fotos_enviadas == [] and falso.quitadas == 1


@pytest.mark.parametrize("opcion, mensaje", [
    ({"hay_menu": False}, "Fotos y videos"), ({"hay_dialogo": False}, "elegir la foto"),
    ({"sale": False}, "sigue en la vista previa"),
])
def test_whatsapp_avisa_cada_falla(tmp_path, opcion, mensaje):
    w, _, falso = armar_wa(**opcion)
    with pytest.raises(ErrorWhatsApp, match=mensaje):
        w.enviar_foto("3001112233", Fotos(tmp_path).a_archivo(JPEG), "Hola")


def test_herramienta_whatsapp_con_foto_solo_con_un_si(tmp_path):
    w, abiertos, falso = armar_wa()
    r = llamar([
        ("dice", "mándame la foto por WhatsApp"),
        ("mirar", {}),
        ("preparar_whatsapp", {"para": "Lu", "telefono": "+573001112233", "con_foto": True}),
        ("enviar_whatsapp_preparado", {}),  # todavía no dijo que sí
        ("dice", "sí"),
        ("enviar_whatsapp_preparado", {}),
    ], Conversacion(), whatsapp=w, fotos=Fotos(tmp_path))
    assert r[1][1]["con_foto"] is True and r[1][1]["texto"] == "Foto de RobotBee"
    assert r[2][0] and "todavía no ha confirmado" in r[2][2]  # sin "sí" no sale
    assert not r[3][0] and r[3][1]["foto"] is True and r[3][1]["para"] == "Lu"
    assert len(falso.fotos_enviadas) == 1  # una sola foto: la del "sí"
    assert (tmp_path / falso.fotos_enviadas[0].replace("\\", "/").split("/")[-1]).read_bytes() == JPEG


class WhatsAppConGrupos(WhatsAppConFotos):
    """Imita el buscador de chats: escribir el nombre, ver resultados y abrir uno."""

    def __init__(self, chats, hay_buscador=True, **kw):
        super().__init__(**kw)
        self.chats, self.hay_buscador = chats, hay_buscador
        self.busqueda, self.abierto = "", ""

    def caja(self):
        return (None, self.abierto, "\n") if self.abierto else None

    def buscar_chat(self, nombre):
        self.busqueda = nombre
        return self.hay_buscador

    def resultados(self, nombre):
        from robot.whatsapp import nombre_de_chat
        return [c for c in self.chats if nombre_de_chat(c).startswith(nombre_de_chat(nombre))]

    def abrir(self, resultado):
        self.abierto = resultado

    def chat_abierto(self):
        return self.abierto


def armar_grupos(chats, **kw):
    falso = WhatsAppConGrupos(chats, **kw)
    return WhatsApp(abrir=lambda url: None, interfaz=falso, esperar=lambda s: None), falso


def test_foto_a_un_grupo_por_su_nombre(tmp_path):
    w, falso = armar_grupos(["Familia García", "Familia"])
    ruta = Fotos(tmp_path).a_archivo(JPEG)
    r = w.enviar_foto_a_chat("familia", ruta)  # el primero ("Familia García") no es: prueba el otro
    assert r == {"enviado": True, "chat": "Familia", "foto": True}
    assert falso.fotos_enviadas == [str(ruta)] and falso.toques == 0  # sin texto


def test_no_envia_si_no_hay_un_chat_con_ese_nombre_exacto(tmp_path):
    w, falso = armar_grupos(["Familia García", "Familia Pérez"])
    with pytest.raises(ErrorWhatsApp, match="exactamente «Familia».*Familia García, Familia Pérez"):
        w.enviar_foto_a_chat("Familia", Fotos(tmp_path).a_archivo(JPEG))
    assert falso.fotos_enviadas == []
    w, _ = armar_grupos([], hay_buscador=False)
    with pytest.raises(ErrorWhatsApp, match="buscador"):
        w.enviar_foto_a_chat("Familia", Fotos(tmp_path).a_archivo(JPEG))


def test_herramienta_foto_para_grupo_con_confirmo(tmp_path):
    w, falso = armar_grupos(["Amigos del colegio"])
    r = llamar([
        ("dice", "mándale la foto al grupo amigos del colegio"),
        ("tomar_foto", {}),
        ("preparar_foto_para_grupo", {"grupo": "Amigos del colegio"}),
        ("dice", "confirmo"),
        ("enviar_whatsapp_preparado", {}),
    ], Conversacion(), whatsapp=w, fotos=Fotos(tmp_path))
    assert r[1][1]["grupo"] == "Amigos del colegio" and "«confirmo»" in r[1][1]["siguiente_paso"]
    assert not r[2][0] and r[2][1]["chat"] == "Amigos del colegio" and r[2][1]["foto"] is True
    assert len(falso.fotos_enviadas) == 1
