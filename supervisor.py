"""
supervisor.py — mantiene el bot siempre encendido.
Arranca bot_ajedrez.py y, si se cae por lo que sea, lo vuelve a lanzar solo.
Este proceso nunca termina, así que Railway no lo cuenta como "caído".
Comando de inicio:  python supervisor.py
"""
import os
import subprocess
import sys
import time

ARCHIVO = os.path.join(os.path.dirname(os.path.abspath(__file__)), "bot_ajedrez.py")
espera = 5

print("🛡️ Supervisor iniciado", flush=True)
while True:
    inicio = time.time()
    try:
        codigo = subprocess.call([sys.executable, ARCHIVO], env={**os.environ, "PYTHONUNBUFFERED": "1"})
    except Exception as e:
        print(f"⚠️ No se pudo lanzar el bot: {e}", flush=True)
        codigo = 1
    duracion = time.time() - inicio

    if codigo == 2:  # token o configuración mal: reintentar cada poco no sirve de nada
        print("⏸️ Error de configuración (mira el mensaje de arriba). Reintento en 10 minutos.", flush=True)
        time.sleep(600)
        continue

    espera = 5 if duracion > 120 else min(espera * 2, 300)
    print(f"🔄 El bot se detuvo (código {codigo}) tras {int(duracion)} s. Reinicio en {espera} s…", flush=True)
    time.sleep(espera)
