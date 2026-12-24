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
.rrancar.ps1                                  # todo con un comando (o doble clic en arrancar.cmd)
.venv\Scripts\python.exe -m pytest
.venv\Scripts\python.exe -m robot.cli --cuerpo simulado prueba --mover
.venv\Scripts\python.exe -m robot.cli prueba            # con el EV3 conectado por USB
.venv\Scripts\python.exe -m robot.cli prueba --mover    # robot en el piso, con espacio
```

Para instalar desde cero (Python 3.11 o más nuevo), en la carpeta del proyecto:

```bash
python -m venv .venv
.venv\Scripts\python.exe -m pip install -e ".[dev]"         # todo lo necesario + pytest
.venv\Scripts\python.exe -m pip install -e ".[dev,gpu]"     # además, Whisper en una tarjeta NVIDIA
```

En un Mac basta con tener [uv](https://docs.astral.sh/uv/) y correr `./arrancar.sh --simulado`
(o `./arrancar.sh` para buscar el EV3): la primera vez instala todo, baja la voz y los modelos
de caras, crea `robot.toml` y pide la clave de Anthropic. En el Mac no hay WhatsApp, ni canción
siguiente o anterior, y la música se abre en un perfil aparte, sin tu sesión de YouTube.

La lista de paquetes está en `pyproject.toml`. Los modelos de Whisper y las voces se
descargan solos en `datos\modelos` la primera vez.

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
4. La respuesta sale por el parlante del iPhone **frase por frase**, apenas Claude la va
   escribiendo (la primera suele sonar en poco más de un segundo).
5. **Puedes interrumpirlo:** si le hablas mientras habla, se calla y te escucha, sin que
   tengas que decir su nombre (`interrumpir` en `[celular]`; ojo, con el micrófono
   encendido el iPhone puede sonar un poco más bajito).

**Ruido y conversaciones de fondo.** No le hace caso a un audio casi sin voz, ni al
"Gracias" que Whisper a veces inventa en el ruido. En plena conversación (sin decir su
nombre), solo atiende una voz casi tan fuerte como la de quien lo llamó (`margen_fondo_db`,
10 dB por defecto, en `[voz]`); y si igual parece una charla entre otras personas o la
tele, Claude lo nota y no contesta.

Decir "¡para!" o "¡alto!" detiene los motores al instante, sin pasar por Claude.

La clave de Anthropic se lee de la variable `ANTHROPIC_API_KEY` o del archivo
`datos\clave_anthropic.txt`. Sin clave, el robot funciona en modo eco: repite lo que oye.

### Voz de ElevenLabs

La voz más humana, en la nube:

1. Guarda tu clave de ElevenLabs (sola, en una línea) en `datos\clave_elevenlabs.txt`.
   Créala con permisos solo de *Text to Speech* (Access) y *Voices* (Read).
2. Reinicia el robot: en el registro dice cuántas voces tiene tu cuenta.
3. En el iPhone toca el **engranaje** y elige "ElevenLabs · Nombre" en *Voz*. Debajo está
   la casilla **"Si ElevenLabs se queda sin créditos, usar la voz del PC"**: marcada, cambia
   sola a Daniela cuando se acaban (y cada hora vuelve a probar); desmarcada, no cambia.

Las frases ya dichas quedan guardadas en `datos\voces_elevenlabs`, así que "¿Sí? Dime." y
los saludos no gastan créditos más de una vez. El panel muestra si ElevenLabs está lista o
sin créditos. Solo se envía a ElevenLabs el texto que dice el robot. Ajustes en
`[elevenlabs]` de `robot.toml`.

### Cambiar el modelo de Claude por voz

"Hey RobotBee, cambia a Sonnet" (o "usa Haiku", "ponte en modo Opus", "usa el más barato")
cambia el modelo al instante y lo guarda en `robot.toml` (`modelo_claude`), así que sigue
igual al reiniciar. "¿Qué modelo usas?" dice cuál tiene. Lo atiende el PC, sin gastar créditos.

| Modelo | Para qué | Precio (por millón de tokens, entrada / salida) |
|---|---|---|
| Opus 5.5 (por defecto) | el equilibrado | $4 / $20 |
| Sonnet 5.5 | más rápido, la mitad del precio | $2 / $10 |
| Haiku 5.5 | el más rápido y barato, menos listo | $0,10 / $0,50 |
| Fable 5.2 | el más inteligente, el doble de caro | $8 / $40 |

Al cambiar, empieza una conversación nueva.

### Cuidar el gasto

- **Límite diario** (`limite_diario_usd` en `[gasto]`, $3 por defecto): al pasar del 80 %
  lo avisa una vez; al llegar, deja de pensar con Claude hasta mañana, pero lo sencillo
  (parar, explorar, música, la hora) sigue. "Sube el límite a cinco dólares" lo cambia y
  "¿cuánto llevas gastado hoy?" lo dice. El panel lo muestra en verde, naranja o rojo.
- **Modelo automático** (`modelo_automatico`): una conversación que empieza con algo corto
  y sencillo (charlar, un dato rápido) la responde Haiku, unas 40 veces más barato; si
  después pide más (correo, agenda, cámara, buscar, explicar...), sigue el modelo
  principal con todo lo ya dicho. Para usar siempre el principal: `modelo_automatico = false`.

## El panel en el navegador

Con el robot corriendo, abre **http://127.0.0.1:8766** en el navegador de este PC:

- arriba, el estado: si el EV3 responde, la batería, si el iPhone está conectado, el modelo
  de Claude y lo gastado hoy;
- qué está haciendo (explorando, siguiéndote, yendo a la cocina...) y el mapa de la casa;
- flechas para moverlo (también con el teclado) y un botón grande de **DETENER**
  (o la barra espaciadora); botones para explorar, volver a casa e ir a un lugar;
- una caja para escribirle como si le hablaras, y para cambiar el modelo;
- el registro de lo que va pasando.

Solo se abre en este PC. `abrir_panel = true` en `robot.toml` lo abre solo al arrancar.

Además, el robot **avisa por voz** cuando la batería baja del 20 % y otra vez del 10 %.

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
(todo en `datos\ev3`). El certificado no depende de la IP: el PC reconoce al EV3 por su
clave, así que cambiar de red no obliga a reinstalar.

### Cuando el EV3 cambia de IP

No hace falta tocar `robot.toml`:

- `arrancar.ps1` (o doble clic en `arrancar.cmd`) busca el EV3 en la red, guarda su IP
  nueva, instala el servidor si no responde y abre el robot. Sin EV3, abre el simulado.
- Si el robot ya está corriendo y el EV3 cambia de red, lo busca y se reconecta solo
  (un movimiento que falló en ese momento hay que pedirlo otra vez).
- `python -m robot.ev3_red buscar` solo lo busca y guarda la IP.

Lo busca en la IP guardada, por el nombre `ev3dev.local` y revisando las redes del PC
(unos segundos). Solo acepta un aparato que tenga nuestro certificado o nuestra llave SSH.

## Reflejos

Mientras se mueve, el robot revisa sus sensores unas 30 veces por segundo y frena solo
si ve un obstáculo a menos de `distancia_seguridad_cm` o si se presiona el sensor de
tacto. No ve hacia atrás ni a los lados.

## Explorar solo

"Hey RobotBee, explora la casa" (o "date una vuelta", "anda solo") y el robot anda por su
cuenta hasta que le digas **"¡para!"** o "deja de explorar". Lo maneja el PC con el sensor
de distancia, así que no gasta créditos de Claude:

- Avanza en pasos cortos mirando al frente. Si algo le cierra el paso, mira a los lados y
  sigue por donde haya más espacio; si todo está cerrado, da media vuelta.
- Si choca con algo que el sensor no vio (las ruedas se atascan), retrocede un poco y gira.
- Se detiene solo con poca batería, si se queda encerrado o tras `max_minutos` (sección
  `[explorar]` de `robot.toml`). Cualquier movimiento a mano también lo detiene.

### La velocidad

Si no dices nada, se mueve al **30 %**, despacio para frenar a tiempo; al **seguirte**, al
**100 %**. En cualquier orden de moverse puedes decir cómo:

- "explora la casa **al 60 por ciento**", "ve a la cocina **rápido**" (60 %),
  "vuelve a casa **a toda velocidad**" (100 %), "sígueme **despacio**" (20 %);
- mientras ya va andando: "**más rápido**", "**más despacio**" o "**velocidad al 80**".

Cuanto más rápido va, desde más lejos empieza a frenar ante un obstáculo (a 100 %, unos
17 cm antes). Los giros nunca pasan del 50 %, para no perder el rumbo. Los valores por
defecto están en `[explorar]`: `velocidad` y `velocidad_seguir`.

### Bordes, escaleras y lados

Con un **sensor de color al frente mirando al piso** (a 1-2 cm), el EV3 frena solo cuando
deja de ver piso: una escalera o el borde de una mesa. Al explorar, retrocede y se da la
vuelta. Ponlo en `robot.toml`: `sensor_piso = "1"` (el puerto donde lo conectaste).

Con **sensores de distancia a los lados** (`sensor_izquierda`, `sensor_derecha`, y
`sensor_frente` para decir cuál mira al frente), elige hacia dónde girar sin tener que
mirar a cada lado. Sin estos sensores todo funciona igual que antes.

### Volver a casa

"Hey RobotBee, vuelve a casa" (o "regresa al punto de partida") lo lleva de vuelta al
lugar donde arrancó el programa: sigue sus pasos al revés, saltándose las vueltas, y va
directo si ve el camino despejado. Las cuentas de lo que se movió (odometría) acumulan
un poco de error, así que en recorridos largos puede quedar a unos centímetros.

### Sígueme

"Hey RobotBee, sígueme" (o "ven conmigo", "sigue a Lu"): mírale un momento para que vea
tu cara y aprenda los colores de tu ropa; después va detrás de ti aunque camines de
espaldas, y te espera a medio metro. Si te pierde de vista, gira buscándote; si no te
encuentra, lo dice. "Deja de seguirme" o "¡para!" lo detienen. Corre en el PC, sin
créditos. Aprende la ropa de la cara para abajo (de cerca, la cámara solo ve las
piernas) y funciona con ropa de color o gris; si la cámara llega en espejo, lo nota
y lo corrige solo (`camara_espejo` en `[buscar]`). En el registro del panel cuenta
cuándo te ve y por qué te pierde.

### Las partes de la casa

Mientras explora, cada 10 pasos le muestra una foto a Claude Haiku para anotar en qué
parte de la casa está (cocina, sala, pasillo...), con su posición. Cuesta una fracción de
centavo por foto (`reconocer_lugares_cada_pasos` en `[explorar]`; 0 = apagado). Claude
lo consulta con la herramienta `lugares_vistos`.

### El mapa de la casa y «ve a la cocina»

Mientras se mueve (explorando, siguiéndote, buscando o con órdenes a mano), el robot anota
en cuadritos de 10 cm lo que está libre, los obstáculos y los bordes, y lo guarda en
`datos\mapa_casa.json` junto con los lugares que reconoció (cocina, sala...).

- "Hey RobotBee, **ve a la cocina**" (o "llévame al baño"): calcula la ruta más corta por
  lo que conoce, rodeando lo ocupado y sin pasar nunca por un borde. Si encuentra algo
  nuevo en el camino, lo anota y calcula otra ruta.
- "**Olvida el mapa**" lo borra (por ejemplo, si moviste los muebles o cambiaste la base).
- Claude ve el mapa con la herramienta `mapa` y va a un lugar con `ir_a`.

**Importante:** el robot mide su posición desde donde arranca el programa. Para que el
mapa sirva de un día para otro, enciéndelo siempre en el mismo sitio (su **base**) y
mirando hacia el mismo lado. Las cuentas de lo que se mueve acumulan error en recorridos
largos; el sensor de distancia sigue frenándolo ante lo que el mapa no sabe. El simulado
guarda su mapa aparte (`datos\mapa_simulado.json`).

### Que no se pierda: calibrar y giroscopio

El robot sabe dónde está contando cuánto giran sus ruedas. Si el diámetro de las ruedas o
la separación entre ellas no son exactos, cada giro sale un poco corrido y, tras un rato
explorando, cree estar en otro lado. Para ajustarlo:

```bash
.venv\Scripts\python.exe -m robot.cli calibrar
```

Avanza 1 m y da una vuelta completa; tú mides cuánto avanzó de verdad y cuántos grados se
pasó o le faltó, y lo guarda en `robot.toml`. Después, "olvida el mapa" y que explore de
nuevo, para que el mapa se arme con las medidas buenas.

Con un **sensor giroscopio** de LEGO conectado (en cualquier puerto de sensor), el robot lo
usa solo para saber cuánto giró de verdad, aunque las ruedas patinen: es lo que más ayuda a
que no se pierda. Si está montado al revés, lo nota y lo corrige.

### Buscar a alguien

"Hey RobotBee, busca a Lu" (una cara que ya aprendió) o "busca a alguien". Explora igual,
pero al empezar y cada pocos pasos da una vuelta completa mirando con la cámara. Cuando ve
la cara, gira hasta tenerla al centro, se acerca hasta medio metro y dice "¡Te encontré, Lu!".
Si no la encuentra en `max_minutos` (sección `[buscar]`), se rinde y lo dice.

La cámara va cerca del piso: encuentra mejor a personas sentadas o a 2–3 metros, mirando
más o menos hacia el robot. Si al ver a la persona gira para el lado contrario, pon
`camara_espejo = true`.

Para probarlo sin la voz:

```bash
.venv\Scripts\python.exe -m robot.cli explorar                          # Ctrl+C lo detiene
.venv\Scripts\python.exe -m robot.cli --cuerpo simulado explorar --pasos 60
```

## Juegos

Los juegos con el cuerpo los maneja el PC (`robot/juegos.py`), sin gastar créditos.
"¡Para!" o "ya no juguemos" terminan cualquiera.

| Di… | Qué pasa |
|---|---|
| "juguemos a las escondidas" | Cara dormida, cuenta hasta veinte y sale a buscar una cara. "¡Te encontré! ¡Gané!" o "¡Me rindo! ¡Ganaste!" |
| "juguemos a las estatuas" (o "congelados") | Pone música 6–12 s; al pararla grita "¡Estatuas!" y mira 4 s con la cámara si alguien se mueve. 5 rondas, y dice cuántas veces los pilló |
| "juguemos Simón dice" | Obedece solo si empiezas con "Simón dice": gira (a la izquierda), avanza, retrocede, da una vuelta, baila, pita, saluda, pon cara feliz/triste/sorprendido… Sin "Simón dice" se burla. Se acaba solo tras 10 min sin órdenes |
| "baila" | Baila con giros y caras hasta que le digas "para" (o "ya no bailes"; se cansa a los 5 min). El brick no narra lo que hace: toca una melodía animada por su bocina, y en la cara del iPhone salen notas musicales y los ojos saltan al ritmo (necesita el servidor del EV3 versión 7: `python -m robot.ev3_red instalar`; con uno viejo, el PC le manda nota por nota) |

Los juegos de palabras los lleva Claude en la conversación: "juguemos adivinanzas",
"veinte preguntas", "una trivia", "un trabalenguas", "veo veo" (con la cámara) o "inventemos
un cuento". Claude también puede empezar los del cuerpo con la herramienta `jugar`.

Para las escondidas y las estatuas hace falta la cámara del iPhone; las escondidas, además,
los modelos de caras. La cámara va cerca del piso: en las estatuas ponlo donde vea a todos.

### Juegos en la pantalla de los ojos

El botón del control (arriba, junto al engranaje) abre el menú; también por voz:
"juguemos triqui", "…ahorcado", "…piedra, papel o tijera", "…memoria", "…atrapa la abeja",
"…Simón de colores".
Se juegan tocando el iPhone, y el robot comenta, pone caras y pita al terminar.

| Juego | Cómo es |
|---|---|
| Triqui | Tú eres la X. El robot juega bien pero a veces se equivoca; se turnan para empezar y lleva el marcador |
| Ahorcado | Palabras de animales, frutas, la casa y transportes; el robot dice la pista. 6 vidas |
| Piedra, papel o tijera | Al mejor de 5 (el primero en llegar a 3). A veces el robot juega contra tu mano favorita |
| Memoria | 8 parejas de dibujos; cuenta los intentos |
| Atrapa la abeja | 20 segundos tocando una abeja que va cada vez más rápido; guarda tu récord |
| Simón de colores | El robot prende una secuencia de colores con su nota; tú la repites. Cada ronda, un color más y un poco más rápido; guarda tu récord |

"Salir" vuelve a la cara; "ya no juguemos" también la cierra (el "¡para!" no: ese es para
los motores). La página le cuenta al PC cómo va cada juego por `POST /juego`.

### Veo veo, concurso y karaoke

- **Veo veo**: "juguemos veo veo". Claude mira la foto de la cámara, elige un objeto y da
  pistas ("una cosita que empieza por la letra…"); también puede adivinar el tuyo.
- **Concurso de preguntas**: "hagamos un concurso, jugamos Lu y Ana". Claude hace las
  preguntas y lleva el marcador, que sale arriba a la derecha en la pantalla de los ojos.
- **Karaoke**: "karaoke de la bamba" o "cantemos Soda Stereo". Busca la versión karaoke con
  letra en YouTube (en el PC) y los ojos saltan y cambian de color con el ritmo. Mientras
  tanto solo hace caso si dices su nombre (para no contestarle a la canción). "¡Para!" o
  "pausa la música" lo terminan.

## Las personas de la casa

Usa las caras que aprendió ("aprende mi cara, soy Lu"):

- **Se acuerda de ti**: si le cuentas algo para preguntar después ("mañana tengo examen"), lo
  anota. La próxima vez que reconozca tu cara te saluda por el nombre y te pregunta cómo te
  fue (ese saludo lo piensa Claude). Las notas de más de dos semanas ya no se preguntan.
- **Mensajes**: "cuando veas a Ana, dile que la comida está en la nevera". Se lo dice en voz
  alta apenas reconozca su cara, aunque ya la haya saludado.
- Claude sabe a quién está viendo la cámara (le llega como "[Ves a: Lu]").

Se guarda en `datos/personas.json`.

## Lista de compras

"Agrega leche, pan y huevos a la lista", "quita el pan de la lista", "¿qué hay en la lista?",
"mándame la lista" (llega a tu WhatsApp, el de `[compras] telefono` o, si está vacío, el de
`[vigilante] telefono`), "borra la lista". Lo atiende el PC solo, sin gastar créditos. Se
guarda en `datos/compras.json`.

## Que se sienta vivo

- **Se aburre**: si nadie le habla en `aburrirse_min` minutos (sección `[vida]`), de día y
  con alguien cerca según la cámara, mira alrededor, suspira o propone un juego. Si nadie le
  hace caso, espera cada vez más antes de insistir. No lo hace explorando, jugando, con
  música ni en pausa.
- **Sonidos**: el micrófono del iPhone distingue aplausos (dos o más golpes cortos seguidos:
  da las gracias y baila un poquito) de un golpe fuerte y solo (se sorprende). No reacciona
  mientras él habla, ni con música sonando. `reaccionar_sonidos = false` lo apaga.

## Sus nombres

Responde a `nombre` y a los `apodos` de `robot.toml` (por ejemplo RobotBee, Roberto y Bee).
Los apodos cortos o comunes, como "Bee" (suena como "vi") o "Gordo", solo cuentan
al principio y con una pausa ("Bee, ¿qué hora es?"), solos ("¿Bee?") o después de
"hey/oye" ("oye gordo, baila"): "qué gordo está el perro" no lo despierta. Claude también
sabe que son apodos de cariño.

## Si responde lento: la memoria del PC

Con poca memoria libre, Windows saca a Whisper de la RAM y cada respuesta tarda varios
segundos más. El robot lo vigila: si quedan menos de `memoria_minima_mb` (sección `[pc]`,
800 MB) por un rato, lo dice en voz alta y nombra los programas que más gastan. El panel
muestra cuánta memoria queda. Lo que más ayuda: cerrar pestañas de Chrome, VS Code, Acrobat
o la app de ChatGPT, pausar OneDrive, y reiniciar el robot después.

## Configuración y datos privados

- Copia `robot.ejemplo.toml` como `robot.toml` y ajústalo (IP del EV3, tu WhatsApp para el
  modo vigilante...). `robot.toml` no se sube al repositorio.
- Todo lo privado vive en `datos/`, que tampoco se sube: la clave de Anthropic
  (`datos/clave_anthropic.txt`), las credenciales y el token de Google, las llaves y el
  certificado del EV3, las caras aprendidas, la memoria, las fotos y los modelos descargados.
