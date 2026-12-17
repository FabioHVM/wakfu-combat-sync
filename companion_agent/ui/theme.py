"""Tokens visuais (espelho de estilo_app.css), tipografia e helpers de DPI/URL."""

from __future__ import annotations

import ctypes
import os
import sys
from pathlib import Path
from typing import Tuple
from urllib.parse import urlencode

# --- Identidade do aplicativo ---
APP_NAME = "WakfuCombatSync"
APP_USER_MODEL_ID = "TikTatics.WakfuCombatSync"
TIKTATICS_BASE_URL = "https://tiktatics.streamlit.app/"

# --- Paleta Oceanic Slate + Hextech Gold + Cyan (estilo_app.css) ---
COLORS = {
    "bg_canvas": "#010A13",
    "bg_navbar_start": "#071021",
    "bg_navbar_mid": "#0D1C38",
    "bg_card": "#091428",
    "bg_card_alt": "#0B1830",
    "bg_card_elevated": "#0F203E",
    "bg_input": "#060F1E",
    "border_subtle": "#1E293B",
    "border_strong": "#2D3B52",
    "border_gold": "#C8AA6E",
    "text_primary": "#F0E6D2",
    "text_secondary": "#94A3B8",
    "text_muted": "#64748B",
    "gold": "#C8AA6E",
    "gold_hover": "#E2C78E",
    "gold_btn_top": "#D4B475",
    "gold_btn_bottom": "#A68342",
    "cyan": "#0AC8B9",
    "cyan_dark": "#0891B2",
    "cyan_border": "#22D3EE",
    "win": "#3B82F6",
    "win_text": "#60A5FA",
    "win_surface": "#0D1D38",
    "loss": "#E84057",
    "loss_text": "#FB7185",
    "loss_surface": "#1E1426",
    "warn": "#F59E0B",
    "warn_text": "#FBBF24",
    "warn_surface": "#1E1A18",
    "success": "#10B981",
    "success_text": "#34D399",
    "neutral_surface": "#111A29",
    "text_on_accent": "#010A13",
}

# --- Raios e dimensões padrão ---
RADIUS_CARD = 12
RADIUS_CARD_INNER = 10
RADIUS_BUTTON = 6
RADIUS_INPUT = 6
RADIUS_BADGE = 999
ACCENT_BAR_WIDTH = 5

# --- Tipografia (centralizada para futura troca se necessário) ---
FONT_FAMILY = "Segoe UI" if sys.platform == "win32" else "Helvetica"
FONT_FAMILY_SEMIBOLD = "Segoe UI Semibold" if sys.platform == "win32" else FONT_FAMILY

_FONT_FILES = {
    "regular": ("segoeui.ttf", "arial.ttf"),
    "semibold": ("seguisb.ttf", "segoeuib.ttf", "arialbd.ttf"),
    "bold": ("segoeuib.ttf", "arialbd.ttf"),
}


def tk_font(size: int = 10, weight: str = "normal") -> tuple:
    """Retorna tupla de fonte compatível com Tkinter."""
    w = (weight or "normal").lower()
    if w == "semibold" and sys.platform == "win32":
        return (FONT_FAMILY_SEMIBOLD, size)
    if w in ("bold", "semibold"):
        return (FONT_FAMILY, size, "bold")
    return (FONT_FAMILY, size, "normal")


def caminho_fonte_ttf(weight: str = "regular") -> str | None:
    """Localiza o arquivo TTF nativo no Windows para renderização em Pillow."""
    candidatos = _FONT_FILES.get(weight.lower(), _FONT_FILES["regular"])
    pasta_fontes = Path(os.environ.get("WINDIR", r"C:\Windows")) / "Fonts"
    for nome in candidatos:
        alvo = pasta_fontes / nome
        if alvo.is_file():
            return str(alvo)
    return None


def ativar_dpi_awareness() -> None:
    """Ativa nitidez HiDPI no Windows antes de criar a janela Tk."""
    if sys.platform != "win32":
        return
    try:
        # Per-Monitor DPI Aware v1 (compatível com Win 8.1/10/11)
        ctypes.windll.shcore.SetProcessDpiAwareness(1)
    except Exception:
        try:
            ctypes.windll.user32.SetProcessDPIAware()
        except Exception:
            pass


def registrar_app_user_model_id(app_id: str = APP_USER_MODEL_ID) -> None:
    """Permite que a barra de tarefas do Windows exiba o ícone próprio do app."""
    if sys.platform != "win32":
        return
    try:
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(app_id)
    except Exception:
        pass


def construir_url_perfil(nome_personagem: str, servidor: str = "Ogrest") -> str:
    """Monta a URL exata do perfil no TikTatics (espaços como '+' e player em minúsculas)."""
    nome = " ".join((nome_personagem or "").strip().lower().split())
    srv = (servidor or "Ogrest").strip() or "Ogrest"
    if not nome:
        return TIKTATICS_BASE_URL
    return f"{TIKTATICS_BASE_URL}?{urlencode({'player': nome, 'server': srv})}"


def hex_para_rgb(cor: str) -> Tuple[int, int, int]:
    """Converte '#RRGGBB' para tupla RGB (0-255)."""
    c = cor.strip().lstrip("#")
    if len(c) == 3:
        c = "".join(ch * 2 for ch in c)
    return int(c[0:2], 16), int(c[2:4], 16), int(c[4:6], 16)


def interpolar_cor(cor_a: str, cor_b: str, t: float) -> str:
    """Interpola linearmente duas cores hexadecimais (t em [0, 1])."""
    t = max(0.0, min(1.0, t))
    ra, ga, ba = hex_para_rgb(cor_a)
    rb, gb, bb = hex_para_rgb(cor_b)
    r = round(ra + (rb - ra) * t)
    g = round(ga + (gb - ga) * t)
    b = round(ba + (bb - ba) * t)
    return f"#{r:02X}{g:02X}{b:02X}"
