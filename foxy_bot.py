# -*- coding: utf-8 -*-
"""
foxy_bot_2_discord.py
Bot de Discord completo en un solo archivo con:
- Perfil visual detallado en imagen (Pillow): avatar real de Discord, estado
  (online / idle / dnd / offline), rol principal, dinero, nivel/XP, barra de
  progreso, marco equipado, título e insignias de logros.
- Sistema de economía y experiencia con persistencia en JSON (escritura atómica).
- Logros administrables por admin/owner (crear, borrar, otorgar, listar).
- Tienda personalizable de marcos y títulos: agregar nuevos y borrar incluso
  los que vienen por defecto.
- Botón interactivo en el perfil para retar al jugador en un juego a elección
  (Dominó, Ahorcado, Duelo de Dados, Piedra-Papel-Tijera) SIN límite de tiempo
  (modo asíncrono para distintas zonas horarias), con persistencia de retos.
- Comandos slash (/) y prefijo (!) sincronizados automáticamente.

Requisitos:
    pip install discord.py pillow aiohttp

Uso:
    1) Configura DISCORD_TOKEN en una variable de entorno o en el archivo .env
    2) Habilita "Presence Intent", "Server Members Intent" y "Message Content Intent"
       en el Discord Developer Portal.
    3) Ejecuta: python foxy_bot_2_discord.py
"""

from __future__ import annotations

import asyncio
import io
import json
import os
import random
import tempfile
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional

import aiohttp
import discord
from discord import app_commands
from discord.ext import commands
from PIL import Image, ImageDraw, ImageFont, ImageFilter

# ==============================================================================
# CONFIGURACIÓN Y PERSISTENCIA
# ==============================================================================

BASE_DIR = Path(__file__).resolve().parent
DATA_PATH = BASE_DIR / "foxy_bot_data.json"
TOKEN = os.environ.get("DISCORD_TOKEN", "").strip()

COLORES_ESTADO = {
    "online": (67, 181, 129, 255),
    "idle": (250, 166, 26, 255),
    "dnd": (240, 71, 71, 255),
    "offline": (116, 127, 141, 255),
    "invisible": (116, 127, 141, 255),
}

ETIQUETAS_ESTADO = {
    "online": "En línea",
    "idle": "Ausente",
    "dnd": "No molestar",
    "offline": "Desconectado",
    "invisible": "Desconectado",
}

JUEGOS_DISPONIBLES = [
    ("domino", "Dominó", "Partida asíncrona de dominó por turnos"),
    ("ahorcado", "Ahorcado", "Reto clásico de palabra secreta"),
    ("dados", "Duelo de Dados", "Tirada alta gana la ronda"),
    ("ppt", "Piedra, Papel o Tijera", "Elige tu jugada sin límite de tiempo"),
]


def _datos_por_defecto() -> dict[str, Any]:
    return {
        "usuarios": {},
        "tienda": {
            "marcos": {
                "neon_azul": {
                    "nombre": "Neón Azul",
                    "precio": 250,
                    "color1": "#00E5FF",
                    "color2": "#0055FF",
                    "descripcion": "Borde brillante azul cibernético.",
                    "por_defecto": True,
                },
                "fuego_dorado": {
                    "nombre": "Fuego Dorado",
                    "precio": 500,
                    "color1": "#FFB300",
                    "color2": "#FF3D00",
                    "descripcion": "Energía cálida en oro y carmesí.",
                    "por_defecto": True,
                },
                "esmeralda": {
                    "nombre": "Esmeralda Real",
                    "precio": 400,
                    "color1": "#00E676",
                    "color2": "#00695C",
                    "descripcion": "Acabado verde cristalino.",
                    "por_defecto": True,
                },
                "amatista": {
                    "nombre": "Amatista Cósmica",
                    "precio": 750,
                    "color1": "#D500F9",
                    "color2": "#311B92",
                    "descripcion": "Degradado púrpura estelar.",
                    "por_defecto": True,
                },
            },
            "titulos": {
                "novato": {
                    "nombre": "Novato Curioso",
                    "precio": 100,
                    "color": "#90CAF9",
                    "descripcion": "Para quienes dan sus primeros pasos.",
                    "por_defecto": True,
                },
                "estratega": {
                    "nombre": "Estratega Nocturno",
                    "precio": 350,
                    "color": "#CE93D8",
                    "descripcion": "Domina cada jugada a cualquier hora.",
                    "por_defecto": True,
                },
                "leyenda": {
                    "nombre": "Leyenda del Servidor",
                    "precio": 1200,
                    "color": "#FFD54F",
                    "descripcion": "Solo para la élite de la comunidad.",
                    "por_defecto": True,
                },
            },
        },
        "logros": {
            "primer_paso": {
                "nombre": "Primer Paso",
                "emoji": "🌟",
                "descripcion": "Consultaste tu perfil por primera vez.",
            },
            "retador": {
                "nombre": "Alma de Retador",
                "emoji": "⚔️",
                "descripcion": "Enviaste o aceptaste un reto asíncrono.",
            },
            "coleccionista": {
                "nombre": "Coleccionista",
                "emoji": "🛒",
                "descripcion": "Compraste tu primer marco o título.",
            },
        },
        "retos": {},
        "config": {
            "recompensa_diaria": 200,
            "moneda": "🦊 Coins",
        },
    }


