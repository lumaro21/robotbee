# RobotBee: an embodied-AI home robot

**A LEGO EV3 body, an iPhone face and Claude as the brain.** RobotBee listens, sees, thinks
and acts: you talk to it, it answers out loud, recognizes people with its camera, explores
the house to find someone, plays music and takes photos.

*Documentación completa en español: [README.es.md](README.es.md)*

<p align="center">
  <img src="docs/media/robotbee_preview.gif" alt="RobotBee introducing itself" width="280">
</p>

**▶ [Watch the 2-minute demo](docs/media/robotbee_demo_en.mp4)** (Spanish audio, English subtitles):
RobotBee introduces itself, plays a song on request, recognizes me with its camera,
explores the house until it finds me, and takes a photo to send to WhatsApp.

---

## Why I built it

I teach robotics, and I wanted to know whether a cheap educational robot could become a
genuinely useful assistant if you give it a modern AI brain. The answer is a robot that my
students can understand piece by piece: motors and sensors, speech, vision, and a language
model that decides what to do with tools.

## How it works

```
 iPhone (face, camera, mic, speaker)        PC                                  LEGO EV3 (body)
 ─────────────────────────────────       ───────────────────────────────       ─────────────────
  browser page: animated eyes  ─audio──▶  Whisper (local speech-to-text)
  front camera ───────────────photo──▶    OpenCV face recognition
                                          Claude (reasoning + tool use)
                                          MCP server: body exposed as tools ──▶ motors, sensors,
  speaker ◀──────────────── voice ─────   text-to-speech (Piper / ElevenLabs)      reflexes
                                          web control panel (127.0.0.1)
```

- **Brain:** Claude decides what to do and calls tools exposed by an **MCP server**
  (in Spanish: `avanzar` move, `girar` turn, `explorar` explore, `buscar_persona` find person,
  `seguir_persona` follow, `ir_a` go to, `mirar` look, `jugar` play...).
- **Body:** a common `Body` interface with three implementations: EV3 over USB/Bluetooth
  (stock LEGO firmware), EV3 over WiFi (ev3dev, a dependency-free HTTPS server running on the
  brick), and a **simulated robot** so everything can be developed and tested without hardware.
  The idea is to swap the EV3 for a LiDAR robot later without touching the brain.
- **Ears and voice:** the iPhone detects speech and sends it to the PC; **Whisper runs
  locally** (audio never leaves the house); answers are spoken sentence by sentence as Claude
  writes them, and you can interrupt the robot mid-sentence.
- **Eyes:** the iPhone's front camera; known faces are recognized on the PC.
- **Reflexes:** the robot checks its sensors about 30 times per second and stops by itself
  near obstacles; saying "stop!" halts the motors instantly without going through the AI.

## Features

- Voice conversation in Spanish with a wake word and nicknames, interruptible speech
- Face recognition, "who are you looking at?", "find Lu", "follow me"
- Autonomous exploration with obstacle avoidance and a text map of the house
- Music, games (hide and seek, Simon, dance), shopping list, reminders, memory of people
- Photos sent to WhatsApp; optional Gmail / Calendar / Tasks integration
- Cost controls: daily spending limit and automatic switch to a cheaper model for simple chats
- Local web control panel with live status, arrows and a big STOP button
- **450+ automated tests** (pytest), including a simulated robot

## Tech stack

Python 3.11 · Anthropic API (Claude) · Model Context Protocol (MCP) · faster-whisper ·
OpenCV · Piper TTS / ElevenLabs · LEGO EV3 (stock firmware and ev3dev) · HTML/JS face on an
iPhone over HTTPS · pytest

## Getting started

```bash
python -m venv .venv
.venv\Scripts\python.exe -m pip install -e ".[dev]"
copy robot.ejemplo.toml robot.toml
.venv\Scripts\python.exe -m robot --cuerpo simulado     # no EV3 needed
.venv\Scripts\python.exe -m pytest
```

On a Mac, [uv](https://docs.astral.sh/uv/) is the only requirement; the first run installs
everything, downloads the voice and face models and asks for your Anthropic key:

```bash
./arrancar.sh --simulado     # no EV3 needed
```

Not available on Mac: WhatsApp, next/previous song, and music with your own YouTube session.

Put your Anthropic key in the `ANTHROPIC_API_KEY` environment variable. Full setup
(EV3 over WiFi, iPhone face, voices) is documented in [README.es.md](README.es.md).

## Privacy

Personal data (API keys, learned faces, memory, photos, home map, phone numbers) lives in
`datos/` and `robot.toml`, which are git-ignored. Speech recognition runs locally; only the
transcribed text is sent to Claude.

## Author

**Luisa María Romero Martínez** — Mechatronics Engineer and robotics teacher, Bogotá, Colombia.
[LinkedIn](https://www.linkedin.com/in/luisa-romero-martinez-571485320) · [GitHub](https://github.com/lumaro21)

> I believe technology is one of the most powerful tools we have to build the world we want
> to live in, and that this world is built by teaching.
