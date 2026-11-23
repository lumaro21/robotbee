"""El mapa de la casa: lo que el robot va aprendiendo al moverse, guardado entre días.

La casa se divide en cuadritos de 10 cm. Cada cuadrito puede estar:
- libre: el robot pasó por ahí, o su sensor de distancia vio a través;
- ocupado: el sensor vio algo ahí, o chocó;
- hueco: el sensor del piso vio un borde (una escalera). Nunca se pasa por ahí;
- sin conocer.
También guarda los lugares que reconoció (cocina, sala...) con su posición.

Las posiciones son respecto a la BASE: donde estaba el robot (y hacia dónde miraba) cuando
arrancó el programa. Para que el mapa sirva de un día para otro, hay que encender el robot
siempre en el mismo sitio y mirando al mismo lado.

ruta() busca el camino más corto por el mapa (A*), lejos de lo ocupado.
"""
from __future__ import annotations

import heapq
import json
import math
import threading
from pathlib import Path

from robot.config import RAIZ

ARCHIVO = RAIZ / "datos" / "mapa_casa.json"
CELDA_CM = 10
RADIO_ROBOT_CM = 12  # para no planear rutas pegadas a las paredes
ALCANCE_INFRARROJO_CM = 68  # el infrarrojo no ve más allá: más que esto = "nada a la vista"
ALCANCE_ULTRASONIDO_CM = 250
MISMO_LUGAR_CM = 150
COSTO_DESCONOCIDO = 3  # pasar por donde nunca estuvo cuesta más que por lo ya conocido
MAX_NODOS = 60000