def _slug(texto: str) -> str:
    limpio = "".join(c.lower() if c.isalnum() else "_" for c in texto.strip())
    while "__" in limpio:
        limpio = limpio.replace("__", "_")
    return limpio.strip("_")[:32] or f"item_{uuid.uuid4().hex[:6]}"


def _hex_a_rgba(color_hex: str, alpha: int = 255) -> tuple[int, int, int, int]:
    s = (color_hex or "").strip().lstrip("#")
    if len(s) == 3:
        s = "".join(ch * 2 for ch in s)
    if len(s) != 6:
        return (0, 229, 255, alpha)
    try:
        return (int(s[0:2], 16), int(s[2:4], 16), int(s[4:6], 16), alpha)
    except ValueError:
        return (0, 229, 255, alpha)


class DataStore:
    def __init__(self, ruta: Path):
        self.ruta = ruta
        self.data: dict[str, Any] = _datos_por_defecto()
        self.cargar()

    def cargar(self) -> None:
        if not self.ruta.exists():
            self.guardar()
            return
        try:
            leido = json.loads(self.ruta.read_text(encoding="utf-8"))
            if isinstance(leido, dict):
                base = _datos_por_defecto()
                for k, v in leido.items():
                    base[k] = v
                base.setdefault("tienda", {}).setdefault("marcos", {})
                base.setdefault("tienda", {}).setdefault("titulos", {})
                base.setdefault("logros", {})
                base.setdefault("retos", {})
                base.setdefault("usuarios", {})
                base.setdefault("config", _datos_por_defecto()["config"])
                self.data = base
        except Exception as exc:
            print(f"[WARN] Error leyendo {self.ruta}: {exc}. Usando copia limpia.")
            self.data = _datos_por_defecto()

    def guardar(self) -> None:
        contenido = json.dumps(self.data, ensure_ascii=False, indent=2)
        fd, tmp_name = tempfile.mkstemp(dir=str(self.ruta.parent), suffix=".tmp")
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                f.write(contenido)
            os.replace(tmp_name, self.ruta)
        except Exception:
            if os.path.exists(tmp_name):
                os.remove(tmp_name)
            raise

    def usuario(self, user_id: int) -> dict[str, Any]:
        uid = str(user_id)
        if uid not in self.data["usuarios"]:
            self.data["usuarios"][uid] = {
                "dinero": 500,
                "xp": 0,
                "nivel": 1,
                "victorias": 0,
                "derrotas": 0,
                "logros": [],
                "marcos": [],
                "titulos": [],
                "marco_activo": None,
                "titulo_activo": None,
                "ultimo_diario": None,
                "biografia": "Listo para jugar a cualquier hora.",
            }
            self.guardar()
        return self.data["usuarios"][uid]

    def otorgar_logro(self, user_id: int, logro_id: str) -> bool:
        if logro_id not in self.data["logros"]:
            return False
        u = self.usuario(user_id)
        if logro_id in u["logros"]:
            return False
        u["logros"].append(logro_id)
        self.guardar()
        return True

    def agregar_xp(self, user_id: int, cantidad: int) -> bool:
        u = self.usuario(user_id)
        u["xp"] += max(0, cantidad)
        subio = False
        while u["xp"] >= u["nivel"] * 250:
            u["xp"] -= u["nivel"] * 250
            u["nivel"] += 1
            subio = True
        self.guardar()
        return subio


DB = DataStore(DATA_PATH)


# ==============================================================================
# GENERADOR GRÁFICO DEL PERFIL (PILLOW)
# ==============================================================================

def _cargar_fuente(tam: int, bold: bool = False) -> ImageFont.ImageFont:
    candidatos = (
        [
            "DejaVuSans-Bold.ttf",
            "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
            "C:/Windows/Fonts/arialbd.ttf",
            "C:/Windows/Fonts/segoeuib.ttf",
            "/System/Library/Fonts/Supplemental/Arial Bold.ttf",
        ]
        if bold
        else [
            "DejaVuSans.ttf",
            "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
            "C:/Windows/Fonts/arial.ttf",
            "C:/Windows/Fonts/segoeui.ttf",
            "/System/Library/Fonts/Supplemental/Arial.ttf",
        ]
    )
    for ruta in candidatos:
        try:
            return ImageFont.truetype(ruta, tam)
        except Exception:
            continue
    return ImageFont.load_default()


