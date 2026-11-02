"""Conectar el robot con tu cuenta de Google.

    python -m robot.google autorizar   # abre el navegador para que apruebes los permisos
    python -m robot.google probar      # muestra tu agenda de hoy, pendientes y correos sin leer
"""
import json
import sys
from datetime import datetime, timedelta

from robot.google.cuenta import CREDENCIALES, ErrorGoogle, autorizar, cargar_cuenta


def probar() -> None:
    cuenta = cargar_cuenta()
    if cuenta is None:
        print("Todavía no está autorizado: python -m robot.google autorizar")
        return
    print(f"Cuenta: {cuenta.correo}")
    hoy = datetime.now().replace(hour=0, minute=0, second=0, microsecond=0)
    hasta = hoy + timedelta(days=2)
    print("\nAgenda de hoy y mañana:")
    print(json.dumps(cuenta.eventos(hoy.isoformat(), hasta.isoformat()), ensure_ascii=False, indent=2))
    print("\nPendientes:")
    print(json.dumps(cuenta.pendientes()[:5], ensure_ascii=False, indent=2))
    print("\nCorreos sin leer (solo remitente y asunto):")
    for c in cuenta.buscar_correos("in:inbox is:unread", 3):
        print(f"- {c['de']}: {c['asunto']}")


def main() -> int:
    sys.stdout.reconfigure(errors="replace")
    orden = (sys.argv[1:] or ["probar"])[0]
    try:
        if orden == "autorizar":
            if not CREDENCIALES.exists():
                print(f"Falta el archivo de Google Cloud: {CREDENCIALES}")
                return 1
            print(f"Autorizado: {autorizar()}")
        elif orden == "probar":
            probar()
        else:
            print(__doc__)
            return 2
    except ErrorGoogle as e:
        print(f"Error: {e}")
        return 1
    return 0


sys.exit(main())
