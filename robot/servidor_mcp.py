"""Servidor MCP: expone el cuerpo del robot como herramientas para Claude.

    python -m robot.servidor_mcp            # robot real (EV3) + cámara del iPhone
    ROBOT_CUERPO=simulado python -m robot.servidor_mcp
    ROBOT_CELULAR=0 ...                     # sin la parte del iPhone
"""
from __future__ import annotations

import os
import sys
from typing import Any, Literal

import anyio
from mcp.server.mcpserver import Image, MCPServer
from mcp.server.mcpserver.exceptions import ToolError

from robot.config import cargar_config
from robot.cuerpo import Cuerpo, ErrorRobot, crear_cuerpo
from robot.cuerpo.base import MAX_AVANCE_CM

Emocion = Literal["neutral", "feliz", "triste", "sorprendido", "pensando", "dormido", "escuchando",
                  "enojado", "confundido", "amor"]
ColorLuz = Literal["apagada", "verde", "roja", "naranja"]


def _instrucciones(cuerpo: Cuerpo, nombre: str, con_camara: bool,
                   con_explorar: bool = False) -> str:
    real = ("Es un robot físico: muévete con cuidado y en pasos cortos."
            if cuerpo.tipo != "simulado" else "Es un robot simulado en una habitación virtual.")
    camara = ("\n- Tienes ojos: mirar() toma una foto con la cámara del iPhone, que va al frente. "
              "Si falla, camara() dice cómo conectarlo." if con_camara else "")
    explorar = ("\n- explorar(true) lo pone a andar solo esquivando obstáculos hasta que lo "
                "detengas con explorar(false), detener() o cualquier movimiento a mano."
                if con_explorar else "")
    return f"""Eres el cerebro de {nombre}, un robot con ruedas. {real}

Convenciones: distancias en cm, ángulos en grados. girar(+) = derecha, girar(-) = izquierda.
La posición es relativa al punto de partida: x hacia adelante, y hacia la derecha,
rumbo 0 = la dirección inicial.

Cómo trabajar:
- Empieza con estado() para saber qué sensores tiene y cuánta batería le queda.
- Mira sensores() antes de moverte. El robot frena solo si ve un obstáculo cerca,
  pero no ve hacia atrás ni a los lados.
- Haz movimientos de máximo {MAX_AVANCE_CM} cm y revisa el resultado de cada uno: si
  "completado" es false, "motivo" dice por qué paró.
- Usa expresar() para mostrar cómo te sientes y luz() para indicar qué estás haciendo.{camara}{explorar}"""


