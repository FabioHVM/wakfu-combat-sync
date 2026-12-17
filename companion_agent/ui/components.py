"""Componentes compostos da UI: badges fluidos, faixa V/D com slots fantasma, donut, KPIs e campos."""

from __future__ import annotations

import tkinter as tk
from typing import Callable

from PIL import Image, ImageDraw, ImageTk

from .icons import para_photoimage
from .theme import COLORS, RADIUS_CARD_INNER, RADIUS_INPUT, tk_font
from .widgets import RoundedCard, Tooltip, dim_px, pontos_retangulo_arredondado

_LANCZOS = getattr(Image, "Resampling", Image).LANCZOS


class ResponsivePillFlow(tk.Frame):
    """Container fluido que quebra pílulas automaticamente em múltiplas linhas."""

    def __init__(self, parent: tk.Widget, *, bg: str = COLORS["bg_card"], gap_x: int = 6, gap_y: int = 4):
        super().__init__(parent, bg=bg, height=22)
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
            if dim_px(self, "height", 0) != 1:
                self.configure(height=1)
            return

        x = 0
        y = 0
        altura_linha = 0

        for item in self._items:
            if not item.winfo_exists():
                continue
            w = max(item.winfo_reqwidth(), dim_px(item, "width", 40))
            h = max(item.winfo_reqheight(), dim_px(item, "height", 20))

            if x > 0 and (x + w) > largura_max:
                x = 0
                y += altura_linha + self._gap_y
                altura_linha = 0

            item.place(x=x, y=y)
            x += w + self._gap_x
            altura_linha = max(altura_linha, h)

        altura_total = max(22, y + altura_linha)
        if dim_px(self, "height", 0) != altura_total:
            self.configure(height=altura_total)


class MatchHistoryStrip(tk.Frame):
    """Faixa de 12 slots V/D com chips preenchidos (MVP/SVP) e slots fantasma para vagas livres."""

    def __init__(
        self,
        parent: tk.Widget,
        *,
        bg: str = COLORS["bg_card"],
        max_slots: int = 12,
        ao_focar_partida: Callable[[dict | None], None] | None = None,
    ):
        super().__init__(parent, bg=bg, height=22)
        self._bg = bg
        self._max_slots = max_slots
        self._ao_focar = ao_focar_partida
        self._items: list[tk.Canvas] = []
        self._chip_size = 21
        self._gap_x = 4
        self._gap_y = 3
        self.bind("<Configure>", self._organizar)

    def set_partidas(self, partidas: list[dict]):
        for antigo in self._items:
            if antigo.winfo_exists():
                antigo.destroy()
        self._items = []

        s = self._chip_size
        pts = pontos_retangulo_arredondado(1, 1, s - 2, s - 2, 5, passos=5)
        recentes = list(partidas or [])[: self._max_slots]

        for idx in range(self._max_slots):
            if idx < len(recentes):
                partida = recentes[idx]
                venceu = bool(partida.get("venceu"))
                eh_mvp = bool(partida.get("mvp"))
                eh_svp = bool(partida.get("svp"))

                fill = COLORS["win_surface"] if venceu else COLORS["loss_surface"]
                border = (
                    COLORS["gold"]
                    if eh_mvp
                    else (COLORS["cyan"] if eh_svp else (COLORS["win"] if venceu else COLORS["loss"]))
                )
                fg = COLORS["win_text"] if venceu else COLORS["loss_text"]
                hover_fill = "#162E57" if venceu else "#311B2E"
                letra = "V" if venceu else "D"

                chip = tk.Canvas(
                    self, width=s, height=s, bg=self._bg, highlightthickness=0, bd=0, cursor="hand2"
                )
                bg_id = chip.create_polygon(
                    pts, fill=fill, outline=border, width=1.4 if (eh_mvp or eh_svp) else 1
                )
                chip.create_text(s / 2, s / 2, text=letra, fill=fg, font=tk_font(8, "bold"), anchor="center")
                if eh_mvp:
                    chip.create_oval(s - 6, 2, s - 2, 6, fill=COLORS["gold"], outline=self._bg, width=0.5)
                elif eh_svp:
                    chip.create_oval(s - 6, 2, s - 2, 6, fill=COLORS["cyan"], outline=self._bg, width=0.5)

                def _enter(_e, c=chip, bid=bg_id, hf=hover_fill, p=partida):
                    if c.winfo_exists():
                        c.itemconfigure(bid, fill=hf)
                    if callable(self._ao_focar):
                        self._ao_focar(p)

                def _leave(_e, c=chip, bid=bg_id, nf=fill):
                    if c.winfo_exists():
                        c.itemconfigure(bid, fill=nf)
                    if callable(self._ao_focar):
                        self._ao_focar(None)
            else:
                chip = tk.Canvas(self, width=s, height=s, bg=self._bg, highlightthickness=0, bd=0)
                bg_id = chip.create_polygon(
                    pts, fill=COLORS["bg_input"], outline=COLORS["border_subtle"], width=1
                )
                chip.create_line(
                    s / 2 - 3, s / 2, s / 2 + 3, s / 2, fill=COLORS["border_strong"], width=1
                )
                meta_vazio = {"_slot_vazio": True, "slot": idx + 1}

                def _enter(_e, c=chip, bid=bg_id, p=meta_vazio):
                    if c.winfo_exists():
                        c.itemconfigure(bid, outline=COLORS["border_strong"])
                    if callable(self._ao_focar):
                        self._ao_focar(p)

                def _leave(_e, c=chip, bid=bg_id):
                    if c.winfo_exists():
                        c.itemconfigure(bid, outline=COLORS["border_subtle"])
                    if callable(self._ao_focar):
                        self._ao_focar(None)

            chip.bind("<Enter>", _enter)
            chip.bind("<Leave>", _leave)
            self._items.append(chip)

        self.after_idle(self._organizar)

    def _organizar(self, _event=None):
        if not self._items:
            if dim_px(self, "height", 0) != 4:
                self.configure(height=4)
            return
        largura_max = max(self.winfo_width(), 200)
        s = self._chip_size
        x = 0
        y = 0
        for chip in self._items:
            if not chip.winfo_exists():
                continue
            if x > 0 and (x + s) > largura_max:
                x = 0
                y += s + self._gap_y
            chip.place(x=x, y=y)
            x += s + self._gap_x
        altura_total = y + s
        if dim_px(self, "height", 0) != altura_total:
            self.configure(height=altura_total)