def _crear_fondo_degradado(ancho: int, alto: int, c1: tuple[int, int, int], c2: tuple[int, int, int]) -> Image.Image:
    base = Image.new("RGBA", (ancho, alto))
    draw = ImageDraw.Draw(base)
    for y in range(alto):
        t = y / max(1, alto - 1)
        r = int(c1[0] * (1 - t) + c2[0] * t)
        g = int(c1[1] * (1 - t) + c2[1] * t)
        b = int(c1[2] * (1 - t) + c2[2] * t)
        draw.line([(0, y), (ancho, y)], fill=(r, g, b, 255))
    return base


async def _descargar_avatar(url: str) -> Optional[Image.Image]:
    try:
        timeout = aiohttp.ClientTimeout(total=8)
        async with aiohttp.ClientSession(timeout=timeout) as session:
            async with session.get(url) as resp:
                if resp.status == 200:
                    raw = await resp.read()
                    return Image.open(io.BytesIO(raw)).convert("RGBA")
    except Exception:
        return None
    return None


def _dibujar_estrellas_decorativas(draw: ImageDraw.ImageDraw, ancho: int, alto: int, semilla: int) -> None:
    rng = random.Random(semilla)
    for _ in range(42):
        x = rng.randint(15, ancho - 15)
        y = rng.randint(15, alto - 15)
        radio = rng.choice([1, 1, 2, 2, 3])
        alpha = rng.randint(45, 130)
        draw.ellipse((x - radio, y - radio, x + radio, y + radio), fill=(255, 255, 255, alpha))