class MapaCasa:
    def __init__(self, archivo: Path | None = ARCHIVO, celda_cm: float = CELDA_CM) -> None:
        self.archivo = archivo  # None = solo en memoria (pruebas)
        self.celda = celda_cm
        self.libre: dict[tuple[int, int], int] = {}
        self.ocupado: dict[tuple[int, int], int] = {}
        self.huecos: set[tuple[int, int]] = set()
        self.lugares: list[dict] = []
        self._candado = threading.RLock()
        self._cambios = 0
        self._cargar()

    # --- Guardar y cargar ------------------------------------------------------

    def _cargar(self) -> None:
        if self.archivo is None or not self.archivo.exists():
            return
        try:
            datos = json.loads(self.archivo.read_text(encoding="utf-8"))
            if datos.get("celda_cm") != self.celda:
                return  # otro tamaño de cuadrito: mejor empezar de cero
            celda = lambda k: tuple(int(v) for v in k.split(","))  # noqa: E731
            self.libre = {celda(k): v for k, v in datos.get("libre", {}).items()}
            self.ocupado = {celda(k): v for k, v in datos.get("ocupado", {}).items()}
            self.huecos = {celda(k) for k in datos.get("huecos", [])}
            self.lugares = list(datos.get("lugares", []))
        except (OSError, ValueError, AttributeError):
            pass  # un archivo dañado no debe impedir arrancar

    def guardar(self) -> None:
        if self.archivo is None:
            return
        with self._candado:
            texto = lambda c: f"{c[0]},{c[1]}"  # noqa: E731
            datos = {"celda_cm": self.celda,
                     "libre": {texto(k): v for k, v in self.libre.items()},
                     "ocupado": {texto(k): v for k, v in self.ocupado.items() if v},
                     "huecos": [texto(k) for k in sorted(self.huecos)],
                     "lugares": self.lugares}
            self._cambios = 0
        try:
            self.archivo.parent.mkdir(parents=True, exist_ok=True)
            temporal = self.archivo.with_suffix(".tmp")
            temporal.write_text(json.dumps(datos), encoding="utf-8")
            temporal.replace(self.archivo)
        except OSError:
            pass

    def _cambio(self) -> None:
        self._cambios += 1
        if self._cambios >= 25:  # cada tanto, para no perder lo aprendido si se apaga
            self.guardar()

    def borrar(self) -> None:
        with self._candado:
            self.libre, self.ocupado, self.huecos, self.lugares = {}, {}, set(), []
        self.guardar()

    # --- Aprender ----------------------------------------------------------------

    def _c(self, x: float, y: float) -> tuple[int, int]:
        return (math.floor(x / self.celda), math.floor(y / self.celda))

    def _segmento(self, x0, y0, x1, y1):
        pasos = max(1, int(math.hypot(x1 - x0, y1 - y0) / (self.celda / 2)))
        for i in range(pasos + 1):
            t = i / pasos
            yield x0 + (x1 - x0) * t, y0 + (y1 - y0) * t

    def recorrer(self, x0: float, y0: float, x1: float, y1: float) -> None:
        """El robot pasó de (x0, y0) a (x1, y1): todo eso está libre (con su ancho)."""
        with self._candado:
            vecinos = range(-1, 2)
            for x, y in self._segmento(x0, y0, x1, y1):
                cx, cy = self._c(x, y)
                for dx in vecinos:
                    for dy in vecinos:
                        c = (cx + dx, cy + dy)
                        self.libre[c] = self.libre.get(c, 0) + 3
                        self.ocupado.pop(c, None)  # si estaba ocupado, ya no (lo movieron)
            self._cambio()

    def ver(self, x: float, y: float, rumbo: float, distancia: float, alcance: float,
            radio: float = RADIO_ROBOT_CM - 4) -> None:
        """El sensor (al frente del robot) vio `distancia` cm hacia `rumbo`."""
        r = math.radians(rumbo)
        ux, uy = math.cos(r), math.sin(r)
        fx, fy = x + radio * ux, y + radio * uy
        hasta = min(distancia, alcance)
        with self._candado:
            for px, py in self._segmento(fx, fy, fx + hasta * ux, fy + hasta * uy):
                c = self._c(px, py)
                if math.hypot(px - fx, py - fy) < hasta - self.celda:
                    self.libre[c] = self.libre.get(c, 0) + 1
            if distancia < alcance:
                c = self._c(fx + distancia * ux, fy + distancia * uy)
                self.ocupado[c] = self.ocupado.get(c, 0) + 2
            self._cambio()

    def marcar_adelante(self, x: float, y: float, rumbo: float, que: str,
                        a_cm: float = RADIO_ROBOT_CM + 5) -> None:
        """Algo justo delante del robot: "choque" (ocupado) o "borde" (hueco)."""
        r = math.radians(rumbo)
        c = self._c(x + a_cm * math.cos(r), y + a_cm * math.sin(r))
        with self._candado:
            if que == "borde":
                self.huecos.add(c)
            else:
                self.ocupado[c] = self.ocupado.get(c, 0) + 3
            self._cambio()
        if que == "borde":
            self.guardar()  # un borde es importante: que no se pierda

    def anotar_lugar(self, lugar: str, x: float, y: float) -> bool:
        with self._candado:
            for l in self.lugares:
                if l["lugar"] == lugar and math.dist((l["x_cm"], l["y_cm"]), (x, y)) < MISMO_LUGAR_CM:
                    return False
            self.lugares.append({"lugar": lugar, "x_cm": round(x), "y_cm": round(y)})
        self.guardar()
        return True

    def donde_esta(self, lugar: str, desde: tuple[float, float] | None = None) -> dict | None:
        """El lugar con ese nombre (el más cercano, si hay varios), o None."""
        candidatos = [l for l in self.lugares if l["lugar"] == lugar]
        if not candidatos:
            return None
        if desde is None:
            return candidatos[0]
        return min(candidatos, key=lambda l: math.dist((l["x_cm"], l["y_cm"]), desde))

    def lugar_cercano(self, x: float, y: float, max_cm: float = 200) -> str | None:
        cerca = [(math.dist((l["x_cm"], l["y_cm"]), (x, y)), l["lugar"]) for l in self.lugares]
        cerca = [c for c in cerca if c[0] <= max_cm]
        return min(cerca)[1] if cerca else None

    # --- Estado de cada cuadrito -------------------------------------------------

    def bloqueada(self, c: tuple[int, int]) -> bool:
        return c in self.huecos or (self.ocupado.get(c, 0) >= 2
                                    and self.ocupado.get(c, 0) > self.libre.get(c, 0))

    def conocida(self, c: tuple[int, int]) -> bool:
        return c in self.libre or c in self.ocupado or c in self.huecos

    def _inflado(self) -> set[tuple[int, int]]:
        """Los cuadritos demasiado cerca de algo bloqueado para el centro del robot."""
        r = math.ceil(RADIO_ROBOT_CM / self.celda)
        malos = [c for c in set(self.ocupado) | self.huecos if self.bloqueada(c)]
        return {(cx + dx, cy + dy) for cx, cy in malos
                for dx in range(-r, r + 1) for dy in range(-r, r + 1) if dx * dx + dy * dy <= r * r}

    # --- Planear -------------------------------------------------------------------

    def ruta(self, desde: tuple[float, float], hasta: tuple[float, float]) -> list[tuple[float, float]] | None:
        """Puntos (cm) para ir de `desde` a `hasta` sin pasar por lo bloqueado, o None."""
        with self._candado:
            prohibido = self._inflado()
            inicio, meta = self._c(*desde), self._c(*hasta)
            prohibido.discard(inicio)
            conocidas = set(self.libre) | set(self.ocupado) | self.huecos | {inicio, meta}
            xs = [c[0] for c in conocidas]
            ys = [c[1] for c in conocidas]
            margen = 5
            limites = (min(xs) - margen, max(xs) + margen, min(ys) - margen, max(ys) + margen)
            if meta in prohibido:  # el punto del lugar está pegado a algo: el libre más cercano
                meta = min((c for c in self.libre if c not in prohibido),
                           key=lambda c: math.dist(c, meta), default=meta)
            camino = self._a_estrella(inicio, meta, prohibido, limites)
        if camino is None:
            return None
        puntos = self._simplificar(camino, prohibido)
        centro = lambda c: ((c[0] + 0.5) * self.celda, (c[1] + 0.5) * self.celda)  # noqa: E731
        return [centro(c) for c in puntos[1:]] or [hasta]

    def _a_estrella(self, inicio, meta, prohibido, limites):
        x0, x1, y0, y1 = limites
        abiertos = [(0.0, 0.0, inicio)]
        de_donde = {inicio: None}
        costo = {inicio: 0.0}
        pasos = [(1, 0), (-1, 0), (0, 1), (0, -1), (1, 1), (1, -1), (-1, 1), (-1, -1)]
        explorados = 0
        while abiertos and explorados < MAX_NODOS:
            _, g, actual = heapq.heappop(abiertos)
            if actual == meta:
                camino = []
                while actual is not None:
                    camino.append(actual)
                    actual = de_donde[actual]
                return camino[::-1]
            if g > costo.get(actual, math.inf):
                continue
            explorados += 1
            for dx, dy in pasos:
                n = (actual[0] + dx, actual[1] + dy)
                if not (x0 <= n[0] <= x1 and y0 <= n[1] <= y1) or n in prohibido:
                    continue
                paso = math.hypot(dx, dy) * (1 if n in self.libre else COSTO_DESCONOCIDO)
                nuevo = g + paso
                if nuevo < costo.get(n, math.inf):
                    costo[n] = nuevo
                    de_donde[n] = actual
                    heapq.heappush(abiertos, (nuevo + math.dist(n, meta), nuevo, n))
        return None

    def _despejado(self, a, b, prohibido) -> bool:
        pasos = max(abs(b[0] - a[0]), abs(b[1] - a[1])) * 2 or 1
        for i in range(pasos + 1):
            t = i / pasos
            c = (round(a[0] + (b[0] - a[0]) * t), round(a[1] + (b[1] - a[1]) * t))
            if c in prohibido or (not self.conocida(c) and c != b):
                return False
            # Margen a los lados: que el atajo no roce esquinas que el sensor nunca vio
            if any((c[0] + dx, c[1] + dy) in prohibido or not self.conocida((c[0] + dx, c[1] + dy))
                   for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1))) and c not in (a, b):
                return False
        return True

    def _simplificar(self, camino, prohibido):
        """Se queda con los puntos donde hay que girar: de cada uno salta al más lejano
        que se ve en línea recta por lo conocido y libre."""
        puntos, i = [camino[0]], 0
        while i < len(camino) - 1:
            j = len(camino) - 1
            while j > i + 1 and not self._despejado(camino[i], camino[j], prohibido):
                j -= 1
            puntos.append(camino[j])
            i = j
        return puntos

    # --- Dibujo ----------------------------------------------------------------------

    def dibujar(self, x: float | None = None, y: float | None = None, rumbo: float = 0,
                base: tuple[float, float] = (0.0, 0.0),
                max_columnas: int = 40, max_filas: int = 26) -> str:
        with self._candado:
            conocidas = set(self.libre) | set(self.ocupado) | self.huecos
            if not conocidas:
                return "Todavía no conozco la casa: pídeme que la explore."
            xs = [c[0] for c in conocidas]
            ys = [c[1] for c in conocidas]
            # filas = x (adelante es arriba), columnas = y (derecha es la derecha)
            paso = max(1, math.ceil((max(xs) - min(xs) + 1) / max_filas),
                       math.ceil((max(ys) - min(ys) + 1) / max_columnas))
            filas = range(max(xs) // paso, min(xs) // paso - 1, -1)
            columnas = range(min(ys) // paso, max(ys) // paso + 1)
            letra_de = letras_unicas([l["lugar"] for l in self.lugares])
            letras = {}
            for l in self.lugares:
                c = self._c(l["x_cm"], l["y_cm"])
                letras[(c[0] // paso, c[1] // paso)] = letra_de[l["lugar"]]
            robot = None
            if x is not None:
                c = self._c(x, y)
                robot = (c[0] // paso, c[1] // paso)
            flecha = "^>v<"[round(((rumbo % 360) / 90)) % 4]
            cb = self._c(*base)
            en_base = (cb[0] // paso, cb[1] // paso)
            lineas = []
            for f in filas:
                fila = ""
                for k in columnas:
                    celdas = [(f * paso + i, k * paso + j) for i in range(paso) for j in range(paso)]
                    if (f, k) == robot:
                        fila += flecha
                    elif (f, k) == en_base:
                        fila += "B"
                    elif (f, k) in letras:
                        fila += letras[(f, k)]
                    elif any(c in self.huecos for c in celdas):
                        fila += "X"
                    elif any(self.bloqueada(c) for c in celdas):
                        fila += "#"
                    elif any(c in self.libre for c in celdas):
                        fila += "·"
                    else:
                        fila += " "
                lineas.append(fila.rstrip())
            nombres = [f"{letra} = {lugar}" for lugar, letra in letra_de.items()]
            leyenda = "\n".join(
                [f"Cada letra = {paso * self.celda:g} cm. Arriba = hacia donde mira en la base.",
                 "B = base, # = obstáculo, X = borde o escalera, · = libre"
                 + (", ^>v< = robot" if robot else "") + "."]
                + ([", ".join(nombres) + "."] if nombres else []))
            return "\n".join(lineas) + "\n\n" + leyenda


def letras_unicas(nombres: list[str]) -> dict[str, str]:
    """Una letra distinta para cada lugar: cocina = C, comedor = O (la C ya estaba)..."""
    from robot.comandos import normalizar
    usadas, letras = {"B", "X"}, {}  # B y X ya significan base y borde
    for nombre in dict.fromkeys(nombres):
        opciones = [ch.upper() for ch in normalizar(nombre) if ch.isalpha()] + list("123456789")
        letra = next((ch for ch in opciones if ch not in usadas), "?")
        usadas.add(letra)
        letras[nombre] = letra
    return letras


def alcance_de(sensores: dict) -> float:
    """Hasta dónde ve el sensor de distancia que tiene (más allá, "no vio nada")."""
    if "ultrasonido_cm" in sensores:
        return ALCANCE_ULTRASONIDO_CM
    return ALCANCE_INFRARROJO_CM


class CuerpoConMapa:
    """Envuelve al cuerpo: cada movimiento y cada lectura del sensor enseñan algo al mapa.
    Todo lo demás pasa tal cual al cuerpo de verdad."""

    def __init__(self, cuerpo, mapa: MapaCasa) -> None:
        object.__setattr__(self, "_cuerpo", cuerpo)
        object.__setattr__(self, "mapa_casa", mapa)

    def __getattr__(self, nombre):
        return getattr(self._cuerpo, nombre)

    def __setattr__(self, nombre, valor):
        setattr(self._cuerpo, nombre, valor)  # por ejemplo, callado

    def sensores(self) -> dict:
        datos = self._cuerpo.sensores()
        from robot.explorar import distancia_al_frente
        d = distancia_al_frente(datos)
        o = self._cuerpo.odometria
        if d is not None:
            self.mapa_casa.ver(o.x, o.y, o.rumbo, d, alcance_de(datos))
        if datos.get("borde_adelante"):
            self.mapa_casa.marcar_adelante(o.x, o.y, o.rumbo, "borde")
        return datos

    def avanzar(self, cm: float, velocidad: int = 30):
        o = self._cuerpo.odometria
        x0, y0 = o.x, o.y
        m = self._cuerpo.avanzar(cm, velocidad)
        self.mapa_casa.recorrer(x0, y0, o.x, o.y)
        if "borde" in m.motivo:
            self.mapa_casa.marcar_adelante(o.x, o.y, o.rumbo, "borde")
        elif "choque" in m.motivo or "atascadas" in m.motivo:
            self.mapa_casa.marcar_adelante(o.x, o.y, o.rumbo if cm > 0 else o.rumbo + 180, "choque")
        return m

    def mapa(self) -> str:
        o = self._cuerpo.odometria
        return self.mapa_casa.dibujar(o.x, o.y, o.rumbo, base=o.rastro[0])

    def cerrar(self) -> None:
        self.mapa_casa.guardar()
        self._cuerpo.cerrar()
