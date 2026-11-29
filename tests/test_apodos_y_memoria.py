"""Responde a varios nombres (RobotBee, Roberto, Bee) y avisa si el PC se queda sin memoria."""
from robot.config import ConfigPC
from robot.salud_pc import AvisoMemoria
from robot.voz.activacion import Activacion


def test_responde_a_cualquiera_de_sus_nombres():
    a = Activacion("RobotBee", apodos=["Roberto", "Bee"])
    for texto, pedido in [("Hey RobotBee, ¿qué ves?", "¿qué ves?"),
                          ("Roberto, ¿qué hora es?", "¿qué hora es?"),
                          ("Oye Roberto cuéntame un chiste", "cuéntame un chiste"),
                          ("Bee, ¿qué hora es?", "¿qué hora es?"),
                          ("Oye Bee, baila", "baila"),
                          ("Hey, B, ¿qué tal?", "¿qué tal?"),
                          ("Robot B, hola", "hola")]:
        assert a.revisar(texto, ahora=0) == pedido, texto
        assert a.via == "nombre"


def test_un_apodo_corto_no_lo_despierta_por_accidente():
    a = Activacion("RobotBee", apodos=["Roberto", "Bee"])
    for texto in ("Vi una película ayer", "Beso para ti", "B de burro", "Ruperto vino ayer",
                  "Le dije a Juan que bee"):
        assert a.revisar(texto, ahora=0) is None, texto


def test_un_apodo_que_es_palabra_comun_solo_cuando_lo_llaman():
    a = Activacion("RobotBee", apodos=["Roberto", "Bee", "Gordo"])
    for texto, pedido in [("Gordo, ¿qué hora es?", "¿qué hora es?"), ("Oye gordo, baila", "baila"),
                          ("¿Gordo?", ""), ("Hola gordo", ""),
                          ("Roberto cuéntame un chiste", "cuéntame un chiste")]:
        assert a.revisar(texto, ahora=0) == pedido, texto
    for texto in ("Qué gordo está el perro", "Estoy gordo", "Gordo es mi gato",
                  "El gordo de mi primo vino"):
        assert a.revisar(texto, ahora=0) is None, texto


def test_sin_apodos_sigue_igual():
    a = Activacion("RobotBee")
    assert a.revisar("Hey RobotBee, ven", ahora=0) == "ven"
    assert a.revisar("Bee, ven", ahora=0) is None  # sin apodos, "Bee" solo no es su nombre


def test_el_cerebro_sabe_sus_otros_nombres():
    from robot.cerebro import Cerebro
    from tests.test_conversacion import ClienteEnVivo, Servidor
    c = Cerebro(Servidor(), "RobotBee", cliente=ClienteEnVivo(), registro=lambda *_: None,
                apodos=["Roberto", "Bee"])
    assert "También te llaman Roberto o Bee: son apodos de cariño" in c.sistema


def memoria(libres, cfg=None):
    lecturas = iter(libres)
    dichos, reloj = [], [0.0]
    a = AvisoMemoria(dichos.append, registro=lambda *_: None, cfg=cfg or ConfigPC(),
                     leer=lambda: {"libre_mb": next(lecturas), "total_mb": 8000, "usado_pct": 90},
                     programas=lambda: [("Chrome", 3000), ("VS Code", 2900)],
                     reloj=lambda: reloj[0])
    return a, dichos, reloj


def test_avisa_si_la_memoria_sigue_baja_y_nombra_que_cerrar():
    a, dichos, reloj = memoria([600, 2000, 600, 500, 400, 450])
    assert a.revisar() is None  # un momento bajo pasa solo
    assert a.revisar() is None and not a.ultima["baja"]
    assert a.revisar() is None
    assert "cierra Chrome o VS Code" in a.revisar()  # sigue baja: avisa
    reloj[0] += 60
    assert a.revisar() is None  # no lo repite enseguida
    reloj[0] += 31 * 60
    assert a.revisar() is not None
    assert len(dichos) == 2 and a.ultima["baja"]


def test_se_puede_apagar_el_aviso():
    a, dichos, _ = memoria([100] * 5, ConfigPC(avisar_memoria=False))
    for _ in range(5):
        a.revisar()
    assert dichos == [] and a.ultima["baja"]


def test_lee_la_memoria_de_verdad():
    a = AvisoMemoria(lambda t: None, registro=lambda *_: None)
    assert a.resumen().startswith("PC: ")
    a.revisar()
    assert a.ultima["total_mb"] > 0


def test_si_lo_llaman_mientras_piensa_contesta_ya():
    import threading
    import time

    from robot import frases
    from tests.test_conversacion import CerebroEnVivo, armar, esperar

    soltar = threading.Event()
    cerebro = CerebroEnVivo(["Listo, ya llegué."])
    cerebro.antes_de_cada = lambda parte: soltar.wait(5)  # Claude se queda esperando al EV3
    a, celular, _ = armar(cerebro=cerebro)
    celular.al_recibir_voz(b"Robot, ve a la cocina", False)
    assert esperar(lambda: a._pensando)
    celular.al_recibir_voz(b"Robot", False)  # lo llaman mientras tanto
    assert esperar(lambda: any(f in frases.FRASES["ocupado"] for f in celular.frases))
    soltar.set()
    assert esperar(lambda: "Listo, ya llegué." in celular.frases)
    time.sleep(0.1)
    assert len(cerebro.pedidos) == 1  # el llamado no hizo fila
    a.detener()


def test_el_arranque_del_robot_se_puede_importar():
    """Un error de sintaxis en __main__ no se nota hasta reiniciar el robot: que lo pille esto."""
    import importlib
    importlib.import_module("robot.__main__")


def test_entiende_su_nombre_mal_escrito_despues_de_hey():
    a = Activacion("RobotBee", apodos=["Roberto", "Bee", "Gordo"])
    a.excluir |= {"romero", "lu"}
    for texto, pedido in [("Hey Rodby, baila.", "baila."), ("Hei, Rodney.", ""),
                          ("¡Hey, Rosby!", ""), ("Hey Rocky, ¿qué hora es?", "¿qué hora es?")]:
        assert a.revisar(texto, ahora=0) == pedido, texto
    for texto in ("Rodney vino ayer", "Hola Rodrigo", "¡Hey, Rodríguez!",
                  "Hola Romero, ¿cómo estás?", "Romero, ven", "Oye Rosa, ven", "Hey ropa"):
        assert a.revisar(texto, ahora=0) is None, texto


def test_avisa_claro_si_se_llego_al_limite_de_gasto_del_mes():
    import anthropic

    from robot.cerebro import _vuelve_el, explicar_error
    mensaje = ("Error code: 400 - {'type': 'error', 'error': {'type': 'invalid_request_error', "
               "'message': 'You have reached your specified API usage limits. You will regain "
               "access on 2026-12-01 at 00:00 UTC.'}}")
    e = anthropic.BadRequestError.__new__(anthropic.BadRequestError)  # sin red: solo el mensaje
    Exception.__init__(e, mensaje)
    frase = explicar_error(e)
    assert frase.startswith("Llegué al límite de gasto de Claude")
    assert _vuelve_el(mensaje) in frase and "consola de Claude" in frase
    assert _vuelve_el("sin fecha") == ""
