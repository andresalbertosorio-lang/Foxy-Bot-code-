"""
Bot de Discord: ajedrez contra un motor propio con ELO 100-1000.

Requisitos:  pip install -r requirements.txt
Token:       variable de entorno DISCORD_TOKEN
Ejecutar:    python bot_ajedrez.py
"""
import asyncio
import json
import math
import os
import random
import re
import time
import unicodedata
from typing import Optional

import chess
import chess.svg
import discord
from discord import app_commands
from discord.ext import tasks

try:
    import cairosvg  # renderiza el tablero como imagen
except Exception:  # si no está instalado, se usa tablero en texto
    cairosvg = None

# ----------------------------------------------------------------------------
# CONFIGURACIÓN
# ----------------------------------------------------------------------------
ARCHIVO_CONFIG = os.path.join(os.path.dirname(os.path.abspath(__file__)), "config_ajedrez.json")
ELOS = [100, 200, 400, 600, 800, 1000]

CONFIG_DEFECTO = {
    "canal_id": None,              # canal donde se juega (None = cualquiera)
    "elos_permitidos": ELOS[:],    # ELOs que se pueden elegir
    "permitir_deshacer": True,     # /ajedrez deshacer
    "mover_por_mensaje": True,     # escribir "e4" directamente en el canal
    "borrar_mensajes": False,      # borrar el mensaje con la jugada (limpia el canal)
    "autocompletar": False,        # sugiere jugadas LEGALES al escribir /ajedrez mover
    "tema": "verde",
    "tamano": 480,                 # píxeles del tablero
    "coordenadas": True,
    "resaltar_ultima": True,       # resalta la última jugada y el jaque
    "voltear": True,               # gira el tablero según tu color
    "timeout_min": 30,             # minutos de inactividad antes de abandonar
    "rol_id": None,                # rol necesario para jugar (None = todos)
    "max_partidas": 5,             # partidas simultáneas en el servidor
}

TEMAS = {
    "verde":  ("#eeeed2", "#769656", "#f7f769", "#bbcb2b"),
    "marron": ("#f0d9b5", "#b58863", "#cdd26a", "#aaa23a"),
    "azul":   ("#dee3e6", "#8ca2ad", "#a9d4f0", "#6fa8d0"),
    "gris":   ("#e8e8e8", "#9a9a9a", "#f3e9a0", "#c9be6b"),
}

# Nivel del motor: prob. de jugada al azar, profundidad de búsqueda, ruido en la evaluación
NIVELES = {
    100:  {"azar": 0.85, "prof": 1, "ruido": 300},
    200:  {"azar": 0.60, "prof": 1, "ruido": 200},
    400:  {"azar": 0.35, "prof": 2, "ruido": 150},
    600:  {"azar": 0.20, "prof": 2, "ruido": 100},
    800:  {"azar": 0.10, "prof": 2, "ruido": 60},
    1000: {"azar": 0.03, "prof": 3, "ruido": 40},
}

CONFIGS: dict = {}
if os.path.exists(ARCHIVO_CONFIG):
    try:
        with open(ARCHIVO_CONFIG, "r", encoding="utf-8") as f:
            CONFIGS = json.load(f)
    except Exception:
        CONFIGS = {}


def get_cfg(guild_id) -> dict:
    return {**CONFIG_DEFECTO, **CONFIGS.get(str(guild_id), {})}


def set_cfg(guild_id, **cambios):
    cfg = get_cfg(guild_id)
    cfg.update(cambios)
    CONFIGS[str(guild_id)] = cfg
    with open(ARCHIVO_CONFIG, "w", encoding="utf-8") as f:
        json.dump(CONFIGS, f, indent=2, ensure_ascii=False)


# ----------------------------------------------------------------------------
# MOTOR DE AJEDREZ (propio, sin Stockfish)
# ----------------------------------------------------------------------------
VALORES = {chess.PAWN: 100, chess.KNIGHT: 320, chess.BISHOP: 330, chess.ROOK: 500, chess.QUEEN: 900}
INF = 10 ** 9

NOMBRES = {chess.PAWN: "peón", chess.KNIGHT: "caballo", chess.BISHOP: "alfil",
           chess.ROOK: "torre", chess.QUEEN: "dama", chess.KING: "rey"}


def describir_jugada(b: chess.Board, m: chess.Move) -> str:
    """Describe una jugada en español sencillo (ANTES de hacerla)."""
    if b.is_castling(m):
        return "enroque corto" if chess.square_file(m.to_square) > chess.square_file(m.from_square) else "enroque largo"
    texto = f"{NOMBRES[b.piece_at(m.from_square).piece_type]} {chess.square_name(m.from_square)} → {chess.square_name(m.to_square)}"
    if b.is_en_passant(m):
        texto += " (captura al paso)"
    elif b.is_capture(m):
        texto += f" (captura {NOMBRES[b.piece_at(m.to_square).piece_type]})"
    if m.promotion:
        texto += f" y corona a {NOMBRES[m.promotion]}"
    return texto


