"""Control del robot desde la terminal, para probar sin Claude.

    python -m robot.cli prueba            # revisa la conexión, lee sensores, pita y muestra ojos
    python -m robot.cli prueba --mover    # además mueve un poco las ruedas
    python -m robot.cli avanzar 20
    python -m robot.cli girar -90
    python -m robot.cli sensores
    python -m robot.cli expresar feliz
    python -m robot.cli --cuerpo simulado prueba --mover
    python -m robot.cli explorar          # anda solo esquivando obstáculos; Ctrl+C lo detiene
    python -m robot.cli calibrar          # mide cuánto avanza y gira de verdad, y corrige
    python -m robot.cli --cuerpo simulado explorar --pasos 60
"""
from __future__ import annotations

import argparse
import json
import sys
import time

from robot.config import cargar_config
from robot.cuerpo import ErrorRobot, crear_cuerpo
from robot.cuerpo.base import COLORES_LUZ, EMOCIONES


def mostrar(valor) -> None:
    if isinstance(valor, dict):
        print(json.dumps(valor, ensure_ascii=False, indent=2))
    else:
        print(valor)


def prueba(cuerpo, mover: bool) -> None:
    print("1. Conectando...")
    mostrar(cuerpo.info())
    print("\n2. Sensores:")
    mostrar(cuerpo.sensores())
    print("\n3. Luz verde, dos pitidos y ojos felices")
    cuerpo.luz("verde")
    cuerpo.pitar(660, 150)
    time.sleep(0.2)
    cuerpo.pitar(880, 150)
    cuerpo.expresar("feliz")
    if not mover:
        print("\n4. Sin movimiento. Para mover las ruedas usa --mover, con el robot en el piso "
              "y espacio libre alrededor.")
        return
    print("\n4. Movimiento: 10 cm adelante, 10 cm atrás, 90° a la derecha y de vuelta")
    for nombre, accion in (("avanzar 10", lambda: cuerpo.avanzar(10)),
                           ("avanzar -10", lambda: cuerpo.avanzar(-10)),
                           ("girar 90", lambda: cuerpo.girar(90)),
                           ("girar -90", lambda: cuerpo.girar(-90))):
        m = accion()
        print(f"   {nombre}: {m.motivo}, avanzó {m.avance_cm} cm, giró {m.giro_grados}°")
    print("\nPosición estimada:", cuerpo.pose())


def _numero(pregunta: str, por_defecto: float, preguntar=input) -> float:
    while True:
        r = preguntar(pregunta).strip().replace(",", ".")
        if not r:
            return por_defecto
        try:
            return float(r)
        except ValueError:
            print("Escribe solo un número, por ejemplo 95 o -10.")


def calibrar(cuerpo, cfg, preguntar=input, guardar=None) -> dict:
    """Ajusta el diámetro de las ruedas (con 1 m de avance) y la separación entre ellas (con
    una vuelta completa), según lo que la persona mide. Así el robot sabe dónde está."""
    if guardar is None:
        from robot.config import guardar_valor
        guardar = lambda clave, valor: guardar_valor("ev3", clave, valor)  # noqa: E731
    e = cfg.ev3
    print("Calibrar: pon el robot en el piso con 1,2 m libres adelante. Marca con cinta dónde "
          "está su rueda delantera y hacia dónde mira (por ejemplo, una línea en el piso).")
    preguntar("Presiona Enter cuando esté listo... ")
    print("\n1/2 Distancia: voy a avanzar 100 cm.")
    m = cuerpo.avanzar(100, 30)
    if not m.completado:
        print(f"Me detuve antes ({m.motivo}): busca un lugar más despejado y vuelve a probar.")
        return {}
    real = _numero("¿Cuántos centímetros avanzó de verdad? (Enter = 100) ", 100, preguntar)
    diametro = round(e.diametro_rueda_cm * real / 100, 3)
    e.diametro_rueda_cm = diametro  # para que la prueba del giro ya use el diámetro bueno
    print(f"   Diámetro de rueda: {diametro} cm.")
    preguntar("\n2/2 Giro: ponlo otra vez mirando la marca y presiona Enter... ")
    print("   Voy a dar una vuelta completa (360°) a la derecha.")
    m = cuerpo.girar(360, 25)
    if not m.completado:
        print(f"Me detuve antes ({m.motivo}): vuelve a probar en un lugar más despejado.")
        return {"diametro_rueda_cm": diametro}
    error = _numero("¿Quedó mirando igual? Si giró DE MÁS, escribe cuántos grados (ej. 20); si "
                    "le FALTÓ, en negativo (ej. -15). Enter = quedó igual: ", 0, preguntar)
    if not -180 < error < 180:
        print("Ese error es demasiado grande: revisa que las ruedas no patinen y vuelve a probar.")
        return {"diametro_rueda_cm": diametro}
    separacion = round(e.distancia_entre_ruedas_cm * 360 / (360 + error), 3)
    e.distancia_entre_ruedas_cm = separacion
    print(f"   Separación entre ruedas: {separacion} cm.")
    for clave, valor in (("diametro_rueda_cm", diametro), ("distancia_entre_ruedas_cm", separacion)):
        guardar(clave, valor)
    print("\nListo: lo guardé en robot.toml. Reinicia el robot para que lo use. Si quieres "
          "comprobarlo, corre calibrar otra vez: debería quedar casi exacto.")
    return {"diametro_rueda_cm": diametro, "distancia_entre_ruedas_cm": separacion}