def renderizar_donut_hd(
    total_lutas: int,
    vitorias: int,
    derrotas: int,
    tamanho: int = 108,
    master: tk.Misc | None = None,
) -> ImageTk.PhotoImage:
    """Gráfico donut anti-serrilhado com anel fino (9px) para mais respiro interno."""
    escala = 4
    s = tamanho * escala
    img = Image.new("RGBA", (s, s), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)

    pad = 4 * escala
    bbox = (pad, pad, s - pad, s - pad)
    espessura = 9 * escala

    if total_lutas <= 0:
        draw.pieslice(bbox, start=0, end=360, fill=COLORS["border_strong"])
    elif derrotas <= 0:
        draw.pieslice(bbox, start=0, end=360, fill=COLORS["win"])
    elif vitorias <= 0:
        draw.pieslice(bbox, start=0, end=360, fill=COLORS["loss"])
    else:
        ang_v = (vitorias / total_lutas) * 360.0
        draw.pieslice(bbox, start=-90, end=-90 + ang_v, fill=COLORS["win"])
        draw.pieslice(bbox, start=-90 + ang_v, end=270, fill=COLORS["loss"])

    inner_pad = pad + espessura
    draw.pieslice(
        (inner_pad, inner_pad, s - inner_pad, s - inner_pad),
        start=0,
        end=360,
        fill=(0, 0, 0, 0),
    )

    return para_photoimage(img.resize((tamanho, tamanho), _LANCZOS), master=master)


def desenhar_barra_elo(canvas: tk.Canvas, pct: int, cor: str) -> None:
    """Desenha barra arredondada de progresso para o próximo Elo com divisórias."""
    canvas.delete("all")
    largura = max(canvas.winfo_width(), 200)
    altura = 9

    pts_track = pontos_retangulo_arredondado(0, 0, largura - 1, altura - 1, 4.5, passos=5)
    canvas.create_polygon(pts_track, fill=COLORS["bg_input"], outline=COLORS["border_strong"], width=1)

    pct_clamped = max(0, min(100, int(pct)))
    preenchimento = max(9 if pct_clamped > 0 else 0, int(((largura - 2) * pct_clamped) / 100))
    if preenchimento > 0:
        pts_fill = pontos_retangulo_arredondado(1, 1, preenchimento, altura - 2, 3.5, passos=5)
        canvas.create_polygon(pts_fill, fill=cor, outline="")

    for step in (0.2, 0.4, 0.6, 0.8):
        sx = int(largura * step)
        canvas.create_line(sx, 1, sx, altura - 1, fill=COLORS["bg_card_alt"], width=1)


def desenhar_barra_split_elo(canvas: tk.Canvas, v_dg: int, v_ub: int) -> None:
    """Mini barra proporcional mostrando vitórias de Calabouço (azul) vs. Chefe Supremo (ouro)."""
    canvas.delete("all")
    largura = max(canvas.winfo_width(), 200)
    altura = 6

    pts_track = pontos_retangulo_arredondado(0, 0, largura - 1, altura - 1, 3, passos=4)
    canvas.create_polygon(pts_track, fill=COLORS["bg_input"], outline=COLORS["border_subtle"], width=1)

    total = max(0, int(v_dg)) + max(0, int(v_ub))
    if total <= 0:
        return

    w_dg = int(((largura - 2) * max(0, int(v_dg))) / total)
    if v_dg > 0 and w_dg > 0:
        pts_dg = pontos_retangulo_arredondado(1, 1, max(4, w_dg), altura - 2, 2.5, passos=4)
        canvas.create_polygon(pts_dg, fill=COLORS["win"], outline="")
    if v_ub > 0:
        x_ini = max(1, w_dg + (1 if w_dg > 0 else 0))
        if x_ini < largura - 2:
            pts_ub = pontos_retangulo_arredondado(x_ini, 1, largura - 2, altura - 2, 2.5, passos=4)
            canvas.create_polygon(pts_ub, fill=COLORS["gold"], outline="")


