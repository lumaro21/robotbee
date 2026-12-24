#!/bin/bash
# Arranca RobotBee en un Mac con un solo comando. La primera vez instala lo necesario.
#
#   ./arrancar.sh              busca el EV3; si no está, usa el cuerpo simulado
#   ./arrancar.sh --simulado   directo sin el EV3
cd "$(dirname "$0")" || exit 1
python=.venv/bin/python
listo=.venv/instalado

fallar() { echo; echo "$1" >&2; exit 1; }

# 1. Los paquetes (en .venv, sin tocar el resto del Mac). Se repite si cambia pyproject.toml.
if [ ! -f "$listo" ] || [ pyproject.toml -nt "$listo" ]; then
    export PATH="$HOME/.local/bin:$PATH"
    command -v uv >/dev/null || fallar "Falta uv, que instala Python. Corre: curl -LsSf https://astral.sh/uv/install.sh | sh"
    echo "Instalando lo necesario (solo la primera vez, tarda unos minutos)..."
    [ -x "$python" ] || uv venv --python 3.12 .venv || fallar "No pude instalar Python."
    uv pip install --python "$python" -e ".[dev]" || fallar "No pude instalar los paquetes. Revisa el internet y vuelve a intentar."
    touch "$listo"
fi

# 2. Tu configuración
[ -f robot.toml ] || cp robot.ejemplo.toml robot.toml

# 3. La voz y los modelos de caras. Si no se pueden bajar, el robot arranca sin ellos.
voces=datos/modelos/voces
caras=datos/modelos/caras
mkdir -p "$voces" "$caras"
if [ ! -f "$voces/es_AR-daniela-high.onnx.json" ] || [ ! -f "$voces/es_AR-daniela-high.onnx" ]; then
    echo "Bajando la voz Daniela..."
    mkdir -p "$voces/parcial"  # aparte: si se corta a la mitad, no queda una voz dañada
    "$python" -m piper.download_voices es_AR-daniela-high --force-redownload --download-dir "$voces/parcial" \
        && mv "$voces"/parcial/* "$voces/" && rmdir "$voces/parcial" \
        || echo "No pude bajar la voz: usaré la del iPhone."
fi
bajar_cara() {
    [ -f "$caras/$2" ] && return
    echo "Bajando $2..."
    curl -fL --progress-bar -o "$caras/$2.parcial" \
        "https://github.com/opencv/opencv_zoo/raw/main/models/$1/$2" \
        && mv "$caras/$2.parcial" "$caras/$2" || echo "No pude bajarlo: no reconoceré caras."
}
bajar_cara face_detection_yunet face_detection_yunet_2023mar.onnx
bajar_cara face_recognition_sface face_recognition_sface_2021dec.onnx

# 4. La clave de Anthropic
if [ -z "$ANTHROPIC_API_KEY" ] && [ ! -s datos/clave_anthropic.txt ]; then
    echo
    echo "Pega tu clave de Anthropic y presiona Enter (no se ve al pegarla)."
    echo "Sin clave, solo Enter: el robot arranca repitiendo lo que oye."
    read -rs clave
    if [ -n "$clave" ]; then
        (umask 077; printf '%s\n' "$clave" > datos/clave_anthropic.txt)
        echo "Clave guardada en datos/clave_anthropic.txt, solo en este Mac."
    fi
fi

# 5. A correr
case "$1" in
    -s|--simulado|-Simulado) exec "$python" -m robot --cuerpo simulado ;;
esac
echo "Buscando el EV3..."
if "$python" -m robot.ev3_red preparar; then
    exec "$python" -m robot
fi
echo
echo "No encontré el EV3: arranco con el cuerpo simulado."
exec "$python" -m robot --cuerpo simulado
