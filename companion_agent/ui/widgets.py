"""Widgets customizados anti-serrilhados para Tkinter no padrão Oceanic Slate + Hextech."""

from __future__ import annotations

import math
import tkinter as tk
import tkinter.font as tkfont
from collections import OrderedDict
from typing import Callable, Optional, Tuple

from PIL import Image, ImageDraw, ImageTk

from .theme import (
    ACCENT_BAR_WIDTH,
    COLORS,
    RADIUS_BUTTON,
    RADIUS_CARD,
    hex_para_rgb,
    interpolar_cor,
    tk_font,
)

_LANCZOS = getattr(Image, "Resampling", Image).LANCZOS
_CACHE_PIL_LIMIT = 128
_CACHE_PIL: "OrderedDict[tuple, Image.Image]" = OrderedDict()


def dim_px(widget: tk.Misc, attr: str, fallback: int = 0) -> int:
    """Converte dimensões do Tkinter (inclusive unidades como '7c' ou '10c') para pixels inteiros."""
    try:
        raw = str(widget.cget(attr) or "").strip()
    except (tk.TclError, AttributeError):
        return fallback
    if not raw:
        return fallback
    try:
        return max(0, int(round(float(raw))))
    except ValueError:
        pass
    try:
        return max(0, int(round(float(widget.winfo_fpixels(raw)))))
    except (ValueError, tk.TclError):
        return fallback


def pontos_retangulo_arredondado(
    x1: float, y1: float, x2: float, y2: float, r: float, passos: int = 8
) -> list[float]:
    """Gera polígono suavizado de retângulo arredondado para uso em `tk.Canvas`."""
    largura = max(0.0, x2 - x1)
    altura = max(0.0, y2 - y1)
    raio = max(0.0, min(float(r), largura / 2.0, altura / 2.0))
    if raio <= 0.5:
        return [x1, y1, x2, y1, x2, y2, x1, y2]

    pontos: list[float] = []
    centros = (
        (x2 - raio, y1 + raio, -math.pi / 2.0, 0.0),
        (x2 - raio, y2 - raio, 0.0, math.pi / 2.0),
        (x1 + raio, y2 - raio, math.pi / 2.0, math.pi),
        (x1 + raio, y1 + raio, math.pi, 1.5 * math.pi),
    )
    for cx, cy, ang_ini, ang_fim in centros:
        for i in range(passos + 1):
            ang = ang_ini + (ang_fim - ang_ini) * (i / passos)
            pontos.append(cx + raio * math.cos(ang))
            pontos.append(cy + raio * math.sin(ang))
    return pontos


def _obter_bg_pai(widget: tk.Misc, fallback: str = COLORS["bg_canvas"]) -> str:
    try:
        cor = widget.cget("bg")
        return cor if isinstance(cor, str) and cor.startswith("#") else fallback
    except Exception:
        return fallback


def _cache_put(chave: tuple, imagem: Image.Image) -> Image.Image:
    _CACHE_PIL[chave] = imagem
    _CACHE_PIL.move_to_end(chave)
    while len(_CACHE_PIL) > _CACHE_PIL_LIMIT:
        _CACHE_PIL.popitem(last=False)
    return imagem