def crear_servidor(cuerpo: Cuerpo, nombre: str = "Robot", celular=None, google=None,
                   conversacion=None, musica=None, whatsapp=None, recordatorios=None,
                   memoria=None, fotos=None, vigia=None, caras=None,
                   explorador=None, juegos=None, personas=None, compras=None,
                   concurso=None) -> MCPServer:
    from robot.conversacion import Conversacion
    from robot.fotos import Fotos
    servidor = MCPServer(name="robot",
                         instructions=_instrucciones(cuerpo, nombre, celular is not None,
                                                     explorador is not None))
    conversacion = conversacion or Conversacion()  # la misma para todos los "¿lo envío?"
    if fotos is None and celular is not None:
        fotos = Fotos()  # lo último que miró, para poder enviarlo
    if musica is not None:
        _agregar_musica(servidor, musica)
    if google is not None:
        from robot.google.herramientas import agregar_herramientas_google
        agregar_herramientas_google(servidor, google, conversacion, fotos)
    if whatsapp is not None:
        from robot.whatsapp import agregar_herramientas_whatsapp
        agregar_herramientas_whatsapp(servidor, whatsapp, conversacion, fotos)
    if recordatorios is not None:
        from robot.recordatorios import agregar_herramientas_recordatorios
        agregar_herramientas_recordatorios(servidor, recordatorios)
    if memoria is not None:
        from robot.memoria import agregar_herramientas_memoria
        agregar_herramientas_memoria(servidor, memoria)
    if personas is not None:
        from robot.personas import agregar_herramientas_personas
        agregar_herramientas_personas(servidor, personas)
    if compras is not None:
        from robot.compras import agregar_herramientas_compras
        agregar_herramientas_compras(servidor, compras)
    if concurso is not None:
        from robot.concurso import agregar_herramientas_concurso
        agregar_herramientas_concurso(servidor, concurso)

    async def en_hilo(funcion, *args):
        # El trabajo con el hardware bloquea; así detener() puede llegar a mitad de un movimiento.
        try:
            return await anyio.to_thread.run_sync(funcion, *args)
        except ErrorRobot as e:
            raise ToolError(str(e)) from e  # ToolError: el mensaje le llega al modelo

    def a_mano(funcion):
        """Un movimiento pedido a mano primero detiene la exploración (si estaba andando solo)."""
        def envuelta(*args):
            if explorador is not None:
                explorador.detener()
            return funcion(*args)
        return envuelta

    @servidor.tool(structured_output=True)
    async def estado() -> dict[str, Any]:
        """Información del robot: tipo de cuerpo, batería, qué hay conectado, avisos y posición."""
        return await en_hilo(cuerpo.info)

    @servidor.tool(structured_output=True)
    async def sensores() -> dict[str, Any]:
        """Lee todos los sensores: distancia al frente (cm), tacto, color, giroscopio y batería."""
        return await en_hilo(cuerpo.sensores)

    @servidor.tool(structured_output=True)
    async def avanzar(cm: float, velocidad: int = 30) -> dict[str, Any]:
        """Avanza en línea recta (cm negativo = retrocede). velocidad de 5 a 100: deja 30
        salvo que la persona pida ir más rápido o más despacio.

        Frena solo si detecta un obstáculo delante. Devuelve cuánto avanzó de verdad
        y, si no completó el movimiento, el motivo."""
        return (await en_hilo(a_mano(cuerpo.avanzar), cm, velocidad)).como_dict()

    @servidor.tool(structured_output=True)
    async def girar(grados: float, velocidad: int = 30) -> dict[str, Any]:
        """Gira sobre su eje. Positivo = derecha, negativo = izquierda. velocidad de 5 a 100."""
        return (await en_hilo(a_mano(cuerpo.girar), grados, velocidad)).como_dict()

    @servidor.tool()
    async def detener() -> str:
        """Detiene todos los motores de inmediato, incluso a mitad de un movimiento.
        También apaga el modo exploración."""
        await en_hilo(a_mano(cuerpo.detener))
        return "Detenido."

    if explorador is not None:
        @servidor.tool(structured_output=True)
        async def explorar(activar: bool, velocidad: int | None = None) -> dict[str, Any]:
            """activar=True: anda solo por la casa esquivando obstáculos, hasta que se le
            ordene parar (no gasta créditos: lo maneja el PC). activar=False: deja de explorar.
            Devuelve si está explorando, cuánto ha recorrido y, si ya paró, por qué.
            velocidad (5-100): solo si la persona la pide; si no, va al 30 %."""
            return await en_hilo(explorador.explorar, activar, velocidad)

    if explorador is not None:
        @servidor.tool(structured_output=True)
        async def volver_al_inicio(velocidad: int | None = None) -> dict[str, Any]:
            """Vuelve al punto donde arrancó el programa, esquivando obstáculos (si estaba
            explorando, deja de explorar). Responde enseguida; al llegar lo dice en voz alta."""
            return await en_hilo(explorador.volver, velocidad)

    if explorador is not None and hasattr(cuerpo, "mapa_casa"):
        @servidor.tool(structured_output=True)
        async def ir_a(lugar: str, velocidad: int | None = None) -> dict[str, Any]:
            """Va a un lugar de la casa que ya conoce (cocina, sala, baño...) por la ruta del
            mapa, esquivando obstáculos. Responde enseguida; al llegar lo dice en voz alta.
            mapa() muestra el mapa de la casa y los lugares que conoce."""
            return await en_hilo(explorador.ir_a, lugar, velocidad)

    if explorador is not None and hasattr(explorador, "seguir"):
        @servidor.tool(structured_output=True)
        async def seguir_persona(nombre: str = "", velocidad: int | None = None) -> dict[str, Any]:
            """Sigue a una persona por la casa: aprende los colores de su ropa cuando lo mira
            y va detrás de ella, aunque camine de espaldas. nombre vacío = a quien lo mire
            primero. Lo maneja el PC, sin gastar créditos; se detiene con detener()."""
            return await en_hilo(explorador.seguir, nombre or None, velocidad)

        @servidor.tool(structured_output=True)
        async def lugares_vistos() -> dict[str, Any]:
            """Las partes de la casa que reconoció al explorar (cocina, sala...) y dónde
            están, respecto al punto donde arrancó; y dónde está ahora."""
            return explorador.lugares_vistos()

    if explorador is not None and hasattr(explorador, "buscar"):
        @servidor.tool(structured_output=True)
        async def buscar_persona(nombre: str = "", velocidad: int | None = None) -> dict[str, Any]:
            """Explora la casa mirando con la cámara hasta encontrar a esa persona (una cara
            aprendida) y va hacia ella; nombre vacío = cualquier persona. Lo maneja el PC, sin
            gastar créditos; se detiene con detener() o explorar(false). Responde enseguida
            con el estado; al encontrarla (o rendirse) el robot lo dice en voz alta solo."""
            return await en_hilo(explorador.buscar, nombre or None, velocidad)

    if juegos is not None:
        @servidor.tool()
        async def jugar(juego: Literal["escondidas", "estatuas", "simon", "baile", "triqui",
                                       "ahorcado", "ppt", "memoria", "abeja", "colores",
                                       "terminar"]) -> str:
            """Juegos con el cuerpo, que maneja el PC sin gastar créditos: escondidas (cuenta
            hasta 20 y busca a alguien con la cámara), estatuas (música; cuando para, mira si
            alguien se mueve), simon (Simón dice: obedece órdenes solo si empiezan con «Simón
            dice»), baile. En la pantalla del iPhone, que se juegan tocando: triqui, ahorcado,
            ppt (piedra, papel o tijera), memoria, abeja (atraparla con el dedo) y colores
            (Simón de colores: repetir una secuencia de luces).
            "terminar" acaba el que haya. Devuelve lo que el robot ya está diciendo
            al empezar: no lo repitas. Los juegos de palabras (adivinanzas, trivia...) los
            juegas tú en la conversación, sin esta herramienta."""
            if juego == "terminar":
                return "Juego terminado." if await en_hilo(juegos.detener) else "No había juego."
            dicho = await en_hilo(juegos.jugar, juego)
            if celular is not None:
                celular.decir(dicho)
            return f"Empezó {juego}; ya dije: «{dicho}»"

    @servidor.tool(structured_output=True)
    async def posicion() -> dict[str, Any]:
        """Posición estimada respecto al punto de partida (x adelante, y derecha, rumbo)."""
        return cuerpo.pose()

    @servidor.tool()
    async def mapa() -> str:
        """Dibujo en texto del recorrido hecho desde el inicio (y las paredes si se conocen)."""
        return cuerpo.mapa()

    @servidor.tool()
    async def pitar(frecuencia: int = 880, ms: int = 200) -> str:
        """Emite un tono. frecuencia en Hz (250-10000), duración en milisegundos (máx. 3000)."""
        await en_hilo(cuerpo.pitar, frecuencia, ms)
        return "Pip."

    @servidor.tool()
    async def expresar(emocion: Emocion) -> str:
        """Muestra unos ojos con esa emoción en la cara del robot (el iPhone y la pantalla del EV3)."""
        donde, aviso = [], ""
        if celular is not None:
            celular.emocion = emocion
            donde.append("el iPhone")
        try:
            await en_hilo(cuerpo.expresar, emocion)
            donde.append("la pantalla del EV3" if cuerpo.tipo == "ev3" else "el simulador")
        except ToolError as e:
            if celular is None:
                raise
            aviso = f" El cuerpo no respondió: {e}"
        return f"Mostrando {emocion} en {' y '.join(donde)}.{aviso}"

    if celular is not None:
        @servidor.tool()
        async def mirar() -> Image:
            """Toma una foto con la cámara del robot (el iPhone, al frente) y te la muestra.

            Espera una foto nueva, así que sale quieta aunque el robot se acabe de mover."""
            foto = await en_hilo(celular.foto_nueva)
            fotos.recordar(foto)  # por si después la piden por correo o WhatsApp
            return Image(data=foto, format="jpeg")

        @servidor.tool()
        async def tomar_foto() -> Image:
            """Toma una foto "posada": cuenta tres, dos, uno y la toma al decir "¡Whiskey!",
            con un destello en la pantalla. Úsala cuando alguien quiere que le tomes una foto
            (para enviarla o verla). Para solo mirar algo, usa mirar()."""
            from robot.fotos import foto_posada
            foto = await en_hilo(foto_posada, celular)
            fotos.recordar(foto)  # se puede enviar por correo o WhatsApp
            return Image(data=foto, format="jpeg")

        @servidor.tool()
        async def decir(texto: str) -> str:
            """Dice algo en voz alta por el parlante del iPhone, de inmediato."""
            celular.decir(texto)
            return "Dicho."

        @servidor.tool(structured_output=True)
        async def camara() -> dict[str, Any]:
            """Estado de la cámara: si el iPhone está conectado y la dirección que hay que abrir."""
            return celular.estado()

    if vigia is not None:
        @servidor.tool(structured_output=True)
        async def vigilar(activar: bool) -> dict[str, Any]:
            """Modo vigilante: con activar=True vigilas la casa con la cámara y, si ves
            movimiento, mandas una foto por WhatsApp a tu dueño (a su propio número, el de
            robot.toml). Es gratis: lo hace el PC. activar=False lo apaga."""
            try:
                return vigia.vigilar(activar)
            except ValueError as e:
                raise ToolError(str(e)) from e

    if caras is not None and celular is not None:
        from robot.vision.caras import ErrorCaras

        async def con_caras(funcion, *args):
            try:
                return await anyio.to_thread.run_sync(funcion, *args)
            except (ErrorCaras, ErrorRobot) as e:
                raise ToolError(str(e)) from e

        @servidor.tool(structured_output=True)
        async def aprender_cara(nombre: str) -> dict[str, Any]:
            """Aprende la cara de la persona que está frente al iPhone, para saludarla por su
            nombre. Úsala solo si esa persona lo pide o acepta. Pide que mire de frente, cerca
            y con luz. Repetirla (otra luz, otro ángulo) mejora el reconocimiento."""
            from robot import frases
            from robot.fotos import foto_posada
            foto = await con_caras(foto_posada, celular, frases.elegir("cara_aviso"))
            return await con_caras(caras.aprender, nombre, foto)

        @servidor.tool(structured_output=True)
        async def quien_esta() -> dict[str, Any]:
            """Quién está frente a la cámara, según las caras que aprendiste. Es gratis
            (corre en el PC); úsala antes que mirar() cuando solo importa quién es."""
            foto = await con_caras(celular.foto_nueva)
            return {"caras": await con_caras(caras.reconocer, foto)}

        @servidor.tool(structured_output=True)
        async def ver_caras() -> dict[str, Any]:
            """Las personas cuya cara conoces y cuántas muestras tienes de cada una."""
            return {"conocidas": caras.conocidas()}

        @servidor.tool(structured_output=True)
        async def olvidar_cara(nombre: str) -> dict[str, Any]:
            """Borra la cara de una persona (por ejemplo, si te lo pide)."""
            return await con_caras(caras.olvidar, nombre)

    @servidor.tool()
    async def luz(color: ColorLuz, parpadeo: bool = False) -> str:
        """Cambia la luz de los botones del EV3."""
        await en_hilo(cuerpo.luz, color, parpadeo)
        return f"Luz {color}{' parpadeando' if parpadeo else ''}."

    return servidor


