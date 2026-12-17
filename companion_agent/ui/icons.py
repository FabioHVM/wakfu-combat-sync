"""Resolução de assets (dev e PyInstaller), ícones de classe e ícone de bandeja."""

from __future__ import annotations

import sys
import tkinter as tk
import unicodedata
from functools import lru_cache
from pathlib import Path
from typing import Optional

from PIL import Image, ImageChops, ImageDraw, ImageFont, ImageOps, ImageTk

from .theme import COLORS, caminho_fonte_ttf, hex_para_rgb, registrar_app_user_model_id

_LANCZOS = getattr(Image, "Resampling", Image).LANCZOS

# Nomes exatos presentes em assets/icones/*.png
_SLUGS_CLASSES_VALIDOS = {
    "belefone",
    "cra",
    "ecaflip",
    "eliotrop",
    "eniripsa",
    "enutrof",
    "feca",
    "huppermago",
    "iop",
    "kilorf",
    "ladino",
    "osamodas",
    "pandawa",
    "sacrier",
    "sadida",
    "sram",
    "steamer",
    "xelor",
    "zobal",
}

_ALIASES_CLASSES = {
    "bellaphone": "belefone",
    "bellafone": "belefone",
    "bellerophone": "belefone",
    "eliotrope": "eliotrop",
    "huppermage": "huppermago",
    "ouginak": "kilorf",
    "rogue": "ladino",
    "roublard": "ladino",
    "sacrieur": "sacrier",
    "foggernaut": "steamer",
    "masqueraider": "zobal",
}


def _carregar_fonte_pil(tamanho: int, weight: str = "bold") -> ImageFont.ImageFont:
    caminho = caminho_fonte_ttf(weight)
    if caminho:
        try:
            return ImageFont.truetype(caminho, tamanho)
        except Exception:
            pass
    return ImageFont.load_default()


def resolver_diretorio_icones() -> Optional[Path]:
    """Localiza assets/icones em execução de desenvolvimento ou congelada (PyInstaller)."""
    candidatos: list[Path] = []
    if getattr(sys, "frozen", False):
        meipass = getattr(sys, "_MEIPASS", None)
        if meipass:
            candidatos.append(Path(meipass) / "assets" / "icones")
        candidatos.append(Path(sys.executable).resolve().parent / "assets" / "icones")

    aqui = Path(__file__).resolve()
    for idx in (2, 1):
        if len(aqui.parents) > idx:
            candidatos.append(aqui.parents[idx] / "assets" / "icones")
    candidatos.append(Path.cwd() / "assets" / "icones")

    for pasta in candidatos:
        if pasta.is_dir():
            return pasta
    return None


def obter_caminho_icone_app() -> Optional[Path]:
    """Retorna o caminho de iop.ico se disponível."""
    pasta = resolver_diretorio_icones()
    if not pasta:
        return None
    ico = pasta / "iop.ico"
    return ico if ico.is_file() else None


def aplicar_icone_janela(root: tk.Misc) -> None:
    """Aplica AppUserModelID, iconbitmap (.ico) e iconphoto (.png) na janela principal."""
    registrar_app_user_model_id()
    pasta = resolver_diretorio_icones()
    if not pasta:
        return

    ico = pasta / "iop.ico"
    if sys.platform == "win32" and ico.is_file():
        try:
            root.iconbitmap(default=str(ico))
        except Exception:
            pass

    png = pasta / "iop.png"
    if png.is_file():
        try:
            img = Image.open(png).convert("RGBA").resize((64, 64), _LANCZOS)
            photo = ImageTk.PhotoImage(img, master=root)
            root.iconphoto(True, photo)
            setattr(root, "_app_icon_photo_ref", photo)
        except Exception:
            pass


def normalizar_slug_classe(nome_classe: str) -> str:
    """Normaliza nome PT/EN/FR da classe para o nome base do PNG em assets/icones."""
    bruto = (nome_classe or "").strip().lower()
    sem_acento = "".join(
        ch for ch in unicodedata.normalize("NFKD", bruto) if not unicodedata.combining(ch)
    )
    limpo = "".join(ch for ch in sem_acento if ch.isalnum())
    limpo = _ALIASES_CLASSES.get(limpo, limpo)
    return limpo if limpo in _SLUGS_CLASSES_VALIDOS else ""


def _criar_gradiente_diagonal(tamanho: int, cor_a: str, cor_b: str) -> Image.Image:
    ra, ga, ba = hex_para_rgb(cor_a)
    rb, gb, bb = hex_para_rgb(cor_b)
    base = Image.new("RGBA", (tamanho, tamanho))
    pixels = base.load()
    denom = max(1, (tamanho - 1) * 2)
    for y in range(tamanho):
        for x in range(tamanho):
            t = (x + y) / denom
            pixels[x, y] = (
                round(ra + (rb - ra) * t),
                round(ga + (gb - ga) * t),
                round(ba + (bb - ba) * t),
                255,
            )
    return base


def _criar_mascara_forma(lado: int, formato: str, raio: int) -> Image.Image:
    mascara = Image.new("L", (lado, lado), 0)
    draw = ImageDraw.Draw(mascara)
    if formato == "circle":
        draw.ellipse((0, 0, lado - 1, lado - 1), fill=255)
    else:
        draw.rounded_rectangle((0, 0, lado - 1, lado - 1), radius=max(2, raio), fill=255)
    return mascara