def _render_superficie_arredondada(
    largura: int,
    altura: int,
    raio: int,
    fill: str,
    outer_bg: str,
    fill_bottom: Optional[str] = None,
    border_color: Optional[str] = None,
    border_width: int = 1,
    accent_bar_color: Optional[str] = None,
    accent_bar_width: int = ACCENT_BAR_WIDTH,
) -> Image.Image:
    largura = max(4, int(largura))
    altura = max(4, int(altura))
    chave = (
        largura,
        altura,
        raio,
        fill,
        fill_bottom,
        outer_bg,
        border_color,
        border_width,
        accent_bar_color,
        accent_bar_width,
    )
    if chave in _CACHE_PIL:
        _CACHE_PIL.move_to_end(chave)
        return _CACHE_PIL[chave]

    ss = 2 if max(largura, altura) > 420 else 3
    w, h = largura * ss, altura * ss
    r = min(raio * ss, min(w, h) // 2)

    base = Image.new("RGBA", (w, h), (*hex_para_rgb(outer_bg), 255))
    mascara = Image.new("L", (w, h), 0)
    ImageDraw.Draw(mascara).rounded_rectangle((0, 0, w - 1, h - 1), radius=r, fill=255)

    if fill_bottom and fill_bottom != fill:
        interior = Image.new("RGBA", (w, h), (0, 0, 0, 0))
        d_int = ImageDraw.Draw(interior)
        for y in range(h):
            t = y / max(1, h - 1)
            cor_linha = hex_para_rgb(interpolar_cor(fill, fill_bottom, t))
            d_int.line([(0, y), (w, y)], fill=(*cor_linha, 255))
    else:
        interior = Image.new("RGBA", (w, h), (*hex_para_rgb(fill), 255))

    if accent_bar_color and accent_bar_width > 0:
        d_int = ImageDraw.Draw(interior)
        bw = accent_bar_width * ss
        d_int.rectangle((0, 0, bw - 1, h), fill=(*hex_para_rgb(accent_bar_color), 255))

    base.paste(interior, (0, 0), mascara)

    if border_color and border_width > 0:
        bw = max(1, border_width * ss)
        draw = ImageDraw.Draw(base)
        draw.rounded_rectangle(
            (bw // 2, bw // 2, w - 1 - bw // 2, h - 1 - bw // 2),
            radius=max(1, r - bw // 2),
            outline=(*hex_para_rgb(border_color), 255),
            width=bw,
        )

    final = base.resize((largura, altura), _LANCZOS)
    return _cache_put(chave, final)


class HextechHeaderBar(tk.Canvas):
    """Header com gradiente #071021 -> #0D1C38 -> #071021 e linha inferior de 2px em ouro."""

    def __init__(
        self,
        parent: tk.Misc,
        height: int = 50,
        pad_x: int = 14,
        **kwargs,
    ) -> None:
        init_w = kwargs.pop("width", 400)
        super().__init__(
            parent,
            width=init_w,
            height=height,
            bg=COLORS["bg_navbar_start"],
            bd=0,
            highlightthickness=0,
            **kwargs,
        )
        self._fixed_height = height
        self._pad_x = pad_x
        self._photo: Optional[ImageTk.PhotoImage] = None
        self._last_w = 0

        self.body = tk.Frame(self, bg=COLORS["bg_navbar_mid"], bd=0, highlightthickness=0)
        self._win_id = self.create_window(pad_x, 0, anchor="nw", window=self.body)
        self.bind("<Configure>", self._on_configure)

    def _desenhar_fundo(self, largura: int) -> None:
        largura = max(20, largura)
        h = self._fixed_height
        img = Image.new("RGB", (largura, h))
        draw = ImageDraw.Draw(img)
        meio = max(1, largura // 2)
        for x in range(largura):
            if x <= meio:
                t = x / meio
                cor = interpolar_cor(COLORS["bg_navbar_start"], COLORS["bg_navbar_mid"], t)
            else:
                t = (x - meio) / max(1, largura - meio)
                cor = interpolar_cor(COLORS["bg_navbar_mid"], COLORS["bg_navbar_start"], t)
            draw.line([(x, 0), (x, h - 3)], fill=hex_para_rgb(cor))
        draw.rectangle((0, h - 2, largura, h), fill=hex_para_rgb(COLORS["gold"]))
        self._photo = ImageTk.PhotoImage(img, master=self)
        self.delete("bg")
        self.create_image(0, 0, anchor="nw", image=self._photo, tags="bg")
        self.tag_lower("bg")

    def _on_configure(self, event: tk.Event) -> None:
        w = max(40, int(event.width))
        if w != self._last_w:
            self._last_w = w
            self._desenhar_fundo(w)
        self.itemconfigure(
            self._win_id,
            width=max(10, w - self._pad_x * 2),
            height=max(10, self._fixed_height - 2),
        )


class RoundedCard(tk.Canvas):
    """Card arredondado anti-serrilhado com altura numérica segura (sem fallback '7c' do Tk)."""

    def __init__(
        self,
        parent: tk.Misc,
        bg_fill: str = COLORS["bg_card"],
        border_color: Optional[str] = COLORS["border_subtle"],
        border_width: int = 1,
        radius: int = RADIUS_CARD,
        accent_bar_color: Optional[str] = None,
        accent_bar_width: int = ACCENT_BAR_WIDTH,
        outer_bg: Optional[str] = None,
        pad_x: int = 12,
        pad_y: int = 10,
        auto_height: bool = True,
        **kwargs,
    ) -> None:
        init_w = kwargs.pop("width", 120)
        init_h = kwargs.pop("height", 36)
        self._outer_bg = outer_bg or _obter_bg_pai(parent, COLORS["bg_canvas"])
        self._bg_fill = bg_fill
        self._border_color = border_color
        self._border_width = border_width
        self._radius = radius
        self._accent_bar_color = accent_bar_color
        self._accent_bar_width = accent_bar_width
        self._pad_x = pad_x
        self._pad_y = pad_y
        self._auto_height = auto_height
        self._photo: Optional[ImageTk.PhotoImage] = None
        self._last_key: Optional[tuple] = None

        super().__init__(
            parent,
            width=init_w,
            height=init_h,
            bg=self._outer_bg,
            bd=0,
            highlightthickness=0,
            **kwargs,
        )

        self.body = tk.Frame(self, bg=self._bg_fill, bd=0, highlightthickness=0)
        left_pad = self._calcular_left_pad()
        self._win_id = self.create_window(left_pad, self._pad_y, anchor="nw", window=self.body)

        self.bind("<Configure>", self._on_canvas_configure)
        if self._auto_height:
            self.body.bind("<Configure>", self._on_body_configure)
            self.after_idle(self._sincronizar_altura)

    @property
    def body_bg(self) -> str:
        """Cor sólida interna para harmonizar widgets filhos dentro de `card.body`."""
        return self._bg_fill

    @property
    def body_req_height(self) -> int:
        """Altura total estimada do card somando o padding interno."""
        try:
            return max(12, self.body.winfo_reqheight()) + self._pad_y * 2
        except tk.TclError:
            return dim_px(self, "height", 36)

    def _calcular_left_pad(self) -> int:
        extra = (self._accent_bar_width + 2) if self._accent_bar_color else 0
        return self._pad_x + extra

    def _redesenhar(self, largura: int, altura: int) -> None:
        if largura < 4 or altura < 4:
            return
        chave = (
            largura,
            altura,
            self._radius,
            self._bg_fill,
            self._outer_bg,
            self._border_color,
            self._border_width,
            self._accent_bar_color,
            self._accent_bar_width,
        )
        if chave == self._last_key:
            return
        self._last_key = chave

        img = _render_superficie_arredondada(
            largura=largura,
            altura=altura,
            raio=self._radius,
            fill=self._bg_fill,
            outer_bg=self._outer_bg,
            border_color=self._border_color,
            border_width=self._border_width,
            accent_bar_color=self._accent_bar_color,
            accent_bar_width=self._accent_bar_width,
        )
        self._photo = ImageTk.PhotoImage(img, master=self)
        self.delete("card_bg")
        self.create_image(0, 0, anchor="nw", image=self._photo, tags="card_bg")
        self.tag_lower("card_bg")

    def _on_canvas_configure(self, event: tk.Event) -> None:
        w = int(event.width)
        h = int(event.height)
        left_pad = self._calcular_left_pad()
        self.coords(self._win_id, left_pad, self._pad_y)
        self.itemconfigure(self._win_id, width=max(10, w - left_pad - self._pad_x))
        if not self._auto_height:
            self.itemconfigure(self._win_id, height=max(10, h - self._pad_y * 2))
        self._redesenhar(w, h)

    def _sincronizar_altura(self) -> None:
        if not self._auto_height:
            return
        try:
            if not self.winfo_exists() or not self.body.winfo_exists():
                return
        except tk.TclError:
            return
        req_h = max(12, self.body.winfo_reqheight()) + self._pad_y * 2
        if abs(req_h - dim_px(self, "height", 0)) > 1:
            self.configure(height=req_h)
            w = self.winfo_width() if self.winfo_width() > 4 else self.winfo_reqwidth()
            self._redesenhar(w, req_h)

    def _on_body_configure(self, _event: tk.Event) -> None:
        self._sincronizar_altura()

    def configurar_estilo(
        self,
        bg_fill: Optional[str] = None,
        border_color: Optional[str] = None,
        accent_bar_color: Optional[str] = None,
        outer_bg: Optional[str] = None,
        atualizar_filhos: bool = True,
    ) -> None:
        """Atualiza visual do card in-place (sem destruir widgets filhos)."""
        if bg_fill is not None:
            self._bg_fill = bg_fill
            self.body.configure(bg=bg_fill)
            if atualizar_filhos:
                self._propagar_bg(self.body, bg_fill)
        if border_color is not None:
            self._border_color = border_color
        if accent_bar_color is not None:
            self._accent_bar_color = accent_bar_color
            left_pad = self._calcular_left_pad()
            self.coords(self._win_id, left_pad, self._pad_y)
            w = self.winfo_width()
            if w > 4:
                self.itemconfigure(self._win_id, width=max(10, w - left_pad - self._pad_x))
        if outer_bg is not None:
            self._outer_bg = outer_bg
            self.configure(bg=outer_bg)

        self._last_key = None
        w = self.winfo_width() if self.winfo_width() > 4 else self.winfo_reqwidth()
        h = self.winfo_height() if self.winfo_height() > 4 else self.winfo_reqheight()
        self._redesenhar(w, h)

    @staticmethod
    def _propagar_bg(container: tk.Misc, cor: str) -> None:
        for filho in container.winfo_children():
            if getattr(filho, "_ignore_card_bg", False):
                continue
            if isinstance(filho, (tk.Frame, tk.Label)):
                try:
                    filho.configure(bg=cor)
                except Exception:
                    pass
                if isinstance(filho, tk.Frame):
                    RoundedCard._propagar_bg(filho, cor)


class PillBadge(tk.Canvas):
    """Pílula compacta para tags de status, Estase, Elo e contadores da sessão."""

    _VARIANT_MAP: dict[str, Tuple[str, str, str]] = {
        "neutral": (COLORS["neutral_surface"], COLORS["border_strong"], COLORS["text_secondary"]),
        "cyan": ("#062730", COLORS["cyan"], COLORS["cyan"]),
        "gold": ("#241F13", COLORS["gold"], COLORS["gold_hover"]),
        "win": (COLORS["win_surface"], COLORS["win"], COLORS["win_text"]),
        "loss": (COLORS["loss_surface"], COLORS["loss"], COLORS["loss_text"]),
        "warn": (COLORS["warn_surface"], COLORS["warn"], COLORS["warn_text"]),
        "success": ("#09251F", COLORS["success"], COLORS["success_text"]),
    }

    def __init__(
        self,
        parent: tk.Misc,
        text: str = "",
        variant: str = "neutral",
        font_size: int = 8,
        pad_x: int = 9,
        pad_y: int = 2,
        outer_bg: Optional[str] = None,
        dot_color: Optional[str] = None,
        **kwargs,
    ) -> None:
        init_w = kwargs.pop("width", 40)
        init_h = kwargs.pop("height", 20)
        self._outer_bg = outer_bg or _obter_bg_pai(parent, COLORS["bg_card"])
        self._font_spec = tk_font(font_size, "bold")
        self._tk_font = tkfont.Font(family=self._font_spec[0], size=font_size, weight="bold")
        self._pad_x = pad_x
        self._pad_y = pad_y
        self._text = text
        self._variant = variant
        self._dot_color = dot_color
        self._photo: Optional[ImageTk.PhotoImage] = None

        super().__init__(
            parent,
            width=init_w,
            height=init_h,
            bg=self._outer_bg,
            bd=0,
            highlightthickness=0,
            **kwargs,
        )
        self._render()

    def _render(self) -> None:
        fill, border, fg = self._VARIANT_MAP.get(self._variant, self._VARIANT_MAP["neutral"])
        dot_gap = 10 if self._dot_color else 0
        tw = self._tk_font.measure(self._text)
        th = self._tk_font.metrics("linespace")
        w = max(24, tw + self._pad_x * 2 + dot_gap)
        h = max(17, th + self._pad_y * 2)

        self.configure(width=w, height=h)
        img = _render_superficie_arredondada(
            largura=w,
            altura=h,
            raio=h // 2,
            fill=fill,
            outer_bg=self._outer_bg,
            border_color=border,
            border_width=1,
        )
        self._photo = ImageTk.PhotoImage(img, master=self)
        self.delete("all")
        self.create_image(0, 0, anchor="nw", image=self._photo)

        if self._dot_color:
            dx = self._pad_x + 3
            dy = h / 2
            self.create_oval(dx - 3, dy - 3, dx + 3, dy + 3, fill=self._dot_color, outline="")

        tx = self._pad_x + dot_gap + tw / 2
        self.create_text(tx, h / 2, text=self._text, font=self._font_spec, fill=fg)

    def set_badge(
        self,
        text: str,
        variant: Optional[str] = None,
        dot_color: Optional[str] = None,
        outer_bg: Optional[str] = None,
    ) -> None:
        self._text = text
        if variant is not None:
            self._variant = variant
        if dot_color is not None:
            self._dot_color = dot_color
        if outer_bg is not None:
            self._outer_bg = outer_bg
            self.configure(bg=outer_bg)
        self._render()


class RankedButton(tk.Canvas):
    """Botão competitivo (raio 6px) com variantes primary, gold, secondary, ghost e danger."""

    _VARIANTS = {
        "primary": {
            "normal": (COLORS["cyan"], COLORS["cyan_dark"], COLORS["cyan_border"], COLORS["text_on_accent"]),
            "hover": ("#22D3EE", COLORS["cyan"], "#67E8F9", COLORS["text_on_accent"]),
            "press": (COLORS["cyan_dark"], "#0E7490", COLORS["cyan"], COLORS["text_on_accent"]),
        },
        "gold": {
            "normal": (COLORS["gold_btn_top"], COLORS["gold_btn_bottom"], COLORS["gold_hover"], COLORS["text_on_accent"]),
            "hover": (COLORS["gold_hover"], "#B6934E", "#F0E6D2", COLORS["text_on_accent"]),
            "press": ("#A68342", "#88692F", COLORS["gold"], COLORS["text_on_accent"]),
        },
        "secondary": {
            "normal": (COLORS["bg_card"], COLORS["bg_card"], COLORS["border_strong"], COLORS["text_primary"]),
            "hover": (COLORS["bg_card_elevated"], COLORS["bg_card_elevated"], COLORS["gold"], COLORS["gold_hover"]),
            "press": (COLORS["bg_card_alt"], COLORS["bg_card_alt"], COLORS["gold"], COLORS["gold"]),
        },
        "ghost": {
            "normal": (None, None, None, COLORS["text_secondary"]),
            "hover": (COLORS["bg_card_elevated"], COLORS["bg_card_elevated"], COLORS["border_subtle"], COLORS["text_primary"]),
            "press": (COLORS["bg_card_alt"], COLORS["bg_card_alt"], COLORS["border_strong"], COLORS["gold_hover"]),
        },
        "danger": {
            "normal": (COLORS["loss_surface"], COLORS["loss_surface"], COLORS["loss"], COLORS["loss_text"]),
            "hover": ("#2C1728", "#2C1728", "#FB7185", "#FECDD3"),
            "press": ("#1B0F1A", "#1B0F1A", COLORS["loss"], COLORS["loss_text"]),
        },
    }

    def __init__(
        self,
        parent: tk.Misc,
        text: str,
        command: Optional[Callable[[], None]] = None,
        variant: str = "secondary",
        width: Optional[int] = None,
        height: int = 32,
        font_size: int = 9,
        pad_x: int = 12,
        state: str = "normal",
        outer_bg: Optional[str] = None,
        take_focus: bool = True,
        **kwargs,
    ) -> None:
        self._outer_bg = outer_bg or _obter_bg_pai(parent, COLORS["bg_canvas"])
        self._text = text
        self._command = command
        self._variant = variant if variant in self._VARIANTS else "secondary"
        self._fixed_width = width
        self._height = height
        self._pad_x = pad_x
        self._state = state
        self._hovered = False
        self._pressed = False
        self._focused = False
        self._font_spec = tk_font(font_size, "bold")
        self._tk_font = tkfont.Font(family=self._font_spec[0], size=font_size, weight="bold")
        self._photo: Optional[ImageTk.PhotoImage] = None

        super().__init__(
            parent,
            width=width or 80,
            height=height,
            bg=self._outer_bg,
            bd=0,
            highlightthickness=0,
            takefocus=1 if take_focus else 0,
            cursor="hand2" if state == "normal" else "arrow",
            **kwargs,
        )
        self._atualizar_largura()
        self._render()

        self.bind("<Enter>", self._on_enter)
        self.bind("<Leave>", self._on_leave)
        self.bind("<ButtonPress-1>", self._on_press)
        self.bind("<ButtonRelease-1>", self._on_release)
        self.bind("<FocusIn>", self._on_focus_in)
        self.bind("<FocusOut>", self._on_focus_out)
        self.bind("<Return>", lambda _e: self._acionar())
        self.bind("<space>", lambda _e: self._acionar())

    def _atualizar_largura(self) -> None:
        if self._fixed_width is not None:
            w = self._fixed_width
        else:
            w = max(68, self._tk_font.measure(self._text) + self._pad_x * 2)
        self.configure(width=w, height=self._height)

    def _render(self) -> None:
        w = max(24, dim_px(self, "width", self._fixed_width or 72))
        h = self._height
        cfg = self._VARIANTS[self._variant]

        if self._state == "disabled":
            top, bottom, border, fg = (
                COLORS["bg_card_alt"],
                COLORS["bg_card_alt"],
                COLORS["border_subtle"],
                COLORS["text_muted"],
            )
        elif self._pressed:
            top, bottom, border, fg = cfg["press"]
        elif self._hovered:
            top, bottom, border, fg = cfg["hover"]
        else:
            top, bottom, border, fg = cfg["normal"]

        top_efetivo = top if top is not None else self._outer_bg
        bottom_efetivo = bottom if bottom is not None else top_efetivo
        if self._focused and self._state == "normal" and border is None:
            border = COLORS["cyan"]
        elif self._focused and self._state == "normal" and self._variant == "secondary":
            border = COLORS["cyan"]

        img = _render_superficie_arredondada(
            largura=w,
            altura=h,
            raio=RADIUS_BUTTON,
            fill=top_efetivo,
            fill_bottom=bottom_efetivo,
            outer_bg=self._outer_bg,
            border_color=border,
            border_width=1 if border else 0,
        )
        self._photo = ImageTk.PhotoImage(img, master=self)
        self.delete("all")
        self.create_image(0, 0, anchor="nw", image=self._photo)
        offset_y = 1 if self._pressed and self._state == "normal" else 0
        self.create_text(w / 2, h / 2 + offset_y, text=self._text, font=self._font_spec, fill=fg)

    def _on_enter(self, _e: tk.Event) -> None:
        self._hovered = True
        self._render()

    def _on_leave(self, _e: tk.Event) -> None:
        self._hovered = False
        self._pressed = False
        self._render()

    def _on_press(self, _e: tk.Event) -> None:
        if self._state != "normal":
            return
        self._pressed = True
        self._render()

    def _on_release(self, event: tk.Event) -> None:
        estava_pressionado = self._pressed
        self._pressed = False
        self._render()
        if estava_pressionado and self._state == "normal":
            if 0 <= event.x <= self.winfo_width() and 0 <= event.y <= self.winfo_height():
                self._acionar()

    def _on_focus_in(self, _e: tk.Event) -> None:
        self._focused = True
        self._render()

    def _on_focus_out(self, _e: tk.Event) -> None:
        self._focused = False
        self._render()

    def _acionar(self) -> None:
        if self._state == "normal" and callable(self._command):
            self._command()

    def configurar_texto(self, novo_texto: str) -> None:
        self._text = novo_texto
        self._atualizar_largura()
        self._render()

    def configurar_estado(self, novo_estado: str) -> None:
        self._state = novo_estado
        self.configure(cursor="hand2" if novo_estado == "normal" else "arrow")
        if novo_estado != "normal":
            self._hovered = False
            self._pressed = False
        self._render()

    def configurar_variante(self, nova_variante: str) -> None:
        if nova_variante in self._VARIANTS:
            self._variant = nova_variante
            self._render()


class StatusPulseDot(tk.Canvas):
    """Indicador circular com brilho suave e pulso opcional (sem erro ao destruir janela)."""

    _STATE_COLORS = {
        "idle": COLORS["text_muted"],
        "watching": COLORS["cyan"],
        "online": COLORS["cyan"],
        "syncing": COLORS["win"],
        "warn": COLORS["warn"],
        "error": COLORS["loss"],
    }

    def __init__(
        self,
        parent: tk.Misc,
        size: int = 16,
        state: str = "idle",
        pulsing: bool = False,
        outer_bg: Optional[str] = None,
        **kwargs,
    ) -> None:
        self._outer_bg = outer_bg or _obter_bg_pai(parent, COLORS["bg_card"])
        self._size = size
        self._state = state
        self._pulsing = pulsing
        self._phase = 0
        self._after_id: Optional[str] = None
        super().__init__(
            parent,
            width=size,
            height=size,
            bg=self._outer_bg,
            bd=0,
            highlightthickness=0,
            **kwargs,
        )
        self.bind("<Destroy>", self._cancelar_timer)
        self._desenhar()
        if self._pulsing:
            self._tick()

    def _cor_atual(self) -> str:
        return self._STATE_COLORS.get(self._state, COLORS["text_muted"])

    def _desenhar(self) -> None:
        self.delete("all")
        s = self._size
        c = s / 2
        cor = self._cor_atual()
        frac_halo = (0.18, 0.30, 0.42, 0.30)[self._phase % 4] if self._pulsing else 0.22
        cor_halo = interpolar_cor(self._outer_bg, cor, frac_halo)
        r_halo = s * (0.46 if self._phase % 2 else 0.41)
        r_core = s * 0.26
        self.create_oval(c - r_halo, c - r_halo, c + r_halo, c + r_halo, fill=cor_halo, outline="")
        self.create_oval(c - r_core, c - r_core, c + r_core, c + r_core, fill=cor, outline="")

    def _tick(self) -> None:
        if not self._pulsing:
            self._after_id = None
            return
        self._phase = (self._phase + 1) % 4
        try:
            self._desenhar()
            self._after_id = self.after(520, self._tick)
        except tk.TclError:
            self._after_id = None

    def _cancelar_timer(self, _e: Optional[tk.Event] = None) -> None:
        if self._after_id:
            try:
                self.after_cancel(self._after_id)
            except Exception:
                pass
            self._after_id = None

    def set_state(self, state: str, pulsing: Optional[bool] = None, outer_bg: Optional[str] = None) -> None:
        self._state = state
        if outer_bg is not None:
            self._outer_bg = outer_bg
            self.configure(bg=outer_bg)
        if pulsing is not None:
            self._pulsing = pulsing
        self._cancelar_timer()
        self._desenhar()
        if self._pulsing:
            self._tick()


class Tooltip:
    """Tooltip discreto no tema Oceanic Slate com borda ouro e clamp nas bordas da tela."""

    def __init__(
        self,
        widget: tk.Misc,
        text: str,
        delay_ms: int = 380,
        wraplength: int = 290,
        border_color: str = COLORS["gold"],
    ) -> None:
        self._widget = widget
        self._text = text
        self._delay_ms = delay_ms
        self._wraplength = wraplength
        self._border_color = border_color
        self._after_id: Optional[str] = None
        self._tip_win: Optional[tk.Toplevel] = None

        widget.bind("<Enter>", self._agendar, add="+")
        widget.bind("<Leave>", self._esconder, add="+")
        widget.bind("<ButtonPress>", self._esconder, add="+")
        widget.bind("<Destroy>", self._esconder, add="+")

    def atualizar_texto(self, novo_texto: str) -> None:
        self._text = novo_texto
        if self._tip_win is not None:
            for filho in self._tip_win.winfo_children():
                if isinstance(filho, tk.Label):
                    filho.configure(text=novo_texto)

    def _agendar(self, _e: Optional[tk.Event] = None) -> None:
        self._cancelar_agendamento()
        if not self._text:
            return
        self._after_id = self._widget.after(self._delay_ms, self._mostrar)

    def _cancelar_agendamento(self) -> None:
        if self._after_id:
            try:
                self._widget.after_cancel(self._after_id)
            except Exception:
                pass
            self._after_id = None

    def _mostrar(self) -> None:
        if self._tip_win or not self._text:
            return
        try:
            x = self._widget.winfo_rootx() + 14
            y = self._widget.winfo_rooty() + self._widget.winfo_height() + 6
            win = tk.Toplevel(self._widget)
            win.wm_overrideredirect(True)
            win.wm_attributes("-topmost", True)
            win.configure(bg=self._border_color)

            lbl = tk.Label(
                win,
                text=self._text,
                justify="left",
                bg=COLORS["bg_card_alt"],
                fg=COLORS["text_primary"],
                font=tk_font(8, "normal"),
                padx=10,
                pady=7,
                wraplength=self._wraplength,
            )
            lbl.pack(padx=1, pady=1)
            win.update_idletasks()

            sw, sh = win.winfo_screenwidth(), win.winfo_screenheight()
            tw, th = win.winfo_reqwidth(), win.winfo_reqheight()
            if x + tw > sw - 8:
                x = max(8, sw - tw - 8)
            if y + th > sh - 8:
                y = max(8, self._widget.winfo_rooty() - th - 6)
            win.wm_geometry(f"+{x}+{y}")
            self._tip_win = win
        except tk.TclError:
            self._tip_win = None

    def _esconder(self, _e: Optional[tk.Event] = None) -> None:
        self._cancelar_agendamento()
        if self._tip_win is not None:
            try:
                self._tip_win.destroy()
            except Exception:
                pass
            self._tip_win = None
