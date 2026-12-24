"""Lo que cambia en un Mac: música sin teclas de Windows, volumen y voz."""
import subprocess
from pathlib import Path

import pytest

import robot.musica as mm
from robot.musica import ErrorMusica, MusicaMac
from robot.voz import voz_pc


@pytest.fixture
def musica(tmp_path, monkeypatch):
    monkeypatch.setattr(mm, "CARPETA_DATOS", tmp_path)
    lanzados, ahora = [], [100.0]
    m = MusicaMac(Path("Google Chrome"), reloj=lambda: ahora[0], salida=lambda: "Mac",
                  buscar=lambda c: [{"id": "abc", "titulo": "T", "canal": "C", "duracion_s": 200}],
                  lanzar=lambda args, **kw: lanzados.append(args))
    return m, lanzados, ahora


def test_pausar_y_seguir_vuelve_donde_iba(musica):
    m, lanzados, ahora = musica
    m.poner("algo")
    assert any(a.startswith("--user-data-dir=") for a in lanzados[0])
    ahora[0] += 42
    m.controlar("pausar")
    ahora[0] += 500  # el tiempo en pausa no cuenta
    m.controlar("pausar")
    m.controlar("seguir")
    m.controlar("seguir")  # ya está sonando: no abre otra
    assert len(lanzados) == 2 and any(a.endswith("&t=42s") for a in lanzados[1])
    ahora[0] += 10
    m.controlar("pausar")
    m.controlar("seguir")
    assert any(a.endswith("&t=52s") for a in lanzados[2])


def test_pasada_la_primera_cancion_empieza_de_nuevo(musica):
    m, lanzados, ahora = musica
    m.poner("algo")
    ahora[0] += 900
    m.controlar("pausar")
    m.controlar("seguir")
    assert not any("&t=" in a for a in lanzados[1])


def test_siguiente_lo_explica_y_detener_funciona(musica):
    m, _, _ = musica
    with pytest.raises(ErrorMusica, match="No hay música"):
        m.controlar("pausar")
    m.poner("algo")
    with pytest.raises(ErrorMusica, match="En el Mac"):
        m.controlar("siguiente")
    assert m.controlar("detener") == {"detenida": True} and m.actual is None


def test_volumen_del_mac(monkeypatch):
    ordenes, salida = [], ["37\n"]

    def correr(args, **kw):
        ordenes.append(args)
        return subprocess.CompletedProcess(args, 0, salida[0], "")

    monkeypatch.setattr(mm.sys, "platform", "darwin")
    monkeypatch.setattr(mm.subprocess, "run", correr)
    assert mm.poner_volumen(150) == 100
    assert ordenes[0] == ["osascript", "-e", "set volume output volume 100"]
    assert mm.leer_volumen() == 37
    salida[0] = "missing value\n"
    with pytest.raises(ErrorMusica, match="volumen"):
        mm.leer_volumen()


def test_escoge_una_voz_en_espanol():
    lista = ("Albert              en_US    # Hello! My name is Albert.\n"
             "Eddy (Spanish (Mexico)) es_MX    # ¡Hola! Me llamo Eddy.\n"
             "Paulina             es_MX    # ¡Hola! Me llamo Paulina.\n")
    assert voz_pc._voz_mac(lista) == "Paulina"
    assert voz_pc._voz_mac(lista.replace("Paulina", "Juan")) == "Eddy (Spanish (Mexico))"
    assert voz_pc._voz_mac("Albert    en_US    # Hello!") is None