def _renderizar_tarjeta_perfil(
    member: discord.Member,
    avatar_img: Optional[Image.Image],
    datos_u: dict[str, Any],
) -> io.BytesIO:
    W, H = 980, 440

    marco_id = datos_u.get("marco_activo")
    marco_info = DB.data["tienda"]["marcos"].get(marco_id) if marco_id else None
    if marco_info:
        c1 = _hex_a_rgba(marco_info.get("color1", "#00E5FF"))
        c2 = _hex_a_rgba(marco_info.get("color2", "#0055FF"))
    else:
        c1 = (88, 101, 242, 255)
        c2 = (235, 69, 158, 255)

    # Fondo con degradado oscuro y detalles geométricos
    img = _crear_fondo_degradado(W, H, (16, 18, 34), (29, 22, 48))

    # Brillo ambiental suave en las esquinas
    glow = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    gdraw = ImageDraw.Draw(glow)
    gdraw.ellipse((-120, -140, 420, 360), fill=(c1[0], c1[1], c1[2], 70))
    gdraw.ellipse((620, 120, 1140, 560), fill=(c2[0], c2[1], c2[2], 65))
    glow = glow.filter(ImageFilter.GaussianBlur(70))
    img = Image.alpha_composite(img, glow)

    draw = ImageDraw.Draw(img)
    _dibujar_estrellas_decorativas(draw, W, H, member.id)

    # Tarjeta interior estilo glassmorphism
    draw.rounded_rectangle(
        (24, 24, W - 24, H - 24),
        radius=28,
        fill=(22, 25, 42, 215),
        outline=(c1[0], c1[1], c1[2], 180),
        width=3,
    )

    # Franja decorativa superior
    draw.rounded_rectangle((28, 28, W - 28, 122), radius=24, fill=(36, 40, 68, 185))
    draw.line((28, 122, W - 28, 122), fill=(c2[0], c2[1], c2[2], 180), width=2)

    # Fuentes
    f_nombre = _cargar_fuente(36, bold=True)
    f_titulo = _cargar_fuente(20, bold=True)
    f_label = _cargar_fuente(17, bold=False)
    f_valor = _cargar_fuente(24, bold=True)
    f_chip = _cargar_fuente(16, bold=True)

    # Avatar circular con anillo de marco
    av_size = 168
    av_x, av_y = 58, 76
    ring_pad = 9
    draw.ellipse(
        (av_x - ring_pad, av_y - ring_pad, av_x + av_size + ring_pad, av_y + av_size + ring_pad),
        fill=c1,
        outline=c2,
        width=5,
    )

    if avatar_img is None:
        avatar_img = Image.new("RGBA", (av_size, av_size), (88, 101, 242, 255))
    av_resized = avatar_img.resize((av_size, av_size), Image.Resampling.LANCZOS)
    mask = Image.new("L", (av_size, av_size), 0)
    ImageDraw.Draw(mask).ellipse((0, 0, av_size, av_size), fill=255)
    img.paste(av_resized, (av_x, av_y), mask)

    # Indicador de estado en línea / ausente / ocupado / desconectado
    estado_raw = str(member.status) if hasattr(member, "status") else "offline"
    color_estado = COLORES_ESTADO.get(estado_raw, COLORES_ESTADO["offline"])
    texto_estado = ETIQUETAS_ESTADO.get(estado_raw, "Desconectado")
    dot_r = 20
    dot_cx = av_x + av_size - 16
    dot_cy = av_y + av_size - 16
    draw.ellipse(
        (dot_cx - dot_r - 4, dot_cy - dot_r - 4, dot_cx + dot_r + 4, dot_cy + dot_r + 4),
        fill=(22, 25, 42, 255),
    )
    draw.ellipse(
        (dot_cx - dot_r, dot_cy - dot_r, dot_cx + dot_r, dot_cy + dot_r),
        fill=color_estado,
    )

    # Nombre y estado textual
    tx = 258
    nombre_mostrado = member.display_name
    if len(nombre_mostrado) > 22:
        nombre_mostrado = nombre_mostrado[:21] + "…"
    draw.text((tx, 46), nombre_mostrado, font=f_nombre, fill=(255, 255, 255, 255))

    # Pill de estado
    estado_w = int(draw.textlength(texto_estado, font=f_chip)) + 34
    draw.rounded_rectangle((W - 52 - estado_w, 50, W - 52, 84), radius=17, fill=(14, 16, 28, 220), outline=color_estado, width=2)
    draw.ellipse((W - 52 - estado_w + 11, 61, W - 52 - estado_w + 23, 73), fill=color_estado)
    draw.text((W - 52 - estado_w + 30, 58), texto_estado, font=f_chip, fill=(240, 240, 245, 255))

    # Título equipado
    titulo_id = datos_u.get("titulo_activo")
    titulo_info = DB.data["tienda"]["titulos"].get(titulo_id) if titulo_id else None
    if titulo_info:
        titulo_txt = f"✦ {titulo_info['nombre']}"
        titulo_col = _hex_a_rgba(titulo_info.get("color", "#FFD54F"))
    else:
        titulo_txt = "✦ Aventurero de Foxy"
        titulo_col = (180, 190, 220, 255)
    draw.text((tx, 90), titulo_txt, font=f_titulo, fill=titulo_col)

    # Rol principal del servidor
    top_role = member.top_role if member.top_role and member.top_role.name != "@everyone" else None
    rol_nombre = top_role.name if top_role else "Miembro"
    rol_color = (top_role.color.r, top_role.color.g, top_role.color.b, 255) if (top_role and top_role.color.value) else (150, 165, 210, 255)
    chip_w = min(280, int(draw.textlength(f"ROL: {rol_nombre}", font=f_chip)) + 28)
    draw.rounded_rectangle((tx, 142, tx + chip_w, 174), radius=12, fill=(38, 42, 66, 230), outline=rol_color, width=2)
    draw.text((tx + 14, 149), f"ROL: {rol_nombre[:22]}", font=f_chip, fill=(245, 245, 255, 255))

    # Marco equipado badge
    marco_txt = f"MARCO: {marco_info['nombre']}" if marco_info else "MARCO: Clásico"
    mw = min(290, int(draw.textlength(marco_txt, font=f_chip)) + 28)
    draw.rounded_rectangle((tx + chip_w + 14, 142, tx + chip_w + 14 + mw, 174), radius=12, fill=(38, 42, 66, 230), outline=c1, width=2)
    draw.text((tx + chip_w + 28, 149), marco_txt[:26], font=f_chip, fill=(235, 245, 255, 255))

    # Cuadros de estadísticas: Dinero, Nivel, Victorias/Derrotas
    moneda = DB.data["config"].get("moneda", "Coins")
    stats = [
        ("DINERO", f"{datos_u.get('dinero', 0):,} {moneda}", (255, 215, 90, 255)),
        ("NIVEL", f"Nv. {datos_u.get('nivel', 1)}", (120, 220, 255, 255)),
        ("RÉCORD", f"{datos_u.get('victorias', 0)}V - {datos_u.get('derrotas', 0)}D", (140, 245, 170, 255)),
    ]
    box_w = 212
    box_h = 84
    bx = tx
    by = 194
    for label, valor, col in stats:
        draw.rounded_rectangle((bx, by, bx + box_w, by + box_h), radius=16, fill=(14, 17, 30, 220), outline=(65, 72, 110, 200), width=2)
        draw.text((bx + 16, by + 13), label, font=f_label, fill=(165, 175, 205, 255))
        draw.text((bx + 16, by + 40), valor[:16], font=f_valor, fill=col)
        bx += box_w + 14

    # Barra de XP
    xp_actual = datos_u.get("xp", 0)
    xp_meta = max(1, datos_u.get("nivel", 1) * 250)
    pct = min(1.0, xp_actual / xp_meta)
    bar_x1, bar_y1, bar_x2, bar_y2 = tx, 298, W - 56, 326
    draw.rounded_rectangle((bar_x1, bar_y1, bar_x2, bar_y2), radius=14, fill=(12, 14, 24, 240), outline=(70, 78, 120, 200), width=2)
    fill_w = max(28, int((bar_x2 - bar_x1) * pct)) if pct > 0 else 0
    if fill_w > 0:
        draw.rounded_rectangle((bar_x1, bar_y1, bar_x1 + fill_w, bar_y2), radius=14, fill=c1)
    draw.text((bar_x1 + 14, bar_y1 + 5), f"XP: {xp_actual} / {xp_meta} ({int(pct * 100)}%)", font=f_chip, fill=(255, 255, 255, 255))

    # Sección inferior: Logros obtenidos
    logros_u = datos_u.get("logros", [])
    draw.text((58, 348), f"LOGROS DESBLOQUEADOS ({len(logros_u)}/{len(DB.data['logros'])})", font=f_label, fill=(180, 190, 220, 255))
    lx = 58
    if not logros_u:
        draw.text((58, 376), "Aún no tienes logros. ¡Usa el bot y reta a otros jugadores!", font=f_chip, fill=(135, 145, 175, 255))
    else:
        for lid in logros_u[:5]:
            linfo = DB.data["logros"].get(lid)
            if not linfo:
                continue
            badge = f"{linfo.get('emoji', '🏆')} {linfo['nombre'][:15]}"
            bw = int(draw.textlength(badge, font=f_chip)) + 24
            if lx + bw > W - 50:
                break
            draw.rounded_rectangle((lx, 373, lx + bw, 405), radius=12, fill=(42, 36, 72, 235), outline=c2, width=2)
            draw.text((lx + 12, 380), badge, font=f_chip, fill=(255, 245, 220, 255))
            lx += bw + 10

    salida = io.BytesIO()
    img.save(salida, format="PNG")
    salida.seek(0)
    return salida


