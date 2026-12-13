#!/usr/bin/env python3
"""Mantiene un bot de Discord encendido: si se cierra o falla, lo reinicia.

Uso (en la misma carpeta que tu bot):
    python mantener_bot.py                 -> ejecuta bot.py
    python mantener_bot.py node index.js   -> ejecuta un bot de JavaScript
Para detenerlo: Ctrl+C
"""
import logging
import signal
import subprocess
import sys
import time
from pathlib import Path

CARPETA = Path(__file__).resolve().parent
COMANDO = sys.argv[1:] or [sys.executable, "bot.py"]

ESPERA_INICIAL = 5     # segundos antes del primer reinicio
ESPERA_MAXIMA = 300    # tope de espera si falla muchas veces seguidas
TIEMPO_ESTABLE = 60    # si duró más que esto, la espera vuelve al inicio

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [vigilante] %(message)s",
    handlers=[
        logging.StreamHandler(),
        logging.FileHandler(CARPETA / "vigilante.log", encoding="utf-8"),
    ],
)


def detener(*_):
    raise KeyboardInterrupt


def cerrar(proceso):
    if proceso is None or proceso.poll() is not None:
        return
    proceso.terminate()
    try:
        proceso.wait(timeout=10)
    except subprocess.TimeoutExpired:
        proceso.kill()


def main():
    signal.signal(signal.SIGTERM, detener)
    espera = ESPERA_INICIAL
    proceso = None

    try:
        while True:
            logging.info("Iniciando: %s", " ".join(COMANDO))
            inicio = time.monotonic()
            try:
                proceso = subprocess.Popen(COMANDO, cwd=CARPETA)
                codigo = proceso.wait()
                logging.warning("El bot se cerró (código %s)", codigo)
            except OSError as error:
                logging.error("No se pudo iniciar el bot: %s", error)

            if time.monotonic() - inicio > TIEMPO_ESTABLE:
                espera = ESPERA_INICIAL

            logging.info("Reiniciando en %s segundos...", espera)
            time.sleep(espera)
            espera = min(espera * 2, ESPERA_MAXIMA)
    except KeyboardInterrupt:
        logging.info("Detenido por el usuario")
    finally:
        cerrar(proceso)


if __name__ == "__main__":
    main()
