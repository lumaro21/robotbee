"""El robot completo: cuerpo + cara (iPhone) + oídos (Whisper) + cerebro (Claude).

    python -m robot                     # con el EV3
    python -m robot --cuerpo simulado   # sin hardware
    python -m robot --sin-claude        # repite lo que oye (para probar micrófono y voz)
"""
from __future__ import annotations

import argparse
import logging
import re
import sys
import threading
import time
from collections import deque
from datetime import datetime

from robot.celular import Celular
from robot.celular.qr import guardar_qr
from robot.cerebro import ARCHIVO_CLAVE, Cerebro, CerebroEco, crear_cliente
from robot.config import cargar_config
from robot.voz.activacion import normalizar as normalizar_nombre
from robot.conversacion import Conversacion
from robot.cuerpo import crear_cuerpo
from robot.gasto import Gasto
from robot.memoria import Memoria
from robot.recordatorios import Recordatorios
from robot.voz.voz_pc import decir_en_pc
from robot.fotos import Fotos
from robot.vision.vigia import Vigia
from robot.google.cuenta import cargar_cuenta
from robot.musica import crear_musica, salida_de_audio
from robot.whatsapp import WhatsApp
from robot.servidor_mcp import crear_servidor
from robot.voz.transcriptor import Transcriptor
from robot.asistente import Asistente
from robot.buscar import Buscador


REGISTRO: deque[str] = deque(maxlen=200)  # las últimas líneas, para el panel


def registro(texto: str) -> None:
    linea = f"[{datetime.now():%H:%M:%S}] {texto}"
    REGISTRO.append(linea)
    print(linea, flush=True)