def criar_tile_kpi(
    parent: tk.Widget,
    rotulo: str,
    valor_inicial: str = "—",
    *,
    cor_valor: str = COLORS["text_muted"],
    bg_parent: str = COLORS["bg_card"],
    tooltip_texto: str = "",
) -> tuple[RoundedCard, tk.Label, list[Tooltip]]:
    """Cria tile compacto para o grid 2x2 de KPIs (rótulo micro acima, valor em destaque abaixo)."""
    tile = RoundedCard(
        parent,
        bg_fill=COLORS["bg_input"],
        border_color=COLORS["border_subtle"],
        radius=RADIUS_CARD_INNER,
        pad_x=9,
        pad_y=5,
        outer_bg=bg_parent,
        auto_height=False,
        width=92,
        height=50,
    )

    inner = tk.Frame(tile.body, bg=tile.body_bg)
    inner.pack(expand=True, fill="x")

    lbl_rotulo = tk.Label(
        inner,
        text=rotulo.upper(),
        font=tk_font(7, "bold"),
        fg=COLORS["text_muted"],
        bg=tile.body_bg,
        anchor="w",
    )
    lbl_rotulo.pack(fill="x")

    lbl_valor = tk.Label(
        inner,
        text=valor_inicial,
        font=tk_font(12, "bold"),
        fg=cor_valor,
        bg=tile.body_bg,
        anchor="w",
    )
    lbl_valor.pack(fill="x", pady=(1, 0))

    tooltips = [
        Tooltip(w, tooltip_texto) for w in (tile, tile.body, inner, lbl_rotulo, lbl_valor)
    ]
    return tile, lbl_valor, tooltips


def criar_campo_texto(
    parent: tk.Widget,
    rotulo: str,
    *,
    show: str = "",
    pad_bottom: int = 8,
    bg_parent: str = COLORS["bg_card"],
) -> tk.Entry:
    """Input embutido em `RoundedCard` com realce ciano ao receber foco."""
    tk.Label(
        parent,
        text=rotulo,
        font=tk_font(9, "bold"),
        fg=COLORS["text_primary"],
        bg=bg_parent,
        anchor="w",
    ).pack(fill="x")

    campo_card = RoundedCard(
        parent,
        bg_fill=COLORS["bg_input"],
        border_color=COLORS["border_strong"],
        radius=RADIUS_INPUT,
        pad_x=8,
        pad_y=5,
        outer_bg=bg_parent,
    )
    campo_card.pack(fill="x", pady=(3, pad_bottom))

    entry = tk.Entry(
        campo_card.body,
        show=show,
        font=tk_font(10, "normal"),
        bg=COLORS["bg_input"],
        fg=COLORS["text_primary"],
        insertbackground=COLORS["cyan"],
        relief="flat",
        bd=1,
    )
    entry.pack(fill="x")
    entry.bind("<FocusIn>", lambda _e, c=campo_card: c.configurar_estilo(border_color=COLORS["cyan"]))
    entry.bind("<FocusOut>", lambda _e, c=campo_card: c.configurar_estilo(border_color=COLORS["border_strong"]))
    return entry


def criar_seletor_personagem(
    parent: tk.Widget,
    nome_atual: str,
    nomes: list[str],
    on_select: Callable[[str], None],
) -> tk.Frame:
    """Dropdown limpo com `Menubutton` (sem o ícone cinza nativo do `OptionMenu`)."""
    borda = tk.Frame(parent, bg=COLORS["border_strong"], padx=1, pady=1)
    mb = tk.Menubutton(
        borda,
        text=f"{nome_atual} ▾",
        indicatoron=False,
        font=tk_font(8, "bold"),
        bg=COLORS["bg_card_elevated"],
        fg=COLORS["gold_hover"],
        activebackground=COLORS["bg_card_alt"],
        activeforeground=COLORS["text_primary"],
        highlightthickness=0,
        relief="flat",
        bd=0,
        padx=8,
        pady=1,
        cursor="hand2",
    )
    popup = tk.Menu(
        mb,
        tearoff=0,
        bg=COLORS["bg_card_elevated"],
        fg=COLORS["text_primary"],
        activebackground=COLORS["cyan"],
        activeforeground=COLORS["text_on_accent"],
        font=tk_font(8, "normal"),
    )
    for nome in nomes:
        popup.add_command(label=nome, command=lambda n=nome: on_select(n))
    mb.configure(menu=popup)
    mb.bind("<Enter>", lambda _e: borda.configure(bg=COLORS["gold"]))
    mb.bind("<Leave>", lambda _e: borda.configure(bg=COLORS["border_strong"]))
    mb.pack()
    return borda
