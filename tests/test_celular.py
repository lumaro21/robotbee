"""Prueba el servidor del iPhone de verdad (HTTPS en localhost), con fotos falsas."""
import json
import ssl
import threading
import time
import urllib.error
import urllib.request

import pytest

from robot.celular.certificado import _ips_del_certificado, asegurar_certificado
from robot.celular.servidor import Celular, SinImagen
from robot.config import ConfigCelular

JPEG = b"\xff\xd8\xff\xe0" + b"0" * 200 + b"\xff\xd9"


@pytest.fixture
def celular(tmp_path):
    c = Celular(ConfigCelular(puerto=0), carpeta=tmp_path, host="127.0.0.1")
    c.iniciar()
    yield c
    c.detener()


def pedir(c, ruta, datos=None):
    contexto = ssl.create_default_context()
    contexto.check_hostname = False
    contexto.verify_mode = ssl.CERT_NONE  # el certificado es propio
    pedido = urllib.request.Request(f"https://127.0.0.1:{c.puerto}{ruta}", data=datos,
                                    method="POST" if datos is not None else "GET")
    try:
        with urllib.request.urlopen(pedido, context=contexto, timeout=5) as r:
            return r.status, r.read()
    except urllib.error.HTTPError as e:
        return e.code, e.read()


def test_la_pagina_pide_el_codigo(celular):
    assert pedir(celular, "/")[0] == 403
    estado, html = pedir(celular, f"/?t={celular.token}")
    assert estado == 200 and b"Encender ojos" in html and b"__CONFIG__" not in html


def test_recibe_fotos_y_responde_la_emocion(celular):
    celular.emocion = "feliz"
    estado, cuerpo = pedir(celular, f"/cuadro?t={celular.token}", JPEG)
    assert estado == 200 and json.loads(cuerpo)["emocion"] == "feliz"
    assert celular.ultima_foto() == JPEG
    assert pedir(celular, "/foto") == (200, JPEG)
    assert celular.estado()["conectado"] is True


def test_rechaza_codigo_malo_y_lo_que_no_es_jpeg(celular):
    assert pedir(celular, "/cuadro?t=malo", JPEG)[0] == 403
    assert pedir(celular, f"/cuadro?t={celular.token}", b"hola")[0] == 400
    assert celular.fotos_recibidas == 0


def test_cambiar_emocion_desde_el_pc(celular):
    assert pedir(celular, "/emocion?e=dormido", b"")[0] == 200
    assert celular.emocion == "dormido"
    assert pedir(celular, "/emocion?e=aburrido", b"")[0] == 400


def test_foto_nueva_espera_la_siguiente(celular):
    def mandar():
        time.sleep(0.3)
        pedir(celular, f"/cuadro?t={celular.token}", JPEG)
    threading.Thread(target=mandar).start()
    assert celular.foto_nueva(timeout_s=3) == JPEG


def test_sin_iphone_explica_que_hacer(celular):
    with pytest.raises(SinImagen, match="Safari"):
        celular.foto_nueva(timeout_s=0.2)


