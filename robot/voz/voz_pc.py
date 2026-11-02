"""La voz de Windows, de respaldo: si el iPhone no está conectado, los avisos salen por el
parlante del PC (el Kalley) con una voz en español."""
from __future__ import annotations

import sys
import threading

_candado = threading.Lock()  # una frase a la vez


def _es_espanol(voz) -> bool:
    try:
        lcid = int(voz.GetAttribute("Language").split(";")[0], 16)
    except (ValueError, AttributeError):
        return False
    return lcid & 0x3FF == 0x0A  # 0x0A = español (México, España, Colombia...)


def decir_en_pc(texto: str) -> None:
    """Dice el texto en voz alta por el PC. Espera a que termine."""
    if sys.platform != "win32":
        raise RuntimeError("La voz del PC solo funciona en Windows.")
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
