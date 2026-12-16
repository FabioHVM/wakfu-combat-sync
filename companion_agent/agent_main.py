import ctypes
import math
import os
import socket
import sys
import threading
from typing import Any, Callable
import unicodedata
import webbrowser

if not getattr(sys, "frozen", False):
    raiz_projeto = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    if raiz_projeto not in sys.path:
        sys.path.insert(0, raiz_projeto)

import tkinter as tk
from tkinter import filedialog, messagebox
from PIL import Image, ImageDraw, ImageTk
import pystray

from api_client import MIN_NICKNAME_LEN, SupabaseAgentClient
from app_updater import APP_VERSION, verificar_atualizacao_github
from config.constants import SERVIDORES_DISPONIVEIS
from config.seasons import DEFAULT_SEASON_ID, obter_temporada
from log_watcher import (
    WakfuLogWatcher,
    localizar_log_wakfu,
    salvar_caminho_log,
)
from windows_startup import (
    definir_iniciar_com_windows,
    esta_iniciando_com_windows,
)

__all__ = [
    "PORTA_INSTANCIA_UNICA",
    "PillBadge",
    "RankedButton",
    "ResponsivePillFlow",
    "RoundedCard",
    "WakfuCompanionApp",
    "caminho_recurso",
    "criar_icone_bandeja",
    "exibir_aviso_instancia_unica",
    "notificar_instancia_existente",
    "tentar_iniciar_servidor_instancia",
]

PORTA_INSTANCIA_UNICA = 47631

# Paleta Competitiva Wakfu / TikTatics (Oceanic Slate + Cyan + Gold)
COR_BG = "#071019"
COR_HEADER = "#0A1522"
COR_CARD = "#0D1928"
COR_CARD_ALT = "#0B1726"
COR_SUBBOX = "#091320"
COR_BORDA = "#1B2E44"
COR_BORDA_ATIVA = "#2A4766"
COR_OURO = "#D4AF37"
COR_CIANO = "#12D6C5"
COR_AZUL_WR = "#3B82F6"
COR_VERMELHO_WR = "#EF4444"
COR_TEXTO = "#F1F5F9"
COR_SUBTEXTO = "#94A3B8"
COR_MUTED = "#64748B"

ARQUIVOS_ICONE_POR_CLASSE = {
    "belefone": "belefone",
    "cra": "cra",
    "ecaflip": "ecaflip",
    "eliotrope": "eliotrop",
    "eliotrop": "eliotrop",
    "eniripsa": "eniripsa",
    "enutrof": "enutrof",
    "feca": "feca",
    "huppermage": "huppermago",
    "huppermago": "huppermago",
    "iop": "iop",
    "ouginak": "kilorf",
    "kilorf": "kilorf",
    "roublard": "ladino",
    "ladino": "ladino",
    "osamodas": "osamodas",
    "pandawa": "pandawa",
    "sacrier": "sacrier",
    "sacrieur": "sacrier",
    "sadida": "sadida",
    "sram": "sram",
    "foggernaut": "steamer",
    "steamer": "steamer",
    "xelor": "xelor",
    "masqueraider": "zobal",
    "zobal": "zobal",
}


def _fmt_milhar(valor: int | float) -> str:
    return f"{int(round(float(valor))):,}".replace(",", ".")


def _normalizar_chave_classe(classe: Any) -> str:
    bruto = str(classe or "").strip().casefold()
    if not bruto:
        return ""
    sem_acentos = "".join(
        ch for ch in unicodedata.normalize("NFD", bruto)
        if unicodedata.category(ch) != "Mn"
    )
    return "".join(c for c in sem_acentos if c.isalnum())


def _obter_bg_pai(parent: tk.Widget, fallback: str = COR_BG) -> str:
    try:
        if "bg" in parent.keys():
            return str(parent.cget("bg"))
    except tk.TclError:
        pass
    return fallback


def _nome_temporada_atual() -> str:
    try:
        temp = obter_temporada(DEFAULT_SEASON_ID)
        if temp and getattr(temp, "name", None):
            return str(temp.name).upper()
    except Exception:
        pass
    return "TEMPORADA 0 (BETA)"


def _servidor_padrao() -> str:
    return SERVIDORES_DISPONIVEIS[0] if SERVIDORES_DISPONIVEIS else "Ogrest"


def _pontos_retangulo_arredondado(x1: float, y1: float, x2: float, y2: float, r: float, passos: int = 8) -> list[float]:
    """Gera vértices de um retângulo com cantos verdadeiramente circulares (sem arestas quadradas)."""
    largura = max(0.0, x2 - x1)
    altura = max(0.0, y2 - y1)
    raio = max(0.0, min(float(r), largura / 2.0, altura / 2.0))
    if raio <= 0.5:
        return [x1, y1, x2, y1, x2, y2, x1, y2]

    pontos: list[float] = []
    centros = (
        (x2 - raio, y1 + raio, -math.pi / 2.0, 0.0),          # Topo-direito
        (x2 - raio, y2 - raio, 0.0, math.pi / 2.0),           # Base-direito
        (x1 + raio, y2 - raio, math.pi / 2.0, math.pi),       # Base-esquerdo
        (x1 + raio, y1 + raio, math.pi, 1.5 * math.pi),       # Topo-esquerdo
    )
    for cx, cy, ang_ini, ang_fim in centros:
        for i in range(passos + 1):
            ang = ang_ini + (ang_fim - ang_ini) * (i / passos)
            pontos.append(cx + raio * math.cos(ang))
            pontos.append(cy + raio * math.sin(ang))
    return pontos


