"""Música de YouTube con piezas falsas (no abre navegadores ni suena nada)."""
from pathlib import Path

import anyio
import pytest
from mcp import Client

from robot.cuerpo.simulado import CuerpoSimulado
from robot.musica import ErrorMusica, Musica
from robot.servidor_mcp import crear_servidor
from robot.voz.activacion import es_orden_de_parar


def armar(resultados=None, perfil="aparte", ventana_nueva=7):
    lanzados, teclas = [], []
    resultados = [{"id": "T_FkEw27XJ0", "titulo": "De Música Ligera", "canal": "Soda Stereo",
                   "duracion_s": 211}] if resultados is None else resultados
    abiertas = {1, 2}  # ventanas que ya tenías abiertas en el navegador

    def lanzar(args, **kw):
        lanzados.append(args)
        if ventana_nueva is not None:
            abiertas.add(ventana_nueva)

    m = Musica(navegador=Path("navegador.exe"), perfil=perfil, buscar=lambda consulta: resultados,
               tecla=teclas.append, salida=lambda: "Kalley K-SPK200T", lanzar=lanzar,
               ventanas=lambda programa: set(abiertas), esperar=lambda s: None)
    m.cerradas = []
    m._cerrar = lambda hwnd, programa: m.cerradas.append(hwnd)
    return m, lanzados, teclas


def test_con_tu_perfil_y_al_detener_cierra_solo_su_ventana():
    m, lanzados, _ = armar(perfil="Default")
    m.poner("soda stereo")
    args = lanzados[0]
    assert "--profile-directory=Default" in args
    assert not any(a.startswith("--user-data-dir=") for a in args)
    m.controlar("detener")
    assert m.cerradas == [7]  # solo la ventana de música, no las tuyas (1 y 2)


def test_con_tu_perfil_si_no_encuentra_la_ventana_la_pausa():
    m, _, teclas = armar(perfil="Default", ventana_nueva=None)
    m.poner("soda stereo")
    m.controlar("detener")
    assert m.cerradas == [] and teclas == [0xB3]


def test_pone_un_mix_en_una_ventana_aparte():
    m, lanzados, _ = armar()
    r = m.poner("soda stereo")
    assert r == {"sonando": "De Música Ligera", "canal": "Soda Stereo", "mezcla": True,
                 "sale_por": "Kalley K-SPK200T"}
    args = lanzados[0]
    assert "--app=https://www.youtube.com/watch?v=T_FkEw27XJ0&list=RDT_FkEw27XJ0" in args
    assert any(a.startswith("--user-data-dir=") for a in args)  # perfil propio
    assert "--autoplay-policy=no-user-gesture-required" in args


def test_prefiere_chrome_y_si_no_esta_usa_edge(tmp_path, monkeypatch):
    import robot.musica as m
    chrome, edge = tmp_path / "chrome.exe", tmp_path / "msedge.exe"
    edge.write_text("")
    monkeypatch.setattr(m, "NAVEGADORES", {"chrome": [chrome], "edge": [edge]})
    assert m.encontrar_navegador("chrome") == edge  # Chrome no está instalado
    chrome.write_text("")
    assert m.encontrar_navegador("chrome") == chrome
    assert m.encontrar_navegador("edge") == edge
    assert m.carpeta_perfil(chrome).name == "navegador_musica_chrome"


def test_una_sola_cancion_sin_mix():
    m, lanzados, _ = armar()
    m.poner("de música ligera", mezcla=False)
    assert "--app=https://www.youtube.com/watch?v=T_FkEw27XJ0" in lanzados[0]


def test_sin_resultados():
    m, _, _ = armar(resultados=[])
    with pytest.raises(ErrorMusica, match="No encontré nada"):
        m.poner("xyzzy")


def test_controles():
    m, _, teclas = armar()
    with pytest.raises(ErrorMusica, match="No hay música"):
        m.controlar("pausar")
    m.poner("soda stereo")
    m.controlar("siguiente")
    m.controlar("pausar")
    assert teclas == [0xB0, 0xB3]
    assert m.controlar("detener") == {"detenida": True} and m.actual is None


def test_herramientas_de_musica():
    async def prueba():
        m, _, teclas = armar()
        async with Client(crear_servidor(CuerpoSimulado(), musica=m)) as c:
            nombres = {h.name for h in (await c.list_tools()).tools}
            assert {"poner_musica", "controlar_musica", "volumen_musica"} <= nombres
            r = await c.call_tool("poner_musica", {"busqueda": "soda stereo"})
            assert r.structured_content["sale_por"] == "Kalley K-SPK200T"
            r = await c.call_tool("controlar_musica", {"accion": "siguiente"})
            assert not r.is_error and teclas == [0xB0]
            r = await c.call_tool("controlar_musica", {"accion": "bailar"})
            assert r.is_error
    anyio.run(prueba)


@pytest.mark.parametrize("frase, esperado", [
    ("¡Para!", True), ("Para ya", True), ("alto ahí", True), ("detente por favor", True),
    ("Stop.", True), ("para ti", False), ("para siempre", False), ("para mí", False),
    ("pon música para bailar", False), ("para qué sirve esto", False),
])
def test_las_letras_de_canciones_no_frenan_al_robot(frase, esperado):
    assert es_orden_de_parar(frase) is esperado
