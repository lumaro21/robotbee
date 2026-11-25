"""Panel del robot en el navegador del PC: http://127.0.0.1:8766

Muestra el estado (batería, modelo, gasto, iPhone, qué está haciendo), el mapa de la casa y
el registro, y tiene botones para moverlo, detenerlo, explorar, volver o ir a un lugar, y una
caja para escribirle como si le hablaras.

Solo responde en este PC (127.0.0.1): otros aparatos de la red no lo ven. Las órdenes piden
una cabecera propia (X-Panel), que una página de otro sitio no puede mandar.
"""
from __future__ import annotations

import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from robot import modelos
from robot.cuerpo.base import ErrorRobot

PAGINA = Path(__file__).with_name("panel.html")
PASO_CM = 20
GIRO_GRADOS = 45


class Panel:
    def __init__(self, cuerpo, nombre: str = "Robot", explorador=None, cerebro=None,
                 celular=None, bateria=None, asistente=None, gasto=None, leer_registro=None,
                 guardar_modelo=None, puerto: int = 8766, memoria_pc=None) -> None:
        self.memoria_pc = memoria_pc
        self.cuerpo = cuerpo
        self.nombre = nombre
        self.explorador = explorador
        self.cerebro = cerebro
        self.celular = celular
        self.bateria = bateria  # robot.bateria.AvisoBateria (tiene la última lectura)
        self.asistente = asistente
        self.gasto = gasto
        self.leer_registro = leer_registro or (lambda: [])
        self.guardar_modelo = guardar_modelo
        self.puerto = puerto
        self._servidor: ThreadingHTTPServer | None = None

    # --- Lo que muestra ------------------------------------------------------------

    memoria_pc = None  # robot.salud_pc.AvisoMemoria

    def estado(self) -> dict:
        e: dict = {"nombre": self.nombre, "cuerpo": getattr(self.cuerpo, "tipo", "?")}
        if self.memoria_pc is not None and self.memoria_pc.ultima:
            e["pc"] = dict(self.memoria_pc.ultima)
            e["pc"]["programas"] = [list(p) for p in self.memoria_pc.programas]
        b = self.bateria
        if b is not None:
            e["bateria_pct"] = b.ultima.get("bateria_pct")
            e["bateria_v"] = b.ultima.get("bateria_v")
            e["sensores"] = {k: v for k, v in b.ultima.items()
                             if k not in ("bateria_pct", "bateria_v")}
            e["cuerpo_error"] = b.error
        try:
            e["pose"] = self.cuerpo.pose()
        except Exception:
            pass
        if self.explorador is not None:
            e["actividad"] = self.explorador.estado()
        if self.cerebro is not None and hasattr(self.cerebro, "modelo"):
            m = modelos.MODELOS.get(self.cerebro.modelo)
            e["modelo"] = {"id": self.cerebro.modelo, "nombre": m.nombre if m else self.cerebro.modelo}
        else:
            e["modelo"] = None  # sin clave de Anthropic: modo eco
        e["modelos"] = [{"id": m.id, "nombre": m.nombre, "nota": m.nota}
                        for m in modelos.MODELOS.values()]
        if self.gasto is not None:
            e["gasto_hoy"] = self.gasto.hoy()
        voces = getattr(self.celular, "voces_pc", None) if self.celular is not None else None
        if voces is not None and hasattr(voces, "estado"):
            e["elevenlabs"] = voces.estado()
        if self.celular is not None:
            try:
                c = self.celular.estado()
                e["iphone"] = {"conectado": bool(c.get("conectado")),
                               "en_pausa": bool(c.get("pausado") or c.get("en_pausa"))}
            except Exception:
                pass
        try:
            e["mapa"] = self.cuerpo.mapa()
        except Exception:
            e["mapa"] = ""
        mapa = getattr(self.cuerpo, "mapa_casa", None)
        e["lugares"] = sorted({l["lugar"] for l in mapa.lugares}) if mapa is not None else []
        e["registro"] = list(self.leer_registro())[-80:]
        return e

    # --- Lo que hace -----------------------------------------------------------------

    def _a_mano(self) -> None:
        if self.explorador is not None:
            self.explorador.detener()

    def accion(self, datos: dict) -> dict:
        que = datos.get("que")
        if que == "detener":
            self._a_mano()
            self.cuerpo.detener()
            return {"ok": "Detenido."}
        if que in ("avanzar", "retroceder"):
            self._a_mano()
            cm = float(datos.get("cm", PASO_CM)) * (1 if que == "avanzar" else -1)
            return {"ok": self.cuerpo.avanzar(cm).como_dict()}
        if que == "girar":
            self._a_mano()
            return {"ok": self.cuerpo.girar(float(datos.get("grados", GIRO_GRADOS))).como_dict()}
        if que in ("explorar", "volver", "ir"):
            if self.explorador is None:
                raise ErrorRobot("Este robot no tiene el modo de andar solo.")
            if que == "explorar":
                return {"ok": self.explorador.iniciar()}
            if que == "volver":
                return {"ok": self.explorador.volver()}
            return {"ok": self.explorador.ir_a(str(datos.get("lugar", "")))}
        if que == "decir":
            texto = " ".join(str(datos.get("texto", "")).split())
            if not texto:
                raise ErrorRobot("Escribe qué quieres decirle.")
            if self.asistente is None:
                raise ErrorRobot("El robot no está escuchando órdenes ahora.")
            self.asistente.pedir(texto)
            return {"ok": "Se lo dije."}
        if que == "modelo":
            modelo = str(datos.get("modelo", ""))
            if modelo not in modelos.MODELOS:
                raise ErrorRobot(f"Modelo desconocido: {modelo}")
            if self.cerebro is None or not hasattr(self.cerebro, "cambiar_modelo"):
                raise ErrorRobot("Sin clave de Anthropic no hay modelo que cambiar.")
            self.cerebro.cambiar_modelo(modelo)
            if self.guardar_modelo is not None:
                self.guardar_modelo(modelo)
            return {"ok": f"Ahora pienso con {modelos.MODELOS[modelo].nombre}."}
        raise ErrorRobot(f"No sé hacer «{que}».")

    # --- El servidor -------------------------------------------------------------------

    def iniciar(self) -> str:
        panel = self

        class Manejador(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def _host_ok(self) -> bool:
                # Contra trucos de DNS: solo vale si lo abrieron como 127.0.0.1 o localhost
                host = (self.headers.get("Host") or "").split(":")[0]
                return host in ("127.0.0.1", "localhost")

            def _responder(self, codigo: int, cuerpo: bytes, tipo: str) -> None:
                self.send_response(codigo)
                self.send_header("Content-Type", tipo)
                self.send_header("Content-Length", str(len(cuerpo)))
                self.send_header("Cache-Control", "no-store")
                self.end_headers()
                self.wfile.write(cuerpo)

            def _json(self, codigo: int, datos: dict) -> None:
                self._responder(codigo, json.dumps(datos, ensure_ascii=False, default=str)
                                .encode("utf-8"), "application/json; charset=utf-8")

            def do_GET(self):
                if not self._host_ok():
                    return self._json(403, {"error": "Abre el panel como http://127.0.0.1"})
                if self.path in ("/", "/index.html"):
                    return self._responder(200, PAGINA.read_bytes(), "text/html; charset=utf-8")
                if self.path == "/api/estado":
                    return self._json(200, panel.estado())
                self._json(404, {"error": "No existe"})

            def do_POST(self):
                if not self._host_ok() or self.headers.get("X-Panel") != "1":
                    return self._json(403, {"error": "Solo desde el panel de este PC"})
                if self.path != "/api/accion":
                    return self._json(404, {"error": "No existe"})
                try:
                    largo = int(self.headers.get("Content-Length") or 0)
                    datos = json.loads(self.rfile.read(largo).decode("utf-8") or "{}")
                    self._json(200, panel.accion(datos))
                except (ErrorRobot, ValueError, TypeError) as e:
                    self._json(400, {"error": str(e)})
                except Exception as e:  # que un error raro no tumbe el panel
                    self._json(500, {"error": f"{type(e).__name__}: {e}"})

        self._servidor = ThreadingHTTPServer(("127.0.0.1", self.puerto), Manejador)
        self._servidor.daemon_threads = True
        threading.Thread(target=self._servidor.serve_forever, name="panel", daemon=True).start()
        return f"http://127.0.0.1:{self._servidor.server_address[1]}"

    def detener(self) -> None:
        if self._servidor is not None:
            self._servidor.shutdown()
            self._servidor.server_close()