# ==============================================================================
# VISTAS INTERACTIVAS: RETOS ASÍNCRONOS SIN LÍMITE DE TIEMPO
# ==============================================================================

class VistaAceptarReto(discord.ui.View):
    def __init__(self, reto_id: str):
        super().__init__(timeout=None)
        self.reto_id = reto_id

    @discord.ui.button(label="Aceptar reto", style=discord.ButtonStyle.success, emoji="⚔️")
    async def aceptar(self, interaction: discord.Interaction, button: discord.ui.Button):
        reto = DB.data["retos"].get(self.reto_id)
        if not reto:
            await interaction.response.send_message("Este reto ya no existe.", ephemeral=True)
            return
        if str(interaction.user.id) != str(reto["objetivo_id"]):
            await interaction.response.send_message("Solo el jugador retado puede aceptar este duelo.", ephemeral=True)
            return
        if reto["estado"] != "pendiente":
            await interaction.response.send_message(f"Este reto ya está en estado: **{reto['estado']}**.", ephemeral=True)
            return

        reto["estado"] = "activo"
        reto["aceptado_en"] = datetime.now(timezone.utc).isoformat()
        DB.otorgar_logro(interaction.user.id, "retador")
        DB.guardar()

        embed = discord.Embed(
            title=f"⚔️ ¡Reto aceptado: {reto['juego_nombre']}!",
            description=(
                f"<@{reto['retador_id']}> vs <@{reto['objetivo_id']}>\n"
                "🕒 **Modo sin límite de tiempo** (pueden jugar a su ritmo desde cualquier zona horaria).\n"
                f"🆔 ID de partida: `{self.reto_id}`"
            ),
            color=discord.Color.green(),
        )
        for child in self.children:
            child.disabled = True
        await interaction.response.edit_message(embed=embed, view=self)

    @discord.ui.button(label="Rechazar", style=discord.ButtonStyle.danger, emoji="✖️")
    async def rechazar(self, interaction: discord.Interaction, button: discord.ui.Button):
        reto = DB.data["retos"].get(self.reto_id)
        if not reto:
            await interaction.response.send_message("Este reto ya no existe.", ephemeral=True)
            return
        if str(interaction.user.id) not in (str(reto["objetivo_id"]), str(reto["retador_id"])):
            await interaction.response.send_message("No participas en este reto.", ephemeral=True)
            return
        reto["estado"] = "rechazado"
        DB.guardar()
        for child in self.children:
            child.disabled = True
        await interaction.response.edit_message(
            content=f"❌ Reto `{self.reto_id}` cancelado por {interaction.user.mention}.",
            embed=None,
            view=self,
        )


