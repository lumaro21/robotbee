# Cuerpo para Claude

Un robot con Claude como cerebro: que responda preguntas por voz, vea con una cámara
y vaya a donde le pidas. Por ahora el cuerpo es un LEGO EV3; la idea es poder
cambiarlo después por un robot con LiDAR sin tocar el cerebro.

## Cómo está armado

```
robot/
  ev3/          Control del EV3 con su firmware original (USB o Bluetooth), sin tarjeta SD
  cuerpo/       Interfaz común de "cuerpo" + el EV3 + un robot simulado
  mapa.py       Dibujo en texto del recorrido
  servidor_mcp.py  Expone el cuerpo como herramientas para Claude (MCP)
  cli.py        Control desde la terminal, para pruebas
robot.toml      Configuración: puertos de los motores, medidas de las ruedas, etc.
.mcp.json       Registra los servidores "robot" (EV3) y "robot-simulado" en Claude Code
```

## Probar

```bash
.venv\Scripts\python.exe -m pytest
.venv\Scripts\python.exe -m robot.cli --cuerpo simulado prueba --mover
.venv\Scripts\python.exe -m robot.cli prueba            # con el EV3 conectado por USB
.venv\Scripts\python.exe -m robot.cli prueba --mover    # robot en el piso, con espacio
```

Para instalar desde cero: `python -m venv .venv` y luego
`.venv\Scripts\python.exe -m pip install hidapi pyserial "mcp>=2" pytest`.

## La cara: el iPhone

El iPhone va al frente del robot, acostado y con la pantalla hacia adelante. Muestra
los ojos y ve con la cámara frontal. No hace falta instalar ninguna app: abre una
página del PC en Safari.

```bash
.venv\Scripts\python.exe -m robot.celular     # imprime la dirección y crea datos\celular\qr.svg
```

1. El PC y el iPhone deben estar en la misma WiFi, y en Windows esa red debe ser **privada**.
2. Escanea el QR con la cámara del iPhone. Safari avisará que la conexión no es privada
   (el certificado es nuestro): toca "Mostrar detalles" y luego "visitar este sitio web".
3. Toca "Encender ojos" y permite la cámara.

El servidor MCP arranca esta misma parte solo; la herramienta `mirar()` devuelve una foto.
La carpeta `datos/` guarda el certificado y el código de acceso: no la compartas.

## Voz: el robot completo

```bash
.venv\Scripts\python.exe -m robot --cuerpo simulado   # sin EV3
.venv\Scripts\python.exe -m robot                     # con el EV3
```

1. El iPhone oye: la página detecta cuándo alguien habla y manda ese audio al PC.
2. Whisper lo convierte en texto en el PC (gratis; el audio no sale de la casa).
3. Si la frase empieza con el nombre del robot ("Oye Robot, ..."), si tocaste su cara,
   o si están en plena conversación, Claude piensa la respuesta y usa sus herramientas.
4. La respuesta sale por el parlante del iPhone. Mientras habla, el micrófono se apaga.

Decir "¡para!" o "¡alto!" detiene los motores al instante, sin pasar por Claude.

La clave de Anthropic se lee de la variable `ANTHROPIC_API_KEY` o del archivo
`datos\clave_anthropic.txt`. Sin clave, el robot funciona en modo eco: repite lo que oye.

## El EV3 por WiFi (ev3dev)

El EV3 corre `robot/ev3_red/servidor_ev3.py`, un servidor HTTPS (Python 3.5, sin
dependencias) que recibe órdenes del PC y tiene los reflejos adentro.

```bash
powershell -ExecutionPolicy Bypass -File robot\ev3_red\autorizar_ev3.ps1   # una vez: pide la contraseña del EV3
.venv\Scripts\python.exe -m robot.ev3_red instalar    # copia y arranca el servidor
.venv\Scripts\python.exe -m robot.ev3_red estado      # ¿responde? ¿qué tiene conectado?
.venv\Scripts\python.exe -m robot.ev3_red registro    # registro del servidor en el EV3
```

El PC solo confía en el certificado de este EV3 y cada orden lleva un código secreto
(todo en `datos\ev3`). Si reinicias el EV3, vuelve a arrancar el servidor con `instalar`
o desde el menú del EV3: File Browser → cuerpo_robot → arrancar.sh.

## Reflejos

Mientras se mueve, el robot revisa sus sensores unas 30 veces por segundo y frena solo
si ve un obstáculo a menos de `distancia_seguridad_cm` o si se presiona el sensor de
tacto. No ve hacia atrás ni a los lados.

## Configuración y datos privados

- Copia `robot.ejemplo.toml` como `robot.toml` y ajústalo (IP del EV3, tu WhatsApp para el
  modo vigilante...). `robot.toml` no se sube al repositorio.
- Todo lo privado vive en `datos/`, que tampoco se sube: la clave de Anthropic
  (`datos/clave_anthropic.txt`), las credenciales y el token de Google, las llaves y el
  certificado del EV3, las caras aprendidas, la memoria, las fotos y los modelos descargados.
