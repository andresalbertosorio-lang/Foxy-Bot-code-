"""
domino.py: dominó con reglas de muerte, 2 jugadores (1 contra 1) o 4 (2 contra 2).
Los asientos libres se pueden rellenar con bots. Se integra en bot_ajedrez.py.
"""
import asyncio
import io
import json
import os
import random
import time
import traceback
from typing import Optional

import discord
from discord import app_commands
from discord.ext import tasks
from PIL import Image, ImageDraw, ImageFont

DATA_DIR = os.environ.get("DATA_DIR", os.path.dirname(os.path.abspath(__file__)))
RUTA_CFG = os.path.join(DATA_DIR, "config_domino.json")
RUTA_STATS = os.path.join(DATA_DIR, "stats_domino.json")

CFG_DEFECTO = {"canal_id": None, "rol_id": None, "max_partidas": 3, "ping_turno": True,
               "permitir_bots": True, "estadisticas": True, "timeout_min": 15}
OPCIONES_BOOL = {
    "ping_turno": "Mencionar al jugador cuando le toca",
    "permitir_bots": "Rellenar asientos libres con bots",
    "estadisticas": "Guardar victorias y ranking",
}
FICHAS = [(a, b) for a in range(7) for b in range(a, 7)]
_bot = None


def _cargar(ruta):
    try:
        with open(ruta, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return {}


def _guardar(ruta, datos):
    try:
        with open(ruta, "w", encoding="utf-8") as f:
            json.dump(datos, f, indent=2, ensure_ascii=False)
    except Exception as e:
        print("No se pudo guardar", ruta, e, flush=True)


CONFIGS = _cargar(RUTA_CFG)
STATS = _cargar(RUTA_STATS)
partidas: dict = {}  # (guild_id, user_id) -> Partida


def get_cfg(gid) -> dict:
    return {**CFG_DEFECTO, **CONFIGS.get(str(gid), {})}


def set_cfg(gid, **cambios):
    cfg = get_cfg(gid)
    cfg.update(cambios)
    CONFIGS[str(gid)] = cfg
    _guardar(RUTA_CFG, CONFIGS)


PIPS = {0: [], 1: [(1, 1)], 2: [(0, 0), (2, 2)], 3: [(0, 0), (1, 1), (2, 2)],
        4: [(0, 0), (0, 2), (2, 0), (2, 2)], 5: [(0, 0), (0, 2), (1, 1), (2, 0), (2, 2)],
        6: [(0, 0), (0, 1), (0, 2), (2, 0), (2, 1), (2, 2)]}
TAM = 48  # tamaño de media ficha en píxeles
_FUENTES = ["/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf", "DejaVuSans.ttf"]


def _mitad(draw, x, y, s, valor):
    c = s / 3
    r = c * 0.3
    for gx, gy in PIPS[valor]:
        cx, cy = x + c * gx + c / 2, y + c * gy + c / 2
        draw.ellipse((cx - r, cy - r, cx + r, cy + r), fill="#1a1a1a")


def _ficha(draw, x, y, a, b):
    draw.rounded_rectangle((x, y, x + 2 * TAM, y + TAM), radius=8, fill="#fdfdf8", outline="#333", width=2)
    draw.line((x + TAM, y + 6, x + TAM, y + TAM - 6), fill="#333", width=2)
    _mitad(draw, x + 6, y + 6, TAM - 12, a)
    _mitad(draw, x + TAM + 6, y + 6, TAM - 12, b)


def _png(img) -> bytes:
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


def render_mesa(p: "Partida") -> Optional[bytes]:
    """Imagen del tablero: fichas colocadas en filas de 10."""
    if not p.mesa:
        return None
    por_fila = 10
    filas = [p.mesa[i:i + por_fila] for i in range(0, len(p.mesa), por_fila)]
    ancho = max(len(f) for f in filas) * (2 * TAM + 8) + 24
    alto = len(filas) * (TAM + 12) + 24
    img = Image.new("RGB", (ancho, alto), "#2e7d32")
    d = ImageDraw.Draw(img)
    for r, fila in enumerate(filas):
        for c, (a, b) in enumerate(fila):
            _ficha(d, 12 + c * (2 * TAM + 8), 12 + r * (TAM + 12), a, b)
    return _png(img)


def render_mano(fichas) -> bytes:
    """Imagen con tus fichas, en filas de 7."""
    fichas = list(fichas) or [(0, 0)]
    filas = [fichas[i:i + 7] for i in range(0, len(fichas), 7)]
    ancho = 7 * (2 * TAM + 8) + 24
    alto = len(filas) * (TAM + 12) + 24
    img = Image.new("RGB", (ancho, alto), "#1b5e20")
    d = ImageDraw.Draw(img)
    for r, fila in enumerate(filas):
        for c, (a, b) in enumerate(fila):
            _ficha(d, 12 + c * (2 * TAM + 8), 12 + r * (TAM + 12), a, b)
    return _png(img)


def fmt(f) -> str:
    return f"[{f[0]}|{f[1]}]"


def _orientar(f, v):
    """Devuelve (lado_externo, lado_interno) para que la mitad con valor v quede pegada al tablero."""
    a, b = f
    return (b, a) if a == v else (a, b)


# ----------------------------------------------------------------------------
# REGLAS
# ----------------------------------------------------------------------------
class Partida:
    def __init__(self, gid, canal_id, n, uid, nombre, dificultad="medio"):
        self.gid, self.canal_id, self.n = gid, canal_id, n
        self.dificultad = dificultad
        self.asientos = [None] * n
        self.asientos[0] = {"uid": uid, "bot": False, "nombre": nombre}
        self.started = False
        self.manos = [[] for _ in range(n)]
        self.pozo, self.mesa = [], []
        self.extremos, self.abrir = None, None
        self.turno, self.pases, self.ganador, self.fin = 0, 0, None, None
        self.historial, self.msg_id = [], None
        self.ultimo = time.time()
        self.lock = asyncio.Lock()

    def equipo(self, i) -> int:
        return i % 2 if self.n == 4 else i

    def nombre(self, i) -> str:
        a = self.asientos[i]
        return a["nombre"] if a else "—"

    def nombre_equipo(self, g) -> str:
        return " y ".join(self.nombre(i) for i in range(self.n) if self.equipo(i) == g)

    def seat_de(self, uid) -> Optional[int]:
        for i, a in enumerate(self.asientos):
            if a and not a["bot"] and a["uid"] == uid:
                return i
        return None

    def uids(self) -> list:
        return [a["uid"] for a in self.asientos if a and not a["bot"]]

    def repartir(self):
        while True:
            fichas = FICHAS[:]
            random.shuffle(fichas)
            self.manos = [sorted(fichas[i * 7:(i + 1) * 7]) for i in range(self.n)]
            self.pozo = fichas[self.n * 7:]
            mejor = None
            for i, mano in enumerate(self.manos):
                for f in mano:
                    if f[0] == f[1] and (mejor is None or f[0] > mejor[0][0]):
                        mejor = (f, i)
            if mejor:  # quien tenga el doble más alto empieza
                self.abrir, self.turno = mejor[0], mejor[1]
                break
        self.mesa, self.extremos, self.pases = [], None, 0
        self.historial = [f"🎲 {self.nombre(self.turno)} tiene el doble más alto y empieza con {fmt(self.abrir)}."]

    def jugadas(self, i) -> list:
        """Lista de (ficha, lado) con lado 'i' (izquierda) o 'd' (derecha)."""
        res = []
        for f in self.manos[i]:
            if self.extremos is None:
                if f == self.abrir:
                    res.append((f, "d"))
                continue
            izq, der = self.extremos
            if f[0] == izq or f[1] == izq:
                res.append((f, "i"))
            if f[0] == der or f[1] == der:
                res.append((f, "d"))
        return res

    def colocar(self, i, f, lado):
        self.manos[i].remove(f)
        if self.extremos is None:
            self.mesa = [f]
            self.extremos = [f[0], f[1]]
            return
        if lado == "i":
            ext, inter = _orientar(f, self.extremos[0])
            self.mesa.insert(0, (ext, inter))
            self.extremos[0] = ext
        else:
            ext, inter = _orientar(f, self.extremos[1])
            self.mesa.append((inter, ext))
            self.extremos[1] = ext

    def aplicar(self, i, f, lado):
        self.colocar(i, f, lado)
        self.ultimo = time.time()
        self.historial.append(f"▶️ {self.nombre(i)} juega {fmt(f)}")
        if not self.manos[i]:
            self.ganador = self.equipo(i)
            self.fin = f"🏆 {self.nombre(i)} se queda sin fichas. ¡Gana {self.nombre_equipo(self.ganador)}!"
            return
        self.pases = 0
        self.turno = (i + 1) % self.n
        self.historial.extend(self.avanzar())
        self.historial = self.historial[-6:]

    def avanzar(self) -> list:
        """Roba si hace falta y pasa si no hay jugadas. Devuelve avisos para el historial."""
        avisos = []
        while self.ganador is None:
            i = self.turno
            if self.jugadas(i):
                break
            if self.pozo:
                self.manos[i].append(self.pozo.pop())
                avisos.append(f"🃏 {self.nombre(i)} roba una ficha.")
                continue
            self.pases += 1
            avisos.append(f"⏭️ {self.nombre(i)} pasa.")
            if self.pases >= self.n:
                self._bloqueo()
                break
            self.turno = (i + 1) % self.n
        return avisos

    def _bloqueo(self):
        pts = [0, 0]
        for i, mano in enumerate(self.manos):
            pts[self.equipo(i)] += sum(a + b for a, b in mano)
        if pts[0] == pts[1]:
            self.ganador = "empate"
            self.fin = f"🤝 Tablas: nadie puede jugar y ambos lados suman {pts[0]} puntos."
        else:
            g = 0 if pts[0] < pts[1] else 1
            self.ganador = g
            self.fin = f"🔒 Bloqueo. Gana {self.nombre_equipo(g)} con {pts[g]} puntos (el rival tiene {pts[1 - g]})."

    def abandonar(self, seat):
        g = 1 - self.equipo(seat)
        self.ganador = g
        self.fin = f"🏳️ {self.nombre(seat)} abandona. ¡Gana {self.nombre_equipo(g)}!"


def elegir_bot(p: Partida, i):
    """Elige jugada del bot según la dificultad: fácil (al azar), medio y difícil."""
    jug = p.jugadas(i)
    if p.dificultad == "facil" or (p.dificultad == "medio" and random.random() < 0.4):
        return random.choice(jug)
    if p.dificultad == "medio":
        return max(jug, key=lambda m: sum(m[0]) + random.random())

    propias = p.manos[i]

    def puntuar(m):
        f, lado = m
        # extremo nuevo tras la jugada
        if p.extremos is None:
            nuevos = list(f)
        else:
            izq, der = p.extremos
            if lado == "i":
                nuevos = [f[1] if f[0] == izq else f[0], der]
            else:
                nuevos = [izq, f[1] if f[0] == der else f[0]]
        resto = [x for x in propias if x != f]
        flexibles = sum(1 for x in resto if nuevos[0] in x or nuevos[1] in x)
        return sum(f) + (6 if f[0] == f[1] else 0) + 2 * flexibles + random.random()

    return max(jug, key=puntuar)


def _activas(gid) -> int:
    return len({id(p) for (g, _), p in partidas.items() if g == gid})


def _registrar(p: Partida):
    g = STATS.setdefault(str(p.gid), {})
    for i, a in enumerate(p.asientos):
        if not a or a["bot"]:
            continue
        s = g.setdefault(str(a["uid"]), {"j": 0, "g": 0})
        s["j"] += 1
        if isinstance(p.ganador, int) and p.equipo(i) == p.ganador:
            s["g"] += 1
    _guardar(RUTA_STATS, STATS)


def _cerrar(p: Partida):
    for u in p.uids():
        partidas.pop((p.gid, u), None)
    if get_cfg(p.gid)["estadisticas"]:
        _registrar(p)


# ----------------------------------------------------------------------------
# DISCORD
# ----------------------------------------------------------------------------
async def _canal(cid):
    if not cid or _bot is None:
        return None
    try:
        return _bot.get_channel(cid) or await _bot.fetch_channel(cid)
    except Exception:
        return None


async def _borrar(cid, mid):
    try:
        ch = await _canal(cid)
        if ch:
            await ch.get_partial_message(mid).delete()
    except Exception:
        pass


def emb_lobby(p: Partida):
    cfg = get_cfg(p.gid)
    filas = []
    for i, a in enumerate(p.asientos):
        eq = f" · Equipo {'AB'[p.equipo(i)]}" if p.n == 4 else ""
        if a is None:
            filas.append(f"**{i + 1}.** _(libre)_{eq}")
        elif a["bot"]:
            filas.append(f"**{i + 1}.** {a['nombre']}{eq}")
        else:
            filas.append(f"**{i + 1}.** <@{a['uid']}>{eq}")
    extra = " Los libres se rellenan con bots (dificultad: " + p.dificultad + ")." if cfg["permitir_bots"] else ""
    emb = discord.Embed(
        title=f"🎲 Dominó · mesa de {p.n}",
        description="Pulsa **Unirse**. Quien creó la mesa pulsa **Empezar** cuando estén listos." + extra,
        color=discord.Color.blurple())
    emb.add_field(name="Jugadores", value="\n".join(filas), inline=False)
    emb.set_footer(text="Reglas de muerte: cada uno roba y gana quien se queda sin fichas")
    return emb


def emb_mesa(p: Partida):
    mesa = " ".join(f"[{x}|{y}]" for x, y in p.mesa) if p.mesa else "_(vacía)_"
    desc = f"**Mesa:** {mesa}"
    if p.extremos:
        desc += f"\n**Extremos:** izquierda {p.extremos[0]} · derecha {p.extremos[1]}"
    desc += f"\n**Turno:** {p.nombre(p.turno)}"
    emb = discord.Embed(title=f"🎲 Dominó · {p.n} jugadores", description=desc, color=discord.Color.green())
    emb.add_field(name="Fichas por jugador", value="\n".join(f"{p.nombre(i)}: {len(p.manos[i])}" for i in range(p.n)), inline=False)
    if p.historial:
        emb.add_field(name="Últimos movimientos", value="\n".join(p.historial[-4:]), inline=False)
    emb.set_footer(text="Pulsa Jugar cuando sea tu turno · Mi mano te enseña tus fichas en privado")
    return emb


def emb_final(p: Partida):
    emb = discord.Embed(title="🏁 Partida terminada", description=p.fin, color=discord.Color.gold())
    mesa = " ".join(f"[{x}|{y}]" for x, y in p.mesa)
    if mesa:
        emb.add_field(name="Mesa final", value=mesa, inline=False)
    if p.historial:
        emb.add_field(name="Últimos movimientos", value="\n".join(p.historial[-4:]), inline=False)
    return emb


async def publicar(p: Partida):
    """Juega los turnos de los bots y publica el estado actual. Llamar con p.lock adquirido."""
    while p.ganador is None and p.asientos[p.turno]["bot"]:
        await asyncio.sleep(1.2)
        f, lado = elegir_bot(p, p.turno)
        p.aplicar(p.turno, f, lado)

    canal = await _canal(p.canal_id)
    cfg = get_cfg(p.gid)
    kw = {"allowed_mentions": discord.AllowedMentions(users=True)}
    png = render_mesa(p)
    if p.ganador is not None:
        _cerrar(p)
        emb = emb_final(p)
        if cfg["ping_turno"] and p.uids():
            kw["content"] = " ".join(f"<@{u}>" for u in p.uids())
    else:
        emb = emb_mesa(p)
        kw["view"] = TableView(p)
        turno = p.asientos[p.turno]
        if cfg["ping_turno"] and not turno["bot"]:
            kw["content"] = f"<@{turno['uid']}> ¡te toca jugar!"
    if png:
        emb.set_image(url="attachment://mesa.png")
        kw["file"] = discord.File(io.BytesIO(png), filename="mesa.png")
    kw["embed"] = emb
    if canal is None:
        return
    msg = await canal.send(**kw)
    if p.msg_id:
        await _borrar(p.canal_id, p.msg_id)
    p.msg_id = msg.id


async def ejecutar(inter, p: Partida, seat, f, lado):
    async with p.lock:
        if p.ganador is not None or p.turno != seat or (f, lado) not in p.jugadas(seat):
            return await inter.response.edit_message(content="Esa jugada ya no es válida.", view=None)
        p.aplicar(seat, f, lado)
        await inter.response.edit_message(content=f"✅ Jugaste {fmt(f)}.", view=None)
        await publicar(p)


class LadoView(discord.ui.View):
    def __init__(self, p, seat, f, lados):
        super().__init__(timeout=300)
        self.p, self.seat, self.f = p, seat, f
        for lado, label in (("i", "⬅️ Izquierda"), ("d", "Derecha ➡️")):
            if lado in lados:
                b = discord.ui.Button(label=label, style=discord.ButtonStyle.primary)
                b.callback = self._cb(lado)
                self.add_item(b)

    def _cb(self, lado):
        async def cb(inter):
            await ejecutar(inter, self.p, self.seat, self.f, lado)
        return cb


class FichaView(discord.ui.View):
    def __init__(self, p, seat, jug):
        super().__init__(timeout=300)
        self.p, self.seat, self.jug = p, seat, jug
        fichas = sorted({f for f, _ in jug})
        sel = discord.ui.Select(placeholder="Elige la ficha",
                                options=[discord.SelectOption(label=fmt(f), value=f"{f[0]}-{f[1]}") for f in fichas])
        sel.callback = self._elegida
        self.add_item(sel)

    async def _elegida(self, inter):
        a, b = map(int, inter.data["values"][0].split("-"))
        f = (a, b)
        lados = [lado for ff, lado in self.jug if ff == f]
        if len(set(lados)) == 1:
            return await ejecutar(inter, self.p, self.seat, f, lados[0])
        await inter.response.edit_message(content=f"¿Por qué lado pones {fmt(f)}?",
                                          view=LadoView(self.p, self.seat, f, lados))


class TableView(discord.ui.View):
    def __init__(self, p: Partida):
        super().__init__(timeout=21600)
        self.p = p

    @discord.ui.button(label="Jugar", emoji="🎯", style=discord.ButtonStyle.primary)
    async def jugar(self, inter: discord.Interaction, button: discord.ui.Button):
        p = self.p
        seat = p.seat_de(inter.user.id)
        if seat is None:
            return await inter.response.send_message("No estás en esta partida.", ephemeral=True)
        if p.ganador is not None:
            return await inter.response.send_message("La partida ya terminó.", ephemeral=True)
        if seat != p.turno:
            return await inter.response.send_message(f"Todavía no es tu turno. Juega {p.nombre(p.turno)}.", ephemeral=True)
        jug = p.jugadas(seat)
        if not jug:
            return await inter.response.send_message("No tienes ninguna ficha que encaje ahora.", ephemeral=True)
        await inter.response.send_message("**Elige la ficha:**", view=FichaView(p, seat, jug), ephemeral=True)

    @discord.ui.button(label="Mi mano", emoji="🃏", style=discord.ButtonStyle.secondary)
    async def mano(self, inter: discord.Interaction, button: discord.ui.Button):
        seat = self.p.seat_de(inter.user.id)
        if seat is None:
            return await inter.response.send_message("No estás en esta partida.", ephemeral=True)
        txt = " ".join(fmt(f) for f in self.p.manos[seat]) or "(sin fichas)"
        archivo = discord.File(io.BytesIO(render_mano(self.p.manos[seat])), filename="mano.png")
        await inter.response.send_message(f"Tus fichas: {txt}", file=archivo, ephemeral=True)


class LobbyView(discord.ui.View):
    def __init__(self, p: Partida):
        super().__init__(timeout=1800)
        self.p = p

    @discord.ui.button(label="Unirse", emoji="➕", style=discord.ButtonStyle.success)
    async def unirse(self, inter: discord.Interaction, button: discord.ui.Button):
        p = self.p
        if p.started:
            return await inter.response.send_message("La partida ya empezó.", ephemeral=True)
        if p.seat_de(inter.user.id) is not None:
            return await inter.response.send_message("Ya estás en esta mesa.", ephemeral=True)
        if (p.gid, inter.user.id) in partidas:
            return await inter.response.send_message("Ya estás en otra partida de dominó.", ephemeral=True)
        libre = next((i for i, a in enumerate(p.asientos) if a is None), None)
        if libre is None:
            return await inter.response.send_message("La mesa está llena.", ephemeral=True)
        p.asientos[libre] = {"uid": inter.user.id, "bot": False, "nombre": inter.user.display_name}
        partidas[(p.gid, inter.user.id)] = p
        await inter.response.edit_message(embed=emb_lobby(p), view=self)

    @discord.ui.button(label="Salir", emoji="🚪", style=discord.ButtonStyle.danger)
    async def salir(self, inter: discord.Interaction, button: discord.ui.Button):
        p = self.p
        seat = p.seat_de(inter.user.id)
        if seat is None:
            return await inter.response.send_message("No estás en esta mesa.", ephemeral=True)
        if seat == 0:
            for u in p.uids():
                partidas.pop((p.gid, u), None)
            self.stop()
            return await inter.response.edit_message(content="❌ Mesa cancelada por quien la creó.", embed=None, view=None)
        p.asientos[seat] = None
        partidas.pop((p.gid, inter.user.id), None)
        await inter.response.edit_message(embed=emb_lobby(p), view=self)

    @discord.ui.button(label="Empezar", emoji="▶️", style=discord.ButtonStyle.primary)
    async def empezar(self, inter: discord.Interaction, button: discord.ui.Button):
        p = self.p
        if inter.user.id != p.asientos[0]["uid"]:
            return await inter.response.send_message("Solo quien creó la mesa puede empezar.", ephemeral=True)
        if p.started:
            return await inter.response.send_message("La partida ya empezó.", ephemeral=True)
        vacios = [i for i, a in enumerate(p.asientos) if a is None]
        if vacios and not get_cfg(p.gid)["permitir_bots"]:
            return await inter.response.send_message(f"Faltan {len(vacios)} jugador(es).", ephemeral=True)
        async with p.lock:
            for i in vacios:
                p.asientos[i] = {"uid": None, "bot": True, "nombre": f"🤖 Bot {i + 1}"}
            p.started = True
            p.repartir()
            self.stop()
            p.msg_id = inter.message.id
            await inter.response.edit_message(content="⚔️ ¡Empieza la partida!", embed=None, view=None)
            await publicar(p)


def _validar(inter, cfg) -> Optional[str]:
    if cfg["canal_id"] and inter.channel_id != cfg["canal_id"]:
        return f"🎲 El dominó se juega en <#{cfg['canal_id']}>."
    if cfg["rol_id"] and inter.user.get_role(cfg["rol_id"]) is None:
        return f"Necesitas el rol <@&{cfg['rol_id']}> para jugar."
    return None


# ----------------------------------------------------------------------------
# COMANDOS
# ----------------------------------------------------------------------------
grupo = app_commands.Group(name="domino", description="Juega dominó", guild_only=True)
cfg_grupo = app_commands.Group(name="domino-config", description="Configura el dominó (requiere Gestionar servidor)",
                               default_permissions=discord.Permissions(manage_guild=True), guild_only=True)


@grupo.command(name="crear", description="Crea una mesa de dominó y espera jugadores")
@app_commands.describe(jugadores="2 (1 contra 1) o 4 (2 contra 2)",
                       dificultad="Nivel de los bots que rellenan asientos",
                       canal="Canal donde se juega (vacío = este canal)")
@app_commands.choices(jugadores=[app_commands.Choice(name="2 jugadores (1 contra 1)", value=2),
                                 app_commands.Choice(name="4 jugadores (2 contra 2)", value=4)],
                      dificultad=[app_commands.Choice(name="Fácil", value="facil"),
                                  app_commands.Choice(name="Medio", value="medio"),
                                  app_commands.Choice(name="Difícil", value="dificil")])
async def cmd_crear(inter: discord.Interaction, jugadores: Optional[app_commands.Choice[int]] = None,
                    dificultad: Optional[app_commands.Choice[str]] = None,
                    canal: Optional[discord.TextChannel] = None):
    cfg, gid, uid = get_cfg(inter.guild_id), inter.guild_id, inter.user.id
    destino = canal.id if canal else inter.channel_id
    err = None
    if cfg["canal_id"] and destino != cfg["canal_id"]:
        err = f"🎲 En este servidor el dominó se juega en <#{cfg['canal_id']}>."
    if not err and cfg["rol_id"] and inter.user.get_role(cfg["rol_id"]) is None:
        err = f"Necesitas el rol <@&{cfg['rol_id']}> para jugar."
    if not err and (gid, uid) in partidas:
        err = "Ya estás en una partida de dominó. Usa `/domino abandonar`."
    if not err and _activas(gid) >= cfg["max_partidas"]:
        err = "Hay demasiadas mesas activas en el servidor."
    if err:
        return await inter.response.send_message(err, ephemeral=True)
    n = jugadores.value if jugadores else 2
    p = Partida(gid, destino, n, uid, inter.user.display_name, dificultad.value if dificultad else "medio")
    partidas[(gid, uid)] = p
    if destino == inter.channel_id:
        await inter.response.send_message(embed=emb_lobby(p), view=LobbyView(p))
        p.msg_id = (await inter.original_response()).id
    else:
        ch = await _canal(destino)
        if ch is None:
            partidas.pop((gid, uid), None)
            return await inter.response.send_message("No puedo escribir en ese canal.", ephemeral=True)
        msg = await ch.send(embed=emb_lobby(p), view=LobbyView(p))
        p.msg_id = msg.id
        await inter.response.send_message(f"🎲 Mesa creada en <#{destino}>.", ephemeral=True)


@grupo.command(name="abandonar", description="Abandona tu partida de dominó (gana el equipo rival)")
async def cmd_abandonar(inter: discord.Interaction):
    p = partidas.get((inter.guild_id, inter.user.id))
    if not p:
        return await inter.response.send_message("No tienes ninguna partida de dominó.", ephemeral=True)
    if not p.started:
        for u in p.uids():
            partidas.pop((p.gid, u), None)
        return await inter.response.send_message("❌ Saliste de la mesa.", ephemeral=True)
    async with p.lock:
        p.abandonar(p.seat_de(inter.user.id))
        await inter.response.send_message("🏳️ Abandonaste.", ephemeral=True)
        await publicar(p)


@grupo.command(name="ranking", description="Mejores jugadores de dominó del servidor")
async def cmd_ranking(inter: discord.Interaction):
    g = STATS.get(str(inter.guild_id), {})
    top = sorted(((u, s) for u, s in g.items() if s.get("j", 0) > 0),
                 key=lambda kv: kv[1].get("g", 0), reverse=True)[:10]
    if not top:
        return await inter.response.send_message("Aún no hay partidas registradas.", ephemeral=True)
    medallas = ["🥇", "🥈", "🥉"] + ["▫️"] * 7
    lineas = [f"{medallas[i]} <@{u}> · {s.get('g', 0)} victorias de {s.get('j', 0)} partidas"
              for i, (u, s) in enumerate(top)]
    await inter.response.send_message("**🏆 Ranking de dominó**\n\n" + "\n".join(lineas),
                                      allowed_mentions=discord.AllowedMentions.none())


@grupo.command(name="ayuda", description="Cómo se juega al dominó")
async def cmd_ayuda(inter: discord.Interaction):
    await inter.response.send_message(
        "**🎲 Dominó (reglas de muerte)**\n"
        "`/domino crear` elige 2 jugadores (1 contra 1) o 4 (2 contra 2).\n"
        "Cada jugador tiene 7 fichas. Quien tenga el doble más alto empieza.\n"
        "En tu turno pulsa **Jugar**, elige la ficha y el lado. Si no puedes jugar, se roba del montón (solo con 2 jugadores) o se pasa.\n"
        "Gana quien se queda sin fichas. Si nadie puede jugar, gana el equipo con menos puntos en fichas.\n"
        "`/domino abandonar` · `/domino ranking`",
        ephemeral=True)


@cfg_grupo.command(name="canal", description="Canal donde se juega al dominó (vacío = cualquiera)")
async def dcfg_canal(inter: discord.Interaction, canal: Optional[discord.TextChannel] = None):
    set_cfg(inter.guild_id, canal_id=canal.id if canal else None)
    await inter.response.send_message(f"✅ Canal de dominó: {canal.mention if canal else 'cualquiera'}", ephemeral=True)


@cfg_grupo.command(name="rol", description="Rol necesario para jugar (vacío = todos)")
async def dcfg_rol(inter: discord.Interaction, rol: Optional[discord.Role] = None):
    set_cfg(inter.guild_id, rol_id=rol.id if rol else None)
    await inter.response.send_message(f"✅ Rol requerido: {rol.mention if rol else 'ninguno'}", ephemeral=True)


@cfg_grupo.command(name="maximo", description="Mesas activas a la vez en el servidor")
async def dcfg_maximo(inter: discord.Interaction, mesas: app_commands.Range[int, 1, 20]):
    set_cfg(inter.guild_id, max_partidas=mesas)
    await inter.response.send_message(f"✅ Máximo de mesas: {mesas}", ephemeral=True)


@cfg_grupo.command(name="timeout", description="Minutos sin jugar antes de perder por inactividad")
async def dcfg_timeout(inter: discord.Interaction, minutos: app_commands.Range[int, 1, 1440]):
    set_cfg(inter.guild_id, timeout_min=minutos)
    await inter.response.send_message(f"✅ Timeout: {minutos} min", ephemeral=True)


@cfg_grupo.command(name="opcion", description="Activa o desactiva una opción")
@app_commands.choices(opcion=[app_commands.Choice(name=v, value=k) for k, v in OPCIONES_BOOL.items()])
async def dcfg_opcion(inter: discord.Interaction, opcion: app_commands.Choice[str], activar: bool):
    set_cfg(inter.guild_id, **{opcion.value: activar})
    await inter.response.send_message(f"✅ {opcion.name}: {'activado' if activar else 'desactivado'}", ephemeral=True)


@cfg_grupo.command(name="ver", description="Muestra la configuración del dominó")
async def dcfg_ver(inter: discord.Interaction):
    c = get_cfg(inter.guild_id)
    canal = f"<#{c['canal_id']}>" if c["canal_id"] else "cualquiera"
    rol = f"<@&{c['rol_id']}>" if c["rol_id"] else "ninguno"
    estado = "\n".join(f"{'✅' if c[k] else '❌'} {v}" for k, v in OPCIONES_BOOL.items())
    await inter.response.send_message(
        f"**⚙️ Configuración de dominó**\nCanal: {canal} · Rol: {rol}\n"
        f"Mesas máx.: {c['max_partidas']} · Timeout: {c['timeout_min']} min\n{estado}", ephemeral=True)


@cfg_grupo.command(name="reset", description="Restaura la configuración por defecto")
async def dcfg_reset(inter: discord.Interaction):
    CONFIGS.pop(str(inter.guild_id), None)
    _guardar(RUTA_CFG, CONFIGS)
    await inter.response.send_message("✅ Configuración restaurada.", ephemeral=True)


# ----------------------------------------------------------------------------
# VIGILANTE DE INACTIVIDAD
# ----------------------------------------------------------------------------
@tasks.loop(minutes=1)
async def revisar_inactividad():
    try:
        ahora = time.time()
        vistos = {id(p): p for p in partidas.values()}
        for p in vistos.values():
            if ahora - p.ultimo <= get_cfg(p.gid)["timeout_min"] * 60:
                continue
            async with p.lock:
                if not p.started:
                    for u in p.uids():
                        partidas.pop((p.gid, u), None)
                    continue
                if p.ganador is None and not p.asientos[p.turno]["bot"]:
                    p.abandonar(p.turno)
                    p.fin = f"⏰ {p.nombre(p.turno)} tardó demasiado. " + p.fin
                    await publicar(p)
    except Exception:
        traceback.print_exc()


def grupos():
    return [grupo, cfg_grupo]


def iniciar(cliente):
    """Llamar desde setup_hook del bot."""
    global _bot
    _bot = cliente
    revisar_inactividad.start()