def evaluar_blancas(board: chess.Board) -> int:
    total = 0
    for pieza, valor in VALORES.items():
        total += valor * (len(board.pieces(pieza, chess.WHITE)) - len(board.pieces(pieza, chess.BLACK)))
    return total


def evaluar_turno(board: chess.Board) -> int:
    ev = evaluar_blancas(board)
    return ev if board.turn == chess.WHITE else -ev


def ordenar(board: chess.Board, jugadas):
    return sorted(jugadas, key=lambda m: (not board.is_capture(m), not m.promotion))


def negamax(board: chess.Board, prof: int, alfa: int, beta: int) -> int:
    if board.is_checkmate():
        return -100000 - prof
    if board.is_stalemate() or board.is_insufficient_material():
        return 0
    if prof <= 0:
        return evaluar_turno(board)
    mejor = -INF
    for m in ordenar(board, board.legal_moves):
        board.push(m)
        s = -negamax(board, prof - 1, -beta, -alfa)
        board.pop()
        if s > mejor:
            mejor = s
        alfa = max(alfa, s)
        if alfa >= beta:
            break
    return mejor


def elegir_jugada(board: chess.Board, elo: int) -> chess.Move:
    nivel = NIVELES[elo]
    legales = list(board.legal_moves)
    if random.random() < nivel["azar"]:
        return random.choice(legales)
    mejor, mejor_s = legales[0], -INF
    for m in ordenar(board, legales):
        board.push(m)
        s = -negamax(board, nivel["prof"] - 1, -INF, INF)
        board.pop()
        s += random.gauss(0, nivel["ruido"])
        if s > mejor_s:
            mejor, mejor_s = m, s
    return mejor


# ----------------------------------------------------------------------------
# PARTIDAS
# ----------------------------------------------------------------------------
class Partida:
    def __init__(self, jugador_id, nombre, elo, color, canal_id, guild_id=None):
        self.board = chess.Board()
        self.guild_id = guild_id
        self.jugador_id = jugador_id
        self.nombre = nombre
        self.elo = elo
        self.color = color
        self.canal_id = canal_id
        self.san: list[str] = []
        self.desc: list[str] = []
        self.ultimo = time.time()
        self.lock = asyncio.Lock()

    def mover(self, m: chess.Move):
        texto = describir_jugada(self.board, m)
        self.san.append(self.board.san(m))
        self.board.push(m)
        if self.board.is_checkmate():
            texto += " — **¡jaque mate!**"
        elif self.board.is_check():
            texto += " — ¡jaque!"
        self.desc.append(texto)


partidas: dict[tuple, Partida] = {}  # (guild_id, user_id) -> Partida

MOTIVOS = {
    chess.Termination.STALEMATE: "rey ahogado",
    chess.Termination.INSUFFICIENT_MATERIAL: "material insuficiente",
    chess.Termination.SEVENTYFIVE_MOVES: "la regla de 75 jugadas",
    chess.Termination.FIFTY_MOVES: "la regla de 50 jugadas",
    chess.Termination.FIVEFOLD_REPETITION: "repetición de posición",
    chess.Termination.THREEFOLD_REPETITION: "triple repetición",
}


def texto_final(p: Partida) -> Optional[str]:
    o = p.board.outcome(claim_draw=True)
    if o is None:
        return None
    if o.winner is None:
        return f"🤝 Tablas por {MOTIVOS.get(o.termination, 'acuerdo')}."
    if o.winner == p.color:
        return "🏆 ¡Jaque mate, ganaste!"
    return "💀 Jaque mate, el bot gana."


PALABRAS_PIEZA = {"peon": chess.PAWN, "caballo": chess.KNIGHT, "alfil": chess.BISHOP,
                  "torre": chess.ROOK, "dama": chess.QUEEN, "reina": chess.QUEEN, "rey": chess.KING}
RE_CASILLA = re.compile(r"^[a-h][1-8]$")


