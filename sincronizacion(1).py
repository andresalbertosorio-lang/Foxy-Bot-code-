"""
sincronizacion.py: registra los comandos de Discord y los mantiene al día.
Sirve para todos los juegos del bot (ajedrez, dominó, ahorcado, estado...).

Cómo decide cuándo sincronizar:
- Al arrancar compara una "huella" de los comandos del código con la última que se registró.
  Si cambió algo (nombre, descripción u opciones), sincroniza. Si no, no toca nada.
- Cada 30 minutos comprueba que Discord todavía tenga los comandos. Si faltan, sincroniza.
- Opcional: variable SYNC_CADA_MIN (minutos) fuerza una sincronización completa periódica.
  Sin definir, no se hace. Discord limita cuántas sincronizaciones se pueden hacer al día.

Uso desde el bot (en setup_hook, después de añadir los comandos):
    import sincronizacion
    await sincronizacion.iniciar(self)
"""
import asyncio
import hashlib
import json
import os
import traceback

from discord.ext import tasks

DATA_DIR = os.environ.get("DATA_DIR", os.path.dirname(os.path.abspath(__file__)))
RUTA_HUELLA = os.path.join(DATA_DIR, "sync_comandos.json")
INTENTOS = 5
REVISAR_CADA_MIN = 30
SYNC_CADA_MIN = int(os.environ.get("SYNC_CADA_MIN", "0") or 0)

_cliente = None


def _huella(cliente) -> str:
    """Resumen de todos los comandos locales: si cambia cualquier opción o descripción, cambia la huella."""
    datos = []
    for c in cliente.tree.get_commands():
        try:
            datos.append(c.to_dict())
        except Exception:
            datos.append({"name": c.name, "description": c.description})
    texto = json.dumps(datos, sort_keys=True, ensure_ascii=False, default=str)
    return hashlib.sha256(texto.encode("utf-8")).hexdigest()


def _leer_huella():
    try:
        with open(RUTA_HUELLA, "r", encoding="utf-8") as f:
            return json.load(f).get("huella")
    except Exception:
        return None


def _guardar_huella(valor):
    try:
        with open(RUTA_HUELLA, "w", encoding="utf-8") as f:
            json.dump({"huella": valor}, f)
    except Exception as e:
        print("No se pudo guardar la huella de comandos:", e, flush=True)


async def sincronizar(cliente=None, intentos=INTENTOS) -> bool:
    """Registra los comandos en Discord. Reintenta con espera creciente si Discord no responde."""
    cliente = cliente or _cliente
    espera = 5
    for n in range(1, intentos + 1):
        try:
            await cliente.tree.sync()
            _guardar_huella(_huella(cliente))
            print(f"✅ Comandos sincronizados ({len(cliente.tree.get_commands())})", flush=True)
            return True
        except Exception as e:
            print(f"⚠️ No se pudieron sincronizar los comandos (intento {n}/{intentos}): {e}", flush=True)
            if n < intentos:
                await asyncio.sleep(espera)
                espera *= 2
    print(f"⚠️ Sincronización fallida; se volverá a intentar más tarde.", flush=True)
    return False


async def _faltan_en_discord(cliente) -> bool:
    locales = {c.name for c in cliente.tree.get_commands()}
    remotos = {c.name for c in await cliente.tree.fetch_commands()}
    if locales != remotos:
        print(f"🔁 Faltan comandos en Discord (faltan: {sorted(locales - remotos)}, "
              f"sobran: {sorted(remotos - locales)}).", flush=True)
        return True
    return False


@tasks.loop(minutes=REVISAR_CADA_MIN)
async def _vigilar():
    try:
        if _cliente is None:
            return
        if await _faltan_en_discord(_cliente):
            await sincronizar(_cliente)
    except Exception:
        traceback.print_exc()


@tasks.loop(minutes=SYNC_CADA_MIN or 60)
async def _sincronizar_periodico():
    try:
        if _cliente is not None:
            await sincronizar(_cliente)
    except Exception:
        traceback.print_exc()


async def iniciar(cliente):
    """Sincroniza al arrancar si cambió algo y empieza la vigilancia. No tumba el bot si falla."""
    global _cliente
    _cliente = cliente
    try:
        if _huella(cliente) != _leer_huella():
            print("🆕 Los comandos cambiaron desde la última vez: sincronizando.", flush=True)
            await sincronizar(cliente)
        else:
            print("✅ Comandos al día (sin cambios desde el último registro).", flush=True)
    except Exception:
        traceback.print_exc()
    _vigilar.start()
    if SYNC_CADA_MIN > 0:
        _sincronizar_periodico.start()
