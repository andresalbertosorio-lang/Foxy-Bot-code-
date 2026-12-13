"""
sincronizacion.py: registra los comandos de Discord y los mantiene sincronizados.
Sirve para cualquier juego del bot (ajedrez, dominó, ahorcado, estado...).
Uso desde el bot:
    import sincronizacion
    sincronizacion.iniciar(self)            # en setup_hook, después de añadir los comandos
"""
import asyncio
import traceback

from discord.ext import tasks

_cliente = None
INTENTOS = 5
REVISAR_CADA_MIN = 30


async def sincronizar(cliente=None, intentos=INTENTOS) -> bool:
    """Registra los comandos en Discord. Reintenta con espera creciente si Discord no responde."""
    cliente = cliente or _cliente
    espera = 5
    for n in range(1, intentos + 1):
        try:
            await cliente.tree.sync()
            print(f"✅ Comandos sincronizados ({len(cliente.tree.get_commands())})", flush=True)
            return True
        except Exception as e:
            print(f"⚠️ No se pudieron sincronizar los comandos (intento {n}/{intentos}): {e}", flush=True)
            if n < intentos:
                await asyncio.sleep(espera)
                espera *= 2
    print(f"⚠️ Sincronización fallida; se volverá a intentar en {REVISAR_CADA_MIN} minutos.", flush=True)
    return False


@tasks.loop(minutes=REVISAR_CADA_MIN)
async def _vigilar():
    """Si los comandos de Discord no coinciden con los del código, vuelve a sincronizar."""
    try:
        if _cliente is None:
            return
        locales = {c.name for c in _cliente.tree.get_commands()}
        remotos = {c.name for c in await _cliente.tree.fetch_commands()}
        if locales != remotos:
            print(f"🔁 Comandos desincronizados (faltan: {sorted(locales - remotos)}, "
                  f"sobran: {sorted(remotos - locales)}). Sincronizando…", flush=True)
            await sincronizar(_cliente)
    except Exception:
        traceback.print_exc()


async def iniciar(cliente):
    """Sincroniza al arrancar y empieza la revisión periódica. No lanza errores hacia el bot."""
    global _cliente
    _cliente = cliente
    try:
        await sincronizar(cliente)
    except Exception:
        traceback.print_exc()
    _vigilar.start()