def main(argv=None) -> int:
    # Que un carácter raro en lo que oye no tumbe el programa en la consola de Windows.
    sys.stdout.reconfigure(errors="replace")
    p = argparse.ArgumentParser(prog="python -m robot", description="El robot completo")
    p.add_argument("--cuerpo", default="ev3", choices=["ev3", "simulado"])
    p.add_argument("--sin-claude", action="store_true", help="no usar Claude: repite lo que oye")
    p.add_argument("--whisper", help="modelo de Whisper (por defecto, el de robot.toml)")
    a = p.parse_args(argv)

    cfg = cargar_config()
    if a.whisper:
        cfg.voz.modelo_whisper = a.whisper
    cuerpo = crear_cuerpo(a.cuerpo, cfg)
    if cfg.mapa.activado:  # cada movimiento le enseña algo al mapa de la casa
        from robot.mapa_casa import ARCHIVO, CuerpoConMapa, MapaCasa
        # El simulado tiene su propia casa: que no mezcle su mapa con el de la casa de verdad
        archivo = ARCHIVO if a.cuerpo == "ev3" else ARCHIVO.with_name("mapa_simulado.json")
        mapa_casa = MapaCasa(archivo, cfg.mapa.celda_cm)
        cuerpo = CuerpoConMapa(cuerpo, mapa_casa)
        registro(f"Mapa de la casa: {len(mapa_casa.libre)} cuadritos conocidos, "
                 f"{len(mapa_casa.lugares)} lugares"
                 + (f" ({', '.join(sorted({l['lugar'] for l in mapa_casa.lugares}))})"
                    if mapa_casa.lugares else "")
                 + ". Enciéndeme siempre en mi base, mirando al mismo lado.")
    celular = Celular(cfg.celular, nombre=cfg.nombre)
    try:
        url = celular.iniciar()
    except OSError as e:
        registro(f"No pude abrir el puerto {cfg.celular.puerto} para el iPhone ({e}). Otro programa "
                 "lo está usando: ¿quedó abierto otro robot o un servidor del robot de Claude Code?")
        return 1
    guardar_qr(url, celular.carpeta / "qr.svg")
    try:  # voces naturales generadas en el PC (Piper)
        from robot.voz.elevenlabs import ElevenLabs, VocesMixtas, leer_clave
        from robot.voz.voz_natural import VocesPC
        clave_eleven = leer_clave()
        voces_pc = VocesMixtas(
            VocesPC(), ElevenLabs(clave_eleven, cfg.elevenlabs.modelo) if clave_eleven else None,
            respaldo=cfg.elevenlabs.respaldo, cambiar_solo=cfg.elevenlabs.cambiar_solo,
            registro=registro,
            voces_extra=[{"id": cfg.elevenlabs.voz_id, "nombre": cfg.elevenlabs.nombre_voz}])
        if clave_eleven:
            voces = voces_pc.cargar_voces()
            registro(f"ElevenLabs: {len(voces)} voz" + ("" if len(voces) == 1 else "es")
                     + (f" ({', '.join(v['nombre'] for v in voces[:6])}"
                        + ("…" if len(voces) > 6 else "") + ")" if voces else "")
                     + ". Elígela en el engranaje del iPhone.")

            def ajustar(datos: dict) -> None:  # el engranaje del iPhone: cambiar sola o no
                if "cambiar_solo" in datos:
                    voces_pc.cambiar_solo = bool(datos["cambiar_solo"])
                    try:
                        from robot.config import guardar_valor
                        guardar_valor("elevenlabs", "cambiar_solo", voces_pc.cambiar_solo)
                    except OSError:
                        pass
                    registro("ElevenLabs: " + ("si se acaban los créditos, cambio sola a "
                                               f"{voces_pc.respaldo}." if voces_pc.cambiar_solo
                                               else "no cambio sola de voz."))
            celular.al_ajustar = ajustar
        if voces_pc.disponibles():
            celular.voces_pc = voces_pc
            if cfg.celular.voz_pc:
                voces_pc.precargar(cfg.celular.voz_pc)

                def precalentar() -> None:  # "¿Sí? Dime." y compañía, listas para sonar al instante
                    from robot.frases import FRASES
                    for frase in FRASES["llamado"] + FRASES["foto_conteo"] + FRASES["foto_disparo"]:
                        for parte in re.findall(r"[^.!?]+[.!?]*", frase):
                            try:
                                voces_pc.sintetizar(parte.strip(), cfg.celular.voz_pc)
                            except Exception:
                                return
                threading.Thread(target=precalentar, name="precalentar-voz", daemon=True).start()
            registro("Voces del PC: " + ", ".join(v["nombre"] for v in voces_pc.disponibles())
                     + (f" · por defecto: {cfg.celular.voz_pc}" if cfg.celular.voz_pc else ""))
    except Exception as e:
        registro(f"Voces del PC: no disponibles ({e})")
    conversacion = Conversacion()
    google = None
    try:
        google = cargar_cuenta()
        registro(f"Google: conectado como {google.correo}" if google else
                 "Google: sin autorizar (python -m robot.google autorizar)")
    except Exception as e:
        registro(f"Google: no pude conectarme ({e})")
    musica = crear_musica(cfg.musica.navegador, cfg.musica.perfil)
    registro(f"Música: en {musica.navegador.stem if musica.navegador else 'ningún navegador'}, "
             f"por {salida_de_audio()}")
    whatsapp = None
    if cfg.whatsapp.activado and sys.platform == "win32":
        whatsapp = WhatsApp(cfg.whatsapp.pais)
        registro("WhatsApp: por la app de escritorio (pide tu \"sí\" antes de enviar)")
    memoria = Memoria()

    def avisar(texto: str) -> None:
        """Los recordatorios suenan en el iPhone; si no está conectado, por el parlante del PC."""
        if celular.estado()["conectado"]:
            celular.decir(texto)
            return
        try:
            decir_en_pc(texto)
        except Exception as e:
            registro(f"No pude decir el recordatorio por el PC: {e}")

    recordatorios = Recordatorios(decir=avisar, registro=registro)

    # Visión en el PC (gratis): caras conocidas y modo vigilante
    caras = None
    try:
        from robot.vision.caras import Caras
        caras = Caras(umbral=cfg.caras.umbral)
        conocidas = caras.conocidas()
        registro(f"Caras: conozco {len(conocidas)}"
                 + (f" ({', '.join(conocidas)})" if conocidas else ""))
    except Exception as e:
        registro(f"Caras: no disponible ({e})")
    fotos = Fotos()
    # "RobotBee, explora la casa" / "busca a Lu": anda solo hasta que le digan "¡para!".
    # Lo maneja el PC con el sensor de distancia y las caras: no gasta créditos.
    explorador = Buscador(cuerpo, celular, caras, cfg.explorar, cfg.buscar, registro=registro,
                          decir=avisar)
    # Juegos (escondidas, estatuas, Simón dice, baile): también los maneja el PC, gratis
    from robot.juegos import Juegos
    from robot.vision.movimiento import DetectorMovimiento
    juegos = Juegos(cuerpo, celular.decir, registro, buscador=explorador, celular=celular,
                    musica=musica,
                    detector=lambda: DetectorMovimiento(calentamiento=2, adaptacion=0.02))

    def aviso_vigilante(texto: str, jpeg: bytes | None) -> None:
        if whatsapp is None:
            raise RuntimeError("WhatsApp no está activado en robot.toml")
        if jpeg:
            whatsapp.enviar_foto(cfg.vigilante.telefono, fotos.a_archivo(jpeg), texto)
        else:
            whatsapp.enviar(cfg.vigilante.telefono, texto)

    def sonreir() -> None:
        """Al saludar: cara feliz unos segundos, y luego vuelve a la normal."""
        def poner(emocion: str) -> None:
            celular.emocion = emocion
            try:
                cuerpo.expresar(emocion)
            except Exception:
                pass

        poner("feliz")
        volver = threading.Timer(6, lambda: poner("neutral") if celular.emocion == "feliz" else None)
        volver.daemon = True
        volver.start()

    vigia = Vigia(celular, caras, aviso_vigilante, celular.decir, sonreir, registro,
                  cfg.vigilante, cfg.caras)
    celular.al_informar_voces = lambda d: registro(
        f"Voz del iPhone: {d.get('elegida') or '?'} · tiene {len(d.get('voces', []))} voces en "
        f"español ({sum(1 for v in d.get('voces', []) if v.get('mejorada'))} mejoradas)")
    # Las personas de la casa (notas para preguntar después y mensajes), la lista de compras
    # y el marcador del concurso de preguntas
    from robot.compras import Compras
    from robot.concurso import Concurso
    from robot.personas import Personas
    personas = Personas(caras=caras)
    compras = Compras(whatsapp=whatsapp,
                      telefono=cfg.compras.telefono or cfg.vigilante.telefono, registro=registro)
    concurso = Concurso(celular)
    servidor = crear_servidor(cuerpo, cfg.nombre, celular, google, conversacion, musica,
                              whatsapp, recordatorios, memoria, fotos, vigia, caras,
                              explorador, juegos, personas, compras, concurso)

    for ruidoso in ("faster_whisper", "httpx", "httpcore", "huggingface_hub", "mcp", "uvicorn",
                    "uvicorn.access", "uvicorn.error", "comtypes"):
        logging.getLogger(ruidoso).setLevel(logging.WARNING)

    registro(f"Cargando Whisper ({cfg.voz.modelo_whisper})...")
    transcriptor = Transcriptor(cfg.voz.modelo_whisper, dispositivo=cfg.voz.dispositivo_whisper)
    segundos = transcriptor.cargar()
    registro(f"Whisper listo en {segundos:.1f} s, en "
             + ("la tarjeta gráfica" if transcriptor.dispositivo == "cuda" else "el procesador")
             + (f" (tarjeta no disponible: {transcriptor.motivo_cpu})"
                if transcriptor.motivo_cpu and cfg.voz.dispositivo_whisper != "cpu" else ""))

    cliente = None if a.sin_claude else crear_cliente()
    if cliente is None:
        if not a.sin_claude:
            registro(f"No encontré la clave de Anthropic (variable ANTHROPIC_API_KEY o el archivo "
                     f"{ARCHIVO_CLAVE}). Modo eco: repito lo que oigo.")
        cerebro = CerebroEco()
        gasto = None
    else:
        gasto = Gasto(limite_usd=cfg.gasto.limite_diario_usd, aviso_pct=cfg.gasto.avisar_al_pct)
        cerebro = Cerebro(servidor, cfg.nombre, cfg.voz.modelo_claude, cfg.voz.esfuerzo,
                          cfg.voz.olvidar_tras_min * 60, cliente=cliente, registro=registro,
                          apodos=cfg.apodos,
                          conversacion=conversacion,
                          correo_dueno=google.correo if google else "", gasto=gasto,
                          memoria=memoria,
                          busqueda=cfg.busqueda if cfg.busqueda.activada else None,
                          modelo_economico=(cfg.gasto.modelo_economico
                                            if cfg.gasto.modelo_automatico else None))
        hoy = gasto.hoy()
        celular.gasto_hoy = hoy["usd"]
        if cfg.explorar.reconocer_lugares_cada_pasos:
            from robot.vision.lugares import Etiquetador
            explorador.etiquetador = Etiquetador(cliente, gasto=gasto, registro=registro)
        registro(f"Cerebro: {cfg.voz.modelo_claude} (esfuerzo {cfg.voz.esfuerzo}), "
                 f"{len(cerebro.herramientas)} herramientas · gastado hoy: "
                 f"${hoy['usd']:.2f} en {hoy['respuestas']} respuestas")

    # Que se sienta vivo: se aburre si nadie le habla y reacciona a aplausos y golpes
    from robot.vida import Vida

    def ocupado() -> bool:
        return bool(explorador.activo or juegos.activo or celular.karaoke
                    or (musica.actual is not None))

    vida = Vida(cuerpo, celular.decir, cfg.vida, registro, ocupado=ocupado,
                alguien_cerca=vigia.alguien_cerca, pausado=lambda: celular.pausado)
    celular.reaccionar_sonidos = cfg.vida.reaccionar_sonidos


    def al_sonido(tipo: str) -> None:
        if musica.actual is not None:
            return  # con música sonando, los golpes son de la canción
        threading.Thread(target=vida.al_sonido, args=(tipo,), name="sonido", daemon=True).start()

    celular.al_sonido = al_sonido
    asistente = Asistente(cfg, cuerpo, celular, transcriptor, cerebro, registro, musica,
                          recordatorios, explorador, juegos, compras, vida)
    if caras is not None:  # "Hola Romero" es para Romero, no para el robot
        asistente.activacion.excluir |= {normalizar_nombre(n) for c in caras.conocidas()
                                         for n in c.split()}
    asistente.iniciar()
    vida.iniciar()
    if hasattr(cerebro, "quien_esta"):
        cerebro.quien_esta = vigia.quien_esta  # "[Ves a: Lu]" en cada mensaje

    def al_reconocer(nombres: list[str]) -> None:
        """Si alguien tiene mensajes esperando, se los dice apenas lo ve."""
        for n in nombres:
            for frase in personas.entregar(n):
                registro(f"Mensaje entregado a {n}.")
                celular.decir(frase)

    def saludo_personal(nombres: list[str]) -> list[str]:
        """A quien tiene algo anotado, Claude lo saluda preguntándole por eso."""
        hechos = []
        if isinstance(cerebro, CerebroEco):
            return hechos
        for n in nombres:
            notas = personas.notas(n)
            if notas:
                from robot.personas import saludo_con_notas
                asistente.pedir(saludo_con_notas(n, notas))
                personas.ya_pregunte(n)
                hechos.append(n)
        return hechos

    vigia.al_reconocer = al_reconocer
    vigia.saludo_personal = saludo_personal
    # La batería: avisa por voz al 20 % y al 10 % (y le da la última lectura al panel)
    from robot.bateria import AvisoBateria
    bateria = AvisoBateria(cuerpo, avisar, registro)
    bateria.iniciar()
    # La memoria del PC: si se queda sin ella, el robot responde lento; avisa por voz
    from robot.salud_pc import AvisoMemoria
    memoria_pc = AvisoMemoria(avisar, registro, cfg.pc)
    registro(memoria_pc.resumen())
    memoria_pc.iniciar()
    # El panel en el navegador de este PC
    from robot.comandos import _guardar_modelo_en_config
    from robot.panel import Panel
    panel = Panel(cuerpo, cfg.nombre, explorador, cerebro, celular, bateria, asistente, gasto,
                  leer_registro=lambda: list(REGISTRO), guardar_modelo=_guardar_modelo_en_config,
                  puerto=cfg.puerto_panel, memoria_pc=memoria_pc)
    try:
        url_panel = panel.iniciar()
        registro(f"Panel del robot: {url_panel}")
        if cfg.abrir_panel:
            import webbrowser
            webbrowser.open(url_panel)
    except OSError as e:
        registro(f"Panel: no pude abrir el puerto {cfg.puerto_panel} ({e}).")
    recordatorios.iniciar()
    vigia.iniciar()
    cuerpo.encender_pantalla(True)
    registro(f"Recordatorios: {len(recordatorios.lista())} programados · memoria: "
             f"{len(memoria.datos())} datos · búsqueda en internet: "
             f"{'sí' if cfg.busqueda.activada else 'no'}")
    # Las mismas herramientas para Claude Code, solo dentro de este PC (127.0.0.1).
    threading.Thread(target=servidor.run, args=("streamable-http",),
                     kwargs={"host": "127.0.0.1", "port": cfg.puerto_mcp},
                     name="mcp", daemon=True).start()
    registro(f"Herramientas para Claude Code: http://127.0.0.1:{cfg.puerto_mcp}/mcp")
    registro(f"Listo. Abre en el iPhone: {url}")
    otros = f" (o {', '.join(cfg.apodos)})" if cfg.apodos else ""
    registro(f'Para hablarle: "Hey {cfg.nombre}, ..."{otros} o toca su cara y habla.')
    registro(f'Para que ande solo: "Hey {cfg.nombre}, explora la casa" o "busca a ...". '
             'Para detenerlo: "¡para!"')
    try:
        while True:
            time.sleep(1)
    except KeyboardInterrupt:
        registro("Apagando...")
    finally:
        juegos.detener()
        vida.detener()
        explorador.detener()
        bateria.detener()
        memoria_pc.detener()
        panel.detener()
        asistente.detener()
        recordatorios.detener()
        vigia.detener()
        cuerpo.encender_pantalla(False)
        celular.detener()
        cuerpo.cerrar()
    return 0


if __name__ == "__main__":
    sys.exit(main())