def explorar(cuerpo, cfg, pasos: int | None) -> None:
    from robot.explorar import Explorador
    explorador = Explorador(cuerpo, cfg.explorar, max_pasos=pasos,
                            registro=lambda t: print(t, flush=True),
                            decir=lambda t: print(f"(diría) {t}", flush=True))
    explorador.iniciar()
    print("Explorando. Presiona Ctrl+C para detenerlo.", flush=True)
    try:
        while explorador.activo:
            time.sleep(0.2)
    except KeyboardInterrupt:
        print("\nDeteniendo...", flush=True)
        explorador.detener()
    mostrar(explorador.estado())
    print(cuerpo.mapa())


def main(argv=None) -> int:
    p = argparse.ArgumentParser(prog="python -m robot.cli", description="Control del robot")
    p.add_argument("--cuerpo", default="ev3", choices=["ev3", "simulado"])
    sub = p.add_subparsers(dest="orden", required=True)
    s = sub.add_parser("prueba", help="revisión completa del robot")
    s.add_argument("--mover", action="store_true", help="también mueve las ruedas")
    sub.add_parser("estado")
    sub.add_parser("sensores")
    sub.add_parser("detener")
    sub.add_parser("calibrar", help="mide cuánto avanza y gira de verdad, y corrige robot.toml")
    s = sub.add_parser("explorar", help="anda solo esquivando obstáculos (Ctrl+C lo detiene)")
    s.add_argument("--pasos", type=int, help="se detiene solo después de estos pasos")
    sub.add_parser("avanzar").add_argument("cm", type=float)
    sub.add_parser("girar").add_argument("grados", type=float)
    sub.add_parser("expresar").add_argument("emocion", choices=EMOCIONES)
    sub.add_parser("luz").add_argument("color", choices=COLORES_LUZ)
    s = sub.add_parser("pitar")
    s.add_argument("frecuencia", type=int, nargs="?", default=880)
    s.add_argument("ms", type=int, nargs="?", default=200)
    a = p.parse_args(argv)

    cfg = cargar_config()
    cuerpo = crear_cuerpo(a.cuerpo, cfg)
    try:
        if a.orden == "prueba":
            prueba(cuerpo, a.mover)
        elif a.orden == "estado":
            mostrar(cuerpo.info())
        elif a.orden == "sensores":
            mostrar(cuerpo.sensores())
        elif a.orden == "detener":
            cuerpo.detener()
        elif a.orden == "calibrar":
            calibrar(cuerpo, cfg)
        elif a.orden == "explorar":
            explorar(cuerpo, cfg, a.pasos)
        elif a.orden == "avanzar":
            mostrar(cuerpo.avanzar(a.cm).como_dict())
        elif a.orden == "girar":
            mostrar(cuerpo.girar(a.grados).como_dict())
        elif a.orden == "expresar":
            cuerpo.expresar(a.emocion)
        elif a.orden == "luz":
            cuerpo.luz(a.color)
        elif a.orden == "pitar":
            cuerpo.pitar(a.frecuencia, a.ms)
    except ErrorRobot as e:
        print(f"Error: {e}")
        return 1
    finally:
        cuerpo.cerrar()
    return 0


if __name__ == "__main__":
    sys.exit(main())
