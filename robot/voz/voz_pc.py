"""La voz de Windows (o del Mac), de respaldo: si el iPhone no está conectado, los avisos salen por el
parlante del PC (el Kalley) con una voz en español."""
from __future__ import annotations

import re
import subprocess
import sys
import threading

_candado = threading.Lock()  # una frase a la vez


def _es_espanol(voz) -> bool:
    try:
        lcid = int(voz.GetAttribute("Language").split(";")[0], 16)
    except (ValueError, AttributeError):
        return False
    return lcid & 0x3FF == 0x0A  # 0x0A = español (México, España, Colombia...)


def _voz_mac(lista: str) -> str | None:
    """De lo que imprime «say -v ?», una voz en español: Paulina o Mónica si están."""
    voces = re.findall(r"^(.+?)\s+es[_-]\w+\s+#", lista, re.MULTILINE)
    return next((v for v in voces if v.startswith(("Paulina", "Mónica"))),
                voces[0] if voces else None)


def _decir_en_mac(texto: str) -> None:
    lista = subprocess.run(["say", "-v", "?"], capture_output=True, text=True,
                           encoding="utf-8", timeout=20).stdout
    voz = _voz_mac(lista)
    # El texto va por la entrada: así una frase que empiece con "-" no parece una opción
    subprocess.run(["say", *(["-v", voz] if voz else [])], input=texto, text=True,
                   encoding="utf-8", check=True, timeout=120)


def decir_en_pc(texto: str) -> None:
    """Dice el texto en voz alta por el PC. Espera a que termine."""
    if sys.platform == "darwin":
        with _candado:
            _decir_en_mac(texto)
        return
    if sys.platform != "win32":
        raise RuntimeError("La voz del PC solo funciona en Windows y en Mac.")
    import comtypes
    import comtypes.client
    with _candado:
        comtypes.CoInitialize()
        try:
            voz = comtypes.client.CreateObject("SAPI.SpVoice", dynamic=True)
            voces = voz.GetVoices()
            for i in range(voces.Count):
                if _es_espanol(voces.Item(i)):
                    voz.Voice = voces.Item(i)
                    break
            voz.Speak(texto)
        finally:
            comtypes.CoUninitialize()
