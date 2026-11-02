"""Frases amables y la foto con conteo."""
import random
from datetime import datetime

import pytest

from robot import frases
from robot.celular.servidor import SinImagen
from robot.fotos import foto_posada


def test_no_repite_la_misma_frase_dos_veces_seguidas():
    azar = random.Random(3)
    dichas = [frases.elegir("llamado", azar) for _ in range(30)]
    assert all(a != b for a, b in zip(dichas, dichas[1:]))
    assert set(dichas) <= set(frases.FRASES["llamado"])


@pytest.mark.parametrize("hora, momento", [(7, "manana"), (15, "tarde"), (21, "noche"), (2, "noche")])
def test_saludo_segun_la_hora(hora, momento):
    texto = frases.saludo(["Lu"], datetime(2026, 11, 2, hora, 0), random.Random(0))
    posibles = [s.format(nombre="Lu") for s in frases.SALUDOS[momento] + frases.SALUDOS["siempre"]]
    assert texto in posibles


def test_saludo_a_varias_personas():
    assert "Lu y Ana" in frases.saludo(["Lu", "Ana"])
    assert "Lu, Ana y Ana" in frases.saludo(["Lu", "Ana", "Ana"])


class CelularConteo:
    def __init__(self, camara=True):
        self.camara, self.emocion = camara, "neutral"
        self.eventos = []

    def ultima_foto(self):
        if not self.camara:
            raise SinImagen("La cámara está en pausa.")
        return b"vieja"

    def decir(self, texto):
        self.eventos.append(texto)
        return len(self.eventos)

    def esperar_dicho(self, id_frase, timeout_s):
        self.eventos.append(f"(espera que termine la frase {id_frase})")
        return True

    def foto_nueva(self):
        self.eventos.append("(foto)")
        return b"nueva"

    def destello(self):
        self.eventos.append("(destello)")


def test_cuenta_y_toma_la_foto_al_decir_whiskey():
    c = CelularConteo()
    assert foto_posada(c) == b"nueva" and c.emocion == "feliz"
    aviso, conteo, whiskey, espera, foto, destello = c.eventos
    assert aviso in frases.FRASES["foto_aviso"] and conteo == "Tres... dos... uno..."
    assert whiskey == "¡Whiskey!" and espera == "(espera que termine la frase 2)"
    assert (foto, destello) == ("(foto)", "(destello)")  # la foto, justo después de contar


def test_sin_camara_no_empieza_a_contar():
    c = CelularConteo(camara=False)
    with pytest.raises(SinImagen):
        foto_posada(c)
    assert c.eventos == []
