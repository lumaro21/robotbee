"""Qué tan fuerte y cuánta voz trae un audio: para no hacerle caso al ruido ni a las
conversaciones de fondo.

Medido con audios reales del robot: quien le habla de cerca llega a unos -17 a -25 dBFS;
una voz lejana o la tele, a unos -35 dBFS.
"""
from __future__ import annotations

import numpy as np

VENTANA = 480  # 30 ms a 16 kHz


def medir(audio: np.ndarray, con_vad: bool = True) -> dict:
    """{"voz_s": segundos con voz, "nivel_db": qué tan fuerte la voz, "fondo_db": el ruido}."""
    if len(audio) < VENTANA:
        return {"voz_s": 0.0, "nivel_db": -100.0, "fondo_db": -100.0}
    v = audio[: len(audio) // VENTANA * VENTANA].reshape(-1, VENTANA)
    rms = np.sqrt((v.astype(np.float64) ** 2).mean(axis=1) + 1e-12)
    fuerte = np.sort(rms)[-max(1, len(rms) * 3 // 10):].mean()  # el 30 % más fuerte = la voz
    voz_s = len(audio) / 16000
    if con_vad:
        try:  # el detector de voz que trae faster-whisper (Silero)
            from faster_whisper.vad import VadOptions, get_speech_timestamps
            tramos = get_speech_timestamps(audio.astype(np.float32), VadOptions())
            voz_s = sum(t["end"] - t["start"] for t in tramos) / 16000
        except Exception:
            pass
    return {"voz_s": round(voz_s, 2), "nivel_db": round(float(20 * np.log10(fuerte)), 1),
            "fondo_db": round(float(20 * np.log10(np.median(rms))), 1)}
