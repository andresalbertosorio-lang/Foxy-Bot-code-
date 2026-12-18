"""
Foxy Bot — bot de Discord con juegos (ajedrez, dominó y ahorcado)
 - Contra el bot (ELO 100-1000) y multijugador (PvP) con pings
 - 15 modos de juego y retos
 - Entrenador (lecciones, puzzles, consejos) y minijuegos de solitario
Necesita motor.py, domino.py y ahorcado.py en la misma carpeta.  Token en la variable DISCORD_TOKEN.
"""

# ═══ Módulos incluidos en este archivo ═══
import sys as _sys
import types as _types

_MODULOS = {
    'motor': r'''"""
motor.py — lógica de ajedrez sin Discord:
motor con ELO 100-1000, modos de juego, entrenador, puzzles y solitarios.
"""
import random
import re
import time
import unicodedata
from typing import Optional

import chess
import chess.svg
import chess.variant

try:
    import cairosvg
except Exception:
    cairosvg = None

# ----------------------------------------------------------------------------
# DATOS BÁSICOS
# ----------------------------------------------------------------------------
ELOS = [600, 800, 1000]

NIVELES = {  # azar = prob. de jugada al azar, prof = profundidad, ruido = error en la evaluación
    100:  {"azar": 0.85, "prof": 1, "ruido": 300},
    200:  {"azar": 0.60, "prof": 1, "ruido": 200},
    400:  {"azar": 0.35, "prof": 2, "ruido": 150},
    600:  {"azar": 0.20, "prof": 2, "ruido": 100},
    800:  {"azar": 0.10, "prof": 2, "ruido": 60},
    1000: {"azar": 0.03, "prof": 3, "ruido": 40},
}

VALORES = {chess.PAWN: 100, chess.KNIGHT: 320, chess.BISHOP: 330, chess.ROOK: 500, chess.QUEEN: 900}
VAL_ATK = {**VALORES, chess.KING: 10000}
NOMBRES = {chess.PAWN: "peón", chess.KNIGHT: "caballo", chess.BISHOP: "alfil",
           chess.ROOK: "torre", chess.QUEEN: "dama", chess.KING: "rey"}
INF = 10 ** 9


def describir_jugada(b: chess.Board, m: chess.Move) -> str:
    """Describe una jugada en español sencillo (llamar ANTES de hacerla)."""
    if b.is_castling(m):
        corto = chess.square_file(m.to_square) > chess.square_file(m.from_square)
        return "enroque corto" if corto else "enroque largo"
    pieza = b.piece_at(m.from_square)
    texto = f"{NOMBRES[pieza.piece_type]} {chess.square_name(m.from_square)} → {chess.square_name(m.to_square)}"
    if b.is_en_passant(m):
        texto += " (captura al paso)"
    elif b.is_capture(m):
        victima = b.piece_at(m.to_square)
        texto += f" (captura {NOMBRES[victima.piece_type]})" if victima else " (captura)"
    if m.promotion:
        texto += f" y corona a {NOMBRES[m.promotion]}"
    return texto


# ----------------------------------------------------------------------------
# MOTOR
# ----------------------------------------------------------------------------
def evaluar_blancas(board: chess.Board) -> int:
    total = sum(v * (len(board.pieces(t, chess.WHITE)) - len(board.pieces(t, chess.BLACK)))
                for t, v in VALORES.items())
    return -total if board.uci_variant in ("giveaway", "suicide", "antichess") else total


def evaluar_turno(board: chess.Board) -> int:
    ev = evaluar_blancas(board)
    return ev if board.turn == chess.WHITE else -ev


def ordenar(board: chess.Board, jugadas):
    return sorted(jugadas, key=lambda m: (not board.is_capture(m), not m.promotion))


def _terminal(board: chess.Board, prof: int):
    if board.is_variant_loss():
        return -100000 - prof
    if board.is_variant_win():
        return 100000 + prof
    if board.is_variant_draw():
        return 0
    if board.is_checkmate():
        return -100000 - prof
    if board.is_stalemate() or board.is_insufficient_material():
        return 0
    return None


def negamax(board: chess.Board, prof: int, alfa: int, beta: int) -> int:
    t = _terminal(board, prof)
    if t is not None:
        return t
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
    prof = nivel["prof"] if len(legales) <= 40 else min(nivel["prof"], 2)
    mejor, mejor_s = legales[0], -INF
    for m in ordenar(board, legales):
        board.push(m)
        s = -negamax(board, prof - 1, -INF, INF)
        board.pop()
        s += random.gauss(0, nivel["ruido"])
        if s > mejor_s:
            mejor, mejor_s = m, s
    return mejor


# ----------------------------------------------------------------------------
# ENTENDER JUGADAS ESCRITAS (sin notación rara)
# ----------------------------------------------------------------------------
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
    """Devuelve (jugada, error). (None, None) = no parece una jugada."""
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

    if len(cas) == 2:  # origen y destino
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

    if len(pzs) > 1:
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
    return None, f"🤔 Varias piezas pueden ir a {cas[0]} (desde {origenes}). Escribe origen y destino, ej: `{ejemplo}`"


def parsear(board: chess.Board, texto: str) -> Optional[chess.Move]:
    return interpretar(board, texto)[0]


# ----------------------------------------------------------------------------
# MODOS DE JUEGO  (nombre, descripción, fábrica(color_con_ventaja), válido_en_pvp)
# ----------------------------------------------------------------------------
def _sin_pieza(color_ventaja: bool, tipo: int) -> chess.Board:
    b = chess.Board()
    for sq in b.pieces(tipo, not color_ventaja):
        b.remove_piece_at(sq)
        if tipo == chess.ROOK:
            break
    b.castling_rights = b.clean_castling_rights()
    return b


MODOS = {
    "normal": ("♟️ Clásico", "El ajedrez de siempre.", lambda c: chess.Board(), True),
    "dama": ("👑 Ventaja de dama", "Tu rival empieza sin dama.", lambda c: _sin_pieza(c, chess.QUEEN), False),
    "torre": ("🏰 Ventaja de torre", "Tu rival empieza sin una torre.", lambda c: _sin_pieza(c, chess.ROOK), False),
    "alfiles_torres": ("⛪ 15 alfiles vs 15 torres", "Blancas: rey + 15 alfiles. Negras: rey + 15 torres.",
                       lambda c: chess.Board("rrrrkrrr/rrrrrrrr/8/8/8/8/BBBBBBBB/BBBBKBBB w - - 0 1"), True),
    "caballos_alfiles": ("🐴 15 caballos vs 15 alfiles", "Blancas: rey + 15 caballos. Negras: rey + 15 alfiles.",
                         lambda c: chess.Board("bbbbkbbb/bbbbbbbb/8/8/8/8/NNNNNNNN/NNNNKNNN w - - 0 1"), True),
    "peones": ("🌾 Guerra de peones", "Solo reyes y 8 peones por bando. ¡Corona primero!",
               lambda c: chess.Board("4k3/pppppppp/8/8/8/8/PPPPPPPP/4K3 w - - 0 1"), True),
    "reina_peones": ("👸 Reina vs 8 peones", "Blancas: dama + rey. Negras: 8 peones + rey.",
                     lambda c: chess.Board("4k3/pppppppp/8/8/8/8/8/3QK3 w - - 0 1"), True),
    "reinas": ("💥 Guerra de reinas", "8 reinas contra 8 reinas. Caos total.",
               lambda c: chess.Board("4k3/qqqqqqqq/8/8/8/8/QQQQQQQQ/4K3 w - - 0 1"), True),
    "horda": ("🧟 Horda", "Blancas: 36 peones y sin rey. Negras: ejército normal. Las negras ganan capturándolos todos.",
              lambda c: chess.variant.HordeBoard(), True),
    "chess960": ("🎲 Ajedrez 960", "Las piezas de la fila inicial están colocadas al azar.",
                 lambda c: chess.Board.from_chess960_pos(random.randint(0, 959)), True),
    "colina": ("⛰️ Rey de la colina", "Gana quien lleve su rey al centro (d4, e4, d5 o e5).",
               lambda c: chess.variant.KingOfTheHillBoard(), True),
    "tres_jaques": ("3️⃣ Tres jaques", "Gana quien dé jaque tres veces.",
                    lambda c: chess.variant.ThreeCheckBoard(), True),
    "carreras": ("🏎️ Carrera de reyes", "No hay jaques. Gana el primero que lleve su rey a la fila 8.",
                 lambda c: chess.variant.RacingKingsBoard(), True),
    "atomico": ("☢️ Atómico", "Cada captura explota las piezas de alrededor. ¡Explota al rey rival!",
                lambda c: chess.variant.AtomicBoard(), True),
    "anti": ("🔄 Antiajedrez", "Capturar es obligatorio. Gana quien se quede sin piezas.",
             lambda c: chess.variant.AntichessBoard(), True),
}


def crear_tablero(modo: str, color_ventaja: bool = chess.WHITE) -> chess.Board:
    return MODOS[modo][2](color_ventaja)


# ----------------------------------------------------------------------------
# RENDER
# ----------------------------------------------------------------------------
TEMAS = {
    "verde":  ("#eeeed2", "#769656", "#f7f769", "#bbcb2b"),
    "marron": ("#f0d9b5", "#b58863", "#cdd26a", "#aaa23a"),
    "azul":   ("#dee3e6", "#8ca2ad", "#a9d4f0", "#6fa8d0"),
    "gris":   ("#e8e8e8", "#9a9a9a", "#f3e9a0", "#c9be6b"),
}


# ----------------------------------------------------------------------------
# RENDER SIN CAIRO (Pillow): se usa cuando cairosvg no está disponible (Android)
# ----------------------------------------------------------------------------
def _piezas_poly(tipo):
    """Siluetas simples en una caja 0..1: lista de ('poly'|'circ'|'rect', datos)."""
    base = ("rect", (0.22, 0.80, 0.78, 0.88))
    if tipo == 1:   # peón
        return [("circ", (0.5, 0.30, 0.12)), ("poly", [(0.40, 0.40), (0.60, 0.40), (0.68, 0.78), (0.32, 0.78)]), base]
    if tipo == 2:   # caballo
        return [("poly", [(0.28, 0.80), (0.30, 0.55), (0.42, 0.40), (0.38, 0.30), (0.46, 0.16), (0.54, 0.24),
                          (0.68, 0.28), (0.76, 0.48), (0.72, 0.80)]), base]
    if tipo == 3:   # alfil
        return [("circ", (0.5, 0.13, 0.05)), ("circ", (0.5, 0.30, 0.13)),
                ("poly", [(0.40, 0.42), (0.60, 0.42), (0.68, 0.78), (0.32, 0.78)]), base]
    if tipo == 4:   # torre
        return [("rect", (0.26, 0.16, 0.38, 0.36)), ("rect", (0.44, 0.16, 0.56, 0.36)), ("rect", (0.62, 0.16, 0.74, 0.36)),
                ("rect", (0.26, 0.30, 0.74, 0.38)), ("poly", [(0.32, 0.38), (0.68, 0.38), (0.72, 0.78), (0.28, 0.78)]), base]
    if tipo == 5:   # dama
        return [("poly", [(0.22, 0.28), (0.34, 0.56), (0.40, 0.26), (0.50, 0.54), (0.60, 0.26), (0.66, 0.56),
                          (0.78, 0.28), (0.72, 0.78), (0.28, 0.78)]), ("circ", (0.22, 0.26, 0.04)), ("circ", (0.40, 0.22, 0.04)),
                ("circ", (0.60, 0.22, 0.04)), ("circ", (0.78, 0.26, 0.04)), base]
    return [("rect", (0.46, 0.08, 0.54, 0.34)), ("rect", (0.38, 0.16, 0.62, 0.24)),
            ("poly", [(0.30, 0.42), (0.70, 0.42), (0.74, 0.78), (0.26, 0.78)]), base]   # rey


def _render_pillow(board, orient, ultima, cfg, flechas=(), casillas=None, relleno=None, tamano=None):
    try:
        from PIL import Image, ImageDraw
    except Exception:
        return None
    import io
    k = 2                                               # supermuestreo para suavizar
    total = (tamano or cfg.get("tamano", 480)) * k
    coords = cfg.get("coordenadas", True)
    margen = total // 20 if coords else 0
    sq = (total - 2 * margen) // 8
    lc, dc, ll, dl = TEMAS.get(cfg.get("tema", "verde"), TEMAS["verde"])
    im = Image.new("RGB", (total, total), "#2b2b2b")
    d = ImageDraw.Draw(im, "RGBA")
    blanco = orient is True or orient == 1

    def pos(s):
        f, r = s & 7, s >> 3
        x, y = (f, 7 - r) if blanco else (7 - f, r)
        return margen + x * sq, margen + y * sq

    ult = set()
    if ultima is not None and cfg.get("resaltar_ultima", True):
        ult = {ultima.from_square, ultima.to_square}
    for s in range(64):
        x, y = pos(s)
        claro = ((s & 7) + (s >> 3)) % 2 == 1
        col = (ll if claro else dl) if s in ult else (lc if claro else dc)
        d.rectangle([x, y, x + sq - 1, y + sq - 1], fill=col)
    try:
        if cfg.get("resaltar_ultima", True) and board.is_check():
            x, y = pos(board.king(board.turn))
            d.rectangle([x, y, x + sq - 1, y + sq - 1], fill="#ff000088")
    except Exception:
        pass
    for s, c in (relleno or {}).items():
        x, y = pos(s)
        try:
            d.rectangle([x, y, x + sq - 1, y + sq - 1], fill=c)
        except Exception:
            d.rectangle([x, y, x + sq - 1, y + sq - 1], fill="#15781b80")
    if coords:
        for i in range(8):
            f = i if blanco else 7 - i
            r = 7 - i if blanco else i
            d.text((margen + i * sq + sq // 2 - k * 3, total - margen + k * 2), "abcdefgh"[f], fill="#d0d0d0")
            d.text((margen // 3, margen + i * sq + sq // 2 - k * 5), str(r + 1), fill="#d0d0d0")
    ancho = max(2, sq // 24)
    for s in range(64):
        p = board.piece_at(s)
        if p is None:
            continue
        x, y = pos(s)
        relleno_p, borde = ("#f4f4f4", "#222222") if p.color else ("#1c1c1c", "#e6e6e6")
        for tipo, v in _piezas_poly(p.piece_type):
            if tipo == "poly":
                pts = [(x + a * sq, y + b * sq) for a, b in v]
                d.polygon(pts, fill=relleno_p)
                d.line(pts + [pts[0]], fill=borde, width=ancho)
            elif tipo == "circ":
                cx, cy, r = x + v[0] * sq, y + v[1] * sq, v[2] * sq
                d.ellipse([cx - r, cy - r, cx + r, cy + r], fill=relleno_p, outline=borde, width=ancho)
            else:
                d.rectangle([x + v[0] * sq, y + v[1] * sq, x + v[2] * sq, y + v[3] * sq], fill=relleno_p, outline=borde, width=ancho)
        if p.piece_type == 2:                           # ojo del caballo
            ex, ey, r = x + 0.56 * sq, y + 0.34 * sq, sq * 0.03
            d.ellipse([ex - r, ey - r, ex + r, ey + r], fill=borde)
    for s in (casillas or []):
        x, y = pos(s)
        r = sq * 0.16
        d.ellipse([x + sq / 2 - r, y + sq / 2 - r, x + sq / 2 + r, y + sq / 2 + r], fill="#00000055")
    for a in flechas:
        try:
            x1, y1 = pos(a.tail); x2, y2 = pos(a.head)
            c = a.color if isinstance(getattr(a, "color", None), str) else "#15781bcc"
            try:
                d.line([x1 + sq / 2, y1 + sq / 2, x2 + sq / 2, y2 + sq / 2], fill=c, width=int(sq * 0.14))
            except Exception:
                c = "#15781bcc"
                d.line([x1 + sq / 2, y1 + sq / 2, x2 + sq / 2, y2 + sq / 2], fill=c, width=int(sq * 0.14))
            r = sq * 0.2
            d.ellipse([x2 + sq / 2 - r, y2 + sq / 2 - r, x2 + sq / 2 + r, y2 + sq / 2 + r], fill=c)
        except Exception:
            pass
    im = im.convert("RGB").resize((total // k, total // k), Image.LANCZOS)
    buf = io.BytesIO()
    im.save(buf, "PNG")
    return buf.getvalue()


def render_png(board, orient, ultima, cfg, flechas=(), casillas=None, relleno=None, tamano=None):
    if cairosvg is None:
        return _render_pillow(board, orient, ultima, cfg, flechas, casillas, relleno, tamano)
    lc, dc, ll, dl = TEMAS.get(cfg.get("tema", "verde"), TEMAS["verde"])
    colores = {"square light": lc, "square dark": dc,
               "square light lastmove": ll, "square dark lastmove": dl,
               "margin": "#2b2b2b", "coord": "#d0d0d0"}
    resaltar = cfg.get("resaltar_ultima", True)
    try:
        check = board.king(board.turn) if (resaltar and board.is_check()) else None
    except Exception:
        check = None
    svg = chess.svg.board(
        board, orientation=orient, lastmove=ultima if resaltar else None, check=check,
        arrows=list(flechas), squares=chess.SquareSet(casillas) if casillas else None,
        fill=relleno or {}, coordinates=cfg.get("coordenadas", True),
        size=tamano or cfg.get("tamano", 480), colors=colores)
    return cairosvg.svg2png(bytestring=svg.encode("utf-8"))


# ----------------------------------------------------------------------------
# ENTRENADOR: análisis básico
# ----------------------------------------------------------------------------
def piezas_en_peligro(board: chess.Board, color: bool):
    """Piezas de `color` atacadas que están sin defender o atacadas por algo de menos valor."""
    res = []
    for sq, pz in board.piece_map().items():
        if pz.color != color or pz.piece_type == chess.KING:
            continue
        ataq = board.attackers(not color, sq)
        if not ataq:
            continue
        defendida = bool(board.attackers(color, sq))
        menor = min(VAL_ATK[board.piece_type_at(a)] for a in ataq)
        if not defendida or menor < VALORES[pz.piece_type]:
            res.append(sq)
    return res


def consejos(board: chess.Board, color: bool) -> list:
    lineas = []
    if board.turn == color and board.is_check():
        lineas.append("⚠️ Estás en jaque: tienes que salir de él (mover el rey, capturar o tapar).")
    for sq in piezas_en_peligro(board, color)[:3]:
        lineas.append(f"⚠️ Tu {NOMBRES[board.piece_type_at(sq)]} en {chess.square_name(sq)} está en peligro.")
    if board.turn == color:
        for sq in piezas_en_peligro(board, not color)[:3]:
            lineas.append(f"🎯 El {NOMBRES[board.piece_type_at(sq)]} rival en {chess.square_name(sq)} "
                          f"está atacado y mal defendido.")
    if not lineas:
        lineas.append("✅ Sin peligros inmediatos. Controla el centro, desarrolla tus piezas y enroca.")
    return lineas


# ----------------------------------------------------------------------------
# PUZZLES generados al vuelo
# ----------------------------------------------------------------------------
def _mover_al_azar(b: chess.Board):
    legales = list(b.legal_moves)
    caps = [m for m in legales if b.is_capture(m)]
    b.push(random.choice(caps) if caps and random.random() < 0.5 else random.choice(legales))


def _da_mate(b: chess.Board, m: chess.Move) -> bool:
    b.push(m)
    r = b.is_checkmate()
    b.pop()
    return r


def _captura_gratis(b: chess.Board, m: chess.Move) -> bool:
    victima = b.piece_at(m.to_square)
    if victima is None or VALORES.get(victima.piece_type, 0) < 320:
        return False
    b.push(m)
    atacada = b.is_attacked_by(b.turn, m.to_square)
    b.pop()
    return not atacada


def _puzzle_clasico():
    b = chess.Board()
    if random.random() < 0.5:
        for s in ["e4", "e5", "Bc4", "Nc6", "Qh5", "Nf6"]:
            b.push_san(s)
        sol = ["h5f7"]
    else:
        for s in ["f3", "e5", "g4"]:
            b.push_san(s)
        sol = ["d8h4"]
    return {"fen": b.fen(), "soluciones": sol, "tema": "Mate en 1"}


def generar_puzzle(tipo: str):
    """tipo: 'mate1' o 'gratis'."""
    fin = time.time() + 3
    while time.time() < fin:
        b = chess.Board()
        for ply in range(80):
            if b.is_game_over():
                break
            if ply >= 10 and not b.is_check():
                legales = list(b.legal_moves)
                if len(legales) >= 8:
                    if tipo == "mate1":
                        sol = [m for m in legales if _da_mate(b, m)]
                    else:
                        sol = [m for m in legales if _captura_gratis(b, m)]
                    if 1 <= len(sol) <= 2:
                        tema = "Mate en 1" if tipo == "mate1" else "Captura una pieza que no puedan recapturar"
                        return {"fen": b.fen(), "soluciones": [m.uci() for m in sol], "tema": tema}
            _mover_al_azar(b)
    return _puzzle_clasico()


# ----------------------------------------------------------------------------
# LECCIONES
# ----------------------------------------------------------------------------
_INI = "rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1"
LECCIONES = [
    {"titulo": "🏁 El tablero", "fen": _INI, "marcar": ["e4"],
     "texto": "El tablero tiene 64 casillas. Las **columnas** van de la **a** a la **h** y las **filas** del **1** al **8**. "
              "Cada casilla se nombra con letra + número: la marcada es **e4**.\n"
              "Las blancas empiezan abajo y **mueven primero**. La esquina de abajo a la derecha siempre es blanca."},
    {"titulo": "♟️ El peón", "fen": "8/8/8/3p1p2/4P3/8/8/8 w - - 0 1", "pieza": "e4",
     "texto": "Avanza **1 casilla** hacia delante (**2** la primera vez que se mueve). "
              "**Captura en diagonal**, una casilla. Nunca retrocede.\n"
              "Aquí el peón puede avanzar a e5 o capturar en d5 y f5. Si llega al final del tablero, **corona**."},
    {"titulo": "🏰 La torre", "fen": "8/8/3p4/8/3R4/8/8/8 w - - 0 1", "pieza": "d4",
     "texto": "Se mueve en **línea recta**: horizontal o vertical, todas las casillas que quiera. "
              "**No salta** piezas: si hay una rival, puede capturarla, pero no pasar de ella."},
    {"titulo": "⛪ El alfil", "fen": "8/8/5p2/8/3B4/8/8/8 w - - 0 1", "pieza": "d4",
     "texto": "Se mueve en **diagonal**, todas las casillas que quiera, sin saltar piezas. "
              "Cada alfil se queda siempre en el mismo color de casillas."},
    {"titulo": "👑 La dama", "fen": "8/8/8/8/3Q4/8/8/8 w - - 0 1", "pieza": "d4",
     "texto": "La pieza más poderosa: se mueve como **torre + alfil** (recto y en diagonal), sin saltar piezas."},
    {"titulo": "🤴 El rey", "fen": "8/8/8/8/3K4/8/8/8 w - - 0 1", "pieza": "d4",
     "texto": "Se mueve **una casilla** en cualquier dirección. Es la pieza más importante: "
              "si lo atacan sin escapatoria, pierdes. No puede ir a una casilla atacada."},
    {"titulo": "🐴 El caballo", "fen": "8/8/8/8/3N4/8/8/8 w - - 0 1", "pieza": "d4",
     "texto": "Se mueve en **L**: dos casillas en una dirección y una al lado. "
              "Es la **única pieza que salta** sobre otras."},
    {"titulo": "⚠️ El jaque", "fen": "4k3/8/8/8/8/8/8/4RK2 b - - 0 1", "flechas": ["e1e8"],
     "texto": "**Jaque** = tu rey está siendo atacado. Tienes que evitarlo: **mover el rey**, "
              "**capturar** a la pieza que ataca o **taparle el paso** con otra pieza."},
    {"titulo": "🏁 Jaque mate", "fen": "6k1/5ppp/8/8/8/8/8/R3K3 w - - 0 1", "flechas": ["a1a8"],
     "texto": "**Jaque mate** = hay jaque y no se puede evitar. La partida termina y gana quien lo da.\n"
              "Aquí **Ta8** es mate: el rey negro no puede escapar porque sus propios peones le tapan las casillas."},
    {"titulo": "🔄 El enroque", "fen": "r3k2r/8/8/8/8/8/8/R3K2R w KQkq - 0 1", "pieza": "e1", "flechas": ["h1f1", "a1d1"],
     "texto": "Movimiento especial: el rey va **2 casillas** hacia una torre y la torre salta al otro lado. "
              "Pone al rey a salvo.\nNo se puede si el rey o esa torre ya se movieron, si hay piezas en medio, "
              "si estás en jaque o si pasas por una casilla atacada."},
    {"titulo": "👻 Captura al paso", "fen": "8/8/8/3pP3/8/8/8/8 w - d6 0 1", "pieza": "e5",
     "texto": "Si un peón rival avanza 2 casillas y queda **al lado** de tu peón, "
              "puedes capturarlo como si solo hubiera avanzado 1 (aquí exd6). "
              "**Solo se puede en el turno inmediato.**"},
    {"titulo": "🎓 Coronación", "fen": "8/4P3/8/8/8/8/8/8 w - - 0 1", "pieza": "e7",
     "texto": "Cuando un peón llega a la última fila **se convierte** en dama, torre, alfil o caballo "
              "(casi siempre en dama). ¡Por eso los peones valen tanto en los finales!"},
    {"titulo": "⚖️ Valor de las piezas", "fen": _INI,
     "texto": "Sirve para decidir si un cambio te conviene:\n"
              "♟️ Peón **1** · 🐴 Caballo **3** · ⛪ Alfil **3** · 🏰 Torre **5** · 👑 Dama **9**\n"
              "El rey no tiene valor: no se puede cambiar."},
    {"titulo": "🚀 Principios de apertura", "fen": "r1bqkbnr/pppp1ppp/2n5/4p3/2B1P3/5N2/PPPP1PPP/RNBQK2R b KQkq - 3 3",
     "marcar": ["e4", "d4", "e5", "d5"],
     "texto": "1️⃣ **Controla el centro** (casillas marcadas).\n2️⃣ **Saca caballos y alfiles** antes que torres y dama.\n"
              "3️⃣ **Enroca pronto** para proteger a tu rey.\n4️⃣ No muevas la misma pieza dos veces ni la dama demasiado pronto."},
    {"titulo": "🔱 La horquilla", "fen": "r3k3/8/4N3/8/8/8/8/4K3 w - - 0 1", "flechas": ["e6c7", "c7a8", "c7e8"],
     "texto": "Una **horquilla** es cuando una pieza ataca **dos** a la vez. "
              "Aquí **Cc7+** da jaque al rey y ataca la torre: el rival salva al rey y tú ganas la torre."},
    {"titulo": "🐑 Mate del pastor", "jugadas": ["e4", "e5", "Bc4", "Nc6", "Qh5", "Nf6"], "flechas": ["h5f7"],
     "texto": "Un ataque rápido: dama y alfil apuntan a **f7**. Aquí **Dxf7** es mate. "
              "Si juegas con negras, protege f7; si juegas con blancas, ¡no esperes que te caiga!"},
    {"titulo": "🤡 Mate del loco", "jugadas": ["f3", "e5", "g4"], "flechas": ["d8h4"],
     "texto": "El mate más rápido: después de 1.f3 e5 2.g4, las negras dan mate con **Dh4**. "
              "Moral: no abras la diagonal de tu rey sin necesidad."},
]


def preparar_leccion(i: int):
    l = LECCIONES[i]
    if "jugadas" in l:
        b = chess.Board()
        for s in l["jugadas"]:
            b.push_san(s)
    else:
        b = chess.Board(l["fen"])
    casillas = [chess.parse_square(x) for x in l.get("marcar", [])]
    if l.get("pieza"):
        sq = chess.parse_square(l["pieza"])
        casillas += [m.to_square for m in b.pseudo_legal_moves if m.from_square == sq]
    flechas = [(chess.parse_square(a[:2]), chess.parse_square(a[2:])) for a in l.get("flechas", [])]
    return b, casillas, flechas


# ----------------------------------------------------------------------------
# SOLITARIO DE CAPTURAS (todas las jugadas son capturas; deja una sola pieza)
# ----------------------------------------------------------------------------
REGION = [chess.square(f, r) for f in range(2, 6) for r in range(2, 6)]
TIPOS_SOLITARIO = [chess.KNIGHT, chess.BISHOP, chess.ROOK, chess.QUEEN, chess.KING]


def _llega(b: chess.Board, X: int, Y: int, pz: chess.Piece) -> bool:
    t = b.copy()
    t.remove_piece_at(X)
    t.set_piece_at(Y, pz)
    return X in t.attacks(Y)


def generar_solitario(n: int):
    """Genera hacia atrás, así que siempre tiene solución."""
    for _ in range(300):
        b = chess.Board(None)
        b.set_piece_at(random.choice(REGION), chess.Piece(random.choice(TIPOS_SOLITARIO), chess.WHITE))
        ok = True
        for _ in range(n - 1):
            piezas = list(b.piece_map().items())
            random.shuffle(piezas)
            hecho = False
            for X, pz in piezas:
                origenes = [Y for Y in REGION if b.piece_at(Y) is None and _llega(b, X, Y, pz)]
                if not origenes:
                    continue
                Y = random.choice(origenes)
                b.remove_piece_at(X)
                b.set_piece_at(Y, pz)
                b.set_piece_at(X, chess.Piece(random.choice(TIPOS_SOLITARIO), chess.WHITE))
                hecho = True
                break
            if not hecho:
                ok = False
                break
        if ok:
            return b
    return None


def capturas(b: chess.Board) -> list:
    res = []
    for sq in b.piece_map():
        for t in b.attacks(sq):
            if b.piece_at(t) is not None:
                res.append(chess.Move(sq, t))
    return res


def aplicar_captura(b: chess.Board, m: chess.Move):
    pz = b.remove_piece_at(m.from_square)
    b.set_piece_at(m.to_square, pz)


# ----------------------------------------------------------------------------
# RECORRIDO DEL CABALLO (visita las 64 casillas sin repetir)
# ----------------------------------------------------------------------------
def tour_tablero(actual: int) -> chess.Board:
    b = chess.Board(None)
    b.set_piece_at(actual, chess.Piece(chess.KNIGHT, chess.WHITE))
    return b


def tour_movs(b: chess.Board, actual: int, visitadas) -> list:
    return [chess.Move(actual, t) for t in b.attacks(actual) if t not in visitadas]
''',
    'info': r'''"""Foxy Bot: información del proyecto. Ejecuta `python info.py` para verla completa."""

NOMBRE = "Foxy Bot"
VERSION = "1.4"
DESCRIPCION = "Foxy Bot: 15 juegos con 3 dificultades, UNO con bots, economía de Foxcoins, tienda y casino configurables por canal."

ARCHIVO_PRINCIPAL = "foxy_bot.py"
ARCHIVOS = {
    "foxy_bot.py": "Arranque del bot, ajedrez, entrenador y configuración.",
    "motor.py": "Motor de ajedrez, modos de juego y lecciones.",
    "domino.py": "Juego de dominó (2 o 4 jugadores).",
    "ahorcado.py": "Juego del ahorcado (solitario o multijugador).",
    "admin.py": "Panel de administración /foxy-admin, publicidad (/invitar, /promocion) y herramientas del dueño.",
    "economia.py": "Foxcoins, /diario, tienda, inventario, perfil, ranking, casino y /foxy-admin.",
    "juegos.py": "12 juegos: wordle, uno, adivina quién, solitario, tres en raya, conecta 4, memoria, trivia, blackjack, mastermind, mayor o menor y buscaminas.",
    "info.py": "Este archivo con la información del bot.",
    "requirements.txt": "Dependencias de Python.",
}
DEPENDENCIAS = ["discord.py>=2.4", "chess==1.11.2"]  # Pillow y cairosvg son opcionales (imágenes)

ARRANQUE = [
    "Define la variable DISCORD_TOKEN con el token del bot (nunca lo escribas en el código).",
    "Opcional: DATA_DIR = carpeta donde se guardan configuración y estadísticas.",
    "Activa 'Message Content Intent' en el Developer Portal de Discord.",
    "Ejecuta: python foxy_bot.py",
]
DATOS_GUARDADOS = ["foxy_config.json", "foxy_stats.json", "foxy_partidas.json"]

# Comandos de barra por grupo: (subcomando, descripción)
COMANDOS = {
    "foxy": [
        ('ayuda', 'Qué puede hacer Foxy Bot y cómo empezar'),
        ('info', 'Versión y datos de Foxy Bot'),
        ('ping', 'Comprueba que Foxy Bot responde'),
    ],
    "ajedrez": [
        ('jugar', 'Empieza una partida contra el bot'),
        ('retar', 'Reta a otro jugador (multijugador)'),
        ('mover', 'Mueve una pieza con menús, o escribiendo (e2 e4, caballo f3...)'),
        ('ver', 'Muestra de nuevo el tablero de tu partida'),
        ('rendirse', 'Abandona tu partida'),
        ('tablas', 'Ofrece tablas'),
        ('deshacer', 'Deshace tu última jugada (solo contra el bot)'),
        ('consejo', 'El entrenador te avisa de peligros y oportunidades'),
        ('modos', 'Lista de modos de juego y retos'),
        ('stats', 'Tus estadísticas (o las de otro jugador)'),
        ('ranking', 'Los mejores jugadores del servidor'),
        ('ayuda', 'Cómo se juega'),
    ],
    "entrenador": [
        ('lecciones', 'Aprende a jugar paso a paso'),
        ('puzzle', 'Un reto táctico para practicar'),
        ('solitario', 'Solitario: captura piezas hasta que quede solo una'),
        ('caballo', 'Minijuego: recorre las 64 casillas con un caballo sin repetir'),
    ],
    "ajedrez-config": [
        ('canal', 'Canal donde se juega (vacío = cualquiera)'),
        ('resultados', 'Canal donde se publican las partidas terminadas (vacío = ninguno)'),
        ('elo', 'Permitir o bloquear un ELO'),
        ('modo', 'Permitir o bloquear un modo de juego'),
        ('opcion', 'Activa o desactiva una opción'),
        ('tema', 'Colores del tablero'),
        ('tamano', 'Tamaño del tablero en píxeles (300-900)'),
        ('timeout', 'Minutos de inactividad antes de perder la partida'),
        ('rol', 'Rol necesario para jugar (vacío = todos)'),
        ('maximo', 'Partidas simultáneas en el servidor'),
        ('ver', 'Muestra la configuración actual'),
        ('reset', 'Restaura la configuración por defecto'),
    ],
    "domino": [
        ('crear', 'Crea una mesa de dominó y espera jugadores'),
        ('abandonar', 'Abandona tu partida de dominó (gana el equipo rival)'),
        ('ranking', 'Mejores jugadores de dominó del servidor'),
        ('ayuda', 'Cómo se juega al dominó'),
    ],
    "domino-config": [
        ('canal', 'Canal donde se juega al dominó (vacío = cualquiera)'),
        ('estilo', 'Diseño de fichas por defecto'),
        ('rol', 'Rol necesario para jugar (vacío = todos)'),
        ('maximo', 'Mesas activas a la vez en el servidor'),
        ('timeout', 'Minutos sin jugar antes de perder por inactividad'),
        ('opcion', 'Activa o desactiva una opción'),
        ('ver', 'Muestra la configuración del dominó'),
        ('reset', 'Restaura la configuración por defecto'),
    ],
    "ahorcado": [
        ('jugar', 'Empieza un ahorcado en solitario o multijugador'),
        ('abandonar', 'Abandona tu partida de ahorcado'),
        ('ranking', 'Mejores jugadores de ahorcado del servidor (multijugador)'),
        ('ayuda', 'Cómo se juega al ahorcado'),
    ],
    "ahorcado-config": [
        ('canal', 'Canal donde se juega al ahorcado (vacío = cualquiera)'),
        ('errores', 'Fallos permitidos antes de perder (4 a 8)'),
        ('categoria', 'Activar o desactivar una categoría de palabras'),
        ('maximo', 'Partidas activas a la vez en el servidor'),
        ('timeout', 'Minutos sin jugar antes de terminar la partida'),
        ('rol', 'Rol necesario para jugar (vacío = todos)'),
        ('opcion', 'Activa o desactiva una opción'),
        ('ver', 'Muestra la configuración del ahorcado'),
        ('reset', 'Restaura la configuración por defecto'),
    ],
    "wordle": [
        ('jugar', 'Empieza un Wordle (Normal 6 intentos, Difícil 5, Extremo 4)'),
        ('adivinar', 'Prueba una palabra de 5 letras'),
        ('diario', 'La palabra del día: igual para todos, una vez al día y con premio x1.5'),
        ('pista', 'Gasta una 💡 Pista de la tienda para revelar una letra'),
        ('rendirse', 'Revela la palabra y termina'),
    ],
    "tresenraya": [
        ('jugar', 'Normal: el bot falla a veces. Difícil: perfecto. Extremo: perfecto y empieza él'),
    ],
    "conecta4": [
        ('jugar', 'Normal: bot básico. Difícil: piensa 4 jugadas. Extremo: piensa 6'),
    ],
    "memoria": [
        ('jugar', 'Normal: 8 parejas. Difícil: 10 parejas. Extremo: 12 parejas y menos tiempo'),
    ],
    "trivia": [
        ('jugar', 'Normal: 20 s. Difícil: preguntas duras y 15 s. Extremo: 8 s y 3 vidas'),
    ],
    "blackjack": [
        ('jugar', 'Normal: casa en 17. Difícil: pide con 17 blando. Extremo: casa en 18 y gana empates'),
    ],
    "mastermind": [
        ('nuevo', 'Normal: 4 casillas. Difícil: 5. Extremo: 5, 7 colores y 7 intentos'),
        ('probar', 'Prueba un código (letras de colores)'),
    ],
    "mayormenor": [
        ('jugar', 'Normal: 8 aciertos seguidos. Difícil: 12. Extremo: 16 con 10 s por jugada'),
    ],
    "buscaminas": [
        ('nuevo', 'Normal: 12 minas. Difícil: 16. Extremo: 22'),
        ('abrir', 'Abre una casilla (ejemplo: C4)'),
        ('bandera', 'Pon o quita una bandera (ejemplo: C4)'),
    ],
    "quien": [
        ('nuevo', 'Normal: 8 preguntas. Difícil: 5. Extremo: 3'),
        ('preguntar', 'Haz una pregunta de sí o no'),
        ('adivinar', 'Di qué animal es'),
    ],
    "solitario": [
        ('nuevo', 'Normal: robas 1. Difícil: robas 3. Extremo: robas 3 y una sola pasada'),
        ('robar', 'Roba cartas del mazo al descarte'),
        ('mover', 'Mueve una o varias cartas'),
    ],
    "uno": [
        ('crear', 'Abre una mesa de UNO (Normal 7 cartas, Difícil 10, Extremo 14)'),
    ],
    "juegos": [
        ('lista', 'Muestra todos los juegos disponibles'),
    ],
    "casino": [
        ('tragaperras', 'Gira 3 rodillos. Tres iguales pagan hasta x80'),
        ('ruleta', 'Apuesta a color, paridad, mitad o a un número (paga x36)'),
        ('moneda', 'Cara o cruz: pagas x1.9 si aciertas'),
        ('dados', 'Tú contra la casa con 2 dados: el más alto gana x1.9, el empate se devuelve'),
        ('crash', 'Un cohete sube: retírate antes de que explote (hasta x100)'),
        ('info', 'Tablas de pago y tu saldo'),
    ],
    "(comandos sueltos)": [
        ('balance', 'Mira tus monedas o las de otra persona'),
        ('diario', 'Reclama tu recompensa diaria (sube con tu racha)'),
        ('ranking', 'Los 10 más ricos del servidor'),
        ('dar', 'Regala monedas a otra persona (con impuesto configurable)'),
        ('perfil', 'Tu tarjeta de jugador de Foxy Bot'),
        ('tienda', 'Gasta tus monedas en objetos, títulos, roles y mejoras'),
        ('inventario', 'Mira lo que has comprado'),
        ('usar', 'Usa un objeto de tu inventario'),
        ('invitar', 'Invita a Foxy Bot a tu servidor'),
        ('soporte', 'Ayuda, novedades y contacto de Foxy Bot'),
        ('novedades', 'Qué hay de nuevo en Foxy Bot'),
        ('estadisticas', 'Números de Foxy Bot: servidores, jugadores y partidas'),
    ],
    "foxy-admin": [
        ('canal', 'Elige en qué canal funciona cada cosa (sin canal = en todos)'),
        ('canal-juego', 'Canal propio para un juego concreto (sin canal = el general de Juegos)'),
        ('juego', 'Activa o desactiva un juego en este servidor'),
        ('recompensa', 'Monedas base que da un juego al ganar (0 = valor por defecto)'),
        ('ajustar', 'Cambia cualquier ajuste: moneda, diario, impuestos, casino, colores…'),
        ('ver', 'Muestra toda la configuración actual'),
        ('dar', 'Da monedas a alguien'),
        ('quitar', 'Quita monedas a alguien'),
        ('fijar', 'Fija el saldo exacto de alguien'),
        ('reiniciar', 'Borra todos los datos de economía de una persona'),
        ('usuario', 'Mira todo lo de una persona: saldo, nivel, objetos y estadísticas'),
        ('dar-objeto', 'Regala un objeto de la tienda'),
        ('quitar-objeto', 'Quita un objeto del inventario de alguien'),
        ('bloquear', 'Impide que alguien use juegos, economía y casino'),
        ('desbloquear', 'Quita el bloqueo a alguien'),
        ('evento', 'Evento de recompensas multiplicadas por un tiempo (0 minutos lo cancela)'),
        ('tienda-crear', 'Crea un objeto de tienda propio (puede dar un rol)'),
        ('tienda-borrar', 'Borra un objeto de tienda propio'),
        ('precio', 'Cambia el precio de cualquier objeto de la tienda'),
        ('objeto', 'Muestra u oculta un objeto de fábrica en la tienda'),
        ('exportar', 'Descarga toda la economía de este servidor en un archivo'),
        ('reiniciar-servidor', '⚠️ Borra el saldo y los datos de TODAS las personas'),
        ('promocion', 'Publica un anuncio de Foxy Bot con imagen y botón de invitación'),
    ],
    "foxy-owner-config": [
        ('enlaces', 'Pon el enlace de tu web y de tu servidor de soporte'),
        ('novedades', 'Texto de /novedades (vacío = el de fábrica)'),
        ('estados', 'Frases que Foxy muestra como estado, separadas por | (vacío = por defecto)'),
    ],
}


def texto():
    filas = [f"{NOMBRE} v{VERSION}", DESCRIPCION, "", "ARCHIVOS"]
    filas += [f"  {n}: {d}" for n, d in ARCHIVOS.items()]
    filas += ["", "DEPENDENCIAS"] + [f"  {d}" for d in DEPENDENCIAS]
    filas += ["", "CÓMO ARRANCAR"] + [f"  {i}. {p}" for i, p in enumerate(ARRANQUE, 1)]
    filas += ["", "COMANDOS"]
    for grupo, items in COMANDOS.items():
        filas.append(f"  /{grupo}")
        filas += [f"    {s}: {d}" for s, d in items]
    return "\n".join(filas)


if __name__ == "__main__":
    print(texto())
''',
    'arte': r'''"""Foxy Bot — toolkit gráfico (Pillow): fondos, marcos, tarjetas, cartas, perfil, tienda, ruleta y más."""
import colorsys
import io
import math
import random

try:
    from PIL import Image, ImageDraw, ImageFilter, ImageFont
except Exception:  # sin Pillow no hay imágenes
    Image = ImageDraw = ImageFilter = ImageFont = None

_F = {}


FAMILIAS = {
    "sans": ["/system/fonts/Roboto-Bold.ttf", "/system/fonts/NotoSans-Bold.ttf", "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf", "DejaVuSans-Bold.ttf"],
    "serif": ["/system/fonts/DroidSerif-Bold.ttf", "/usr/share/fonts/truetype/dejavu/DejaVuSerif-Bold.ttf"],
    "mono": ["/system/fonts/DroidSansMono.ttf", "/usr/share/fonts/truetype/dejavu/DejaVuSansMono-Bold.ttf"],
}
ACTUAL = "sans"   # lo cambia cada servidor con /foxy-admin fuente


def fuente(t, negrita=True):
    k = (t, negrita, ACTUAL)
    if k in _F or ImageFont is None:
        return _F.get(k)
    f = None
    for r in FAMILIAS.get(ACTUAL, FAMILIAS["sans"]) + ["/system/fonts/DroidSans.ttf"]:
        try:
            f = ImageFont.truetype(r, t)
            break
        except Exception:
            pass
    if f is None:
        try:
            f = ImageFont.load_default(size=t)
        except TypeError:
            f = ImageFont.load_default()
    _F[k] = f
    return f


def _rgb(c):
    if isinstance(c, str):
        c = c.lstrip("#")
        return tuple(int(c[i:i + 2], 16) for i in (0, 2, 4))
    return tuple(c[:3])


def mezcla(a, b, t):
    a, b = _rgb(a), _rgb(b)
    return tuple(int(a[i] + (b[i] - a[i]) * t) for i in range(3))


def grad(w, h, c1, c2, vertical=True):
    base, top = Image.new("RGB", (w, h), _rgb(c1)), Image.new("RGB", (w, h), _rgb(c2))
    m = Image.linear_gradient("L")
    m = m.resize((w, h)) if vertical else m.rotate(90).resize((w, h))
    return Image.composite(top, base, m)


def grad3(w, h, cols):
    """Degradado diagonal con 2 o 3 colores."""
    if len(cols) == 2:
        cols = [cols[0], mezcla(cols[0], cols[1], .5), cols[1]]
    a = grad(w, h, cols[0], cols[1])
    b = grad(w, h, cols[1], cols[2])
    mitad = Image.new("L", (w, h), 0)
    ImageDraw.Draw(mitad).rectangle([0, h // 2, w, h], fill=255)
    return Image.composite(b, a, mitad)


def centrar(d, cx, cy, texto, fill, f, sombra=False):
    try:
        x0, y0, x1, y1 = d.textbbox((0, 0), texto, font=f)
        x, y = cx - (x1 - x0) / 2 - x0, cy - (y1 - y0) / 2 - y0
    except Exception:
        x, y = cx - 6, cy - 8
    if sombra:
        d.text((x + 2, y + 2), texto, fill=(0, 0, 0), font=f)
    d.text((x, y), texto, fill=fill, font=f)


def texto(d, x, y, t, fill, tam, negrita=True, sombra=False):
    f = fuente(tam, negrita)
    if sombra:
        d.text((x + 2, y + 2), t, fill=(0, 0, 0), font=f)
    d.text((x, y), t, fill=fill, font=f)


def ancho_texto(d, t, tam, negrita=True):
    try:
        return d.textlength(t, font=fuente(tam, negrita))
    except Exception:
        return len(t) * tam * .6


def sombra_caja(im, box, r=14, off=5, blur=8, alpha=110):
    cap = Image.new("RGBA", im.size, (0, 0, 0, 0))
    x0, y0, x1, y1 = box
    ImageDraw.Draw(cap).rounded_rectangle([x0 + off, y0 + off, x1 + off, y1 + off], r, fill=(0, 0, 0, alpha))
    cap = cap.filter(ImageFilter.GaussianBlur(blur))
    im.paste(cap, (0, 0), cap)


def panel(im, box, r=16, fill=(15, 23, 42, 190), borde=(255, 255, 255, 40)):
    """Tarjeta semitransparente con sombra suave."""
    sombra_caja(im, box, r)
    cap = Image.new("RGBA", im.size, (0, 0, 0, 0))
    ImageDraw.Draw(cap).rounded_rectangle(box, r, fill=fill, outline=borde, width=2)
    im.paste(cap, (0, 0), cap)


def mascara_redonda(img, r=14):
    m = Image.new("L", img.size, 0)
    ImageDraw.Draw(m).rounded_rectangle([0, 0, img.width - 1, img.height - 1], r, fill=255)
    out = img.convert("RGBA")
    out.putalpha(m)
    return out


# ---------------------------------------------------------------- zorro y decoración de imágenes de juego
ZORRO = [("#F97316", [(31, 29), (46, 41), (62, 41), (77, 29), (79, 53), (54, 81), (29, 53)]), ("#7C2D12", [(34, 35), (43, 43), (35, 48)]),
         ("#7C2D12", [(74, 35), (65, 43), (73, 48)]), ("#FFF7ED", [(29, 53), (45, 57), (54, 81)]), ("#FFF7ED", [(79, 53), (63, 57), (54, 81)]),
         ("#1E1B2E", [(39, 51), (48, 54), (42, 57)]), ("#1E1B2E", [(69, 51), (60, 54), (66, 57)]), ("#1E1B2E", [(49, 73), (59, 73), (54, 81)])]


def zorro(d, x, y, s):
    k = s / 60.0
    for col, pts in ZORRO:
        d.polygon([(x + (px - 25) * k, y + (py - 25) * k) for px, py in pts], fill=col)


def decorar(img, titulo="", pie="Foxy Bot · /juegos lista"):
    """Marco común para todas las imágenes de juego: fondo, cabecera con título y pie."""
    m, cab, pie_h = 16, 50, 26
    w, h = img.width + 2 * m, img.height + cab + pie_h + m
    base = grad3(w, h, ["#1e1b4b", "#312e81", "#0f172a"]).convert("RGBA")
    d = ImageDraw.Draw(base)
    for i in range(-h, w, 26):
        d.line([i, 0, i + h, h], fill=(255, 255, 255, 9), width=2)
    panel(base, [m - 4, cab + 2, w - m + 4, h - pie_h - 2], 14, fill=(2, 6, 23, 120))
    base.paste(mascara_redonda(img.convert("RGB"), 10), (m, cab + 8), mascara_redonda(img.convert("RGB"), 10))
    zorro(d, 14, 6, 38)
    centrar(d, 62 + ancho_texto(d, titulo, 22) / 2, 25, titulo[:44], "#ffffff", fuente(22), True) if titulo else None
    d.line([14, cab - 2, w - 14, cab - 2], fill=(249, 115, 22, 160), width=2)
    centrar(d, w / 2, h - 14, pie, "#94a3b8", fuente(12, False))
    return base.convert("RGB")


# ---------------------------------------------------------------- marcos (anillos) y fondos de perfil
MARCOS = {
    "oro": ("grad", ["#fde047", "#f59e0b", "#92400e"]), "plata": ("grad", ["#f8fafc", "#94a3b8", "#334155"]),
    "bronce": ("grad", ["#fdba74", "#c2410c", "#7c2d12"]), "neon": ("neon", ["#22d3ee", "#e879f9"]),
    "fuego": ("grad", ["#fef08a", "#f97316", "#b91c1c"]), "hielo": ("grad", ["#e0f2fe", "#38bdf8", "#1e3a8a"]),
    "arcoiris": ("rainbow", []), "esmeralda": ("grad", ["#bbf7d0", "#10b981", "#064e3b"]),
    "rubi": ("grad", ["#fecdd3", "#e11d48", "#4c0519"]), "galaxia": ("stars", ["#c4b5fd", "#6d28d9", "#1e1b4b"]),
}

FONDOS = {
    "defecto": ("#1e1b4b", "#312e81", "puntos"), "bosque": ("#052e16", "#15803d", "hojas"), "noche": ("#020617", "#1e3a8a", "estrellas"),
    "atardecer": ("#4a044e", "#ea580c", "sol"), "oceano": ("#082f49", "#0e7490", "olas"), "cyber": ("#0f0326", "#7e22ce", "rejilla"),
    "sakura": ("#4a044e", "#f472b6", "petalos"), "lava": ("#1c0a00", "#b91c1c", "brasas"), "galaxia": ("#0b0224", "#4c1d95", "estrellas"),
}


def anillo(im, cx, cy, r, ancho, estilo):
    """Dibuja un marco circular alrededor de (cx, cy). estilo: clave de MARCOS o lista de 2 colores."""
    tipo, cols = MARCOS.get(estilo, ("grad", ["#fde047", "#f59e0b", "#92400e"])) if isinstance(estilo, str) else ("grad", list(estilo))
    caja = [cx - r, cy - r, cx + r, cy + r]
    d = ImageDraw.Draw(im)
    if tipo == "rainbow":
        for a in range(0, 360, 2):
            col = tuple(int(x * 255) for x in colorsys.hsv_to_rgb(a / 360, .85, 1))
            d.arc(caja, a, a + 3, fill=col, width=ancho)
        return
    if tipo == "neon":
        for col in cols:
            cap = Image.new("RGBA", im.size, (0, 0, 0, 0))
            ImageDraw.Draw(cap).ellipse([caja[0] - 4, caja[1] - 4, caja[2] + 4, caja[3] + 4], outline=_rgb(col) + (255,), width=ancho)
            glow = cap.filter(ImageFilter.GaussianBlur(7))
            im.paste(glow, (0, 0), glow)
        d.ellipse(caja, outline=_rgb(cols[0]), width=max(3, ancho // 2))
        d.ellipse([caja[0] + 5, caja[1] + 5, caja[2] - 5, caja[3] - 5], outline=_rgb(cols[1]), width=max(2, ancho // 3))
        return
    g = grad3(2 * r + 2, 2 * r + 2, cols)
    m = Image.new("L", g.size, 0)
    md = ImageDraw.Draw(m)
    md.ellipse([0, 0, 2 * r, 2 * r], fill=255)
    md.ellipse([ancho, ancho, 2 * r - ancho, 2 * r - ancho], fill=0)
    im.paste(g, (cx - r, cy - r), m)
    d.ellipse([caja[0] + 1, caja[1] + 1, caja[2] - 1, caja[3] - 1], outline=(255, 255, 255), width=1)
    if tipo == "stars":
        rnd = random.Random(7)
        for _ in range(16):
            a = rnd.random() * 6.283
            x, y = cx + math.cos(a) * (r + 6), cy + math.sin(a) * (r + 6)
            d.polygon([(x, y - 4), (x + 1.4, y - 1.4), (x + 4, y), (x + 1.4, y + 1.4), (x, y + 4), (x - 1.4, y + 1.4), (x - 4, y), (x - 1.4, y - 1.4)], fill="#fef9c3")


def fondo(w, h, clave):
    """Fondo de perfil por clave o por (color1, color2)."""
    c1, c2, patron = FONDOS.get(clave, FONDOS["defecto"]) if isinstance(clave, str) else (clave[0], clave[1], "puntos")
    im = grad3(w, h, [c1, mezcla(c1, c2, .55), c2]).convert("RGBA")
    cap = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    d = ImageDraw.Draw(cap)
    rnd = random.Random(hash(str(clave)) & 0xffff)
    if patron == "estrellas":
        for _ in range(90):
            x, y, s = rnd.randrange(w), rnd.randrange(h), rnd.choice((1, 1, 2, 3))
            d.ellipse([x, y, x + s, y + s], fill=(255, 255, 255, rnd.randrange(80, 230)))
    elif patron == "puntos":
        for x in range(0, w, 30):
            for y in range(0, h, 30):
                d.ellipse([x, y, x + 3, y + 3], fill=(255, 255, 255, 28))
    elif patron == "hojas":
        for _ in range(40):
            x, y = rnd.randrange(w), rnd.randrange(h)
            d.ellipse([x, y, x + rnd.randrange(14, 40), y + rnd.randrange(6, 16)], fill=(134, 239, 172, 30))
    elif patron == "olas":
        for k in range(0, h, 26):
            d.line([(x, k + math.sin(x / 34 + k) * 6) for x in range(0, w, 8)], fill=(125, 211, 252, 40), width=2)
    elif patron == "rejilla":
        for x in range(0, w, 36):
            d.line([x, h // 2, (x - w // 2) * 2 + w // 2, h], fill=(217, 70, 239, 60), width=1)
        for k in range(8):
            y = h // 2 + int((k / 8) ** 2 * h / 2)
            d.line([0, y, w, y], fill=(217, 70, 239, 60), width=1)
    elif patron == "sol":
        d.ellipse([w - 220, h - 180, w - 20, h + 20], fill=(254, 215, 170, 70))
        for k in range(0, h, 22):
            d.line([0, k, w, k], fill=(255, 255, 255, 10), width=1)
    elif patron == "petalos":
        for _ in range(45):
            x, y = rnd.randrange(w), rnd.randrange(h)
            d.ellipse([x, y, x + 12, y + 7], fill=(251, 207, 232, 90))
    elif patron == "brasas":
        for _ in range(70):
            x, y, s = rnd.randrange(w), rnd.randrange(h), rnd.choice((2, 3, 4))
            d.ellipse([x, y, x + s, y + s], fill=(251, 146, 60, rnd.randrange(80, 220)))
    im.alpha_composite(cap)
    return im


# ---------------------------------------------------------------- cartas de póker
_X0, _X1, _Y0, _Y1 = .36, .64, .3, .7
PIPS = {2: [(.5, _Y0), (.5, _Y1)], 3: [(.5, _Y0), (.5, .5), (.5, _Y1)], 4: [(_X0, _Y0), (_X1, _Y0), (_X0, _Y1), (_X1, _Y1)],
        5: [(_X0, _Y0), (_X1, _Y0), (.5, .5), (_X0, _Y1), (_X1, _Y1)], 6: [(_X0, _Y0), (_X1, _Y0), (_X0, .5), (_X1, .5), (_X0, _Y1), (_X1, _Y1)],
        7: [(_X0, _Y0), (_X1, _Y0), (.5, .4), (_X0, .5), (_X1, .5), (_X0, _Y1), (_X1, _Y1)],
        8: [(_X0, _Y0), (_X1, _Y0), (.5, .4), (_X0, .5), (_X1, .5), (.5, .6), (_X0, _Y1), (_X1, _Y1)],
        9: [(_X0, _Y0), (_X1, _Y0), (_X0, .43), (_X1, .43), (.5, .5), (_X0, .57), (_X1, .57), (_X0, _Y1), (_X1, _Y1)],
        10: [(_X0, _Y0), (_X1, _Y0), (.5, .36), (_X0, .43), (_X1, .43), (_X0, .57), (_X1, .57), (.5, .64), (_X0, _Y1), (_X1, _Y1)]}
RANGOS = ["A", "2", "3", "4", "5", "6", "7", "8", "9", "10", "J", "Q", "K"]


def palo(d, s, cx, cy, r, col):
    if s == 2:
        d.polygon([(cx, cy - r), (cx + r * .8, cy), (cx, cy + r), (cx - r * .8, cy)], fill=col)
    elif s == 1:
        d.ellipse([cx - r, cy - r * .9, cx, cy + r * .1], fill=col)
        d.ellipse([cx, cy - r * .9, cx + r, cy + r * .1], fill=col)
        d.polygon([(cx - r, cy - r * .2), (cx + r, cy - r * .2), (cx, cy + r)], fill=col)
    elif s == 0:
        d.polygon([(cx, cy - r), (cx + r, cy + r * .2), (cx - r, cy + r * .2)], fill=col)
        d.ellipse([cx - r, cy - r * .2, cx, cy + r * .6], fill=col)
        d.ellipse([cx, cy - r * .2, cx + r, cy + r * .6], fill=col)
        d.polygon([(cx, cy), (cx + r * .4, cy + r), (cx - r * .4, cy + r)], fill=col)
    else:
        for dx, dy in ((0, -.55), (-.55, .2), (.55, .2)):
            d.ellipse([cx + dx * r - r * .45, cy + dy * r - r * .45, cx + dx * r + r * .45, cy + dy * r + r * .45], fill=col)
        d.polygon([(cx, cy), (cx + r * .35, cy + r), (cx - r * .35, cy + r)], fill=col)


def carta(im, x, y, c, w=60, h=84, boca=True):
    """Carta de póker con sombra, índices en las esquinas y figuras. c=(rango 1-13, palo 0-3)."""
    d = ImageDraw.Draw(im)
    if c is None:
        d.rounded_rectangle([x, y, x + w, y + h], 8, outline="#64748b", width=2)
        return
    d.rounded_rectangle([x + 3, y + 3, x + w + 3, y + h + 3], 8, fill=(0, 0, 0))
    if not boca:
        d.rounded_rectangle([x, y, x + w, y + h], 8, fill="#1d4ed8", outline="#eff6ff", width=3)
        d.rounded_rectangle([x + 6, y + 6, x + w - 6, y + h - 6], 5, outline="#93c5fd", width=2)
        for k in range(1, 6):
            d.line([x + 6, y + 6 + k * (h - 12) // 6, x + w - 6, y + 6 + k * (h - 12) // 6], fill="#2563eb", width=1)
        zorro(d, x + w / 2 - w * .26, y + h / 2 - w * .26, w * .52)
        return
    r, s = c
    col = "#c81e1e" if s in (1, 2) else "#111827"
    d.rounded_rectangle([x, y, x + w, y + h], 8, fill="#fffbeb", outline="#1f2937", width=2)
    fz = max(12, int(w * .24))
    d.text((x + 5, y + 2), RANGOS[r - 1], fill=col, font=fuente(fz))
    palo(d, s, x + 5 + fz * .35, y + fz + 11, w * .075, col)
    cap = Image.new("RGBA", (int(w), int(h)), (0, 0, 0, 0))
    cd = ImageDraw.Draw(cap)
    cd.text((5, 2), RANGOS[r - 1], fill=col, font=fuente(fz))
    palo(cd, s, 5 + fz * .35, fz + 11, w * .075, col)
    cap = cap.rotate(180)
    im.paste(cap, (int(x), int(y)), cap)
    if r == 1:
        palo(d, s, x + w / 2, y + h / 2, w * .3, col)
    elif r > 10:
        d.rounded_rectangle([x + w * .22, y + h * .2, x + w * .78, y + h * .8], 6, fill=mezcla("#fde68a", col, .15), outline=col, width=2)
        centrar(d, x + w / 2, y + h / 2 - 2, RANGOS[r - 1], col, fuente(int(w * .5)))
        palo(d, s, x + w * .5, y + h * .72, w * .08, col)
    else:
        for px, py in PIPS[r]:
            palo(d, s, x + px * w, y + py * h, w * .1, col)


def carta_peque(im, x, y, c, w=60, h=84, boca=True):
    carta(im, x, y, c, w, h, boca)


# ---------------------------------------------------------------- insignias
def _estrella(d, cx, cy, r, col):
    pts = [(cx + (r if k % 2 == 0 else r * .45) * math.sin(k * math.pi / 5), cy - (r if k % 2 == 0 else r * .45) * math.cos(k * math.pi / 5)) for k in range(10)]
    d.polygon(pts, fill=col)


def _simbolo(d, tipo, cx, cy, r, col):
    if tipo == "estrella":
        _estrella(d, cx, cy, r, col)
    elif tipo == "corona":
        d.polygon([(cx - r, cy + r * .6), (cx - r, cy - r * .4), (cx - r * .5, cy + r * .1), (cx, cy - r * .8), (cx + r * .5, cy + r * .1), (cx + r, cy - r * .4), (cx + r, cy + r * .6)], fill=col)
    elif tipo == "moneda":
        d.ellipse([cx - r, cy - r, cx + r, cy + r], outline=col, width=3)
        centrar(d, cx, cy, "$", col, fuente(int(r * 1.3)))
    elif tipo == "llama":
        d.polygon([(cx, cy - r), (cx + r * .7, cy + r * .1), (cx + r * .4, cy + r), (cx - r * .4, cy + r), (cx - r * .7, cy + r * .1), (cx - r * .2, cy - r * .2)], fill=col)
    elif tipo == "dado":
        d.rounded_rectangle([cx - r * .8, cy - r * .8, cx + r * .8, cy + r * .8], 4, outline=col, width=3)
        for px, py in ((-.35, -.35), (.35, .35), (0, 0), (-.35, .35), (.35, -.35)):
            d.ellipse([cx + px * r * 1.2 - 2, cy + py * r * 1.2 - 2, cx + px * r * 1.2 + 2, cy + py * r * 1.2 + 2], fill=col)
    elif tipo == "copa":
        d.polygon([(cx - r * .8, cy - r * .8), (cx + r * .8, cy - r * .8), (cx + r * .5, cy + r * .1), (cx - r * .5, cy + r * .1)], fill=col)
        d.rectangle([cx - r * .12, cy + r * .1, cx + r * .12, cy + r * .6], fill=col)
        d.rectangle([cx - r * .5, cy + r * .6, cx + r * .5, cy + r * .85], fill=col)
    elif tipo == "rayo":
        d.polygon([(cx + r * .2, cy - r), (cx - r * .6, cy + r * .1), (cx - r * .05, cy + r * .1), (cx - r * .25, cy + r), (cx + r * .6, cy - r * .15), (cx + r * .05, cy - r * .15)], fill=col)
    else:
        d.polygon([(cx, cy - r), (cx + r * .9, cy - r * .1), (cx, cy + r), (cx - r * .9, cy - r * .1)], fill=col)


INSIGNIAS = [  # nombre, condición, color, símbolo
    ("Primera victoria", lambda u, p: u["ganadas"] >= 1, "#fbbf24", "estrella"),
    ("Veterano · 50 victorias", lambda u, p: u["ganadas"] >= 50, "#60a5fa", "copa"),
    ("Leyenda · 250 victorias", lambda u, p: u["ganadas"] >= 250, "#f472b6", "corona"),
    ("Millonario", lambda u, p: u["m"] >= 100000, "#34d399", "moneda"),
    ("Nivel 10", lambda u, p: p["nivel"] >= 10, "#a78bfa", "rayo"),
    ("Racha de 7 días", lambda u, p: u["racha"] >= 7, "#fb923c", "llama"),
    ("Apostador · 50 apuestas", lambda u, p: u["casino"] >= 50, "#f87171", "dado"),
    ("Multijuego · 8 juegos", lambda u, p: len(u.get("juegos", {})) >= 8, "#2dd4bf", "diamante"),
]


def insignia(im, cx, cy, r, color, tipo, activa=True):
    d = ImageDraw.Draw(im)
    if activa:
        cap = Image.new("RGBA", im.size, (0, 0, 0, 0))
        ImageDraw.Draw(cap).ellipse([cx - r - 3, cy - r - 3, cx + r + 3, cy + r + 3], fill=_rgb(color) + (150,))
        glow = cap.filter(ImageFilter.GaussianBlur(6))
        im.paste(glow, (0, 0), glow)
    d.ellipse([cx - r, cy - r, cx + r, cy + r], fill="#1e293b" if activa else "#0f172a", outline=color if activa else "#334155", width=3)
    _simbolo(d, tipo, cx, cy, r * .5, color if activa else "#334155")


# ---------------------------------------------------------------- perfil
def nombre_mixto(im, cx, cy, t, tam, color="#ffffff", sombra=True):
    """Texto centrado que dibuja los emojis a color (Noto Color Emoji si el sistema lo tiene)."""
    d = ImageDraw.Draw(im)
    f = fuente(tam)
    piezas = []
    for ch in t:
        em = _emoji(ch, int(tam * 1.15)) if ord(ch) >= 0x1F000 else None
        piezas.append(("e", em) if em is not None else ("t", ch))
    total = sum(v.width if k == "e" else ancho_texto(d, v, tam) for k, v in piezas)
    x, y = cx - total / 2, cy - tam * .6
    for k, v in piezas:
        if k == "e":
            im.paste(v, (int(x), int(y)), v)
            x += v.width
        else:
            if sombra:
                d.text((x + 2, y + 2), v, font=f, fill=(0, 0, 0))
            d.text((x, y), v, font=f, fill=color)
            x += ancho_texto(d, v, tam)


def perfil(nombre, u, p, avatar=None, rol=("Miembro", "#94a3b8"), moneda="Foxcoins", estado=None):
    """Tarjeta de perfil 900x560. p: dict con nivel, frac, xp_txt, pos, wr, desde, marco, fondo, titulo, top_juegos."""
    W, H = 900, 560
    im = fondo(W, H, p["fondo"])
    d = ImageDraw.Draw(im)
    panel(im, [24, 24, 300, H - 24], 20)
    panel(im, [320, 24, W - 24, 150], 20)
    panel(im, [320, 166, W - 24, 330], 20)
    panel(im, [320, 346, W - 24, H - 24], 20)
    d = ImageDraw.Draw(im)
    # avatar con marco
    cx, cy, r = 162, 150, 88
    if avatar is not None:
        av = avatar.convert("RGBA").resize((2 * r, 2 * r), Image.LANCZOS)
        m = Image.new("L", av.size, 0)
        ImageDraw.Draw(m).ellipse([0, 0, 2 * r - 1, 2 * r - 1], fill=255)
        im.paste(av, (cx - r, cy - r), m)
    else:
        d.ellipse([cx - r, cy - r, cx + r, cy + r], fill="#f97316")
        centrar(d, cx, cy, (nombre[:1] or "?").upper(), "white", fuente(90))
    anillo(im, cx, cy, r + 10, 12, p["marco"] or "defecto_marco") if p["marco"] else d.ellipse([cx - r - 4, cy - r - 4, cx + r + 4, cy + r + 4], outline="#64748b", width=4)
    d = ImageDraw.Draw(im)
    # insignia de nivel
    d.ellipse([cx + 48, cy + 56, cx + 108, cy + 116], fill="#1e1b4b", outline="#fbbf24", width=4)
    centrar(d, cx + 78, cy + 80, str(p["nivel"]), "#fde68a", fuente(28))
    centrar(d, cx + 78, cy + 103, "NIVEL", "#fbbf24", fuente(9))
    # nombre, rol y título
    nombre_mixto(im, 162, 278, nombre[:16], 30, "#ffffff")
    rc = rol[1]
    tw = ancho_texto(d, rol[0][:18], 16) + 34
    d.rounded_rectangle([162 - tw / 2, 305, 162 + tw / 2, 335], 15, fill=_rgb(rc) + (50,) if False else mezcla(rc, "#0f172a", .65), outline=rc, width=2)
    d.ellipse([162 - tw / 2 + 9, 314, 162 - tw / 2 + 21, 326], fill=rc)
    d.text((162 - tw / 2 + 28, 311), rol[0][:18], fill="#f8fafc", font=fuente(16))
    titulo = p["titulo"] or "Sin título"
    tw = ancho_texto(d, titulo, 15) + 28
    d.rounded_rectangle([162 - tw / 2, 346, 162 + tw / 2, 374], 14, fill="#422006", outline="#fbbf24", width=2)
    nombre_mixto(im, 162, 360, titulo[:22], 15, "#fde68a", False)
    if estado:
        d.ellipse([50, 44, 62, 56], fill=estado[1])
        d.text((70, 37), estado[0], fill="#e2e8f0", font=fuente(14, False))
    # saldo
    d.text((50, 400), "SALDO", fill="#94a3b8", font=fuente(13))
    d.text((50, 420), f"{u['m']:,}".replace(",", "."), fill="#fdba74", font=fuente(38))
    d.text((50, 468), moneda, fill="#fb923c", font=fuente(16))
    d.text((50, 500), f"Miembro desde {p['desde']}", fill="#94a3b8", font=fuente(13, False))
    # cabecera derecha: ranking y barra de XP
    d.text((344, 40), f"#{p['pos']}", fill="#fbbf24", font=fuente(46))
    d.text((344, 98), "en el ranking del servidor", fill="#cbd5e1", font=fuente(14, False))
    d.text((580, 44), f"XP  {p['xp_txt']}", fill="#e0e7ff", font=fuente(17))
    d.rounded_rectangle([580, 78, W - 50, 104], 13, fill="#1e293b", outline="#475569", width=2)
    ancho = max(14, int((W - 50 - 580) * min(1, p["frac"])))
    d.rounded_rectangle([580, 78, 580 + ancho, 104], 13, fill="#818cf8")
    d.rounded_rectangle([580, 78, 580 + ancho, 90], 8, fill="#a5b4fc")
    d.text((580, 114), f"Siguiente nivel: {p['nivel'] + 1}", fill="#94a3b8", font=fuente(13, False))
    # estadísticas
    stats = [("Victorias", str(u["ganadas"]), "#4ade80"), ("Partidas", str(u["jugadas"]), "#60a5fa"), ("% victorias", f"{p['wr']}%", "#fbbf24"),
             ("Racha diaria", str(u["racha"]), "#fb923c"), ("Apuestas", str(u["casino"]), "#f87171"), ("Objetos", str(p["objetos"]), "#c084fc")]
    for i, (n, v, c) in enumerate(stats):
        x, y = 342 + (i % 3) * 180, 182 + (i // 3) * 76
        d.rounded_rectangle([x, y, x + 166, y + 64], 12, fill="#0f172a", outline=mezcla(c, "#0f172a", .5), width=2)
        d.text((x + 14, y + 8), n.upper(), fill="#94a3b8", font=fuente(11))
        d.text((x + 14, y + 26), v, fill=c, font=fuente(26))
    # juegos favoritos
    d.text((344, 358), "JUEGOS FAVORITOS", fill="#94a3b8", font=fuente(12))
    top = p["top_juegos"][:3]
    mx = max([v for _, v in top] + [1])
    for i, (n, v) in enumerate(top):
        y = 380 + i * 26
        d.text((344, y), n[:14], fill="#e2e8f0", font=fuente(14))
        d.rounded_rectangle([470, y + 3, 640, y + 17], 7, fill="#1e293b")
        d.rounded_rectangle([470, y + 3, 470 + max(10, int(170 * v / mx)), y + 17], 7, fill=("#fbbf24", "#94a3b8", "#fb923c")[i])
        d.text((648, y), str(v), fill="#cbd5e1", font=fuente(13))
    if not top:
        d.text((344, 390), "Aún no hay victorias. ¡A jugar!", fill="#64748b", font=fuente(14, False))
    # insignias
    d.text((700, 358), "INSIGNIAS", fill="#94a3b8", font=fuente(12))
    for i, (nombre_i, cond, col, simb) in enumerate(INSIGNIAS):
        insignia(im, 714 + (i % 4) * 44, 398 + (i // 4) * 48, 18, col, simb, cond(u, p))
    d = ImageDraw.Draw(im)
    d.text((344, H - 62), "Foxy Bot", fill="#fb923c", font=fuente(16))
    d.text((344, H - 42), "/perfil · /tienda · /equipar", fill="#64748b", font=fuente(12, False))
    zorro(d, W - 90, H - 78, 50)
    return im.convert("RGB")


# ---------------------------------------------------------------- tienda
def tienda(cat, items, moneda="🦊", gid_nombre="Foxcoins"):
    """Escaparate: cuadrícula con la vista previa de cada objeto de la categoría."""
    n = max(1, len(items))
    cols = 3
    filas = (n + cols - 1) // cols
    W, H = 20 + cols * 250, 70 + filas * 190
    im = grad3(W, H, ["#1e1b4b", "#312e81", "#0f172a"]).convert("RGBA")
    d = ImageDraw.Draw(im)
    d.text((24, 16), {"consumibles": "🧪 Consumibles", "titulos": "Títulos", "marcos": "Marcos de perfil", "fondos": "Fondos de perfil", "servidor": "Del servidor", "estilos": "Estilos completos", "titulos": "Títulos"}.get(cat, cat).replace("🧪 ", ""), fill="#ffffff", font=fuente(30))
    for i, (k, it) in enumerate(items):
        x, y = 14 + (i % cols) * 250, 64 + (i // cols) * 190
        panel(im, [x, y, x + 236, y + 176], 16, fill=(15, 23, 42, 220))
        d = ImageDraw.Draw(im)
        cx, cy = x + 118, y + 62
        t = it.get("tipo") or ("titulo" if "titulo" in it else "marco" if it.get("marco") else "fondo" if it.get("fondo") else "obj")
        if t == "marco":
            r = 30
            d.ellipse([cx - r + 6, cy - r + 6, cx + r - 6, cy + r - 6], fill="#334155")
            anillo(im, cx, cy, r, 9, it.get("marco") if isinstance(it.get("marco"), str) else [it.get("c1", "#fbbf24"), it.get("c2", "#b45309")])
        elif t == "fondo":
            f = fondo(120, 70, it.get("fondo") if isinstance(it.get("fondo"), str) else (it.get("c1", "#1e1b4b"), it.get("c2", "#7e22ce")))
            im.paste(mascara_redonda(f.convert("RGB"), 10), (cx - 60, cy - 35), mascara_redonda(f.convert("RGB"), 10))
        elif t == "titulo":
            txt = it.get("titulo") or it.get("txt") or it["n"]
            tw = ancho_texto(d, txt, 16) + 30
            d.rounded_rectangle([cx - tw / 2, cy - 16, cx + tw / 2, cy + 16], 16, fill="#422006", outline="#fbbf24", width=2)
            centrar(d, cx, cy, txt[:22], "#fde68a", fuente(16))
        else:
            em = it["n"].split(" ")[0]
            icono = _emoji(em, 64)
            if icono:
                im.paste(icono, (cx - 32, cy - 30), icono)
            else:
                d.ellipse([cx - 28, cy - 28, cx + 28, cy + 28], fill="#f97316")
        d = ImageDraw.Draw(im)
        nombre = it["n"] if t != "obj" else " ".join(it["n"].split(" ")[1:])
        centrar(d, x + 118, y + 112, nombre[:24], "#f8fafc", fuente(15))
        centrar(d, x + 118, y + 138, f"{it['p']:,}".replace(",", ".") + f" {gid_nombre}"[:14], "#fdba74", fuente(17))
        d.text((x + 12, y + 8), str(i + 1), fill="#64748b", font=fuente(13))
    return im.convert("RGB")


_EMO = {}


def _emoji(ch, tam):
    k = (ch, tam)
    if k not in _EMO:
        try:
            f = ImageFont.truetype("/system/fonts/NotoColorEmoji.ttf", 109)
            im = Image.new("RGBA", (136, 128), (0, 0, 0, 0))
            ImageDraw.Draw(im).text((0, 0), ch, font=f, embedded_color=True)
            _EMO[k] = im.resize((tam, int(tam * 128 / 136)), Image.LANCZOS)
        except Exception:
            _EMO[k] = None
    return _EMO[k]


# ---------------------------------------------------------------- ranking
def ranking(filas, titulo="Ranking de Foxy"):
    """filas: lista de (nombre, saldo, nivel, marco). Podio con los 3 primeros y lista del 4 al 10."""
    W, H = 860, 600
    im = fondo(W, H, "noche")
    d = ImageDraw.Draw(im)
    centrar(d, W / 2, 40, titulo, "#ffffff", fuente(34), True)
    pos = [(0, 430, 214, "#fbbf24", 170), (1, 215, 254, "#cbd5e1", 130), (2, 645, 284, "#fb923c", 100)]   # puesto, cx, parte alta, color, alto
    for idx, cx, top, col, alto in pos:
        if idx >= len(filas):
            continue
        n, m, lv, marco = filas[idx]
        d.rounded_rectangle([cx - 90, top, cx + 90, top + alto], 12, fill=mezcla(col, "#0f172a", .55), outline=col, width=3)
        centrar(d, cx, top + 26, f"#{idx + 1}", col, fuente(34))
        centrar(d, cx, top + 62, f"{m:,}".replace(",", "."), "#fdba74", fuente(19))
        centrar(d, cx, top + 86, f"Nivel {lv}", "#94a3b8", fuente(14))
        d.ellipse([cx - 38, top - 90, cx + 38, top - 14], fill="#1e293b")
        centrar(d, cx, top - 52, (n[:1] or "?").upper(), "white", fuente(38))
        anillo(im, cx, top - 52, 40, 6, marco or ["#cbd5e1", "#475569"])
        d = ImageDraw.Draw(im)
        centrar(d, cx, top - 108, n[:14], "#f8fafc", fuente(19))
    for i, (n, m, lv, marco) in enumerate(filas[3:10]):
        y = 400 + (i // 2) * 46
        x = 40 + (i % 2) * 415
        d.rounded_rectangle([x, y, x + 400, y + 38], 10, fill="#0f172a", outline="#334155", width=2)
        d.text((x + 12, y + 8), f"#{i + 4}", fill="#94a3b8", font=fuente(17))
        d.text((x + 60, y + 8), n[:14], fill="#e2e8f0", font=fuente(17))
        d.text((x + 250, y + 8), f"{m:,}".replace(",", "."), fill="#fdba74", font=fuente(17))
    return im.convert("RGB")


# ---------------------------------------------------------------- casino: tragaperras y ruleta
def _simbolo_slot(im, s, cx, cy):
    d = ImageDraw.Draw(im)
    if s == "🍒":
        for dx in (-17, 17):
            d.line([cx + dx, cy - 2, cx + 2, cy - 36], fill="#15803d", width=4)
            d.ellipse([cx + dx - 18, cy - 2, cx + dx + 18, cy + 34], fill="#dc2626", outline="#7f1d1d", width=2)
            d.ellipse([cx + dx - 9, cy + 4, cx + dx - 2, cy + 12], fill="#fecaca")
        d.ellipse([cx - 4, cy - 44, cx + 22, cy - 30], fill="#22c55e")
    elif s == "🍋":
        d.ellipse([cx - 40, cy - 26, cx + 40, cy + 26], fill="#fde047", outline="#ca8a04", width=3)
        d.polygon([(cx - 40, cy), (cx - 50, cy - 6), (cx - 50, cy + 6)], fill="#fde047")
        d.polygon([(cx + 40, cy), (cx + 50, cy - 6), (cx + 50, cy + 6)], fill="#fde047")
        d.arc([cx - 28, cy - 16, cx + 10, cy + 12], 200, 330, fill="#fef9c3", width=4)
    elif s == "🔔":
        d.polygon([(cx - 34, cy + 28), (cx - 22, cy - 22), (cx, cy - 40), (cx + 22, cy - 22), (cx + 34, cy + 28)], fill="#f59e0b", outline="#92400e")
        d.rectangle([cx - 38, cy + 26, cx + 38, cy + 34], fill="#d97706")
        d.ellipse([cx - 9, cy + 32, cx + 9, cy + 48], fill="#b45309")
        d.polygon([(cx - 14, cy - 18), (cx - 8, cy - 18), (cx - 16, cy + 18), (cx - 22, cy + 18)], fill="#fde68a")
    elif s == "⭐":
        _estrella(d, cx, cy, 42, "#eab308")
        _estrella(d, cx, cy, 30, "#fde047")
    elif s == "💎":
        d.polygon([(cx - 36, cy - 12), (cx - 18, cy - 38), (cx + 18, cy - 38), (cx + 36, cy - 12), (cx, cy + 40)], fill="#22d3ee", outline="#0e7490")
        d.polygon([(cx - 36, cy - 12), (cx + 36, cy - 12), (cx, cy + 40)], fill="#06b6d4")
        d.polygon([(cx - 18, cy - 38), (cx - 8, cy - 12), (cx, cy - 38)], fill="#a5f3fc")
    else:
        f = fuente(86)
        for ox, oy in ((-3, 3), (3, 3), (0, 5)):
            d.text((cx + ox, cy + oy), "7", fill="#450a0a", font=f, anchor="mm")
        d.text((cx, cy), "7", fill="#ef4444", font=f, anchor="mm")
        d.text((cx - 2, cy - 2), "7", fill="#fca5a5", font=f, anchor="mm")


def tragaperras(simbolos, gano):
    W, H = 460, 240
    im = grad(W, H, "#7f1d1d", "#450a0a").convert("RGBA")
    d = ImageDraw.Draw(im)
    for i in range(14):
        x = 20 + i * 31
        for y in (10, H - 18):
            d.ellipse([x, y, x + 10, y + 10], fill="#fde047" if (i + (y > 50)) % 2 else "#f97316")
    d.rounded_rectangle([6, 6, W - 6, H - 6], 20, outline="#facc15", width=5)
    for i, s in enumerate(simbolos):
        x = 28 + i * 140
        ventana = grad(124, 170, "#fffbeb", "#e2e8f0").convert("RGBA")
        im.paste(mascara_redonda(ventana.convert("RGB"), 14), (x, 36), mascara_redonda(ventana.convert("RGB"), 14))
        d = ImageDraw.Draw(im)
        d.rounded_rectangle([x, 36, x + 124, 206], 14, outline="#78350f", width=4)
        d.rectangle([x + 4, 36, x + 120, 52], fill=(0, 0, 0, 40))
        d.rectangle([x + 4, 190, x + 120, 206], fill=(0, 0, 0, 40))
        _simbolo_slot(im, s, x + 62, 121)
    d = ImageDraw.Draw(im)
    d.line([20, 121, W - 20, 121], fill="#ef4444" if not gano else "#4ade80", width=3)
    if gano:
        d.rounded_rectangle([6, 6, W - 6, H - 6], 20, outline="#4ade80", width=7)
    return im.convert("RGB")


RUEDA = [0, 32, 15, 19, 4, 21, 2, 25, 17, 34, 6, 27, 13, 36, 11, 30, 8, 23, 10, 5, 24, 16, 33, 1, 20, 14, 31, 9, 22, 18, 29, 7, 28, 12, 35, 3, 26]
ROJOS = {1, 3, 5, 7, 9, 12, 14, 16, 18, 19, 21, 23, 25, 27, 30, 32, 34, 36}


def ruleta(n):
    S = 400
    im = grad(S, S, "#064e3b", "#022c22").convert("RGBA")
    d = ImageDraw.Draw(im)
    c = S // 2
    d.ellipse([10, 10, S - 10, S - 10], fill="#78350f", outline="#fbbf24", width=5)
    k = 360 / 37
    for i, num in enumerate(RUEDA):
        a0 = -90 + i * k - k / 2
        col = "#16a34a" if num == 0 else ("#dc2626" if num in ROJOS else "#111827")
        d.pieslice([30, 30, S - 30, S - 30], a0, a0 + k, fill=col, outline="#fde68a", width=1)
    d.ellipse([108, 108, S - 108, S - 108], fill="#451a03", outline="#fbbf24", width=4)
    for i, num in enumerate(RUEDA):
        a = math.radians(-90 + i * k)
        tx, ty = c + math.cos(a) * 138, c + math.sin(a) * 138
        centrar(d, tx, ty, str(num), "white", fuente(14))
    d.ellipse([c - 36, c - 36, c + 36, c + 36], fill="#b45309", outline="#fde68a", width=3)
    d.line([c - 24, c, c + 24, c], fill="#fde68a", width=3)
    d.line([c, c - 24, c, c + 24], fill="#fde68a", width=3)
    i = RUEDA.index(n)
    a = math.radians(-90 + i * k)
    bx, by = c + math.cos(a) * 163, c + math.sin(a) * 163
    d.ellipse([bx - 11, by - 11, bx + 11, by + 11], fill="#f8fafc", outline="#475569", width=2)
    d.ellipse([bx - 5, by - 7, bx - 1, by - 2], fill="#ffffff")
    d.polygon([(c + math.cos(a) * 198, c + math.sin(a) * 198)] + [(c + math.cos(a + o) * 178, c + math.sin(a + o) * 178) for o in (-.07, .07)], fill="#fbbf24")
    return im.convert("RGB")


def crash(historial, punto, explotado, mult):
    """Gráfica del multiplicador: curva creciente y cohete o explosión."""
    W, H = 460, 240
    im = grad(W, H, "#0f172a", "#1e1b4b").convert("RGBA")
    d = ImageDraw.Draw(im)
    for k in range(1, 5):
        d.line([30, H - 30 - k * 44, W - 14, H - 30 - k * 44], fill=(255, 255, 255, 25), width=1)
    mx = max(2.0, mult * 1.15)
    pts = []
    for i, m in enumerate(historial + [mult]):
        x = 30 + (W - 50) * i / max(1, len(historial))
        y = H - 30 - (H - 60) * (m - 1) / (mx - 1)
        pts.append((x, y))
    if len(pts) > 1:
        d.line(pts, fill="#ef4444" if explotado else "#4ade80", width=5)
    x, y = pts[-1]
    if explotado:
        for r_, col in ((26, "#fde047"), (17, "#f97316"), (8, "#ef4444")):
            _estrella(d, x, y, r_, col)
    else:
        d.polygon([(x + 16, y - 8), (x - 6, y - 14), (x - 6, y + 2)], fill="#f8fafc")
        d.polygon([(x - 6, y - 14), (x - 18, y - 4), (x - 6, y - 4)], fill="#f97316")
    centrar(d, W / 2, 38, f"x{mult:.2f}", "#fca5a5" if explotado else "#bbf7d0", fuente(44), True)
    return im.convert("RGB")
''',
    'economia': r'''"""Foxy Bot — economía: monedas, tienda, casino, perfil y configuración por servidor."""
import asyncio
import copy
import io
import json
import os
import random
import time
from typing import Optional

import discord
from discord import app_commands

import arte

try:
    from PIL import Image, ImageDraw, ImageFont
except Exception:
    Image = ImageDraw = ImageFont = None

DATA_DIR = os.environ.get("DATA_DIR", os.path.dirname(os.path.abspath(__file__)))
ARCHIVO = os.path.join(DATA_DIR, "foxy_economia.json")
MONEDA = "🦊"
NOMBRE = "Foxcoins"
NARANJA = discord.Color.orange()
MULT_NIV = {"normal": 1, "dificil": 2, "extremo": 3}

CFG_DEF = {
    "casino": None, "tienda": None, "juegos": None, "anuncios": None, "logs": None,
    "recompensas": True, "mult": 1.0,
    "moneda": "🦊", "nombre": "Foxcoins", "saldo_inicial": 100,
    "diario_base": 150, "diario_racha": 25, "diario_horas": 20, "impuesto": 5,
    "min_apuesta": 10, "max_apuesta": 5000, "cooldown": 2, "casino_activo": True, "tienda_activa": True,
    "pareja": 1.3, "color": "f97316",
    "canales_juego": {}, "juegos_off": [], "recompensas_juego": {}, "precios": {}, "items_off": [],
    "custom": {}, "evento_mult": 1.0, "evento_hasta": 0, "bloqueados": [], "logros": [], "roles_admin": [], "fuente": "sans",
}

JUEGOS = ["ajedrez", "domino", "ahorcado", "wordle", "uno", "quien", "solitario", "tresenraya", "conecta4",
          "memoria", "trivia", "blackjack", "mastermind", "mayormenor", "buscaminas"]

ITEMS = {
    "booster": {"n": "⚡ Doble recompensa (30 min)", "p": 300, "d": "Duplica las monedas que ganes jugando durante 30 minutos."},
    "cofre": {"n": "🎁 Cofre sorpresa", "p": 150, "d": "Ábrelo con /usar para ganar entre 50 y 400 monedas."},
    "pista": {"n": "💡 Pista de Wordle", "p": 120, "d": "Revela una letra de tu Wordle con /wordle pista."},
    "escudo": {"n": "🛡️ Escudo del casino", "p": 400, "d": "Si pierdes una apuesta del casino, te la devuelve (se gasta solo)."},
    "titulo_zorro": {"n": "🦊 Título «Zorro Astuto»", "p": 800, "d": "Se muestra en tu perfil.", "titulo": "Zorro Astuto"},
    "titulo_rey": {"n": "👑 Título «Rey del Casino»", "p": 3000, "d": "Se muestra en tu perfil.", "titulo": "Rey del Casino"},
    "titulo_leyenda": {"n": "🌟 Título «Leyenda de Foxy»", "p": 8000, "d": "El título más raro.", "titulo": "Leyenda de Foxy"},
    "marco_oro": {"n": "🖼️ Marco dorado", "p": 1500, "d": "Tu tarjeta de perfil con borde de oro.", "marco": True},
}

for _k in arte.MARCOS:
    ITEMS[f"marco_{_k}"] = {"n": f"🖼️ Marco {_k}", "p": 1200, "d": f"Marco de perfil «{_k}».", "tipo": "marco", "marco": _k}
for _k in arte.FONDOS:
    if _k != "defecto":
        ITEMS[f"fondo_{_k}"] = {"n": f"🌄 Fondo {_k}", "p": 900, "d": f"Fondo de perfil «{_k}».", "tipo": "fondo", "fondo": _k}
ITEMS.update({
    "estilo_neon": {"n": "✨ Estilo Neón", "p": 2500, "d": "Fondo y marco neón a juego.", "tipo": "estilo",
                    "c1": "#0f172a", "c2": "#7e22ce", "c3": "#22d3ee", "c4": "#e879f9"},
    "estilo_fuego": {"n": "🔥 Estilo Fuego", "p": 2500, "d": "Fondo de brasas con marco de fuego.", "tipo": "estilo",
                     "c1": "#1c0a00", "c2": "#b91c1c", "c3": "#fef08a", "c4": "#b91c1c"},
    "estilo_hielo": {"n": "❄️ Estilo Hielo", "p": 2500, "d": "Fondo polar con marco de hielo.", "tipo": "estilo",
                     "c1": "#082f49", "c2": "#0e7490", "c3": "#e0f2fe", "c4": "#1e3a8a"},
})

_datos = None


def _cargar():
    global _datos
    if _datos is None:
        try:
            with open(ARCHIVO, encoding="utf-8") as f:
                _datos = json.load(f)
        except Exception:
            _datos = {"g": {}}
    return _datos


def guardar():
    try:
        tmp = ARCHIVO + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(_cargar(), f, ensure_ascii=False)
        os.replace(tmp, ARCHIVO)
    except Exception:
        pass


def srv(gid):
    s = _cargar()["g"].setdefault(str(gid), {"cfg": {}, "u": {}})
    for k, v in CFG_DEF.items():
        s["cfg"].setdefault(k, copy.deepcopy(v))
    return s


def glob():
    g = _cargar().setdefault("global", {})
    for k, v in {"web": "", "soporte": "", "novedades": "", "estados": []}.items():
        g.setdefault(k, copy.deepcopy(v))
    return g


def mo(gid):
    return cfg(gid)["moneda"] if gid else MONEDA


def nm(gid):
    return cfg(gid)["nombre"] if gid else NOMBRE


def color(gid):
    try:
        return discord.Color(int(cfg(gid)["color"], 16))
    except Exception:
        return NARANJA


def todos_items(gid):
    """Objetos de la tienda: los de fábrica (con sus precios editados) + los creados por el servidor."""
    c = cfg(gid)
    out = {}
    for k, v in ITEMS.items():
        if k not in c["items_off"]:
            out[k] = dict(v, p=c["precios"].get(k, v["p"]))
    for k, v in c["custom"].items():
        out[k] = dict(v, p=c["precios"].get(k, v["p"]))
    return out


def info_item(gid, k):
    return todos_items(gid).get(k) or ITEMS.get(k) or cfg(gid)["custom"].get(k)


def cfg(gid):
    return srv(gid)["cfg"]


def usr(gid, uid):
    u = srv(gid)["u"].setdefault(str(uid), {})
    nuevo = "m" not in u
    for k, v in {"m": cfg(gid)["saldo_inicial"], "xp": 0, "ult": 0, "racha": 0, "inv": {}, "tit": None, "marco": False, "boost": 0,
                 "jugadas": 0, "ganadas": 0, "casino": 0, "wd": "", "lg": [], "juegos": {}, "eq": {}}.items():
        u.setdefault(k, v if not isinstance(v, dict) else {})
    return u


def nivel_de(xp):
    return int((xp / 60) ** 0.5) + 1


def saldo(gid, uid):
    return usr(gid, uid)["m"]


def fmt(n):
    return f"{int(n):,}".replace(",", ".")


async def canal_ok(inter, tipo, juego=None):
    """True si el comando puede usarse aquí según la configuración del servidor."""
    if inter.guild_id is None:
        return True
    c = cfg(inter.guild_id)

    async def no(msg):
        await inter.response.send_message(msg, ephemeral=True)
        return False

    if inter.user.id in c["bloqueados"]:
        return await no("🚫 Un administrador te bloqueó de la economía y los juegos de Foxy.")
    if tipo == "casino" and not c["casino_activo"]:
        return await no("🎰 El casino está cerrado en este servidor.")
    if tipo == "tienda" and not c["tienda_activa"]:
        return await no("🛒 La tienda está cerrada en este servidor.")
    if juego and juego in c["juegos_off"]:
        return await no(f"⛔ **{juego}** está desactivado en este servidor.")
    ch = (c["canales_juego"].get(juego) if juego else None) or c.get(tipo)
    if ch and inter.channel_id != ch and getattr(inter.channel, "parent_id", None) != ch:
        return await no(f"{mo(inter.guild_id)} Este comando solo se usa en <#{ch}>.")
    return True


DESC_LOGRO = {"victorias": "victorias totales", "partidas": "partidas jugadas", "nivel": "nivel", "saldo": "saldo",
              "racha": "racha diaria", "apuestas": "apuestas en el casino", "juego": "victorias"}


def describir_logro(l):
    txt = f"{DESC_LOGRO.get(l['tipo'], l['tipo'])} ≥ {fmt(l['meta'])}"
    if l.get("juego"):
        txt += f" en {l['juego']}"
    return txt


def revisar_logros(gid, uid):
    """Da los logros que ya se cumplen y devuelve el texto para avisar."""
    c, u, out = cfg(gid), usr(gid, uid), []
    for l in c["logros"]:
        if l["id"] in u["lg"]:
            continue
        t = l["tipo"]
        if t == "nivel":
            val = nivel_de(u["xp"])
        elif t == "juego":
            val = u["juegos"].get(l.get("juego") or "", 0)
        else:
            val = u[{"victorias": "ganadas", "partidas": "jugadas", "saldo": "m", "racha": "racha", "apuestas": "casino"}[t]]
        if val >= l["meta"]:
            u["lg"].append(l["id"])
            u["m"] += l["premio"]
            out.append(f"🏅 Logro **{l['nombre']}** · +{fmt(l['premio'])} {mo(gid)}")
    return "\n".join(out)


CATS = {"obj": "consumibles", "servidor": "servidor", "marco": "marcos", "fondo": "fondos", "titulo": "titulos", "estilo": "estilos"}


def tipo_de(it):
    if it.get("rol"):
        return "servidor"
    if it.get("tipo"):
        return it["tipo"]
    if "titulo" in it:
        return "titulo"
    if it.get("marco") is True:
        return "marco"
    return "obj"


def cosmetico_ok(it):
    return tipo_de(it) in ("marco", "fondo", "titulo", "estilo")


def _marco_de(it):
    if tipo_de(it) == "estilo":
        return [it["c3"], it["c4"]]
    if isinstance(it.get("marco"), str):
        return it["marco"]
    if "c1" in it and "c2" in it:
        return [it["c1"], it["c2"]]
    return "oro"


def _fondo_de(it):
    if isinstance(it.get("fondo"), str):
        return it["fondo"]
    if "c1" in it and "c2" in it:
        return (it["c1"], it["c2"])
    return "defecto"


def visual(gid, u):
    """Marco y fondo equipados por la persona (para la tarjeta de perfil)."""
    eq = u.get("eq", {})
    mi = info_item(gid, eq["marco"]) if eq.get("marco") else None
    fi = info_item(gid, eq["fondo"]) if eq.get("fondo") else None
    marco = _marco_de(mi) if mi else ("oro" if u["marco"] else None)
    return marco, (_fondo_de(fi) if fi else "defecto")


def premio_txt(gid, uid, juego, nivel="normal", base=50):
    """Registra una victoria, paga monedas según la dificultad y devuelve el texto para el mensaje final."""
    if not gid or uid < 0:
        return ""
    u = usr(gid, uid)
    c = cfg(gid)
    u["jugadas"] += 1
    u["ganadas"] += 1
    antes = nivel_de(u["xp"])
    u["xp"] += 10 * MULT_NIV.get(nivel, 1)
    texto = ""
    if c["recompensas"]:
        base = c["recompensas_juego"].get(juego, base)
        mult = MULT_NIV.get(nivel, 1) * c["mult"]
        extra = ""
        if u["boost"] > time.time():
            mult *= 2
            extra += " ⚡"
        if c["evento_hasta"] > time.time():
            mult *= c["evento_mult"]
            extra += " 🎉"
        monto = max(0, int(base * mult))
        u["m"] += monto
        texto = f"{mo(gid)} **+{fmt(monto)}** {nm(gid)}{extra}"
    u["juegos"][juego] = u["juegos"].get(juego, 0) + 1
    despues = nivel_de(u["xp"])
    if despues > antes:
        bono = 100 * despues
        u["m"] += bono
        texto += f"\n🆙 **¡Subiste al nivel {despues}!** (+{fmt(bono)} {mo(gid)})"
    lg = revisar_logros(gid, uid)
    if lg:
        texto = (texto + "\n" + lg).strip()
    guardar()
    return texto


async def log_admin(inter, texto):
    """Anota una acción de administración en el canal de registros (si está configurado)."""
    ch = cfg(inter.guild_id).get("logs")
    canal = inter.client.get_channel(ch) if ch else None
    if canal:
        try:
            await canal.send(f"📝 **{inter.user.display_name}** · {texto}", allowed_mentions=discord.AllowedMentions.none())
        except Exception:
            pass


def derrota(gid, uid):
    if gid and uid >= 0:
        u = usr(gid, uid)
        u["jugadas"] += 1
        u["xp"] += 2
        guardar()


async def anunciar(cliente, gid, texto):
    ch = cfg(gid).get("anuncios")
    if ch and cliente:
        canal = cliente.get_channel(ch)
        if canal:
            try:
                await canal.send(texto)
            except Exception:
                pass


# ------------------------------------------------------------------ comandos básicos
def _emb(t, d="", color=NARANJA):
    return discord.Embed(title=t, description=d, color=color)


@app_commands.command(name="balance", description="Mira tus monedas o las de otra persona")
@app_commands.guild_only()
async def cmd_balance(inter: discord.Interaction, usuario: Optional[discord.Member] = None):
    m = usuario or inter.user
    u = usr(inter.guild_id, m.id)
    await inter.response.send_message(embed=_emb(
        f"{mo(inter.guild_id)} Cartera de {m.display_name}",
        f"**{fmt(u['m'])}** {nm(inter.guild_id)}\nNivel **{nivel_de(u['xp'])}** · {u['ganadas']} victorias"
        + (f"\nTítulo: **{u['tit']}**" if u["tit"] else "")))


@app_commands.command(name="diario", description="Reclama tu recompensa diaria (sube con tu racha)")
@app_commands.guild_only()
async def cmd_diario(inter: discord.Interaction):
    if not await canal_ok(inter, "tienda" if False else "juegos", None):
        return
    c = cfg(inter.guild_id)
    u = usr(inter.guild_id, inter.user.id)
    ahora = time.time()
    espera = c["diario_horas"] * 3600
    if ahora - u["ult"] < espera:
        falta = int(espera - (ahora - u["ult"]))
        return await inter.response.send_message(f"⏳ Vuelve en **{falta // 3600} h {falta % 3600 // 60} min**.", ephemeral=True)
    u["racha"] = u["racha"] + 1 if ahora - u["ult"] < espera * 2.2 and u["ult"] else 1
    bono = c["diario_base"] + min(u["racha"], 7) * c["diario_racha"]
    u["m"] += bono
    u["ult"] = ahora
    guardar()
    await inter.response.send_message(embed=_emb("🎁 Recompensa diaria", f"+**{fmt(bono)}** {mo(inter.guild_id)}\nRacha: **{u['racha']}** días (hasta 7 sube el bono)", color(inter.guild_id)))


@app_commands.command(name="ranking", description="Los 10 más ricos del servidor, con su marco y nivel")
@app_commands.guild_only()
async def cmd_ranking(inter: discord.Interaction):
    g = inter.guild_id
    us = srv(g)["u"]
    top = sorted(us.items(), key=lambda kv: kv[1].get("m", 0), reverse=True)[:10]
    medallas = ["🥇", "🥈", "🥉"] + ["▫️"] * 7
    filas, lineas = [], []
    for i, (uid, d) in enumerate(top):
        u = usr(g, int(uid))
        mem = inter.guild.get_member(int(uid)) if inter.guild else None
        nombre = mem.display_name if mem else f"Jugador {uid[-4:]}"
        marco, _ = visual(g, u)
        filas.append((nombre, d.get("m", 0), nivel_de(u["xp"]), marco))
        lineas.append(f"{medallas[i]} <@{uid}> · **{fmt(d.get('m', 0))}** {mo(g)}")
    e = _emb("🏆 Ranking de Foxy", "\n".join(lineas) or "Todavía no hay nadie.", color(g))
    kw = {"allowed_mentions": discord.AllowedMentions.none()}
    if Image is not None and filas:
        arte.ACTUAL = cfg(g).get("fuente", "sans")
        e.set_image(url="attachment://ranking.png")
        kw["file"] = _archivo(arte.ranking(filas), "ranking.png")
    await inter.response.send_message(embed=e, **kw)


@app_commands.command(name="dar", description="Regala monedas a otra persona (con impuesto configurable)")
@app_commands.guild_only()
async def cmd_dar(inter: discord.Interaction, usuario: discord.Member, cantidad: app_commands.Range[int, 1, 100000000]):
    if not await canal_ok(inter, "juegos"):
        return
    if usuario.bot or usuario.id == inter.user.id:
        return await inter.response.send_message("Elige a otra persona.", ephemeral=True)
    c = cfg(inter.guild_id)
    u = usr(inter.guild_id, inter.user.id)
    if u["m"] < cantidad:
        return await inter.response.send_message("No tienes tantas monedas.", ephemeral=True)
    u["m"] -= cantidad
    recibe = int(cantidad * (100 - c["impuesto"]) / 100)
    usr(inter.guild_id, usuario.id)["m"] += recibe
    guardar()
    await inter.response.send_message(f"{mo(inter.guild_id)} Enviaste **{fmt(recibe)}** a {usuario.mention} (impuesto {c['impuesto']}%).")


def perfil_imagen(nombre, u, moneda=NOMBRE):
    lvl = nivel_de(u["xp"])
    im = Image.new("RGB", (520, 230), "#1e1b4b")
    d = ImageDraw.Draw(im)
    borde = "#facc15" if u["marco"] else "#f97316"
    d.rounded_rectangle([6, 6, 513, 223], 18, outline=borde, width=6 if u["marco"] else 3)
    f1, f2, f3 = ImageFont.load_default(size=30) if hasattr(ImageFont, "load_default") else None, None, None
    try:
        f1, f2, f3 = (ImageFont.truetype("/system/fonts/Roboto-Bold.ttf", s) for s in (30, 20, 16))
    except Exception:
        try:
            f1, f2, f3 = ImageFont.load_default(size=30), ImageFont.load_default(size=20), ImageFont.load_default(size=16)
        except Exception:
            f1 = f2 = f3 = ImageFont.load_default()
    d.ellipse([26, 26, 106, 106], fill="#f97316")
    d.text((50, 40), (nombre[:1] or "?").upper(), fill="white", font=f1)
    d.text((124, 26), nombre[:20], fill="white", font=f1)
    d.text((124, 66), u["tit"] or "Sin título", fill="#fbbf24", font=f2)
    d.text((26, 130), f"Nivel {lvl}", fill="#e0e7ff", font=f2)
    d.text((26, 160), f"{fmt(u['m'])} {moneda}", fill="#fdba74", font=f2)
    d.text((270, 130), f"Victorias {u['ganadas']}", fill="#e0e7ff", font=f2)
    d.text((270, 160), f"Partidas {u['jugadas']}", fill="#e0e7ff", font=f2)
    base, sig = 60 * (lvl - 1) ** 2, 60 * lvl ** 2
    frac = (u["xp"] - base) / max(1, sig - base)
    d.rounded_rectangle([26, 196, 494, 208], 6, outline="#6366f1")
    d.rounded_rectangle([26, 196, 26 + 468 * max(0.02, min(1, frac)), 208], 6, fill="#818cf8")
    return im


ESTADOS = {"online": ("En línea", "#22c55e"), "idle": ("Ausente", "#eab308"),
           "dnd": ("No molestar", "#ef4444"), "offline": ("Desconectado", "#64748b")}


@app_commands.command(name="perfil", description="Tu tarjeta: avatar de Discord, rol, saldo, estado en línea y logros")
@app_commands.guild_only()
async def cmd_perfil(inter: discord.Interaction, usuario: Optional[discord.Member] = None):
    m = usuario or inter.user
    g = inter.guild_id
    u = usr(g, m.id)
    nivel = nivel_de(u["xp"])
    base, sig = 60 * (nivel - 1) ** 2, 60 * nivel ** 2
    us = srv(g)["u"]
    orden = sorted(us, key=lambda k: -us[k].get("m", 0))
    pos = orden.index(str(m.id)) + 1 if str(m.id) in orden else len(orden) + 1
    await inter.response.defer()
    if Image is None or arte is None:
        return await inter.followup.send(f"{mo(g)} **{fmt(u['m'])}** · Nivel {nivel} · {u['ganadas']} victorias")
    avatar = None
    try:
        raw = await m.display_avatar.replace(size=512).read()
        avatar = Image.open(io.BytesIO(raw)).convert("RGBA")
    except Exception:
        avatar = None
    top = getattr(m, "top_role", None)
    if top is not None and top.name != "@everyone":
        rol = (top.name, f"#{(top.colour.value or 0x94A3B8):06x}")
    else:
        rol = ("Miembro", "#94a3b8")
    est = ESTADOS.get(str(getattr(m, "status", "offline")), ESTADOS["offline"])
    juegos = sorted(u["juegos"].items(), key=lambda kv: -kv[1])
    desde = m.joined_at.strftime("%d/%m/%Y") if getattr(m, "joined_at", None) else "—"
    arte.ACTUAL = cfg(g).get("fuente", "sans")
    marco, fondo = visual(g, u)
    p = {"nivel": nivel, "frac": (u["xp"] - base) / max(1, sig - base), "xp_txt": f"{fmt(u['xp'])} / {fmt(sig)}",
         "pos": pos, "wr": round(100 * u["ganadas"] / max(1, u["jugadas"])), "desde": desde,
         "marco": marco, "fondo": fondo,
         "titulo": u["tit"], "objetos": sum(u["inv"].values()),
         "top_juegos": [(k.capitalize(), v) for k, v in juegos]}
    img = arte.perfil(m.display_name, u, p, avatar, rol, nm(g), est)
    b = io.BytesIO()
    img.save(b, "PNG")
    b.seek(0)
    await inter.followup.send(file=discord.File(b, filename="perfil.png"))


@app_commands.command(name="logros", description="Logros del servidor y cuáles tienes")
@app_commands.guild_only()
async def cmd_logros(inter: discord.Interaction):
    g = inter.guild_id
    lista = cfg(g)["logros"]
    if not lista:
        return await inter.response.send_message("Este servidor aún no tiene logros. Un administrador los crea con `/foxy-admin logro-crear`.", ephemeral=True)
    u = usr(g, inter.user.id)
    filas = [f"{'✅' if l['id'] in u['lg'] else '🔒'} **{l['nombre']}** · {describir_logro(l)} · premio {fmt(l['premio'])} {mo(g)}" for l in lista]
    hechos = sum(1 for l in lista if l["id"] in u["lg"])
    await inter.response.send_message(embed=discord.Embed(title="🏅 Logros", description=f"Tienes **{hechos}/{len(lista)}**\n\n" + "\n".join(filas)[:3900],
                                                          color=color(g)), ephemeral=True)


# ------------------------------------------------------------------ tienda e inventario
CAT_OPC = [app_commands.Choice(name=n, value=v) for n, v in [("Consumibles", "consumibles"), ("Marcos", "marcos"), ("Fondos", "fondos"),
                                                              ("Títulos", "titulos"), ("Estilos completos", "estilos"), ("Del servidor (roles)", "servidor")]]


class SelectTienda(discord.ui.Select):
    def __init__(self, gid, cat="consumibles"):
        its = [(k, v) for k, v in todos_items(gid).items() if CATS.get(tipo_de(v)) == cat][:25]
        opts = [discord.SelectOption(label=f"{v['n'][:70]} · {fmt(v['p'])}", value=k, description=v["d"][:100]) for k, v in its]
        super().__init__(placeholder="Elige qué comprar", options=opts or [discord.SelectOption(label="Nada aquí todavía", value="_")])

    async def callback(self, inter):
        gid, k = inter.guild_id, self.values[0]
        it = todos_items(gid).get(k)
        if not it:
            return await inter.response.send_message("Ese objeto ya no está a la venta.", ephemeral=True)
        u = usr(gid, inter.user.id)
        t = tipo_de(it)
        rol = inter.guild.get_role(it["rol"]) if it.get("rol") and inter.guild else None
        ya = (t in ("titulo", "marco", "fondo", "estilo") and u["inv"].get(k)) or (it.get("marco") is True and u["marco"]) \
            or (rol is not None and rol in getattr(inter.user, "roles", []))
        if ya:
            return await inter.response.send_message("Ya tienes eso. Úsalo con `/equipar`.", ephemeral=True)
        if u["m"] < it["p"]:
            return await inter.response.send_message(f"Te faltan **{fmt(it['p'] - u['m'])}** {mo(gid)}.", ephemeral=True)
        if it.get("rol") and rol is None:
            return await inter.response.send_message("El rol de este objeto ya no existe. Avisa a un administrador.", ephemeral=True)
        if rol:
            try:
                await inter.user.add_roles(rol, reason="Compra en la tienda de Foxy")
            except Exception:
                return await inter.response.send_message("No pude darte el rol (revisa que el rol de Foxy esté por encima). No se cobró nada.", ephemeral=True)
        u["m"] -= it["p"]
        if it.get("marco") is True:
            u["marco"] = True
        elif not rol:
            u["inv"][k] = u["inv"].get(k, 0) + 1
        guardar()
        await inter.response.send_message(f"✅ Compraste **{it['n']}**" + (f" y recibiste {rol.mention}" if rol else "")
                                          + f". Te quedan **{fmt(u['m'])}** {mo(gid)}.", ephemeral=True,
                                          allowed_mentions=discord.AllowedMentions.none())


@app_commands.command(name="tienda", description="Compra marcos, fondos, títulos, estilos, objetos y roles")
@app_commands.guild_only()
@app_commands.choices(categoria=CAT_OPC)
async def cmd_tienda(inter: discord.Interaction, categoria: Optional[app_commands.Choice[str]] = None):
    if not await canal_ok(inter, "tienda"):
        return
    gid = inter.guild_id
    cat = categoria.value if categoria else "consumibles"
    its = [(k, v) for k, v in todos_items(gid).items() if CATS.get(tipo_de(v)) == cat]
    filas = "\n".join(f"{v['n']} — **{fmt(v['p'])}** {mo(gid)}\n_{v['d']}_" for _, v in its) or "Nada en esta categoría todavía."
    v = discord.ui.View(timeout=300)
    v.add_item(SelectTienda(gid, cat))
    e = _emb(f"🛒 Tienda · {categoria.name if categoria else 'Consumibles'}",
             filas[:3300] + f"\n\nTienes **{fmt(saldo(gid, inter.user.id))}** {mo(gid)}", color(gid))
    if Image is not None and its:
        arte.ACTUAL = cfg(gid).get("fuente", "sans")
        e.set_image(url="attachment://tienda.png")
        return await inter.response.send_message(embed=e, view=v, file=_archivo(arte.tienda(cat, its[:12], mo(gid), nm(gid)), "tienda.png"))
    await inter.response.send_message(embed=e, view=v)


async def _auto_equipables(inter, actual):
    gid = inter.guild_id
    u = usr(gid, inter.user.id)
    ks = [k for k, n in u["inv"].items() if n > 0] + (["marco_oro"] if u["marco"] else [])
    out = []
    for k in ks:
        it = info_item(gid, k)
        if it and cosmetico_ok(it) and actual.lower() in it["n"].lower():
            out.append(app_commands.Choice(name=it["n"][:100], value=k))
    return out[:25]


@app_commands.command(name="equipar", description="Pon en tu perfil un marco, fondo, título o estilo que ya tengas")
@app_commands.guild_only()
@app_commands.describe(objeto="Lo que quieres equipar")
async def cmd_equipar(inter: discord.Interaction, objeto: str):
    gid = inter.guild_id
    u = usr(gid, inter.user.id)
    it = info_item(gid, objeto)
    tiene = u["inv"].get(objeto, 0) > 0 or (objeto == "marco_oro" and u["marco"])
    if not it or not tiene or not cosmetico_ok(it):
        return await inter.response.send_message("No tienes ese objeto o no se puede equipar.", ephemeral=True)
    t = tipo_de(it)
    if t == "titulo":
        u["tit"] = it["titulo"]
    elif t == "estilo":
        u["eq"]["marco"] = u["eq"]["fondo"] = objeto
    else:
        u["eq"][t] = objeto
    guardar()
    await inter.response.send_message(f"✅ Equipado: **{it['n']}**. Mira tu `/perfil`.", ephemeral=True)


cmd_equipar.autocomplete("objeto")(_auto_equipables)


@app_commands.command(name="inventario", description="Mira lo que has comprado")
@app_commands.guild_only()
async def cmd_inventario(inter: discord.Interaction):
    gid = inter.guild_id
    u = usr(gid, inter.user.id)
    filas = [f"{info_item(gid, k)['n']} ×{n}" for k, n in u["inv"].items() if n > 0 and info_item(gid, k)]
    if u["marco"]:
        filas.append("🖼️ Marco dorado (activo)")
    boost = f"\n⚡ Doble recompensa activo {int((u['boost'] - time.time()) // 60)} min más" if u["boost"] > time.time() else ""
    await inter.response.send_message(embed=_emb("🎒 Inventario", ("\n".join(filas) or "Vacío. Visita `/tienda`.") + boost
                                                 + (f"\nTítulo equipado: **{u['tit']}**" if u["tit"] else ""), color(gid)), ephemeral=True)


@app_commands.command(name="usar", description="Usa un objeto de tu inventario")
@app_commands.guild_only()
@app_commands.choices(objeto=[app_commands.Choice(name=ITEMS[k]["n"][:100], value=k) for k in ("booster", "cofre", "titulo_zorro", "titulo_rey", "titulo_leyenda")])
async def cmd_usar(inter: discord.Interaction, objeto: app_commands.Choice[str]):
    gid = inter.guild_id
    u = usr(gid, inter.user.id)
    k = objeto.value
    if u["inv"].get(k, 0) <= 0:
        return await inter.response.send_message("No tienes ese objeto.", ephemeral=True)
    if "titulo" in ITEMS[k]:
        u["tit"] = ITEMS[k]["titulo"]
        guardar()
        return await inter.response.send_message(f"Título equipado: **{u['tit']}**", ephemeral=True)
    u["inv"][k] -= 1
    if k == "booster":
        u["boost"] = max(u["boost"], time.time()) + 1800
        msg = "⚡ ¡Doble recompensa activada por 30 minutos!"
    else:
        premio = random.randint(50, 400)
        u["m"] += premio
        msg = f"🎁 El cofre tenía **{premio}** {mo(gid)}"
    guardar()
    await inter.response.send_message(msg)


def gastar_item(gid, uid, k):
    u = usr(gid, uid)
    if u["inv"].get(k, 0) > 0:
        u["inv"][k] -= 1
        guardar()
        return True
    return False


# ------------------------------------------------------------------ casino
casino = app_commands.Group(name="casino", description="Apuesta tus monedas", guild_only=True)
_ultimo = {}
SIMBOLOS = [("🍒", 30, 4), ("🍋", 25, 5), ("🔔", 20, 8), ("⭐", 14, 15), ("💎", 8, 30), ("7️⃣", 3, 80)]


async def validar_apuesta(inter, apuesta):
    if not await canal_ok(inter, "casino"):
        return False
    c, u = cfg(inter.guild_id), usr(inter.guild_id, inter.user.id)
    if time.time() - _ultimo.get(inter.user.id, 0) < c["cooldown"]:
        await inter.response.send_message("Despacio, crupier 🦊", ephemeral=True)
        return False
    if apuesta < c["min_apuesta"]:
        await inter.response.send_message(f"La apuesta mínima aquí es **{fmt(c['min_apuesta'])}** {mo(inter.guild_id)}.", ephemeral=True)
        return False
    if apuesta > c["max_apuesta"]:
        await inter.response.send_message(f"La apuesta máxima aquí es **{fmt(c['max_apuesta'])}** {mo(inter.guild_id)}.", ephemeral=True)
        return False
    if apuesta > u["m"]:
        await inter.response.send_message(f"No tienes tanto. Saldo: **{fmt(u['m'])}** {mo(inter.guild_id)}.", ephemeral=True)
        return False
    _ultimo[inter.user.id] = time.time()
    u["m"] -= apuesta
    u["casino"] += 1
    return True


def liquidar(gid, uid, apuesta, multiplicador):
    """Paga la apuesta ya cobrada. Devuelve (ganancia_total, nota)."""
    u = usr(gid, uid)
    nota = ""
    pago = int(apuesta * multiplicador)
    if pago == 0 and gastar_item(gid, uid, "escudo"):
        pago, nota = apuesta, "\n🛡️ ¡Tu escudo te devolvió la apuesta!"
    u["m"] += pago
    guardar()
    return pago, nota


def slots_tirada():
    pesos = [s[1] for s in SIMBOLOS]
    return [random.choices(SIMBOLOS, weights=pesos)[0] for _ in range(3)]


def slots_mult(t, pareja=1.3):
    a, b, c = (x[0] for x in t)
    if a == b == c:
        return t[0][2]
    if a == b or b == c or a == c:
        return pareja
    return 0


def slots_imagen(t, gano):
    im = Image.new("RGB", (330, 150), "#7f1d1d")
    d = ImageDraw.Draw(im)
    d.rounded_rectangle([4, 4, 325, 145], 16, outline="#facc15", width=4)
    for i, (s, _, _) in enumerate(t):
        x = 20 + i * 100
        d.rounded_rectangle([x, 25, x + 90, 125], 10, fill="#fafafa")
        cx, cy = x + 45, 75
        if s == "🍒":
            for dx in (-14, 14):
                d.ellipse([cx + dx - 14, cy, cx + dx + 14, cy + 28], fill="#dc2626")
                d.line([cx + dx, cy, cx, cy - 28], fill="#166534", width=4)
        elif s == "🍋":
            d.ellipse([cx - 34, cy - 22, cx + 34, cy + 22], fill="#fde047", outline="#ca8a04", width=3)
        elif s == "🔔":
            d.polygon([(cx - 28, cy + 22), (cx - 18, cy - 20), (cx, cy - 32), (cx + 18, cy - 20), (cx + 28, cy + 22)], fill="#f59e0b")
            d.ellipse([cx - 8, cy + 20, cx + 8, cy + 34], fill="#b45309")
        elif s == "⭐":
            import math
            pts = [(cx + (30 if k % 2 == 0 else 13) * math.sin(k * math.pi / 5), cy - (30 if k % 2 == 0 else 13) * math.cos(k * math.pi / 5)) for k in range(10)]
            d.polygon(pts, fill="#eab308", outline="#a16207")
        elif s == "💎":
            d.polygon([(cx, cy - 32), (cx + 30, cy - 6), (cx, cy + 32), (cx - 30, cy - 6)], fill="#22d3ee", outline="#0e7490")
        else:
            try:
                f = ImageFont.truetype("/system/fonts/Roboto-Bold.ttf", 70)
            except Exception:
                try:
                    f = ImageFont.load_default(size=70)
                except Exception:
                    f = ImageFont.load_default()
            d.text((cx - 20, cy - 40), "7", fill="#dc2626", font=f)
    if gano:
        d.rounded_rectangle([4, 4, 325, 145], 16, outline="#4ade80", width=6)
    return im


def _archivo(img, nombre):
    b = io.BytesIO()
    img.save(b, "PNG")
    b.seek(0)
    return discord.File(b, filename=nombre)


@casino.command(name="tragaperras", description="Gira 3 rodillos. Tres iguales pagan hasta x80")
@app_commands.describe(apuesta="Monedas a apostar (mínimo 10)")
async def casino_slots(inter: discord.Interaction, apuesta: app_commands.Range[int, 10, 1000000]):
    if not await validar_apuesta(inter, apuesta):
        return
    t = slots_tirada()
    mult = slots_mult(t, cfg(inter.guild_id)['pareja'])
    pago, nota = liquidar(inter.guild_id, inter.user.id, apuesta, mult)
    linea = " ".join(x[0] for x in t)
    res = f"🎉 ¡Ganas **{fmt(pago)}** {mo(inter.guild_id)}! (x{mult})" if pago > apuesta else ("😿 Perdiste la apuesta." if not pago else f"Recuperas {fmt(pago)}.")
    e = _emb("🎰 Tragaperras", f"{linea}\n\n{res}{nota}\nSaldo: **{fmt(saldo(inter.guild_id, inter.user.id))}** {mo(inter.guild_id)}")
    if mult >= 30:
        await anunciar(inter.client, inter.guild_id, f"🎰 **¡JACKPOT!** {inter.user.mention} ganó **{fmt(pago)}** {mo(inter.guild_id)} en la tragaperras.")
    if Image:
        e.set_image(url="attachment://slots.png")
        return await inter.response.send_message(embed=e, file=_archivo(slots_imagen(t, mult > 0), "slots.png"))
    await inter.response.send_message(embed=e)


ROJOS = {1, 3, 5, 7, 9, 12, 14, 16, 18, 19, 21, 23, 25, 27, 30, 32, 34, 36}


def ruleta_mult(n, tipo, numero):
    if tipo == "numero":
        return 36 if n == numero else 0
    if n == 0:
        return 0
    return 2 if ((tipo == "rojo" and n in ROJOS) or (tipo == "negro" and n not in ROJOS) or (tipo == "par" and n % 2 == 0)
                 or (tipo == "impar" and n % 2 == 1) or (tipo == "bajo" and n <= 18) or (tipo == "alto" and n >= 19)) else 0


@casino.command(name="ruleta", description="Apuesta a color, paridad, mitad o a un número (paga x36)")
@app_commands.choices(tipo=[app_commands.Choice(name=n, value=v) for n, v in
                            [("🔴 Rojo", "rojo"), ("⚫ Negro", "negro"), ("Par", "par"), ("Impar", "impar"),
                             ("1-18", "bajo"), ("19-36", "alto"), ("Un número", "numero")]])
@app_commands.describe(apuesta="Monedas (mínimo 10)", numero="Solo si eliges «Un número» (0-36)")
async def casino_ruleta(inter: discord.Interaction, apuesta: app_commands.Range[int, 10, 1000000], tipo: app_commands.Choice[str],
                        numero: Optional[app_commands.Range[int, 0, 36]] = None):
    if tipo.value == "numero" and numero is None:
        return await inter.response.send_message("Indica el número (0-36).", ephemeral=True)
    if not await validar_apuesta(inter, apuesta):
        return
    n = random.randint(0, 36)
    mult = ruleta_mult(n, tipo.value, numero)
    pago, nota = liquidar(inter.guild_id, inter.user.id, apuesta, mult)
    color = "🟢" if n == 0 else ("🔴" if n in ROJOS else "⚫")
    res = f"🎉 ¡Ganas **{fmt(pago)}** {mo(inter.guild_id)}!" if pago > apuesta else "😿 Perdiste la apuesta."
    e = _emb("🎡 Ruleta", f"La bola cae en {color} **{n}**\n\nApostaste a **{tipo.name}**{f' {numero}' if tipo.value == 'numero' else ''}\n{res}{nota}\n"
             f"Saldo: **{fmt(saldo(inter.guild_id, inter.user.id))}** {mo(inter.guild_id)}")
    if Image:
        im = Image.new("RGB", (220, 220), "#064e3b")
        d = ImageDraw.Draw(im)
        d.ellipse([10, 10, 210, 210], fill={"🟢": "#16a34a", "🔴": "#dc2626", "⚫": "#111827"}[color], outline="#facc15", width=6)
        try:
            f = ImageFont.truetype("/system/fonts/Roboto-Bold.ttf", 90)
        except Exception:
            try:
                f = ImageFont.load_default(size=90)
            except Exception:
                f = ImageFont.load_default()
        d.text((110, 110), str(n), fill="white", font=f, anchor="mm")
        e.set_image(url="attachment://ruleta.png")
        return await inter.response.send_message(embed=e, file=_archivo(im, "ruleta.png"))
    await inter.response.send_message(embed=e)


@casino.command(name="moneda", description="Cara o cruz: pagas x1.9 si aciertas")
@app_commands.choices(lado=[app_commands.Choice(name="Cara", value="cara"), app_commands.Choice(name="Cruz", value="cruz")])
async def casino_moneda(inter: discord.Interaction, apuesta: app_commands.Range[int, 10, 1000000], lado: app_commands.Choice[str]):
    if not await validar_apuesta(inter, apuesta):
        return
    sale = random.choice(["cara", "cruz"])
    pago, nota = liquidar(inter.guild_id, inter.user.id, apuesta, 1.9 if sale == lado.value else 0)
    res = f"🎉 ¡Ganas **{fmt(pago)}** {mo(inter.guild_id)}!" if pago > apuesta else "😿 Perdiste."
    await inter.response.send_message(embed=_emb("🪙 Cara o cruz", f"Salió **{sale}**\n{res}{nota}\nSaldo: **{fmt(saldo(inter.guild_id, inter.user.id))}** {mo(inter.guild_id)}"))


@casino.command(name="dados", description="Tú contra la casa con 2 dados: el más alto gana x1.9, el empate se devuelve")
async def casino_dados(inter: discord.Interaction, apuesta: app_commands.Range[int, 10, 1000000]):
    if not await validar_apuesta(inter, apuesta):
        return
    yo, casa = random.randint(1, 6) + random.randint(1, 6), random.randint(1, 6) + random.randint(1, 6)
    mult = 1.9 if yo > casa else (1 if yo == casa else 0)
    pago, nota = liquidar(inter.guild_id, inter.user.id, apuesta, mult)
    res = "🎉 ¡Ganas!" if mult > 1 else ("🤝 Empate: te devuelvo la apuesta." if mult == 1 else "😿 Gana la casa.")
    await inter.response.send_message(embed=_emb("🎲 Dados", f"Tú: **{yo}** · Casa: **{casa}**\n{res} {('+' + fmt(pago - apuesta) + ' ' + mo(inter.guild_id)) if pago > apuesta else ''}{nota}\n"
                                                 f"Saldo: **{fmt(saldo(inter.guild_id, inter.user.id))}** {mo(inter.guild_id)}"))


class CrashVista(discord.ui.View):
    def __init__(self, uid, apuesta, punto):
        super().__init__(timeout=120)
        self.uid, self.apuesta, self.punto, self.m, self.fin, self.pago = uid, apuesta, punto, 1.0, False, 0

    @discord.ui.button(label="💰 Retirar", style=discord.ButtonStyle.success)
    async def retirar(self, inter, button):
        if inter.user.id != self.uid:
            return await inter.response.send_message("Esta apuesta no es tuya.", ephemeral=True)
        if self.fin:
            return await inter.response.defer()
        self.fin = True
        self.pago, nota = liquidar(inter.guild_id, self.uid, self.apuesta, self.m)
        button.disabled = True
        await inter.response.edit_message(embed=_emb("🚀 Crash", f"💰 Te retiraste en **x{self.m:.2f}**\nGanas **{fmt(self.pago)}** {mo(inter.guild_id)}{nota}\n"
                                                    f"Saldo: **{fmt(saldo(inter.guild_id, self.uid))}** {mo(inter.guild_id)}", color(inter.guild_id)), view=self)


@casino.command(name="crash", description="Un cohete sube: retírate antes de que explote (hasta x100)")
async def casino_crash(inter: discord.Interaction, apuesta: app_commands.Range[int, 1, 100000000]):
    if not await validar_apuesta(inter, apuesta):
        return
    punto = min(100.0, max(1.0, round(0.96 / (1 - random.random()), 2)))
    v = CrashVista(inter.user.id, apuesta, punto)
    gid = inter.guild_id
    await inter.response.send_message(embed=_emb("🚀 Crash", f"Multiplicador: **x1.00**\nApostaste **{fmt(apuesta)}** {mo(gid)}. ¡Pulsa **Retirar** a tiempo!", color(gid)), view=v)
    while not v.fin:
        await asyncio.sleep(1.1)
        if v.fin:
            break
        siguiente = round(v.m + 0.12 + v.m * 0.07, 2)
        if siguiente >= punto:
            v.fin = True
            v.m = punto
            v.children[0].disabled = True
            pago, nota = liquidar(gid, inter.user.id, apuesta, 0)
            if inter.guild_id:
                derrota(gid, inter.user.id)
            return await inter.edit_original_response(embed=_emb("💥 ¡Explotó!", f"El cohete explotó en **x{punto:.2f}**\nPerdiste **{fmt(apuesta)}** {mo(gid)}.{nota}\n"
                                                                 f"Saldo: **{fmt(saldo(gid, inter.user.id))}** {mo(gid)}", discord.Color.red()), view=v)
        v.m = siguiente
        try:
            await inter.edit_original_response(embed=_emb("🚀 Crash", f"Multiplicador: **x{v.m:.2f}**\nGanancia actual: **{fmt(int(apuesta * v.m))}** {mo(gid)}", color(gid)), view=v)
        except Exception:
            v.fin = True
            liquidar(gid, inter.user.id, apuesta, 1.0 if v.m < punto else 0)
            return


@casino.command(name="info", description="Tablas de pago y tu saldo")
async def casino_info(inter: discord.Interaction):
    pagos = " · ".join(f"{s}{s}{s} x{m}" for s, _, m in SIMBOLOS)
    await inter.response.send_message(embed=_emb("🎰 Casino de Foxy", f"Saldo: **{fmt(saldo(inter.guild_id, inter.user.id))}** {mo(inter.guild_id)}\n"
                                                 f"Apuesta máxima: **{fmt(cfg(inter.guild_id)['max_apuesta'])}**\n\n**Tragaperras:** {pagos}\n"
                                                 f"Dos símbolos iguales: x{cfg(inter.guild_id)['pareja']}\n**Ruleta:** color/paridad/mitad x2 · número x36\n"
                                                 "**Moneda y dados:** x1.9\n**Blackjack:** `/blackjack jugar apuesta:100` (gana x2, blackjack x2.5)"))


def grupos():
    return [cmd_balance, cmd_diario, cmd_perfil, cmd_ranking, cmd_dar, cmd_tienda, cmd_inventario, cmd_usar, casino, cmd_logros, cmd_equipar]
''',
    'admin': r'''"""Foxy Bot — administración completa del servidor, publicidad y herramientas del dueño."""
import io
import json
import re
import random
import time
from typing import Optional

import discord
from discord import app_commands

import economia as eco

try:
    from PIL import Image, ImageDraw, ImageFont
except Exception:
    Image = ImageDraw = ImageFont = None

NOMBRES_JUEGO = {"ajedrez": "Ajedrez", "domino": "Dominó", "ahorcado": "Ahorcado", "wordle": "Wordle", "uno": "UNO",
                 "quien": "Adivina quién", "solitario": "Solitario", "tresenraya": "Tres en raya", "conecta4": "Conecta 4",
                 "memoria": "Memoria", "trivia": "Trivia", "blackjack": "Blackjack", "mastermind": "Mastermind",
                 "mayormenor": "Mayor o menor", "buscaminas": "Buscaminas"}
JUEGO_OPC = [app_commands.Choice(name=NOMBRES_JUEGO[j], value=j) for j in eco.JUEGOS]
TIPOS = [app_commands.Choice(name="Casino", value="casino"), app_commands.Choice(name="Tienda", value="tienda"),
         app_commands.Choice(name="Juegos", value="juegos"), app_commands.Choice(name="Anuncios (jackpots, eventos)", value="anuncios"),
         app_commands.Choice(name="Registro de acciones de admin", value="logs")]

# clave: (tipo, descripción, mínimo, máximo)
AJUSTES = {
    "moneda": ("texto", "Emoji de la moneda (ej. 🪙)", 1, 8),
    "nombre": ("texto", "Nombre de la moneda (ej. Zorros)", 2, 20),
    "color": ("color", "Color de los mensajes (hex, ej. f97316)", None, None),
    "saldo_inicial": ("int", "Monedas que recibe quien llega por primera vez", 0, 10_000_000),
    "diario_base": ("int", "Recompensa base de /diario", 0, 1_000_000),
    "diario_racha": ("int", "Bono de /diario por cada día de racha (hasta 7)", 0, 100_000),
    "diario_horas": ("int", "Horas entre cada /diario", 1, 72),
    "impuesto": ("int", "Impuesto % de /dar entre usuarios", 0, 50),
    "mult": ("float", "Multiplicador general de recompensas", 0.1, 10.0),
    "recompensas": ("bool", "Dar monedas por ganar partidas", None, None),
    "casino_activo": ("bool", "Casino abierto o cerrado", None, None),
    "tienda_activa": ("bool", "Tienda abierta o cerrada", None, None),
    "min_apuesta": ("int", "Apuesta mínima del casino", 1, 1_000_000),
    "max_apuesta": ("int", "Apuesta máxima del casino", 10, 100_000_000),
    "cooldown": ("int", "Segundos de espera entre apuestas", 0, 60),
    "pareja": ("float", "Pago de la tragaperras con dos símbolos iguales", 0.0, 5.0),
}

grupo = app_commands.Group(name="foxy-admin", description="Configura economía, juegos, tienda y casino",
                           guild_only=True)

usuarios = app_commands.Group(name="usuarios", description="Dinero, objetos y bloqueos de personas")
tienda = app_commands.Group(name="tienda", description="Objetos, marcos, fondos, títulos, estilos y precios")
logros = app_commands.Group(name="logros", description="Logros que dan monedas al cumplir una meta")
juegos = app_commands.Group(name="juegos", description="Activar juegos, recompensas y canales de cada juego")
for _g in (usuarios, tienda, logros, juegos):
    grupo.add_command(_g)


async def admin_ok(inter):
    p = inter.permissions
    if p.manage_guild or p.administrator:
        return True
    roles = {r.id for r in getattr(inter.user, "roles", [])}
    if roles & set(eco.cfg(inter.guild_id)["roles_admin"]):
        return True
    await inter.response.send_message("Necesitas **Gestionar servidor** o un rol de administrador de Foxy "
                                      "(lo asigna el dueño con `/foxy-owner-config admin-rol`).", ephemeral=True)
    return False


def _e(titulo, desc="", gid=None):
    return discord.Embed(title=titulo, description=desc, color=eco.color(gid) if gid else eco.NARANJA)


def _num(n):
    return eco.fmt(n)


# ------------------------------------------------------------------ canales y ajustes
@grupo.command(name="canal", description="Elige en qué canal funciona cada cosa (sin canal = en todos)")
@app_commands.choices(tipo=TIPOS)
async def cfg_canal(inter: discord.Interaction, tipo: app_commands.Choice[str], canal: Optional[discord.TextChannel] = None):
    if not await admin_ok(inter):
        return
    eco.cfg(inter.guild_id)[tipo.value] = canal.id if canal else None
    eco.guardar()
    await inter.response.send_message(f"✅ **{tipo.name}**: " + (f"solo en {canal.mention}" if canal else "en todos los canales"), ephemeral=True)
    await eco.log_admin(inter, f"canal {tipo.name} → {canal.mention if canal else 'todos'}")


@juegos.command(name="canal", description="Canal propio para un juego concreto (sin canal = el general de Juegos)")
@app_commands.choices(juego=JUEGO_OPC)
async def cfg_canal_juego(inter: discord.Interaction, juego: app_commands.Choice[str], canal: Optional[discord.TextChannel] = None):
    if not await admin_ok(inter):
        return
    c = eco.cfg(inter.guild_id)["canales_juego"]
    if canal:
        c[juego.value] = canal.id
    else:
        c.pop(juego.value, None)
    eco.guardar()
    await inter.response.send_message(f"✅ **{juego.name}**: " + (f"solo en {canal.mention}" if canal else "usa el canal general"), ephemeral=True)
    await eco.log_admin(inter, f"canal de {juego.name} → {canal.mention if canal else 'general'}")


@juegos.command(name="activar", description="Activa o desactiva un juego en este servidor")
@app_commands.choices(juego=JUEGO_OPC)
async def cfg_juego(inter: discord.Interaction, juego: app_commands.Choice[str], activo: bool):
    if not await admin_ok(inter):
        return
    off = eco.cfg(inter.guild_id)["juegos_off"]
    if activo and juego.value in off:
        off.remove(juego.value)
    elif not activo and juego.value not in off:
        off.append(juego.value)
    eco.guardar()
    await inter.response.send_message(f"✅ **{juego.name}** {'activado' if activo else 'desactivado'}.", ephemeral=True)
    await eco.log_admin(inter, f"{juego.name} {'activado' if activo else 'desactivado'}")


@juegos.command(name="recompensa", description="Monedas base que da un juego al ganar (0 = valor por defecto)")
@app_commands.choices(juego=JUEGO_OPC)
async def cfg_recompensa(inter: discord.Interaction, juego: app_commands.Choice[str], cantidad: app_commands.Range[int, 0, 1_000_000]):
    if not await admin_ok(inter):
        return
    r = eco.cfg(inter.guild_id)["recompensas_juego"]
    if cantidad:
        r[juego.value] = cantidad
    else:
        r.pop(juego.value, None)
    eco.guardar()
    await inter.response.send_message(f"✅ **{juego.name}**: " + (f"{_num(cantidad)} base (x dificultad)" if cantidad else "recompensa por defecto"), ephemeral=True)
    await eco.log_admin(inter, f"recompensa de {juego.name} → {cantidad or 'defecto'}")


@grupo.command(name="ajustar", description="Cambia cualquier ajuste: moneda, diario, impuestos, casino, colores…")
@app_commands.describe(ajuste="Qué quieres cambiar", valor="El nuevo valor")
async def cfg_ajustar(inter: discord.Interaction, ajuste: str, valor: str):
    if not await admin_ok(inter):
        return
    if ajuste not in AJUSTES:
        return await inter.response.send_message("Ese ajuste no existe. Usa el autocompletado.", ephemeral=True)
    tipo, desc, lo, hi = AJUSTES[ajuste]
    try:
        if tipo == "int":
            v = int(valor.replace(".", "").replace(",", ""))
        elif tipo == "float":
            v = round(float(valor.replace(",", ".")), 2)
        elif tipo == "bool":
            v = valor.strip().lower() in ("si", "sí", "true", "1", "on", "activar", "activado", "yes")
        elif tipo == "color":
            v = valor.strip().lstrip("#").lower()
            int(v, 16)
            if len(v) != 6:
                raise ValueError
        else:
            v = valor.strip()
            if not (lo <= len(v) <= hi):
                raise ValueError
        if tipo in ("int", "float") and not (lo <= v <= hi):
            raise ValueError
    except Exception:
        rango = f" (entre {lo} y {hi})" if lo is not None else ""
        return await inter.response.send_message(f"Valor no válido para **{ajuste}**{rango}.", ephemeral=True)
    c = eco.cfg(inter.guild_id)
    antes = c[ajuste]
    c[ajuste] = v
    eco.guardar()
    await inter.response.send_message(f"✅ **{ajuste}**: `{antes}` → `{v}`", ephemeral=True)
    await eco.log_admin(inter, f"ajuste {ajuste}: {antes} → {v}")


@cfg_ajustar.autocomplete("ajuste")
async def cfg_ajustar_auto(inter: discord.Interaction, actual: str):
    a = actual.lower()
    return [app_commands.Choice(name=f"{k} — {d[1]}"[:100], value=k) for k, d in AJUSTES.items() if a in k or a in d[1].lower()][:25]


@grupo.command(name="config", description="Muestra toda la configuración actual")
async def cfg_ver(inter: discord.Interaction):
    if not await admin_ok(inter):
        return
    c = eco.cfg(inter.guild_id)
    ch = lambda k: f"<#{c[k]}>" if c[k] else "todos"
    ajustes = "\n".join(f"`{k}` = **{c[k]}**" for k in AJUSTES)
    apagados = ", ".join(NOMBRES_JUEGO[j] for j in c["juegos_off"]) or "ninguno"
    propios = "\n".join(f"{NOMBRES_JUEGO[j]} → <#{v}>" for j, v in c["canales_juego"].items()) or "ninguno"
    recomp = ", ".join(f"{NOMBRES_JUEGO[j]} {v}" for j, v in c["recompensas_juego"].items()) or "por defecto"
    ev = f"x{c['evento_mult']} hasta <t:{int(c['evento_hasta'])}:R>" if c["evento_hasta"] > time.time() else "ninguno"
    e = _e("⚙️ Configuración de Foxy", f"**Canales**\n🎰 Casino: {ch('casino')} · 🛒 Tienda: {ch('tienda')} · 🎮 Juegos: {ch('juegos')}\n"
           f"📣 Anuncios: {ch('anuncios')} · 📝 Registros: {ch('logs')}\n\n**Juegos apagados:** {apagados}\n**Canal propio por juego:**\n{propios}\n"
           f"**Recompensas editadas:** {recomp}\n**Evento:** {ev}\n**Objetos propios:** {len(c['custom'])} · **Bloqueados:** {len(c['bloqueados'])}", inter.guild_id)
    e2 = _e("🔧 Ajustes", ajustes, inter.guild_id)
    await inter.response.send_message(embeds=[e, e2], ephemeral=True)


# ------------------------------------------------------------------ usuarios
def _quien(inter, usuario):
    return eco.usr(inter.guild_id, usuario.id)


@usuarios.command(name="dar", description="Da monedas a alguien")
async def cfg_dar(inter: discord.Interaction, usuario: discord.Member, cantidad: app_commands.Range[int, 1, 100_000_000]):
    if not await admin_ok(inter):
        return
    _quien(inter, usuario)["m"] += cantidad
    eco.guardar()
    await inter.response.send_message(f"✅ Diste {_num(cantidad)} {eco.mo(inter.guild_id)} a {usuario.mention}.", ephemeral=True)
    await eco.log_admin(inter, f"dio {_num(cantidad)} a {usuario.mention}")


@usuarios.command(name="quitar", description="Quita monedas a alguien")
async def cfg_quitar(inter: discord.Interaction, usuario: discord.Member, cantidad: app_commands.Range[int, 1, 100_000_000]):
    if not await admin_ok(inter):
        return
    u = _quien(inter, usuario)
    u["m"] = max(0, u["m"] - cantidad)
    eco.guardar()
    await inter.response.send_message(f"✅ Quitaste {_num(cantidad)} {eco.mo(inter.guild_id)} a {usuario.mention}.", ephemeral=True)
    await eco.log_admin(inter, f"quitó {_num(cantidad)} a {usuario.mention}")


@usuarios.command(name="fijar", description="Fija el saldo exacto de alguien")
async def cfg_fijar(inter: discord.Interaction, usuario: discord.Member, cantidad: app_commands.Range[int, 0, 1_000_000_000]):
    if not await admin_ok(inter):
        return
    _quien(inter, usuario)["m"] = cantidad
    eco.guardar()
    await inter.response.send_message(f"✅ Saldo de {usuario.mention}: {_num(cantidad)} {eco.mo(inter.guild_id)}", ephemeral=True)
    await eco.log_admin(inter, f"fijó el saldo de {usuario.mention} en {_num(cantidad)}")


@usuarios.command(name="reiniciar", description="Borra todos los datos de economía de una persona")
async def cfg_reiniciar(inter: discord.Interaction, usuario: discord.Member):
    if not await admin_ok(inter):
        return
    eco.srv(inter.guild_id)["u"].pop(str(usuario.id), None)
    eco.guardar()
    await inter.response.send_message(f"✅ Datos de {usuario.mention} reiniciados.", ephemeral=True)
    await eco.log_admin(inter, f"reinició los datos de {usuario.mention}")


@usuarios.command(name="usuario", description="Mira todo lo de una persona: saldo, nivel, objetos y estadísticas")
async def cfg_usuario(inter: discord.Interaction, usuario: discord.Member):
    if not await admin_ok(inter):
        return
    g = inter.guild_id
    u = _quien(inter, usuario)
    objetos = ", ".join(f"{eco.info_item(g, k)['n']} ×{n}" for k, n in u["inv"].items() if n > 0 and eco.info_item(g, k)) or "ninguno"
    await inter.response.send_message(embed=_e(f"👤 {usuario.display_name}", (
        f"{eco.mo(g)} **{_num(u['m'])}** · Nivel **{eco.nivel_de(u['xp'])}** ({u['xp']} XP)\nVictorias {u['ganadas']} · Partidas {u['jugadas']} · "
        f"Apuestas {u['casino']}\nRacha diaria {u['racha']} · Título: {u['tit'] or '—'} · Marco: {'sí' if u['marco'] else 'no'}\n"
        f"Objetos: {objetos}\nBloqueado: {'sí' if usuario.id in eco.cfg(g)['bloqueados'] else 'no'}"), g), ephemeral=True)


async def _auto_objetos(inter, actual):
    its = eco.todos_items(inter.guild_id)
    a = actual.lower()
    return [app_commands.Choice(name=v["n"][:100], value=k) for k, v in its.items() if a in k or a in v["n"].lower()][:25]


@usuarios.command(name="dar-objeto", description="Regala un objeto de la tienda")
async def cfg_dar_obj(inter: discord.Interaction, usuario: discord.Member, objeto: str, cantidad: app_commands.Range[int, 1, 1000] = 1):
    if not await admin_ok(inter):
        return
    it = eco.info_item(inter.guild_id, objeto)
    if not it:
        return await inter.response.send_message("Ese objeto no existe.", ephemeral=True)
    inv = _quien(inter, usuario)["inv"]
    inv[objeto] = inv.get(objeto, 0) + cantidad
    eco.guardar()
    await inter.response.send_message(f"✅ Diste {cantidad}× {it['n']} a {usuario.mention}.", ephemeral=True)
    await eco.log_admin(inter, f"dio {cantidad}× {it['n']} a {usuario.mention}")


@usuarios.command(name="quitar-objeto", description="Quita un objeto del inventario de alguien")
async def cfg_quitar_obj(inter: discord.Interaction, usuario: discord.Member, objeto: str, cantidad: app_commands.Range[int, 1, 1000] = 1):
    if not await admin_ok(inter):
        return
    inv = _quien(inter, usuario)["inv"]
    inv[objeto] = max(0, inv.get(objeto, 0) - cantidad)
    eco.guardar()
    await inter.response.send_message(f"✅ Quitaste {cantidad}× `{objeto}` a {usuario.mention}.", ephemeral=True)
    await eco.log_admin(inter, f"quitó {cantidad}× {objeto} a {usuario.mention}")


cfg_dar_obj.autocomplete("objeto")(_auto_objetos)
cfg_quitar_obj.autocomplete("objeto")(_auto_objetos)


@usuarios.command(name="bloquear", description="Impide que alguien use juegos, economía y casino")
async def cfg_bloquear(inter: discord.Interaction, usuario: discord.Member):
    if not await admin_ok(inter):
        return
    b = eco.cfg(inter.guild_id)["bloqueados"]
    if usuario.id not in b:
        b.append(usuario.id)
    eco.guardar()
    await inter.response.send_message(f"🚫 {usuario.mention} bloqueado.", ephemeral=True)
    await eco.log_admin(inter, f"bloqueó a {usuario.mention}")


@usuarios.command(name="desbloquear", description="Quita el bloqueo a alguien")
async def cfg_desbloquear(inter: discord.Interaction, usuario: discord.Member):
    if not await admin_ok(inter):
        return
    b = eco.cfg(inter.guild_id)["bloqueados"]
    if usuario.id in b:
        b.remove(usuario.id)
    eco.guardar()
    await inter.response.send_message(f"✅ {usuario.mention} desbloqueado.", ephemeral=True)
    await eco.log_admin(inter, f"desbloqueó a {usuario.mention}")


# ------------------------------------------------------------------ eventos y tienda
@grupo.command(name="evento", description="Evento de recompensas multiplicadas por un tiempo (0 minutos lo cancela)")
async def cfg_evento(inter: discord.Interaction, multiplicador: app_commands.Range[float, 1.0, 10.0], minutos: app_commands.Range[int, 0, 10080]):
    if not await admin_ok(inter):
        return
    c = eco.cfg(inter.guild_id)
    if minutos == 0:
        c["evento_hasta"] = 0
        msg = "🎉 Evento cancelado."
    else:
        c["evento_mult"], c["evento_hasta"] = multiplicador, time.time() + minutos * 60
        msg = f"🎉 Evento **x{multiplicador}** durante **{minutos} min**."
    eco.guardar()
    await inter.response.send_message("✅ " + msg, ephemeral=True)
    await eco.log_admin(inter, msg)
    if minutos:
        await eco.anunciar(inter.client, inter.guild_id, f"🎉 **¡Evento de Foxy!** Las recompensas de los juegos valen **x{multiplicador}** durante {minutos} minutos. ¡A jugar! `/juegos lista`")


TIPO_ITEM = [app_commands.Choice(name=n, value=v) for n, v in [
    ("Objeto", "obj"), ("Marco de perfil", "marco"), ("Fondo de perfil", "fondo"), ("Título", "titulo"), ("Estilo (fondo + marco)", "estilo")]]


def _hex(v):
    if v is None:
        return None
    v = v.strip().lstrip("#")
    if not re.fullmatch(r"[0-9a-fA-F]{6}", v):
        raise ValueError
    return "#" + v.lower()


@tienda.command(name="crear", description="Crea marcos, fondos, títulos, estilos, objetos o roles para la tienda")
@app_commands.choices(tipo=TIPO_ITEM)
@app_commands.describe(nombre="Nombre (puede llevar emoji)", precio="Precio", descripcion="Qué es", tipo="Tipo de objeto",
                       texto_titulo="Solo título: el texto que aparece", c1="Color 1 (hex, ej. #f97316)", c2="Color 2 (hex)",
                       c3="Solo estilo: color 3 del marco", c4="Solo estilo: color 4 del marco", rol="Rol que se entrega (opcional)")
async def cfg_tienda_crear(inter: discord.Interaction, nombre: str, precio: app_commands.Range[int, 1, 100000000], descripcion: str,
                           tipo: Optional[app_commands.Choice[str]] = None, texto_titulo: Optional[str] = None,
                           c1: Optional[str] = None, c2: Optional[str] = None, c3: Optional[str] = None, c4: Optional[str] = None,
                           rol: Optional[discord.Role] = None):
    if not await admin_ok(inter):
        return
    t = tipo.value if tipo else "obj"
    try:
        c1_, c2_, c3_, c4_ = (_hex(x) for x in (c1, c2, c3, c4))
    except ValueError:
        return await inter.response.send_message("Los colores van en hex, por ejemplo `#f97316`.", ephemeral=True)
    err = None
    if t in ("marco", "fondo") and not (c1_ and c2_):
        err = "Este tipo necesita **c1** y **c2**."
    elif t == "estilo" and not (c1_ and c2_ and c3_ and c4_):
        err = "El estilo necesita **c1, c2, c3 y c4**."
    elif t == "titulo" and not texto_titulo:
        err = "Escribe el texto del título en **texto_titulo**."
    elif rol and (rol.is_default() or rol.managed):
        err = "Ese rol no se puede entregar desde la tienda."
    if err:
        return await inter.response.send_message(err, ephemeral=True)
    c = eco.cfg(inter.guild_id)
    if len(c["custom"]) >= 40:
        return await inter.response.send_message("Máximo 40 objetos propios. Borra alguno con `/foxy-admin tienda borrar`.", ephemeral=True)
    k = f"c{int(time.time() * 1000)}{random.randint(0, 999)}"
    it = {"n": nombre[:80], "p": precio, "d": descripcion[:100], "tipo": t, "rol": rol.id if rol else None}
    if t == "titulo":
        it["titulo"] = texto_titulo[:30]
    for key, val in (("c1", c1_), ("c2", c2_), ("c3", c3_), ("c4", c4_)):
        if val:
            it[key] = val
    c["custom"][k] = it
    eco.guardar()
    await inter.response.send_message(f"✅ Creado **{it['n']}** por {_num(precio)} en la categoría de su tipo.", ephemeral=True)
    await eco.log_admin(inter, f"creó {it['n']} ({t}) por {_num(precio)}")


@grupo.command(name="fuente", description="Tipo de letra de las imágenes (perfil, tienda, juegos)")
@app_commands.choices(letra=[app_commands.Choice(name="Sans (moderna)", value="sans"), app_commands.Choice(name="Serif (clásica)", value="serif"),
                             app_commands.Choice(name="Mono (estilo código)", value="mono")])
async def cfg_fuente(inter: discord.Interaction, letra: app_commands.Choice[str]):
    if not await admin_ok(inter):
        return
    eco.cfg(inter.guild_id)["fuente"] = letra.value
    eco.guardar()
    await inter.response.send_message(f"✅ Letra: **{letra.name}**.", ephemeral=True)


async def _auto_propios(inter, actual):
    a = actual.lower()
    return [app_commands.Choice(name=v["n"][:100], value=k) for k, v in eco.cfg(inter.guild_id)["custom"].items() if a in v["n"].lower()][:25]


@tienda.command(name="borrar", description="Borra un objeto de tienda propio")
async def cfg_tienda_borrar(inter: discord.Interaction, objeto: str):
    if not await admin_ok(inter):
        return
    it = eco.cfg(inter.guild_id)["custom"].pop(objeto, None)
    eco.guardar()
    await inter.response.send_message(f"✅ Borrado {it['n']}." if it else "No encontré ese objeto.", ephemeral=True)
    if it:
        await eco.log_admin(inter, f"borró el objeto {it['n']}")


cfg_tienda_borrar.autocomplete("objeto")(_auto_propios)


@tienda.command(name="precio", description="Cambia el precio de cualquier objeto de la tienda")
async def cfg_precio(inter: discord.Interaction, objeto: str, precio: app_commands.Range[int, 1, 100_000_000]):
    if not await admin_ok(inter):
        return
    it = eco.info_item(inter.guild_id, objeto)
    if not it:
        return await inter.response.send_message("Ese objeto no existe.", ephemeral=True)
    eco.cfg(inter.guild_id)["precios"][objeto] = precio
    eco.guardar()
    await inter.response.send_message(f"✅ {it['n']}: {_num(precio)} {eco.mo(inter.guild_id)}", ephemeral=True)
    await eco.log_admin(inter, f"precio de {it['n']} → {_num(precio)}")


cfg_precio.autocomplete("objeto")(_auto_objetos)


@tienda.command(name="objeto", description="Muestra u oculta un objeto de fábrica en la tienda")
@app_commands.describe(objeto="Objeto de fábrica (empieza a escribir para buscarlo)", disponible="Si está a la venta o no")
async def cfg_objeto(inter: discord.Interaction, objeto: str, disponible: bool):
    if not await admin_ok(inter):
        return
    if objeto not in eco.ITEMS:
        return await inter.response.send_message("Ese objeto de fábrica no existe. Usa el autocompletado.", ephemeral=True)
    nombre = eco.ITEMS[objeto]["n"]
    off = eco.cfg(inter.guild_id)["items_off"]
    if disponible and objeto in off:
        off.remove(objeto)
    elif not disponible and objeto not in off:
        off.append(objeto)
    eco.guardar()
    await inter.response.send_message(f"✅ {nombre}: {'a la venta' if disponible else 'oculto'}.", ephemeral=True)
    await eco.log_admin(inter, f"{nombre} {'a la venta' if disponible else 'oculto'}")


async def _auto_fabrica(inter, actual):
    a = actual.lower()
    return [app_commands.Choice(name=v["n"][:100], value=k) for k, v in eco.ITEMS.items() if a in k or a in v["n"].lower()][:25]


cfg_objeto.autocomplete("objeto")(_auto_fabrica)


# ------------------------------------------------------------------ copias y reinicio
@grupo.command(name="exportar", description="Descarga toda la economía de este servidor en un archivo")
async def cfg_exportar(inter: discord.Interaction):
    if not await admin_ok(inter):
        return
    datos = json.dumps(eco.srv(inter.guild_id), ensure_ascii=False, indent=1).encode("utf-8")
    await inter.response.send_message("📦 Copia de la economía del servidor:", file=discord.File(io.BytesIO(datos), filename="foxy_economia.json"), ephemeral=True)


class ConfirmarReinicio(discord.ui.View):
    def __init__(self, uid):
        super().__init__(timeout=60)
        self.uid = uid

    @discord.ui.button(label="Sí, borrar todo", style=discord.ButtonStyle.danger)
    async def si(self, inter, button):
        if inter.user.id != self.uid:
            return await inter.response.send_message("No es tu confirmación.", ephemeral=True)
        eco.srv(inter.guild_id)["u"] = {}
        eco.guardar()
        self.stop()
        await inter.response.edit_message(content="🗑️ Economía del servidor reiniciada.", view=None)
        await eco.log_admin(inter, "reinició TODA la economía del servidor")

    @discord.ui.button(label="Cancelar", style=discord.ButtonStyle.secondary)
    async def no(self, inter, button):
        self.stop()
        await inter.response.edit_message(content="Cancelado.", view=None)


@grupo.command(name="reiniciar-servidor", description="⚠️ Borra el saldo y los datos de TODAS las personas")
async def cfg_reiniciar_servidor(inter: discord.Interaction):
    if not await admin_ok(inter):
        return
    await inter.response.send_message("⚠️ Esto borra el dinero, objetos y estadísticas de **todas** las personas. ¿Seguro?", view=ConfirmarReinicio(inter.user.id), ephemeral=True)


# ------------------------------------------------------------------ publicidad
def banner_imagen(servidores=0, juegos=15):
    im = Image.new("RGB", (900, 320), "#1e1b4b")
    d = ImageDraw.Draw(im)
    for i in range(0, 900, 6):
        d.line([i, 0, i - 120, 320], fill=(30 + i // 30, 27, 75 + i // 20), width=6)
    fox = [("#F97316", [(31, 29), (46, 41), (62, 41), (77, 29), (79, 53), (54, 81), (29, 53)]), ("#7C2D12", [(34, 35), (43, 43), (35, 48)]),
           ("#7C2D12", [(74, 35), (65, 43), (73, 48)]), ("#FFF7ED", [(29, 53), (45, 57), (54, 81)]), ("#FFF7ED", [(79, 53), (63, 57), (54, 81)]),
           ("#1E1B2E", [(39, 51), (48, 54), (42, 57)]), ("#1E1B2E", [(69, 51), (60, 54), (66, 57)]), ("#1E1B2E", [(49, 73), (59, 73), (54, 81)])]
    for col, pts in fox:
        d.polygon([(40 + (x - 20) * 4.4, 14 + (y - 20) * 4.4) for x, y in pts], fill=col)
    try:
        f1, f2, f3 = (ImageFont.truetype("/system/fonts/Roboto-Bold.ttf", s) for s in (64, 28, 22))
    except Exception:
        try:
            f1, f2, f3 = (ImageFont.load_default(size=s) for s in (64, 28, 22))
        except Exception:
            f1 = f2 = f3 = ImageFont.load_default()
    d.text((330, 50), "Foxy Bot", fill="white", font=f1)
    d.text((330, 130), f"{juegos} juegos · casino · tienda · UNO con bots", fill="#fdba74", font=f2)
    d.text((330, 180), "Gana Foxcoins, sube de nivel y compra roles", fill="#e0e7ff", font=f2)
    d.text((330, 250), f"/juegos lista   ·   /diario   ·   {servidores} servidores" if servidores else "/juegos lista   ·   /diario", fill="#c7d2fe", font=f3)
    return im


def _archivo(im, nombre):
    b = io.BytesIO()
    im.save(b, "PNG")
    b.seek(0)
    return discord.File(b, filename=nombre)


def enlaces_invitacion(client):
    base = f"https://discord.com/oauth2/authorize?client_id={client.user.id}&scope=bot%20applications.commands&permissions="
    return base + "379904", base + "268815360"


def vista_invitar(client):
    basico, completo = enlaces_invitacion(client)
    v = discord.ui.View(timeout=None)
    v.add_item(discord.ui.Button(style=discord.ButtonStyle.link, label="Invitar a Foxy Bot", url=basico))
    v.add_item(discord.ui.Button(style=discord.ButtonStyle.link, label="Invitar (con tienda de roles)", url=completo))
    g = eco.glob()
    if g["soporte"].startswith("http"):
        v.add_item(discord.ui.Button(style=discord.ButtonStyle.link, label="Servidor de soporte", url=g["soporte"]))
    if g["web"].startswith("http"):
        v.add_item(discord.ui.Button(style=discord.ButtonStyle.link, label="Página web", url=g["web"]))
    return v


async def _enviar_promo(inter_o_canal, client, destino=None):
    e = discord.Embed(title="🦊 ¡Conoce a Foxy Bot!", color=eco.NARANJA, description=(
        "**15 juegos** para jugar con tu comunidad, con 3 dificultades:\n"
        "♟️ Ajedrez · 🎲 Dominó · 🔤 Ahorcado · 🟩 Wordle · 🃏 UNO con bots · 🕵️ Adivina quién · 🂡 Solitario\n"
        "⭕ Tres en raya · 🔴 Conecta 4 · 🧠 Memoria · ❓ Trivia · 🂠 Blackjack · 🔐 Mastermind · 🎴 Mayor o menor · 💣 Buscaminas\n\n"
        "💰 **Gana monedas**, sube de nivel y gástalas en la **tienda** (¡hasta roles!)\n"
        "🎰 **Casino**: tragaperras, ruleta, crash, dados y blackjack\n\n"
        "Empieza con `/juegos lista` y reclama `/diario`."))
    kw = {"embed": e, "view": vista_invitar(client)}
    if Image:
        e.set_image(url="attachment://foxy.png")
        kw["file"] = _archivo(banner_imagen(len(client.guilds)), "foxy.png")
    await destino.send(**kw)


@grupo.command(name="promocion", description="Publica un anuncio de Foxy Bot con imagen y botón de invitación")
async def cfg_promocion(inter: discord.Interaction, canal: discord.TextChannel):
    if not await admin_ok(inter):
        return
    try:
        await _enviar_promo(inter, inter.client, canal)
    except Exception:
        return await inter.response.send_message("No pude escribir en ese canal (permisos).", ephemeral=True)
    await inter.response.send_message(f"✅ Anuncio publicado en {canal.mention}.", ephemeral=True)
    await eco.log_admin(inter, f"publicó el anuncio de Foxy en {canal.mention}")


@app_commands.command(name="invitar", description="Invita a Foxy Bot a tu servidor")
async def cmd_invitar(inter: discord.Interaction):
    await inter.response.send_message(embed=discord.Embed(title="🦊 Invita a Foxy Bot", color=eco.NARANJA,
                                                          description="15 juegos, casino, tienda y economía. ¡Gratis!"), view=vista_invitar(inter.client))


@app_commands.command(name="soporte", description="Ayuda, novedades y contacto de Foxy Bot")
async def cmd_soporte(inter: discord.Interaction):
    g = eco.glob()
    txt = ("Usa `/foxy ayuda` para ver cómo se juega y `/juegos lista` para todos los juegos.\n"
           "Los administradores configuran todo con `/foxy-admin`.")
    if g["soporte"]:
        txt += f"\n\n💬 Soporte: {g['soporte']}"
    await inter.response.send_message(embed=discord.Embed(title="🛟 Soporte de Foxy", description=txt, color=eco.NARANJA), view=vista_invitar(inter.client), ephemeral=True)


@app_commands.command(name="novedades", description="Qué hay de nuevo en Foxy Bot")
async def cmd_novedades(inter: discord.Interaction):
    g = eco.glob()
    txt = g["novedades"] or ("• 12 juegos nuevos con 3 dificultades\n• UNO con bots y revancha\n• Economía, tienda con roles y casino\n"
                             "• Panel de administración completo: `/foxy-admin`")
    await inter.response.send_message(embed=discord.Embed(title="🆕 Novedades", description=txt, color=eco.NARANJA))


@app_commands.command(name="estadisticas", description="Números de Foxy Bot: servidores, jugadores y partidas")
async def cmd_estadisticas(inter: discord.Interaction):
    cl = inter.client
    partidas = sum(u.get("jugadas", 0) for s in eco._cargar()["g"].values() for u in s["u"].values())
    jug = sum(len(s["u"]) for s in eco._cargar()["g"].values())
    e = discord.Embed(title="📊 Foxy Bot en números", color=eco.NARANJA,
                      description=f"🌐 **{len(cl.guilds)}** servidores\n👥 **{jug}** jugadores con cuenta\n🎮 **{partidas}** partidas jugadas\n🕹️ **15** juegos")
    await inter.response.send_message(embed=e)


# ------------------------------------------------------------------ dueño del bot
dueno = app_commands.Group(name="foxy-owner-config", description="Solo para el dueño del bot: enlaces, novedades y estados",
                           default_permissions=discord.Permissions(administrator=True))


async def es_dueno(inter):
    app = await inter.client.application_info()
    ids = {app.owner.id} | ({m.id for m in app.team.members} if app.team else set())
    if inter.user.id in ids:
        return True
    await inter.response.send_message("Solo el dueño del bot puede usar esto.", ephemeral=True)
    return False


@dueno.command(name="enlaces", description="Pon el enlace de tu web y de tu servidor de soporte")
async def dueno_enlaces(inter: discord.Interaction, soporte: Optional[str] = None, web: Optional[str] = None):
    if not await es_dueno(inter):
        return
    g = eco.glob()
    if soporte is not None:
        g["soporte"] = soporte.strip()
    if web is not None:
        g["web"] = web.strip()
    eco.guardar()
    await inter.response.send_message(f"✅ Soporte: {g['soporte'] or '—'} · Web: {g['web'] or '—'}", ephemeral=True)


@dueno.command(name="novedades", description="Texto de /novedades (vacío = el de fábrica)")
async def dueno_novedades(inter: discord.Interaction, texto: Optional[str] = None):
    if not await es_dueno(inter):
        return
    eco.glob()["novedades"] = texto or ""
    eco.guardar()
    await inter.response.send_message("✅ Novedades actualizadas.", ephemeral=True)


@dueno.command(name="estados", description="Frases que Foxy muestra como estado, separadas por | (vacío = por defecto)")
async def dueno_estados(inter: discord.Interaction, frases: Optional[str] = None):
    if not await es_dueno(inter):
        return
    eco.glob()["estados"] = [f.strip()[:100] for f in (frases or "").split("|") if f.strip()][:10]
    eco.guardar()
    await inter.response.send_message("✅ Estados actualizados.", ephemeral=True)


def estados():
    base = ["/juegos lista · 15 juegos", "/uno crear · UNO con bots", "/diario · reclama tus monedas", "/casino · tragaperras, ruleta y crash",
            "/tienda · compra roles y mejoras"]
    return eco.glob()["estados"] or base


async def bienvenida(client, guild):
    """Mensaje al entrar a un servidor nuevo, con la guía rápida."""
    canal = guild.system_channel
    if canal is None or not canal.permissions_for(guild.me).send_messages:
        canal = next((c for c in guild.text_channels if c.permissions_for(guild.me).send_messages), None)
    if canal is None:
        return
    e = discord.Embed(title="🦊 ¡Gracias por invitar a Foxy Bot!", color=eco.NARANJA, description=(
        "**Empezar:** `/juegos lista` · `/diario` · `/foxy ayuda`\n"
        "**Administradores:** `/foxy-admin ver` muestra todo lo que puedes editar: canales, juegos, tienda con roles, "
        "recompensas, casino y eventos.\n**Tip:** elige los canales con `/foxy-admin canal`."))
    kw = {"embed": e}
    if Image:
        e.set_image(url="attachment://foxy.png")
        kw["file"] = _archivo(banner_imagen(len(client.guilds)), "foxy.png")
    try:
        await canal.send(**kw)
    except Exception:
        pass


TIPO_LOGRO = [app_commands.Choice(name=n, value=v) for n, v in [
    ("Victorias totales", "victorias"), ("Partidas jugadas", "partidas"), ("Nivel", "nivel"), ("Saldo actual", "saldo"),
    ("Racha diaria", "racha"), ("Apuestas en el casino", "apuestas"), ("Victorias en un juego concreto", "juego")]]


@logros.command(name="crear", description="Crea un logro que da monedas al cumplir una meta")
@app_commands.choices(tipo=TIPO_LOGRO, juego=JUEGO_OPC)
@app_commands.describe(nombre="Nombre del logro", meta="Cantidad necesaria", premio="Monedas al conseguirlo",
                       juego="Solo para «Victorias en un juego concreto»")
async def cfg_logro_crear(inter: discord.Interaction, nombre: str, tipo: app_commands.Choice[str],
                          meta: app_commands.Range[int, 1, 1000000000], premio: app_commands.Range[int, 0, 100000000],
                          juego: Optional[app_commands.Choice[str]] = None):
    if not await admin_ok(inter):
        return
    if tipo.value == "juego" and juego is None:
        return await inter.response.send_message("Elige el juego en el campo «juego».", ephemeral=True)
    lista = eco.cfg(inter.guild_id)["logros"]
    if len(lista) >= 30:
        return await inter.response.send_message("Máximo 30 logros. Borra alguno con `/foxy-admin logros borrar`.", ephemeral=True)
    lid = f"l{int(time.time() * 1000)}{random.randint(0, 999)}"
    lista.append({"id": lid, "nombre": nombre[:40], "tipo": tipo.value, "meta": meta, "premio": premio,
                  "juego": juego.value if juego else None})
    eco.guardar()
    await inter.response.send_message(f"✅ Logro **{nombre[:40]}** creado: {tipo.name.lower()} ≥ {_num(meta)}, premio {_num(premio)}.", ephemeral=True)
    await eco.log_admin(inter, f"creó el logro {nombre[:40]}")


async def _auto_logros(inter, actual):
    return [app_commands.Choice(name=l["nombre"][:100], value=l["id"]) for l in eco.cfg(inter.guild_id)["logros"]
            if actual.lower() in l["nombre"].lower()][:25]


@logros.command(name="borrar", description="Borra un logro del servidor")
async def cfg_logro_borrar(inter: discord.Interaction, logro: str):
    if not await admin_ok(inter):
        return
    lista = eco.cfg(inter.guild_id)["logros"]
    antes = len(lista)
    lista[:] = [l for l in lista if l["id"] != logro]
    eco.guardar()
    if len(lista) < antes:
        await inter.response.send_message("✅ Logro borrado.", ephemeral=True)
        await eco.log_admin(inter, "borró un logro")
    else:
        await inter.response.send_message("No encontré ese logro.", ephemeral=True)


cfg_logro_borrar.autocomplete("logro")(_auto_logros)


async def _ids_dueno(client):
    app = await client.application_info()
    return {app.owner.id} | ({m.id for m in app.team.members} if app.team else set())


async def owner_ok(inter):
    if inter.guild is not None and inter.guild.owner_id == inter.user.id:
        return True
    if inter.user.id in await _ids_dueno(inter.client):
        return True
    await inter.response.send_message("Solo el dueño del servidor o del bot puede usar esto.", ephemeral=True)
    return False


@dueno.command(name="admin-rol", description="Da o quita a un rol el permiso de usar /foxy-admin")
@app_commands.choices(accion=[app_commands.Choice(name="Dar permiso", value="dar"), app_commands.Choice(name="Quitar permiso", value="quitar")])
async def dueno_admin_rol(inter: discord.Interaction, rol: discord.Role, accion: app_commands.Choice[str]):
    if not await owner_ok(inter):
        return
    lista = eco.cfg(inter.guild_id)["roles_admin"]
    if accion.value == "dar" and rol.id not in lista:
        lista.append(rol.id)
    elif accion.value == "quitar" and rol.id in lista:
        lista.remove(rol.id)
    eco.guardar()
    txt = "ahora puede" if accion.value == "dar" else "ya no puede"
    await inter.response.send_message(f"✅ {rol.mention} {txt} usar `/foxy-admin`.", ephemeral=True,
                                      allowed_mentions=discord.AllowedMentions.none())


@dueno.command(name="ver-roles", description="Roles que pueden usar /foxy-admin en este servidor")
async def dueno_ver_roles(inter: discord.Interaction):
    if not await owner_ok(inter):
        return
    ids = eco.cfg(inter.guild_id)["roles_admin"]
    txt = " ".join(f"<@&{i}>" for i in ids) or "Ninguno: solo quien tiene Gestionar servidor."
    await inter.response.send_message(f"🛡️ Roles con permiso de administrador de Foxy:\n{txt}", ephemeral=True,
                                      allowed_mentions=discord.AllowedMentions.none())


def grupos():
    return [grupo, cmd_invitar, cmd_soporte, cmd_novedades, cmd_estadisticas, dueno]
''',
    'retos': r'''"""Foxy Bot — retos asíncronos: tres en raya por turnos, sin límite de tiempo."""
import random
import time

import discord
from discord import app_commands

import economia as eco

LINEAS = [(0, 1, 2), (3, 4, 5), (6, 7, 8), (0, 3, 6), (1, 4, 7), (2, 5, 8), (0, 4, 8), (2, 4, 6)]


def _ganador(t):
    for a, b, c in LINEAS:
        if t[a] and t[a] == t[b] == t[c]:
            return t[a]
    return None


def _todos(gid):
    return eco.srv(gid).setdefault("retos", {})


def _emb(gid, rid, st, extra=""):
    j = st["j"]
    if st["estado"] == "pendiente":
        desc = f"<@{j[0]}> reta a <@{j[1]}> al **tres en raya**.\n<@{j[1]}>, ¿aceptas?"
    elif st["estado"] == "fin":
        desc = f"🏆 Ganó <@{st['ganador']}>" if st["ganador"] else "🤝 Empate"
    else:
        desc = f"Turno de <@{j[st['turno']]}> ({'❌' if st['turno'] == 0 else '⭕'})"
    if extra:
        desc += "\n\n" + extra
    e = discord.Embed(title="⭕ Reto · Tres en raya", description=desc, color=eco.color(gid))
    e.set_footer(text=f"Sin límite de tiempo · reto {rid[-6:]}")
    return e


class BtnCasilla(discord.ui.Button):
    def __init__(self, gid, rid, i, st):
        v = st["t"][i] if st else None
        label = "❌" if v == "X" else "⭕" if v == "O" else str(i + 1)
        style = discord.ButtonStyle.danger if v == "X" else discord.ButtonStyle.primary if v == "O" else discord.ButtonStyle.secondary
        activo = bool(st) and st["estado"] == "jugando" and not v
        super().__init__(label=label, style=style, row=i // 3, custom_id=f"reto:{gid}:{rid}:{i}", disabled=not activo)
        self.gid, self.rid, self.i = gid, rid, i

    async def callback(self, inter):
        await jugar(inter, self.gid, self.rid, self.i)


class VistaTablero(discord.ui.View):
    def __init__(self, gid, rid, st=None):
        super().__init__(timeout=None)
        st = st or _todos(gid).get(rid)
        for i in range(9):
            self.add_item(BtnCasilla(gid, rid, i, st))


class BtnReq(discord.ui.Button):
    def __init__(self, gid, rid, accion):
        super().__init__(label="✅ Aceptar" if accion == "acc" else "❌ Rechazar",
                         style=discord.ButtonStyle.success if accion == "acc" else discord.ButtonStyle.danger,
                         custom_id=f"reto:{accion}:{gid}:{rid}")
        self.gid, self.rid, self.accion = gid, rid, accion

    async def callback(self, inter):
        await responder_req(inter, self.gid, self.rid, self.accion)


class VistaReq(discord.ui.View):
    def __init__(self, gid, rid):
        super().__init__(timeout=None)
        self.add_item(BtnReq(gid, rid, "acc"))
        self.add_item(BtnReq(gid, rid, "no"))


async def responder_req(inter, gid, rid, accion):
    st = _todos(gid).get(rid)
    if not st or st["estado"] != "pendiente":
        return await inter.response.send_message("Este reto ya no está pendiente.", ephemeral=True)
    if inter.user.id != st["j"][1]:
        return await inter.response.send_message("Solo la persona retada puede responder.", ephemeral=True)
    if accion == "no":
        _todos(gid).pop(rid, None)
        eco.guardar()
        return await inter.response.edit_message(content="❌ Reto rechazado.", view=None)
    st["estado"] = "jugando"
    eco.guardar()
    await inter.response.edit_message(embed=_emb(gid, rid, st, "¡Empieza la partida! Juega cuando quieras, no hay prisa."),
                                      view=VistaTablero(gid, rid, st))


async def jugar(inter, gid, rid, i):
    st = _todos(gid).get(rid)
    if not st or st["estado"] != "jugando":
        return await inter.response.send_message("Este reto ya terminó.", ephemeral=True)
    if inter.user.id != st["j"][st["turno"]]:
        return await inter.response.send_message("Todavía no es tu turno. Vuelve cuando quieras 🦊", ephemeral=True)
    if st["t"][i]:
        return await inter.response.send_message("Esa casilla ya está ocupada.", ephemeral=True)
    st["t"][i] = "X" if st["turno"] == 0 else "O"
    extra = ""
    g = _ganador(st["t"])
    if g:
        st["estado"] = "fin"
        ganador = st["j"][0 if g == "X" else 1]
        perdedor = st["j"][1 if g == "X" else 0]
        st["ganador"] = ganador
        extra = eco.premio_txt(gid, ganador, "tresenraya", "normal", 30)
        eco.derrota(gid, perdedor)
    elif None not in st["t"]:
        st["estado"] = "fin"
        extra = "Empate: nadie gana monedas."
    else:
        st["turno"] = 1 - st["turno"]
    eco.guardar()
    await inter.response.edit_message(embed=_emb(gid, rid, st, extra), view=VistaTablero(gid, rid, st))


reto = app_commands.Group(name="reto", description="Retos por turnos: juega cuando quieras, sin límite de tiempo", guild_only=True)


@reto.command(name="tresenraya", description="Reta a alguien a tres en raya (sin límite de tiempo)")
@app_commands.describe(rival="Persona a retar")
async def reto_ttt(inter: discord.Interaction, rival: discord.Member):
    if not await eco.canal_ok(inter, "juegos", "tresenraya"):
        return
    if rival.bot or rival.id == inter.user.id:
        return await inter.response.send_message("Elige a otra persona.", ephemeral=True)
    gid = inter.guild_id
    rid = f"{int(time.time() * 1000)}{random.randint(10, 99)}"
    st = {"j": [inter.user.id, rival.id], "t": [None] * 9, "turno": 0, "estado": "pendiente", "ganador": None,
          "canal": inter.channel_id, "msg": None}
    _todos(gid)[rid] = st
    eco.guardar()
    await inter.response.send_message(content=rival.mention, embed=_emb(gid, rid, st), view=VistaReq(gid, rid))
    st["msg"] = (await inter.original_response()).id
    eco.guardar()


@reto.command(name="lista", description="Tus retos abiertos y de quién es el turno")
async def reto_lista(inter: discord.Interaction):
    gid = inter.guild_id
    filas = []
    for rid, st in _todos(gid).items():
        if st["estado"] == "fin" or inter.user.id not in st["j"]:
            continue
        rival = st["j"][1] if st["j"][0] == inter.user.id else st["j"][0]
        if st["estado"] == "pendiente":
            estado = "te toca aceptar" if inter.user.id == st["j"][1] else "esperando respuesta"
        else:
            estado = "¡tu turno!" if inter.user.id == st["j"][st["turno"]] else "turno del rival"
        link = f"https://discord.com/channels/{gid}/{st['canal']}/{st['msg']}" if st.get("msg") else ""
        filas.append(f"• vs <@{rival}> · {estado}" + (f" · [ir al reto]({link})" if link else ""))
    await inter.response.send_message("\n".join(filas) or "No tienes retos abiertos.", ephemeral=True)


def registrar(bot):
    """Vuelve a enganchar los botones de los retos abiertos tras un reinicio."""
    for gid_s, s in eco._cargar()["g"].items():
        for rid, st in s.get("retos", {}).items():
            if st["estado"] == "fin":
                continue
            gid = int(gid_s)
            if st["estado"] == "pendiente":
                bot.add_view(VistaReq(gid, rid))
            else:
                bot.add_view(VistaTablero(gid, rid, st))


def grupos():
    return [reto]
''',
    'domino': r'''"""
domino.py v3: dominó de muerte con reglas reales.
- 2 jugadores (1 contra 1) o 4 (2 contra 2), con bots de 3 dificultades.
- Robar, Jugar pieza y Paso según las reglas: solo se roba si no hay ficha que encaje y queda pozo.
- Estilos de fichas, tiempo de partida y dibujo de la mesa con fichas reales.
"""
import asyncio
import economia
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
try:
    from PIL import Image, ImageDraw
except Exception:  # Android: Pillow no está disponible; se usa texto
    Image = ImageDraw = None

DATA_DIR = os.environ.get("DATA_DIR", os.path.dirname(os.path.abspath(__file__)))
RUTA_CFG = os.path.join(DATA_DIR, "config_domino.json")
RUTA_STATS = os.path.join(DATA_DIR, "stats_domino.json")

CFG_DEFECTO = {"canal_id": None, "rol_id": None, "max_partidas": 3, "ping_turno": True,
               "permitir_bots": True, "estadisticas": True, "timeout_min": 15, "estilo": "clasico"}
OPCIONES_BOOL = {
    "ping_turno": "Mencionar al jugador cuando le toca",
    "permitir_bots": "Rellenar asientos libres con bots",
    "estadisticas": "Guardar victorias y ranking",
}
DURACIONES = {0: "Sin límite", 10: "Rápida (10 min)", 20: "Normal (20 min)", 40: "Larga (40 min)"}
DIFICULTADES = {"medio": "Medio", "dificil": "Difícil"}
FICHAS = [(a, b) for a in range(7) for b in range(a, 7)]

# ----------------------------------------------------------------------------
# ESTILOS DE FICHAS
# ----------------------------------------------------------------------------
ESTILOS = {
    "clasico": {"nombre": "Clásico marfil", "cara": "#f8f4e3", "pip": "#1b1b1b", "borde": "#4a3a22",
                "linea": "#5a4a30", "sombra": "#0d3b1c", "mesa": "#1e6b34"},
    "negro": {"nombre": "Negro", "cara": "#1f1f1f", "pip": "#f2f2f2", "borde": "#000000",
              "linea": "#777777", "sombra": "#0a2614", "mesa": "#0d4a24"},
    "azul": {"nombre": "Azul", "cara": "#1d4f9c", "pip": "#ffffff", "borde": "#0a2a57",
             "linea": "#8fb8ff", "sombra": "#0d3b1c", "mesa": "#1e6b34"},
    "madera": {"nombre": "Madera", "cara": "#c48a4f", "pip": "#2b1505", "borde": "#5a3212",
               "linea": "#6b3d18", "sombra": "#0d3b1c", "mesa": "#24553a"},
}

# ----------------------------------------------------------------------------
# DIBUJO
# ----------------------------------------------------------------------------
S = 56           # lado de una mitad de ficha en píxeles
ANCHO = 1000     # ancho máximo de la mesa
PIPS = {0: [], 1: [(1, 1)], 2: [(0, 0), (2, 2)], 3: [(0, 0), (1, 1), (2, 2)],
        4: [(0, 0), (0, 2), (2, 0), (2, 2)], 5: [(0, 0), (0, 2), (1, 1), (2, 0), (2, 2)],
        6: [(0, 0), (0, 1), (0, 2), (2, 0), (2, 1), (2, 2)]}


def _media(d, x, y, lado, valor, est):
    c = lado / 3
    r = c * 0.3
    for gx, gy in PIPS[valor]:
        cx, cy = x + c * gx + c / 2, y + c * gy + c / 2
        d.ellipse((cx - r, cy - r, cx + r, cy + r), fill=est["pip"])


def _ficha(d, x, y, a, b, vertical, est):
    w, h = (S, 2 * S) if vertical else (2 * S, S)
    d.rounded_rectangle((x + 4, y + 5, x + w + 4, y + h + 5), radius=10, fill=est["sombra"])
    d.rounded_rectangle((x, y, x + w, y + h), radius=10, fill=est["cara"], outline=est["borde"], width=3)
    if vertical:
        d.line((x + 6, y + S, x + S - 6, y + S), fill=est["linea"], width=3)
        _media(d, x + 6, y + 6, S - 12, a, est)
        _media(d, x + 6, y + S + 6, S - 12, b, est)
    else:
        d.line((x + S, y + 6, x + S, y + S - 6), fill=est["linea"], width=3)
        _media(d, x + 6, y + 6, S - 12, a, est)
        _media(d, x + S + 6, y + 6, S - 12, b, est)


def _layout(fichas, ancho):
    """Fichas en filas de izquierda a derecha. Los dobles van en vertical, como en el juego real."""
    pos, x, y = [], 0, 0
    for a, b in fichas:
        doble = a == b
        w = S if doble else 2 * S
        if x + w > ancho:
            y += 2 * S + 14
            x = 0
        pos.append((x, y, a, b, doble))
        x += w + 8
    return pos, y + 2 * S


def render_fichas(fichas, estilo: str) -> Optional[bytes]:
    if not fichas or Image is None:
        return None
    est = ESTILOS.get(estilo, ESTILOS["clasico"])
    pos, alto = _layout(fichas, ANCHO)
    img = Image.new("RGB", (ANCHO + 24, alto + 24), est["mesa"])
    d = ImageDraw.Draw(img)
    for x, y, a, b, doble in pos:
        # los dobles van en vertical y centrados en su fila; las demás, a media altura
        ty = y if doble else y + S // 2
        _ficha(d, 12 + x, 12 + ty, a, b, doble, est)
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


# ----------------------------------------------------------------------------
# CONFIG Y ESTADÍSTICAS
# ----------------------------------------------------------------------------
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
_bot = None


def get_cfg(gid) -> dict:
    return {**CFG_DEFECTO, **CONFIGS.get(str(gid), {})}


def set_cfg(gid, **cambios):
    cfg = get_cfg(gid)
    cfg.update(cambios)
    CONFIGS[str(gid)] = cfg
    _guardar(RUTA_CFG, CONFIGS)


def fmt(f) -> str:
    return f"[{f[0]}|{f[1]}]"


def _orientar(f, v):
    a, b = f
    return (b, a) if a == v else (a, b)


def _norm(f):
    return (min(f), max(f))


# ----------------------------------------------------------------------------
# REGLAS
# ----------------------------------------------------------------------------
class Partida:
    def __init__(self, gid, canal_id, n, uid, nombre, dificultad="medio", estilo="clasico", duracion=0):
        self.gid, self.canal_id, self.n = gid, canal_id, n
        self.dificultad, self.estilo, self.duracion = dificultad, estilo, duracion
        self.asientos = [None] * n
        self.asientos[0] = {"uid": uid, "bot": False, "nombre": nombre}
        self.started = False
        self.manos = [[] for _ in range(n)]
        self.pozo, self.mesa = [], []
        self.extremos, self.abrir = None, None
        self.turno, self.pases, self.ganador, self.fin = 0, 0, None, None
        self.fin_at = None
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

    def es_bot(self, i) -> bool:
        return bool(self.asientos[i]["bot"])

    def seat_de(self, uid) -> Optional[int]:
        for i, a in enumerate(self.asientos):
            if a and not a["bot"] and a["uid"] == uid:
                return i
        return None

    def uids(self) -> list:
        return [a["uid"] for a in self.asientos if a and not a["bot"]]

    def _log(self, texto):
        self.historial.append(texto)
        self.historial = self.historial[-6:]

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
            if mejor:
                self.abrir, self.turno = mejor[0], mejor[1]
                break
        self.mesa, self.extremos, self.pases = [], None, 0
        self.historial = [f"🎲 {self.nombre(self.turno)} tiene el doble más alto y empieza con {fmt(self.abrir)}."]
        self.fin_at = time.time() + self.duracion * 60 if self.duracion else None

    def jugadas(self, i) -> list:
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

    def _colocar(self, i, f, lado):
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
        """Juega una ficha. Devuelve False si la jugada no es legal."""
        if (f, lado) not in self.jugadas(i):
            return False
        self._colocar(i, f, lado)
        self.ultimo = time.time()
        self._log(f"▶️ {self.nombre(i)} juega {fmt(f)}")
        if not self.manos[i]:
            self.ganador = self.equipo(i)
            self.fin = f"🏆 {self.nombre(i)} se queda sin fichas. ¡Gana {self.nombre_equipo(self.ganador)}!"
            return True
        self.pases = 0
        self.turno = (i + 1) % self.n
        for aviso in self.avanzar():
            self._log(aviso)
        return True

    def robar(self, i) -> bool:
        """Solo se puede robar si no hay ficha que encaje y queda pozo."""
        if self.jugadas(i) or not self.pozo:
            return False
        self.manos[i].append(self.pozo.pop())
        self.ultimo = time.time()
        self._log(f"🃏 {self.nombre(i)} roba una ficha.")
        return True

    def paso(self, i) -> bool:
        """Solo se puede pasar si no hay ficha que encaje y el pozo está vacío."""
        if self.jugadas(i) or self.pozo:
            return False
        self.ultimo = time.time()
        self._pasar(i)
        if self.ganador is None:
            for aviso in self.avanzar():
                self._log(aviso)
        return True

    def _pasar(self, i):
        self.pases += 1
        self._log(f"⏭️ {self.nombre(i)} pasa.")
        if self.pases >= self.n:
            self._bloqueo()
        else:
            self.turno = (i + 1) % self.n

    def avanzar(self) -> list:
        """Mueve a los bots (roban o pasan) hasta que le toque a una persona."""
        avisos = []
        while self.ganador is None:
            i = self.turno
            if self.jugadas(i):
                break
            if not self.es_bot(i):
                break
            if self.pozo:
                self.manos[i].append(self.pozo.pop())
                avisos.append(f"🃏 {self.nombre(i)} roba una ficha.")
                continue
            self._pasar(i)
            avisos.append(f"⏭️ {self.nombre(i)} pasa.")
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

    def vencer_por_tiempo(self):
        fichas, pts = [0, 0], [0, 0]
        for i, mano in enumerate(self.manos):
            t = self.equipo(i)
            fichas[t] += len(mano)
            pts[t] += sum(a + b for a, b in mano)
        if fichas[0] != fichas[1]:
            g, criterio = (0 if fichas[0] < fichas[1] else 1), "menos fichas"
        elif pts[0] != pts[1]:
            g, criterio = (0 if pts[0] < pts[1] else 1), "menos puntos"
        else:
            self.ganador = "empate"
            self.fin = "⏱️ Se acabó el tiempo y hay empate."
            return
        self.ganador = g
        self.fin = f"⏱️ Se acabó el tiempo. Gana {self.nombre_equipo(g)} por tener {criterio}."

    def abandonar(self, seat):
        g = 1 - self.equipo(seat)
        self.ganador = g
        self.fin = f"🏳️ {self.nombre(seat)} abandona. ¡Gana {self.nombre_equipo(g)}!"


# ----------------------------------------------------------------------------
# BOTS (3 niveles)
# ----------------------------------------------------------------------------
def elegir_bot(p: Partida, i):
    """Elige jugada. Usa lo que el bot ve: sus fichas y las que ya salieron."""
    jug = p.jugadas(i)
    vistas = {_norm(f) for f in p.mesa} | {_norm(f) for f in p.manos[i]}
    no_vistas = [f for f in FICHAS if f not in vistas]

    def fichas_rival_con(v):
        return sum(1 for f in no_vistas if v in f)

    def puntuar(m):
        f, lado = m
        if p.extremos is None:
            nuevos = [f[0], f[1]]
        else:
            izq, der = p.extremos
            nuevos = [f[1] if f[0] == izq else f[0], der] if lado == "i" else [izq, f[1] if f[0] == der else f[0]]
        resto = [x for x in p.manos[i] if x != f]
        if not resto:
            return 10_000  # cerrar la partida siempre es lo mejor
        s = sum(f) + (4 if f[0] == f[1] else 0)
        flex = sum(1 for x in resto if nuevos[0] in x or nuevos[1] in x)
        # bloquear: si el rival tiene pocas fichas con ese valor, es más difícil que pueda seguir
        bloqueo = -(fichas_rival_con(nuevos[0]) + fichas_rival_con(nuevos[1]))
        if p.dificultad == "facil":
            return s + 1.5 * flex + random.uniform(0, 6)
        if p.dificultad == "medio":
            return s + 2.5 * flex + 1.0 * bloqueo + random.uniform(0, 1.5)
        return s + 3.5 * flex + 2.0 * bloqueo + random.uniform(0, 0.5)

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
    try:
        asyncio.ensure_future(_premiar(p))
    except Exception:
        pass


async def _premiar(p: Partida):
    nivel = "normal" if p.dificultad == "medio" else "dificil"
    hay_bots = any(a and a["bot"] for a in p.asientos)
    lineas = []
    for i, a in enumerate(p.asientos):
        if not a or a["bot"]:
            continue
        if isinstance(p.ganador, int) and p.equipo(i) == p.ganador:
            t = economia.premio_txt(p.gid, a["uid"], "domino", nivel if hay_bots else "normal", 60)
            if t:
                lineas.append(f"<@{a['uid']}> {t}")
        else:
            economia.derrota(p.gid, a["uid"])
    if lineas:
        ch = await _canal(p.canal_id)
        if ch:
            try:
                await ch.send("\n".join(lineas), allowed_mentions=discord.AllowedMentions.none())
            except Exception:
                pass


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


def _hora_fin(p: Partida) -> str:
    if not p.fin_at:
        return "sin límite"
    return time.strftime("%H:%M", time.localtime(p.fin_at))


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
    emb = discord.Embed(
        title=f"🎲 Dominó · mesa de {p.n}",
        description="Pulsa **Unirse**. Quien creó la mesa pulsa **Empezar** cuando estén listos.",
        color=discord.Color.blurple())
    emb.add_field(name="Jugadores", value="\n".join(filas), inline=False)
    emb.add_field(name="Ajustes", value=(
        f"Bots: {DIFICULTADES[p.dificultad]} · Fichas: {ESTILOS[p.estilo]['nombre']}\n"
        f"Duración: {DURACIONES[p.duracion]}" + ("" if cfg["permitir_bots"] else " · sin bots")), inline=False)
    emb.set_footer(text="Reglas de muerte: quien se queda sin fichas gana")
    return emb


def emb_mesa(p: Partida):
    desc = f"**Turno:** {p.nombre(p.turno)}\n**Pozo:** {len(p.pozo)} fichas"
    if p.extremos:
        desc += f"\n**Extremos:** izquierda {p.extremos[0]} · derecha {p.extremos[1]}"
    if p.fin_at:
        desc += f"\n**Termina a las:** {_hora_fin(p)}"
    emb = discord.Embed(title=f"🎲 Dominó · {p.n} jugadores", description=desc, color=discord.Color.green())
    emb.add_field(name="Fichas por jugador", value="\n".join(f"{p.nombre(i)}: {len(p.manos[i])}" for i in range(p.n)), inline=False)
    if p.historial:
        emb.add_field(name="Últimos movimientos", value="\n".join(p.historial[-4:]), inline=False)
    emb.set_footer(text="Jugar pieza · Robar · Paso (solo cuando toca) · Mi mano es privada")
    return emb


def emb_final(p: Partida):
    emb = discord.Embed(title="🏁 Partida terminada", description=p.fin, color=discord.Color.gold())
    if p.historial:
        emb.add_field(name="Últimos movimientos", value="\n".join(p.historial[-4:]), inline=False)
    return emb


async def publicar(p: Partida):
    """Juega los turnos de los bots y publica el estado. Llamar con p.lock adquirido."""
    while p.ganador is None and p.es_bot(p.turno):
        await asyncio.sleep(1.2)
        f, lado = elegir_bot(p, p.turno)
        p.aplicar(p.turno, f, lado)

    canal = await _canal(p.canal_id)
    cfg = get_cfg(p.gid)
    kw = {"allowed_mentions": discord.AllowedMentions(users=True)}
    png = render_fichas(p.mesa, p.estilo)
    if p.ganador is not None:
        _cerrar(p)
        emb = emb_final(p)
        if cfg["ping_turno"] and p.uids():
            kw["content"] = " ".join(f"<@{u}>" for u in p.uids())
    else:
        emb = emb_mesa(p)
        kw["view"] = TableView(p)
        if cfg["ping_turno"] and not p.es_bot(p.turno):
            kw["content"] = f"<@{p.asientos[p.turno]['uid']}> ¡te toca jugar!"
    if png:
        emb.set_image(url="attachment://mesa.png")
        kw["file"] = discord.File(io.BytesIO(png), filename="mesa.png")
    elif p.mesa:
        emb.add_field(name="Mesa", value=" ".join(fmt(f) for f in p.mesa)[:1000], inline=False)
    kw["embed"] = emb
    if canal is None:
        return
    msg = await canal.send(**kw)
    if p.msg_id:
        await _borrar(p.canal_id, p.msg_id)
    p.msg_id = msg.id


async def ejecutar(inter, p: Partida, seat, f, lado):
    async with p.lock:
        if p.ganador is not None or p.turno != seat or not p.aplicar(seat, f, lado):
            return await inter.response.edit_message(content="Esa jugada ya no es válida.", view=None)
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
    """Botones según las reglas: Jugar si hay ficha, Robar si no la hay y queda pozo, Paso si no hay pozo."""

    def __init__(self, p: Partida):
        super().__init__(timeout=21600)
        self.p = p
        puede = bool(p.jugadas(p.turno))
        b_jugar = discord.ui.Button(label="Jugar pieza", emoji="🎯", style=discord.ButtonStyle.primary, disabled=not puede)
        b_robar = discord.ui.Button(label="Robar", emoji="🃏", style=discord.ButtonStyle.secondary,
                                    disabled=puede or not p.pozo)
        b_paso = discord.ui.Button(label="Paso", emoji="⏭️", style=discord.ButtonStyle.secondary,
                                   disabled=puede or bool(p.pozo))
        b_mano = discord.ui.Button(label="Mi mano", emoji="👀", style=discord.ButtonStyle.secondary)
        b_jugar.callback = self.jugar
        b_robar.callback = self.robar
        b_paso.callback = self.paso
        b_mano.callback = self.mano
        for b in (b_jugar, b_robar, b_paso, b_mano):
            self.add_item(b)

    async def _turno_de(self, inter):
        p = self.p
        seat = p.seat_de(inter.user.id)
        if seat is None:
            await inter.response.send_message("No estás en esta partida.", ephemeral=True)
            return None
        if p.ganador is not None:
            await inter.response.send_message("La partida ya terminó.", ephemeral=True)
            return None
        if seat != p.turno:
            await inter.response.send_message(f"Todavía no es tu turno. Juega {p.nombre(p.turno)}.", ephemeral=True)
            return None
        return seat

    async def jugar(self, inter: discord.Interaction):
        seat = await self._turno_de(inter)
        if seat is None:
            return
        jug = self.p.jugadas(seat)
        if not jug:
            return await inter.response.send_message("No tienes ninguna ficha que encaje. Roba o pasa.", ephemeral=True)
        await inter.response.send_message("**Elige la ficha:**", view=FichaView(self.p, seat, jug), ephemeral=True)

    async def _accion(self, inter, fn, texto):
        seat = await self._turno_de(inter)
        if seat is None:
            return
        async with self.p.lock:
            if not fn(self.p, seat):
                return await inter.response.send_message("Esa acción no se puede hacer ahora.", ephemeral=True)
            await inter.response.send_message(texto, ephemeral=True)
            await publicar(self.p)

    async def robar(self, inter: discord.Interaction):
        await self._accion(inter, lambda p, s: p.robar(s), "🃏 Robaste una ficha.")

    async def paso(self, inter: discord.Interaction):
        await self._accion(inter, lambda p, s: p.paso(s), "⏭️ Pasaste el turno.")

    async def mano(self, inter: discord.Interaction):
        seat = self.p.seat_de(inter.user.id)
        if seat is None:
            return await inter.response.send_message("No estás en esta partida.", ephemeral=True)
        png = render_fichas(self.p.manos[seat], self.p.estilo) or render_fichas([(0, 0)], self.p.estilo)
        txt = " ".join(fmt(f) for f in self.p.manos[seat]) or "(sin fichas)"
        if png is None:
            return await inter.response.send_message(f"Tus fichas: {txt}", ephemeral=True)
        archivo = discord.File(io.BytesIO(png), filename="mano.png")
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
                       estilo="Diseño de las fichas",
                       duracion="Cuánto dura la partida",
                       canal="Canal donde se juega (vacío = este canal)")
@app_commands.choices(
    jugadores=[app_commands.Choice(name="2 jugadores (1 contra 1)", value=2),
               app_commands.Choice(name="4 jugadores (2 contra 2)", value=4)],
    dificultad=[app_commands.Choice(name=v, value=k) for k, v in DIFICULTADES.items()],
    estilo=[app_commands.Choice(name=v["nombre"], value=k) for k, v in ESTILOS.items()],
    duracion=[app_commands.Choice(name=v, value=k) for k, v in DURACIONES.items()])
async def cmd_crear(inter: discord.Interaction,
                    jugadores: Optional[app_commands.Choice[int]] = None,
                    dificultad: Optional[app_commands.Choice[str]] = None,
                    estilo: Optional[app_commands.Choice[str]] = None,
                    duracion: Optional[app_commands.Choice[int]] = None,
                    canal: Optional[discord.TextChannel] = None):
    if not await economia.canal_ok(inter, "juegos", "domino"):
        return
    cfg, gid, uid = get_cfg(inter.guild_id), inter.guild_id, inter.user.id
    destino = canal.id if canal else inter.channel_id
    err = _validar(inter, cfg)
    if not err and cfg["canal_id"] and destino != cfg["canal_id"]:
        err = f"🎲 En este servidor el dominó se juega en <#{cfg['canal_id']}>."
    if not err and (gid, uid) in partidas:
        err = "Ya estás en una partida de dominó. Usa `/domino abandonar`."
    if not err and _activas(gid) >= cfg["max_partidas"]:
        err = "Hay demasiadas mesas activas en el servidor."
    if err:
        return await inter.response.send_message(err, ephemeral=True)
    p = Partida(gid, destino, jugadores.value if jugadores else 2, uid, inter.user.display_name,
                dificultad.value if dificultad else "medio",
                estilo.value if estilo else cfg["estilo"],
                duracion.value if duracion else 0)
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
        "Cada jugador tiene 7 fichas. Empieza quien tenga el doble más alto.\n"
        "**Jugar pieza:** eliges una ficha que encaje con un extremo y el lado.\n"
        "**Robar:** solo si no tienes ficha que encaje y queda pozo. Se roba una ficha.\n"
        "**Paso:** solo si no tienes ficha que encaje y el pozo está vacío.\n"
        "Gana quien se queda sin fichas. Si la mesa se bloquea, gana quien tenga menos puntos. "
        "Si se acaba el tiempo, gana quien tenga menos fichas.\n"
        "`/domino abandonar` · `/domino ranking`",
        ephemeral=True)


@cfg_grupo.command(name="canal", description="Canal donde se juega al dominó (vacío = cualquiera)")
async def dcfg_canal(inter: discord.Interaction, canal: Optional[discord.TextChannel] = None):
    set_cfg(inter.guild_id, canal_id=canal.id if canal else None)
    await inter.response.send_message(f"✅ Canal de dominó: {canal.mention if canal else 'cualquiera'}", ephemeral=True)


@cfg_grupo.command(name="estilo", description="Diseño de fichas por defecto")
@app_commands.choices(estilo=[app_commands.Choice(name=v["nombre"], value=k) for k, v in ESTILOS.items()])
async def dcfg_estilo(inter: discord.Interaction, estilo: app_commands.Choice[str]):
    set_cfg(inter.guild_id, estilo=estilo.value)
    await inter.response.send_message(f"✅ Estilo por defecto: {estilo.name}", ephemeral=True)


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
        f"Mesas máx.: {c['max_partidas']} · Timeout: {c['timeout_min']} min · Estilo: {ESTILOS[c['estilo']]['nombre']}\n{estado}",
        ephemeral=True)


@cfg_grupo.command(name="reset", description="Restaura la configuración por defecto")
async def dcfg_reset(inter: discord.Interaction):
    CONFIGS.pop(str(inter.guild_id), None)
    _guardar(RUTA_CFG, CONFIGS)
    await inter.response.send_message("✅ Configuración restaurada.", ephemeral=True)


# ----------------------------------------------------------------------------
# VIGILANCIA: tiempo límite e inactividad
# ----------------------------------------------------------------------------
@tasks.loop(minutes=1)
async def revisar():
    try:
        ahora = time.time()
        for p in {id(x): x for x in partidas.values()}.values():
            if not p.started or p.ganador is not None:
                if not p.started and ahora - p.ultimo > get_cfg(p.gid)["timeout_min"] * 60:
                    for u in p.uids():
                        partidas.pop((p.gid, u), None)
                continue
            async with p.lock:
                if p.fin_at and ahora > p.fin_at:
                    p.vencer_por_tiempo()
                    await publicar(p)
                elif ahora - p.ultimo > get_cfg(p.gid)["timeout_min"] * 60 and not p.es_bot(p.turno):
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
    revisar.start()
''',
    'ahorcado': r'''"""
ahorcado.py: ahorcado con imágenes.
- Solitario contra el bot (el bot elige la palabra).
- Multijugador 1 contra 1: cada uno escribe una palabra en secreto (solo la ve él)
  y gana quien adivine la del rival primero.
"""
import asyncio
import economia
import io
import json
import os
import random
import time
import traceback
import unicodedata
from typing import Optional

import discord
from discord import app_commands
from discord.ext import tasks
try:
    from PIL import Image, ImageDraw, ImageFont
except Exception:  # Android: Pillow no está disponible; se usa texto
    Image = ImageDraw = ImageFont = None

DATA_DIR = os.environ.get("DATA_DIR", os.path.dirname(os.path.abspath(__file__)))
RUTA_CFG = os.path.join(DATA_DIR, "config_ahorcado.json")
RUTA_STATS = os.path.join(DATA_DIR, "stats_ahorcado.json")

PALABRAS = {
    "animales": ["perro", "gato", "elefante", "tortuga", "jirafa", "caballo", "delfin", "murcielago",
                 "pinguino", "leon", "serpiente", "cocodrilo", "canguro", "mariposa", "tiburon"],
    "comida": ["pizza", "chocolate", "manzana", "espagueti", "hamburguesa", "galleta", "aguacate",
               "tortilla", "helado", "sandia", "limon", "naranja", "queso", "ensalada", "pastel"],
    "paises": ["mexico", "espana", "japon", "canada", "brasil", "peru", "italia", "francia",
               "argentina", "colombia", "alemania", "egipto", "noruega", "portugal", "marruecos"],
    "objetos": ["teclado", "ventana", "paraguas", "reloj", "bicicleta", "telefono", "lampara",
                "mochila", "cuchillo", "tijeras", "almohada", "espejo", "guitarra", "sombrero", "martillo"],
    "naturaleza": ["montana", "rio", "volcan", "tormenta", "bosque", "desierto", "arcoiris", "playa",
                   "nube", "lluvia", "cascada", "estrella", "luna", "isla", "trueno"],
}
CATEGORIAS = {"animales": "🐾 Animales", "comida": "🍕 Comida", "paises": "🌍 Países",
              "objetos": "🔧 Objetos", "naturaleza": "🌿 Naturaleza"}
LARGOS = {"media": ("Medias (6 o 7 letras)", lambda n: 6 <= n <= 7),
          "larga": ("Largas (8 letras o más)", lambda n: n >= 8)}

CFG_DEFECTO = {"canal_id": None, "rol_id": None, "max_partidas": 5, "timeout_min": 10, "errores": 6,
               "pistas": True, "ping": True, "estadisticas": True, "categorias": list(PALABRAS)}
OPCIONES_BOOL = {
    "pistas": "Permitir pistas (revela una letra y cuesta un fallo)",
    "ping": "Mencionar a los jugadores al empezar y al terminar",
    "estadisticas": "Guardar victorias y ranking",
}

CONFIGS = {}
STATS = {}
partidas: dict = {}  # (guild_id, user_id) -> Juego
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


def get_cfg(gid) -> dict:
    return {**CFG_DEFECTO, **CONFIGS.get(str(gid), {})}


def set_cfg(gid, **cambios):
    cfg = get_cfg(gid)
    cfg.update(cambios)
    CONFIGS[str(gid)] = cfg
    _guardar(RUTA_CFG, CONFIGS)


def norm(c: str) -> str:
    """Minúscula y sin tildes: 'Á' y 'a' cuentan como la misma letra."""
    return "".join(ch for ch in unicodedata.normalize("NFD", c.lower()) if unicodedata.category(ch) != "Mn")


def elegir_palabra_bot(categorias, largo):
    pool = [w for c in categorias if c in PALABRAS for w in PALABRAS[c] if LARGOS[largo][1](len(w))]
    return random.choice(pool or [w for c in PALABRAS.values() for w in c])


# ----------------------------------------------------------------------------
# REGLAS
# ----------------------------------------------------------------------------
class Juego:
    def __init__(self, gid, canal_id, modo, max_err, pistas, uid, nombre):
        self.gid, self.canal_id, self.modo = gid, canal_id, modo
        self.max_err, self.pistas = max_err, pistas
        self.asientos = [{"uid": uid, "bot": False, "nombre": nombre}, None]
        self.palabras = [None, None]          # palabras[i] = la palabra que eligió el jugador i
        self.fase = "lobby"                   # lobby -> palabras -> juego -> fin
        self.estado = [self._nuevo_estado(), self._nuevo_estado()]
        self.ganador = None                   # 0, 1, "empate" o None
        self.fin = None
        self.historial = []
        self.msg_id = None
        self.ultimo = time.time()
        self.lock = asyncio.Lock()

    @staticmethod
    def _nuevo_estado():
        return {"letras": set(), "fallos": [], "errores": 0, "estado": "jugando"}

    def nombre(self, i):
        a = self.asientos[i]
        return a["nombre"] if a else "—"

    def seat_de(self, uid) -> Optional[int]:
        for i, a in enumerate(self.asientos):
            if a and not a["bot"] and a["uid"] == uid:
                return i
        return None

    def uids(self):
        return [a["uid"] for a in self.asientos if a and not a["bot"]]

    def objetivo(self, seat) -> str:
        """La palabra que intenta adivinar `seat` es la del rival."""
        return self.palabras[1 - seat]

    def _log(self, texto):
        self.historial = (self.historial + [texto])[-5:]

    def empezar_juego(self):
        self.fase = "juego"
        self.ultimo = time.time()
        self._log("🎲 ¡Empieza! Adivina la palabra de tu rival.")

    def elegir_palabra(self, seat, texto) -> tuple:
        t = texto.strip()
        if not (3 <= len(t) <= 15) or not all(c.isalpha() for c in t):
            return False, "La palabra tiene que tener entre 3 y 15 letras, sin números ni espacios."
        if self.palabras[seat] is not None:
            return False, "Ya elegiste tu palabra."
        self.palabras[seat] = t.lower()
        self.ultimo = time.time()
        if self.palabras[0] and self.palabras[1]:
            self.empezar_juego()
        return True, f"✅ Palabra guardada: **{t.lower()}**. Solo tú la ves."

    def adivinar(self, seat, texto) -> tuple:
        est = self.estado[seat]
        if self.fase != "juego" or est["estado"] != "jugando":
            return False, "Ya no puedes jugar en esta partida."
        t = texto.strip()
        if not t or not all(c.isalpha() for c in t):
            return False, "Escribe una letra o una palabra completa (solo letras)."
        obj = self.objetivo(seat)
        nobj = norm(obj)
        nt = norm(t)
        self.ultimo = time.time()
        if len(nt) == 1:
            if nt in est["letras"] or nt in est["fallos"]:
                return False, f"La letra {nt.upper()} ya se usó."
            if nt in nobj:
                est["letras"].add(nt)
                msg = f"✅ **{nt.upper()}** está en la palabra."
                self._log(f"✅ {self.nombre(seat)} acierta la letra {nt.upper()}")
            else:
                est["fallos"].append(nt)
                est["errores"] += 1
                msg = f"❌ **{nt.upper()}** no está en la palabra."
                self._log(f"❌ {self.nombre(seat)} falla la letra {nt.upper()}")
        else:
            if nt == nobj:
                est["letras"].update(nobj)
                msg = "🎯 ¡Palabra acertada!"
            else:
                est["errores"] += 1
                msg = f"❌ {t.upper()} no es la palabra."
                self._log(f"❌ {self.nombre(seat)} prueba una palabra y falla")
        self._comprobar(seat)
        return True, msg

    def pista(self, seat) -> tuple:
        if not self.pistas:
            return False, "Las pistas están desactivadas en este servidor."
        est = self.estado[seat]
        if self.fase != "juego" or est["estado"] != "jugando":
            return False, "Ya no puedes pedir pistas."
        obj = norm(self.objetivo(seat))
        ocultas = [c for c in set(obj) if c not in est["letras"]]
        if not ocultas:
            return False, "No quedan letras por revelar."
        letra = random.choice(ocultas)
        est["letras"].add(letra)
        est["errores"] += 1
        self.ultimo = time.time()
        self._log(f"💡 {self.nombre(seat)} usa una pista (cuesta un fallo)")
        self._comprobar(seat)
        return True, f"💡 Pista: la letra **{letra.upper()}** está en la palabra (te costó un fallo)."

    def _comprobar(self, seat):
        est = self.estado[seat]
        obj = norm(self.objetivo(seat))
        if all(c in est["letras"] for c in obj):
            est["estado"] = "gana"
            self.fase, self.ganador = "fin", seat
            self.fin = f"🏆 ¡{self.nombre(seat)} adivinó primero la palabra **{self.objetivo(seat).upper()}**!" \
                if self.modo == "multi" else f"🏆 ¡Adivinaste la palabra **{self.objetivo(seat).upper()}**!"
            return
        if est["errores"] >= self.max_err:
            est["estado"] = "pierde"
            if self.modo == "solo":
                self.fase, self.ganador = "fin", None
                self.fin = f"💀 Te quedaste sin intentos. La palabra era **{self.objetivo(seat).upper()}**."
            elif self.estado[1 - seat]["estado"] == "pierde":
                self.fase, self.ganador = "fin", "empate"
                self.fin = "🤝 Los dos se quedaron sin intentos: empate."
            else:
                self._log(f"💀 {self.nombre(seat)} se queda sin intentos")

    def abandonar(self, seat):
        self.estado[seat]["estado"] = "pierde"
        self.fase = "fin"
        self.ganador = 1 - seat if self.modo == "multi" else None
        self.fin = (f"🏳️ {self.nombre(seat)} abandona. ¡Gana {self.nombre(1 - seat)}!" if self.modo == "multi"
                    else f"🏳️ Abandonaste. La palabra era **{self.objetivo(seat).upper()}**.")


def _activas(gid) -> int:
    return len({id(p) for (g, _), p in partidas.items() if g == gid})


def _registrar(j: Juego):
    g = STATS.setdefault(str(j.gid), {})
    for i, a in enumerate(j.asientos):
        if not a or a["bot"]:
            continue
        s = g.setdefault(str(a["uid"]), {"j": 0, "g": 0})
        s["j"] += 1
        if j.ganador == i:
            s["g"] += 1
    _guardar(RUTA_STATS, STATS)


def _cerrar(j: Juego):
    for u in j.uids():
        partidas.pop((j.gid, u), None)
    if get_cfg(j.gid)["estadisticas"] and j.modo == "multi":
        _registrar(j)
    try:
        asyncio.ensure_future(_premiar(j))
    except Exception:
        pass


async def _premiar(j: Juego):
    nivel = "normal" if j.max_err >= 7 else ("dificil" if j.max_err == 6 else "extremo")
    lineas = []
    for i, a in enumerate(j.asientos):
        if not a or a["bot"]:
            continue
        if j.ganador == i:
            t = economia.premio_txt(j.gid, a["uid"], "ahorcado", nivel, 40)
            if t:
                lineas.append(f"<@{a['uid']}> {t}")
        elif j.ganador is not None or j.modo == "solo":
            economia.derrota(j.gid, a["uid"])
    if lineas:
        ch = await _canal(j.canal_id)
        if ch:
            try:
                await ch.send("\n".join(lineas), allowed_mentions=discord.AllowedMentions.none())
            except Exception:
                pass


# ----------------------------------------------------------------------------
# IMÁGENES
# ----------------------------------------------------------------------------
def _fuente(tam, negrita=False):
    rutas = (["/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"] if negrita else []) + \
            ["/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf", "DejaVuSans.ttf"]
    for r in rutas:
        try:
            return ImageFont.truetype(r, tam)
        except Exception:
            pass
    return ImageFont.load_default()


def _panel(titulo, progreso, fallos, errores, maximo, color_titulo="#222"):
    W, H = 380, 400
    img = Image.new("RGB", (W, H), "#f4f1e8")
    d = ImageDraw.Draw(img)
    d.rounded_rectangle((4, 4, W - 4, H - 4), radius=16, outline="#8a7a5c", width=3)
    d.text((18, 14), titulo, fill=color_titulo, font=_fuente(18, True))
    # horca
    d.line((50, 300, 250, 300), fill="#5a4630", width=8)
    d.line((100, 300, 100, 70), fill="#5a4630", width=8)
    d.line((100, 70, 230, 70), fill="#5a4630", width=8)
    d.line((230, 70, 230, 105), fill="#333", width=4)
    partes = 6 if errores >= maximo else min(6, errores * 6 // max(1, maximo))
    if partes >= 1:
        d.ellipse((208, 105, 252, 149), outline="#222", width=4)
    if partes >= 2:
        d.line((230, 149, 230, 210), fill="#222", width=4)
    if partes >= 3:
        d.line((230, 165, 200, 190), fill="#222", width=4)
    if partes >= 4:
        d.line((230, 165, 260, 190), fill="#222", width=4)
    if partes >= 5:
        d.line((230, 210, 205, 250), fill="#222", width=4)
    if partes >= 6:
        d.line((230, 210, 255, 250), fill="#222", width=4)
    # palabra
    n = len(progreso)
    tam = 30 if n <= 8 else max(12, 240 // n)
    f = _fuente(tam, True)
    ancho_letra = max(14, (W - 40) // max(1, n))
    x0 = (W - ancho_letra * n) // 2
    for k, c in enumerate(progreso):
        cx = x0 + k * ancho_letra + ancho_letra // 2
        if c == "_":
            d.line((cx - ancho_letra // 3, 340, cx + ancho_letra // 3, 340), fill="#222", width=3)
        else:
            d.text((cx, 325), c.upper(), fill="#222", font=f, anchor="mm")
    d.text((18, 362), f"Errores: {errores}/{maximo}", fill="#333", font=_fuente(15))
    if fallos:
        d.text((18, 380), "Fallos: " + " ".join(x.upper() for x in fallos), fill="#a02020", font=_fuente(14))
    return img


def texto_tablero(j: Juego) -> str:
    """Respaldo sin imagen: palabra, errores y fallos de cada jugador."""
    filas = []
    for s in ([0] if j.modo == "solo" else [0, 1]):
        obj = j.objetivo(s) or ""
        est = j.estado[s]
        prog = " ".join(c.upper() if norm(c) in est["letras"] else "_" for c in obj)
        quien = "" if j.modo == "solo" else f"{j.nombre(s)}: "
        fallos = " ".join(x.upper() for x in est["fallos"]) or "—"
        filas.append(f"{quien}`{prog}`\n❌ {est['errores']}/{j.max_err} · Fallos: {fallos}")
    return "\n".join(filas)


def render_tablero(j: Juego) -> Optional[bytes]:
    """Una o dos horcas (una por jugador). Solo muestra letras ya acertadas."""
    if Image is None:
        return None
    paneles = []
    seats = [0] if j.modo == "solo" else [0, 1]
    for s in seats:
        obj = j.objetivo(s) or ""
        est = j.estado[s]
        prog = "".join(c if norm(c) in est["letras"] else "_" for c in obj)
        rival = j.nombre(1 - s) if j.modo == "multi" else "palabra secreta"
        titulo = f"{j.nombre(s)} · palabra de {rival}" if j.modo == "multi" else "Adivina la palabra"
        if j.modo == "multi" and j.palabras[1 - s] is None:
            titulo = f"{j.nombre(s)} · esperando"
        if j.modo == "multi" and est["estado"] == "pierde":
            titulo += " (eliminado)"
        paneles.append(_panel(titulo[:40], prog, est["fallos"], est["errores"], j.max_err))
    W = sum(p.width for p in paneles) + 8 * (len(paneles) - 1)
    img = Image.new("RGB", (W, paneles[0].height), "#f4f1e8")
    x = 0
    for p in paneles:
        img.paste(p, (x, 0))
        x += p.width + 8
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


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


def emb_lobby(j: Juego):
    filas = [f"**1.** {'<@' + str(j.asientos[0]['uid']) + '>'}"]
    filas.append(f"**2.** <@{j.asientos[1]['uid']}>" if j.asientos[1] else "**2.** _(libre)_")
    emb = discord.Embed(title="🔤 Ahorcado · multijugador",
                        description="Cada jugador escribe una palabra **en secreto**. Gana quien adivine la del rival primero.\n"
                                    "Pulsa **Unirse** y, cuando estén los dos, quien creó la partida pulsa **Empezar**.",
                        color=discord.Color.blurple())
    emb.add_field(name="Jugadores", value="\n".join(filas), inline=False)
    emb.add_field(name="Ajustes", value=f"Errores permitidos: {j.max_err} · Pistas: {'sí' if j.pistas else 'no'}", inline=False)
    return emb


def emb_palabras(j: Juego):
    estado = "\n".join(f"{'✅' if j.palabras[i] else '⏳'} {j.nombre(i)}" for i in range(2))
    emb = discord.Embed(title="🤫 Elige tu palabra",
                        description="Pulsa **Elegir mi palabra**. Solo la verás tú, y el rival tendrá que adivinarla.\n"
                                    "Cuando los dos la hayan elegido, empieza la partida.",
                        color=discord.Color.orange())
    emb.add_field(name="Estado", value=estado, inline=False)
    return emb


def emb_juego(j: Juego):
    desc = ""
    if j.modo == "multi":
        desc = "Cada uno intenta adivinar la palabra del rival. **Gana el primero que la acierte.**"
    else:
        desc = f"Adivina la palabra. Tienes **{j.max_err}** fallos."
    emb = discord.Embed(title="🔤 Ahorcado", description=desc, color=discord.Color.green())
    if j.historial:
        emb.add_field(name="Últimos movimientos", value="\n".join(j.historial[-4:]), inline=False)
    emb.set_footer(text="Pulsa Adivinar (letra o palabra completa)" + (" · Pista cuesta un fallo" if j.pistas else ""))
    return emb


def emb_final(j: Juego):
    emb = discord.Embed(title="🏁 Partida terminada", description=j.fin, color=discord.Color.gold())
    if j.historial:
        emb.add_field(name="Últimos movimientos", value="\n".join(j.historial[-4:]), inline=False)
    return emb


async def publicar(j: Juego):
    """Publica el estado actual de la partida. Llamar con j.lock adquirido."""
    canal = await _canal(j.canal_id)
    cfg = get_cfg(j.gid)
    kw = {"allowed_mentions": discord.AllowedMentions(users=True)}
    if j.fase == "lobby":
        emb, kw["view"] = emb_lobby(j), LobbyView(j)
    elif j.fase == "palabras":
        emb, kw["view"] = emb_palabras(j), PalabrasView(j)
    elif j.fase == "juego":
        emb, kw["view"] = emb_juego(j), JuegoView(j)
    else:
        _cerrar(j)
        emb = emb_final(j)
        if cfg["ping"] and j.modo == "multi":
            kw["content"] = " ".join(f"<@{u}>" for u in j.uids())
        if j.modo == "solo":
            kw["view"] = FinView(j)
    if j.fase in ("juego", "fin"):
        png = render_tablero(j)
        if png:
            emb.set_image(url="attachment://ahorcado.png")
            kw["file"] = discord.File(io.BytesIO(png), filename="ahorcado.png")
        else:
            emb.add_field(name="Tablero", value=texto_tablero(j)[:1000], inline=False)
    if j.fase == "juego" and j.modo == "multi" and cfg["ping"] and j.historial and "¡Empieza!" in j.historial[-1]:
        kw["content"] = " ".join(f"<@{u}>" for u in j.uids()) + " ¡a adivinar!"
    kw["embed"] = emb
    if canal is None:
        return
    msg = await canal.send(**kw)
    if j.msg_id:
        await _borrar(j.canal_id, j.msg_id)
    j.msg_id = msg.id


class PalabraModal(discord.ui.Modal, title="Tu palabra secreta"):
    def __init__(self, juego: Juego, seat: int):
        super().__init__()
        self.juego, self.seat = juego, seat
        self.campo = discord.ui.TextInput(label="Palabra (solo letras, de 3 a 15)", min_length=3, max_length=15)
        self.add_item(self.campo)

    async def on_submit(self, inter: discord.Interaction):
        j = self.juego
        async with j.lock:
            ok, msg = j.elegir_palabra(self.seat, self.campo.value)
            await inter.response.send_message(msg, ephemeral=True)
            if ok:
                await publicar(j)


class GuessModal(discord.ui.Modal, title="Adivinar"):
    def __init__(self, juego: Juego, seat: int):
        super().__init__()
        self.juego, self.seat = juego, seat
        self.campo = discord.ui.TextInput(label="Letra o palabra completa", min_length=1, max_length=20)
        self.add_item(self.campo)

    async def on_submit(self, inter: discord.Interaction):
        j = self.juego
        async with j.lock:
            ok, msg = j.adivinar(self.seat, self.campo.value)
            await inter.response.send_message(msg, ephemeral=True)
            if ok:
                await publicar(j)


class LobbyView(discord.ui.View):
    def __init__(self, j: Juego):
        super().__init__(timeout=1800)
        self.j = j

    @discord.ui.button(label="Unirse", emoji="➕", style=discord.ButtonStyle.success)
    async def unirse(self, inter: discord.Interaction, button: discord.ui.Button):
        j = self.j
        if j.asientos[1] is not None:
            return await inter.response.send_message("La partida ya está completa.", ephemeral=True)
        if j.seat_de(inter.user.id) is not None:
            return await inter.response.send_message("Ya estás en esta partida.", ephemeral=True)
        if (j.gid, inter.user.id) in partidas:
            return await inter.response.send_message("Ya estás en otra partida de ahorcado.", ephemeral=True)
        j.asientos[1] = {"uid": inter.user.id, "bot": False, "nombre": inter.user.display_name}
        partidas[(j.gid, inter.user.id)] = j
        await inter.response.edit_message(embed=emb_lobby(j), view=self)

    @discord.ui.button(label="Salir", emoji="🚪", style=discord.ButtonStyle.danger)
    async def salir(self, inter: discord.Interaction, button: discord.ui.Button):
        j = self.j
        seat = j.seat_de(inter.user.id)
        if seat is None:
            return await inter.response.send_message("No estás en esta partida.", ephemeral=True)
        if seat == 0:
            for u in j.uids():
                partidas.pop((j.gid, u), None)
            self.stop()
            return await inter.response.edit_message(content="❌ Partida cancelada por quien la creó.", embed=None, view=None)
        j.asientos[1] = None
        partidas.pop((j.gid, inter.user.id), None)
        await inter.response.edit_message(embed=emb_lobby(j), view=self)

    @discord.ui.button(label="Empezar", emoji="▶️", style=discord.ButtonStyle.primary)
    async def empezar(self, inter: discord.Interaction, button: discord.ui.Button):
        j = self.j
        if inter.user.id != j.asientos[0]["uid"]:
            return await inter.response.send_message("Solo quien creó la partida puede empezar.", ephemeral=True)
        if j.asientos[1] is None:
            return await inter.response.send_message("Falta el segundo jugador.", ephemeral=True)
        async with j.lock:
            j.fase = "palabras"
            self.stop()
            j.msg_id = inter.message.id
            await inter.response.edit_message(content="🤫 Elegid vuestras palabras.", embed=None, view=None)
            await publicar(j)


class PalabrasView(discord.ui.View):
    def __init__(self, j: Juego):
        super().__init__(timeout=1800)
        self.j = j

    @discord.ui.button(label="Elegir mi palabra", emoji="🤫", style=discord.ButtonStyle.primary)
    async def elegir(self, inter: discord.Interaction, button: discord.ui.Button):
        seat = self.j.seat_de(inter.user.id)
        if seat is None:
            return await inter.response.send_message("No estás en esta partida.", ephemeral=True)
        if self.j.palabras[seat] is not None:
            return await inter.response.send_message("Ya elegiste tu palabra. Espera al rival.", ephemeral=True)
        await inter.response.send_modal(PalabraModal(self.j, seat))


class JuegoView(discord.ui.View):
    def __init__(self, j: Juego):
        super().__init__(timeout=21600)
        self.j = j
        b_adivinar = discord.ui.Button(label="Adivinar", emoji="🔤", style=discord.ButtonStyle.primary)
        b_pista = discord.ui.Button(label="Pista", emoji="💡", style=discord.ButtonStyle.secondary, disabled=not j.pistas)
        b_adivinar.callback = self.adivinar
        b_pista.callback = self.pista
        self.add_item(b_adivinar)
        self.add_item(b_pista)
        if j.modo == "multi":
            b_rendirse = discord.ui.Button(label="Rendirse", emoji="🏳️", style=discord.ButtonStyle.danger)
            b_rendirse.callback = self.rendirse
            self.add_item(b_rendirse)

    async def _seat(self, inter):
        seat = self.j.seat_de(inter.user.id)
        if seat is None:
            await inter.response.send_message("No estás en esta partida.", ephemeral=True)
            return None
        if self.j.estado[seat]["estado"] != "jugando":
            await inter.response.send_message("Ya no puedes jugar en esta partida.", ephemeral=True)
            return None
        return seat

    async def adivinar(self, inter: discord.Interaction):
        seat = await self._seat(inter)
        if seat is not None:
            await inter.response.send_modal(GuessModal(self.j, seat))

    async def pista(self, inter: discord.Interaction):
        seat = await self._seat(inter)
        if seat is None:
            return
        async with self.j.lock:
            ok, msg = self.j.pista(seat)
            await inter.response.send_message(msg, ephemeral=True)
            if ok:
                await publicar(self.j)

    async def rendirse(self, inter: discord.Interaction):
        seat = await self._seat(inter)
        if seat is None:
            return
        async with self.j.lock:
            self.j.abandonar(seat)
            await inter.response.send_message("🏳️ Te rendiste.", ephemeral=True)
            await publicar(self.j)


class FinView(discord.ui.View):
    """Botón para jugar otra palabra en solitario."""

    def __init__(self, j: Juego):
        super().__init__(timeout=1800)
        self.j = j
        b = discord.ui.Button(label="Otra palabra", emoji="🎲", style=discord.ButtonStyle.primary)
        b.callback = self.otra
        self.add_item(b)

    async def otra(self, inter: discord.Interaction):
        cfg = get_cfg(self.j.gid)
        nuevo = Juego(self.j.gid, self.j.canal_id, "solo", self.j.max_err, self.j.pistas,
                      inter.user.id, inter.user.display_name)
        nuevo.palabras[1] = elegir_palabra_bot(cfg["categorias"], getattr(self.j, "largo", "media"))
        nuevo.largo = getattr(self.j, "largo", "media")
        nuevo.empezar_juego()
        partidas[(self.j.gid, inter.user.id)] = nuevo
        await inter.response.send_message("🎲 Nueva palabra lista.", ephemeral=True)
        await publicar(nuevo)


# ----------------------------------------------------------------------------
# COMANDOS
# ----------------------------------------------------------------------------
grupo = app_commands.Group(name="ahorcado", description="Juega al ahorcado", guild_only=True)
cfg_grupo = app_commands.Group(name="ahorcado-config", description="Configura el ahorcado (requiere Gestionar servidor)",
                               default_permissions=discord.Permissions(manage_guild=True), guild_only=True)


@grupo.command(name="jugar", description="Empieza un ahorcado en solitario o multijugador")
@app_commands.describe(modo="Solitario contra el bot o 1 contra 1",
                       largo="Longitud de la palabra (solo en solitario)",
                       canal="Canal donde se juega (vacío = este canal)")
@app_commands.choices(
    modo=[app_commands.Choice(name="Solitario (contra el bot)", value="solo"),
          app_commands.Choice(name="Multijugador (1 contra 1)", value="multi")],
    largo=[app_commands.Choice(name=v[0], value=k) for k, v in LARGOS.items()])
async def cmd_jugar(inter: discord.Interaction, modo: Optional[app_commands.Choice[str]] = None,
                    largo: Optional[app_commands.Choice[str]] = None, canal: Optional[discord.TextChannel] = None):
    if not await economia.canal_ok(inter, "juegos", "ahorcado"):
        return
    cfg, gid, uid = get_cfg(inter.guild_id), inter.guild_id, inter.user.id
    destino = canal.id if canal else inter.channel_id
    modo_k = modo.value if modo else "solo"
    err = None
    if cfg["canal_id"] and destino != cfg["canal_id"]:
        err = f"🔤 En este servidor el ahorcado se juega en <#{cfg['canal_id']}>."
    if not err and cfg["rol_id"] and inter.user.get_role(cfg["rol_id"]) is None:
        err = f"Necesitas el rol <@&{cfg['rol_id']}> para jugar."
    if not err and (gid, uid) in partidas:
        err = "Ya tienes una partida de ahorcado. Termínala o usa `/ahorcado abandonar`."
    if not err and _activas(gid) >= cfg["max_partidas"]:
        err = "Hay demasiadas partidas activas en el servidor."
    if not err and not cfg["categorias"]:
        err = "No hay categorías activadas. Un admin debe activar alguna con `/ahorcado-config categoria`."
    if err:
        return await inter.response.send_message(err, ephemeral=True)

    j = Juego(gid, destino, modo_k, cfg["errores"], cfg["pistas"], uid, inter.user.display_name)
    j.largo = largo.value if largo else "media"
    partidas[(gid, uid)] = j
    if modo_k == "solo":
        j.palabras[1] = elegir_palabra_bot(cfg["categorias"], j.largo)
        j.empezar_juego()
        if destino == inter.channel_id:
            await inter.response.defer()
            return await _publicar_nuevo_en_respuesta(inter, j)
        ch = await _canal(destino)
        if ch is None:
            partidas.pop((gid, uid), None)
            return await inter.response.send_message("No puedo escribir en ese canal.", ephemeral=True)
        await publicar(j)
        return await inter.response.send_message(f"🔤 Partida creada en <#{destino}>.", ephemeral=True)

    # multijugador: primero el lobby
    if destino == inter.channel_id:
        await inter.response.send_message(embed=emb_lobby(j), view=LobbyView(j))
        j.msg_id = (await inter.original_response()).id
    else:
        ch = await _canal(destino)
        if ch is None:
            partidas.pop((gid, uid), None)
            return await inter.response.send_message("No puedo escribir en ese canal.", ephemeral=True)
        msg = await ch.send(embed=emb_lobby(j), view=LobbyView(j))
        j.msg_id = msg.id
        await inter.response.send_message(f"🔤 Partida creada en <#{destino}>.", ephemeral=True)


async def _publicar_nuevo_en_respuesta(inter, j: Juego):
    """En solitario en el mismo canal: publica el tablero como mensaje normal."""
    async with j.lock:
        await publicar(j)
    await inter.followup.send("🔤 ¡Empieza el ahorcado! Pulsa **Adivinar** en el tablero.", ephemeral=True)


@grupo.command(name="abandonar", description="Abandona tu partida de ahorcado")
async def cmd_abandonar(inter: discord.Interaction):
    j = partidas.get((inter.guild_id, inter.user.id))
    if not j:
        return await inter.response.send_message("No tienes ninguna partida de ahorcado.", ephemeral=True)
    if j.fase == "lobby":
        for u in j.uids():
            partidas.pop((j.gid, u), None)
        return await inter.response.send_message("❌ Saliste de la partida.", ephemeral=True)
    async with j.lock:
        j.abandonar(j.seat_de(inter.user.id))
        await inter.response.send_message("🏳️ Abandonaste.", ephemeral=True)
        await publicar(j)


@grupo.command(name="ranking", description="Mejores jugadores de ahorcado del servidor (multijugador)")
async def cmd_ranking(inter: discord.Interaction):
    g = STATS.get(str(inter.guild_id), {})
    top = sorted(((u, s) for u, s in g.items() if s.get("j", 0) > 0),
                 key=lambda kv: kv[1].get("g", 0), reverse=True)[:10]
    if not top:
        return await inter.response.send_message("Aún no hay partidas multijugador registradas.", ephemeral=True)
    medallas = ["🥇", "🥈", "🥉"] + ["▫️"] * 7
    lineas = [f"{medallas[i]} <@{u}> · {s.get('g', 0)} victorias de {s.get('j', 0)} partidas"
              for i, (u, s) in enumerate(top)]
    await inter.response.send_message("**🏆 Ranking de ahorcado**\n\n" + "\n".join(lineas),
                                      allowed_mentions=discord.AllowedMentions.none())


@grupo.command(name="ayuda", description="Cómo se juega al ahorcado")
async def cmd_ayuda(inter: discord.Interaction):
    await inter.response.send_message(
        "**🔤 Ahorcado**\n"
        "**Solitario:** el bot elige una palabra y tienes que adivinarla antes de quedarte sin intentos.\n"
        "**Multijugador:** cada uno escribe una palabra en secreto. Gana quien adivine la del rival primero.\n"
        "**Adivinar:** escribe una letra o la palabra completa. Un fallo cuesta un intento.\n"
        "**Pista:** revela una letra y cuesta un fallo (si el servidor lo permite).\n"
        "`/ahorcado abandonar` · `/ahorcado ranking`",
        ephemeral=True)


@cfg_grupo.command(name="canal", description="Canal donde se juega al ahorcado (vacío = cualquiera)")
async def acfg_canal(inter: discord.Interaction, canal: Optional[discord.TextChannel] = None):
    set_cfg(inter.guild_id, canal_id=canal.id if canal else None)
    await inter.response.send_message(f"✅ Canal del ahorcado: {canal.mention if canal else 'cualquiera'}", ephemeral=True)


@cfg_grupo.command(name="errores", description="Fallos permitidos antes de perder (4 a 8)")
async def acfg_errores(inter: discord.Interaction, cantidad: app_commands.Range[int, 4, 8]):
    set_cfg(inter.guild_id, errores=cantidad)
    await inter.response.send_message(f"✅ Fallos permitidos: {cantidad}", ephemeral=True)


@cfg_grupo.command(name="categoria", description="Activar o desactivar una categoría de palabras")
@app_commands.choices(categoria=[app_commands.Choice(name=v, value=k) for k, v in CATEGORIAS.items()])
async def acfg_categoria(inter: discord.Interaction, categoria: app_commands.Choice[str], activar: bool):
    lista = set(get_cfg(inter.guild_id)["categorias"])
    (lista.add if activar else lista.discard)(categoria.value)
    if not lista:
        return await inter.response.send_message("Tiene que quedar al menos una categoría.", ephemeral=True)
    set_cfg(inter.guild_id, categorias=[k for k in PALABRAS if k in lista])
    await inter.response.send_message(f"✅ {categoria.name}: {'activada' if activar else 'desactivada'}", ephemeral=True)


@cfg_grupo.command(name="maximo", description="Partidas activas a la vez en el servidor")
async def acfg_maximo(inter: discord.Interaction, partidas_max: app_commands.Range[int, 1, 30]):
    set_cfg(inter.guild_id, max_partidas=partidas_max)
    await inter.response.send_message(f"✅ Máximo de partidas: {partidas_max}", ephemeral=True)


@cfg_grupo.command(name="timeout", description="Minutos sin jugar antes de terminar la partida")
async def acfg_timeout(inter: discord.Interaction, minutos: app_commands.Range[int, 1, 1440]):
    set_cfg(inter.guild_id, timeout_min=minutos)
    await inter.response.send_message(f"✅ Timeout: {minutos} min", ephemeral=True)


@cfg_grupo.command(name="rol", description="Rol necesario para jugar (vacío = todos)")
async def acfg_rol(inter: discord.Interaction, rol: Optional[discord.Role] = None):
    set_cfg(inter.guild_id, rol_id=rol.id if rol else None)
    await inter.response.send_message(f"✅ Rol requerido: {rol.mention if rol else 'ninguno'}", ephemeral=True)


@cfg_grupo.command(name="opcion", description="Activa o desactiva una opción")
@app_commands.choices(opcion=[app_commands.Choice(name=v, value=k) for k, v in OPCIONES_BOOL.items()])
async def acfg_opcion(inter: discord.Interaction, opcion: app_commands.Choice[str], activar: bool):
    set_cfg(inter.guild_id, **{opcion.value: activar})
    await inter.response.send_message(f"✅ {opcion.name}: {'activado' if activar else 'desactivado'}", ephemeral=True)


@cfg_grupo.command(name="ver", description="Muestra la configuración del ahorcado")
async def acfg_ver(inter: discord.Interaction):
    c = get_cfg(inter.guild_id)
    canal = f"<#{c['canal_id']}>" if c["canal_id"] else "cualquiera"
    rol = f"<@&{c['rol_id']}>" if c["rol_id"] else "ninguno"
    cats = ", ".join(CATEGORIAS[k] for k in c["categorias"]) or "ninguna"
    estado = "\n".join(f"{'✅' if c[k] else '❌'} {v}" for k, v in OPCIONES_BOOL.items())
    await inter.response.send_message(
        f"**⚙️ Configuración del ahorcado**\nCanal: {canal} · Rol: {rol}\n"
        f"Fallos: {c['errores']} · Partidas máx.: {c['max_partidas']} · Timeout: {c['timeout_min']} min\n"
        f"Categorías: {cats}\n{estado}", ephemeral=True)


@cfg_grupo.command(name="reset", description="Restaura la configuración por defecto")
async def acfg_reset(inter: discord.Interaction):
    CONFIGS.pop(str(inter.guild_id), None)
    _guardar(RUTA_CFG, CONFIGS)
    await inter.response.send_message("✅ Configuración restaurada.", ephemeral=True)


# ----------------------------------------------------------------------------
# VIGILANCIA: inactividad
# ----------------------------------------------------------------------------
@tasks.loop(minutes=1)
async def revisar():
    try:
        ahora = time.time()
        for j in {id(x): x for x in partidas.values()}.values():
            limite = get_cfg(j.gid)["timeout_min"] * 60
            if ahora - j.ultimo <= limite:
                continue
            async with j.lock:
                if j.fase == "fin":
                    continue
                if j.fase == "lobby":
                    for u in j.uids():
                        partidas.pop((j.gid, u), None)
                    continue
                j.fase, j.ganador = "fin", "empate"
                j.fin = "⏰ La partida se cerró por inactividad."
                await publicar(j)
    except Exception:
        traceback.print_exc()


def grupos():
    return [grupo, cfg_grupo]


def iniciar(cliente):
    """Llamar desde setup_hook del bot."""
    global _bot
    _bot = cliente
    revisar.start()
''',
    'juegos': r'''"""Foxy Bot — 12 juegos extra: wordle, uno, adivina quién, solitario, tres en raya,
conecta 4, memoria, trivia, blackjack, mastermind, mayor o menor y buscaminas."""
import asyncio
import io
import math
import random
import re
import time
import unicodedata
from collections import Counter
from typing import Optional

import discord
from discord import app_commands

try:
    from PIL import Image, ImageDraw, ImageFont
except Exception:  # sin Pillow se usa texto
    Image = ImageDraw = ImageFont = None

NARANJA = discord.Color.orange()
import economia



def norm(s):
    return "".join(c for c in unicodedata.normalize("NFD", s.lower().strip()) if unicodedata.category(c) != "Mn")


# ---------------------------------------------------------------- utilidades
_F = {}


def fuente(t):
    if t in _F or ImageFont is None:
        return _F.get(t)
    f = None
    for r in ("/system/fonts/Roboto-Bold.ttf", "/system/fonts/Roboto-Regular.ttf", "/system/fonts/NotoSans-Regular.ttf",
              "/system/fonts/DroidSans.ttf", "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf", "DejaVuSans-Bold.ttf"):
        try:
            f = ImageFont.truetype(r, t)
            break
        except Exception:
            pass
    if f is None:
        try:
            f = ImageFont.load_default(size=t)
        except TypeError:
            f = ImageFont.load_default()
    _F[t] = f
    return f


def centrar(d, cx, cy, texto, fill, f):
    try:
        x0, y0, x1, y1 = d.textbbox((0, 0), texto, font=f)
        d.text((cx - (x1 - x0) / 2 - x0, cy - (y1 - y0) / 2 - y0), texto, fill=fill, font=f)
    except Exception:
        d.text((cx - 6, cy - 8), texto, fill=fill, font=f)


def archivo(img, nombre):
    b = io.BytesIO()
    img.save(b, "PNG")
    b.seek(0)
    return discord.File(b, filename=nombre)


def emb(titulo, desc="", color=NARANJA):
    return discord.Embed(title=titulo, description=desc, color=color)


class Vista(discord.ui.View):
    """Vista que solo permite pulsar a ciertos jugadores (vacío = todos)."""

    def __init__(self, jugadores=(), timeout=900):
        super().__init__(timeout=timeout)
        self.jugadores = set(jugadores)
        self.msg = None

    async def interaction_check(self, inter):
        if self.jugadores and inter.user.id not in self.jugadores:
            await inter.response.send_message("Esta partida es de otras personas 🦊", ephemeral=True)
            return False
        return True

    def apagar(self):
        for c in self.children:
            c.disabled = True

    async def on_timeout(self):
        self.apagar()
        if self.msg:
            try:
                await self.msg.edit(view=self)
            except Exception:
                pass


class BotonOtra(discord.ui.Button):
    """«Jugar de nuevo»: se añade a la vista cuando termina una partida."""

    def __init__(self, accion, texto="🔁 Jugar de nuevo", row=4):
        super().__init__(style=discord.ButtonStyle.success, label=texto, row=row)
        self.accion = accion

    async def callback(self, inter):
        await self.accion(inter)


class OtraVez(Vista):
    def __init__(self, uids, accion, texto="🔁 Jugar de nuevo"):
        super().__init__(uids, timeout=300)
        self.add_item(BotonOtra(accion, texto, row=0))


def fin_vista(v, accion):
    v.apagar()
    v.add_item(BotonOtra(accion))


async def responder(inter, vista=None, **kw):
    if vista is not None:
        kw["view"] = vista
    await inter.response.send_message(**kw)
    if vista is not None:
        try:
            vista.msg = await inter.original_response()
        except Exception:
            pass


NIV = [app_commands.Choice(name="Normal", value="normal"), app_commands.Choice(name="Difícil", value="dificil"),
       app_commands.Choice(name="Extremo", value="extremo")]
NOMBRE_NIV = {"normal": "Normal", "dificil": "Difícil", "extremo": "Extremo"}


def nivel(c):
    return c.value if c else "normal"


_EMO = {}


def emoji_img(ch, tam):
    """Emoji a color con la fuente del sistema (Android). Devuelve None si no hay."""
    if ImageFont is None:
        return None
    k = (ch, tam)
    if k not in _EMO:
        try:
            f = ImageFont.truetype("/system/fonts/NotoColorEmoji.ttf", 109)
            im = Image.new("RGBA", (136, 128), (0, 0, 0, 0))
            ImageDraw.Draw(im).text((0, 0), ch, font=f, embedded_color=True)
            _EMO[k] = im.resize((tam, int(tam * 128 / 136)), Image.LANCZOS)
        except Exception:
            _EMO[k] = None
    return _EMO[k]


def envolver(d, texto, f, ancho):
    lineas, linea = [], ""
    for p in texto.split():
        prueba = (linea + " " + p).strip()
        try:
            w = d.textbbox((0, 0), prueba, font=f)[2]
        except Exception:
            w = len(prueba) * 9
        if w > ancho and linea:
            lineas.append(linea)
            linea = p
        else:
            linea = prueba
    return lineas + [linea]


async def enviar_img(inter, e, img, nombre, vista=None, editar=False, **kw):
    """Envía o edita un mensaje con embed + imagen (o solo embed si no hay Pillow)."""
    if img is not None and Image:
        e.set_image(url=f"attachment://{nombre}")
        kw["attachments" if editar else "file"] = [archivo(img, nombre)] if editar else archivo(img, nombre)
    if vista is not None:
        kw["view"] = vista
    if editar:
        await inter.response.edit_message(embed=e, **kw)
    else:
        await inter.response.send_message(embed=e, **kw)
        if vista is not None:
            try:
                vista.msg = await inter.original_response()
            except Exception:
                pass


# ================================================================== WORDLE
PALABRAS5 = [w for w in """abeja abrir actor agudo ahora aldea amigo antes arbol arena aroma avion bambu barco besos bingo blusa
bolsa botas brazo bruja bueno burro calor campo canto carro casas cerca chico cielo cinco circo clase cobre coche copas corre
cosas crema cueva dados dedos dulce duque ellos enero error feliz firma flaco flora fruta fuego fuera gafas gatos genio globo
gorro gotas grano grito gruta guapo hacer hielo hogar hojas hongo horno hotel huevo humor ideas islas joven juego jugar junto
labio lagos lanza largo latas leche lento letra libro limon lista llave lleno lobos lucha lunes madre magia mango mapas marco
mares mente mesas metal miedo miles mismo mitad monos monte moras motor mucho mundo museo nadar nariz nieve noche norte notas
nubes nueve nunca obras ondas opera otros padre pagar palma panes papel parar parte pasos patio pausa pelos penal perla perro
pesca piano picos pilas pinta pista plata playa plaza pocos poder polvo prado prima pulso punto queso quien radio rampa rayos
razon recto regla reina reloj renos resto ritmo robot rocas rosas ruido rutas sabor sacar salir salsa salto santo sapos secos
selva sobre solar sonar suave suelo sueno super tabla tacos tarde tazas techo tejas tenis tigre tinta tirar tocar todos tonto
torre trama trapo trigo tumba vacas valle vamos vasos veces vemos velas venir verde viaje vidas viejo viene vigor vinos viola
vivir vocal volar votos yates yemas zonas zorro""".split() if len(w) == 5]

wordle = app_commands.Group(name="wordle", description="Adivina la palabra de 5 letras")
_wordle = {}
WORDLE_NIV = {"normal": (6, False), "dificil": (5, True), "extremo": (4, True)}


def wordle_resultado(secreto, intento):
    res = ["⬛"] * 5
    resto = list(secreto)
    for i, (a, b) in enumerate(zip(intento, secreto)):
        if a == b:
            res[i] = "🟩"
            resto[i] = None
    for i, a in enumerate(intento):
        if res[i] == "⬛" and a in resto:
            res[i] = "🟨"
            resto[resto.index(a)] = None
    return "".join(res)


def wordle_duro(st, p):
    """Modo difícil: hay que reutilizar todas las pistas."""
    for pal, res in st["i"]:
        for i, r in enumerate(res):
            if r == "🟩" and p[i] != pal[i]:
                return f"Modo difícil: la {pal[i].upper()} debe ir en la posición {i + 1}."
        for l, n in Counter(pal[i] for i, r in enumerate(res) if r in ("🟩", "🟨")).items():
            if p.count(l) < n:
                return f"Modo difícil: debes usar la letra {l.upper()}."
    return None


def wordle_imagen(intentos, filas=6):
    cel, gap = 64, 8
    ancho, alto = 5 * cel + 6 * gap, filas * cel + (filas + 1) * gap
    im = Image.new("RGB", (ancho, alto + 128), "#121213")
    d = ImageDraw.Draw(im)
    estado = {}
    prioridad = {"⬛": 1, "🟨": 2, "🟩": 3}
    for pal, res in intentos:
        for l, x in zip(pal, res):
            if prioridad[x] > estado.get(l, (0, ""))[0]:
                estado[l] = (prioridad[x], x)
    tcol = {"⬛": "#3a3a3c", "🟨": "#b59f3b", "🟩": "#538d4e"}
    for fila, letras in enumerate(("qwertyuiop", "asdfghjkl", "zxcvbnm")):
        x0 = (ancho - len(letras) * 34) // 2
        for k, l in enumerate(letras):
            x, y = x0 + k * 34, alto + 10 + fila * 38
            d.rounded_rectangle([x + 2, y, x + 31, y + 34], 5, fill=tcol[estado[l][1]] if l in estado else "#818384")
            centrar(d, x + 16, y + 17, l.upper(), "white", fuente(17))
    colores = {"🟩": "#538d4e", "🟨": "#b59f3b", "⬛": "#3a3a3c"}
    for r in range(filas):
        for c in range(5):
            x, y = gap + c * (cel + gap), gap + r * (cel + gap)
            if r < len(intentos):
                pal, res = intentos[r]
                d.rectangle([x, y, x + cel, y + cel], fill=colores[res[c]])
                centrar(d, x + cel / 2, y + cel / 2, pal[c].upper(), "white", fuente(34))
            else:
                d.rectangle([x, y, x + cel, y + cel], outline="#3a3a3c", width=2)
    return im


async def wordle_mostrar(inter, st, titulo, extra="", vista=None):
    e = emb(titulo, extra)
    if Image:
        await enviar_img(inter, e, wordle_imagen(st["i"], st["max"]), "wordle.png", vista)
    else:
        e.description = (extra + "\n" + "\n".join(f"{r}  `{p.upper()}`" for p, r in st["i"])).strip()
        await responder(inter, vista, embed=e)


def palabra_del_dia():
    f = time.strftime("%Y-%m-%d", time.gmtime())
    return f, PALABRAS5[int(f.replace("-", "")) * 7919 % len(PALABRAS5)]


async def wordle_nuevo(inter, n, diario=False):
    mx, duro = WORDLE_NIV[n]
    secreto = palabra_del_dia()[1] if diario else random.choice(PALABRAS5)
    st = _wordle[inter.user.id] = {"s": secreto, "i": [], "max": mx, "hard": duro, "n": n, "diario": diario}
    await wordle_mostrar(inter, st, f"🟩 Wordle{' diario' if diario else ''} · {NOMBRE_NIV[n]}",
                         f"{mx} intentos" + (" · **debes reutilizar las pistas**" if duro else "") + ". Usa `/wordle adivinar`."
                         + ("\nTodo el mundo juega la misma palabra hoy: ¡premio x1.5!" if diario else ""))


@wordle.command(name="jugar", description="Empieza un Wordle (Normal 6 intentos, Difícil 5, Extremo 4)")
@app_commands.choices(dificultad=NIV)
async def wordle_jugar(inter: discord.Interaction, dificultad: Optional[app_commands.Choice[str]] = None):
    if await economia.canal_ok(inter, "juegos", "wordle"):
        await wordle_nuevo(inter, nivel(dificultad))


@wordle.command(name="adivinar", description="Prueba una palabra de 5 letras")
@app_commands.describe(palabra="Tu palabra de 5 letras")
async def wordle_adivinar(inter: discord.Interaction, palabra: str):
    st = _wordle.get(inter.user.id)
    if not st:
        return await inter.response.send_message("No tienes partida. Usa `/wordle jugar`.", ephemeral=True)
    p = norm(palabra)
    if len(p) != 5 or not p.isalpha() or not p.isascii():
        return await inter.response.send_message("Escribe una palabra de 5 letras (sin números).", ephemeral=True)
    if st["hard"] and (error := wordle_duro(st, p)):
        return await inter.response.send_message(error, ephemeral=True)
    st["i"].append((p, wordle_resultado(st["s"], p)))
    if p == st["s"]:
        _wordle.pop(inter.user.id)
        prem = economia.premio_txt(inter.guild_id, inter.user.id, "wordle", st["n"], int((40 + (st["max"] - len(st["i"])) * 15) * (1.5 if st.get("diario") else 1)))
        return await wordle_mostrar(inter, st, "🎉 ¡Lo lograste!", f"Era **{st['s'].upper()}** en {len(st['i'])} intentos.\n{prem}",
                                    OtraVez([inter.user.id], lambda i, n=st["n"]: wordle_nuevo(i, n)))
    if len(st["i"]) >= st["max"]:
        _wordle.pop(inter.user.id)
        economia.derrota(inter.guild_id, inter.user.id)
        return await wordle_mostrar(inter, st, "💀 Sin intentos", f"Era **{st['s'].upper()}**.",
                                    OtraVez([inter.user.id], lambda i, n=st["n"]: wordle_nuevo(i, n)))
    await wordle_mostrar(inter, st, f"🟩 Wordle · {NOMBRE_NIV[st['n']]}", f"Intento {len(st['i'])}/{st['max']}")


@wordle.command(name="diario", description="La palabra del día: igual para todos, una vez al día y con premio x1.5")
@app_commands.choices(dificultad=NIV)
async def wordle_diario(inter: discord.Interaction, dificultad: Optional[app_commands.Choice[str]] = None):
    if not await economia.canal_ok(inter, "juegos", "wordle"):
        return
    hoy = palabra_del_dia()[0]
    if inter.guild_id:
        u = economia.usr(inter.guild_id, inter.user.id)
        if u["wd"] == hoy:
            return await inter.response.send_message("Ya jugaste el Wordle de hoy. ¡Vuelve mañana! 🦊", ephemeral=True)
        u["wd"] = hoy
        economia.guardar()
    await wordle_nuevo(inter, nivel(dificultad), True)


@wordle.command(name="pista", description="Gasta una 💡 Pista de la tienda para revelar una letra")
async def wordle_pista(inter: discord.Interaction):
    st = _wordle.get(inter.user.id)
    if not st:
        return await inter.response.send_message("No tienes partida. Usa `/wordle jugar`.", ephemeral=True)
    verdes = {i for _, res in st["i"] for i, x in enumerate(res) if x == "🟩"}
    libres = [i for i in range(5) if i not in verdes]
    if not libres:
        return await inter.response.send_message("Ya tienes todas las letras en su sitio 😉", ephemeral=True)
    if not economia.gastar_item(inter.guild_id, inter.user.id, "pista"):
        return await inter.response.send_message("No tienes pistas. Compra una en `/tienda`.", ephemeral=True)
    i = random.choice(libres)
    await inter.response.send_message(f"💡 La letra **{i + 1}** es **{st['s'][i].upper()}**.", ephemeral=True)


@wordle.command(name="rendirse", description="Revela la palabra y termina")
async def wordle_rendirse(inter: discord.Interaction):
    st = _wordle.pop(inter.user.id, None)
    await inter.response.send_message(f"La palabra era **{st['s'].upper()}**." if st else "No tienes partida.", ephemeral=not st)


# ============================================================ TRES EN RAYA
LINEAS = [(0, 1, 2), (3, 4, 5), (6, 7, 8), (0, 3, 6), (1, 4, 7), (2, 5, 8), (0, 4, 8), (2, 4, 6)]


def ttt_ganador(t):
    for a, b, c in LINEAS:
        if t[a] and t[a] == t[b] == t[c]:
            return t[a]
    return None


def ttt_mejor(t, yo, otro):
    def mm(t, turno):
        g = ttt_ganador(t)
        if g == yo:
            return 1
        if g == otro:
            return -1
        libres = [i for i, x in enumerate(t) if x is None]
        if not libres:
            return 0
        if turno == yo:
            return max(mm(t[:i] + [yo] + t[i + 1:], otro) for i in libres)
        return min(mm(t[:i] + [otro] + t[i + 1:], yo) for i in libres)

    libres = [i for i, x in enumerate(t) if x is None]
    random.shuffle(libres)
    return max(libres, key=lambda i: mm(t[:i] + [yo] + t[i + 1:], otro))


def ttt_imagen(t):
    s = 110
    im = Image.new("RGB", (3 * s + 20, 3 * s + 20), "#0f172a")
    d = ImageDraw.Draw(im)
    for i in range(9):
        x, y = 10 + (i % 3) * s, 10 + (i // 3) * s
        d.rounded_rectangle([x + 4, y + 4, x + s - 4, y + s - 4], 10, fill="#1e293b")
        if t[i] == "X":
            d.line([x + 26, y + 26, x + s - 26, y + s - 26], fill="#ef4444", width=12)
            d.line([x + s - 26, y + 26, x + 26, y + s - 26], fill="#ef4444", width=12)
        elif t[i] == "O":
            d.ellipse([x + 24, y + 24, x + s - 24, y + s - 24], outline="#3b82f6", width=12)
        else:
            centrar(d, x + s / 2, y + s / 2, str(i + 1), "#475569", fuente(26))
    return im


class BotonTTT(discord.ui.Button):
    def __init__(self, i):
        super().__init__(style=discord.ButtonStyle.secondary, label=str(i + 1), row=i // 3)
        self.i = i

    async def callback(self, inter):
        await self.view.jugar(inter, self.i)


class TresEnRaya(Vista):
    def __init__(self, j1, j2, niv="normal"):
        super().__init__([x.id for x in (j1, j2) if x])
        self.args = (j1, j2, niv)
        self.j, self.t, self.turno, self.niv = [j1, j2], [None] * 9, 0, niv
        self.err = 0.10 if niv == "normal" else 0.0
        for i in range(9):
            self.add_item(BotonTTT(i))
        if j1 is None:                                   # Extremo: el bot empieza
            self.poner(random.choice([0, 2, 6, 8]), "X")
            self.turno = 1

    def poner(self, i, s):
        self.t[i] = s
        b = self.children[i]
        b.label = "❌" if s == "X" else "⭕"
        b.style = discord.ButtonStyle.danger if s == "X" else discord.ButtonStyle.primary
        b.disabled = True

    def nombre(self, k):
        return self.j[k].display_name if self.j[k] else "Foxy Bot 🦊"

    def estado(self):
        g = ttt_ganador(self.t)
        if g:
            return f"🎉 Ganó **{self.nombre(0 if g == 'X' else 1)}**", True
        if None not in self.t:
            return "🤝 Empate", True
        return f"Turno de **{self.nombre(self.turno)}** ({'❌' if self.turno == 0 else '⭕'})", False

    async def jugar(self, inter, i):
        if self.j[self.turno] and inter.user.id != self.j[self.turno].id:
            return await inter.response.send_message("No es tu turno.", ephemeral=True)
        self.poner(i, "X" if self.turno == 0 else "O")
        self.turno = 1 - self.turno
        txt, fin = self.estado()
        if not fin and self.j[self.turno] is None:
            s = "X" if self.turno == 0 else "O"
            libres = [k for k, x in enumerate(self.t) if x is None]
            self.poner(random.choice(libres) if random.random() < self.err else ttt_mejor(self.t, s, "O" if s == "X" else "X"), s)
            self.turno = 1 - self.turno
            txt, fin = self.estado()
        if fin:
            g = ttt_ganador(self.t)
            if g:
                for k in (0, 1):
                    p = self.j[k]
                    if p:
                        if k == (0 if g == "X" else 1):
                            txt += "\n" + economia.premio_txt(inter.guild_id, p.id, "tresenraya", self.niv if None in self.j else "normal", 30)
                        else:
                            economia.derrota(inter.guild_id, p.id)
            fin_vista(self, self.revancha)
        await enviar_img(inter, emb(f"⭕ Tres en raya · {NOMBRE_NIV[self.niv]}", txt), ttt_imagen(self.t) if Image else None,
                         "ttt.png", self, editar=True)


async def _revancha_ttt(self, inter):
    v = TresEnRaya(*self.args)
    await enviar_img(inter, emb(f"⭕ Tres en raya · {NOMBRE_NIV[v.niv]}", v.estado()[0]), ttt_imagen(v.t) if Image else None, "ttt.png", v)


TresEnRaya.revancha = _revancha_ttt

tresenraya = app_commands.Group(name="tresenraya", description="Tres en raya contra el bot o una persona")


@tresenraya.command(name="jugar", description="Normal: el bot falla a veces. Difícil: perfecto. Extremo: perfecto y empieza él")
@app_commands.describe(rival="Otra persona (opcional)")
@app_commands.choices(dificultad=NIV)
async def ttt_jugar(inter: discord.Interaction, rival: Optional[discord.Member] = None,
                    dificultad: Optional[app_commands.Choice[str]] = None):
    if rival and (rival.bot or rival.id == inter.user.id):
        rival = None
    if not await economia.canal_ok(inter, "juegos", "tresenraya"):
        return
    n = nivel(dificultad)
    v = TresEnRaya(None, inter.user, n) if (n == "extremo" and not rival) else TresEnRaya(inter.user, rival, n)
    await enviar_img(inter, emb(f"⭕ Tres en raya · {NOMBRE_NIV[n]}", v.estado()[0]), ttt_imagen(v.t) if Image else None, "ttt.png", v)


# ================================================================ CONECTA 4
C4_F, C4_C = 6, 7
C4_ORDEN = (3, 2, 4, 1, 5, 0, 6)
C4_PROF = {"normal": 0, "dificil": 4, "extremo": 6}


def c4_soltar(tab, col, ficha):
    for r in range(C4_F):
        if tab[r][col] == 0:
            tab[r][col] = ficha
            return r
    return None


def c4_gana_en(tab, r, c, f):
    for dr, dc in ((0, 1), (1, 0), (1, 1), (1, -1)):
        n = 1
        for sg in (1, -1):
            rr, cc = r + dr * sg, c + dc * sg
            while 0 <= rr < C4_F and 0 <= cc < C4_C and tab[rr][cc] == f:
                n += 1
                rr += dr * sg
                cc += dc * sg
        if n >= 4:
            return True
    return False


def c4_gana(tab, ficha):
    return any(tab[r][c] == ficha and c4_gana_en(tab, r, c, ficha) for r in range(C4_F) for c in range(C4_C))


def c4_puntaje(tab, f):
    o = 3 - f
    s = 3 * sum(tab[r][3] == f for r in range(C4_F)) - 3 * sum(tab[r][3] == o for r in range(C4_F))
    for r in range(C4_F):
        for c in range(C4_C):
            for dr, dc in ((0, 1), (1, 0), (1, 1), (1, -1)):
                er, ec = r + 3 * dr, c + 3 * dc
                if not (0 <= er < C4_F and 0 <= ec < C4_C):
                    continue
                w = [tab[r + dr * k][c + dc * k] for k in range(4)]
                a, b = w.count(f), w.count(o)
                if b == 0 and a in (2, 3):
                    s += 2 if a == 2 else 6
                elif a == 0 and b in (2, 3):
                    s -= 2 if b == 2 else 8
    return s


def c4_mm(tab, prof, alfa, beta, maxim, yo, ult=None):
    if ult and c4_gana_en(tab, ult[0], ult[1], ult[2]):
        return (10 ** 6 + prof) * (1 if ult[2] == yo else -1)
    libres = [c for c in C4_ORDEN if tab[C4_F - 1][c] == 0]
    if not libres:
        return 0
    if prof == 0:
        return c4_puntaje(tab, yo)
    ficha = yo if maxim else 3 - yo
    mejor = -10 ** 9 if maxim else 10 ** 9
    for c in libres:
        r = c4_soltar(tab, c, ficha)
        v = c4_mm(tab, prof - 1, alfa, beta, not maxim, yo, (r, c, ficha))
        tab[r][c] = 0
        if maxim:
            mejor, alfa = max(mejor, v), max(alfa, v)
        else:
            mejor, beta = min(mejor, v), min(beta, v)
        if alfa >= beta:
            break
    return mejor


def c4_ia(tab, yo, prof):
    t = [f[:] for f in tab]
    mejor, col = -10 ** 9, None
    for c in C4_ORDEN:
        if t[C4_F - 1][c]:
            continue
        r = c4_soltar(t, c, yo)
        v = c4_mm(t, prof - 1, -10 ** 9, 10 ** 9, False, yo, (r, c, yo)) + random.random() * 0.01
        t[r][c] = 0
        if v > mejor:
            mejor, col = v, c
    return col


def c4_bot(tab, yo, otro):
    """Normal: gana si puede, bloquea si debe, si no prefiere el centro."""
    libres = [c for c in range(C4_C) if tab[C4_F - 1][c] == 0]
    for ficha in (yo, otro):
        for c in libres:
            t = [f[:] for f in tab]
            c4_soltar(t, c, ficha)
            if c4_gana(t, ficha):
                return c
    return random.choice(libres + [3] * 3 if 3 in libres else libres)


def c4_imagen(tab, ultima=None):
    s = 76
    im = Image.new("RGB", (C4_C * s, C4_F * s), "#1d4ed8")
    d = ImageDraw.Draw(im)
    for r in range(C4_F):
        for c in range(C4_C):
            x, y = c * s, (C4_F - 1 - r) * s
            col = {0: "#0b1e4d", 1: "#ef4444", 2: "#facc15"}[tab[r][c]]
            d.ellipse([x + 7, y + 7, x + s - 7, y + s - 7], fill=col, outline="white" if ultima == (r, c) else None, width=4)
    return im


class BotonC4(discord.ui.Button):
    def __init__(self, c):
        super().__init__(style=discord.ButtonStyle.secondary, label=str(c + 1), row=0 if c < 4 else 1)
        self.c = c

    async def callback(self, inter):
        await self.view.jugar(inter, self.c)


class Conecta4(Vista):
    def __init__(self, j1, j2, niv="normal"):
        super().__init__([j1.id] + ([j2.id] if j2 else []))
        self.args = (j1, j2, niv)
        self.j, self.tab, self.turno, self.ult, self.niv = [j1, j2], [[0] * C4_C for _ in range(C4_F)], 0, None, niv
        for c in range(C4_C):
            self.add_item(BotonC4(c))

    def nombre(self, k):
        return self.j[k].display_name if self.j[k] else "Foxy Bot 🦊"

    def lleno(self):
        return all(self.tab[C4_F - 1][c] for c in range(C4_C))

    async def jugar(self, inter, col):
        if self.j[self.turno] and inter.user.id != self.j[self.turno].id:
            return await inter.response.send_message("No es tu turno.", ephemeral=True)
        r = c4_soltar(self.tab, col, self.turno + 1)
        if r is None:
            return await inter.response.send_message("Esa columna está llena.", ephemeral=True)
        self.ult = (r, col)
        txt = None
        if c4_gana_en(self.tab, r, col, self.turno + 1):
            txt = f"🎉 Ganó **{self.nombre(self.turno)}**"
        elif self.lleno():
            txt = "🤝 Empate"
        else:
            self.turno = 1 - self.turno
            if self.j[self.turno] is None:
                await inter.response.defer()
                prof = C4_PROF[self.niv]
                c = await asyncio.to_thread(c4_ia, self.tab, 2, prof) if prof else c4_bot(self.tab, 2, 1)
                self.ult = (c4_soltar(self.tab, c, 2), c)
                if c4_gana_en(self.tab, self.ult[0], c, 2):
                    txt = "🎉 Ganó **Foxy Bot 🦊**"
                elif self.lleno():
                    txt = "🤝 Empate"
                else:
                    self.turno = 0
        for c in range(C4_C):
            self.children[c].disabled = self.tab[C4_F - 1][c] != 0 or txt is not None
        if txt is not None:
            if "Ganó" in txt:
                ganador = 0 if "Foxy Bot" not in txt and self.nombre(0) in txt else 1
                for k in (0, 1):
                    p = self.j[k]
                    if p:
                        if k == ganador:
                            txt += "\n" + economia.premio_txt(inter.guild_id, p.id, "conecta4", self.niv if self.j[1] is None else "normal", 50)
                        else:
                            economia.derrota(inter.guild_id, p.id)
            fin_vista(self, self.revancha)
        if txt is None:
            txt = f"Turno de **{self.nombre(self.turno)}** ({'🔴' if self.turno == 0 else '🟡'})"
        e = emb(f"🔴 Conecta 4 · {NOMBRE_NIV[self.niv]}", txt)
        if not Image:
            e.description += "\n" + "\n".join("".join("⚫🔴🟡"[x] for x in self.tab[r]) for r in range(C4_F - 1, -1, -1))
        e.set_image(url="attachment://c4.png") if Image else None
        if inter.response.is_done():
            await inter.edit_original_response(embed=e, attachments=[archivo(c4_imagen(self.tab, self.ult), "c4.png")] if Image else [], view=self)
        else:
            await enviar_img(inter, e, c4_imagen(self.tab, self.ult) if Image else None, "c4.png", self, editar=True)


async def _revancha_c4(self, inter):
    v = Conecta4(*self.args)
    await enviar_img(inter, emb(f"🔴 Conecta 4 · {NOMBRE_NIV[v.niv]}", f"Turno de **{v.nombre(0)}** (🔴)"),
                     c4_imagen(v.tab) if Image else None, "c4.png", v)


Conecta4.revancha = _revancha_c4

conecta4 = app_commands.Group(name="conecta4", description="Conecta 4 contra el bot o una persona")


@conecta4.command(name="jugar", description="Normal: bot básico. Difícil: piensa 4 jugadas. Extremo: piensa 6")
@app_commands.describe(rival="Otra persona (opcional)")
@app_commands.choices(dificultad=NIV)
async def c4_jugar(inter: discord.Interaction, rival: Optional[discord.Member] = None,
                   dificultad: Optional[app_commands.Choice[str]] = None):
    if rival and (rival.bot or rival.id == inter.user.id):
        rival = None
    if not await economia.canal_ok(inter, "juegos", "conecta4"):
        return
    n = nivel(dificultad)
    v = Conecta4(inter.user, rival, n)
    await enviar_img(inter, emb(f"🔴 Conecta 4 · {NOMBRE_NIV[n]}", f"Turno de **{inter.user.display_name}** (🔴)"),
                     c4_imagen(v.tab) if Image else None, "c4.png", v)


# ================================================================== MEMORIA
MEM_NIV = {"normal": (8, 4, 1.2), "dificil": (10, 5, 0.9), "extremo": (12, 5, 0.6)}
_MEM_COL = ["#ef4444", "#2563eb"]


def icono(d, cx, cy, r, k):
    col, forma = _MEM_COL[k // 6], k % 6
    if forma == 0:
        d.ellipse([cx - r, cy - r, cx + r, cy + r], fill=col)
    elif forma == 1:
        d.rectangle([cx - r, cy - r, cx + r, cy + r], fill=col)
    elif forma == 2:
        d.polygon([(cx, cy - r), (cx + r, cy + r), (cx - r, cy + r)], fill=col)
    elif forma == 3:
        d.polygon([(cx, cy - r * 1.2), (cx + r, cy), (cx, cy + r * 1.2), (cx - r, cy)], fill=col)
    elif forma == 4:
        pts = [(cx + (r * 1.2 if i % 2 == 0 else r * .5) * math.sin(i * math.pi / 5),
                cy - (r * 1.2 if i % 2 == 0 else r * .5) * math.cos(i * math.pi / 5)) for i in range(10)]
        d.polygon(pts, fill=col)
    else:
        d.rectangle([cx - r * .35, cy - r, cx + r * .35, cy + r], fill=col)
        d.rectangle([cx - r, cy - r * .35, cx + r, cy + r * .35], fill=col)


class BotonMem(discord.ui.Button):
    def __init__(self, i, cols):
        super().__init__(style=discord.ButtonStyle.secondary, label=str(i + 1), row=i // cols)
        self.i = i

    async def callback(self, inter):
        await self.view.clic(inter, self.i)


class Memoria(Vista):
    def __init__(self, user, niv="normal"):
        super().__init__([user.id])
        pares, self.cols, self.espera = MEM_NIV[niv]
        self.niv = niv
        self.t = random.sample(range(12), pares) * 2
        random.shuffle(self.t)
        self.hechos, self.vis, self.primero, self.mov, self.bloq = set(), set(), None, 0, False
        for i in range(len(self.t)):
            self.add_item(BotonMem(i, self.cols))

    def imagen(self):
        n, cols, s = len(self.t), self.cols, 84
        filas = (n + cols - 1) // cols
        im = Image.new("RGB", (cols * s + 8, filas * s + 8), "#0f172a")
        d = ImageDraw.Draw(im)
        for i in range(n):
            x, y = 8 + (i % cols) * s - 4, 8 + (i // cols) * s - 4
            if i in self.hechos or i in self.vis:
                d.rounded_rectangle([x, y, x + s - 8, y + s - 8], 10, fill="#e2e8f0" if i in self.vis else "#bbf7d0")
                icono(d, x + (s - 8) / 2, y + (s - 8) / 2, 20, self.t[i])
            else:
                d.rounded_rectangle([x, y, x + s - 8, y + s - 8], 10, fill="#1e3a8a", outline="#60a5fa", width=2)
                centrar(d, x + (s - 8) / 2, y + (s - 8) / 2, str(i + 1), "#bfdbfe", fuente(24))
        return im

    def e(self, fin=False):
        return emb(f"🧠 Memoria · {NOMBRE_NIV[self.niv]}",
                   f"🎉 ¡Completado en **{self.mov}** movimientos!\n{getattr(self, 'premio', '')}" if fin else f"Movimientos: {self.mov} · Parejas: {len(self.hechos) // 2}/{len(self.t) // 2}")

    async def clic(self, inter, i):
        if self.bloq or i in self.hechos or i == self.primero:
            return await inter.response.defer()
        self.vis.add(i)
        self.children[i].style = discord.ButtonStyle.primary
        if self.primero is None:
            self.primero = i
            return await enviar_img(inter, self.e(), self.imagen() if Image else None, "mem.png", self, editar=True)
        j, self.primero = self.primero, None
        self.mov += 1
        if self.t[i] == self.t[j]:
            for k in (i, j):
                self.hechos.add(k)
                self.vis.discard(k)
                self.children[k].style = discord.ButtonStyle.success
                self.children[k].disabled = True
            fin = len(self.hechos) == len(self.t)
            if fin:
                fin_vista(self, self.revancha)
                self.premio = economia.premio_txt(inter.guild_id, inter.user.id, "memoria", self.niv, max(25, 100 - self.mov * 3))
            return await enviar_img(inter, self.e(fin), self.imagen() if Image else None, "mem.png", self, editar=True)
        self.bloq = True
        await enviar_img(inter, self.e(), self.imagen() if Image else None, "mem.png", self, editar=True)
        await asyncio.sleep(self.espera)
        for k in (i, j):
            self.vis.discard(k)
            self.children[k].style = discord.ButtonStyle.secondary
        self.bloq = False
        try:
            await inter.edit_original_response(embed=self.e(), attachments=[archivo(self.imagen(), "mem.png")] if Image else [], view=self)
        except Exception:
            pass


async def _revancha_mem(self, inter):
    v = Memoria(inter.user, self.niv)
    await enviar_img(inter, v.e(), v.imagen() if Image else None, "mem.png", v)


Memoria.revancha = _revancha_mem

memoria = app_commands.Group(name="memoria", description="Encuentra las parejas")


@memoria.command(name="jugar", description="Normal: 8 parejas. Difícil: 10 parejas. Extremo: 12 parejas y menos tiempo")
@app_commands.choices(dificultad=NIV)
async def mem_jugar(inter: discord.Interaction, dificultad: Optional[app_commands.Choice[str]] = None):
    if not await economia.canal_ok(inter, "juegos", "memoria"):
        return
    v = Memoria(inter.user, nivel(dificultad))
    await enviar_img(inter, v.e(), v.imagen() if Image else None, "mem.png", v)


# ================================================================== TRIVIA
PREGUNTAS = [
    ("¿Cuál es la capital de Australia?", ["Sídney", "Canberra", "Melbourne", "Perth"], 1),
    ("¿Cuántos planetas tiene el sistema solar?", ["7", "8", "9", "10"], 1),
    ("¿Quién pintó la Mona Lisa?", ["Picasso", "Van Gogh", "Leonardo da Vinci", "Miguel Ángel"], 2),
    ("¿Qué símbolo químico tiene el oro?", ["Ag", "Au", "Fe", "Or"], 1),
    ("¿Cuál es el océano más grande?", ["Atlántico", "Índico", "Ártico", "Pacífico"], 3),
    ("¿Cuántos lados tiene un hexágono?", ["5", "6", "7", "8"], 1),
    ("¿Quién escribió Don Quijote de la Mancha?", ["Cervantes", "Lope de Vega", "Quevedo", "Borges"], 0),
    ("¿Cuál es el animal terrestre más rápido?", ["León", "Caballo", "Guepardo", "Antílope"], 2),
    ("¿Cuántos huesos tiene un adulto?", ["186", "206", "226", "246"], 1),
    ("¿Qué planeta se conoce como el planeta rojo?", ["Venus", "Júpiter", "Marte", "Mercurio"], 2),
    ("¿En qué año llegó el ser humano a la Luna?", ["1959", "1965", "1969", "1975"], 2),
    ("¿Cuál es el río más largo de Sudamérica?", ["Orinoco", "Amazonas", "Paraná", "Magdalena"], 1),
    ("¿Qué gas es el más abundante en el aire?", ["Oxígeno", "Nitrógeno", "Hidrógeno", "Dióxido de carbono"], 1),
    ("¿Cuál es la capital de Japón?", ["Kioto", "Osaka", "Tokio", "Nagoya"], 2),
    ("¿Qué instrumento tiene 88 teclas?", ["Órgano", "Piano", "Acordeón", "Arpa"], 1),
    ("¿Cuál es la moneda de Japón?", ["Yuan", "Won", "Yen", "Baht"], 2),
    ("¿Cuánto es 7 × 8?", ["54", "56", "58", "64"], 1),
    ("¿Cuál es el hueso más largo del cuerpo humano?", ["Húmero", "Tibia", "Fémur", "Radio"], 2),
    ("¿Cuál es la capital de Canadá?", ["Toronto", "Ottawa", "Vancouver", "Montreal"], 1),
    ("¿Cuál es el mamífero más grande del mundo?", ["Elefante", "Ballena azul", "Jirafa", "Tiburón ballena"], 1),
]
PREGUNTAS_DIF = [
    ("¿En qué año cayó el Muro de Berlín?", ["1985", "1987", "1989", "1991"], 2),
    ("¿Qué elemento químico tiene número atómico 26?", ["Cobre", "Hierro", "Níquel", "Zinc"], 1),
    ("¿Quién escribió «Cien años de soledad»?", ["Vargas Llosa", "Cortázar", "García Márquez", "Neruda"], 2),
    ("¿Cuál es la capital de Mongolia?", ["Astaná", "Ulán Bator", "Biskek", "Taskent"], 1),
    ("¿Qué científica ganó dos premios Nobel en disciplinas distintas?", ["Rosalind Franklin", "Lise Meitner", "Marie Curie", "Dorothy Hodgkin"], 2),
    ("¿Cuál es el hueso más pequeño del cuerpo humano?", ["Estribo", "Martillo", "Yunque", "Falange"], 0),
    ("¿Cuántos corazones tiene un pulpo?", ["1", "2", "3", "4"], 2),
    ("¿Cuál es el punto más profundo de los océanos?", ["Fosa de Puerto Rico", "Fosa de las Marianas", "Fosa de Java", "Fosa de Tonga"], 1),
    ("¿En qué año comenzó la Primera Guerra Mundial?", ["1912", "1914", "1916", "1918"], 1),
    ("¿Quién pintó «La persistencia de la memoria»?", ["Dalí", "Miró", "Magritte", "Ernst"], 0),
    ("¿Cuál es el símbolo químico del sodio?", ["So", "Sd", "Na", "S"], 2),
    ("¿Qué número romano representa el 500?", ["C", "D", "L", "M"], 1),
    ("¿Cuál es, aproximadamente, la velocidad de la luz?", ["30.000 km/s", "300.000 km/s", "3.000.000 km/s", "150.000 km/s"], 1),
    ("¿Quién compuso «Las cuatro estaciones»?", ["Bach", "Vivaldi", "Mozart", "Haydn"], 1),
    ("¿Cuál es el río más largo de Europa?", ["Danubio", "Rin", "Volga", "Elba"], 2),
    ("¿Qué órgano produce la insulina?", ["Hígado", "Riñón", "Páncreas", "Bazo"], 2),
]
TRIVIA_NIV = {"normal": (20, None), "dificil": (15, None), "extremo": (8, 3)}   # segundos, vidas
_trivia = {}


def trivia_imagen(texto, pts, racha, extra):
    im = Image.new("RGB", (640, 260), "#1e1b4b")
    d = ImageDraw.Draw(im)
    d.rounded_rectangle([10, 10, 630, 250], 16, outline="#f97316", width=3)
    y = 34
    for lin in envolver(d, texto, fuente(26), 580):
        d.text((30, y), lin, fill="white", font=fuente(26))
        y += 36
    d.text((30, 215), f"Aciertos {pts}   Racha {racha}   {extra}", fill="#fdba74", font=fuente(18))
    return im


class BotonTrivia(discord.ui.Button):
    def __init__(self, i, texto):
        super().__init__(style=discord.ButtonStyle.primary, label=texto[:80], row=i // 2)
        self.i = i

    async def callback(self, inter):
        await self.view.responder_(inter, self.i)


class BotonSiguiente(discord.ui.Button):
    def __init__(self, niv):
        super().__init__(style=discord.ButtonStyle.secondary, label="Otra pregunta ➡️", row=2)
        self.niv = niv

    async def callback(self, inter):
        v = Trivia(inter.user, self.niv)
        await v.mostrar(inter, editar=True)


class Trivia(Vista):
    def __init__(self, user, niv="normal"):
        super().__init__([user.id], timeout=300)
        self.user, self.niv = user, niv
        self.lim = TRIVIA_NIV[niv][0]
        self.p, ops, ok = random.choice(PREGUNTAS if niv == "normal" else PREGUNTAS_DIF)
        self.ops = random.sample(ops, 4)
        self.ok = self.ops.index(ops[ok])
        self.t0 = time.time()
        for i, o in enumerate(self.ops):
            self.add_item(BotonTrivia(i, o))

    def st(self):
        return _trivia.setdefault(self.user.id, {"pts": 0, "racha": 0, "vidas": TRIVIA_NIV[self.niv][1], "c": 1})

    @discord.ui.button(label="🎯 50/50", style=discord.ButtonStyle.secondary, row=2)
    async def comodin(self, inter, button):
        s = self.st()
        if s["c"] <= 0:
            return await inter.response.send_message("Ya usaste el 50/50 en esta partida.", ephemeral=True)
        s["c"] -= 1
        malos = [b for k, b in enumerate(self.children[1:5]) if k != self.ok and not b.disabled]
        for b in random.sample(malos, min(2, len(malos))):
            b.disabled = True
        button.disabled = True
        await inter.response.edit_message(view=self)

    def e(self, extra=""):
        s = self.st()
        vidas = f" · Vidas {s['vidas']}" if s["vidas"] is not None else ""
        e = emb(f"❓ Trivia · {NOMBRE_NIV[self.niv]}", extra)
        return e, trivia_imagen(self.p, s["pts"], s["racha"], f"Tiempo {self.lim}s{vidas}")

    async def mostrar(self, inter, editar=False):
        e, img = self.e()
        await enviar_img(inter, e, img if Image else None, "trivia.png", self, editar=editar)
        if editar:
            self.msg = inter.message

    async def responder_(self, inter, i):
        s = self.st()
        tarde = time.time() - self.t0 > self.lim
        acierto = i == self.ok and not tarde
        premio = ""
        if acierto:
            s["pts"] += 1
            s["racha"] += 1
            premio = economia.premio_txt(inter.guild_id, self.user.id, "trivia", self.niv, 15)
        else:
            s["racha"] = 0
            if s["vidas"] is not None:
                s["vidas"] -= 1
        self.children[0].disabled = True
        for k, b in enumerate(self.children[1:5]):
            b.disabled = True
            b.style = discord.ButtonStyle.success if k == self.ok else (discord.ButtonStyle.danger if k == i else discord.ButtonStyle.secondary)
        res = "✅ ¡Correcto!" if acierto else (f"⏱️ ¡Tiempo agotado! Era **{self.ops[self.ok]}**" if tarde else f"❌ Era **{self.ops[self.ok]}**")
        res += ("\n" + premio) if premio else ""
        if s["vidas"] == 0:
            res += f"\n\n💀 Sin vidas. Total de aciertos: **{s['pts']}**"
            _trivia.pop(self.user.id, None)
            self.add_item(BotonOtra(lambda i, n=self.niv: _trivia_nueva(i, n)))
        else:
            self.add_item(BotonSiguiente(self.niv))
        e, img = self.e(f"**{self.p}**\n{res}")
        await enviar_img(inter, e, img if Image else None, "trivia.png", self, editar=True)


async def _trivia_nueva(inter, n):
    _trivia.pop(inter.user.id, None)
    await Trivia(inter.user, n).mostrar(inter)


trivia = app_commands.Group(name="trivia", description="Preguntas de cultura general")


@trivia.command(name="jugar", description="Normal: 20 s. Difícil: preguntas duras y 15 s. Extremo: 8 s y 3 vidas")
@app_commands.choices(dificultad=NIV)
async def trivia_jugar(inter: discord.Interaction, dificultad: Optional[app_commands.Choice[str]] = None):
    if await economia.canal_ok(inter, "juegos", "trivia"):
        await _trivia_nueva(inter, nivel(dificultad))


# ================================================================ BLACKJACK
PALOS = "♠♥♦♣"
RANGOS = ["A", "2", "3", "4", "5", "6", "7", "8", "9", "10", "J", "Q", "K"]


def bj_valor(cartas):
    total = sum(10 if r >= 10 else (11 if r == 1 else r) for r, _ in cartas)
    ases = sum(1 for r, _ in cartas if r == 1)
    while total > 21 and ases:
        total -= 10
        ases -= 1
    return total


def bj_blando(cartas):
    duro = sum(min(r, 10) for r, _ in cartas)
    return any(r == 1 for r, _ in cartas) and duro + 10 <= 21


def bj_imagen(yo, casa, ocultar):
    w = 90 + max(len(yo), len(casa)) * 62
    im = Image.new("RGB", (w, 250), "#14532d")
    d = ImageDraw.Draw(im)
    d.text((10, 6), f"Casa {'?' if ocultar else bj_valor(casa)}", fill="#d1fae5", font=fuente(18))
    d.text((10, 128), f"Tú {bj_valor(yo)}", fill="#d1fae5", font=fuente(18))
    for k, c in enumerate(casa):
        carta_dibujo(d, 10 + k * 62, 30, c, boca=not (ocultar and k == 1))
    for k, c in enumerate(yo):
        carta_dibujo(d, 10 + k * 62, 152, c)
    return im


BJ_TXT = {"normal": "La casa se planta en 17", "dificil": "La casa pide con 17 blando", "extremo": "La casa llega a 18 y el empate la favorece"}


class Blackjack(Vista):
    def __init__(self, user, niv="normal", apuesta=0, gid=None):
        super().__init__([user.id], timeout=600)
        self.niv, self.apuesta, self.gid, self.uid, self.premio = niv, apuesta, gid, user.id, ""
        self.mazo = [(r, s) for r in range(1, 14) for s in range(4)]
        random.shuffle(self.mazo)
        self.yo = [self.mazo.pop(), self.mazo.pop()]
        self.casa = [self.mazo.pop(), self.mazo.pop()]
        self.fin = None
        if bj_valor(self.yo) == 21:
            self.cerrar()

    def casa_pide(self):
        v = bj_valor(self.casa)
        if self.niv == "extremo":
            return v < 18
        return v < 17 or (self.niv == "dificil" and v == 17 and bj_blando(self.casa))

    def cerrar(self):
        while self.casa_pide():
            self.casa.append(self.mazo.pop())
        a, b = bj_valor(self.yo), bj_valor(self.casa)
        if a > 21:
            self.fin = "💀 Te pasaste"
        elif b > 21 or a > b:
            self.fin = "🎉 ¡Ganas!" + (" ¡Blackjack!" if a == 21 and len(self.yo) == 2 else "")
        elif a == b:
            self.fin = "😿 Empate: gana la casa" if self.niv == "extremo" else "🤝 Empate"
        else:
            self.fin = "😿 Gana la casa"
        gano = "Ganas" in self.fin
        if self.apuesta:
            mult = (2.5 if "Blackjack" in self.fin else 2) if gano else (1 if "Empate" in self.fin and "casa" not in self.fin else 0)
            pago, nota = economia.liquidar(self.gid, self.uid, self.apuesta, mult)
            self.premio = (f"\n🎰 +{economia.fmt(pago)} {economia.MONEDA}" if pago > self.apuesta else "") + nota
        elif gano:
            self.premio = "\n" + economia.premio_txt(self.gid, self.uid, "blackjack", self.niv, 20)
        elif "Gana la casa" in self.fin or "Te pasaste" in self.fin:
            economia.derrota(self.gid, self.uid)
        fin_vista(self, self.revancha)

    def e(self):
        ap = f" · Apuesta: {economia.fmt(self.apuesta)} {economia.MONEDA}" if self.apuesta else ""
        return emb(f"🃏 Blackjack · {NOMBRE_NIV[self.niv]}{ap}", (self.fin or "¿Pides carta o te plantas?") + self.premio + f"\n_{BJ_TXT[self.niv]}_")

    async def pintar(self, inter):
        await enviar_img(inter, self.e(), bj_imagen(self.yo, self.casa, not self.fin) if Image else None, "bj.png", self, editar=True)

    @discord.ui.button(label="Pedir", style=discord.ButtonStyle.primary)
    async def pedir(self, inter, button):
        self.children[2].disabled = True
        self.yo.append(self.mazo.pop())
        if bj_valor(self.yo) >= 21:
            self.cerrar()
        await self.pintar(inter)

    @discord.ui.button(label="Plantarse", style=discord.ButtonStyle.secondary)
    async def plantar(self, inter, button):
        self.cerrar()
        await self.pintar(inter)

    @discord.ui.button(label="✖️2 Doblar", style=discord.ButtonStyle.danger)
    async def doblar(self, inter, button):
        if len(self.yo) != 2:
            return await inter.response.send_message("Solo puedes doblar con tus 2 primeras cartas.", ephemeral=True)
        if self.apuesta:
            u = economia.usr(self.gid, self.uid)
            if u["m"] < self.apuesta:
                return await inter.response.send_message("No tienes monedas para doblar.", ephemeral=True)
            u["m"] -= self.apuesta
            self.apuesta *= 2
            economia.guardar()
        self.yo.append(self.mazo.pop())
        self.cerrar()
        await self.pintar(inter)


async def bj_iniciar(inter, n, apuesta):
    if not await economia.canal_ok(inter, "casino" if apuesta else "juegos", "blackjack"):
        return
    if apuesta and not await economia.validar_apuesta(inter, apuesta):
        return
    v = Blackjack(inter.user, n, apuesta, inter.guild_id)
    await enviar_img(inter, v.e(), bj_imagen(v.yo, v.casa, not v.fin) if Image else None, "bj.png", v)


async def _revancha_bj(self, inter):
    await bj_iniciar(inter, self.niv, self.apuesta)


Blackjack.revancha = _revancha_bj

blackjack = app_commands.Group(name="blackjack", description="Llega a 21 sin pasarte")


@blackjack.command(name="jugar", description="Normal: casa en 17. Difícil: pide con 17 blando. Extremo: casa en 18 y gana empates")
@app_commands.choices(dificultad=NIV)
@app_commands.describe(apuesta="Monedas a apostar en el casino (opcional). Ganas x2, blackjack x2.5")
async def bj_jugar(inter: discord.Interaction, dificultad: Optional[app_commands.Choice[str]] = None,
                   apuesta: Optional[app_commands.Range[int, 10, 1000000]] = None):
    await bj_iniciar(inter, nivel(dificultad), apuesta or 0)


# =============================================================== MASTERMIND
MM_COL = {"R": "🔴", "N": "🟠", "V": "🟢", "A": "🔵", "M": "🟣", "Y": "🟡", "K": "🟤"}
MM_HEX = {"R": "#ef4444", "N": "#f97316", "V": "#22c55e", "A": "#3b82f6", "M": "#a855f7", "Y": "#facc15", "K": "#92400e"}
MM_NIV = {"normal": (4, "RNVAMY", 8), "dificil": (5, "RNVAMY", 8), "extremo": (5, "RNVAMYK", 7)}   # posiciones, colores, intentos
_mm = {}
mastermind = app_commands.Group(name="mastermind", description="Descifra el código de colores")


def mm_puntos(secreto, intento):
    exactos = sum(a == b for a, b in zip(secreto, intento))
    comun = sum((Counter(secreto) & Counter(intento)).values())
    return exactos, comun - exactos


def mm_imagen(st):
    n, mx, s = st["n"], st["max"], 46
    im = Image.new("RGB", (n * s + 20 + n * 14 + 20, mx * s + 12), "#1f2937")
    d = ImageDraw.Draw(im)
    for r in range(mx):
        y = 6 + r * s
        cod, (neg, bla) = st["i"][r] if r < len(st["i"]) else (None, (0, 0))
        for c in range(n):
            x = 10 + c * s
            d.ellipse([x + 4, y + 4, x + s - 4, y + s - 4], fill=MM_HEX[cod[c]] if cod else "#374151")
        for k in range(n):
            px, py = 10 + n * s + 14 + (k % 3) * 14, y + 8 + (k // 3) * 16
            col = "#111111" if k < neg else ("#f9fafb" if k < neg + bla else "#4b5563")
            d.ellipse([px, py, px + 10, py + 10], fill=col, outline="#9ca3af")
    return im


async def mm_empezar(inter, n):
    pos, cols, mx = MM_NIV[n]
    _mm[inter.user.id] = {"s": "".join(random.choice(cols) for _ in range(pos)), "i": [], "n": pos, "max": mx, "c": cols, "niv": n}
    leyenda = " ".join(f"{MM_COL[c]}{c}" for c in cols)
    e = emb(f"🔐 Mastermind · {NOMBRE_NIV[n]}", f"Colores: {leyenda}\nUsa `/mastermind probar` con {pos} letras, ej. `{cols[:pos]}`.\n"
            f"Tienes {mx} intentos. ⚫ = color y lugar correctos · ⚪ = color correcto en otro lugar")
    await enviar_img(inter, e, mm_imagen(_mm[inter.user.id]) if Image else None, "mm.png")


@mastermind.command(name="nuevo", description="Normal: 4 casillas. Difícil: 5. Extremo: 5, 7 colores y 7 intentos")
@app_commands.choices(dificultad=NIV)
async def mm_nuevo(inter: discord.Interaction, dificultad: Optional[app_commands.Choice[str]] = None):
    if await economia.canal_ok(inter, "juegos", "mastermind"):
        await mm_empezar(inter, nivel(dificultad))


@mastermind.command(name="probar", description="Prueba un código (letras de colores)")
@app_commands.describe(codigo="Ejemplo: RNVA")
async def mm_probar(inter: discord.Interaction, codigo: str):
    st = _mm.get(inter.user.id)
    if not st:
        return await inter.response.send_message("No tienes partida. Usa `/mastermind nuevo`.", ephemeral=True)
    c = codigo.strip().upper()
    if len(c) != st["n"] or any(x not in st["c"] for x in c):
        return await inter.response.send_message(f"Usa {st['n']} letras de: {' '.join(st['c'])}.", ephemeral=True)
    st["i"].append((c, mm_puntos(st["s"], c)))
    fin, vista = "", None
    if c == st["s"]:
        fin = f"🎉 ¡Lo descifraste en {len(st['i'])} intentos!\n" + economia.premio_txt(
            inter.guild_id, inter.user.id, "mastermind", st["niv"], 60 + (st["max"] - len(st["i"])) * 10)
        _mm.pop(inter.user.id)
        vista = OtraVez([inter.user.id], lambda i, n=st["niv"]: mm_empezar(i, n))
    elif len(st["i"]) >= st["max"]:
        fin = f"💀 Era {''.join(MM_COL[x] for x in st['s'])}"
        _mm.pop(inter.user.id)
        economia.derrota(inter.guild_id, inter.user.id)
        vista = OtraVez([inter.user.id], lambda i, n=st["niv"]: mm_empezar(i, n))
    texto = "\n".join("".join(MM_COL[x] for x in cod) + "  " + "⚫" * n + "⚪" * b for cod, (n, b) in st["i"])
    e = emb(f"🔐 Mastermind · {NOMBRE_NIV[st['niv']]}", (fin + "\n" if fin else "") + f"Intento {len(st['i'])}/{st['max']}")
    if not Image:
        e.description += "\n" + texto
    await enviar_img(inter, e, mm_imagen(st) if Image else None, "mm.png", vista)


# ============================================================ MAYOR O MENOR
MOM_NIV = {"normal": (8, None), "dificil": (12, None), "extremo": (16, 10)}   # meta de racha, segundos por jugada
_mom = {}


def mom_imagen(hist, actual, racha, meta):
    im = Image.new("RGB", (380, 230), "#14532d")
    d = ImageDraw.Draw(im)
    for k, c in enumerate(hist[-4:]):
        carta_dibujo(d, 12 + k * 36, 20, c, w=50, h=70)
    carta_dibujo(d, 205, 20, actual, w=150, h=200)
    d.text((12, 130), f"Racha {racha}/{meta}", fill="#d1fae5", font=fuente(22))
    d.rounded_rectangle([12, 170, 172, 186], 6, outline="#d1fae5")
    d.rounded_rectangle([12, 170, 12 + 160 * racha / meta, 186], 6, fill="#4ade80")
    return im


class MayorMenor(Vista):
    def __init__(self, user, niv="normal"):
        super().__init__([user.id], timeout=600)
        self.niv, (self.meta, self.lim) = niv, MOM_NIV[niv]
        self.c = (random.randint(1, 13), random.randint(0, 3))
        self.hist, self.racha, self.t0 = [], 0, time.time()

    def e(self, extra=""):
        t = f" · ⏱️ {self.lim}s por jugada" if self.lim else ""
        return emb(f"🎴 Mayor o menor · {NOMBRE_NIV[self.niv]}", f"Llega a **{self.meta}** aciertos seguidos{t}. El empate pierde." + extra)

    async def elegir(self, inter, mayor):
        n = (random.randint(1, 13), random.randint(0, 3))
        tarde = self.lim and time.time() - self.t0 > self.lim
        ok = ((n[0] > self.c[0]) if mayor else (n[0] < self.c[0])) and not tarde
        self.hist.append(self.c)
        if ok:
            self.racha += 1
            self.c, self.t0 = n, time.time()
            if self.racha >= self.meta:
                _mom[inter.user.id] = _mom.get(inter.user.id, 0) + 1
                fin_vista(self, self.revancha)
                prem = economia.premio_txt(inter.guild_id, inter.user.id, "mayormenor", self.niv, 70)
                return await enviar_img(inter, self.e("\n🏆 **¡Meta lograda!**\n" + prem), mom_imagen(self.hist, n, self.racha, self.meta) if Image else None, "mom.png", self, editar=True)
            return await enviar_img(inter, self.e(f"\n✅ Salió {RANGOS[n[0] - 1]}"), mom_imagen(self.hist, n, self.racha, self.meta) if Image else None, "mom.png", self, editar=True)
        fin_vista(self, self.revancha)
        economia.derrota(inter.guild_id, inter.user.id)
        motivo = "⏱️ Tiempo agotado" if tarde else f"❌ Salió **{RANGOS[n[0] - 1]}**"
        await enviar_img(inter, self.e(f"\n{motivo}. Racha final: **{self.racha}**"), mom_imagen(self.hist, n, self.racha, self.meta) if Image else None, "mom.png", self, editar=True)

    @discord.ui.button(label="Mayor ⬆️", style=discord.ButtonStyle.success)
    async def mayor(self, inter, button):
        await self.elegir(inter, True)

    @discord.ui.button(label="Menor ⬇️", style=discord.ButtonStyle.danger)
    async def menor(self, inter, button):
        await self.elegir(inter, False)


async def _revancha_mom(self, inter):
    v = MayorMenor(inter.user, self.niv)
    await enviar_img(inter, v.e(), mom_imagen(v.hist, v.c, 0, v.meta) if Image else None, "mom.png", v)


MayorMenor.revancha = _revancha_mom

mayormenor = app_commands.Group(name="mayormenor", description="¿La siguiente carta será mayor o menor?")


@mayormenor.command(name="jugar", description="Normal: 8 aciertos seguidos. Difícil: 12. Extremo: 16 con 10 s por jugada")
@app_commands.choices(dificultad=NIV)
async def mom_jugar(inter: discord.Interaction, dificultad: Optional[app_commands.Choice[str]] = None):
    if not await economia.canal_ok(inter, "juegos", "mayormenor"):
        return
    v = MayorMenor(inter.user, nivel(dificultad))
    await enviar_img(inter, v.e(), mom_imagen(v.hist, v.c, 0, v.meta) if Image else None, "mom.png", v)


# =============================================================== BUSCAMINAS
MINAS_NIV = {"normal": 12, "dificil": 16, "extremo": 22}
_minas = {}
buscaminas = app_commands.Group(name="buscaminas", description="Descubre casillas sin tocar una mina")
_NUMCOL = {1: "#2563eb", 2: "#16a34a", 3: "#dc2626", 4: "#7c3aed", 5: "#b45309", 6: "#0891b2", 7: "#111827", 8: "#6b7280"}


class Minas:
    N = 8

    def __init__(self, minas, niv):
        self.minas_n, self.niv = minas, niv
        self.minas, self.abierto, self.bandera = None, set(), set()
        self.perdio = self.gano = False

    def vecinos(self, r, c):
        return [(r + a, c + b) for a in (-1, 0, 1) for b in (-1, 0, 1)
                if (a or b) and 0 <= r + a < self.N and 0 <= c + b < self.N]

    def cuenta(self, r, c):
        return sum(v in self.minas for v in self.vecinos(r, c))

    def abrir(self, r, c):
        if self.minas is None:                           # la primera casilla nunca es mina
            libres = [(a, b) for a in range(self.N) for b in range(self.N) if (a, b) != (r, c) and (a, b) not in self.vecinos(r, c)]
            self.minas = set(random.sample(libres, self.minas_n))
        if (r, c) in self.bandera or (r, c) in self.abierto:
            return
        if (r, c) in self.minas:
            self.perdio = True
            return
        pila = [(r, c)]
        while pila:
            p = pila.pop()
            if p in self.abierto or p in self.bandera:
                continue
            self.abierto.add(p)
            if self.cuenta(*p) == 0:
                pila.extend(self.vecinos(*p))
        self.gano = len(self.abierto) == self.N * self.N - self.minas_n


def minas_imagen(m):
    n, s, o = Minas.N, 50, 30
    im = Image.new("RGB", (o + n * s, o + n * s), "#1f2937")
    d = ImageDraw.Draw(im)
    for i in range(n):
        centrar(d, o + i * s + s / 2, o / 2, "ABCDEFGH"[i], "#9ca3af", fuente(16))
        centrar(d, o / 2, o + i * s + s / 2, str(i + 1), "#9ca3af", fuente(16))
    fin = m.perdio or m.gano
    for r in range(n):
        for c in range(n):
            x, y = o + c * s, o + r * s
            abierta = (r, c) in m.abierto
            d.rectangle([x + 1, y + 1, x + s - 1, y + s - 1], fill="#e5e7eb" if abierta else "#4b5563")
            if abierta:
                k = m.cuenta(r, c)
                if k:
                    centrar(d, x + s / 2, y + s / 2, str(k), _NUMCOL[k], fuente(26))
            elif fin and m.minas and (r, c) in m.minas:
                d.rectangle([x + 1, y + 1, x + s - 1, y + s - 1], fill="#fecaca")
                d.ellipse([x + 14, y + 14, x + s - 14, y + s - 14], fill="#111827")
            elif (r, c) in m.bandera:
                d.line([x + 18, y + 10, x + 18, y + s - 10], fill="#f9fafb", width=3)
                d.polygon([(x + 18, y + 10), (x + s - 12, y + 18), (x + 18, y + 26)], fill="#ef4444")
    return im


def _parse_casilla(txt):
    m = re.fullmatch(r"([a-hA-H])\s*([1-8])", txt.strip())
    return (int(m.group(2)) - 1, "abcdefgh".index(m.group(1).lower())) if m else None


async def minas_mostrar(inter, m, extra=""):
    vista = None
    if m.perdio or m.gano:
        vista = OtraVez([inter.user.id], lambda i, n=m.niv: minas_empezar(i, n))
        if m.gano:
            extra = "🏆 **¡Despejaste todo el campo!**\n" + economia.premio_txt(inter.guild_id, inter.user.id, "buscaminas", m.niv, 80)
        else:
            economia.derrota(inter.guild_id, inter.user.id)
    estado = "💥 **¡Boom! Pisaste una mina.**" if m.perdio else extra
    e = emb(f"💣 Buscaminas · {NOMBRE_NIV[m.niv]}", f"{m.minas_n} minas. {estado}")
    if Image:
        await enviar_img(inter, e, minas_imagen(m), "minas.png", vista)
    else:
        await responder(inter, vista, embed=e)


async def minas_empezar(inter, n):
    _minas[inter.user.id] = m = Minas(MINAS_NIV[n], n)
    await minas_mostrar(inter, m, "Usa `/buscaminas abrir` con una casilla, por ejemplo `C4`.")


@buscaminas.command(name="nuevo", description="Normal: 12 minas. Difícil: 16. Extremo: 22")
@app_commands.choices(dificultad=NIV)
async def minas_nuevo(inter: discord.Interaction, dificultad: Optional[app_commands.Choice[str]] = None):
    if await economia.canal_ok(inter, "juegos", "buscaminas"):
        await minas_empezar(inter, nivel(dificultad))


@buscaminas.command(name="abrir", description="Abre una casilla (ejemplo: C4)")
@app_commands.describe(casilla="Columna A-H y fila 1-8, por ejemplo C4")
async def minas_abrir(inter: discord.Interaction, casilla: str):
    m = _minas.get(inter.user.id)
    pos = _parse_casilla(casilla)
    if not m or m.perdio or m.gano:
        return await inter.response.send_message("No tienes partida. Usa `/buscaminas nuevo`.", ephemeral=True)
    if pos is None:
        return await inter.response.send_message("Escribe una casilla como `C4` (columna A-H, fila 1-8).", ephemeral=True)
    m.abrir(*pos)
    await minas_mostrar(inter, m)


@buscaminas.command(name="bandera", description="Pon o quita una bandera (ejemplo: C4)")
@app_commands.describe(casilla="Columna A-H y fila 1-8, por ejemplo C4")
async def minas_bandera(inter: discord.Interaction, casilla: str):
    m = _minas.get(inter.user.id)
    pos = _parse_casilla(casilla)
    if not m or m.perdio or m.gano:
        return await inter.response.send_message("No tienes partida. Usa `/buscaminas nuevo`.", ephemeral=True)
    if pos is None or pos in m.abierto:
        return await inter.response.send_message("Casilla no válida.", ephemeral=True)
    m.bandera.symmetric_difference_update({pos})
    await minas_mostrar(inter, m)


# ============================================================ ADIVINA QUIÉN
ANIMALES = {
    "perro": ("🐶", {"mamifero", "domestico", "peludo", "carnivoro"}), "gato": ("🐱", {"mamifero", "domestico", "peludo", "carnivoro"}),
    "vaca": ("🐮", {"mamifero", "domestico", "grande"}), "caballo": ("🐴", {"mamifero", "domestico", "grande", "peludo"}),
    "cerdo": ("🐷", {"mamifero", "domestico"}), "oveja": ("🐑", {"mamifero", "domestico", "peludo"}),
    "gallina": ("🐔", {"ave", "domestico"}), "pato": ("🦆", {"ave", "nada", "vuela", "domestico"}),
    "aguila": ("🦅", {"ave", "vuela", "carnivoro"}), "pinguino": ("🐧", {"ave", "nada"}),
    "loro": ("🦜", {"ave", "vuela"}), "tiburon": ("🦈", {"pez", "nada", "carnivoro", "grande"}),
    "delfin": ("🐬", {"mamifero", "nada", "carnivoro"}), "ballena": ("🐋", {"mamifero", "nada", "grande"}),
    "pulpo": ("🐙", {"nada", "carnivoro"}), "cocodrilo": ("🐊", {"reptil", "nada", "carnivoro", "grande"}),
    "serpiente": ("🐍", {"reptil", "carnivoro"}), "tortuga": ("🐢", {"reptil", "nada"}),
    "leon": ("🦁", {"mamifero", "carnivoro", "grande", "peludo"}), "elefante": ("🐘", {"mamifero", "grande"}),
    "jirafa": ("🦒", {"mamifero", "grande"}), "oso": ("🐻", {"mamifero", "carnivoro", "grande", "peludo"}),
    "murcielago": ("🦇", {"mamifero", "vuela"}), "mariposa": ("🦋", {"vuela"}),
}
ATRIBUTOS = {"mamifero": "¿Es un mamífero?", "ave": "¿Es un ave?", "pez": "¿Es un pez?", "reptil": "¿Es un reptil?",
             "vuela": "¿Puede volar?", "nada": "¿Nada?", "domestico": "¿Es doméstico?", "carnivoro": "¿Come carne?",
             "grande": "¿Es grande?", "peludo": "¿Tiene pelo?"}
QUIEN_NIV = {"normal": 8, "dificil": 5, "extremo": 3}
_quien = {}
quien = app_commands.Group(name="quien", description="Adivina qué animal pensó el bot")


def quien_posibles(st):
    return {n for n, (_, a) in ANIMALES.items() if all((k in a) == r for k, r in st["q"])}


def quien_imagen(posibles, revelar=None):
    cols, cw, ch = 6, 104, 96
    filas = (len(ANIMALES) + cols - 1) // cols
    im = Image.new("RGB", (cols * cw + 8, filas * ch + 8), "#0f172a")
    d = ImageDraw.Draw(im)
    for i, (n, (e, _)) in enumerate(ANIMALES.items()):
        x, y = 8 + (i % cols) * cw - 4, 8 + (i // cols) * ch - 4
        vivo = n in posibles
        fondo = "#fde68a" if revelar == n else ("#1e293b" if vivo else "#0b1220")
        d.rounded_rectangle([x, y, x + cw - 8, y + ch - 8], 10, fill=fondo, outline="#475569" if vivo else "#1f2937")
        icono_ = emoji_img(e, 52)
        if icono_ is not None:
            if not vivo:
                icono_ = icono_.convert("LA").convert("RGBA")
                icono_.putalpha(70)
            im.paste(icono_, (int(x + (cw - 8 - 52) / 2), y + 6), icono_)
        else:
            centrar(d, x + (cw - 8) / 2, y + 28, n[:2].upper(), "#e2e8f0" if vivo else "#475569", fuente(26))
        centrar(d, x + (cw - 8) / 2, y + ch - 24, n, ("#0f172a" if revelar == n else "#e2e8f0") if vivo else "#475569", fuente(13))
        if not vivo:
            d.line([x + 14, y + 12, x + cw - 22, y + ch - 20], fill="#ef4444", width=3)
    return im


async def quien_empezar(inter, n):
    _quien[inter.user.id] = st = {"a": random.choice(list(ANIMALES)), "q": [], "n": QUIEN_NIV[n], "niv": n}
    e = emb(f"🕵️ Adivina quién · {NOMBRE_NIV[n]}", f"Pensé un animal de este tablero. Tienes **{st['n']}** preguntas con `/quien preguntar`.\n"
            "Adivina con `/quien adivinar` (si fallas, pierdes).")
    await enviar_img(inter, e, quien_imagen(set(ANIMALES)) if Image else None, "quien.png")


@quien.command(name="nuevo", description="Normal: 8 preguntas. Difícil: 5. Extremo: 3")
@app_commands.choices(dificultad=NIV)
async def quien_nuevo(inter: discord.Interaction, dificultad: Optional[app_commands.Choice[str]] = None):
    if await economia.canal_ok(inter, "juegos", "quien"):
        await quien_empezar(inter, nivel(dificultad))


@quien.command(name="preguntar", description="Haz una pregunta de sí o no")
@app_commands.choices(atributo=[app_commands.Choice(name=v, value=k) for k, v in ATRIBUTOS.items()])
async def quien_preguntar(inter: discord.Interaction, atributo: app_commands.Choice[str]):
    st = _quien.get(inter.user.id)
    if not st:
        return await inter.response.send_message("No tienes partida. Usa `/quien nuevo`.", ephemeral=True)
    if st["n"] <= 0:
        return await inter.response.send_message("Ya no te quedan preguntas: ¡adivina con `/quien adivinar`!", ephemeral=True)
    si = atributo.value in ANIMALES[st["a"]][1]
    st["q"].append((atributo.value, si))
    st["n"] -= 1
    pos = quien_posibles(st)
    e = emb(f"🕵️ Adivina quién · {NOMBRE_NIV[st['niv']]}", f"{ATRIBUTOS[atributo.value]} → **{'Sí' if si else 'No'}**\n"
            f"Quedan **{len(pos)}** posibles · Preguntas restantes: **{st['n']}**")
    await enviar_img(inter, e, quien_imagen(pos) if Image else None, "quien.png")


@quien.command(name="adivinar", description="Di qué animal es")
@app_commands.describe(animal="Nombre del animal")
async def quien_adivinar(inter: discord.Interaction, animal: str):
    st = _quien.get(inter.user.id)
    if not st:
        return await inter.response.send_message("No tienes partida. Usa `/quien nuevo`.", ephemeral=True)
    a = norm(animal)
    if a not in ANIMALES:
        return await inter.response.send_message("Ese animal no está en el tablero.", ephemeral=True)
    _quien.pop(inter.user.id)
    ok = a == st["a"]
    prem = economia.premio_txt(inter.guild_id, inter.user.id, "quien", st["niv"], 35 + st["n"] * 5) if ok else ""
    if not ok:
        economia.derrota(inter.guild_id, inter.user.id)
    e = emb("🎉 ¡Sí!" if ok else "❌ No era ese", f"Era {ANIMALES[st['a']][0]} **{st['a']}**.\n{prem}")
    await enviar_img(inter, e, quien_imagen({st["a"]}, st["a"]) if Image else None, "quien.png",
                     OtraVez([inter.user.id], lambda i, n=st["niv"]: quien_empezar(i, n)))


@quien_adivinar.autocomplete("animal")
async def quien_auto(inter: discord.Interaction, actual: str):
    return [app_commands.Choice(name=f"{e} {n}", value=n) for n, (e, _) in ANIMALES.items() if norm(actual) in n][:25]


# ================================================================ SOLITARIO
_sol = {}
solitario = app_commands.Group(name="solitario", description="Solitario Klondike")
ROJOS = (1, 2)
SOL_NIV = {"normal": (1, 99), "dificil": (3, 99), "extremo": (3, 1)}   # cartas por robo, pasadas al mazo


class Klondike:
    def __init__(self, niv="normal"):
        mazo = [(r, s) for r in range(1, 14) for s in range(4)]
        random.shuffle(mazo)
        self.col = [[[mazo.pop(), False] for _ in range(i + 1)] for i in range(7)]
        for c in self.col:
            c[-1][1] = True
        self.mazo, self.desc, self.fund, self.niv = mazo, [], [0] * 4, niv
        self.k, self.max_pasadas = SOL_NIV[niv]
        self.pasadas = 1

    def robar(self):
        if not self.mazo:
            if not self.desc:
                return "No quedan cartas."
            if self.pasadas >= self.max_pasadas:
                return "No quedan más pasadas por el mazo."
            self.mazo, self.desc = self.desc[::-1], []
            self.pasadas += 1
        for _ in range(min(self.k, len(self.mazo))):
            self.desc.append(self.mazo.pop())
        return None

    @staticmethod
    def cabe(carta, col):
        r, s = carta
        if not col:
            return r == 13
        (tr, ts), arriba = col[-1]
        return arriba and (ts in ROJOS) != (s in ROJOS) and tr == r + 1

    def mover(self, origen, destino, n=1):
        if origen == "w":
            if not self.desc:
                return "El descarte está vacío."
            pila, n = [self.desc[-1]], 1
        else:
            col = self.col[int(origen) - 1]
            if n < 1 or n > len(col) or not all(c[1] for c in col[-n:]):
                return "Esa cantidad de cartas no se puede mover."
            pila = [c[0] for c in col[-n:]]
        if destino == "f":
            if n != 1:
                return "A la fundación va una carta cada vez."
            r, s = pila[0]
            if self.fund[s] != r - 1:
                return "Esa carta no encaja en la fundación."
            self.fund[s] = r
        else:
            dest = self.col[int(destino) - 1]
            if origen == destino or not self.cabe(pila[0], dest):
                return "Esa jugada no es válida."
            dest.extend([c, True] for c in pila)
        if origen == "w":
            self.desc.pop()
        else:
            del self.col[int(origen) - 1][-n:]
            if self.col[int(origen) - 1]:
                self.col[int(origen) - 1][-1][1] = True
        return None

    def gano(self):
        return sum(self.fund) == 52


def palo(d, s, cx, cy, r, col):
    if s == 2:
        d.polygon([(cx, cy - r), (cx + r * .8, cy), (cx, cy + r), (cx - r * .8, cy)], fill=col)
    elif s == 1:
        d.ellipse([cx - r, cy - r * .9, cx, cy + r * .1], fill=col)
        d.ellipse([cx, cy - r * .9, cx + r, cy + r * .1], fill=col)
        d.polygon([(cx - r, cy - r * .2), (cx + r, cy - r * .2), (cx, cy + r)], fill=col)
    elif s == 0:
        d.polygon([(cx, cy - r), (cx + r, cy + r * .2), (cx - r, cy + r * .2)], fill=col)
        d.ellipse([cx - r, cy - r * .2, cx, cy + r * .6], fill=col)
        d.ellipse([cx, cy - r * .2, cx + r, cy + r * .6], fill=col)
        d.polygon([(cx, cy), (cx + r * .4, cy + r), (cx - r * .4, cy + r)], fill=col)
    else:
        for dx, dy in ((0, -.55), (-.55, .2), (.55, .2)):
            d.ellipse([cx + dx * r - r * .45, cy + dy * r - r * .45, cx + dx * r + r * .45, cy + dy * r + r * .45], fill=col)
        d.polygon([(cx, cy), (cx + r * .35, cy + r), (cx - r * .35, cy + r)], fill=col)


def carta_dibujo(d, x, y, carta, w=60, h=84, boca=True):
    if carta is None:
        d.rounded_rectangle([x, y, x + w, y + h], 6, outline="#556", width=2)
        return
    if not boca:
        d.rounded_rectangle([x, y, x + w, y + h], 6, fill="#1e3a8a", outline="#dbeafe", width=2)
        return
    r, s = carta
    col = "#c81e1e" if s in ROJOS else "#111111"
    d.rounded_rectangle([x, y, x + w, y + h], 6, fill="#fafafa", outline="#222", width=2)
    d.text((x + 5, y + 3), RANGOS[r - 1], fill=col, font=fuente(max(14, w // 3)))
    palo(d, s, x + w / 2, y + h * .62, w * .26, col)


def solitario_imagen(g):
    w, a = 7 * 66 + 12, 100
    mx = max([sum(14 if not c[1] else 26 for c in col[:-1]) + 84 for col in g.col if col] + [84])
    im = Image.new("RGB", (w, a + mx + 12), "#14532d")
    d = ImageDraw.Draw(im)
    carta_dibujo(d, 6, 8, (1, 0) if g.mazo else None, boca=False)
    centrar(d, 36, 52, str(len(g.mazo)), "#dbeafe", fuente(16))
    visibles = g.desc[-g.k:] if g.desc else []
    for i, c in enumerate(visibles):
        carta_dibujo(d, 72 + i * 14, 8, c)
    if not visibles:
        carta_dibujo(d, 72, 8, None)
    for s in range(4):
        x = 6 + (3 + s) * 66
        carta_dibujo(d, x, 8, (g.fund[s], s) if g.fund[s] else None)
        if not g.fund[s]:
            palo(d, s, x + 30, 50, 12, "#6b7280")
    for i, col in enumerate(g.col):
        x, y = 6 + i * 66, a
        centrar(d, x + 30, a - 6, str(i + 1), "#d1fae5", fuente(13))
        if not col:
            carta_dibujo(d, x, y, None)
        for (carta, arriba) in col:
            carta_dibujo(d, x, y, carta, boca=arriba)
            y += 26 if arriba else 14
    return im


def solitario_texto(g):
    fil = [f"Mazo {len(g.mazo)} · Descarte: " + (f"{RANGOS[g.desc[-1][0] - 1]}{PALOS[g.desc[-1][1]]}" if g.desc else "—")
           + " · Fund.: " + " ".join(f"{PALOS[s]}{RANGOS[g.fund[s] - 1] if g.fund[s] else '-'}" for s in range(4))]
    for i, col in enumerate(g.col):
        fil.append(f"{i + 1}: " + " ".join(f"{RANGOS[c[0] - 1]}{PALOS[c[1]]}" if up else "▒▒" for c, up in col))
    return "```\n" + "\n".join(fil) + "\n```"


async def solitario_mostrar(inter, g, extra=""):
    pas = f" · Pasada {g.pasadas}" + ("/1" if g.max_pasadas == 1 else "")
    vista = None
    if g.gano():
        extra = "🎉 ¡Completaste el solitario!\n" + economia.premio_txt(inter.guild_id, inter.user.id, "solitario", g.niv, 300)
        vista = OtraVez([inter.user.id], lambda i, n=g.niv: sol_empezar(i, n))
    e = emb(f"🂡 Solitario · {NOMBRE_NIV[g.niv]}", extra or f"Roba {g.k} carta(s) por vez{pas}.")
    if Image:
        await enviar_img(inter, e, solitario_imagen(g), "sol.png", vista)
    else:
        e.description += "\n" + solitario_texto(g)
        await responder(inter, vista, embed=e)


async def sol_empezar(inter, n):
    _sol[inter.user.id] = g = Klondike(n)
    await solitario_mostrar(inter, g)


@solitario.command(name="nuevo", description="Normal: robas 1. Difícil: robas 3. Extremo: robas 3 y una sola pasada")
@app_commands.choices(dificultad=NIV)
async def sol_nuevo(inter: discord.Interaction, dificultad: Optional[app_commands.Choice[str]] = None):
    if await economia.canal_ok(inter, "juegos", "solitario"):
        await sol_empezar(inter, nivel(dificultad))


@solitario.command(name="robar", description="Roba cartas del mazo al descarte")
async def sol_robar(inter: discord.Interaction):
    g = _sol.get(inter.user.id)
    if not g:
        return await inter.response.send_message("No tienes partida. Usa `/solitario nuevo`.", ephemeral=True)
    error = g.robar()
    if error:
        return await inter.response.send_message(f"⚠️ {error}", ephemeral=True)
    await solitario_mostrar(inter, g)


OPC_ORIGEN = [app_commands.Choice(name="Descarte", value="w")] + [app_commands.Choice(name=f"Columna {i}", value=str(i)) for i in range(1, 8)]
OPC_DESTINO = [app_commands.Choice(name="Fundación", value="f")] + [app_commands.Choice(name=f"Columna {i}", value=str(i)) for i in range(1, 8)]


@solitario.command(name="mover", description="Mueve una o varias cartas")
@app_commands.choices(desde=OPC_ORIGEN, hasta=OPC_DESTINO)
@app_commands.describe(cantidad="Cuántas cartas mover de una columna (por defecto 1)")
async def sol_mover(inter: discord.Interaction, desde: app_commands.Choice[str], hasta: app_commands.Choice[str], cantidad: Optional[int] = 1):
    g = _sol.get(inter.user.id)
    if not g:
        return await inter.response.send_message("No tienes partida. Usa `/solitario nuevo`.", ephemeral=True)
    error = g.mover(desde.value, hasta.value, cantidad or 1)
    if error:
        return await inter.response.send_message(f"⚠️ {error}", ephemeral=True)
    await solitario_mostrar(inter, g)


# ===================================================================== UNO
COL_UNO = {"R": "🟥", "Y": "🟨", "G": "🟩", "B": "🟦", "W": "⬛"}
HEX_UNO = {"R": "#dc2626", "Y": "#eab308", "G": "#16a34a", "B": "#2563eb", "W": "#1f2937"}
UNO_MANO = {"normal": 7, "dificil": 10, "extremo": 14}


class BotUno:
    """Jugador controlado por Foxy Bot."""

    def __init__(self, n):
        self.id = -n
        self.display_name = self.mention = f"🤖 Foxy {n}"
        self.bot = True


def uno_mazo():
    m = []
    for c in "RYGB":
        m.append((c, "0"))
        for v in list("123456789") + ["⊘", "⇄", "+2"]:
            m += [(c, v)] * 2
    m += [("W", "🌈")] * 4 + [("W", "+4")] * 4
    random.shuffle(m)
    return m


def uno_txt(c):
    return f"{COL_UNO[c[0]]} {c[1]}"


def uno_carta_dibujo(d, x, y, c, w=70, h=100):
    d.rounded_rectangle([x, y, x + w, y + h], 8, fill=HEX_UNO[c[0]], outline="#f9fafb", width=3)
    if c[0] == "W":
        for i, col in enumerate(("R", "Y", "G", "B")):
            d.pieslice([x + w * .15, y + h * .2, x + w * .85, y + h * .8], i * 90, i * 90 + 90, fill=HEX_UNO[col])
    else:
        d.ellipse([x + w * .15, y + h * .2, x + w * .85, y + h * .8], fill="#f9fafb")
    v, f = c[1], fuente(max(14, int(w * .36)))
    cx, cy, col = x + w / 2, y + h / 2, HEX_UNO[c[0]] if c[0] != "W" else "#111827"
    if v == "⊘":
        d.ellipse([cx - w * .22, cy - w * .22, cx + w * .22, cy + w * .22], outline=col, width=max(3, w // 14))
        d.line([cx - w * .16, cy + w * .16, cx + w * .16, cy - w * .16], fill=col, width=max(3, w // 14))
    elif v == "⇄":
        a = w * .2
        d.polygon([(cx - a, cy - a * .6), (cx + a * .3, cy - a * .6), (cx + a * .3, cy - a * 1.1), (cx + a * 1.1, cy - a * .25), (cx + a * .3, cy + a * .2), (cx + a * .3, cy - a * .2), (cx - a, cy - a * .2)], fill=col)
        d.polygon([(cx + a, cy + a * .6), (cx - a * .3, cy + a * .6), (cx - a * .3, cy + a * 1.1), (cx - a * 1.1, cy + a * .25), (cx - a * .3, cy - a * .2), (cx - a * .3, cy + a * .2), (cx + a, cy + a * .2)], fill=col)
    elif v != "🌈":
        centrar(d, cx, cy, v, col, f)
    if v.isdigit() or v.startswith("+"):
        d.text((x + 6, y + 4), v, fill="#f9fafb", font=fuente(max(12, w // 5)))


def uno_mesa_imagen(j):
    filas = (len(j.p) + 1) // 2
    im = Image.new("RGB", (520, 232 + filas * 38), "#0f172a")
    d = ImageDraw.Draw(im)
    d.rounded_rectangle([40, 28, 130, 178], 10, fill="#111827", outline="#f9fafb", width=3)
    centrar(d, 85, 103, "UNO", "#f97316", fuente(26))
    uno_carta_dibujo(d, 190, 18, j.desc[-1], 120, 172)
    d.rounded_rectangle([40, 190, 480, 206], 6, fill=HEX_UNO[j.color])
    flecha = "→ sentido horario" if j.dir == 1 else "← sentido antihorario"
    centrar(d, 260, 198, f"Color actual · mazo {len(j.mazo)} · {flecha}", "#f9fafb", fuente(12))
    if j.pend:
        d.rounded_rectangle([340, 40, 480, 90], 10, fill="#b91c1c")
        centrar(d, 410, 65, f"+{j.pend} pendiente", "white", fuente(20))
    for i, u in enumerate(j.p):
        x, y = 20 + (i % 2) * 250, 218 + (i // 2) * 38
        actual = u.id == j.actual().id and not j.ganador
        d.rounded_rectangle([x, y, x + 240, y + 32], 8, fill="#1e293b", outline="#f97316" if actual else "#334155", width=3 if actual else 1)
        d.text((x + 10, y + 7), u.display_name[:14], fill="#f9fafb", font=fuente(15))
        d.text((x + 150, y + 7), f"{len(j.mano[u.id])} cartas", fill="#fdba74", font=fuente(15))
        if j.uno_pend == u.id:
            d.text((x + 128, y + 6), "!", fill="#ef4444", font=fuente(18))
    return im


def uno_mano_imagen(cartas):
    por, w, h, paso = 8, 70, 100, 44
    filas = (len(cartas) + por - 1) // por
    im = Image.new("RGB", (por * paso + w - paso + 20, filas * (h + 14) + 10), "#0f172a")
    d = ImageDraw.Draw(im)
    for i, c in enumerate(cartas):
        uno_carta_dibujo(d, 10 + (i % por) * paso, 8 + (i // por) * (h + 14), c, w, h)
    return im


class UnoJuego:
    def __init__(self, jugadores, mano=7, niv="normal", gid=None, acumular=False):
        self.p, self.niv, self.gid, self.mano0, self.acumular = jugadores, niv, gid, mano, acumular
        self.mazo = uno_mazo() + (uno_mazo() if mano * len(jugadores) > 40 else [])
        random.shuffle(self.mazo)
        self.mano = {u.id: [self.sacar() for _ in range(mano)] for u in jugadores}
        c = self.sacar()
        while c[0] == "W" or not c[1].isdigit():
            self.mazo.insert(0, c)
            c = self.sacar()
        self.desc, self.color, self.t, self.dir, self.ganador, self.msg = [c], c[0], 0, 1, None, None
        self.premio, self.lock = "", asyncio.Lock()
        self.pend, self.pend_tipo = 0, None          # robo acumulado
        self.recien = None                           # índice de la carta recién robada (única jugable)
        self.uno_pend, self.uno_dicho = None, False  # quien se quedó con 1 carta
        self.aviso = ""

    def sacar(self):
        if not self.mazo:
            tope = self.desc.pop()
            self.mazo, self.desc = self.desc, [tope]
            random.shuffle(self.mazo)
            if not self.mazo:
                self.mazo = uno_mazo()
        return self.mazo.pop()

    def actual(self):
        return self.p[self.t]

    def avanzar(self, k=1):
        self.t = (self.t + self.dir * k) % len(self.p)

    def puede(self, c):
        if self.pend:
            return c[1] == self.pend_tipo
        return c[0] == "W" or c[0] == self.color or c[1] == self.desc[-1][1]

    def jugables(self, uid):
        mano = self.mano[uid]
        if self.recien is not None and self.recien < len(mano):
            return [self.recien] if self.puede(mano[self.recien]) else []
        return [i for i, c in enumerate(mano) if self.puede(c)]

    def _cierra_ventana(self, uid):
        if self.uno_pend and self.uno_pend != uid:
            self.uno_pend = None

    def terminar(self):
        self.ganador = self.actual()
        humanos = [u for u in self.p if not getattr(u, "bot", False)]
        for u in humanos:
            if u.id == self.ganador.id:
                self.premio = economia.premio_txt(self.gid, u.id, "uno", self.niv, 50 + 25 * (len(self.p) - 1))
            else:
                economia.derrota(self.gid, u.id)

    def jugar(self, uid, idx, color=None):
        mano = self.mano[uid]
        if uid != self.actual().id:
            return "No es tu turno."
        if idx not in self.jugables(uid):
            if self.pend:
                return f"Debes jugar un {self.pend_tipo} o robar {self.pend} cartas."
            return "Esa carta no se puede jugar." if self.recien is None else "Solo puedes jugar la carta que robaste (o pasar)."
        self._cierra_ventana(uid)
        c = mano.pop(idx)
        self.recien = None
        self.desc.append(c)
        self.color = color if c[0] == "W" else c[0]
        self.aviso = ""
        if not mano:
            self.terminar()
            return None
        if len(mano) == 1:
            self.uno_pend = uid
            bot = getattr(self.actual(), "bot", False)
            self.uno_dicho = bot and random.random() < {"normal": .6, "dificil": .9, "extremo": 1.0}[self.niv]
        if c[1] == "⊘":
            self.avanzar(2)
        elif c[1] == "⇄":
            self.dir *= -1
            self.avanzar(2 if len(self.p) == 2 else 1)
        elif c[1] in ("+2", "+4"):
            n = 2 if c[1] == "+2" else 4
            if self.acumular:
                self.pend, self.pend_tipo = self.pend + n, c[1]
                self.avanzar()
            else:
                victima = self.p[(self.t + self.dir) % len(self.p)]
                for _ in range(n):
                    self.mano[victima.id].append(self.sacar())
                self.avanzar(2)
        else:
            self.avanzar()
        return None

    def robar(self, uid):
        if uid != self.actual().id:
            return "No es tu turno."
        self._cierra_ventana(uid)
        mano = self.mano[uid]
        if self.pend:                                   # no pudo acumular: roba todo
            for _ in range(self.pend):
                mano.append(self.sacar())
            self.aviso = f"{self.actual().display_name} robó {self.pend} cartas"
            self.pend, self.pend_tipo, self.recien = 0, None, None
            self.avanzar()
        elif self.recien is not None:                   # ya había robado: pasa
            self.recien = None
            self.avanzar()
        else:
            mano.append(self.sacar())
            if self.puede(mano[-1]):
                self.recien = len(mano) - 1             # puede jugarla o pasar
            else:
                self.avanzar()
        return None

    def decir_uno(self, uid):
        if self.uno_pend == uid:
            self.uno_dicho = True
            return "🔔 ¡Dijiste UNO!"
        return "No tienes que decir UNO ahora."

    def atrapar(self, uid):
        if not self.uno_pend or self.uno_dicho or uid == self.uno_pend:
            return "Nadie está sin decir UNO ahora mismo."
        victima = next(u for u in self.p if u.id == self.uno_pend)
        for _ in range(2):
            self.mano[victima.id].append(self.sacar())
        self.aviso = f"🚨 ¡{victima.display_name} no dijo UNO y roba 2 cartas!"
        self.uno_pend = None
        return None

    # ---------------------------------------------------------- inteligencia de los bots
    def elegir_bot(self, uid):
        mano = self.mano[uid]
        ops = self.jugables(uid)
        if not ops:
            return None, None
        sig = self.p[(self.t + self.dir) % len(self.p)]
        ataque = len(self.mano[sig.id]) <= 2

        def valor(i):
            c = mano[i]
            v = random.random()
            if self.niv == "normal":
                return v
            if c[1] in ("+2", "+4", "⊘", "⇄"):
                v += 3 + (6 if ataque else 0)
            if c[0] != "W":
                v += 0.5 * sum(1 for x in mano if x[0] == c[0]) + (1 if c[1].isdigit() and int(c[1]) > 5 else 0)
            elif self.niv == "extremo" and len(ops) > 1:
                v -= 6
            return v

        i = max(ops, key=valor)
        color = None
        if mano[i][0] == "W":
            cuenta = Counter(x[0] for x in mano if x[0] != "W")
            color = cuenta.most_common(1)[0][0] if cuenta else random.choice("RYGB")
        return i, color

    async def correr_bots(self):
        async with self.lock:
            while not self.ganador and getattr(self.actual(), "bot", False):
                previo = next((u for u in self.p if u.id == self.uno_pend), None)
                await asyncio.sleep(4 if previo and not getattr(previo, "bot", False) and not self.uno_dicho else 1.6)
                u = self.actual()
                i, color = self.elegir_bot(u.id)
                if i is None:
                    self.robar(u.id)
                else:
                    self.jugar(u.id, i, color)
                if self.msg:
                    try:
                        await self.msg.edit(**uno_kw(self, fin=bool(self.ganador)))
                    except Exception:
                        pass

    def paquete(self):
        if self.ganador:
            e = emb(f"🃏 UNO · {NOMBRE_NIV[self.niv]}", f"🏆 ¡Ganó **{self.ganador.display_name}**!\n{self.premio}")
        else:
            extra = f"\n⚠️ **Robo acumulado: {self.pend}** (juega un {self.pend_tipo} o roba)" if self.pend else ""
            if self.recien is not None:
                extra += "\n🃏 Robaste una carta jugable: juégala o pulsa **Pasar**."
            if self.uno_pend and not self.uno_dicho:
                quien = next(u for u in self.p if u.id == self.uno_pend)
                extra += f"\n🔔 **{quien.display_name}** tiene 1 carta: ¡debe decir UNO!"
            if self.aviso:
                extra += f"\n{self.aviso}"
            e = emb(f"🃏 UNO · {NOMBRE_NIV[self.niv]}", f"Turno de {self.actual().mention}{extra}")
        if Image:
            e.set_image(url="attachment://uno.png")
            return e, archivo(uno_mesa_imagen(self), "uno.png")
        filas = "\n".join(f"{'👉 ' if u.id == self.actual().id else '▫️ '}{u.display_name}: {len(self.mano[u.id])}" for u in self.p)
        e.description += f"\nCarta en mesa: **{uno_txt(self.desc[-1])}** · Color: {COL_UNO[self.color]}\n{filas}"
        return e, None


def uno_kw(juego, fin=False):
    e, f = juego.paquete()
    kw = {"embed": e, "view": RevanchaUno(juego) if fin else VistaUno(juego)}
    if f:
        kw["attachments"] = [f]
    return kw


def tarea(coro):
    t = asyncio.ensure_future(coro)
    t.add_done_callback(lambda x: x.exception() if not x.cancelled() else None)
    return t


class SelectUno(discord.ui.Select):
    def __init__(self, juego, uid):
        self.juego, self.uid = juego, uid
        ops = [discord.SelectOption(label=uno_txt(juego.mano[uid][i]), value=str(i)) for i in juego.jugables(uid)][:25]
        super().__init__(placeholder="Elige una carta para jugar", options=ops)

    async def callback(self, inter):
        idx = int(self.values[0])
        if self.juego.mano[self.uid][idx][0] == "W":
            return await inter.response.edit_message(content="¿Qué color eliges?", view=ColorUno(self.juego, self.uid, idx))
        await terminar_jugada(inter, self.juego, self.uid, idx, None)


class ColorUno(discord.ui.View):
    def __init__(self, juego, uid, idx):
        super().__init__(timeout=120)
        self.juego, self.uid, self.idx = juego, uid, idx
        for c in "RYGB":
            b = discord.ui.Button(label=COL_UNO[c], style=discord.ButtonStyle.secondary)
            b.callback = self.hacer(c)
            self.add_item(b)

    def hacer(self, c):
        async def cb(inter):
            await terminar_jugada(inter, self.juego, self.uid, self.idx, c)
        return cb


async def terminar_jugada(inter, juego, uid, idx, color):
    error = juego.jugar(uid, idx, color)
    if error:
        return await inter.response.edit_message(content=f"⚠️ {error}", view=None, attachments=[])
    await inter.response.edit_message(content="✅ Jugada hecha", view=None, attachments=[])
    if juego.msg:
        try:
            await juego.msg.edit(**uno_kw(juego, fin=bool(juego.ganador)))
        except Exception:
            pass
    tarea(juego.correr_bots())


class VistaUno(discord.ui.View):
    def __init__(self, juego):
        super().__init__(timeout=3600)
        self.juego = juego
        self.children[1].label = (f"➕ Robar {juego.pend}" if juego.pend else "⏭️ Pasar" if juego.recien is not None else "➕ Robar")

    @discord.ui.button(label="🃏 Mi mano", style=discord.ButtonStyle.primary)
    async def mano(self, inter, button):
        j = self.juego
        if inter.user.id not in j.mano:
            return await inter.response.send_message("No estás en esta partida.", ephemeral=True)
        cartas = j.mano[inter.user.id]
        v = discord.ui.View(timeout=120)
        if inter.user.id == j.actual().id and j.jugables(inter.user.id):
            v.add_item(SelectUno(j, inter.user.id))
        kw = {"content": f"**Tu mano** ({len(cartas)}) · Mesa: **{uno_txt(j.desc[-1])}** · Color {COL_UNO[j.color]}", "view": v, "ephemeral": True}
        if Image:
            kw["file"] = archivo(uno_mano_imagen(cartas), "mano.png")
        else:
            kw["content"] += "\n" + "  ".join(uno_txt(c) for c in cartas)
        await inter.response.send_message(**kw)

    @discord.ui.button(label="➕ Robar", style=discord.ButtonStyle.secondary)
    async def robar(self, inter, button):
        error = self.juego.robar(inter.user.id) if inter.user.id in self.juego.mano else "No estás en esta partida."
        if error:
            return await inter.response.send_message(error, ephemeral=True)
        await inter.response.edit_message(**uno_kw(self.juego))
        tarea(self.juego.correr_bots())

    @discord.ui.button(label="🔔 ¡UNO!", style=discord.ButtonStyle.success)
    async def uno_(self, inter, button):
        if inter.user.id not in self.juego.mano:
            return await inter.response.send_message("No estás en esta partida.", ephemeral=True)
        msg = self.juego.decir_uno(inter.user.id)
        await inter.response.edit_message(**uno_kw(self.juego))
        await inter.followup.send(msg, ephemeral=True) if hasattr(inter, "followup") else None

    @discord.ui.button(label="🚨 Atrapar", style=discord.ButtonStyle.danger)
    async def atrapar(self, inter, button):
        if inter.user.id not in self.juego.mano:
            return await inter.response.send_message("No estás en esta partida.", ephemeral=True)
        error = self.juego.atrapar(inter.user.id)
        if error:
            return await inter.response.send_message(error, ephemeral=True)
        await inter.response.edit_message(**uno_kw(self.juego))


class RevanchaUno(discord.ui.View):
    def __init__(self, juego):
        super().__init__(timeout=600)
        self.juego = juego

    @discord.ui.button(label="🔁 Revancha", style=discord.ButtonStyle.success)
    async def revancha(self, inter, button):
        j = self.juego
        if inter.user.id not in j.mano:
            return await inter.response.send_message("Solo quienes jugaron pueden pedir revancha.", ephemeral=True)
        nuevo = UnoJuego(j.p, j.mano0, j.niv, j.gid, j.acumular)
        await inter.response.edit_message(**uno_kw(nuevo))
        nuevo.msg = inter.message
        tarea(nuevo.correr_bots())


class LobbyUno(Vista):
    def __init__(self, host, niv="normal", bots=0, gid=None, acumular=False):
        super().__init__(timeout=600)
        self.host, self.niv, self.gid, self.acumular = host, niv, gid, acumular
        self.jugadores_ = [host] + [BotUno(i + 1) for i in range(min(bots, 5))]

    def e(self):
        return emb(f"🃏 UNO · {NOMBRE_NIV[self.niv]}", f"Cada jugador empieza con **{UNO_MANO[self.niv]}** cartas. Los bots juegan según la dificultad.\nAcumular +2/+4: **{'sí' if self.acumular else 'no'}**\n\nJugadores:\n"
                   + "\n".join(f"• {u.display_name}" for u in self.jugadores_) + "\n\n**Unirme** (personas) · **🤖 Añadir bot** (anfitrión) · 2 a 6 jugadores.")

    @discord.ui.button(label="Unirme", style=discord.ButtonStyle.success)
    async def unirse(self, inter, button):
        if inter.user.id in [u.id for u in self.jugadores_] or len(self.jugadores_) >= 6:
            return await inter.response.send_message("Ya estás dentro o la mesa está llena.", ephemeral=True)
        self.jugadores_.append(inter.user)
        await inter.response.edit_message(embed=self.e(), view=self)

    @discord.ui.button(label="🤖 Añadir bot", style=discord.ButtonStyle.secondary)
    async def anadir_bot(self, inter, button):
        if inter.user.id != self.host.id:
            return await inter.response.send_message("Solo el anfitrión añade bots.", ephemeral=True)
        if len(self.jugadores_) >= 6:
            return await inter.response.send_message("La mesa está llena.", ephemeral=True)
        self.jugadores_.append(BotUno(sum(1 for u in self.jugadores_ if getattr(u, "bot", False)) + 1))
        await inter.response.edit_message(embed=self.e(), view=self)

    @discord.ui.button(label="Empezar", style=discord.ButtonStyle.primary)
    async def empezar(self, inter, button):
        if inter.user.id != self.host.id:
            return await inter.response.send_message("Solo quien creó la mesa puede empezar.", ephemeral=True)
        if len(self.jugadores_) < 2:
            return await inter.response.send_message("Faltan jugadores: añade un 🤖 bot o espera a alguien.", ephemeral=True)
        juego = UnoJuego(self.jugadores_, UNO_MANO[self.niv], self.niv, self.gid, self.acumular)
        await inter.response.edit_message(**uno_kw(juego))
        juego.msg = inter.message
        self.stop()
        tarea(juego.correr_bots())


uno = app_commands.Group(name="uno", description="UNO para 2 a 6 jugadores, con bots opcionales")


@uno.command(name="crear", description="Abre una mesa de UNO (Normal 7 cartas, Difícil 10, Extremo 14)")
@app_commands.choices(dificultad=NIV)
@app_commands.describe(bots="Bots que se sientan ya en la mesa (0 a 5)", acumular="Permitir acumular +2 sobre +2 y +4 sobre +4")
async def uno_crear(inter: discord.Interaction, dificultad: Optional[app_commands.Choice[str]] = None,
                    bots: Optional[app_commands.Range[int, 0, 5]] = 0, acumular: Optional[bool] = False):
    if not await economia.canal_ok(inter, "juegos", "uno"):
        return
    v = LobbyUno(inter.user, nivel(dificultad), bots or 0, inter.guild_id, bool(acumular))
    await responder(inter, v, embed=v.e())


# ============================================================== LISTA / REGISTRO
juegos_grupo = app_commands.Group(name="juegos", description="Lista de todos los juegos de Foxy Bot")


@juegos_grupo.command(name="lista", description="Muestra todos los juegos disponibles")
async def juegos_lista(inter: discord.Interaction):
    await inter.response.send_message(embed=emb("🎮 Juegos de Foxy Bot", (
        "Los juegos nuevos tienen dificultad **Normal**, **Difícil** y **Extremo**.\n\n"
        "♟️ `/ajedrez` · 🎲 `/domino` · 🔤 `/ahorcado`\n"
        "🟩 `/wordle` · 🃏 `/uno` · 🕵️ `/quien` · 🂡 `/solitario`\n"
        "⭕ `/tresenraya` · 🔴 `/conecta4` · 🧠 `/memoria` · ❓ `/trivia`\n"
        "🂠 `/blackjack` · 🔐 `/mastermind` · 🎴 `/mayormenor` · 💣 `/buscaminas`\n\n"
        "💰 **Ganas Foxcoins** en cada victoria (más con dificultad alta). Gástalas en `/tienda` o apuéstalas en `/casino`.\n"
        "`/diario` · `/balance` · `/perfil` · `/ranking` · `/inventario`")), ephemeral=True)


def grupos():
    return [juegos_grupo, wordle, tresenraya, conecta4, memoria, trivia, blackjack, mastermind,
            mayormenor, buscaminas, quien, solitario, uno]


def iniciar(cliente):
    return None
''',
}
for _n, _src in _MODULOS.items():
    _m = _types.ModuleType(_n)
    _m.__file__ = __file__
    _sys.modules[_n] = _m
    exec(compile(_src, f"<{_n}>", "exec"), _m.__dict__)
# ═══ Fin de los módulos incluidos ═══

import asyncio
import io
import json
import math
import os
import random
import sys
import time
import traceback
from typing import Optional

import chess
import discord
from aiohttp import web
from discord import app_commands
from discord.ext import tasks

import motor
import ahorcado
import admin
import retos
import economia
import juegos
import info as foxy_info
import domino
from motor import ELOS, MODOS, NOMBRES, LECCIONES, describir_jugada, interpretar

# ----------------------------------------------------------------------------
# CONFIGURACIÓN Y DATOS GUARDADOS
# ----------------------------------------------------------------------------
DATA_DIR = os.environ.get("DATA_DIR", os.path.dirname(os.path.abspath(__file__)))
RUTA_CONFIG = os.path.join(DATA_DIR, "foxy_config.json")
RUTA_STATS = os.path.join(DATA_DIR, "foxy_stats.json")
RUTA_PARTIDAS = os.path.join(DATA_DIR, "foxy_partidas.json")

CONFIG_DEFECTO = {
    "canal_id": None,                 # canal donde se juega (None = cualquiera)
    "canal_resultados": None,         # canal donde se publican las partidas terminadas
    "elos_permitidos": ELOS[:],
    "modos_permitidos": list(MODOS),
    "pvp": True,                      # partidas entre jugadores
    "vs_bot": True,                   # partidas contra el bot
    "permitir_deshacer": True,
    "permitir_tablas": True,
    "entrenador": True,               # consejos, lecciones, puzzles y minijuegos
    "ping_pvp": True,                 # mencionar al rival cuando le toca
    "ping_vs_bot": False,             # mencionarte cuando el bot ya jugó
    "mover_por_mensaje": True,
    "borrar_mensajes": False,         # borrar el mensaje con la jugada
    "borrar_tablero_anterior": True,  # deja solo el tablero más reciente
    "autocompletar": False,
    "estadisticas": True,
    "tema": "verde", "tamano": 480, "coordenadas": True,
    "resaltar_ultima": True, "voltear": True,
    "timeout_min": 30, "rol_id": None, "max_partidas": 5,
}

OPCIONES_BOOL = {
    "pvp": "Partidas entre jugadores (PvP)",
    "vs_bot": "Partidas contra el bot",
    "permitir_deshacer": "Permitir deshacer jugadas",
    "permitir_tablas": "Permitir ofrecer tablas",
    "entrenador": "Entrenador y minijuegos",
    "ping_pvp": "Mencionar al rival en cada jugada (PvP)",
    "ping_vs_bot": "Mencionar al jugador tras la jugada del bot",
    "mover_por_mensaje": "Mover escribiendo en el chat",
    "borrar_mensajes": "Borrar mensajes con jugadas",
    "borrar_tablero_anterior": "Borrar el tablero anterior",
    "autocompletar": "Sugerir jugadas legales al escribir",
    "estadisticas": "Guardar estadísticas y ranking",
    "coordenadas": "Coordenadas en el tablero",
    "resaltar_ultima": "Resaltar última jugada y jaque",
    "voltear": "Girar el tablero según tu color",
}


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
        print("No se pudo guardar", ruta, e)


CONFIGS: dict = _cargar(RUTA_CONFIG)
STATS: dict = _cargar(RUTA_STATS)


def get_cfg(guild_id) -> dict:
    return {**CONFIG_DEFECTO, **CONFIGS.get(str(guild_id), {})}


def set_cfg(guild_id, **cambios):
    cfg = get_cfg(guild_id)
    cfg.update(cambios)
    CONFIGS[str(guild_id)] = cfg
    _guardar(RUTA_CONFIG, CONFIGS)


# ----------------------------------------------------------------------------
# PARTIDAS
# ----------------------------------------------------------------------------
class Partida:
    def __init__(self, guild_id, canal_id, board, modo, blanco_id, negro_id, elo=None, entrenador=False):
        self.guild_id, self.canal_id, self.board, self.modo = guild_id, canal_id, board, modo
        self.blanco_id, self.negro_id = blanco_id, negro_id  # None = el bot
        self.elo = elo                                       # solo si juega el bot
        self.entrenador = entrenador
        self.nombres = {chess.WHITE: "Blancas", chess.BLACK: "Negras"}
        self.san: list = []
        self.desc: list = []
        self.ultimo = time.time()
        self.lock = asyncio.Lock()
        self.msg_id = None

    @property
    def vs_bot(self):
        return self.elo is not None

    def id_de(self, color):
        return self.blanco_id if color == chess.WHITE else self.negro_id

    def color_de(self, uid):
        if uid == self.blanco_id:
            return chess.WHITE
        if uid == self.negro_id:
            return chess.BLACK
        return None

    @property
    def humanos(self):
        return [x for x in (self.blanco_id, self.negro_id) if x is not None]

    @property
    def color_humano(self):
        return chess.WHITE if self.blanco_id is not None else chess.BLACK

    def mover(self, m: chess.Move):
        texto = describir_jugada(self.board, m)
        self.san.append(self.board.san(m))
        self.board.push(m)
        if self.board.is_checkmate():
            texto += " — **¡jaque mate!**"
        elif self.board.is_check():
            texto += " — ¡jaque!"
        self.desc.append(texto)


partidas: dict = {}  # (guild_id, user_id) -> Partida  (en PvP el mismo objeto va en las dos claves)

MOTIVOS = {
    chess.Termination.STALEMATE: "rey ahogado",
    chess.Termination.INSUFFICIENT_MATERIAL: "material insuficiente",
    chess.Termination.SEVENTYFIVE_MOVES: "la regla de 75 jugadas",
    chess.Termination.FIFTY_MOVES: "la regla de 50 jugadas",
    chess.Termination.FIVEFOLD_REPETITION: "repetición de posición",
    chess.Termination.THREEFOLD_REPETITION: "triple repetición",
}


def total_partidas(gid) -> int:
    return len({id(p) for (g, _), p in partidas.items() if g == gid})


def guardar_partidas():
    """Guarda las partidas en curso para que un reinicio no las pierda."""
    vistos, datos = set(), []
    for p in partidas.values():
        if id(p) in vistos:
            continue
        vistos.add(id(p))
        datos.append({
            "guild_id": p.guild_id, "canal_id": p.canal_id, "modo": p.modo,
            "blanco_id": p.blanco_id, "negro_id": p.negro_id, "elo": p.elo, "entrenador": p.entrenador,
            "nombres": {"w": p.nombres[chess.WHITE], "b": p.nombres[chess.BLACK]}, "msg_id": p.msg_id,
            "fen": p.board.root().fen(), "chess960": p.board.chess960,
            "jugadas": [m.uci() for m in p.board.move_stack],
        })
    _guardar(RUTA_PARTIDAS, datos)


def cargar_partidas():
    datos = _cargar(RUTA_PARTIDAS)
    if not isinstance(datos, list):
        return
    cargadas = 0
    for d in datos:
        try:
            cls = type(motor.crear_tablero(d["modo"]))
            p = Partida(d["guild_id"], d["canal_id"], cls(d["fen"], chess960=d["chess960"]), d["modo"],
                        d["blanco_id"], d["negro_id"], elo=d["elo"], entrenador=d["entrenador"])
            p.nombres = {chess.WHITE: d["nombres"]["w"], chess.BLACK: d["nombres"]["b"]}
            p.msg_id = d.get("msg_id")
            for u in d["jugadas"]:
                p.mover(chess.Move.from_uci(u))
            if p.vs_bot and p.board.turn != p.color_humano and not p.board.is_game_over():
                p.mover(motor.elegir_jugada(p.board.copy(), p.elo))
            for u in p.humanos:
                partidas[(p.guild_id, u)] = p
            cargadas += 1
        except Exception:
            traceback.print_exc()
    print(f"♻️ Partidas recuperadas: {cargadas}", flush=True)


def quien(p: Partida, color) -> str:
    uid = p.id_de(color)
    return f"<@{uid}>" if uid else f"🤖 Bot (ELO {p.elo})"


def evaluar_fin(p: Partida):
    o = p.board.outcome(claim_draw=True)
    if o is None:
        return None
    if o.winner is None:
        return f"🤝 Tablas por {MOTIVOS.get(o.termination, 'la regla del modo')}.", None
    como = "por jaque mate" if o.termination == chess.Termination.CHECKMATE else "por la regla del modo"
    if p.vs_bot:
        texto = f"🏆 ¡Ganaste {como}!" if o.winner == p.color_humano else f"💀 El bot gana {como}."
    else:
        texto = f"🏆 ¡{quien(p, o.winner)} gana {como}!"
    return texto, o.winner


def registrar(p: Partida, ganador):
    g = STATS.setdefault(str(p.guild_id), {})
    pref = "" if p.vs_bot else "pvp_"
    for color in (chess.WHITE, chess.BLACK):
        uid = p.id_de(color)
        if uid is None:
            continue
        s = g.setdefault(str(uid), {})
        for k in ("g", "p", "t", "pvp_g", "pvp_p", "pvp_t", "elo_max"):
            s.setdefault(k, 0)
        if ganador is None:
            s[pref + "t"] += 1
        elif ganador == color:
            s[pref + "g"] += 1
            if p.vs_bot:
                s["elo_max"] = max(s["elo_max"], p.elo)
        else:
            s[pref + "p"] += 1
    _guardar(RUTA_STATS, STATS)


async def premiar_ajedrez(p: Partida, ganador):
    """Monedas por ganar (según el ELO del bot) y mensaje en el canal de la partida."""
    lineas = []
    for color in (chess.WHITE, chess.BLACK):
        uid = p.id_de(color)
        if uid is None:
            continue
        if ganador is not None and ganador == color:
            nivel = "normal" if not p.vs_bot or p.elo <= 600 else ("dificil" if p.elo <= 800 else "extremo")
            t = economia.premio_txt(p.guild_id, uid, "ajedrez", nivel, 60 if p.vs_bot else 40)
            if t:
                lineas.append(f"<@{uid}> {t}")
        elif ganador is not None:
            economia.derrota(p.guild_id, uid)
    if lineas:
        try:
            ch = bot.get_channel(p.canal_id) or await bot.fetch_channel(p.canal_id)
            await ch.send("\n".join(lineas), allowed_mentions=discord.AllowedMentions.none())
        except Exception:
            pass


async def cerrar_partida(p: Partida, ganador, texto=""):
    for u in p.humanos:
        partidas.pop((p.guild_id, u), None)
    guardar_partidas()
    await premiar_ajedrez(p, ganador)
    cfg = get_cfg(p.guild_id)
    if cfg["estadisticas"]:
        registrar(p, ganador)
    if cfg["canal_resultados"]:
        try:
            ch = bot.get_channel(cfg["canal_resultados"]) or await bot.fetch_channel(cfg["canal_resultados"])
            jug = " ".join(f"{'⚪' if i == 0 else '⚫'} {quien(p, c)}" for i, c in enumerate((chess.WHITE, chess.BLACK)))
            movs = " ".join(f"{i // 2 + 1}.{s}" if i % 2 == 0 else s for i, s in enumerate(p.san))
            await ch.send(f"♟️ **Partida terminada** · {MODOS[p.modo][0]}\n{jug}\n{texto}\n"
                          f"```{movs[:1500]}```", allowed_mentions=discord.AllowedMentions.none())
        except Exception:
            pass


async def intentar_jugada(gid, uid, texto):
    """Hace la jugada (y la respuesta del bot). Devuelve (estado, partida, texto_final)."""
    p = partidas.get((gid, uid))
    if p is None:
        return "nopartida", None, None
    async with p.lock:
        if p.board.turn != p.color_de(uid):
            return "noturno", p, None
        m = motor.parsear(p.board, texto)
        if m is None:
            return "ilegal", p, None
        p.mover(m)
        fin = evaluar_fin(p)
        if not fin and p.vs_bot:
            bm = await asyncio.to_thread(motor.elegir_jugada, p.board.copy(), p.elo)
            p.mover(bm)
            fin = evaluar_fin(p)
        p.ultimo = time.time()
        if fin:
            await cerrar_partida(p, fin[1], fin[0])
        return ("fin" if fin else "sigue"), p, (fin[0] if fin else None)


# ----------------------------------------------------------------------------
# TABLERO EN PANTALLA
# ----------------------------------------------------------------------------
def archivo(png: bytes, nombre: str) -> discord.File:
    return discord.File(io.BytesIO(png), filename=nombre)


def describir_ultimas(p: Partida, n: int = 2) -> str:
    lineas = []
    for i in range(max(0, len(p.desc) - n), len(p.desc)):
        color = chess.WHITE if i % 2 == 0 else chess.BLACK
        if p.vs_bot:
            q = "Tú" if color == p.color_humano else "🤖 Bot"
        else:
            q = f"{'⚪' if color == chess.WHITE else '⚫'} {p.nombres[color]}"
        lineas.append(f"{q}: {p.desc[i]}")
    return "\n".join(lineas)


async def construir(p: Partida, cfg: dict, fin: Optional[str] = None) -> dict:
    if fin:
        titulo, desc, color = "🏁 Partida terminada", fin, discord.Color.gold()
    elif p.vs_bot:
        titulo, desc, color = f"♟️ Tu turno · Bot ELO {p.elo}", "", discord.Color.green()
    else:
        titulo, desc, color = f"♟️ Turno de {p.nombres[p.board.turn]}", "", discord.Color.green()
    if p.modo != "normal":
        desc += f"\n🎮 Modo: **{MODOS[p.modo][0]}**"
    ult = describir_ultimas(p)
    desc += ("\n" + ult) if ult else "\nEmpieza la partida."

    orient = p.color_humano if (p.vs_bot and cfg["voltear"]) else chess.WHITE
    ultima = p.board.move_stack[-1] if p.board.move_stack else None
    png = await asyncio.to_thread(motor.render_png, p.board, orient, ultima, cfg)
    if png is None:
        desc += "\n```\n" + p.board.unicode(borders=False, empty_square="·") + "\n```"

    emb = discord.Embed(title=titulo, description=desc, color=color)
    if p.vs_bot:
        lado = "blancas" if p.color_humano == chess.WHITE else "negras"
        pie = f"{p.nombres[p.color_humano]} juega con {lado}"
    else:
        pie = f"⚪ {p.nombres[chess.WHITE]}  vs  ⚫ {p.nombres[chess.BLACK]}"
    if not fin:
        pie += " · Botón «Mover una pieza» o escribe: e2 e4 / caballo f3"
    emb.set_footer(text=pie)
    if p.entrenador and p.vs_bot and not fin:
        emb.add_field(name="🎓 Entrenador", value="\n".join(motor.consejos(p.board, p.color_humano))[:1000], inline=False)

    kw = {"embed": emb, "allowed_mentions": discord.AllowedMentions(users=True)}
    if png:
        emb.set_image(url="attachment://tablero.png")
        kw["file"] = archivo(png, "tablero.png")
    if not fin:
        kw["view"] = BotonMover(p)
        uid = p.id_de(p.board.turn)
        if uid is not None and ((not p.vs_bot and cfg["ping_pvp"]) or (p.vs_bot and cfg["ping_vs_bot"])):
            kw["content"] = f"<@{uid}> ¡te toca mover!"
    elif not p.vs_bot and cfg["ping_pvp"]:
        kw["content"] = " ".join(f"<@{u}>" for u in p.humanos)
    return kw


async def borrar_msg(canal_id, msg_id):
    try:
        ch = bot.get_channel(canal_id) or await bot.fetch_channel(canal_id)
        await ch.get_partial_message(msg_id).delete()
    except Exception:
        pass


async def enviar_tablero(destino, p: Partida, cfg: dict, fin=None, extra=None):
    kw = await construir(p, cfg, fin)
    if extra:
        kw["content"] = (extra + "\n" + kw.get("content", "")).strip()
    msg = await destino.send(**kw)
    if cfg["borrar_tablero_anterior"] and p.msg_id:
        await borrar_msg(p.canal_id, p.msg_id)
    p.msg_id = msg.id
    guardar_partidas()
    return msg


# ----------------------------------------------------------------------------
# SELECTORES DE JUGADA CON MENÚS (sirven para partidas, puzzles y minijuegos)
# ----------------------------------------------------------------------------
def _trozos(lista, n=25):
    return [lista[i:i + n] for i in range(0, len(lista), n)]


class SelectPieza(discord.ui.Select):
    def __init__(self, jugadas, board, callback, simple, opciones, n, total):
        super().__init__(placeholder="Elige la pieza" + (f" ({n}/{total})" if total > 1 else ""), options=opciones)
        self.jugadas, self.board, self.cb, self.simple = jugadas, board, callback, simple

    async def callback(self, inter: discord.Interaction):
        origen = chess.parse_square(self.values[0])
        sub = [m for m in self.jugadas if m.from_square == origen]
        if not sub:
            return await inter.response.edit_message(content="Esa pieza ya no puede moverse.", view=None)
        nombre = NOMBRES[self.board.piece_at(origen).piece_type]
        await inter.response.edit_message(
            content=f"**Paso 2:** ¿A dónde va tu {nombre} de **{self.values[0]}**?",
            view=DestinoView(sub, self.board, self.cb, self.simple, volver=self.jugadas))


class PiezaView(discord.ui.View):
    def __init__(self, jugadas, board, callback, simple=False):
        super().__init__(timeout=300)
        conteo: dict = {}
        for m in jugadas:
            conteo[m.from_square] = conteo.get(m.from_square, 0) + 1
        ops = []
        for sq in sorted(conteo, key=lambda x: (board.piece_at(x).piece_type, x)):
            pz = board.piece_at(sq)
            ops.append(discord.SelectOption(
                label=f"{pz.unicode_symbol()} {NOMBRES[pz.piece_type].capitalize()} en {chess.square_name(sq)}",
                description=f"{conteo[sq]} movimiento(s)", value=chess.square_name(sq)))
        trozos = _trozos(ops)
        for i, t in enumerate(trozos, 1):
            self.add_item(SelectPieza(jugadas, board, callback, simple, t, i, len(trozos)))


class SelectDestino(discord.ui.Select):
    def __init__(self, jugadas, callback, opciones, n, total):
        super().__init__(placeholder="Elige la casilla" + (f" ({n}/{total})" if total > 1 else ""), options=opciones)
        self.jugadas, self.cb = jugadas, callback

    async def callback(self, inter: discord.Interaction):
        m = next((x for x in self.jugadas if x.uci() == self.values[0]), None)
        if m is None:
            return await inter.response.edit_message(content="Jugada no disponible.", view=None)
        await self.cb(inter, m)


class DestinoView(discord.ui.View):
    def __init__(self, jugadas, board, callback, simple=False, volver=None):
        super().__init__(timeout=300)
        self.board, self.cb, self.simple, self.jug_volver = board, callback, simple, volver
        ops = []
        for m in sorted(jugadas, key=lambda m: (m.to_square, m.promotion or 0)):
            label = chess.square_name(m.to_square)
            if m.promotion:
                label += f" → corona a {NOMBRES[m.promotion]}"
            desc = None
            victima = board.piece_at(m.to_square)
            if not simple and board.is_castling(m):
                desc = "Enroque"
            elif not simple and board.is_en_passant(m):
                desc = "Captura al paso"
            elif victima is not None:
                desc = f"Captura {NOMBRES[victima.piece_type]}"
            ops.append(discord.SelectOption(label=label, description=desc, value=m.uci()))
        trozos = _trozos(ops)
        for i, t in enumerate(trozos, 1):
            self.add_item(SelectDestino(jugadas, callback, t, i, len(trozos)))
        if volver is not None:
            b = discord.ui.Button(label="Elegir otra pieza", emoji="↩️", style=discord.ButtonStyle.secondary)
            b.callback = self._volver
            self.add_item(b)

    async def _volver(self, inter: discord.Interaction):
        await inter.response.edit_message(content="**Paso 1:** ¿Qué pieza quieres mover?",
                                          view=PiezaView(self.jug_volver, self.board, self.cb, self.simple))


# ----------------------------------------------------------------------------
# BOTONES DE LAS PARTIDAS
# ----------------------------------------------------------------------------
async def mover_desde_panel(inter: discord.Interaction, move: chess.Move):
    await inter.response.defer()
    estado, p, fin = await intentar_jugada(inter.guild_id, inter.user.id, move.uci())
    if estado not in ("sigue", "fin"):
        return await inter.edit_original_response(content="❌ No se pudo hacer esa jugada.", view=None)
    await inter.edit_original_response(content="✅ Jugada hecha.", view=None)
    await enviar_tablero(inter.channel, p, get_cfg(inter.guild_id), fin)


async def abrir_panel(inter: discord.Interaction, p: Partida):
    if partidas.get((p.guild_id, inter.user.id)) is not p:
        return await inter.response.send_message("Esta partida no es tuya o ya terminó.", ephemeral=True)
    if p.board.turn != p.color_de(inter.user.id):
        return await inter.response.send_message("Todavía no es tu turno.", ephemeral=True)
    await inter.response.send_message("**Paso 1:** ¿Qué pieza quieres mover?",
                                      view=PiezaView(list(p.board.legal_moves), p.board, mover_desde_panel),
                                      ephemeral=True)


class BotonMover(discord.ui.View):
    def __init__(self, p: Partida):
        super().__init__(timeout=3600)
        self.p = p

    @discord.ui.button(label="Mover una pieza", emoji="♟️", style=discord.ButtonStyle.primary)
    async def mover(self, inter: discord.Interaction, button: discord.ui.Button):
        await abrir_panel(inter, self.p)


class RetoView(discord.ui.View):
    def __init__(self, retador, oponente, modo, color_retador, nombres):
        super().__init__(timeout=300)
        self.retador, self.oponente, self.modo = retador, oponente, modo
        self.color_retador, self.nombres, self.mensaje = color_retador, nombres, None

    async def on_timeout(self):
        if self.mensaje:
            try:
                await self.mensaje.edit(content="⌛ El reto expiró.", embed=None, view=None)
            except Exception:
                pass

    @discord.ui.button(label="Aceptar", emoji="✅", style=discord.ButtonStyle.success)
    async def aceptar(self, inter: discord.Interaction, button: discord.ui.Button):
        if inter.user.id != self.oponente:
            return await inter.response.send_message("Este reto no es para ti.", ephemeral=True)
        gid, cfg = inter.guild_id, get_cfg(inter.guild_id)
        if (gid, self.retador) in partidas or (gid, self.oponente) in partidas:
            return await inter.response.send_message("Alguno de los dos ya está en una partida.", ephemeral=True)
        if total_partidas(gid) >= cfg["max_partidas"]:
            return await inter.response.send_message("Hay demasiadas partidas activas en el servidor.", ephemeral=True)
        self.stop()
        blanco, negro = (self.retador, self.oponente) if self.color_retador == chess.WHITE else (self.oponente, self.retador)
        p = Partida(gid, inter.channel_id, motor.crear_tablero(self.modo), self.modo, blanco, negro)
        p.nombres = {chess.WHITE: self.nombres[blanco], chess.BLACK: self.nombres[negro]}
        partidas[(gid, blanco)] = p
        partidas[(gid, negro)] = p
        await inter.response.edit_message(content="⚔️ ¡Reto aceptado! Que empiece la partida.", embed=None, view=None)
        await enviar_tablero(inter.channel, p, cfg)

    @discord.ui.button(label="Rechazar", emoji="✖️", style=discord.ButtonStyle.danger)
    async def rechazar(self, inter: discord.Interaction, button: discord.ui.Button):
        if inter.user.id not in (self.oponente, self.retador):
            return await inter.response.send_message("Este reto no es tuyo.", ephemeral=True)
        self.stop()
        await inter.response.edit_message(content="❌ Reto cancelado.", embed=None, view=None)


class TablasView(discord.ui.View):
    def __init__(self, p: Partida, recibe_id):
        super().__init__(timeout=300)
        self.p, self.recibe = p, recibe_id

    @discord.ui.button(label="Aceptar tablas", emoji="🤝", style=discord.ButtonStyle.success)
    async def aceptar(self, inter: discord.Interaction, button: discord.ui.Button):
        if inter.user.id != self.recibe:
            return await inter.response.send_message("Esta oferta no es para ti.", ephemeral=True)
        if partidas.get((self.p.guild_id, self.recibe)) is not self.p:
            return await inter.response.send_message("La partida ya terminó.", ephemeral=True)
        self.stop()
        await inter.response.edit_message(content="🤝 Tablas aceptadas.", view=None)
        await cerrar_partida(self.p, None, "🤝 Tablas por acuerdo.")
        await enviar_tablero(inter.channel, self.p, get_cfg(self.p.guild_id), "🤝 Tablas por acuerdo.")

    @discord.ui.button(label="Rechazar", emoji="✖️", style=discord.ButtonStyle.danger)
    async def rechazar(self, inter: discord.Interaction, button: discord.ui.Button):
        if inter.user.id != self.recibe:
            return await inter.response.send_message("Esta oferta no es para ti.", ephemeral=True)
        self.stop()
        await inter.response.edit_message(content="✖️ Tablas rechazadas. ¡Sigan jugando!", view=None)


# ----------------------------------------------------------------------------
# BOT Y GRUPOS DE COMANDOS
# ----------------------------------------------------------------------------
INICIO = time.time()


class Bot(discord.Client):
    def __init__(self):
        intents = discord.Intents.default()
        intents.message_content = True
        intents.members = True
        intents.presences = True  # actívalo también en el Developer Portal
        super().__init__(intents=intents, activity=discord.Game("/foxy ayuda · Foxy Bot"))
        self.tree = app_commands.CommandTree(self)

    async def setup_hook(self):
        for g in (foxy, ajedrez, entrenador, config_grp, *domino.grupos(), *ahorcado.grupos(), *juegos.grupos(), *economia.grupos(), *admin.grupos(), *retos.grupos()):
            self.tree.add_command(g)
        domino.iniciar(self)
        ahorcado.iniciar(self)
        juegos.iniciar(self)
        cargar_partidas()
        retos.registrar(self)
        await self.tree.sync()
        revisar_timeouts.start()
        rotar_estado.start()
        vigilante.start()
        await iniciar_keepalive()


bot = Bot()


@bot.event
async def on_guild_join(guild):
    await admin.bienvenida(bot, guild)


@tasks.loop(minutes=3)
async def rotar_estado():
    """El estado del bot rota entre frases de publicidad (editables con /foxy-owner-config estados)."""
    frases = admin.estados() + [f"en {len(bot.guilds)} servidores"]
    rotar_estado.i = getattr(rotar_estado, "i", -1) + 1
    try:
        await bot.change_presence(activity=discord.Game(frases[rotar_estado.i % len(frases)]))
    except Exception:
        pass
ajedrez = app_commands.Group(name="ajedrez", description="Juega ajedrez", guild_only=True)
entrenador = app_commands.Group(name="entrenador", description="Aprende y practica ajedrez", guild_only=True)
config_grp = app_commands.Group(
    name="ajedrez-config", description="Configura el ajedrez (requiere Gestionar servidor)",
    default_permissions=discord.Permissions(manage_guild=True), guild_only=True)

ELO_CHOICES = [app_commands.Choice(name=f"ELO {e}", value=e) for e in ELOS]
MODO_CHOICES = [app_commands.Choice(name=v[0][:100], value=k) for k, v in MODOS.items()]
MODO_PVP_CHOICES = [app_commands.Choice(name=v[0][:100], value=k) for k, v in MODOS.items() if v[3]]
foxy = app_commands.Group(name="foxy", description="Foxy Bot: ayuda e información")


@foxy.command(name="ayuda", description="Qué puede hacer Foxy Bot y cómo empezar")
async def cmd_foxy_ayuda(inter: discord.Interaction):
    await inter.response.send_message(
        "**🦊 Foxy Bot**\n"
        "Juegos para tu servidor:\n"
        "♟️ **Ajedrez** · `/ajedrez ayuda`, `/ajedrez jugar`, `/entrenador lecciones`\n"
        "🎲 **Dominó** · `/domino ayuda`, `/domino crear`\n"
        "🔤 **Ahorcado** · `/ahorcado ayuda`, `/ahorcado jugar`\n"
        "🎮 **12 juegos más** (Wordle, UNO con bots, Solitario, Conecta 4…) · `/juegos lista`\n"
        "💰 **Economía**: ganas 🦊 Foxcoins jugando · `/diario` `/balance` `/tienda` `/casino` `/ranking`\n"
        "⚙️ **Administradores**: `/foxy-admin` edita canales, juegos, recompensas, tienda con roles, casino y eventos\n\n"
        "Cada juego se configura con su comando `-config` (requiere Gestionar servidor).\n"
        "Más información: `/foxy info`",
        ephemeral=True)


@foxy.command(name="info", description="Versión y datos de Foxy Bot")
async def cmd_foxy_info(inter: discord.Interaction):
    emb = discord.Embed(title=f"🦊 {foxy_info.NOMBRE} v{foxy_info.VERSION}",
                        description=foxy_info.DESCRIPCION, color=discord.Color.orange())
    emb.add_field(name="Servidores", value=str(len(bot.guilds)))
    emb.add_field(name="Latencia", value=f"{round(bot.latency * 1000)} ms" if not math.isnan(bot.latency) else "—")
    h, resto = divmod(int(time.time() - INICIO), 3600)
    emb.add_field(name="Encendido", value=f"{h} h {resto // 60} min")
    await inter.response.send_message(embed=emb, ephemeral=True)


@foxy.command(name="ping", description="Comprueba que Foxy Bot responde")
async def cmd_foxy_ping(inter: discord.Interaction):
    await inter.response.send_message("🦊 ¡Aquí estoy!", ephemeral=True)


COLOR_CHOICES = [app_commands.Choice(name="Blancas", value="blancas"),
                 app_commands.Choice(name="Negras", value="negras"),
                 app_commands.Choice(name="Aleatorio", value="aleatorio")]


def validar(inter: discord.Interaction, cfg: dict, canal=True) -> Optional[str]:
    if canal and cfg["canal_id"] and inter.channel_id != cfg["canal_id"]:
        return f"♟️ El ajedrez se juega en <#{cfg['canal_id']}>."
    if cfg["rol_id"] and inter.user.get_role(cfg["rol_id"]) is None:
        return f"Necesitas el rol <@&{cfg['rol_id']}> para jugar."
    return None


def elegir_color(valor: Optional[str]) -> bool:
    if valor == "blancas":
        return chess.WHITE
    if valor == "negras":
        return chess.BLACK
    return random.choice([chess.WHITE, chess.BLACK])


@bot.tree.error
async def on_app_command_error(inter: discord.Interaction, error: app_commands.AppCommandError):
    traceback.print_exception(type(error), error, error.__traceback__)
    texto = "⚠️ Algo falló. Inténtalo de nuevo en unos segundos."
    try:
        if inter.response.is_done():
            await inter.followup.send(texto, ephemeral=True)
        else:
            await inter.response.send_message(texto, ephemeral=True)
    except Exception:
        pass


# ----------------------------------------------------------------------------
# /ajedrez  (partidas)
# ----------------------------------------------------------------------------
@ajedrez.command(name="jugar", description="Empieza una partida contra el bot")
@app_commands.describe(elo="Nivel del bot", color="Tu color", modo="Modo de juego o reto",
                       entrenador="Activa los consejos del entrenador durante la partida")
@app_commands.choices(elo=ELO_CHOICES, color=COLOR_CHOICES, modo=MODO_CHOICES)
async def cmd_jugar(inter: discord.Interaction, elo: app_commands.Choice[int],
                    color: Optional[app_commands.Choice[str]] = None,
                    modo: Optional[app_commands.Choice[str]] = None, entrenador: bool = False):
    if not await economia.canal_ok(inter, "juegos", "ajedrez"):
        return
    cfg, gid, uid = get_cfg(inter.guild_id), inter.guild_id, inter.user.id
    modo_k = modo.value if modo else "normal"
    err = validar(inter, cfg)
    if not err and not cfg["vs_bot"]:
        err = "Las partidas contra el bot están desactivadas en este servidor."
    if not err and elo.value not in cfg["elos_permitidos"]:
        err = "ELO no permitido aquí. Permitidos: " + ", ".join(map(str, cfg["elos_permitidos"]))
    if not err and modo_k not in cfg["modos_permitidos"]:
        err = "Ese modo está desactivado en este servidor. Mira `/ajedrez modos`."
    if not err and (gid, uid) in partidas:
        err = "Ya tienes una partida. Usa `/ajedrez ver` o `/ajedrez rendirse`."
    if not err and total_partidas(gid) >= cfg["max_partidas"]:
        err = "Hay demasiadas partidas activas en el servidor. Prueba más tarde."
    if err:
        return await inter.response.send_message(err, ephemeral=True)

    col = elegir_color(color.value if color else None)
    p = Partida(gid, inter.channel_id, motor.crear_tablero(modo_k, col), modo_k,
                uid if col == chess.WHITE else None, uid if col == chess.BLACK else None,
                elo=elo.value, entrenador=bool(entrenador and cfg["entrenador"]))
    p.nombres = {col: inter.user.display_name, (not col): f"Bot ELO {elo.value}"}
    partidas[(gid, uid)] = p
    await inter.response.defer()
    if col == chess.BLACK:
        p.mover(await asyncio.to_thread(motor.elegir_jugada, p.board.copy(), p.elo))
    intro = "Pulsa **♟️ Mover una pieza**" + (" o escribe en el chat (ej: `e2 e4`, `caballo f3`)." if cfg["mover_por_mensaje"] else ".")
    if p.modo != "normal":
        intro += f"\n{MODOS[p.modo][1]}"
    await enviar_tablero(inter.followup, p, cfg, extra=intro)


@ajedrez.command(name="retar", description="Reta a otro jugador (multijugador)")
@app_commands.describe(oponente="A quién retas", modo="Modo de juego", color="Tu color")
@app_commands.choices(modo=MODO_PVP_CHOICES, color=COLOR_CHOICES)
async def cmd_retar(inter: discord.Interaction, oponente: discord.Member,
                    modo: Optional[app_commands.Choice[str]] = None,
                    color: Optional[app_commands.Choice[str]] = None):
    cfg, gid = get_cfg(inter.guild_id), inter.guild_id
    modo_k = modo.value if modo else "normal"
    err = validar(inter, cfg)
    if not err and not cfg["pvp"]:
        err = "El multijugador está desactivado en este servidor."
    if not err and (oponente.bot or oponente.id == inter.user.id):
        err = "Elige a otra persona (no a ti ni a un bot)."
    if not err and modo_k not in cfg["modos_permitidos"]:
        err = "Ese modo está desactivado en este servidor."
    if not err and ((gid, inter.user.id) in partidas or (gid, oponente.id) in partidas):
        err = "Alguno de los dos ya está en una partida."
    if not err and total_partidas(gid) >= cfg["max_partidas"]:
        err = "Hay demasiadas partidas activas en el servidor."
    if err:
        return await inter.response.send_message(err, ephemeral=True)
    col = elegir_color(color.value if color else None)
    nombres = {inter.user.id: inter.user.display_name, oponente.id: oponente.display_name}
    view = RetoView(inter.user.id, oponente.id, modo_k, col, nombres)
    emb = discord.Embed(title="⚔️ ¡Reto de ajedrez!",
                        description=f"{inter.user.mention} te reta a **{MODOS[modo_k][0]}**.\n"
                                    f"{MODOS[modo_k][1]}\nÉl/ella juega con **{'blancas' if col else 'negras'}**.",
                        color=discord.Color.orange())
    await inter.response.send_message(content=oponente.mention, embed=emb, view=view,
                                      allowed_mentions=discord.AllowedMentions(users=True))
    view.mensaje = await inter.original_response()


@ajedrez.command(name="mover", description="Mueve una pieza con menús, o escribiendo (e2 e4, caballo f3...)")
@app_commands.describe(jugada="Opcional. Ej: e2 e4 · caballo f3 · enroque corto. Vacío = eliges con menús")
async def cmd_mover(inter: discord.Interaction, jugada: Optional[str] = None):
    cfg, gid, uid = get_cfg(inter.guild_id), inter.guild_id, inter.user.id
    err = validar(inter, cfg)
    if err:
        return await inter.response.send_message(err, ephemeral=True)
    p = partidas.get((gid, uid))
    if not p:
        return await inter.response.send_message("No tienes ninguna partida. Empieza con `/ajedrez jugar` o `/ajedrez retar`.", ephemeral=True)
    if p.board.turn != p.color_de(uid):
        return await inter.response.send_message("Todavía no es tu turno.", ephemeral=True)
    if not jugada:
        return await abrir_panel(inter, p)
    m, error = interpretar(p.board, jugada)
    if m is None:
        return await inter.response.send_message(
            error or f"❌ No entendí `{jugada}`. Prueba `e2 e4`, `caballo f3` o `enroque corto`, o usa `/ajedrez mover` sin nada para elegir con menús.",
            ephemeral=True)
    await inter.response.defer()
    estado, p, fin = await intentar_jugada(gid, uid, m.uci())
    if estado not in ("sigue", "fin"):
        return await inter.followup.send("No se pudo hacer esa jugada.", ephemeral=True)
    await enviar_tablero(inter.followup, p, cfg, fin)


@cmd_mover.autocomplete("jugada")
async def ac_jugada(inter: discord.Interaction, actual: str):
    cfg = get_cfg(inter.guild_id)
    p = partidas.get((inter.guild_id, inter.user.id))
    if not cfg["autocompletar"] or not p or p.board.turn != p.color_de(inter.user.id):
        return []
    res = []
    for m in p.board.legal_moves:
        nombre = describir_jugada(p.board, m)
        if actual.lower() in nombre.lower():
            res.append(app_commands.Choice(name=nombre[:100], value=m.uci()))
    return res[:25]


@ajedrez.command(name="ver", description="Muestra de nuevo el tablero de tu partida")
async def cmd_ver(inter: discord.Interaction):
    p = partidas.get((inter.guild_id, inter.user.id))
    if not p:
        return await inter.response.send_message("No tienes ninguna partida.", ephemeral=True)
    await inter.response.defer()
    await enviar_tablero(inter.followup, p, get_cfg(inter.guild_id))


@ajedrez.command(name="rendirse", description="Abandona tu partida")
async def cmd_rendirse(inter: discord.Interaction):
    uid = inter.user.id
    p = partidas.get((inter.guild_id, uid))
    if not p:
        return await inter.response.send_message("No tienes ninguna partida.", ephemeral=True)
    c = p.color_de(uid)
    texto = "🏳️ Te rendiste. Gana el bot." if p.vs_bot else f"🏳️ {p.nombres[c]} se rinde. ¡{quien(p, not c)} gana!"
    await inter.response.defer()
    await cerrar_partida(p, not c, texto)
    await enviar_tablero(inter.followup, p, get_cfg(inter.guild_id), texto)


@ajedrez.command(name="tablas", description="Ofrece tablas")
async def cmd_tablas(inter: discord.Interaction):
    cfg, uid = get_cfg(inter.guild_id), inter.user.id
    p = partidas.get((inter.guild_id, uid))
    if not p:
        return await inter.response.send_message("No tienes ninguna partida.", ephemeral=True)
    if not cfg["permitir_tablas"]:
        return await inter.response.send_message("Las tablas están desactivadas en este servidor.", ephemeral=True)
    if not p.vs_bot:
        rival = p.id_de(not p.color_de(uid))
        return await inter.response.send_message(
            f"🤝 {inter.user.mention} ofrece tablas. <@{rival}>, ¿aceptas?", view=TablasView(p, rival),
            allowed_mentions=discord.AllowedMentions(users=True))
    ev = motor.evaluar_blancas(p.board)
    ventaja_bot = ev if p.color_humano == chess.BLACK else -ev
    if len(p.board.move_stack) < 20 or ventaja_bot > 100:
        return await inter.response.send_message("🤖 El bot rechaza las tablas. ¡A seguir jugando!")
    await inter.response.defer()
    await cerrar_partida(p, None, "🤝 El bot acepta las tablas.")
    await enviar_tablero(inter.followup, p, cfg, "🤝 El bot acepta las tablas.")


@ajedrez.command(name="deshacer", description="Deshace tu última jugada (solo contra el bot)")
async def cmd_deshacer(inter: discord.Interaction):
    cfg = get_cfg(inter.guild_id)
    p = partidas.get((inter.guild_id, inter.user.id))
    if not cfg["permitir_deshacer"]:
        return await inter.response.send_message("Deshacer está desactivado en este servidor.", ephemeral=True)
    if not p:
        return await inter.response.send_message("No tienes ninguna partida.", ephemeral=True)
    if not p.vs_bot:
        return await inter.response.send_message("En partidas entre jugadores no se puede deshacer.", ephemeral=True)
    async with p.lock:
        if len(p.board.move_stack) < 2 or p.board.turn != p.color_humano:
            return await inter.response.send_message("No hay nada que deshacer.", ephemeral=True)
        p.board.pop()
        p.board.pop()
        del p.san[-2:]
        del p.desc[-2:]
        p.ultimo = time.time()
    await inter.response.defer()
    await enviar_tablero(inter.followup, p, cfg, extra="↩️ Jugada deshecha.")


@ajedrez.command(name="consejo", description="El entrenador te avisa de peligros y oportunidades")
async def cmd_consejo(inter: discord.Interaction):
    cfg = get_cfg(inter.guild_id)
    p = partidas.get((inter.guild_id, inter.user.id))
    if not cfg["entrenador"]:
        return await inter.response.send_message("El entrenador está desactivado en este servidor.", ephemeral=True)
    if not p:
        return await inter.response.send_message("Necesitas una partida activa.", ephemeral=True)
    lineas = motor.consejos(p.board, p.color_de(inter.user.id))
    await inter.response.send_message("🎓 **Entrenador**\n" + "\n".join(lineas), ephemeral=True)


@ajedrez.command(name="modos", description="Lista de modos de juego y retos")
async def cmd_modos(inter: discord.Interaction):
    cfg = get_cfg(inter.guild_id)
    lineas = [f"**{v[0]}**{'' if k in cfg['modos_permitidos'] else ' _(desactivado)_'}\n{v[1]}" + ("" if v[3] else " _(solo contra el bot)_")
              for k, v in MODOS.items()]
    await inter.response.send_message("**🎮 Modos de juego**\n\n" + "\n\n".join(lineas), ephemeral=True)


@ajedrez.command(name="stats", description="Tus estadísticas (o las de otro jugador)")
async def cmd_stats(inter: discord.Interaction, usuario: Optional[discord.Member] = None):
    u = usuario or inter.user
    s = STATS.get(str(inter.guild_id), {}).get(str(u.id))
    if not s:
        return await inter.response.send_message(f"{u.display_name} todavía no tiene partidas registradas.", ephemeral=True)
    emb = discord.Embed(title=f"📊 {u.display_name}", color=discord.Color.blurple())
    emb.add_field(name="🤖 Contra el bot", value=f"Ganadas {s['g']} · Perdidas {s['p']} · Tablas {s['t']}\nMayor ELO vencido: {s['elo_max'] or '—'}", inline=False)
    emb.add_field(name="⚔️ Contra jugadores", value=f"Ganadas {s['pvp_g']} · Perdidas {s['pvp_p']} · Tablas {s['pvp_t']}", inline=False)
    await inter.response.send_message(embed=emb)


@ajedrez.command(name="ranking", description="Los mejores jugadores del servidor")
async def cmd_ranking(inter: discord.Interaction):
    g = STATS.get(str(inter.guild_id), {})
    top = sorted(g.items(), key=lambda kv: kv[1].get("g", 0) + kv[1].get("pvp_g", 0) * 2, reverse=True)[:10]
    if not top:
        return await inter.response.send_message("Aún no hay partidas registradas.", ephemeral=True)
    medallas = ["🥇", "🥈", "🥉"] + ["▫️"] * 7
    lineas = [f"{medallas[i]} <@{uid}> — {s.get('g', 0)} vs bot · {s.get('pvp_g', 0)} vs jugadores"
              for i, (uid, s) in enumerate(top)]
    await inter.response.send_message("**🏆 Ranking de ajedrez**\n(las victorias vs jugadores valen doble)\n\n" + "\n".join(lineas),
                                      allowed_mentions=discord.AllowedMentions.none())


@ajedrez.command(name="ayuda", description="Cómo se juega")
async def cmd_ayuda(inter: discord.Interaction):
    await inter.response.send_message(
        "**♟️ Ajedrez**\n"
        "`/ajedrez jugar` contra el bot (ELO 100–1000, modos y entrenador)\n"
        "`/ajedrez retar @usuario` multijugador: se menciona al rival en cada jugada\n"
        "`/ajedrez modos` retos como 15 alfiles vs 15 torres, Horda, 960...\n\n"
        "**Mover (3 formas, sin notación rara):**\n"
        "1️⃣ Botón **Mover una pieza** → eliges la pieza y luego la casilla\n"
        "2️⃣ Escribe origen y destino: `e2 e4`\n"
        "3️⃣ Escribe pieza y destino: `caballo f3`, `peón e4`, `enroque corto`\n\n"
        "Otros: `/ajedrez ver` · `deshacer` · `tablas` · `rendirse` · `consejo` · `stats` · `ranking`\n"
        "🎓 `/entrenador lecciones` · `puzzle` · `solitario` · `caballo`",
        ephemeral=True)


# ----------------------------------------------------------------------------
# /entrenador  (lecciones, puzzles y minijuegos)
# ----------------------------------------------------------------------------
async def _pre_entrenador(inter: discord.Interaction):
    cfg = get_cfg(inter.guild_id)
    err = validar(inter, cfg, canal=False)
    if not err and not cfg["entrenador"]:
        err = "El entrenador y los minijuegos están desactivados en este servidor."
    return cfg, err


async def _solo_dueno(inter: discord.Interaction, user_id: int) -> bool:
    if inter.user.id != user_id:
        await inter.response.send_message("Esto lo abrió otra persona. Abre el tuyo con su comando `/entrenador`.", ephemeral=True)
        return False
    return True


# ---- lecciones ----
async def construir_leccion(i: int, cfg: dict) -> dict:
    l = LECCIONES[i]
    b, casillas, flechas = motor.preparar_leccion(i)
    png = await asyncio.to_thread(motor.render_png, b, chess.WHITE, None, cfg, flechas, casillas, None, 420)
    emb = discord.Embed(title=f"🎓 Lección {i + 1}/{len(LECCIONES)} · {l['titulo']}",
                        description=l["texto"], color=discord.Color.blurple())
    emb.set_footer(text="Cuando termines, practica con /entrenador puzzle")
    kw = {"embed": emb}
    if png:
        emb.set_image(url="attachment://leccion.png")
        kw["file"] = archivo(png, "leccion.png")
    else:
        emb.description += "\n```\n" + b.unicode(borders=False, empty_square="·") + "\n```"
    return kw


class LeccionView(discord.ui.View):
    def __init__(self, user_id, i, cfg):
        super().__init__(timeout=900)
        self.user_id, self.i, self.cfg = user_id, i, cfg
        self.sel = discord.ui.Select(placeholder="Ir a una lección", options=[
            discord.SelectOption(label=f"{n + 1}. {l['titulo']}"[:100], value=str(n)) for n, l in enumerate(LECCIONES)][:25])
        self.sel.callback = self.ir
        self.add_item(self.sel)

    async def _mostrar(self, inter: discord.Interaction):
        await inter.response.defer()
        kw = await construir_leccion(self.i, self.cfg)
        await inter.edit_original_response(embed=kw["embed"], attachments=[kw["file"]] if "file" in kw else [], view=self)

    async def ir(self, inter: discord.Interaction):
        if await _solo_dueno(inter, self.user_id):
            self.i = int(self.sel.values[0])
            await self._mostrar(inter)

    @discord.ui.button(label="Anterior", emoji="◀️", style=discord.ButtonStyle.secondary)
    async def anterior(self, inter: discord.Interaction, button: discord.ui.Button):
        if await _solo_dueno(inter, self.user_id):
            self.i = (self.i - 1) % len(LECCIONES)
            await self._mostrar(inter)

    @discord.ui.button(label="Siguiente", emoji="▶️", style=discord.ButtonStyle.primary)
    async def siguiente(self, inter: discord.Interaction, button: discord.ui.Button):
        if await _solo_dueno(inter, self.user_id):
            self.i = (self.i + 1) % len(LECCIONES)
            await self._mostrar(inter)


@entrenador.command(name="lecciones", description="Aprende a jugar paso a paso")
@app_commands.describe(leccion="Número de lección para empezar (opcional)")
async def cmd_lecciones(inter: discord.Interaction, leccion: Optional[app_commands.Range[int, 1, len(LECCIONES)]] = None):
    cfg, err = await _pre_entrenador(inter)
    if err:
        return await inter.response.send_message(err, ephemeral=True)
    await inter.response.defer()
    i = (leccion or 1) - 1
    await inter.followup.send(view=LeccionView(inter.user.id, i, cfg), **await construir_leccion(i, cfg))


# ---- puzzles ----
class PuzzleView(discord.ui.View):
    def __init__(self, user_id, board: chess.Board, soluciones):
        super().__init__(timeout=1800)
        self.user_id, self.board, self.sol = user_id, board, soluciones

    @discord.ui.button(label="Responder", emoji="✍️", style=discord.ButtonStyle.primary)
    async def responder(self, inter: discord.Interaction, button: discord.ui.Button):
        if not await _solo_dueno(inter, self.user_id):
            return
        await inter.response.send_message("**Paso 1:** ¿Qué pieza mueves?",
                                          view=PiezaView(list(self.board.legal_moves), self.board, self.al_responder),
                                          ephemeral=True)

    async def al_responder(self, inter: discord.Interaction, move: chess.Move):
        if move.uci() in self.sol:
            await inter.response.edit_message(content="✅ **¡Correcto!** Muy bien visto.", view=None)
            await inter.channel.send(f"🧩 {inter.user.mention} resolvió el puzzle: **{describir_jugada(self.board, move)}**",
                                     allowed_mentions=discord.AllowedMentions.none())
        else:
            await inter.response.edit_message(content="❌ Esa no es. ¡Piensa otra vez y vuelve a pulsar **Responder**!", view=None)

    @discord.ui.button(label="Pista", emoji="💡", style=discord.ButtonStyle.secondary)
    async def pista(self, inter: discord.Interaction, button: discord.ui.Button):
        if await _solo_dueno(inter, self.user_id):
            m = chess.Move.from_uci(self.sol[0])
            await inter.response.send_message(f"💡 Tienes que mover tu **{NOMBRES[self.board.piece_type_at(m.from_square)]}**.", ephemeral=True)

    @discord.ui.button(label="Ver solución", emoji="🏳️", style=discord.ButtonStyle.danger)
    async def solucion(self, inter: discord.Interaction, button: discord.ui.Button):
        if await _solo_dueno(inter, self.user_id):
            m = chess.Move.from_uci(self.sol[0])
            await inter.response.send_message(f"La solución era: **{describir_jugada(self.board, m)}**", ephemeral=True)


@entrenador.command(name="puzzle", description="Un reto táctico para practicar")
@app_commands.choices(tipo=[app_commands.Choice(name="Mate en 1", value="mate1"),
                            app_commands.Choice(name="Captura una pieza gratis", value="gratis")])
async def cmd_puzzle(inter: discord.Interaction, tipo: Optional[app_commands.Choice[str]] = None):
    cfg, err = await _pre_entrenador(inter)
    if err:
        return await inter.response.send_message(err, ephemeral=True)
    await inter.response.defer()
    pz = await asyncio.to_thread(motor.generar_puzzle, tipo.value if tipo else random.choice(["mate1", "gratis"]))
    b = chess.Board(pz["fen"])
    png = await asyncio.to_thread(motor.render_png, b, b.turn, None, cfg)
    emb = discord.Embed(title=f"🧩 Puzzle · {pz['tema']}",
                        description=f"Juegan las **{'blancas' if b.turn else 'negras'}**. ¡Encuentra la jugada!",
                        color=discord.Color.purple())
    kw = {"embed": emb}
    if png:
        emb.set_image(url="attachment://puzzle.png")
        kw["file"] = archivo(png, "puzzle.png")
    else:
        emb.description += "\n```\n" + b.unicode(borders=False, empty_square="·") + "\n```"
    await inter.followup.send(view=PuzzleView(inter.user.id, b, pz["soluciones"]), **kw)


# ---- solitario de capturas ----
class EstadoSolitario:
    def __init__(self, user_id, canal_id, n, tablero):
        self.user_id, self.canal_id, self.n = user_id, canal_id, n
        self.inicial, self.b, self.movs, self.msg_id = tablero, tablero.copy(), 0, None


async def enviar_solitario(destino, st: EstadoSolitario, cfg: dict):
    caps = motor.capturas(st.b)
    quedan = len(st.b.piece_map())
    if quedan == 1:
        titulo, color = "🎉 ¡Resuelto!", discord.Color.gold()
        desc = f"Dejaste una sola pieza en {st.movs} capturas. ¡Bien jugado!"
    elif not caps:
        titulo, color = "😵 Sin capturas posibles", discord.Color.red()
        desc = f"Quedan {quedan} piezas y ninguna puede capturar. Pulsa **Reiniciar** y piensa otro orden."
    else:
        titulo, color = "🧩 Solitario de capturas", discord.Color.green()
        desc = (f"Todas las piezas son tuyas. **Cada jugada debe ser una captura** (con el movimiento normal de la pieza). "
                f"Termina con **una sola pieza**.\nPiezas: **{quedan}** · Capturas hechas: **{st.movs}**")
    png = await asyncio.to_thread(motor.render_png, st.b, chess.WHITE, None, cfg, (), None, None, 400)
    emb = discord.Embed(title=titulo, description=desc, color=color)
    kw = {"embed": emb, "view": SolitarioView(st, bool(caps) and quedan > 1)}
    if png:
        emb.set_image(url="attachment://solitario.png")
        kw["file"] = archivo(png, "solitario.png")
    else:
        emb.description += "\n```\n" + st.b.unicode(borders=False, empty_square="·") + "\n```"
    msg = await destino.send(**kw)
    if st.msg_id:
        await borrar_msg(st.canal_id, st.msg_id)
    st.msg_id = msg.id


class SolitarioView(discord.ui.View):
    def __init__(self, st: EstadoSolitario, puede_mover: bool):
        super().__init__(timeout=1800)
        self.st = st
        for label, emoji, estilo, cb, dis in [
            ("Mover", "♟️", discord.ButtonStyle.primary, self.mover, not puede_mover),
            ("Reiniciar", "🔄", discord.ButtonStyle.secondary, self.reiniciar, False),
            ("Nuevo", "🎲", discord.ButtonStyle.secondary, self.nuevo, False)]:
            b = discord.ui.Button(label=label, emoji=emoji, style=estilo, disabled=dis)
            b.callback = cb
            self.add_item(b)

    async def mover(self, inter: discord.Interaction):
        if not await _solo_dueno(inter, self.st.user_id):
            return
        caps = motor.capturas(self.st.b)
        if not caps:
            return await inter.response.send_message("No hay capturas posibles.", ephemeral=True)
        await inter.response.send_message("**Paso 1:** ¿Qué pieza captura?",
                                          view=PiezaView(caps, self.st.b, self.al_mover, simple=True), ephemeral=True)

    async def al_mover(self, inter: discord.Interaction, move: chess.Move):
        if move not in motor.capturas(self.st.b):
            return await inter.response.edit_message(content="Esa captura ya no es posible.", view=None)
        await inter.response.defer()
        motor.aplicar_captura(self.st.b, move)
        self.st.movs += 1
        await inter.edit_original_response(content="✅ Captura hecha.", view=None)
        await enviar_solitario(inter.channel, self.st, get_cfg(inter.guild_id))

    async def reiniciar(self, inter: discord.Interaction):
        if await _solo_dueno(inter, self.st.user_id):
            await inter.response.defer()
            self.st.b, self.st.movs = self.st.inicial.copy(), 0
            await enviar_solitario(inter.channel, self.st, get_cfg(inter.guild_id))

    async def nuevo(self, inter: discord.Interaction):
        if await _solo_dueno(inter, self.st.user_id):
            await inter.response.defer()
            b = await asyncio.to_thread(motor.generar_solitario, self.st.n)
            if b is not None:
                self.st.inicial, self.st.b, self.st.movs = b, b.copy(), 0
            await enviar_solitario(inter.channel, self.st, get_cfg(inter.guild_id))


@entrenador.command(name="solitario", description="Solitario: captura piezas hasta que quede solo una")
@app_commands.choices(dificultad=[app_commands.Choice(name="Fácil (4 piezas)", value="4"),
                                  app_commands.Choice(name="Medio (6 piezas)", value="6"),
                                  app_commands.Choice(name="Difícil (8 piezas)", value="8")])
async def cmd_solitario(inter: discord.Interaction, dificultad: Optional[app_commands.Choice[str]] = None):
    cfg, err = await _pre_entrenador(inter)
    if err:
        return await inter.response.send_message(err, ephemeral=True)
    n = int(dificultad.value) if dificultad else 4
    await inter.response.defer()
    b = await asyncio.to_thread(motor.generar_solitario, n)
    if b is None:
        return await inter.followup.send("No pude generar el tablero, inténtalo otra vez.", ephemeral=True)
    await enviar_solitario(inter.followup, EstadoSolitario(inter.user.id, inter.channel_id, n, b), cfg)


# ---- recorrido del caballo ----
class EstadoTour:
    def __init__(self, user_id, canal_id):
        self.user_id, self.canal_id, self.msg_id = user_id, canal_id, None
        self.reiniciar()

    def reiniciar(self):
        self.actual = chess.A1
        self.visitadas = {chess.A1}


async def enviar_tour(destino, st: EstadoTour, cfg: dict):
    b = motor.tour_tablero(st.actual)
    movs = motor.tour_movs(b, st.actual, st.visitadas)
    n = len(st.visitadas)
    if n == 64:
        titulo, color, desc = "🎉 ¡Recorrido completo!", discord.Color.gold(), "¡Visitaste las 64 casillas! Eres un maestro del caballo."
    elif not movs:
        titulo, color = "😵 El caballo se quedó atrapado", discord.Color.red()
        desc = f"Visitaste **{n}/64** casillas. Pulsa **Reiniciar** e inténtalo con otra ruta."
    else:
        titulo, color = "🐴 Recorrido del caballo", discord.Color.green()
        desc = (f"Visita las **64 casillas** sin repetir ninguna, moviéndote solo como caballo.\n"
                f"Casillas visitadas: **{n}/64** · Consejo: ve primero a la casilla desde la que tengas **menos** salidas.")
    relleno = {sq: "#aed581" for sq in st.visitadas}
    relleno[st.actual] = "#ffee58"
    png = await asyncio.to_thread(motor.render_png, b, chess.WHITE, None, cfg, (), [m.to_square for m in movs], relleno, 480)
    emb = discord.Embed(title=titulo, description=desc, color=color)
    view = discord.ui.View(timeout=1800)
    for label, emoji, estilo, cb, dis in [("Mover", "🐴", discord.ButtonStyle.primary, _tour_mover(st), not movs),
                                          ("Reiniciar", "🔄", discord.ButtonStyle.secondary, _tour_reiniciar(st), False)]:
        btn = discord.ui.Button(label=label, emoji=emoji, style=estilo, disabled=dis)
        btn.callback = cb
        view.add_item(btn)
    kw = {"embed": emb, "view": view}
    if png:
        emb.set_image(url="attachment://caballo.png")
        kw["file"] = archivo(png, "caballo.png")
    else:
        emb.description += "\n```\n" + b.unicode(borders=False, empty_square="·") + "\n```"
    msg = await destino.send(**kw)
    if st.msg_id:
        await borrar_msg(st.canal_id, st.msg_id)
    st.msg_id = msg.id


def _tour_mover(st: EstadoTour):
    async def al_mover(inter: discord.Interaction, move: chess.Move):
        await inter.response.defer()
        st.actual = move.to_square
        st.visitadas.add(st.actual)
        await inter.edit_original_response(content="✅ Movimiento hecho.", view=None)
        await enviar_tour(inter.channel, st, get_cfg(inter.guild_id))

    async def abrir(inter: discord.Interaction):
        if not await _solo_dueno(inter, st.user_id):
            return
        b = motor.tour_tablero(st.actual)
        movs = motor.tour_movs(b, st.actual, st.visitadas)
        if not movs:
            return await inter.response.send_message("El caballo no tiene salidas.", ephemeral=True)
        await inter.response.send_message("¿A qué casilla salta el caballo?",
                                          view=DestinoView(movs, b, al_mover, simple=True), ephemeral=True)
    return abrir


def _tour_reiniciar(st: EstadoTour):
    async def reiniciar(inter: discord.Interaction):
        if await _solo_dueno(inter, st.user_id):
            await inter.response.defer()
            st.reiniciar()
            await enviar_tour(inter.channel, st, get_cfg(inter.guild_id))
    return reiniciar


@entrenador.command(name="caballo", description="Minijuego: recorre las 64 casillas con un caballo sin repetir")
async def cmd_caballo(inter: discord.Interaction):
    cfg, err = await _pre_entrenador(inter)
    if err:
        return await inter.response.send_message(err, ephemeral=True)
    await inter.response.defer()
    await enviar_tour(inter.followup, EstadoTour(inter.user.id, inter.channel_id), cfg)


# ----------------------------------------------------------------------------
# /ajedrez-config
# ----------------------------------------------------------------------------
async def ok(inter, texto):
    await inter.response.send_message(f"✅ {texto}", ephemeral=True)


@config_grp.command(name="canal", description="Canal donde se juega (vacío = cualquiera)")
async def cfg_canal(inter: discord.Interaction, canal: Optional[discord.TextChannel] = None):
    set_cfg(inter.guild_id, canal_id=canal.id if canal else None)
    await ok(inter, f"Canal de ajedrez: {canal.mention if canal else 'cualquiera'}")


@config_grp.command(name="resultados", description="Canal donde se publican las partidas terminadas (vacío = ninguno)")
async def cfg_resultados(inter: discord.Interaction, canal: Optional[discord.TextChannel] = None):
    set_cfg(inter.guild_id, canal_resultados=canal.id if canal else None)
    await ok(inter, f"Canal de resultados: {canal.mention if canal else 'ninguno'}")


@config_grp.command(name="elo", description="Permitir o bloquear un ELO")
@app_commands.choices(elo=ELO_CHOICES)
async def cfg_elo(inter: discord.Interaction, elo: app_commands.Choice[int], permitir: bool):
    lista = set(get_cfg(inter.guild_id)["elos_permitidos"])
    (lista.add if permitir else lista.discard)(elo.value)
    if not lista:
        return await inter.response.send_message("Tiene que quedar al menos un ELO permitido.", ephemeral=True)
    set_cfg(inter.guild_id, elos_permitidos=sorted(lista))
    await ok(inter, f"ELO {elo.value}: {'permitido' if permitir else 'bloqueado'}")


@config_grp.command(name="modo", description="Permitir o bloquear un modo de juego")
@app_commands.choices(modo=MODO_CHOICES)
async def cfg_modo(inter: discord.Interaction, modo: app_commands.Choice[str], permitir: bool):
    lista = set(get_cfg(inter.guild_id)["modos_permitidos"])
    (lista.add if permitir else lista.discard)(modo.value)
    if not lista:
        return await inter.response.send_message("Tiene que quedar al menos un modo permitido.", ephemeral=True)
    set_cfg(inter.guild_id, modos_permitidos=[k for k in MODOS if k in lista])
    await ok(inter, f"{modo.name}: {'permitido' if permitir else 'bloqueado'}")


@config_grp.command(name="opcion", description="Activa o desactiva una opción")
@app_commands.choices(opcion=[app_commands.Choice(name=v[:100], value=k) for k, v in OPCIONES_BOOL.items()])
async def cfg_opcion(inter: discord.Interaction, opcion: app_commands.Choice[str], activar: bool):
    set_cfg(inter.guild_id, **{opcion.value: activar})
    await ok(inter, f"{opcion.name}: {'activado' if activar else 'desactivado'}")


@config_grp.command(name="tema", description="Colores del tablero")
@app_commands.choices(tema=[app_commands.Choice(name=t, value=t) for t in motor.TEMAS])
async def cfg_tema(inter: discord.Interaction, tema: app_commands.Choice[str]):
    set_cfg(inter.guild_id, tema=tema.value)
    await ok(inter, f"Tema: {tema.value}")


@config_grp.command(name="tamano", description="Tamaño del tablero en píxeles (300-900)")
async def cfg_tamano(inter: discord.Interaction, pixeles: app_commands.Range[int, 300, 900]):
    set_cfg(inter.guild_id, tamano=pixeles)
    await ok(inter, f"Tamaño: {pixeles}px")


@config_grp.command(name="timeout", description="Minutos de inactividad antes de perder la partida")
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
    ch = lambda k: f"<#{c[k]}>" if c[k] else "ninguno"
    rol = f"<@&{c['rol_id']}>" if c["rol_id"] else "ninguno"
    estado = "\n".join(f"{'✅' if c[k] else '❌'} {v}" for k, v in OPCIONES_BOOL.items())
    texto = (f"**⚙️ Configuración de ajedrez**\n"
             f"Canal: {ch('canal_id')} · Resultados: {ch('canal_resultados')}\n"
             f"ELOs: {', '.join(map(str, c['elos_permitidos']))}\n"
             f"Modos: {len(c['modos_permitidos'])}/{len(MODOS)} activos (ver `/ajedrez modos`)\n"
             f"Tema: {c['tema']} · Tamaño: {c['tamano']}px · Timeout: {c['timeout_min']} min · Máx. partidas: {c['max_partidas']}\n"
             f"Rol requerido: {rol}\n\n{estado}")
    await inter.response.send_message(texto, ephemeral=True)


@config_grp.command(name="reset", description="Restaura la configuración por defecto")
async def cfg_reset(inter: discord.Interaction):
    CONFIGS.pop(str(inter.guild_id), None)
    _guardar(RUTA_CONFIG, CONFIGS)
    await ok(inter, "Configuración restaurada.")


# ----------------------------------------------------------------------------
# EVENTOS
# ----------------------------------------------------------------------------
@bot.event
async def on_message(msg: discord.Message):
    """Permite jugar escribiendo la jugada en el canal de la partida."""
    if msg.author.bot or not msg.guild:
        return
    cfg = get_cfg(msg.guild.id)
    p = partidas.get((msg.guild.id, msg.author.id))
    if not cfg["mover_por_mensaje"] or not p or msg.channel.id != p.canal_id:
        return
    if p.board.turn != p.color_de(msg.author.id):
        return
    m, error = interpretar(p.board, msg.content)
    if m is None:
        if error:
            await msg.reply(error, delete_after=12, mention_author=False)
        return
    async with msg.channel.typing():
        estado, p, fin = await intentar_jugada(msg.guild.id, msg.author.id, m.uci())
    if estado not in ("sigue", "fin"):
        return
    if cfg["borrar_mensajes"]:
        try:
            await msg.delete()
        except discord.HTTPException:
            pass
    await enviar_tablero(msg.channel, p, cfg, fin)


@tasks.loop(minutes=1)
async def revisar_timeouts():
    try:
        await _revisar_timeouts()
    except Exception:
        traceback.print_exc()


async def _revisar_timeouts():
    ahora, vistos = time.time(), set()
    for p in list(partidas.values()):
        if id(p) in vistos:
            continue
        vistos.add(id(p))
        if ahora - p.ultimo > get_cfg(p.guild_id)["timeout_min"] * 60:
            pierde = p.color_humano if p.vs_bot else p.board.turn
            texto = f"⏰ {quien(p, pierde)} se quedó sin responder y pierde por inactividad."
            await cerrar_partida(p, not pierde, texto)
            try:
                ch = bot.get_channel(p.canal_id) or await bot.fetch_channel(p.canal_id)
                await ch.send(texto, allowed_mentions=discord.AllowedMentions(users=True))
            except Exception:
                pass


_fallos_conexion = 0


@tasks.loop(minutes=1)
async def vigilante():
    """Si el bot lleva 5 minutos sin conexión real con Discord, se reinicia (la app lo relanza con «Reinicio al fallar»)."""
    global _fallos_conexion
    bien = bot.is_ready() and not (math.isnan(bot.latency) or math.isinf(bot.latency))
    _fallos_conexion = 0 if bien else _fallos_conexion + 1
    if _fallos_conexion >= 5:
        print("⚠️ 5 minutos sin conexión con Discord: reiniciando el proceso…", flush=True)
        os._exit(1)


async def iniciar_keepalive():
    """Pequeña web de 'estoy vivo' (útil si el hosting o un monitor tipo UptimeRobot la necesita)."""
    puerto = os.environ.get("PORT")
    if not puerto:
        return
    try:
        async def salud(_):
            return web.Response(text="Foxy Bot ok")
        app = web.Application()
        app.router.add_get("/", salud)
        app.router.add_get("/health", salud)
        runner = web.AppRunner(app)
        await runner.setup()
        await web.TCPSite(runner, "0.0.0.0", int(puerto)).start()
        print(f"🌐 Servidor de salud en el puerto {puerto}", flush=True)
    except Exception:
        traceback.print_exc()


@bot.event
async def on_ready():
    print(f"🦊 Foxy Bot conectado como {bot.user} · imagen del tablero: {'sí' if motor.cairosvg else 'no (modo texto)'}", flush=True)


if __name__ == "__main__":
    token = os.environ.get("DISCORD_TOKEN")
    if not token:
        print("❌ Falta la variable de entorno DISCORD_TOKEN", flush=True)
        sys.exit(2)
    try:
        bot.run(token)
    except discord.LoginFailure:
        print("❌ El token es inválido. Regénéralo en el Developer Portal y actualiza DISCORD_TOKEN.", flush=True)
        sys.exit(2)
    except discord.PrivilegedIntentsRequired:
        print("❌ Activa 'Message Content Intent' en el Developer Portal (pestaña Bot).", flush=True)
        sys.exit(2)