class SelectJuegoReto(discord.ui.Select):
    def __init__(self, objetivo_id: int, retador_id: int):
        self.objetivo_id = objetivo_id
        self.retador_id = retador_id
        opciones = [
            discord.SelectOption(label=nombre, value=clave, description=desc, emoji="🎮")
            for clave, nombre, desc in JUEGOS_DISPONIBLES
        ]
        super().__init__(
            placeholder="Elige un juego para retar (sin límite de tiempo)...",
            min_values=1,
            max_values=1,
            options=opciones,
        )

    async def callback(self, interaction: discord.Interaction):
        if interaction.user.id != self.retador_id:
            await interaction.response.send_message("Solo quien abrió el menú puede elegir el juego.", ephemeral=True)
            return
        juego_clave = self.values[0]
        juego_nombre = next((n for k, n, _ in JUEGOS_DISPONIBLES if k == juego_clave), juego_clave)
        reto_id = uuid.uuid4().hex[:8]
        DB.data["retos"][reto_id] = {
            "id": reto_id,
            "retador_id": str(self.retador_id),
            "objetivo_id": str(self.objetivo_id),
            "juego": juego_clave,
            "juego_nombre": juego_nombre,
            "estado": "pendiente",
            "creado_en": datetime.now(timezone.utc).isoformat(),
            "sin_tiempo": True,
        }
        DB.otorgar_logro(self.retador_id, "retador")
        DB.guardar()

        embed = discord.Embed(
            title=f"🎮 ¡Nuevo reto de {juego_nombre}!",
            description=(
                f"{interaction.user.mention} ha retado a <@{self.objetivo_id}>.\n"
                "🕒 **Sin límite de tiempo** (asíncrono para distintas zonas horarias).\n"
                f"🆔 Partida: `{reto_id}`"
            ),
            color=discord.Color.blurple(),
        )
        await interaction.response.send_message(
            content=f"<@{self.objetivo_id}>",
            embed=embed,
            view=VistaAceptarReto(reto_id),
        )


class VistaElegirJuego(discord.ui.View):
    def __init__(self, objetivo_id: int, retador_id: int):
        super().__init__(timeout=None)
        self.add_item(SelectJuegoReto(objetivo_id, retador_id))


class VistaPerfil(discord.ui.View):
    def __init__(self, objetivo_id: int):
        super().__init__(timeout=None)
        self.objetivo_id = objetivo_id

    @discord.ui.button(label="Retar a este jugador", style=discord.ButtonStyle.primary, emoji="⚔️")
    async def retar(self, interaction: discord.Interaction, button: discord.ui.Button):
        if interaction.user.id == self.objetivo_id:
            await interaction.response.send_message("No puedes retarte a ti mismo.", ephemeral=True)
            return
        await interaction.response.send_message(
            f"Elige el juego para retar a <@{self.objetivo_id}> (sin límite de tiempo):",
            view=VistaElegirJuego(self.objetivo_id, interaction.user.id),
            ephemeral=True,
        )


# ==============================================================================
# INICIALIZACIÓN DEL BOT
# ==============================================================================

intents = discord.Intents.default()
intents.message_content = True
intents.members = True
intents.presences = True

bot = commands.Bot(command_prefix="!", intents=intents)


def _es_admin(interaction: discord.Interaction) -> bool:
    if interaction.user.id == interaction.guild.owner_id if interaction.guild else False:
        return True
    perms = getattr(interaction.user, "guild_permissions", None)
    return bool(perms and perms.administrator)


@bot.event
async def on_ready():
    print(f"FoxyBot conectado como {bot.user} (ID: {bot.user.id})")
    try:
        synced = await bot.tree.sync()
        print(f"Comandos slash sincronizados: {len(synced)}")
    except Exception as exc:
        print(f"[WARN] No se pudieron sincronizar los comandos slash: {exc}")


# ==============================================================================
# COMANDOS DE PERFIL Y ECONOMÍA
# ==============================================================================

@bot.tree.command(name="perfil", description="Muestra la tarjeta visual del perfil de un jugador con botón de reto.")
@app_commands.describe(usuario="Jugador a consultar (opcional).")
async def cmd_perfil(interaction: discord.Interaction, usuario: Optional[discord.Member] = None):
    await interaction.response.defer()
    objetivo = usuario or interaction.user
    if not isinstance(objetivo, discord.Member) and interaction.guild:
        objetivo = interaction.guild.get_member(objetivo.id) or objetivo

    u = DB.usuario(objetivo.id)
    DB.otorgar_logro(objetivo.id, "primer_paso")
    avatar_img = await _descargar_avatar(str(objetivo.display_avatar.with_size(256).url))
    buffer = _renderizar_tarjeta_perfil(objetivo, avatar_img, u)
    archivo = discord.File(fp=buffer, filename="perfil_foxy.png")

    vista = VistaPerfil(objetivo.id)
    await interaction.followup.send(file=archivo, view=vista)


@bot.tree.command(name="diario", description="Reclama tu recompensa diaria de dinero y XP.")
async def cmd_diario(interaction: discord.Interaction):
    u = DB.usuario(interaction.user.id)
    hoy = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    if u.get("ultimo_diario") == hoy:
        await interaction.response.send_message("Ya reclamaste tu recompensa diaria hoy. ¡Vuelve mañana!", ephemeral=True)
        return
    recompensa = int(DB.data["config"].get("recompensa_diaria", 200))
    u["dinero"] += recompensa
    u["ultimo_diario"] = hoy
    subio = DB.agregar_xp(interaction.user.id, 60)
    moneda = DB.data["config"].get("moneda", "Coins")
    msg = f"Recibiste **{recompensa:,} {moneda}** y **60 XP**."
    if subio:
        msg += f" ¡Subiste al **Nivel {u['nivel']}**! 🎉"
    await interaction.response.send_message(msg)


