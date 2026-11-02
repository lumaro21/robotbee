"""Cuerpos disponibles. Todos cumplen la interfaz de base.Cuerpo."""
from __future__ import annotations

from robot.config import Config
from robot.cuerpo.base import Cuerpo, ErrorRobot, Movimiento


def crear_cuerpo(tipo: str, cfg: Config) -> Cuerpo:
    if tipo == "simulado":
        from robot.cuerpo.simulado import CuerpoSimulado
        return CuerpoSimulado(distancia_seguridad_cm=cfg.distancia_seguridad_cm)
    if tipo == "ev3":
        if cfg.ev3.conexion == "red":
            from robot.cuerpo.ev3_red import CuerpoEV3Red
            return CuerpoEV3Red(cfg)
        from robot.cuerpo.ev3 import CuerpoEV3
        return CuerpoEV3(cfg)
    raise ValueError(f'Cuerpo desconocido: "{tipo}". Usa "ev3" o "simulado".')


__all__ = ["Cuerpo", "ErrorRobot", "Movimiento", "crear_cuerpo"]