@lru_cache(maxsize=64)
def carregar_avatar_classe_pil(
    nome_classe: str,
    tamanho: int = 50,
    com_anel: bool = True,
    cor_fundo: str = COLORS["bg_card"],
    formato: str = "squircle",
) -> Image.Image:
    """Renderiza avatar squircle ou circular com borda fina ouro->ciano e retrato 100% preenchido."""
    ss = 3 if tamanho <= 80 else 2
    s = tamanho * ss
    slug = normalizar_slug_classe(nome_classe)
    borda = max(2 * ss, round(s * 0.04)) if com_anel else 0
    raio_ext = s // 2 if formato == "circle" else round(s * 0.22)
    raio_int = s // 2 if formato == "circle" else max(4, raio_ext - borda)

    tela = Image.new("RGBA", (s, s), (0, 0, 0, 0))
    if com_anel:
        grad = _criar_gradiente_diagonal(s, COLORS["gold"], COLORS["cyan"])
        tela.paste(grad, (0, 0), _criar_mascara_forma(s, formato, raio_ext))

    lado_int = max(4, s - borda * 2)
    mascara_int = _criar_mascara_forma(lado_int, formato, raio_int)
    fundo_int = Image.new("RGBA", (lado_int, lado_int), (*hex_para_rgb(cor_fundo), 255))
    tela.paste(fundo_int, (borda, borda), mascara_int)

    pasta = resolver_diretorio_icones()
    arquivo_png = (pasta / f"{slug}.png") if (pasta and slug) else None

    if arquivo_png and arquivo_png.is_file():
        icone = Image.open(arquivo_png).convert("RGBA")
        bbox = icone.getbbox()
        if bbox:
            icone = icone.crop(bbox)
        retrato = ImageOps.fit(icone, (lado_int, lado_int), method=_LANCZOS, centering=(0.5, 0.5))
        r_ch, g_ch, b_ch, a_ch = retrato.split()
        retrato.putalpha(ImageChops.multiply(a_ch, mascara_int))
        camada = Image.new("RGBA", (s, s), (0, 0, 0, 0))
        camada.paste(retrato, (borda, borda))
        tela = Image.alpha_composite(tela, camada)
    else:
        sigla = (nome_classe or "?").strip()[:2].upper() or "?"
        fonte = _carregar_fonte_pil(max(12, round(lado_int * 0.42)), "bold")
        draw = ImageDraw.Draw(tela)
        bbox = draw.textbbox((0, 0), sigla, font=fonte)
        tw, th = bbox[2] - bbox[0], bbox[3] - bbox[1]
        tx = (s - tw) / 2 - bbox[0]
        ty = (s - th) / 2 - bbox[1]
        draw.text((tx, ty), sigla, font=fonte, fill=(*hex_para_rgb(COLORS["text_primary"]), 255))

    return tela.resize((tamanho, tamanho), _LANCZOS)


@lru_cache(maxsize=16)
def carregar_badge_marca_pil(tamanho: int = 30) -> Image.Image:
    """Marca quadrada arredondada TikTatics (gradiente ouro -> ciano com monograma TT)."""
    ss = 3
    s = tamanho * ss
    raio = round(s * 0.24)

    grad = _criar_gradiente_diagonal(s, COLORS["gold"], COLORS["cyan"])
    tela = Image.new("RGBA", (s, s), (0, 0, 0, 0))
    tela.paste(grad, (0, 0), _criar_mascara_forma(s, "squircle", raio))

    borda = max(2 * ss, round(s * 0.08))
    draw = ImageDraw.Draw(tela)
    draw.rounded_rectangle(
        (borda, borda, s - borda - 1, s - borda - 1),
        radius=max(2, raio - borda),
        fill=(*hex_para_rgb(COLORS["bg_navbar_start"]), 255),
    )

    fonte = _carregar_fonte_pil(max(12, round(s * 0.40)), "bold")
    texto = "TT"
    bbox = draw.textbbox((0, 0), texto, font=fonte)
    tw, th = bbox[2] - bbox[0], bbox[3] - bbox[1]
    tx = (s - tw) / 2 - bbox[0]
    ty = (s - th) / 2 - bbox[1]
    draw.text((tx, ty), texto, font=fonte, fill=(*hex_para_rgb(COLORS["text_primary"]), 255))

    return tela.resize((tamanho, tamanho), _LANCZOS)


def criar_icone_bandeja(estado: str = "idle", tamanho: int = 64) -> Image.Image:
    """Gera ícone dinâmico circular para o pystray com indicador colorido de status."""
    cores_estado = {
        "idle": COLORS["gold"],
        "watching": COLORS["cyan"],
        "syncing": COLORS["win"],
        "warning": COLORS["warn"],
        "error": COLORS["loss"],
    }
    cor_dot = cores_estado.get(estado, COLORS["gold"])
    img = carregar_avatar_classe_pil(
        "iop", tamanho=tamanho, com_anel=True, formato="circle"
    ).copy()

    ss = 2
    d_size = round(tamanho * 0.34)
    overlay = Image.new("RGBA", (d_size * ss, d_size * ss), (0, 0, 0, 0))
    draw = ImageDraw.Draw(overlay)
    m = d_size * ss - 1
    draw.ellipse((0, 0, m, m), fill=(*hex_para_rgb(COLORS["bg_canvas"]), 255))
    pad = max(2, round(d_size * ss * 0.16))
    draw.ellipse((pad, pad, m - pad, m - pad), fill=(*hex_para_rgb(cor_dot), 255))
    dot = overlay.resize((d_size, d_size), _LANCZOS)

    img.paste(dot, (tamanho - d_size, tamanho - d_size), dot)
    return img


def para_photoimage(imagem: Image.Image, master: Optional[tk.Misc] = None) -> ImageTk.PhotoImage:
    """Converte PIL.Image em ImageTk.PhotoImage mantendo compatibilidade com master."""
    return ImageTk.PhotoImage(imagem, master=master)
