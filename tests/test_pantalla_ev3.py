"""Pantalla del EV3: el dibujo (con Pillow en el PC) y quién la abre y la cede."""
import json
import os
import time

import pytest

from robot.ev3_red import pantalla_ev3 as dibujo
from robot.ev3_red import servidor_ev3 as srv

PIL = pytest.importorskip("PIL")
from PIL import Image, ImageDraw, ImageFont  # noqa: E402

EMOCIONES = srv.EMOCIONES


def fuentes():
    f = ImageFont.load_default()
    return {"grande": f, "normal": f, "chica": f}


def pintar(**estado):
    img = Image.new("1", (178, 128), 1)
    dibujo.dibujar(ImageDraw.Draw(img), estado, estado.pop("bateria", 83), fuentes(), ahora=100)
    return img


def test_cada_emocion_se_ve_distinta():
    imagenes = {e: pintar(emocion=e).tobytes() for e in EMOCIONES}
    assert len(set(imagenes.values())) == len(EMOCIONES)


def negro_en(img, caja):
    """¿Hay algo dibujado (en negro) en esa parte de la pantalla?"""
    return img.crop(caja).convert("L").point(lambda v: 255 - v).getbbox() is not None


def test_el_texto_aparece_abajo_y_se_va_a_su_hora():
    sin = pintar(emocion="neutral")
    con = pintar(emocion="neutral", texto="Avanzo 20 cm", icono="adelante")
    assert not negro_en(sin, (0, 100, 178, 128))  # abajo vacío
    assert negro_en(con, (0, 100, 178, 128))
    vencido = pintar(emocion="neutral", texto="Avanzo 20 cm", texto_hasta=50)
    assert vencido.tobytes() == sin.tobytes()


def test_texto_largo_se_recorta():
    img = Image.new("1", (178, 128), 1)
    d = ImageDraw.Draw(img)
    texto, _ = dibujo._ajustar(d, "Un texto larguísimo que no cabe en la pantalla del EV3",
                               [fuentes()["normal"]], 150)
    assert texto.endswith("...") and dibujo._ancho(d, texto, fuentes()["normal"]) <= 150


def test_bateria_y_estado_desde_archivos(tmp_path):
    (tmp_path / "v").write_text("7300000")
    assert dibujo.bateria_pct(str(tmp_path / "v")) == 50
    assert dibujo.bateria_pct(str(tmp_path / "no")) is None
    (tmp_path / "e.json").write_text('{"emocion": "feliz"}')
    assert dibujo.leer_estado(str(tmp_path / "e.json")) == {"emocion": "feliz"}
    assert dibujo.leer_estado(str(tmp_path / "no.json")) == {}


# ----------------------------------------------------------------- quién abre la pantalla

class Proceso:
    def __init__(self):
        self.termino = None

    def poll(self):
        return self.termino


def armar(tmp_path, reloj=None):
    lanzados = []

    def lanzar(comando, **kw):
        lanzados.append(Proceso())
        return lanzados[-1]

    p = srv.Pantalla(["brickrun", "--", "dibujar"], estado=str(tmp_path / "estado.json"),
                     vivo=str(tmp_path / "vivo"), lanzar=lanzar, reloj=reloj or time.time)
    return p, lanzados


def estado(tmp_path):
    return json.loads((tmp_path / "estado.json").read_text())


def test_encender_lanza_una_sola_vez_aunque_tarde_en_arrancar(tmp_path):
    p, lanzados = armar(tmp_path)
    p.actualizar(encendida=True)
    p.actualizar(emocion="feliz")  # todavía arrancando: no lanza otra
    p.actualizar(texto="Pensando...")
    assert len(lanzados) == 1
    assert estado(tmp_path)["emocion"] == "feliz" and estado(tmp_path)["encendida"] is True
    assert p.resumen()["viva"] is True


def test_si_la_persona_sale_con_atras_se_respeta_hasta_que_se_mueva(tmp_path):
    p, lanzados = armar(tmp_path)
    p.actualizar(encendida=True)
    lanzados[0].termino = 0  # botón de atrás: el programa de dibujo terminó
    p.actualizar(emocion="triste")
    assert len(lanzados) == 1 and p.cedida is True
    p.actualizar(emocion="feliz")
    assert len(lanzados) == 1
    p.actualizar(encendida=True, texto="Avanzo 20 cm", icono="adelante")  # se mueve
    assert len(lanzados) == 2 and p.cedida is False


def test_apagar_devuelve_el_menu(tmp_path):
    p, _ = armar(tmp_path)
    p.actualizar(encendida=True)
    p.actualizar(encendida=False)
    assert estado(tmp_path)["encendida"] is False


def test_si_el_servidor_se_reinicia_sigue_donde_iba(tmp_path):
    p, _ = armar(tmp_path)
    p.actualizar(encendida=True, emocion="amor")
    (tmp_path / "vivo").write_text("")  # el programa de dibujo sigue vivo
    otra, lanzados = armar(tmp_path)
    assert otra.datos["emocion"] == "amor" and otra.datos["encendida"] is True
    otra.actualizar(texto="Hola")
    assert lanzados == []  # ya estaba abierta


def test_textos_con_grados_y_tildes_en_un_ev3_sin_idioma(tmp_path, monkeypatch):
    # El Python del EV3 no tiene idioma: si no se dice la codificación, abre en ASCII.
    import builtins

    def abrir_en_ascii(*args, **kwargs):
        return builtins.open(*args, **{"encoding": "ascii", **kwargs})

    monkeypatch.setattr(srv, "open", abrir_en_ascii, raising=False)
    monkeypatch.setattr(dibujo, "open", abrir_en_ascii, raising=False)
    p, _ = armar(tmp_path)
    p.actualizar(encendida=True, texto="Giro 90°", icono="derecha")
    p.actualizar(texto="Llegué a la habitación")
    assert dibujo.leer_estado(p.ruta_estado)["texto"] == "Llegué a la habitación"


def test_rechaza_emociones_e_iconos_raros(tmp_path):
    p, _ = armar(tmp_path)
    with pytest.raises(ValueError):
        p.actualizar(emocion="aburrido")
    with pytest.raises(ValueError):
        p.actualizar(icono="diagonal")


def test_sin_brickrun_no_lanza_nada(tmp_path):
    p = srv.Pantalla(None, estado=str(tmp_path / "e.json"), vivo=str(tmp_path / "v"))
    assert p.actualizar(encendida=True)["viva"] is False