# ==============================================================================
# TIENDA: VER, COMPRAR, EQUIPAR, AGREGAR Y BORRAR (ADMIN/OWNER)
# ==============================================================================

@bot.tree.command(name="tienda", description="Muestra los marcos y títulos disponibles.")
async def cmd_tienda(interaction: discord.Interaction):
    moneda = DB.data["config"].get("moneda", "Coins")
    marcos = DB.data["tienda"]["marcos"]
    titulos = DB.data["tienda"]["titulos"]

    embed = discord.Embed(title="🛒 Tienda de FoxyBot", color=discord.Color.gold())
    if marcos:
        txt_m = "\n".join(
            f"• `{mid}` — **{m['nombre']}** ({m['precio']:,} {moneda})\n  _{m.get('descripcion', '')}_"
            for mid, m in marcos.items()
        )
    else:
        txt_m = "_No hay marcos en la tienda._"
    embed.add_field(name="🖼️ Marcos de Perfil", value=txt_m[:1024], inline=False)

    if titulos:
        txt_t = "\n".join(
            f"• `{tid}` — **{t['nombre']}** ({t['precio']:,} {moneda})\n  _{t.get('descripcion', '')}_"
            for tid, t in titulos.items()
        )
    else:
        txt_t = "_No hay títulos en la tienda._"
    embed.add_field(name="✨ Títulos", value=txt_t[:1024], inline=False)
    await interaction.response.send_message(embed=embed)


@bot.tree.command(name="comprar", description="Compra y equipa un marco o título de la tienda.")
@app_commands.describe(tipo="marco o titulo", item_id="ID exacto que aparece en /tienda")
@app_commands.choices(tipo=[
    app_commands.Choice(name="Marco", value="marcos"),
    app_commands.Choice(name="Título", value="titulos"),
])
async def cmd_comprar(interaction: discord.Interaction, tipo: app_commands.Choice[str], item_id: str):
    cat = tipo.value
    item = DB.data["tienda"][cat].get(item_id)
    if not item:
        await interaction.response.send_message(f"No existe `{item_id}` en {tipo.name.lower()}s.", ephemeral=True)
        return
    u = DB.usuario(interaction.user.id)
    lista = u["marcos"] if cat == "marcos" else u["titulos"]
    if item_id in lista:
        if cat == "marcos":
            u["marco_activo"] = item_id
        else:
            u["titulo_activo"] = item_id
        DB.guardar()
        await interaction.response.send_message(f"Ya lo tenías. **{item['nombre']}** ha sido equipado.")
        return

    precio = int(item["precio"])
    if u["dinero"] < precio:
        await interaction.response.send_message("No tienes suficiente dinero para comprar esto.", ephemeral=True)
        return
    u["dinero"] -= precio
    lista.append(item_id)
    if cat == "marcos":
        u["marco_activo"] = item_id
    else:
        u["titulo_activo"] = item_id
    DB.otorgar_logro(interaction.user.id, "coleccionista")
    DB.guardar()
    await interaction.response.send_message(f"¡Compraste y equipaste **{item['nombre']}**!")


@bot.tree.command(name="tienda_agregar_marco", description="[Admin] Agrega un nuevo marco a la tienda.")
async def cmd_tienda_agregar_marco(
    interaction: discord.Interaction,
    nombre: str,
    precio: int,
    color1_hex: str,
    color2_hex: str,
    descripcion: str = "Marco personalizado.",
):
    if not _es_admin(interaction):
        await interaction.response.send_message("Solo administradores o el owner pueden usar este comando.", ephemeral=True)
        return
    mid = _slug(nombre)
    DB.data["tienda"]["marcos"][mid] = {
        "nombre": nombre,
        "precio": max(0, precio),
        "color1": color1_hex,
        "color2": color2_hex,
        "descripcion": descripcion,
        "por_defecto": False,
    }
    DB.guardar()
    await interaction.response.send_message(f"✅ Marco **{nombre}** agregado con ID `{mid}`.")


@bot.tree.command(name="tienda_agregar_titulo", description="[Admin] Agrega un nuevo título a la tienda.")
async def cmd_tienda_agregar_titulo(
    interaction: discord.Interaction,
    nombre: str,
    precio: int,
    color_hex: str = "#FFD54F",
    descripcion: str = "Título personalizado.",
):
    if not _es_admin(interaction):
        await interaction.response.send_message("Solo administradores o el owner pueden usar este comando.", ephemeral=True)
        return
    tid = _slug(nombre)
    DB.data["tienda"]["titulos"][tid] = {
        "nombre": nombre,
        "precio": max(0, precio),
        "color": color_hex,
        "descripcion": descripcion,
        "por_defecto": False,
    }
    DB.guardar()
    await interaction.response.send_message(f"✅ Título **{nombre}** agregado con ID `{tid}`.")