def test_recibe_voz_y_la_entrega(celular):
    import io
    import wave
    salida = io.BytesIO()
    with wave.open(salida, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(16000)
        w.writeframes(b"\x00\x00" * 1600)
    audio = salida.getvalue()
    assert pedir(celular, f"/voz?t={celular.token}", audio)[0] == 503  # voz apagada
    recibidos = []
    celular.al_recibir_voz = lambda wav, forzado: recibidos.append((wav, forzado))
    assert pedir(celular, f"/voz?t={celular.token}&forzado=1", audio)[0] == 202
    assert recibidos == [(audio, True)]
    assert pedir(celular, f"/voz?t={celular.token}", b"RIFFxxxxNOPE" + b"0" * 40)[0] == 400
    assert pedir(celular, "/voz?t=malo", audio)[0] == 403


def test_frases_por_decir_llegan_en_orden_y_una_vez(celular):
    celular.decir("Hola.")
    celular.decir("Voy a mirar.")
    _, cuerpo = pedir(celular, f"/cuadro?t={celular.token}&ultimo=0", JPEG)
    frases = json.loads(cuerpo)["decir"]
    assert [f["texto"] for f in frases] == ["Hola.", "Voy a mirar."]
    _, cuerpo = pedir(celular, f"/cuadro?t={celular.token}&ultimo={frases[-1]['id']}", JPEG)
    assert json.loads(cuerpo)["decir"] == []


def test_el_codigo_no_cambia_al_reiniciar(tmp_path):
    a = Celular(ConfigCelular(puerto=0), carpeta=tmp_path)
    b = Celular(ConfigCelular(puerto=0), carpeta=tmp_path)
    assert a.token == b.token and len(a.token) >= 10


def test_certificado_incluye_la_ip_y_se_rehace_si_cambia(tmp_path):
    cert, _ = asegurar_certificado(tmp_path, "192.168.1.50")
    assert "192.168.1.50" in _ips_del_certificado(cert)
    cert, _ = asegurar_certificado(tmp_path, "10.0.0.7")
    assert "10.0.0.7" in _ips_del_certificado(cert)


def test_pausa_apaga_la_vista_y_el_oido(celular):
    cambios = []
    celular.al_cambiar_pausa = cambios.append
    recibidos = []
    celular.al_recibir_voz = lambda wav, forzado: recibidos.append(wav)
    pedir(celular, f"/cuadro?t={celular.token}", JPEG)
    celular.decir("Hola.")
    # En pausa el iPhone no manda fotos: solo un pulso, y sigue recibiendo qué decir.
    assert pedir(celular, f"/pulso?t=malo&pausa=1", b"")[0] == 403
    estado, cuerpo = pedir(celular, f"/pulso?t={celular.token}&pausa=1&ultimo=0", b"")
    assert estado == 200 and [f["texto"] for f in json.loads(cuerpo)["decir"]] == ["Hola."]
    assert celular.pausado and cambios == [True]
    assert celular.estado()["en_pausa"] is True and celular.estado()["conectado"] is True
    with pytest.raises(SinImagen, match="pausa"):
        celular.ultima_foto()  # ni siquiera la foto de antes
    with pytest.raises(SinImagen, match="Reanudar"):
        celular.foto_nueva(timeout_s=0.2)
    assert pedir(celular, "/foto")[0] == 404
    # Una frase que alcanzó a salir justo al pausar no llega al robot.
    wav = b"RIFF" + b"\x00" * 4 + b"WAVE" + b"\x00" * 40
    assert pedir(celular, f"/voz?t={celular.token}", wav)[0] == 202 and recibidos == []
    pedir(celular, f"/pulso?t={celular.token}&pausa=1", b"")
    assert cambios == [True]  # avisa solo cuando cambia
    # Al reanudar vuelven las fotos.
    pedir(celular, f"/cuadro?t={celular.token}", JPEG)
    assert not celular.pausado and cambios == [True, False]
    assert celular.ultima_foto() == JPEG


def test_la_espera_de_una_foto_termina_si_pausan(celular):
    def pausar():
        time.sleep(0.2)
        pedir(celular, f"/pulso?t={celular.token}&pausa=1", b"")
    threading.Thread(target=pausar).start()
    inicio = time.monotonic()
    with pytest.raises(SinImagen, match="pausa"):
        celular.foto_nueva(timeout_s=3)
    assert time.monotonic() - inicio < 2


def test_la_pagina_recibe_lo_gastado_hoy(celular):
    celular.gasto_hoy = 0.42
    _, cuerpo = pedir(celular, f"/pulso?t={celular.token}", b"")
    assert json.loads(cuerpo)["gasto_hoy"] == 0.42 and not celular.pausado


def test_el_iphone_informa_sus_voces_y_la_cara_sabe_si_vigila(celular):
    informadas = []
    celular.al_informar_voces = informadas.append
    datos = json.dumps({"voces": [{"nombre": "Paulina", "idioma": "es-MX", "mejorada": True}],
                        "elegida": "Paulina (es-MX)"}).encode()
    assert pedir(celular, "/voces?t=malo", datos)[0] == 403
    assert pedir(celular, f"/voces?t={celular.token}", b"no es json")[0] == 400
    assert pedir(celular, f"/voces?t={celular.token}", datos)[0] == 200
    assert informadas[0]["elegida"] == "Paulina (es-MX)"
    celular.vigilando = True
    _, cuerpo = pedir(celular, f"/pulso?t={celular.token}", b"")
    config = json.loads(cuerpo)
    assert config["vigilando"] is True and config["voz_iphone"] == ""


def test_foto_mas_nueva_para_el_vigia(celular):
    assert celular.foto_mas_nueva(0) is None
    pedir(celular, f"/cuadro?t={celular.token}", JPEG)
    foto, hora = celular.foto_mas_nueva(0)
    assert foto == JPEG and celular.foto_mas_nueva(hora) is None
    pedir(celular, f"/pulso?t={celular.token}&pausa=1", b"")
    assert celular.foto_mas_nueva(0) is None  # en pausa no hay fotos


def test_sabe_que_frase_termino_de_decir_el_iphone(celular):
    id_frase = celular.decir("Tres... dos... uno...")
    assert celular.esperar_dicho(id_frase, 0.1) is False
    def avisar():
        time.sleep(0.2)
        pedir(celular, f"/pulso?t={celular.token}&ultimo={id_frase}&hablado={id_frase}", b"")
    threading.Thread(target=avisar).start()
    assert celular.esperar_dicho(id_frase, 3) is True


def test_destello_y_aviso_al_conectarse(celular):
    conexiones = []
    celular.al_conectar = lambda: conexiones.append(1)
    _, cuerpo = pedir(celular, f"/pulso?t={celular.token}", b"")
    antes = json.loads(cuerpo)["destello"]
    celular.destello()
    _, cuerpo = pedir(celular, f"/cuadro?t={celular.token}", JPEG)
    assert json.loads(cuerpo)["destello"] == antes + 1
    time.sleep(0.2)
    assert conexiones == [1]  # solo la primera vez (luego ya estaba conectado)


def test_las_frases_nuevas_no_se_confunden_tras_reiniciar(tmp_path):
    a = Celular(ConfigCelular(puerto=0), carpeta=tmp_path)
    viejo = a.decir("Hola.")
    time.sleep(0.01)
    b = Celular(ConfigCelular(puerto=0), carpeta=tmp_path)  # el robot se reinició
    nuevo = b.decir("Tres... dos... uno...")
    assert nuevo > viejo  # una página sin recargar (que ya dijo la "vieja") igual la dice
    assert b.config_pagina()["version"] == a.config_pagina()["version"]