def _quitar_acentos(t: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFD", t) if unicodedata.category(c) != "Mn")


def _san_uci(board: chess.Board, texto: str) -> Optional[chess.Move]:
    t = texto.strip().replace("0-0-0", "O-O-O").replace("0-0", "O-O")
    if not t or len(t) > 10 or " " in t:
        return None
    for intento in (t, t[0].upper() + t[1:]):
        try:
            return board.parse_san(intento)
        except ValueError:
            pass
    try:
        m = chess.Move.from_uci(t.lower())
        if m in board.legal_moves:
            return m
    except ValueError:
        pass
    return None


def interpretar(board: chess.Board, texto: str):
    """Entiende jugadas escritas de forma natural. Devuelve (jugada, error).
    (None, None) = el texto no parece una jugada."""
    m = _san_uci(board, texto)
    if m:
        return m, None
    t = _quitar_acentos(texto.lower().strip())
    if not t or len(t) > 40:
        return None, None
    if t.startswith("enroque"):
        try:
            return board.parse_san("O-O-O" if "largo" in t else "O-O"), None
        except ValueError:
            return None, "❌ No puedes hacer ese enroque ahora."
    t = re.sub(r"\b(a|al|en|de|del|la|el|con|hacia|x|mueve|mover|muevo)\b|[-=,.]", " ", t)
    tokens = t.split()
    cas = [x for x in tokens if RE_CASILLA.match(x)]
    pzs = [x for x in tokens if x in PALABRAS_PIEZA]
    if not cas or len(cas) > 2 or len(cas) + len(pzs) != len(tokens):
        return None, None

    if len(cas) == 2:  # origen y destino: "e2 e4", "e7 a e8 dama"
        if len(pzs) > 1:
            return None, None
        desde, hasta = chess.parse_square(cas[0]), chess.parse_square(cas[1])
        promo = PALABRAS_PIEZA[pzs[0]] if pzs else chess.QUEEN
        if promo in (chess.PAWN, chess.KING):
            promo = chess.QUEEN
        for mv in board.legal_moves:
            if mv.from_square == desde and mv.to_square == hasta and mv.promotion in (None, promo):
                return mv, None
        return None, f"❌ {cas[0]} → {cas[1]} no es una jugada legal ahora mismo."

    if len(pzs) > 1:  # una casilla = destino: "caballo f3", "peón e4"
        return None, None
    tipo = PALABRAS_PIEZA[pzs[0]] if pzs else chess.PAWN
    destino = chess.parse_square(cas[0])
    cand = [mv for mv in board.legal_moves
            if mv.to_square == destino and board.piece_type_at(mv.from_square) == tipo
            and mv.promotion in (None, chess.QUEEN)]
    if len(cand) == 1:
        return cand[0], None
    if not cand:
        return None, f"❌ Ningún {NOMBRES[tipo]} puede ir a {cas[0]} ahora mismo."
    origenes = " o ".join(chess.square_name(c.from_square) for c in cand)
    ejemplo = f"{chess.square_name(cand[0].from_square)} {cas[0]}"
    return None, f"🤔 Hay varias piezas que pueden ir a {cas[0]} (desde {origenes}). Escribe origen y destino, ej: `{ejemplo}`"


def parsear(board: chess.Board, texto: str) -> Optional[chess.Move]:
    return interpretar(board, texto)[0]


async def intentar_jugada(clave, texto):
    """Hace la jugada del jugador y la respuesta del bot. Devuelve (estado, partida, fin)."""
    p = partidas.get(clave)
    if p is None:
        return "nopartida", None, None
    async with p.lock:
        if p.board.turn != p.color:
            return "noturno", p, None
        m = parsear(p.board, texto)
        if m is None:
            return "ilegal", p, None
        p.mover(m)
        fin = texto_final(p)
        if not fin:
            bot_m = await asyncio.to_thread(elegir_jugada, p.board.copy(), p.elo)
            p.mover(bot_m)
            fin = texto_final(p)
        p.ultimo = time.time()
        if fin:
            partidas.pop(clave, None)
        return ("fin" if fin else "sigue"), p, fin


# ----------------------------------------------------------------------------
# RENDER DEL TABLERO
# ----------------------------------------------------------------------------
def render_png(board, orientacion, ultima, cfg) -> Optional[bytes]:
    if cairosvg is None:
        return None
    lc, dc, ll, dl = TEMAS.get(cfg["tema"], TEMAS["verde"])
    colores = {
        "square light": lc, "square dark": dc,
        "square light lastmove": ll, "square dark lastmove": dl,
        "margin": "#2b2b2b", "coord": "#d0d0d0",
    }
    resaltar = cfg["resaltar_ultima"]
    svg = chess.svg.board(
        board,
        orientation=orientacion,
        lastmove=ultima if resaltar else None,
        check=board.king(board.turn) if (resaltar and board.is_check()) else None,
        coordinates=cfg["coordenadas"],
        size=cfg["tamano"],
        colors=colores,
    )
    return cairosvg.svg2png(bytestring=svg.encode("utf-8"))


def describir_ultimas(p: Partida, n: int = 2) -> str:
    lineas = []
    for i in range(max(0, len(p.desc) - n), len(p.desc)):
        quien = "Tú" if ((i % 2 == 0) == (p.color == chess.WHITE)) else "🤖 Bot"
        lineas.append(f"{quien}: {p.desc[i]}")
    return "\n".join(lineas)


async def construir(p: Partida, cfg: dict, fin: Optional[str] = None) -> dict:
    if fin:
        titulo, desc, color = "🏁 Partida terminada", fin, discord.Color.gold()
    else:
        titulo, desc, color = f"♟️ Tu turno · Bot ELO {p.elo}", "", discord.Color.green()
    ult = describir_ultimas(p)
    desc += ("\n" + ult) if ult else "\nEmpieza la partida, ¡tienes blancas!"

    orient = p.color if cfg["voltear"] else chess.WHITE
    ultima = p.board.move_stack[-1] if p.board.move_stack else None
    png = await asyncio.to_thread(render_png, p.board, orient, ultima, cfg)

    if png is None:  # tablero en texto si no hay cairosvg
        desc += "\n```\n" + p.board.unicode(borders=False, empty_square="·") + "\n```"

    emb = discord.Embed(title=titulo, description=desc, color=color)
    lado = "blancas" if p.color == chess.WHITE else "negras"
    pie = f"{p.nombre} juega con {lado}"
    if not fin:
        pie += " · Pulsa «Mover una pieza» o escribe: e2 e4 / caballo f3"
    emb.set_footer(text=pie)
    kwargs = {"embed": emb}
    if png:
        import io
        emb.set_image(url="attachment://tablero.png")
        kwargs["file"] = discord.File(io.BytesIO(png), filename="tablero.png")
    if not fin:
        kwargs["view"] = BotonMover(p.guild_id, p.jugador_id)
    return kwargs


# ------------------------- mover con menús (sin notación) --------------------
async def abrir_panel(inter: discord.Interaction, clave):
    p = partidas.get(clave)
    if not p:
        return await inter.response.send_message("Esa partida ya terminó.", ephemeral=True)
    if inter.user.id != p.jugador_id:
        return await inter.response.send_message(f"Esta partida es de <@{p.jugador_id}>. Empieza la tuya con `/ajedrez jugar`.", ephemeral=True)
    if p.board.turn != p.color:
        return await inter.response.send_message("Todavía no es tu turno.", ephemeral=True)
    await inter.response.send_message("**Paso 1:** ¿Qué pieza quieres mover?", view=PiezaView(clave, p), ephemeral=True)


class BotonMover(discord.ui.View):
    def __init__(self, guild_id, user_id):
        super().__init__(timeout=3600)
        self.clave = (guild_id, user_id)

    @discord.ui.button(label="Mover una pieza", emoji="♟️", style=discord.ButtonStyle.primary)
    async def mover(self, inter: discord.Interaction, button: discord.ui.Button):
        await abrir_panel(inter, self.clave)


class SelectPieza(discord.ui.Select):
    def __init__(self, clave, opciones):
        super().__init__(placeholder="Elige la pieza", options=opciones)
        self.clave = clave

    async def callback(self, inter: discord.Interaction):
        p = partidas.get(self.clave)
        if not p or p.board.turn != p.color:
            return await inter.response.edit_message(content="Esa partida ya no está disponible.", view=None)
        origen = chess.parse_square(self.values[0])
        nombre = NOMBRES[p.board.piece_at(origen).piece_type]
        await inter.response.edit_message(
            content=f"**Paso 2:** ¿A dónde va tu {nombre} de **{self.values[0]}**?",
            view=DestinoView(self.clave, p, origen))


class PiezaView(discord.ui.View):
    def __init__(self, clave, p: Partida):
        super().__init__(timeout=300)
        conteo: dict[int, int] = {}
        for m in p.board.legal_moves:
            conteo[m.from_square] = conteo.get(m.from_square, 0) + 1
        opciones = []
        for sq in sorted(conteo, key=lambda x: (p.board.piece_at(x).piece_type, x)):
            pieza = p.board.piece_at(sq)
            opciones.append(discord.SelectOption(
                label=f"{pieza.unicode_symbol()} {NOMBRES[pieza.piece_type].capitalize()} en {chess.square_name(sq)}",
                description=f"{conteo[sq]} movimiento(s) posible(s)",
                value=chess.square_name(sq)))
        self.add_item(SelectPieza(clave, opciones[:25]))


class SelectDestino(discord.ui.Select):
    def __init__(self, clave, opciones, n, total):
        super().__init__(placeholder="Elige la casilla" + (f" ({n}/{total})" if total > 1 else ""), options=opciones)
        self.clave = clave

    async def callback(self, inter: discord.Interaction):
        await inter.response.defer()
        estado, p, fin = await intentar_jugada(self.clave, self.values[0])
        if estado not in ("sigue", "fin"):
            return await inter.edit_original_response(content="❌ No se pudo hacer esa jugada.", view=None)
        await inter.edit_original_response(content="✅ Jugada hecha.", view=None)
        await inter.channel.send(**await construir(p, get_cfg(inter.guild_id), fin))


class DestinoView(discord.ui.View):
    def __init__(self, clave, p: Partida, origen: int):
        super().__init__(timeout=300)
        self.clave = clave
        opciones = []
        for m in sorted((m for m in p.board.legal_moves if m.from_square == origen),
                        key=lambda m: (m.to_square, m.promotion or 0)):
            label = chess.square_name(m.to_square)
            if m.promotion:
                label += f" → corona a {NOMBRES[m.promotion]}"
            desc = None
            if p.board.is_castling(m):
                desc = "Enroque"
            elif p.board.is_en_passant(m):
                desc = "Captura al paso"
            elif p.board.is_capture(m):
                desc = f"Captura {NOMBRES[p.board.piece_at(m.to_square).piece_type]}"
            opciones.append(discord.SelectOption(label=label, description=desc, value=m.uci()))
        trozos = [opciones[i:i + 25] for i in range(0, len(opciones), 25)]
        for i, trozo in enumerate(trozos, 1):
            self.add_item(SelectDestino(clave, trozo, i, len(trozos)))

    @discord.ui.button(label="Elegir otra pieza", emoji="↩️", style=discord.ButtonStyle.secondary)
    async def volver(self, inter: discord.Interaction, button: discord.ui.Button):
        p = partidas.get(self.clave)
        if not p or p.board.turn != p.color:
            return await inter.response.edit_message(content="Esa partida ya no está disponible.", view=None)
        await inter.response.edit_message(content="**Paso 1:** ¿Qué pieza quieres mover?", view=PiezaView(self.clave, p))


# ----------------------------------------------------------------------------
# BOT
# ----------------------------------------------------------------------------
class Bot(discord.Client):
    def __init__(self):
        intents = discord.Intents.default()
        intents.message_content = True  # actívalo también en el Developer Portal
        super().__init__(intents=intents)
        self.tree = app_commands.CommandTree(self)

    async def setup_hook(self):
        self.tree.add_command(ajedrez)
        self.tree.add_command(config_grp)
        await self.tree.sync()
        revisar_timeouts.start()


bot = Bot()

ajedrez = app_commands.Group(name="ajedrez", description="Juega ajedrez contra el bot", guild_only=True)
config_grp = app_commands.Group(
    name="ajedrez-config",
    description="Configura el ajedrez (requiere Gestionar servidor)",
    default_permissions=discord.Permissions(manage_guild=True),
    guild_only=True,
)


def validar(inter: discord.Interaction, cfg: dict) -> Optional[str]:
    if cfg["canal_id"] and inter.channel_id != cfg["canal_id"]:
        return f"♟️ El ajedrez se juega en <#{cfg['canal_id']}>."
    if cfg["rol_id"] and inter.user.get_role(cfg["rol_id"]) is None:
        return f"Necesitas el rol <@&{cfg['rol_id']}> para jugar."
    return None


# ---------------------------- comandos de juego -----------------------------
@ajedrez.command(name="jugar", description="Empieza una partida contra el bot")
@app_commands.describe(elo="Nivel del bot", color="Con qué color quieres jugar")
@app_commands.choices(
    elo=[app_commands.Choice(name=f"ELO {e}", value=e) for e in ELOS],
    color=[
        app_commands.Choice(name="Blancas", value="blancas"),
        app_commands.Choice(name="Negras", value="negras"),
        app_commands.Choice(name="Aleatorio", value="aleatorio"),
    ],
)
async def cmd_jugar(inter: discord.Interaction, elo: app_commands.Choice[int],
                    color: Optional[app_commands.Choice[str]] = None):
    cfg = get_cfg(inter.guild_id)
    err = validar(inter, cfg)
    if err:
        return await inter.response.send_message(err, ephemeral=True)
    if elo.value not in cfg["elos_permitidos"]:
        permitidos = ", ".join(str(e) for e in cfg["elos_permitidos"])
        return await inter.response.send_message(f"ELO no permitido aquí. Permitidos: {permitidos}", ephemeral=True)
    clave = (inter.guild_id, inter.user.id)
    if clave in partidas:
        return await inter.response.send_message("Ya tienes una partida. Usa `/ajedrez ver` o `/ajedrez rendirse`.", ephemeral=True)
    if sum(1 for k in partidas if k[0] == inter.guild_id) >= cfg["max_partidas"]:
        return await inter.response.send_message("Hay demasiadas partidas activas en el servidor. Prueba más tarde.", ephemeral=True)

    c = color.value if color else "aleatorio"
    col = chess.WHITE if c == "blancas" else chess.BLACK if c == "negras" else random.choice([chess.WHITE, chess.BLACK])
    p = Partida(inter.user.id, inter.user.display_name, elo.value, col, inter.channel_id, inter.guild_id)
    await inter.response.defer()
    if col == chess.BLACK:
        p.mover(await asyncio.to_thread(elegir_jugada, p.board.copy(), p.elo))
    partidas[clave] = p
    await inter.followup.send(
        content="Pulsa el botón **♟️ Mover una pieza**"
                + (" o escribe en el chat (ej: `e2 e4`, `caballo f3`, `enroque corto`)." if cfg["mover_por_mensaje"] else "."),
        **await construir(p, cfg),
    )


@ajedrez.command(name="mover", description="Mueve una pieza con menús, o escribiendo (e2 e4, caballo f3...)")
@app_commands.describe(jugada="Opcional. Ej: e2 e4 · caballo f3 · enroque corto. Vacío = eliges con menús")
async def cmd_mover(inter: discord.Interaction, jugada: Optional[str] = None):
    cfg = get_cfg(inter.guild_id)
    err = validar(inter, cfg)
    if err:
        return await inter.response.send_message(err, ephemeral=True)
    clave = (inter.guild_id, inter.user.id)
    p = partidas.get(clave)
    if not p:
        return await inter.response.send_message("No tienes ninguna partida. Empieza con `/ajedrez jugar`.", ephemeral=True)
    if p.board.turn != p.color:
        return await inter.response.send_message("Todavía no es tu turno.", ephemeral=True)
    if not jugada:
        return await abrir_panel(inter, clave)
    m, error = interpretar(p.board, jugada)
    if m is None:
        return await inter.response.send_message(
            error or f"❌ No entendí `{jugada}`. Prueba `e2 e4`, `caballo f3` o `enroque corto`, o usa `/ajedrez mover` sin nada para elegir con menús.",
            ephemeral=True)
    await inter.response.defer()
    estado, p, fin = await intentar_jugada(clave, m.uci())
    if estado not in ("sigue", "fin"):
        return await inter.followup.send("No se pudo hacer esa jugada.", ephemeral=True)
    await inter.followup.send(**await construir(p, cfg, fin))


@cmd_mover.autocomplete("jugada")
async def ac_jugada(inter: discord.Interaction, actual: str):
    cfg = get_cfg(inter.guild_id)
    p = partidas.get((inter.guild_id, inter.user.id))
    if not cfg["autocompletar"] or not p or p.board.turn != p.color:
        return []
    opciones = []
    for m in p.board.legal_moves:
        nombre = describir_jugada(p.board, m)
        if actual.lower() in nombre.lower():
            opciones.append(app_commands.Choice(name=nombre[:100], value=m.uci()))
    return opciones[:25]


@ajedrez.command(name="ver", description="Muestra de nuevo el tablero de tu partida")
async def cmd_ver(inter: discord.Interaction):
    p = partidas.get((inter.guild_id, inter.user.id))
    if not p:
        return await inter.response.send_message("No tienes ninguna partida.", ephemeral=True)
    await inter.response.defer()
    await inter.followup.send(**await construir(p, get_cfg(inter.guild_id)))


@ajedrez.command(name="rendirse", description="Abandona tu partida")
async def cmd_rendirse(inter: discord.Interaction):
    p = partidas.pop((inter.guild_id, inter.user.id), None)
    if not p:
        return await inter.response.send_message("No tienes ninguna partida.", ephemeral=True)
    await inter.response.defer()
    await inter.followup.send(**await construir(p, get_cfg(inter.guild_id), "🏳️ Te rendiste. Gana el bot."))


@ajedrez.command(name="tablas", description="Ofrece tablas al bot")
async def cmd_tablas(inter: discord.Interaction):
    clave = (inter.guild_id, inter.user.id)
    p = partidas.get(clave)
    if not p:
        return await inter.response.send_message("No tienes ninguna partida.", ephemeral=True)
    ev = evaluar_blancas(p.board)
    ventaja_bot = ev if p.color == chess.BLACK else -ev
    if len(p.board.move_stack) < 20 or ventaja_bot > 100:
        return await inter.response.send_message("🤖 El bot rechaza las tablas. ¡A seguir jugando!")
    partidas.pop(clave, None)
    await inter.response.defer()
    await inter.followup.send(**await construir(p, get_cfg(inter.guild_id), "🤝 El bot acepta las tablas."))


@ajedrez.command(name="deshacer", description="Deshace tu última jugada (y la respuesta del bot)")
async def cmd_deshacer(inter: discord.Interaction):
    cfg = get_cfg(inter.guild_id)
    if not cfg["permitir_deshacer"]:
        return await inter.response.send_message("Deshacer jugadas está desactivado en este servidor.", ephemeral=True)
    p = partidas.get((inter.guild_id, inter.user.id))
    if not p:
        return await inter.response.send_message("No tienes ninguna partida.", ephemeral=True)
    async with p.lock:
        if len(p.board.move_stack) < 2 or p.board.turn != p.color:
            return await inter.response.send_message("No hay nada que deshacer.", ephemeral=True)
        p.board.pop()
        p.board.pop()
        del p.san[-2:]
        del p.desc[-2:]
        p.ultimo = time.time()
    await inter.response.defer()
    await inter.followup.send(content="↩️ Jugada deshecha.", **await construir(p, cfg))


@ajedrez.command(name="ayuda", description="Cómo se juega")
async def cmd_ayuda(inter: discord.Interaction):
    await inter.response.send_message(
        "**♟️ Ajedrez**\n"
        "`/ajedrez jugar` elige ELO (100–1000) y color\n"
        "**Mover (3 formas, sin notación rara):**\n"
        "1️⃣ Botón **Mover una pieza** → eliges la pieza y luego la casilla\n"
        "2️⃣ Escribe origen y destino: `e2 e4`\n"
        "3️⃣ Escribe pieza y destino: `caballo f3`, `peón e4`, `enroque corto`\n"
        "Para coronar: `e7 e8 dama` (si no dices pieza, corona a dama).\n"
        "`/ajedrez ver` · `/ajedrez deshacer` · `/ajedrez tablas` · `/ajedrez rendirse`",
        ephemeral=True)


# --------------------------- comandos de configuración ----------------------
async def ok(inter, texto):
    await inter.response.send_message(f"✅ {texto}", ephemeral=True)


@config_grp.command(name="canal", description="Canal donde se juega (vacío = cualquiera)")
async def cfg_canal(inter: discord.Interaction, canal: Optional[discord.TextChannel] = None):
    set_cfg(inter.guild_id, canal_id=canal.id if canal else None)
    await ok(inter, f"Canal de ajedrez: {canal.mention if canal else 'cualquiera'}")


@config_grp.command(name="elos", description="ELOs permitidos, separados por coma (ej: 100,400,800)")
async def cfg_elos(inter: discord.Interaction, lista: str):
    elos = sorted({int(x) for x in lista.replace(" ", "").split(",") if x.isdigit() and int(x) in ELOS})
    if not elos:
        return await inter.response.send_message(f"Usa valores de: {', '.join(map(str, ELOS))}", ephemeral=True)
    set_cfg(inter.guild_id, elos_permitidos=elos)
    await ok(inter, f"ELOs permitidos: {', '.join(map(str, elos))}")


def _bool_cmd(nombre, clave, descripcion):
    @config_grp.command(name=nombre, description=descripcion)
    async def _cmd(inter: discord.Interaction, activar: bool):
        set_cfg(inter.guild_id, **{clave: activar})
        await ok(inter, f"{descripcion}: {'activado' if activar else 'desactivado'}")
    return _cmd


_bool_cmd("deshacer", "permitir_deshacer", "Permitir deshacer jugadas")
_bool_cmd("mensajes", "mover_por_mensaje", "Mover escribiendo en el chat")
_bool_cmd("borrar", "borrar_mensajes", "Borrar los mensajes con jugadas")
_bool_cmd("autocompletar", "autocompletar", "Sugerir jugadas legales al escribir")
_bool_cmd("coordenadas", "coordenadas", "Mostrar coordenadas en el tablero")
_bool_cmd("ultima", "resaltar_ultima", "Resaltar última jugada y jaque")
_bool_cmd("voltear", "voltear", "Girar el tablero según tu color")


@config_grp.command(name="tema", description="Colores del tablero")
@app_commands.choices(tema=[app_commands.Choice(name=t, value=t) for t in TEMAS])
async def cfg_tema(inter: discord.Interaction, tema: app_commands.Choice[str]):
    set_cfg(inter.guild_id, tema=tema.value)
    await ok(inter, f"Tema: {tema.value}")


@config_grp.command(name="tamano", description="Tamaño del tablero en píxeles (300-900)")
async def cfg_tamano(inter: discord.Interaction, pixeles: app_commands.Range[int, 300, 900]):
    set_cfg(inter.guild_id, tamano=pixeles)
    await ok(inter, f"Tamaño: {pixeles}px")


@config_grp.command(name="timeout", description="Minutos de inactividad para abandonar la partida")
async def cfg_timeout(inter: discord.Interaction, minutos: app_commands.Range[int, 1, 1440]):
    set_cfg(inter.guild_id, timeout_min=minutos)
    await ok(inter, f"Timeout: {minutos} min")


@config_grp.command(name="rol", description="Rol necesario para jugar (vacío = todos)")
async def cfg_rol(inter: discord.Interaction, rol: Optional[discord.Role] = None):
    set_cfg(inter.guild_id, rol_id=rol.id if rol else None)
    await ok(inter, f"Rol requerido: {rol.mention if rol else 'ninguno'}")


@config_grp.command(name="maximo", description="Partidas simultáneas en el servidor")
async def cfg_maximo(inter: discord.Interaction, partidas_max: app_commands.Range[int, 1, 50]):
    set_cfg(inter.guild_id, max_partidas=partidas_max)
    await ok(inter, f"Máximo de partidas: {partidas_max}")


@config_grp.command(name="ver", description="Muestra la configuración actual")
async def cfg_ver(inter: discord.Interaction):
    c = get_cfg(inter.guild_id)
    si = lambda b: "sí" if b else "no"
    texto = (
        f"**⚙️ Configuración de ajedrez**\n"
        f"Canal: {f'<#{c['canal_id']}>' if c['canal_id'] else 'cualquiera'}\n"
        f"ELOs: {', '.join(map(str, c['elos_permitidos']))}\n"
        f"Deshacer: {si(c['permitir_deshacer'])} · Mover por mensaje: {si(c['mover_por_mensaje'])}\n"
        f"Borrar mensajes: {si(c['borrar_mensajes'])} · Autocompletar: {si(c['autocompletar'])}\n"
        f"Tema: {c['tema']} · Tamaño: {c['tamano']}px · Coordenadas: {si(c['coordenadas'])}\n"
        f"Resaltar última: {si(c['resaltar_ultima'])} · Voltear: {si(c['voltear'])}\n"
        f"Timeout: {c['timeout_min']} min · Máx. partidas: {c['max_partidas']}\n"
        f"Rol requerido: {f'<@&{c['rol_id']}>' if c['rol_id'] else 'ninguno'}"
    )
    await inter.response.send_message(texto, ephemeral=True)


@config_grp.command(name="reset", description="Restaura la configuración por defecto")
async def cfg_reset(inter: discord.Interaction):
    CONFIGS.pop(str(inter.guild_id), None)
    set_cfg(inter.guild_id)
    await ok(inter, "Configuración restaurada.")


# ------------------------------ eventos ------------------------------------
@bot.event
async def on_message(msg: discord.Message):
    """Permite jugar escribiendo la jugada directamente en el canal."""
    if msg.author.bot or not msg.guild:
        return
    cfg = get_cfg(msg.guild.id)
    if not cfg["mover_por_mensaje"]:
        return
    clave = (msg.guild.id, msg.author.id)
    p = partidas.get(clave)
    if not p or msg.channel.id != p.canal_id or p.board.turn != p.color:
        return
    m, error = interpretar(p.board, msg.content)
    if m is None:
        if error:
            await msg.reply(error, delete_after=12, mention_author=False)
        return  # si no parece una jugada es charla normal y se ignora
    async with msg.channel.typing():
        estado, p, fin = await intentar_jugada(clave, m.uci())
    if estado not in ("sigue", "fin"):
        return
    if cfg["borrar_mensajes"]:
        try:
            await msg.delete()
        except discord.HTTPException:
            pass
    await msg.channel.send(**await construir(p, cfg, fin))


@tasks.loop(minutes=1)
async def revisar_timeouts():
    ahora = time.time()
    for clave, p in list(partidas.items()):
        if ahora - p.ultimo > get_cfg(clave[0])["timeout_min"] * 60:
            partidas.pop(clave, None)
            canal = bot.get_channel(p.canal_id)
            if canal:
                try:
                    await canal.send(f"⏰ <@{clave[1]}> tu partida contra el bot (ELO {p.elo}) terminó por inactividad.")
                except discord.HTTPException:
                    pass


@bot.event
async def on_ready():
    print(f"Conectado como {bot.user} · imagen del tablero: {'sí' if cairosvg else 'no (modo texto)'}")


if __name__ == "__main__":
    token = os.environ.get("DISCORD_TOKEN")
    if not token:
        raise SystemExit("Falta la variable de entorno DISCORD_TOKEN")
    bot.run(token)