@bot.tree.command(name="tienda_borrar", description="[Admin] Borra cualquier marco o título (incluso los por defecto).")
@app_commands.choices(tipo=[
    app_commands.Choice(name="Marco", value="marcos"),
    app_commands.Choice(name="Título", value="titulos"),
])
async def cmd_tienda_borrar(interaction: discord.Interaction, tipo: app_commands.Choice[str], item_id: str):
    if not _es_admin(interaction):
        await interaction.response.send_message("Solo administradores o el owner pueden usar este comando.", ephemeral=True)
        return
    cat = tipo.value
    if item_id not in DB.data["tienda"][cat]:
        await interaction.response.send_message(f"No se encontró `{item_id}` en {cat}.", ephemeral=True)
        return
    borrado = DB.data["tienda"][cat].pop(item_id)
    for u in DB.data["usuarios"].values():
        if cat == "marcos" and u.get("marco_activo") == item_id:
            u["marco_activo"] = None
        if cat == "titulos" and u.get("titulo_activo") == item_id:
            u["titulo_activo"] = None
    DB.guardar()
    await interaction.response.send_message(f"🗑️ Eliminado **{borrado['nombre']}** (`{item_id}`) de la tienda.")


# ==============================================================================
# LOGROS ADMINISTRABLES (ADMIN / OWNER)
# ==============================================================================

@bot.tree.command(name="logros", description="Lista todos los logros disponibles en el servidor.")
async def cmd_logros(interaction: discord.Interaction):
    logros = DB.data["logros"]
    if not logros:
        await interaction.response.send_message("No hay logros configurados todavía.")
        return
    embed = discord.Embed(title="🏆 Logros del Servidor", color=discord.Color.purple())
    for lid, info in logros.items():
        embed.add_field(
            name=f"{info.get('emoji', '🏆')} {info['nombre']} (`{lid}`)",
            value=info.get("descripcion", "Sin descripción."),
            inline=False,
        )
    await interaction.response.send_message(embed=embed)


@bot.tree.command(name="logro_crear", description="[Admin] Crea un nuevo logro personalizado.")
async def cmd_logro_crear(interaction: discord.Interaction, nombre: str, descripcion: str, emoji: str = "🏆"):
    if not _es_admin(interaction):
        await interaction.response.send_message("Solo administradores o el owner pueden usar este comando.", ephemeral=True)
        return
    lid = _slug(nombre)
    DB.data["logros"][lid] = {"nombre": nombre, "descripcion": descripcion, "emoji": emoji}
    DB.guardar()
    await interaction.response.send_message(f"✅ Logro **{emoji} {nombre}** creado con ID `{lid}`.")


@bot.tree.command(name="logro_otorgar", description="[Admin] Otorga un logro a un usuario.")
async def cmd_logro_otorgar(interaction: discord.Interaction, usuario: discord.Member, logro_id: str):
    if not _es_admin(interaction):
        await interaction.response.send_message("Solo administradores o el owner pueden usar este comando.", ephemeral=True)
        return
    if logro_id not in DB.data["logros"]:
        await interaction.response.send_message(f"No existe el logro `{logro_id}`.", ephemeral=True)
        return
    if DB.otorgar_logro(usuario.id, logro_id):
        info = DB.data["logros"][logro_id]
        await interaction.response.send_message(f"🎉 {usuario.mention} recibió el logro **{info['emoji']} {info['nombre']}**.")
    else:
        await interaction.response.send_message(f"{usuario.mention} ya tenía ese logro.", ephemeral=True)


@bot.tree.command(name="logro_borrar", description="[Admin] Borra un logro del servidor.")
async def cmd_logro_borrar(interaction: discord.Interaction, logro_id: str):
    if not _es_admin(interaction):
        await interaction.response.send_message("Solo administradores o el owner pueden usar este comando.", ephemeral=True)
        return
    if logro_id not in DB.data["logros"]:
        await interaction.response.send_message(f"No existe el logro `{logro_id}`.", ephemeral=True)
        return
    borrado = DB.data["logros"].pop(logro_id)
    for u in DB.data["usuarios"].values():
        if logro_id in u.get("logros", []):
            u["logros"].remove(logro_id)
    DB.guardar()
    await interaction.response.send_message(f"🗑️ Logro **{borrado['nombre']}** eliminado.")


if __name__ == "__main__":
    if not TOKEN:
        raise SystemExit(
            "Falta la variable de entorno DISCORD_TOKEN. Configúrala antes de iniciar el bot."
        )
    bot.run(TOKEN)
