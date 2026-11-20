"""El panel del navegador y el aviso de batería baja."""
import json
import random
import time
import urllib.error
import urllib.request

import pytest

from robot.bateria import AvisoBateria
from robot.buscar import Buscador
from robot.config import ConfigExplorar
from robot.cuerpo.simulado import CuerpoSimulado
from robot.mapa_casa import CuerpoConMapa, MapaCasa
from robot.panel import Panel


# --- Batería -----------------------------------------------------------------------------

class CuerpoConBateria:
    def __init__(self):
        self.pct = 80

    def sensores(self):
        return {"bateria_pct": self.pct, "bateria_v": 7.9}


def test_avisa_una_vez_al_20_y_otra_al_10_y_vuelve_a_vigilar_al_recargar():
    cuerpo, dichos = CuerpoConBateria(), []
    b = AvisoBateria(cuerpo, dichos.append, registro=lambda *_: None)
    for pct in (80, 25, 19, 18, 15):
        cuerpo.pct = pct
        b.revisar()
    assert dichos == ["Me queda poca batería: 19 por ciento."]
    cuerpo.pct = 9
    b.revisar()
    b.revisar()
    assert len(dichos) == 2 and "muy poca batería: 9" in dichos[1]
    cuerpo.pct = 95  # pilas nuevas
    b.revisar()
    cuerpo.pct = 18
    b.revisar()
    assert len(dichos) == 3
    assert b.ultima["bateria_pct"] == 18


def test_si_cae_de_golpe_avisa_solo_lo_urgente():
    cuerpo, dichos = CuerpoConBateria(), []
    b = AvisoBateria(cuerpo, dichos.append, registro=lambda *_: None)
    cuerpo.pct = 7
    b.revisar()
    b.revisar()
    assert len(dichos) == 1 and "muy poca" in dichos[0]


def test_si_el_cuerpo_no_responde_lo_anota_sin_avisar():
    class Caido:
        def sensores(self):
            raise ConnectionError("no responde")

    dichos = []
    b = AvisoBateria(Caido(), dichos.append, registro=lambda *_: None)
    b.revisar()
    assert dichos == [] and "no responde" in b.error


# --- Panel ---------------------------------------------------------------------------------

class Asistente:
    def __init__(self):
        self.pedidos = []

    def pedir(self, texto):
        self.pedidos.append(texto)


class Cerebro:
    modelo = "claude-opus-5-5"

    def cambiar_modelo(self, modelo):
        self.modelo = modelo


@pytest.fixture
def panel():
    cuerpo = CuerpoConMapa(CuerpoSimulado(), MapaCasa(None))
    explorador = Buscador(cuerpo, cfg=ConfigExplorar(), registro=lambda *_: None,
                          azar=random.Random(1))
    bateria = AvisoBateria(cuerpo, lambda *_: None, registro=lambda *_: None)
    bateria.revisar()
    guardados = []
    p = Panel(cuerpo, "RobotBee", explorador, Cerebro(), bateria=bateria, asistente=Asistente(),
              leer_registro=lambda: ["[10:00:00] Hola"], guardar_modelo=guardados.append,
              puerto=0)
    url = p.iniciar()
    yield p, url, guardados
    explorador.detener()
    p.detener()


def get(url):
    with urllib.request.urlopen(url, timeout=5) as r:
        return r.status, r.read()


def post(url, datos, cabecera=True):
    pedido = urllib.request.Request(url + "/api/accion", json.dumps(datos).encode(), method="POST")
    pedido.add_header("Content-Type", "application/json")
    if cabecera:
        pedido.add_header("X-Panel", "1")
    try:
        with urllib.request.urlopen(pedido, timeout=10) as r:
            return r.status, json.loads(r.read())
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read())


def test_la_pagina_y_el_estado(panel):
    _, url, _ = panel
    estado, html = get(url + "/")
    assert estado == 200 and b"DETENER" in html
    _, datos = get(url + "/api/estado")
    e = json.loads(datos)
    assert e["nombre"] == "RobotBee" and e["cuerpo"] == "simulado"
    assert e["bateria_pct"] == 100 and e["modelo"]["nombre"] == "Claude Opus 5.5"
    assert len(e["modelos"]) == 4 and e["registro"] == ["[10:00:00] Hola"]
    assert "B" in e["mapa"] or "Todavía" in e["mapa"]


def test_mover_y_detener(panel):
    p, url, _ = panel
    estado, r = post(url, {"que": "avanzar"})
    assert estado == 200 and r["ok"]["completado"] and r["ok"]["avance_cm"] == 20
    estado, r = post(url, {"que": "girar", "grados": -45})
    assert estado == 200 and p.cuerpo.pose()["rumbo_grados"] == -45
    assert post(url, {"que": "detener"}) == (200, {"ok": "Detenido."})


def test_explorar_y_que_mover_a_mano_lo_detenga(panel):
    p, url, _ = panel
    p.explorador.max_pasos = 100000
    estado, r = post(url, {"que": "explorar"})
    assert estado == 200 and p.explorador.activo
    post(url, {"que": "retroceder", "cm": 5})
    assert not p.explorador.activo


def test_ir_a_un_lugar_que_no_conoce_explica(panel):
    _, url, _ = panel
    estado, r = post(url, {"que": "ir", "lugar": "cocina"})
    assert estado == 400 and "Todavía no sé dónde queda la cocina" in r["error"]


def test_decirle_algo_y_cambiar_el_modelo(panel):
    p, url, guardados = panel
    assert post(url, {"que": "decir", "texto": "  qué hora es "}) == (200, {"ok": "Se lo dije."})
    assert p.asistente.pedidos == ["qué hora es"]
    estado, r = post(url, {"que": "modelo", "modelo": "claude-haiku-5-5"})
    assert estado == 200 and p.cerebro.modelo == "claude-haiku-5-5"
    assert guardados == ["claude-haiku-5-5"]
    assert post(url, {"que": "modelo", "modelo": "gpt"})[0] == 400


def test_solo_ordenes_del_propio_panel(panel):
    p, url, _ = panel
    estado, _ = post(url, {"que": "avanzar"}, cabecera=False)  # otra página no puede mandarla
    assert estado == 403 and p.cuerpo.pose()["x_cm"] == 50
    puerto = url.rsplit(":", 1)[1]
    pedido = urllib.request.Request(f"http://127.0.0.1:{puerto}/api/estado",
                                    headers={"Host": f"malicioso.example:{puerto}"})
    with pytest.raises(urllib.error.HTTPError) as e:
        urllib.request.urlopen(pedido, timeout=5)
    assert e.value.code == 403