class RoundedCard(tk.Canvas):
    """Card responsivo com cantos arredondados suaves e altura/largura auto-ajustáveis ao conteúdo."""

    def __init__(
        self,
        parent: tk.Widget,
        *,
        bg_card: str = COR_CARD,
        border_color: str = COR_BORDA,
        accent_left: str | None = None,
        radius: int = 14,
        padx: int = 14,
        pady: int = 11,
        expand_inner: bool = False,
        fit_content: bool = False,
    ):
        super().__init__(parent, bg=_obter_bg_pai(parent, COR_BG), highlightthickness=0, bd=0, height=40)
        self._bg_card = bg_card
        self._border_color = border_color
        self._accent_left = accent_left
        self._radius = radius
        self._padx = padx
        self._pady = pady
        self._expand_inner = expand_inner
        self._fit_content = fit_content

        self.inner = tk.Frame(self, bg=bg_card)
        self._win_id = self.create_window(padx, pady, window=self.inner, anchor="nw")

        self.inner.bind("<Configure>", self._ao_mudar_conteudo)
        self.bind("<Configure>", self._redesenhar)

    def set_colors(self, *, border_color: str | None = None, accent_left: str | None = None):
        if border_color is not None:
            self._border_color = border_color
        if accent_left is not None:
            self._accent_left = accent_left
        self._redesenhar()

    def _ao_mudar_conteudo(self, _event=None):
        req_h = max(22, self.inner.winfo_reqheight() + (self._pady * 2))
        cfg: dict[str, Any] = {}
        if not self._expand_inner:
            cfg["height"] = req_h
        if self._fit_content:
            cfg["width"] = max(36, self.inner.winfo_reqwidth() + (self._padx * 2))
        if cfg:
            self.configure(**cfg)
        self._redesenhar()

    def _redesenhar(self, _event=None):
        w = self.winfo_width()
        h = self.winfo_height()
        if w <= 6 or h <= 6:
            return

        if not self._fit_content:
            largura_interna = max(10, w - (self._padx * 2))
            self.itemconfigure(self._win_id, width=largura_interna)
        if self._expand_inner:
            self.itemconfigure(self._win_id, height=max(10, h - (self._pady * 2)))

        self.delete("card_bg")
        pts = _pontos_retangulo_arredondado(1, 1, w - 2, h - 2, self._radius)
        self.create_polygon(
            pts,
            fill=self._bg_card,
            outline=self._border_color,
            width=1,
            tags="card_bg",
        )
        if self._accent_left:
            pts_accent = _pontos_retangulo_arredondado(
                3,
                max(8, self._radius // 2),
                6,
                max(12, h - max(8, self._radius // 2)),
                2,
                passos=4,
            )
            self.create_polygon(
                pts_accent,
                fill=self._accent_left,
                outline="",
                tags="card_bg",
            )
        self.tag_lower("card_bg")


class PillBadge(tk.Canvas):
    """Pílula arredondada estilo stadium para tags de conta, status e Elos sazonais."""

    def __init__(
        self,
        parent: tk.Widget,
        text: str,
        *,
        fg: str = COR_TEXTO,
        bg: str = "#102136",
        border: str = COR_BORDA_ATIVA,
        font: tuple = ("Segoe UI", 8, "bold"),
        padx: int = 10,
        pady: int = 3,
    ):
        super().__init__(parent, bg=_obter_bg_pai(parent, COR_CARD), highlightthickness=0, bd=0, height=24, width=60)
        self._text = text
        self._fg = fg
        self._bg_pill = bg
        self._border = border
        self._font = font
        self._padx = padx
        self._pady = pady

        self._text_id = self.create_text(
            0, 0, text=text, fill=fg, font=font, anchor="center", tags="pill_fg"
        )
        self._recalcular_dimensoes()
        self.bind("<Configure>", self._desenhar)

    def _recalcular_dimensoes(self):
        bbox = self.bbox(self._text_id)
        if bbox:
            tw = bbox[2] - bbox[0]
            th = bbox[3] - bbox[1]
        else:
            tw = max(30, len(self._text) * 6)
            th = 14
        w = tw + (self._padx * 2)
        h = th + (self._pady * 2)
        self.configure(width=w, height=h)
        self._desenhar()

    def _desenhar(self, _event=None):
        w = max(int(self.winfo_width()), int(self.cget("width") or 40))
        h = max(int(self.winfo_height()), int(self.cget("height") or 22))
        self.delete("pill_bg")
        pts = _pontos_retangulo_arredondado(1, 1, w - 2, h - 2, (h - 2) / 2.0)
        self.create_polygon(
            pts,
            fill=self._bg_pill,
            outline=self._border,
            width=1,
            tags="pill_bg",
        )
        self.coords(self._text_id, w / 2.0, h / 2.0)
        self.tag_lower("pill_bg")


class ResponsivePillFlow(tk.Frame):
    """Container fluido que quebra pílulas automaticamente em múltiplas linhas ao estreitar a janela."""

    def __init__(self, parent: tk.Widget, *, bg: str = COR_CARD, gap_x: int = 6, gap_y: int = 5):
        super().__init__(parent, bg=bg, height=26)
        self._gap_x = gap_x
        self._gap_y = gap_y
        self._items: list[tk.Widget] = []
        self.bind("<Configure>", self._organizar)

    def set_items(self, widgets: list[tk.Widget]):
        for antigo in self._items:
            if antigo.winfo_exists():
                antigo.destroy()
        self._items = list(widgets)
        self.after_idle(self._organizar)

    def _organizar(self, _event=None):
        largura_max = self.winfo_width()
        if largura_max <= 10:
            largura_max = 420

        if not self._items:
            self.configure(height=1)
            return

        x = 0
        y = 0
        altura_linha = 0

        for item in self._items:
            if not item.winfo_exists():
                continue
            w = max(item.winfo_reqwidth(), int(item.cget("width") or 40))
            h = max(item.winfo_reqheight(), int(item.cget("height") or 22))

            if x > 0 and (x + w) > largura_max:
                x = 0
                y += altura_linha + self._gap_y
                altura_linha = 0

            item.place(x=x, y=y)
            x += w + self._gap_x
            altura_linha = max(altura_linha, h)

        altura_total = max(24, y + altura_linha)
        if int(self.cget("height") or 0) != altura_total:
            self.configure(height=altura_total)


class RankedButton(tk.Canvas):
    """Botão arredondado estilo client competitivo com hover suave e suporte a estado desabilitado."""

    VARIANTS = {
        "primary": {
            "bg": "#12D6C5",
            "hover": "#2CE8D7",
            "fg": "#04121A",
            "border": "#67F7EA",
            "disabled_bg": "#12383A",
            "disabled_fg": "#5B888A",
            "disabled_border": "#1B4E52",
        },
        "gold": {
            "bg": "#1D1910",
            "hover": "#2E2716",
            "fg": "#E6C782",
            "border": "#9A7B3E",
            "disabled_bg": "#141416",
            "disabled_fg": "#6D6554",
            "disabled_border": "#4E432E",
        },
        "secondary": {
            "bg": "#101E30",
            "hover": "#182D47",
            "fg": "#E2E8F0",
            "border": "#263F5E",
            "disabled_bg": "#0B1422",
            "disabled_fg": "#475569",
            "disabled_border": "#172336",
        },
        "danger": {
            "bg": "#261118",
            "hover": "#3A1722",
            "fg": "#F87171",
            "border": "#752435",
            "disabled_bg": "#1A0D11",
            "disabled_fg": "#7C424D",
            "disabled_border": "#461923",
        },
    }

    def __init__(
        self,
        parent: tk.Widget,
        text: str,
        command: Callable[[], None],
        *,
        variant: str = "secondary",
        font: tuple = ("Segoe UI", 8, "bold"),
        pady: int = 6,
        padx: int = 12,
        radius: int = 11,
    ):
        self._palette = self.VARIANTS.get(variant, self.VARIANTS["secondary"])
        self._command = command
        self._state = "normal"
        self._hovered = False
        self._text = text
        self._font = font
        self._padx = padx
        self._pady = pady
        self._radius = radius

        super().__init__(
            parent, bg=_obter_bg_pai(parent, COR_CARD), highlightthickness=0, bd=0, height=28, width=80, cursor="hand2"
        )
        self._text_id = self.create_text(0, 0, text=text, fill=self._palette["fg"], font=font, anchor="center")
        self._recalcular_tamanho()

        self.bind("<Configure>", self._desenhar)
        self.bind("<Enter>", self._on_enter)
        self.bind("<Leave>", self._on_leave)
        self.bind("<ButtonRelease-1>", self._on_click)

    def _recalcular_tamanho(self):
        bbox = self.bbox(self._text_id)
        if bbox:
            tw = bbox[2] - bbox[0]
            th = bbox[3] - bbox[1]
        else:
            tw = max(44, len(self._text) * 7)
            th = 15
        super().configure(width=tw + (self._padx * 2), height=th + (self._pady * 2))
        self._desenhar()

    def _desenhar(self, _event=None):
        w = max(self.winfo_width(), int(self.cget("width") or 60))
        h = max(self.winfo_height(), int(self.cget("height") or 26))

        if self._state == "disabled":
            bg = self._palette["disabled_bg"]
            fg = self._palette["disabled_fg"]
            borda = self._palette["disabled_border"]
            cursor = "arrow"
        else:
            bg = self._palette["hover"] if self._hovered else self._palette["bg"]
            fg = self._palette["fg"]
            borda = self._palette["border"]
            cursor = "hand2"

        super().configure(cursor=cursor)
        self.delete("btn_bg")
        pts = _pontos_retangulo_arredondado(1, 1, w - 2, h - 2, min(self._radius, (h - 2) / 2.0))
        self.create_polygon(pts, fill=bg, outline=borda, width=1, tags="btn_bg")
        self.itemconfigure(self._text_id, text=self._text, fill=fg)
        self.coords(self._text_id, w / 2.0, h / 2.0)
        self.tag_lower("btn_bg")

    def _on_enter(self, _event=None):
        self._hovered = True
        self._desenhar()

    def _on_leave(self, _event=None):
        self._hovered = False
        self._desenhar()

    def _on_click(self, _event=None):
        if self._state != "disabled" and callable(self._command):
            self._command()

    def config(self, **kwargs):
        if not kwargs:
            return super().config()
        precisa_redesenhar = False
        if "state" in kwargs:
            self._state = kwargs.pop("state")
            precisa_redesenhar = True
        if "text" in kwargs:
            self._text = kwargs.pop("text")
            self.itemconfigure(self._text_id, text=self._text)
            self._recalcular_tamanho()
        if kwargs:
            super().config(**kwargs)
            if any(k != "cursor" for k in kwargs):
                precisa_redesenhar = True
        if precisa_redesenhar:
            self._desenhar()

    configure = config


def caminho_recurso(caminho_relativo: str) -> str:
    raiz = getattr(sys, "_MEIPASS", os.path.dirname(os.path.dirname(__file__)))
    return os.path.join(raiz, caminho_relativo)


def tentar_iniciar_servidor_instancia() -> socket.socket | None:
    servidor = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    if os.name != "nt":
        servidor.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    try:
        servidor.bind(("127.0.0.1", PORTA_INSTANCIA_UNICA))
        servidor.listen(5)
        return servidor
    except OSError:
        servidor.close()
        return None


def notificar_instancia_existente() -> bool:
    try:
        with socket.create_connection(("127.0.0.1", PORTA_INSTANCIA_UNICA), timeout=2.0) as cliente:
            cliente.sendall(b"SHOW")
        return True
    except OSError:
        return False


def exibir_aviso_instancia_unica() -> None:
    root_temp = tk.Tk()
    root_temp.withdraw()
    messagebox.showwarning(
        "Wakfu Combat Sync",
        "Já existe uma instância do Wakfu Combat Sync aberta.",
        parent=root_temp,
    )
    root_temp.destroy()


def _personagem_ativo(sessao: dict) -> dict | None:
    personagens = sessao.get("personagens")
    if not isinstance(personagens, list):
        return None
    validos = [
        p for p in personagens
        if isinstance(p, dict) and p.get("nome") and p.get("classe")
    ]
    if not validos:
        return None

    escolhido_manual = str(sessao.get("personagem_ativo_nome") or "").strip().casefold()
    if escolhido_manual:
        por_manual = next((
            p for p in validos
            if str(p.get("nome", "")).strip().casefold() == escolhido_manual
        ), None)
        if por_manual:
            return por_manual

    marcado_ativo = next((
        p for p in validos
        if any(p.get(chave) is True for chave in ("ativo", "active", "is_active"))
    ), None)
    if marcado_ativo:
        return marcado_ativo

    nickname = str(sessao.get("nickname_wakfu") or "").strip().casefold()
    correspondente = next((
        p for p in validos
        if str(p.get("nome", "")).strip().casefold() == nickname
    ), None)
    return correspondente or validos[0]


def _nome_personagem_principal(sessao: dict, fallback: str = "") -> str:
    personagem = _personagem_ativo(sessao)
    return str((personagem or {}).get("nome") or sessao.get("nickname_wakfu") or fallback).strip()


def _caminho_icone_personagem(sessao: dict) -> str | None:
    personagem = _personagem_ativo(sessao)
    if not personagem:
        return None

    classe = _normalizar_chave_classe(personagem.get("classe"))
    nome_icone = ARQUIVOS_ICONE_POR_CLASSE.get(classe)
    if not nome_icone:
        return None
    caminho = caminho_recurso(os.path.join("assets", "icones", f"{nome_icone}.png"))
    return caminho if os.path.isfile(caminho) else None


def _renderizar_avatar_arredondado(caminho_icone: str | None, tamanho: int = 58, cor_borda: str = COR_OURO) -> ImageTk.PhotoImage:
    """Renderiza retrato da classe com cantos arredondados e moldura iluminada anti-serrilhada."""
    escala = 4
    s = tamanho * escala
    raio = 13 * escala
    borda_px = 2 * escala

    canvas_img = Image.new("RGBA", (s, s), (0, 0, 0, 0))
    draw = ImageDraw.Draw(canvas_img)

    draw.rounded_rectangle((0, 0, s - 1, s - 1), radius=raio, fill="#08121E", outline=cor_borda, width=borda_px)

    icone_carregado = False
    if caminho_icone and os.path.isfile(caminho_icone):
        try:
            icone = Image.open(caminho_icone).convert("RGBA").resize(
                (s - borda_px * 2, s - borda_px * 2), Image.Resampling.LANCZOS
            )
            mascara = Image.new("L", icone.size, 0)
            ImageDraw.Draw(mascara).rounded_rectangle(
                (0, 0, icone.size[0] - 1, icone.size[1] - 1),
                radius=max(4, raio - borda_px),
                fill=255,
            )
            canvas_img.paste(icone, (borda_px, borda_px), mascara)
            draw.rounded_rectangle((0, 0, s - 1, s - 1), radius=raio, outline=cor_borda, width=borda_px)
            icone_carregado = True
        except OSError:
            pass

    if not icone_carregado:
        centro = s // 2
        raio_losango = int(s * 0.24)
        draw.polygon(
            [
                (centro, centro - raio_losango),
                (centro + raio_losango, centro),
                (centro, centro + raio_losango),
                (centro - raio_losango, centro),
            ],
            fill=(18, 214, 197, 65),
            outline=(212, 175, 55, 220),
            width=max(2, escala),
        )

    final = canvas_img.resize((tamanho, tamanho), Image.Resampling.LANCZOS)
    return ImageTk.PhotoImage(final)


def _renderizar_donut_hd(
    total_lutas: int,
    vitorias: int,
    derrotas: int,
    tamanho: int = 104,
) -> ImageTk.PhotoImage:
    """Renderiza gráfico donut anti-serrilhado em supersampling 4x."""
    escala = 4
    s = tamanho * escala
    img = Image.new("RGBA", (s, s), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)

    pad = 6 * escala
    bbox = (pad, pad, s - pad, s - pad)
    espessura = 15 * escala

    if total_lutas <= 0:
        draw.pieslice(bbox, start=0, end=360, fill="#1E293B")
    elif derrotas <= 0:
        draw.pieslice(bbox, start=0, end=360, fill=COR_AZUL_WR)
    elif vitorias <= 0:
        draw.pieslice(bbox, start=0, end=360, fill=COR_VERMELHO_WR)
    else:
        ang_v = (vitorias / total_lutas) * 360.0
        draw.pieslice(bbox, start=-90, end=-90 + ang_v, fill=COR_AZUL_WR)
        draw.pieslice(bbox, start=-90 + ang_v, end=270, fill=COR_VERMELHO_WR)

    inner_pad = pad + espessura
    draw.pieslice((inner_pad, inner_pad, s - inner_pad, s - inner_pad), start=0, end=360, fill=(0, 0, 0, 0))

    final = img.resize((tamanho, tamanho), Image.Resampling.LANCZOS)
    return ImageTk.PhotoImage(final)


def criar_icone_bandeja() -> Image.Image:
    caminho_icone = caminho_recurso(os.path.join("assets", "icones", "iop.png"))
    if os.path.isfile(caminho_icone):
        try:
            return Image.open(caminho_icone).convert("RGBA").resize((64, 64))
        except OSError:
            pass
    img = Image.new("RGBA", (64, 64), (10, 20, 40, 255))
    draw = ImageDraw.Draw(img)
    draw.ellipse((4, 4, 60, 60), outline=(212, 175, 55, 255), width=4)
    draw.polygon([(32, 12), (46, 32), (32, 52), (18, 32)], fill=(18, 214, 197, 255))
    return img


class WakfuCompanionApp:
    def __init__(self, ipc_socket: socket.socket | None = None, iniciar_minimizado: bool = False):
        self.ipc_socket = ipc_socket
        self.iniciar_minimizado = iniciar_minimizado
        self._aviso_instancia_aberto = False
        self.client = SupabaseAgentClient()
        self.personagens_cadastro: list[dict] = []
        self.watcher: WakfuLogWatcher | None = None
        self.watcher_thread: threading.Thread | None = None
        self.tray_icon: Any = None
        self.caminho_log = localizar_log_wakfu() or ""
        if self.caminho_log:
            salvar_caminho_log(self.caminho_log)
        self.partidas_rankeadas = 0
        self.partidas_sem_ranking = 0
        self.partidas_pvp = 0
        self._sync_personagens_em_andamento = False
        self._login_em_andamento = False
        self._cadastro_em_andamento = False
        self._busca_ankama_em_andamento = False
        self._status_after_id: str | None = None
        self._resumo_request_id = 0
        self._wakfu_detectado = False
        self._info_atualizacao: dict | None = None
        self._detalhes_tecnicos_abertos = False
        self._resumo_perfil: dict = {}
        self._donut_photo: ImageTk.PhotoImage | None = None
        self.icone_personagem: ImageTk.PhotoImage | None = None

        self.root = tk.Tk()
        self.root.title(f"Wakfu Combat Report — Sync Agent v{APP_VERSION}")
        self.root.geometry("760x510")
        self.root.minsize(580, 450)
        self.root.resizable(True, True)
        self.root.configure(bg=COR_BG)
        self.root.protocol("WM_DELETE_WINDOW", self.minimizar_para_bandeja)

        self.var_iniciar_windows = tk.BooleanVar(value=esta_iniciando_com_windows())

        self._iniciar_escuta_instancia()
        self._construir_interface()
        self._iniciar_bandeja()
        self._checar_atualizacoes_em_segundo_plano()

        if self.client.session_data:
            self._mostrar_tela_conectado()
            self._iniciar_monitoramento()
            self._renovar_sessao_em_segundo_plano()
            if self.iniciar_minimizado:
                self.root.withdraw()
        else:
            self._mostrar_tela_login()

    def _agendar_ui(self, callback: Callable[[], None], delay_ms: int = 0) -> str | None:
        try:
            return self.root.after(delay_ms, callback)
        except (RuntimeError, tk.TclError):
            return None

    def _cancelar_timer_status(self):
        if self._status_after_id:
            try:
                self.root.after_cancel(self._status_after_id)
            except (RuntimeError, tk.TclError):
                pass
            self._status_after_id = None

    def _formatar_texto_contador(self, pendentes: int = 0) -> str:
        return (
            f"PvM Rankeado: {self.partidas_rankeadas}  •  "
            f"Lutas Comuns: {self.partidas_sem_ranking}  •  "
            f"PvP: {self.partidas_pvp}  •  Fila: {pendentes}"
        )

    def _renovar_sessao_em_segundo_plano(self):
        def _worker():
            try:
                self.client.renovar_token()
            except Exception:
                return
            sessao = self.client.session_data or {}
            nome_char = _nome_personagem_principal(sessao)
            if nome_char:
                self._agendar_ui(lambda: self._carregar_resumo_em_segundo_plano(nome_char))

        threading.Thread(target=_worker, daemon=True).start()

    def _iniciar_escuta_instancia(self):
        if not self.ipc_socket:
            return

        def _escutar():
            while True:
                try:
                    conn, _ = self.ipc_socket.accept()
                except OSError:
                    break
                with conn:
                    try:
                        comando = conn.recv(64).strip()
                    except OSError:
                        comando = b""
                    if comando == b"SHOW":
                        self._agendar_ui(self._ativar_instancia_existente)

        threading.Thread(target=_escutar, daemon=True).start()

    def _trazer_janela_para_frente(self):
        self.root.deiconify()
        self.root.state("normal")
        self.root.lift()
        self.root.attributes("-topmost", True)
        self.root.focus_force()

        if os.name == "nt":
            try:
                hwnd = ctypes.windll.user32.GetParent(self.root.winfo_id()) or self.root.winfo_id()
                ctypes.windll.user32.ShowWindow(hwnd, 9)
                ctypes.windll.user32.SetForegroundWindow(hwnd)
            except Exception:
                pass

        self._agendar_ui(lambda: self.root.attributes("-topmost", False), delay_ms=250)

    def _ativar_instancia_existente(self):
        self._trazer_janela_para_frente()
        if self._aviso_instancia_aberto:
            return
        self._aviso_instancia_aberto = True
        try:
            messagebox.showinfo(
                "Wakfu Combat Sync",
                "Já existe uma instância do Wakfu Combat Sync aberta.",
                parent=self.root,
            )
        finally:
            self._aviso_instancia_aberto = False

    def _construir_interface(self):
        header = tk.Frame(self.root, bg=COR_HEADER)
        header.pack(fill="x")

        topo_inner = tk.Frame(header, bg=COR_HEADER, padx=16, pady=9)
        topo_inner.pack(fill="x")

        tk.Label(
            topo_inner,
            text="💠 WAKFU COMBAT SYNC",
            font=("Segoe UI", 11, "bold"),
            fg=COR_TEXTO,
            bg=COR_HEADER,
        ).pack(side="left")

        tk.Label(
            topo_inner,
            text="// COMPETITIVE",
            font=("Segoe UI", 9, "bold"),
            fg=COR_CIANO,
            bg=COR_HEADER,
        ).pack(side="left", padx=(6, 8))

        PillBadge(
            topo_inner,
            text=f"v{APP_VERSION}",
            fg=COR_CIANO,
            bg="#0D2534",
            border="#1B4D63",
            font=("Segoe UI", 8, "bold"),
            padx=8,
            pady=2,
        ).pack(side="left")

        PillBadge(
            topo_inner,
            text=_nome_temporada_atual(),
            fg=COR_OURO,
            bg="#1A1811",
            border="#6E5A28",
            font=("Segoe UI", 8, "bold"),
            padx=9,
            pady=2,
        ).pack(side="right")

        tk.Frame(header, bg=COR_BORDA, height=1).pack(fill="x")

        self.banner_update = tk.Frame(self.root, bg="#102E36", padx=14, pady=6)
        self.lbl_update = tk.Label(
            self.banner_update,
            text="",
            font=("Segoe UI", 8, "bold"),
            fg=COR_CIANO,
            bg="#102E36",
            anchor="w",
            justify="left",
        )
        self.lbl_update.pack(side="left", fill="x", expand=True)
        self.btn_update = RankedButton(
            self.banner_update,
            text="Baixar Atualização",
            variant="primary",
            font=("Segoe UI", 8, "bold"),
            pady=3,
            padx=10,
            command=self._abrir_link_atualizacao,
        )
        self.btn_update.pack(side="right", padx=(8, 0))

        self.container = tk.Frame(self.root, bg=COR_BG, padx=14, pady=10)
        self.container.pack(fill="both", expand=True)

    def _checar_atualizacoes_em_segundo_plano(self):
        def _worker():
            info = verificar_atualizacao_github()
            if info:
                self._agendar_ui(lambda: self._exibir_aviso_atualizacao(info))

        threading.Thread(target=_worker, daemon=True).start()

    def _exibir_aviso_atualizacao(self, info: dict):
        self._info_atualizacao = info
        texto = f"🆕 Nova versão v{info['versao']} disponível!"
        if info.get("resumo"):
            texto += f" — {info['resumo']}"
        self.lbl_update.config(text=texto)
        self.banner_update.pack(fill="x", before=self.container)

        if self.tray_icon:
            try:
                self.tray_icon.notify(
                    f"Versão v{info['versao']} disponível. Abra o painel para baixar.",
                    "Wakfu Combat Sync — Atualização",
                )
            except Exception:
                pass

    def _abrir_link_atualizacao(self):
        if self._info_atualizacao and self._info_atualizacao.get("url"):
            webbrowser.open(self._info_atualizacao["url"])

    def _limpar_container(self):
        self._cancelar_timer_status()
        for widget in self.container.winfo_children():
            widget.destroy()

    def _criar_campo_texto(self, parent: tk.Widget, rotulo: str, *, show: str = "", pad_bottom: int = 10) -> tk.Entry:
        tk.Label(
            parent, text=rotulo, font=("Segoe UI", 9, "bold"), fg=COR_TEXTO, bg=COR_CARD, anchor="w"
        ).pack(fill="x")
        campo_card = RoundedCard(parent, bg_card="#07111D", border_color=COR_BORDA_ATIVA, radius=10, padx=8, pady=4)
        campo_card.pack(fill="x", pady=(4, pad_bottom))
        entry = tk.Entry(
            campo_card.inner,
            show=show,
            font=("Segoe UI", 10),
            bg="#07111D",
            fg=COR_TEXTO,
            insertbackground=COR_CIANO,
            relief="flat",
            bd=2,
        )
        entry.pack(fill="x")
        return entry

    # ------------------------------------------------------------------
    # Telas de Login e Cadastro (Responsivas e Arredondadas)
    # ------------------------------------------------------------------

    def _mostrar_tela_login(self):
        self._limpar_container()
        self.root.geometry("480x450")

        wrapper = tk.Frame(self.container, bg=COR_BG)
        wrapper.pack(fill="both", expand=True)

        card = RoundedCard(wrapper, border_color=COR_BORDA_ATIVA, radius=16, padx=18, pady=16)
        card.pack(fill="x", pady=(6, 10))

        tk.Label(
            card.inner,
            text="ACESSO AO PAINEL RANKEADO",
            font=("Segoe UI", 10, "bold"),
            fg=COR_OURO,
            bg=COR_CARD,
            anchor="w",
        ).pack(fill="x", pady=(0, 12))

        self.entry_email = self._criar_campo_texto(card.inner, "E-mail da conta:", pad_bottom=10)
        self.entry_senha = self._criar_campo_texto(card.inner, "Senha:", show="*", pad_bottom=14)
        self.entry_email.bind("<Return>", lambda _e: self.entry_senha.focus_set())
        self.entry_senha.bind("<Return>", lambda _e: self._acao_login())

        self.btn_login = RankedButton(
            card.inner,
            text="🔐 Conectar e Iniciar Sync",
            variant="primary",
            font=("Segoe UI", 10, "bold"),
            pady=8,
            radius=14,
            command=self._acao_login,
        )
        self.btn_login.pack(fill="x")

        RankedButton(
            card.inner,
            text="✨ Criar Nova Conta TikTatics",
            variant="secondary",
            font=("Segoe UI", 9, "bold"),
            pady=6,
            radius=12,
            command=self._mostrar_tela_cadastro,
        ).pack(fill="x", pady=(8, 0))

        lbl_dica = tk.Label(
            wrapper,
            text="Use a mesma conta do painel web para acompanhar seu Elo PvM, histórico detalhado e ranking público.",
            font=("Segoe UI", 8),
            fg=COR_SUBTEXTO,
            bg=COR_BG,
            wraplength=420,
            justify="center",
        )
        lbl_dica.pack(fill="x", pady=(6, 0))
        wrapper.bind("<Configure>", lambda e: lbl_dica.config(wraplength=max(260, e.width - 30)))

    def _mostrar_tela_cadastro(self):
        self._limpar_container()
        self.root.geometry("480x590")
        self.personagens_cadastro = []
        servidor_oficial = _servidor_padrao()

        card = RoundedCard(self.container, border_color=COR_BORDA_ATIVA, radius=16, padx=18, pady=14)
        card.pack(fill="x")

        tk.Label(
            card.inner,
            text="CRIAR CONTA TIKTATICS",
            font=("Segoe UI", 10, "bold"),
            fg=COR_OURO,
            bg=COR_CARD,
            anchor="w",
        ).pack(fill="x", pady=(0, 8))

        self.entry_cadastro_nickname = self._criar_campo_texto(card.inner, "Nickname da conta (único):", pad_bottom=8)
        self.entry_cadastro_ankama = self._criar_campo_texto(card.inner, "Conta Ankama (obrigatório, ex. Nome#1234):", pad_bottom=6)

        self.btn_buscar_ankama = RankedButton(
            card.inner,
            text="🔎 Buscar personagens na Ankama",
            variant="gold",
            font=("Segoe UI", 8, "bold"),
            pady=5,
            radius=12,
            command=self._acao_buscar_personagens_cadastro,
        )
        self.btn_buscar_ankama.pack(fill="x", pady=(0, 4))

        self.label_cadastro_busca = tk.Label(
            card.inner,
            text="Busque seus personagens agora ou sincronize após conectar.",
            font=("Segoe UI", 8),
            fg=COR_SUBTEXTO,
            bg=COR_CARD,
            wraplength=400,
            justify="left",
        )
        self.label_cadastro_busca.pack(fill="x", pady=(0, 6))

        tk.Label(
            card.inner,
            text=f"Servidor Oficial: {servidor_oficial}",
            font=("Segoe UI", 8, "bold"),
            fg=COR_CIANO,
            bg=COR_CARD,
            anchor="w",
        ).pack(fill="x", pady=(0, 6))

        self.entry_cadastro_email = self._criar_campo_texto(card.inner, "E-mail:", pad_bottom=8)
        self.entry_cadastro_senha = self._criar_campo_texto(card.inner, "Senha (mínimo 6 caracteres):", show="*", pad_bottom=10)

        self.btn_criar_conta = RankedButton(
            card.inner,
            text="🚀 Criar Conta e Conectar",
            variant="primary",
            font=("Segoe UI", 9, "bold"),
            pady=7,
            radius=14,
            command=self._acao_cadastro,
        )
        self.btn_criar_conta.pack(fill="x")

        RankedButton(
            card.inner,
            text="← Voltar para Entrar",
            variant="secondary",
            font=("Segoe UI", 8, "bold"),
            pady=5,
            radius=12,
            command=self._mostrar_tela_login,
        ).pack(fill="x", pady=(6, 0))

    def _acao_cadastro(self):
        if self._cadastro_em_andamento:
            return

        nickname = self.entry_cadastro_nickname.get().strip()
        email = self.entry_cadastro_email.get().strip()
        senha = self.entry_cadastro_senha.get()
        ankama_tag = self.entry_cadastro_ankama.get().strip()
        servidor = _servidor_padrao()
        personagens_snapshot = list(self.personagens_cadastro)

        if not nickname or not email or not senha or not ankama_tag:
            messagebox.showwarning("Cadastro", "Preencha nickname, Conta Ankama, e-mail e senha.")
            return
        if len(nickname) < MIN_NICKNAME_LEN:
            messagebox.showwarning("Cadastro", f"O nickname deve ter pelo menos {MIN_NICKNAME_LEN} caracteres.")
            return
        if "#" not in ankama_tag:
            messagebox.showwarning("Cadastro", "Informe uma Conta Ankama válida no formato Conta#1234.")
            return
        if len(senha) < 6:
            messagebox.showwarning("Cadastro", "A senha deve ter pelo menos 6 caracteres.")
            return

        self._cadastro_em_andamento = True
        if hasattr(self, "btn_criar_conta") and self.btn_criar_conta.winfo_exists():
            self.btn_criar_conta.config(state="disabled", text="⏳ Verificando e criando conta...")

        def _worker():
            try:
                ok, mensagem = self.client.registrar_conta(
                    email, senha, nickname, servidor, ankama_tag, personagens_snapshot
                )
            except Exception as exc:
                ok, mensagem = False, f"Falha ao criar conta: {exc}"
            self._agendar_ui(lambda: self._finalizar_cadastro(ok, mensagem, email))

        threading.Thread(target=_worker, daemon=True).start()

    def _finalizar_cadastro(self, ok: bool, mensagem: str, email: str):
        self._cadastro_em_andamento = False
        if hasattr(self, "btn_criar_conta") and self.btn_criar_conta.winfo_exists():
            self.btn_criar_conta.config(state="normal", text="🚀 Criar Conta e Conectar")

        if not ok:
            messagebox.showerror("Não foi possível criar a conta", mensagem)
            return
        if self.client.session_data:
            self._mostrar_tela_conectado()
            self._iniciar_monitoramento()
            self._atualizar_labels_status(mensagem)
            return

        messagebox.showinfo("Cadastro criado", mensagem)
        self._mostrar_tela_login()
        if hasattr(self, "entry_email") and self.entry_email.winfo_exists():
            self.entry_email.insert(0, email)

    def _acao_buscar_personagens_cadastro(self):
        if self._busca_ankama_em_andamento:
            return

        ankama_tag = self.entry_cadastro_ankama.get().strip()
        if not ankama_tag or "#" not in ankama_tag:
            messagebox.showwarning("Conta Ankama", "Informe a tag no formato Nome#1234.")
            return

        self._busca_ankama_em_andamento = True
        if hasattr(self, "btn_buscar_ankama") and self.btn_buscar_ankama.winfo_exists():
            self.btn_buscar_ankama.config(state="disabled", text="⏳ Consultando Ankama...")
        if hasattr(self, "label_cadastro_busca") and self.label_cadastro_busca.winfo_exists():
            self.label_cadastro_busca.config(text="Consultando o perfil público da Ankama...", fg=COR_SUBTEXTO)

        def _worker():
            try:
                ok, mensagem, personagens = self.client.buscar_personagens_ankama(
                    ankama_tag, _servidor_padrao()
                )
            except Exception as exc:
                ok, mensagem, personagens = False, f"Falha na consulta: {exc}", []
            self._agendar_ui(lambda: self._finalizar_busca_personagens_cadastro(ok, mensagem, personagens))

        threading.Thread(target=_worker, daemon=True).start()

    def _finalizar_busca_personagens_cadastro(self, ok: bool, mensagem: str, personagens: list[dict]):
        self._busca_ankama_em_andamento = False
        if hasattr(self, "btn_buscar_ankama") and self.btn_buscar_ankama.winfo_exists():
            self.btn_buscar_ankama.config(state="normal", text="🔎 Buscar personagens na Ankama")

        self.personagens_cadastro = personagens if ok else []
        if not hasattr(self, "label_cadastro_busca") or not self.label_cadastro_busca.winfo_exists():
            return

        if ok:
            nomes = ", ".join(p["nome"] for p in personagens)
            texto = f"{mensagem}\n{nomes}"
            cor = COR_CIANO
        else:
            texto = f"{mensagem}\nVocê ainda pode criar a conta sem personagens vinculados."
            cor = "#E6B84A"
        self.label_cadastro_busca.config(text=texto, fg=cor)

    def _acao_login(self):
        if self._login_em_andamento:
            return
        email = self.entry_email.get().strip()
        senha = self.entry_senha.get()
        if not email or not senha:
            messagebox.showwarning("Aviso", "Preencha e-mail e senha.")
            return

        self._login_em_andamento = True
        if hasattr(self, "btn_login") and self.btn_login.winfo_exists():
            self.btn_login.config(state="disabled", text="⏳ Conectando...")

        def _worker():
            try:
                ok, msg = self.client.login(email, senha)
            except Exception as exc:
                ok, msg = False, f"Falha ao conectar: {exc}"
            self._agendar_ui(lambda: self._finalizar_login(ok, msg))

        threading.Thread(target=_worker, daemon=True).start()

    def _finalizar_login(self, ok: bool, msg: str):
        self._login_em_andamento = False
        if hasattr(self, "btn_login") and self.btn_login.winfo_exists():
            self.btn_login.config(state="normal", text="🔐 Conectar e Iniciar Sync")

        if ok:
            self._mostrar_tela_conectado()
            self._iniciar_monitoramento()
        else:
            messagebox.showerror("Erro no Login", msg)

    # ------------------------------------------------------------------
    # Sincronização de Personagens, Badges, Elo & Desempenho Recente
    # ------------------------------------------------------------------

    def _agendar_sync_personagens_diaria(self):
        sessao = self.client.session_data or {}
        if sessao.get("ankama_tag") and self.client.precisa_sincronizar_personagens_hoje():
            self._iniciar_sync_personagens(automatica=True)

    def _iniciar_sync_personagens(self, automatica: bool = False):
        if self._sync_personagens_em_andamento:
            return
        self._sync_personagens_em_andamento = True
        if hasattr(self, "btn_sync_personagens") and self.btn_sync_personagens.winfo_exists():
            self.btn_sync_personagens.config(state="disabled", text="⏳ Sincronizando...")

        def sincronizar():
            try:
                resultado = self.client.sincronizar_personagens_ankama(forcar=not automatica)
            except Exception as exc:
                resultado = False, f"Falha inesperada na sincronização: {exc}", 0
            self._agendar_ui(lambda: self._finalizar_sync_personagens(*resultado))

        threading.Thread(target=sincronizar, daemon=True).start()

    def _finalizar_sync_personagens(self, ok: bool, mensagem: str, quantidade: int):
        self._sync_personagens_em_andamento = False
        if hasattr(self, "btn_sync_personagens") and self.btn_sync_personagens.winfo_exists():
            self.btn_sync_personagens.config(state="normal", text="🔄 Atualizar Ankama")
        if ok:
            self._mostrar_tela_conectado()
            self._atualizar_labels_status(f"Personagens sincronizados ({quantidade} encontrado(s)).")
        else:
            self._atualizar_labels_status(mensagem)

    def _selecionar_personagem_ativo(self, nome_personagem: str):
        sessao = self.client.session_data
        if not sessao:
            return
        sessao["personagem_ativo_nome"] = nome_personagem
        self.client._salvar_sessao_local(sessao)
        self._mostrar_tela_conectado()

    def _carregar_resumo_em_segundo_plano(self, nome_personagem: str):
        self._resumo_request_id += 1
        req_id = self._resumo_request_id

        def _worker():
            try:
                resumo = self.client.obter_resumo_perfil_agente(
                    nome_personagem, limite_partidas=20, apenas_rankeadas=True
                )
            except TypeError:
                resumo = self.client.obter_resumo_perfil_agente(nome_personagem)
            except Exception:
                return
            self._agendar_ui(lambda: self._aplicar_resumo_na_ui(resumo, request_id=req_id))

        threading.Thread(target=_worker, daemon=True).start()

    def _aplicar_resumo_na_ui(self, resumo: dict, *, request_id: int | None = None):
        if request_id is not None and request_id != self._resumo_request_id:
            return
        if not isinstance(resumo, dict):
            return
        self._resumo_perfil = resumo

        cor = resumo.get("cor", COR_OURO)
        borda = resumo.get("borda", COR_OURO)
        elo_nome = resumo.get("elo", "Sem Elo")
        icone = resumo.get("icone", "⚔️")
        pontos = int(resumo.get("pontos", 0))
        v_dg = int(resumo.get("vitorias_calabouco", 0))
        v_ub = int(resumo.get("vitorias_supremo", 0))
        pct_elo = int(resumo.get("progresso_pct", 0))
        condicao = str(resumo.get("condicao_subida") or "")
        season_id = str(resumo.get("season_id") or DEFAULT_SEASON_ID)

        if hasattr(self, "flow_badges_cabecalho") and self.flow_badges_cabecalho.winfo_exists():
            novas_pilulas: list[tk.Widget] = []

            for badge in resumo.get("badges") or []:
                novas_pilulas.append(
                    PillBadge(
                        self.flow_badges_cabecalho,
                        text=f"{badge['icone']} {badge['nome']}",
                        fg=badge.get("cor_texto", COR_CIANO),
                        bg=badge.get("bg", "#0B2433"),
                        border=badge.get("cor_borda", "#146B82"),
                    )
                )

            if elo_nome and elo_nome != "Sem Elo":
                novas_pilulas.append(
                    PillBadge(
                        self.flow_badges_cabecalho,
                        text=f"{icone} {season_id} · {elo_nome}",
                        fg=cor,
                        bg="#141824",
                        border=borda,
                    )
                )

            self.flow_badges_cabecalho.set_items(novas_pilulas)

        if hasattr(self, "card_elo") and self.card_elo.winfo_exists():
            self.card_elo.set_colors(accent_left=cor)
        if hasattr(self, "lbl_elo_pontos") and self.lbl_elo_pontos.winfo_exists():
            self.lbl_elo_pontos.config(text=f"{pontos} pts", fg=cor)
        if hasattr(self, "lbl_elo_titulo") and self.lbl_elo_titulo.winfo_exists():
            self.lbl_elo_titulo.config(text=f"{icone} {elo_nome}", fg=cor)
        if hasattr(self, "lbl_elo_stats") and self.lbl_elo_stats.winfo_exists():
            self.lbl_elo_stats.config(text=f"🏰 {v_dg} calabouços  •  🐉 {v_ub} Chefes Supremos")
        if hasattr(self, "lbl_elo_condicao") and self.lbl_elo_condicao.winfo_exists():
            self.lbl_elo_condicao.config(text=f"🎯 {condicao}")
        if hasattr(self, "canvas_elo_bar") and self.canvas_elo_bar.winfo_exists():
            self._desenhar_barra_elo(pct_elo, cor)

        total_lutas = int(resumo.get("total_lutas", 0))
        vitorias = int(resumo.get("vitorias", 0))
        derrotas = int(resumo.get("derrotas", 0))
        winrate_pct = (vitorias / total_lutas * 100.0) if total_lutas > 0 else 0.0
        mvps = int(resumo.get("mvps", 0))
        svps = int(resumo.get("svps", 0))
        taxa_mvp_svp = ((mvps + svps) / total_lutas * 100.0) if total_lutas > 0 else 0.0
        dano_medio = int(resumo.get("dano_medio", 0))
        cura_media = int(resumo.get("cura_media", 0))
        score_tt = float(resumo.get("score_tt_medio", 0.0))
        escopo = str(resumo.get("escopo_metricas") or "Conta")

        if hasattr(self, "lbl_perf_record") and self.lbl_perf_record.winfo_exists():
            self.lbl_perf_record.config(text=f"{escopo} • {total_lutas}R {vitorias}V {derrotas}D")
        if hasattr(self, "lbl_taxa_mvp") and self.lbl_taxa_mvp.winfo_exists():
            self.lbl_taxa_mvp.config(text=f"{taxa_mvp_svp:.0f}%")
        if hasattr(self, "lbl_dano_medio") and self.lbl_dano_medio.winfo_exists():
            self.lbl_dano_medio.config(text=f"💥 Dano Médio: {_fmt_milhar(dano_medio)}")
        if hasattr(self, "lbl_cura_media") and self.lbl_cura_media.winfo_exists():
            self.lbl_cura_media.config(text=f"💚 Cura Média: {_fmt_milhar(cura_media)}")
        if hasattr(self, "lbl_score_tt") and self.lbl_score_tt.winfo_exists():
            self.lbl_score_tt.config(text=f"⭐ Score TT: {score_tt:.1f} pts")
        if hasattr(self, "canvas_donut") and self.canvas_donut.winfo_exists():
            self._desenhar_donut_desempenho(total_lutas, vitorias, derrotas, winrate_pct, mvps, svps)

    def _desenhar_barra_elo(self, pct: int, cor: str):
        """Desenha barra de progresso arredondada com divisórias táteis inspirada na UI competitiva."""
        canvas = self.canvas_elo_bar
        canvas.delete("all")
        largura = max(canvas.winfo_width(), 220)
        altura = 8

        pts_track = _pontos_retangulo_arredondado(0, 0, largura - 1, altura - 1, 4, passos=5)
        canvas.create_polygon(pts_track, fill="#162232", outline="#24384F", width=1)

        preenchimento = max(8 if pct > 0 else 0, int(((largura - 2) * max(0, min(100, pct))) / 100))
        if preenchimento > 0:
            pts_fill = _pontos_retangulo_arredondado(1, 1, preenchimento, altura - 2, 3, passos=5)
            canvas.create_polygon(pts_fill, fill=cor, outline="")

        for step in (0.2, 0.4, 0.6, 0.8):
            sx = int(largura * step)
            canvas.create_line(sx, 1, sx, altura - 1, fill="#0B1726", width=1)

    def _desenhar_donut_desempenho(
        self,
        total_lutas: int,
        vitorias: int,
        derrotas: int,
        winrate_pct: float,
        mvps: int,
        svps: int,
    ):
        canvas = self.canvas_donut
        canvas.delete("all")
        tamanho = 104
        cx = cy = tamanho // 2
        self._donut_photo = _renderizar_donut_hd(total_lutas, vitorias, derrotas, tamanho=tamanho)
        canvas.create_image(cx, cy, image=self._donut_photo, anchor="center")
        canvas.create_text(
            cx, cy - 6,
            text=f"{winrate_pct:.0f}%",
            fill=COR_TEXTO,
            font=("Segoe UI", 12, "bold"),
        )
        canvas.create_text(
            cx, cy + 10,
            text=f"{mvps} MVP • {svps} SVP",
            fill=COR_SUBTEXTO,
            font=("Segoe UI", 7),
        )

    def _alternar_iniciar_windows(self):
        desejado = bool(self.var_iniciar_windows.get())
        ok, msg = definir_iniciar_com_windows(desejado)
        if not ok:
            self.var_iniciar_windows.set(not desejado)
            messagebox.showwarning("Inicialização com o Windows", msg, parent=self.root)

    def _ao_mudar_estado_wakfu(self, ativo: bool):
        self._wakfu_detectado = ativo
        self._agendar_ui(self._atualizar_label_estado_jogo)

    def _atualizar_label_estado_jogo(self):
        if not hasattr(self, "lbl_estado_jogo") or not self.lbl_estado_jogo.winfo_exists():
            return
        if self._wakfu_detectado:
            self.lbl_estado_jogo.config(
                text="🎮 Wakfu Ativo — captura automática em execução",
                fg=COR_CIANO,
            )
        else:
            self.lbl_estado_jogo.config(
                text="💤 Standby — aguardando o Wakfu abrir para capturar",
                fg="#EAB308",
            )

    def _alternar_gaveta_tecnica(self):
        self._detalhes_tecnicos_abertos = not self._detalhes_tecnicos_abertos
        if not hasattr(self, "frame_gaveta_tecnica") or not self.frame_gaveta_tecnica.winfo_exists():
            return
        largura_atual = max(self.root.winfo_width(), 580)
        altura_atual = max(self.root.winfo_height(), 450)
        if self._detalhes_tecnicos_abertos:
            self.btn_toggle_tecnico.config(text="▾ Detalhes")
            self.frame_gaveta_tecnica.pack(fill="x", pady=(8, 0))
            self.root.geometry(f"{largura_atual}x{altura_atual + 68}")
        else:
            self.btn_toggle_tecnico.config(text="▸ Detalhes")
            self.frame_gaveta_tecnica.pack_forget()
            self.root.geometry(f"{largura_atual}x{max(450, altura_atual - 68)}")

    # ------------------------------------------------------------------
    # Tela Principal Conectado (Responsiva & Arredondada)
    # ------------------------------------------------------------------

    def _mostrar_tela_conectado(self):
        self._limpar_container()

        sessao = self.client.session_data or {}
        personagem = _personagem_ativo(sessao)
        nome_exibir = _nome_personagem_principal(sessao, fallback="Jogador")
        classe_exibir = (personagem or {}).get("classe") or "Aventureiro"
        nivel_exibir = (personagem or {}).get("nivel")
        srv = sessao.get("servidor", _servidor_padrao())
        ankama_tag = str(sessao.get("ankama_tag") or "").strip()

        self.container.columnconfigure(0, weight=1)
        self.container.rowconfigure(0, weight=0)
        self.container.rowconfigure(1, weight=1)
        self.container.rowconfigure(2, weight=0)

        # ==============================================================
        # 1. HERO CARD DO PERFIL
        # ==============================================================
        hero_card = RoundedCard(
            self.container,
            bg_card=COR_CARD,
            border_color=COR_BORDA_ATIVA,
            radius=15,
            padx=14,
            pady=11,
        )
        hero_card.grid(row=0, column=0, sticky="ew", pady=(0, 9))

        topo_perfil = tk.Frame(hero_card.inner, bg=COR_CARD)
        topo_perfil.pack(fill="x")

        col_avatar = tk.Frame(topo_perfil, bg=COR_CARD)
        col_avatar.pack(side="left", padx=(0, 14), anchor="n")

        caminho_icone = _caminho_icone_personagem(sessao)
        self.icone_personagem = _renderizar_avatar_arredondado(caminho_icone, tamanho=58, cor_borda=COR_OURO)
        tk.Label(col_avatar, image=self.icone_personagem, bg=COR_CARD, bd=0).pack()

        if nivel_exibir:
            PillBadge(
                col_avatar,
                text=f"Nvl {nivel_exibir}",
                fg=COR_OURO,
                bg="#151412",
                border="#7A6228",
                font=("Segoe UI", 7, "bold"),
                padx=7,
                pady=1,
            ).pack(pady=(3, 0))

        col_dados = tk.Frame(topo_perfil, bg=COR_CARD)
        col_dados.pack(side="left", fill="both", expand=True)

        linha_titulo = tk.Frame(col_dados, bg=COR_CARD)
        linha_titulo.pack(fill="x")

        tk.Label(
            linha_titulo,
            text=nome_exibir,
            font=("Segoe UI", 14, "bold"),
            fg=COR_TEXTO,
            bg=COR_CARD,
        ).pack(side="left", padx=(0, 8))

        vinculada = bool(ankama_tag and "#" in ankama_tag)
        PillBadge(
            linha_titulo,
            text="✅ Conta Vinculada • Elegível" if vinculada else "⚠️ Sem Tag Ankama",
            fg="#34D399" if vinculada else "#FBBF24",
            bg="#092420" if vinculada else "#241B0A",
            border="#10B981" if vinculada else "#B45309",
            font=("Segoe UI", 8, "bold"),
            padx=9,
            pady=2,
        ).pack(side="left")

        self.btn_sync_personagens = RankedButton(
            linha_titulo,
            text="🔄 Atualizar Ankama",
            variant="secondary",
            font=("Segoe UI", 8, "bold"),
            pady=4,
            padx=10,
            radius=12,
            command=lambda: self._iniciar_sync_personagens(automatica=False),
        )
        self.btn_sync_personagens.pack(side="right")

        linha_sub = tk.Frame(col_dados, bg=COR_CARD)
        linha_sub.pack(fill="x", pady=(4, 6))

        if ankama_tag:
            tk.Label(
                linha_sub,
                text=ankama_tag,
                font=("Segoe UI", 9, "bold"),
                fg="#38BDF8",
                bg=COR_CARD,
            ).pack(side="left")
            tk.Label(
                linha_sub,
                text="  •  Servidor ",
                font=("Segoe UI", 9),
                fg=COR_SUBTEXTO,
                bg=COR_CARD,
            ).pack(side="left")
        else:
            tk.Label(
                linha_sub,
                text="Servidor ",
                font=("Segoe UI", 9),
                fg=COR_SUBTEXTO,
                bg=COR_CARD,
            ).pack(side="left")

        tk.Label(
            linha_sub,
            text=srv,
            font=("Segoe UI", 9, "bold"),
            fg=COR_TEXTO,
            bg=COR_CARD,
        ).pack(side="left")

        personagens_lista = [
            p for p in (sessao.get("personagens") or [])
            if isinstance(p, dict) and p.get("nome")
        ]
        if len(personagens_lista) > 1:
            tk.Label(
                linha_sub,
                text="  •  Personagem: ",
                font=("Segoe UI", 8),
                fg=COR_MUTED,
                bg=COR_CARD,
            ).pack(side="left")

            seletor_pill = RoundedCard(
                linha_sub,
                bg_card="#122236",
                border_color=COR_BORDA_ATIVA,
                radius=9,
                padx=3,
                pady=0,
                fit_content=True,
            )
            seletor_pill.pack(side="left")

            var_char = tk.StringVar(value=nome_exibir)
            nomes_chars = [str(p["nome"]) for p in personagens_lista]
            menu_chars = tk.OptionMenu(
                seletor_pill.inner,
                var_char,
                *nomes_chars,
                command=self._selecionar_personagem_ativo,
            )
            menu_chars.config(
                font=("Segoe UI", 8, "bold"),
                bg="#122236",
                fg=COR_OURO,
                activebackground="#1B324F",
                activeforeground=COR_TEXTO,
                highlightthickness=0,
                relief="flat",
                bd=0,
                padx=4,
                pady=0,
                cursor="hand2",
            )
            menu_chars["menu"].config(
                bg="#122236",
                fg=COR_TEXTO,
                activebackground=COR_CIANO,
                activeforeground="#04121A",
                font=("Segoe UI", 8),
            )
            menu_chars.pack()
        else:
            tk.Label(
                linha_sub,
                text=f"  •  {classe_exibir}",
                font=("Segoe UI", 9),
                fg=COR_SUBTEXTO,
                bg=COR_CARD,
            ).pack(side="left")

        self.flow_badges_cabecalho = ResponsivePillFlow(col_dados, bg=COR_CARD, gap_x=6, gap_y=5)
        self.flow_badges_cabecalho.pack(fill="x")

        # ==============================================================
        # 2. CORPO CENTRAL EXPANSÍVEL EM 2 COLUNAS PROPORCIONAIS
        # ==============================================================
        grid_meio = tk.Frame(self.container, bg=COR_BG)
        grid_meio.grid(row=1, column=0, sticky="nsew", pady=(0, 9))
        grid_meio.columnconfigure(0, weight=1, uniform="meio")
        grid_meio.columnconfigure(1, weight=1, uniform="meio")
        grid_meio.rowconfigure(0, weight=1)

        # --- COLUNA ESQUERDA: CARD ELO PVM ---
        self.card_elo = RoundedCard(
            grid_meio,
            bg_card=COR_CARD_ALT,
            border_color=COR_BORDA,
            accent_left=COR_OURO,
            radius=15,
            padx=15,
            pady=12,
            expand_inner=True,
        )
        self.card_elo.grid(row=0, column=0, sticky="nsew", padx=(0, 5))

        topo_elo = tk.Frame(self.card_elo.inner, bg=COR_CARD_ALT)
        topo_elo.pack(fill="x")

        tk.Label(
            topo_elo,
            text=f"ELO PVM · {_nome_temporada_atual()}",
            font=("Segoe UI", 8, "bold"),
            fg="#A09B8C",
            bg=COR_CARD_ALT,
        ).pack(side="left")

        self.lbl_elo_pontos = tk.Label(
            topo_elo,
            text="0 pts",
            font=("Segoe UI", 9, "bold"),
            fg=COR_OURO,
            bg=COR_CARD_ALT,
        )
        self.lbl_elo_pontos.pack(side="right")

        self.lbl_elo_titulo = tk.Label(
            self.card_elo.inner,
            text="⚔️ Carregando...",
            font=("Segoe UI", 14, "bold"),
            fg=COR_OURO,
            bg=COR_CARD_ALT,
            anchor="w",
        )
        self.lbl_elo_titulo.pack(fill="x", pady=(6, 3))

        self.lbl_elo_stats = tk.Label(
            self.card_elo.inner,
            text="🏰 0 calabouços  •  🐉 0 Chefes Supremos",
            font=("Segoe UI", 9),
            fg="#CBD5E1",
            bg=COR_CARD_ALT,
            anchor="w",
        )
        self.lbl_elo_stats.pack(fill="x", pady=(0, 10))

        self.canvas_elo_bar = tk.Canvas(
            self.card_elo.inner, height=8, bg=COR_CARD_ALT, highlightthickness=0, bd=0
        )
        self.canvas_elo_bar.pack(fill="x", pady=(0, 10))
        self.canvas_elo_bar.bind("<Configure>", lambda _e: self._desenhar_barra_elo(
            int(self._resumo_perfil.get("progresso_pct", 0)),
            self._resumo_perfil.get("cor", COR_OURO),
        ))

        box_meta = RoundedCard(
            self.card_elo.inner,
            bg_card=COR_SUBBOX,
            border_color=COR_BORDA,
            radius=11,
            padx=10,
            pady=7,
        )
        box_meta.pack(fill="x")

        self.lbl_elo_condicao = tk.Label(
            box_meta.inner,
            text="🎯 Consultando metas de promoção...",
            font=("Segoe UI", 8, "bold"),
            fg="#CBD5E1",
            bg=COR_SUBBOX,
            anchor="w",
            justify="left",
            wraplength=260,
        )
        self.lbl_elo_condicao.pack(fill="x")
        box_meta.bind("<Configure>", lambda e: self.lbl_elo_condicao.config(wraplength=max(150, e.width - 24)))

        # --- COLUNA DIREITA: DESEMPENHO RECENTE ---
        card_perf = RoundedCard(
            grid_meio,
            bg_card=COR_CARD,
            border_color=COR_BORDA,
            radius=15,
            padx=14,
            pady=12,
            expand_inner=True,
        )
        card_perf.grid(row=0, column=1, sticky="nsew", padx=(5, 0))

        topo_perf = tk.Frame(card_perf.inner, bg=COR_CARD)
        topo_perf.pack(fill="x", pady=(0, 8))

        tk.Label(
            topo_perf,
            text="📊 Desempenho Recente",
            font=("Segoe UI", 9, "bold"),
            fg=COR_TEXTO,
            bg=COR_CARD,
        ).pack(side="left")

        self.lbl_perf_record = tk.Label(
            topo_perf,
            text="0R 0V 0D",
            font=("Segoe UI", 8, "bold"),
            fg=COR_SUBTEXTO,
            bg=COR_CARD,
        )
        self.lbl_perf_record.pack(side="right")

        corpo_perf = tk.Frame(card_perf.inner, bg=COR_CARD)
        corpo_perf.pack(fill="both", expand=True)

        self.canvas_donut = tk.Canvas(
            corpo_perf, width=104, height=104, bg=COR_CARD, highlightthickness=0, bd=0
        )
        self.canvas_donut.pack(side="left", padx=(0, 12))
        self._desenhar_donut_desempenho(0, 0, 0, 0.0, 0, 0)

        box_mvp = RoundedCard(
            corpo_perf,
            bg_card=COR_SUBBOX,
            border_color=COR_BORDA,
            radius=12,
            padx=11,
            pady=8,
            expand_inner=True,
        )
        box_mvp.pack(side="left", fill="both", expand=True)

        tk.Label(
            box_mvp.inner,
            text="TAXA MVP / SVP",
            font=("Segoe UI", 7, "bold"),
            fg=COR_SUBTEXTO,
            bg=COR_SUBBOX,
            anchor="w",
        ).pack(fill="x")

        self.lbl_taxa_mvp = tk.Label(
            box_mvp.inner,
            text="0%",
            font=("Segoe UI", 15, "bold"),
            fg="#EAB308",
            bg=COR_SUBBOX,
            anchor="w",
        )
        self.lbl_taxa_mvp.pack(fill="x", pady=(0, 4))

        self.lbl_dano_medio = tk.Label(
            box_mvp.inner,
            text="💥 Dano Médio: 0",
            font=("Segoe UI", 8),
            fg=COR_TEXTO,
            bg=COR_SUBBOX,
            anchor="w",
        )
        self.lbl_dano_medio.pack(fill="x")

        self.lbl_cura_media = tk.Label(
            box_mvp.inner,
            text="💚 Cura Média: 0",
            font=("Segoe UI", 8),
            fg=COR_TEXTO,
            bg=COR_SUBBOX,
            anchor="w",
        )
        self.lbl_cura_media.pack(fill="x")

        self.lbl_score_tt = tk.Label(
            box_mvp.inner,
            text="⭐ Score TT: 0.0 pts",
            font=("Segoe UI", 8, "bold"),
            fg=COR_OURO,
            bg=COR_SUBBOX,
            anchor="w",
        )
        self.lbl_score_tt.pack(fill="x", pady=(1, 0))

        # ==============================================================
        # 3. BARRA INFERIOR RESPONSIVA: MONITORAMENTO & CONTROLES
        # ==============================================================
        sync_card = RoundedCard(
            self.container,
            bg_card=COR_CARD,
            border_color=COR_BORDA,
            radius=15,
            padx=14,
            pady=9,
        )
        sync_card.grid(row=2, column=0, sticky="ew")

        linha_sync_topo = tk.Frame(sync_card.inner, bg=COR_CARD)
        linha_sync_topo.pack(fill="x")

        self.lbl_estado_jogo = tk.Label(
            linha_sync_topo,
            text="💤 Standby — aguardando o Wakfu abrir para capturar",
            font=("Segoe UI", 8, "bold"),
            fg="#EAB308",
            bg=COR_CARD,
            anchor="w",
        )
        self.lbl_estado_jogo.pack(side="left", fill="x", expand=True)
        self._atualizar_label_estado_jogo()

        self.lbl_contador = tk.Label(
            linha_sync_topo,
            text=self._formatar_texto_contador(0),
            font=("Segoe UI", 8, "bold"),
            fg=COR_CIANO,
            bg=COR_CARD,
        )
        self.lbl_contador.pack(side="right")

        self.lbl_status = tk.Label(
            sync_card.inner,
            text="Sincronização automática ativa; aguardando o fim do combate.",
            font=("Segoe UI", 8),
            fg=COR_SUBTEXTO,
            bg=COR_CARD,
            anchor="w",
        )
        self.lbl_status.pack(fill="x", pady=(3, 8))

        linha_controles = tk.Frame(sync_card.inner, bg=COR_CARD)
        linha_controles.pack(fill="x")

        chk_startup = tk.Checkbutton(
            linha_controles,
            text="Iniciar na bandeja com o Windows",
            variable=self.var_iniciar_windows,
            command=self._alternar_iniciar_windows,
            font=("Segoe UI", 8),
            fg=COR_SUBTEXTO,
            bg=COR_CARD,
            selectcolor=COR_SUBBOX,
            activebackground=COR_CARD,
            activeforeground=COR_CIANO,
            cursor="hand2",
        )
        chk_startup.pack(side="left")

        RankedButton(
            linha_controles,
            text="🚪 Sair",
            variant="danger",
            font=("Segoe UI", 8, "bold"),
            pady=4,
            padx=10,
            radius=11,
            command=self._acao_sair,
        ).pack(side="right", padx=(5, 0))

        self.btn_toggle_tecnico = RankedButton(
            linha_controles,
            text="▾ Detalhes" if self._detalhes_tecnicos_abertos else "▸ Detalhes",
            variant="secondary",
            font=("Segoe UI", 8),
            pady=4,
            padx=9,
            radius=11,
            command=self._alternar_gaveta_tecnica,
        )
        self.btn_toggle_tecnico.pack(side="right", padx=(5, 0))

        RankedButton(
            linha_controles,
            text="📦 ZIP",
            variant="secondary",
            font=("Segoe UI", 8, "bold"),
            pady=4,
            padx=9,
            radius=11,
            command=self._exportar_diagnostico,
        ).pack(side="right", padx=(5, 0))

        RankedButton(
            linha_controles,
            text="📂 Log",
            variant="secondary",
            font=("Segoe UI", 8, "bold"),
            pady=4,
            padx=9,
            radius=11,
            command=self._selecionar_log_manual,
        ).pack(side="right")

        self.frame_gaveta_tecnica = RoundedCard(
            sync_card.inner,
            bg_card=COR_SUBBOX,
            border_color=COR_BORDA,
            radius=10,
            padx=10,
            pady=6,
        )
        status_log = f"Log: ...{self.caminho_log[-60:]}" if self.caminho_log else "⚠️ Log do Wakfu não localizado!"
        self.lbl_log = tk.Label(
            self.frame_gaveta_tecnica.inner, text=status_log, font=("Segoe UI", 8), fg=COR_SUBTEXTO, bg=COR_SUBBOX, anchor="w"
        )
        self.lbl_log.pack(fill="x")

        self.lbl_operacional = tk.Label(
            self.frame_gaveta_tecnica.inner,
            text="Fila offline: 0 | Última sincronização: ainda não registrada",
            font=("Segoe UI", 8),
            fg=COR_SUBTEXTO,
            bg=COR_SUBBOX,
            anchor="w",
        )
        self.lbl_operacional.pack(fill="x", pady=(2, 0))

        if self._detalhes_tecnicos_abertos:
            self.frame_gaveta_tecnica.pack(fill="x", pady=(8, 0))

        self._atualizar_status_operacional()
        self._status_after_id = self._agendar_ui(self._refresh_status_periodico, delay_ms=10000)
        self._carregar_resumo_em_segundo_plano(nome_exibir)
        self._agendar_sync_personagens_diaria()

    def _selecionar_log_manual(self):
        caminho = filedialog.askopenfilename(
            title="Selecione o arquivo wakfu_chat.log",
            filetypes=[("Arquivo de Log", "*.log"), ("Todos os arquivos", "*.*")],
        )
        if caminho:
            self.caminho_log = caminho
            salvar_caminho_log(caminho)
            self._iniciar_monitoramento()
            self._mostrar_tela_conectado()

    def _iniciar_monitoramento(self):
        if self.watcher:
            self.watcher.parar()
            self.watcher = None
        if not self.caminho_log:
            return
        self.watcher = WakfuLogWatcher(
            self.caminho_log,
            self._ao_detectar_combate,
            ao_mudar_estado_jogo=self._ao_mudar_estado_wakfu,
            aguardar_wakfu_aberto=True,
        )
        self.watcher_thread = threading.Thread(target=self.watcher.iniciar, daemon=True)
        self.watcher_thread.start()

    def _ao_detectar_combate(self, linhas_combate: list):
        try:
            if hasattr(self.client, "enviar_combate_bruto_detalhado"):
                status, msg, categoria = self.client.enviar_combate_bruto_detalhado(linhas_combate)
            else:
                status, msg = self.client.enviar_combate_bruto(linhas_combate)
                categoria = "pvm_ranked"

            if status == "ok":
                if categoria == "pvp":
                    self.partidas_pvp += 1
                elif categoria in ("common", "unranked"):
                    self.partidas_sem_ranking += 1
                else:
                    self.partidas_rankeadas += 1

                if categoria in ("pvm_ranked", "ranked"):
                    nome_char = _nome_personagem_principal(self.client.session_data or {})
                    if nome_char:
                        self._agendar_ui(lambda: self._carregar_resumo_em_segundo_plano(nome_char))
            self._agendar_ui(lambda: self._atualizar_labels_status(msg))
        except Exception as exc:
            self._agendar_ui(lambda: self._atualizar_labels_status(f"Erro no envio: {exc}"))

    def _atualizar_labels_status(self, msg: str):
        if hasattr(self, "lbl_status") and self.lbl_status.winfo_exists():
            self.lbl_status.config(text=f"Último evento: {msg}")
        self._atualizar_status_operacional()

    def _refresh_status_periodico(self):
        self._status_after_id = None
        if not self.caminho_log:
            log_encontrado = localizar_log_wakfu() or ""
            if log_encontrado:
                self.caminho_log = log_encontrado
                salvar_caminho_log(log_encontrado)
                self._iniciar_monitoramento()
                if hasattr(self, "lbl_log") and self.lbl_log.winfo_exists():
                    self.lbl_log.config(text=f"Log: ...{self.caminho_log[-60:]}")

        self._atualizar_status_operacional()
        if hasattr(self, "lbl_status") and self.lbl_status.winfo_exists():
            self._status_after_id = self._agendar_ui(self._refresh_status_periodico, delay_ms=10000)

    def _atualizar_status_operacional(self):
        status = self.client.obter_status_operacional()
        if hasattr(self, "lbl_contador") and self.lbl_contador.winfo_exists():
            self.lbl_contador.config(text=self._formatar_texto_contador(status["pendentes"]))
        ultima = status.get("ultima_sincronizacao")
        if ultima:
            texto_ultima = f"{ultima.get('timestamp', 'sem horário')} ({ultima.get('outcome', 'desconhecido')})"
        else:
            texto_ultima = "ainda não registrada"
        if hasattr(self, "lbl_operacional") and self.lbl_operacional.winfo_exists():
            self.lbl_operacional.config(
                text=(
                    f"Fila offline: {status['pendentes']} | Última sync: {texto_ultima} | "
                    f"Falhas hoje: {status['falhas_sincronizacao_hoje']} | "
                    f"Latência média: {status['latencia_ingestao_ms_media']} ms"
                )
            )

    def _exportar_diagnostico(self):
        destino = filedialog.asksaveasfilename(
            title="Salvar diagnóstico",
            defaultextension=".zip",
            filetypes=[("Arquivo ZIP", "*.zip")],
        )
        if not destino:
            return
        ok, resultado = self.client.exportar_diagnostico(destino)
        if ok:
            messagebox.showinfo("Diagnóstico exportado", f"Arquivo salvo em:\n{resultado}")
        else:
            messagebox.showerror("Falha no diagnóstico", resultado)

    def _acao_sair(self):
        self._cancelar_timer_status()
        if self.watcher:
            self.watcher.parar()
            self.watcher = None
        self.partidas_rankeadas = 0
        self.partidas_sem_ranking = 0
        self.partidas_pvp = 0
        self.client.sair()
        self._mostrar_tela_login()

    def _iniciar_bandeja(self):
        menu = pystray.Menu(
            pystray.MenuItem("Abrir Painel", self._restaurar_janela, default=True),
            pystray.MenuItem("Encerrar Sync", self._encerrar_tudo),
        )
        self.tray_icon = pystray.Icon("WakfuSync", criar_icone_bandeja(), f"Wakfu Combat Sync v{APP_VERSION}", menu)
        threading.Thread(target=self.tray_icon.run, daemon=True).start()

    def minimizar_para_bandeja(self):
        self.root.withdraw()

    def _restaurar_janela(self):
        self._agendar_ui(self._trazer_janela_para_frente)

    def _encerrar_tudo(self):
        self._cancelar_timer_status()
        if self.ipc_socket:
            try:
                self.ipc_socket.close()
            except OSError:
                pass
            self.ipc_socket = None
        if self.watcher:
            self.watcher.parar()
            self.watcher = None
        if self.tray_icon:
            try:
                self.tray_icon.stop()
            except Exception:
                pass
            self.tray_icon = None

        def _destruir_root():
            try:
                self.root.quit()
                self.root.destroy()
            except (RuntimeError, tk.TclError):
                pass

        self._agendar_ui(_destruir_root)

    def executar(self):
        self.root.mainloop()


if __name__ == "__main__":
    ipc_socket = tentar_iniciar_servidor_instancia()
    if ipc_socket is None:
        if not notificar_instancia_existente():
            exibir_aviso_instancia_unica()
        sys.exit(0)

    iniciar_minimizado = "--minimized" in sys.argv
    app = WakfuCompanionApp(ipc_socket=ipc_socket, iniciar_minimizado=iniciar_minimizado)
    app.executar()