def _agregar_musica(servidor: MCPServer, musica) -> None:
    from robot.musica import ErrorMusica, poner_volumen

    async def en_hilo(funcion, *args):
        try:
            return await anyio.to_thread.run_sync(funcion, *args)
        except ErrorMusica as e:
            raise ToolError(str(e)) from e
        except Exception as e:  # YouTube, el navegador o el audio de Windows
            raise ToolError(f"No pude con la música: {e}") from e

    @servidor.tool(structured_output=True)
    async def poner_musica(busqueda: str, mezcla: bool = True) -> dict[str, Any]:
        """Pone música de YouTube por el parlante del PC (el Kalley por Bluetooth).
        busqueda: canción, artista o estilo (p. ej. "Soda Stereo De música ligera").
        mezcla=True sigue con canciones parecidas cuando termina; False, solo esa canción."""
        return await en_hilo(musica.poner, busqueda, mezcla)

    @servidor.tool(structured_output=True)
    async def controlar_musica(
            accion: Literal["pausar", "seguir", "siguiente", "anterior", "detener"]) -> dict[str, Any]:
        """Controla la música que está sonando."""
        return await en_hilo(musica.controlar, accion)

    @servidor.tool(structured_output=True)
    async def volumen_musica(porcentaje: int) -> dict[str, Any]:
        """Pone el volumen del parlante del PC entre 0 y 100."""
        return {"volumen": await en_hilo(poner_volumen, porcentaje)}


def _iniciar_celular(cfg):
    if not cfg.celular.activado or os.environ.get("ROBOT_CELULAR", "1") == "0":
        return None
    from robot.celular import Celular
    celular = Celular(cfg.celular, nombre=cfg.nombre)
    try:
        celular.iniciar()
    except OSError as e:
        print(f"Sin cámara: no pude abrir el puerto {cfg.celular.puerto} ({e}). "
              "¿Hay otro servidor del robot abierto?", file=sys.stderr)
        return None
    return celular


def main() -> None:
    cfg = cargar_config()
    cuerpo = crear_cuerpo(os.environ.get("ROBOT_CUERPO", "ev3"), cfg)
    celular = _iniciar_celular(cfg)
    from robot.explorar import Explorador
    # Por stdio, stdout es del protocolo MCP: el registro va a stderr.
    explorador = Explorador(cuerpo, cfg.explorar, registro=lambda t: print(t, file=sys.stderr))
    try:
        crear_servidor(cuerpo, cfg.nombre, celular, explorador=explorador).run()
    finally:
        explorador.detener()
        cuerpo.cerrar()
        if celular is not None:
            celular.detener()


if __name__ == "__main__":
    main()
