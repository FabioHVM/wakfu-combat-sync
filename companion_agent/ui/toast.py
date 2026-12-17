import ctypes
import os
import threading
import tkinter as tk
from typing import Callable, Optional

from .theme import COLORS, RADIUS_CARD, tk_font
from .widgets import pontos_retangulo_arredondado as _pontos_retangulo_arredondado

if os.name == "nt":
    from ctypes import wintypes

# Chroma key exclusivo para cantos arredondados reais no Windows (diferente de bg_canvas/bg_card)
_CHROMA_KEY = "#010203"
_COR_CARD = COLORS["bg_card"]
_COR_BORDA = COLORS["border_strong"]
_COR_TEXTO = COLORS["text_primary"]
_COR_SUBTEXTO = COLORS["text_secondary"]
_COR_MUTED = COLORS["text_muted"]

_COR_OURO = COLORS["gold"]
_COR_CIANO = COLORS["cyan"]
_COR_VERDE = COLORS["success"]
_COR_VERDE_TXT = COLORS["success_text"]
_COR_VERMELHO = COLORS["loss"]
_COR_VERMELHO_TXT = COLORS["loss_text"]
_COR_AMBAR = COLORS["warn"]
_COR_AMBAR_TXT = COLORS["warn_text"]
_COR_CELESTE = COLORS["win_text"]

_ESTILOS_TIPO = {
    "ranked": {"accent": _COR_OURO, "border": "#7A6228", "kicker_fg": COLORS["gold_hover"]},
    "pvp": {"accent": _COR_CIANO, "border": COLORS["cyan_dark"], "kicker_fg": _COR_CIANO},
    "common": {"accent": COLORS["win"], "border": "#1E40AF", "kicker_fg": _COR_CELESTE},
    "ok": {"accent": _COR_VERDE, "border": "#15803D", "kicker_fg": _COR_VERDE_TXT},
    "warning": {"accent": _COR_AMBAR, "border": "#92400E", "kicker_fg": _COR_AMBAR_TXT},
    "error": {"accent": _COR_VERMELHO, "border": "#9F1239", "kicker_fg": _COR_VERMELHO_TXT},
    "info": {"accent": _COR_CIANO, "border": _COR_BORDA, "kicker_fg": _COR_CIANO},
}

_TOAST_LARGURA = 340
_TOAST_RAIO = RADIUS_CARD
_TOAST_MARGEM_DIR = 16
_TOAST_MARGEM_INF = 12
_TOAST_GAP = 8
_ALPHA_ALVO = 0.96
_FADE_STEP_MS = 20


def _encurtar(texto: str, limite: int) -> str:
    limpo = " ".join(str(texto or "").split())
    if len(limpo) <= limite:
        return limpo
    return limpo[: max(1, limite - 1)].rstrip() + "…"


def _pontos_retangulo_arredondado(
    x1: float, y1: float, x2: float, y2: float, r: float, passos: int = 8
) -> list[float]:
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


def _obter_area_util(root: tk.Misc) -> tuple[int, int, int, int]:
    """Retorna (left, top, right, bottom) descontando a barra de tarefas do Windows."""
    if os.name == "nt":
        try:
            rect = wintypes.RECT()
            spi_getworkarea = 48
            if ctypes.windll.user32.SystemParametersInfoW(spi_getworkarea, 0, ctypes.byref(rect), 0):
                return int(rect.left), int(rect.top), int(rect.right), int(rect.bottom)
        except Exception:
            pass
    try:
        return 0, 0, int(root.winfo_screenwidth()), max(200, int(root.winfo_screenheight()) - 48)
    except (RuntimeError, tk.TclError):
        return 0, 0, 1280, 672


def _aplicar_estilo_nao_ativavel_windows(janela: tk.Toplevel) -> None:
    """Impede o toast de roubar foco do jogo ou aparecer no Alt+Tab / taskbar."""
    if os.name != "nt":
        return
    try:
        janela.update_idletasks()
        hwnd_raw = 0
        try:
            hwnd_raw = int(janela.wm_frame(), 16)
        except (ValueError, tk.TclError):
            hwnd_raw = 0
        if not hwnd_raw:
            hwnd_raw = ctypes.windll.user32.GetParent(janela.winfo_id()) or janela.winfo_id()

        user32 = ctypes.windll.user32
        gwl_exstyle = -20
        ws_ex_toolwindow = 0x00000080
        ws_ex_noactivate = 0x08000000
        swp_nosize = 0x0001
        swp_nomove = 0x0002
        swp_noactivate = 0x0010
        swp_framechanged = 0x0020

        get_long = getattr(user32, "GetWindowLongPtrW", user32.GetWindowLongW)
        set_long = getattr(user32, "SetWindowLongPtrW", user32.SetWindowLongW)
        get_long.argtypes = [wintypes.HWND, ctypes.c_int]
        get_long.restype = ctypes.c_ssize_t
        set_long.argtypes = [wintypes.HWND, ctypes.c_int, ctypes.c_ssize_t]
        set_long.restype = ctypes.c_ssize_t
        user32.SetWindowPos.argtypes = [
            wintypes.HWND,
            wintypes.HWND,
            ctypes.c_int,
            ctypes.c_int,
            ctypes.c_int,
            ctypes.c_int,
            wintypes.UINT,
        ]
        user32.SetWindowPos.restype = wintypes.BOOL

        hwnd = wintypes.HWND(hwnd_raw)
        estilo = get_long(hwnd, gwl_exstyle)
        set_long(hwnd, gwl_exstyle, estilo | ws_ex_toolwindow | ws_ex_noactivate)
        user32.SetWindowPos(
            hwnd,
            wintypes.HWND(-1),
            0, 0, 0, 0,
            swp_nomove | swp_nosize | swp_noactivate | swp_framechanged,
        )
    except Exception:
        pass


class _ToastWindow:
    def __init__(
        self,
        root: tk.Misc,
        *,
        titulo: str,
        subtitulo: str,
        kicker: str,
        tipo: str,
        pills: list[tuple[str, str, str, str]],
        duracao_ms: int,
        on_click: Optional[Callable[[], None]],
        ao_fechar: Callable[["_ToastWindow"], None],
    ):
        self._root = root
        self._duracao_ms = max(1200, int(duracao_ms))
        self._on_click = on_click
        self._ao_fechar = ao_fechar
        self._fechando = False
        self._destruido = False
        self._alpha = 0.0
        self._after_anim: Optional[str] = None
        self._after_auto: Optional[str] = None
        self._hover = False
        self._pos_x = 0
        self._pos_y = 0

        estilo = _ESTILOS_TIPO.get(tipo, _ESTILOS_TIPO["info"])
        self._accent = estilo["accent"]
        self._border = estilo["border"]
        self._kicker_fg = estilo["kicker_fg"]

        self.win = tk.Toplevel(root)
        self.win.withdraw()
        self.win.overrideredirect(True)
        try:
            self.win.attributes("-topmost", True)
        except tk.TclError:
            pass
        try:
            self.win.attributes("-alpha", 0.0)
        except tk.TclError:
            pass

        usa_transparencia = False
        if os.name == "nt":
            try:
                self.win.configure(bg=_CHROMA_KEY)
                self.win.wm_attributes("-transparentcolor", _CHROMA_KEY)
                usa_transparencia = True
            except tk.TclError:
                usa_transparencia = False

        bg_canvas = _CHROMA_KEY if usa_transparencia else _COR_CARD
        if not usa_transparencia:
            self.win.configure(bg=_COR_CARD)

        self.canvas = tk.Canvas(
            self.win,
            width=_TOAST_LARGURA,
            height=84,
            bg=bg_canvas,
            highlightthickness=0,
            bd=0,
            cursor="hand2",
        )
        self.canvas.pack(fill="both", expand=True)

        self.largura = _TOAST_LARGURA
        self.altura = self._desenhar_conteudo(titulo, subtitulo, kicker, pills)
        self.canvas.configure(height=self.altura)
        self._desenhar_fundo()

        self.canvas.bind("<Enter>", self._on_enter)
        self.canvas.bind("<Leave>", self._on_leave)
        self.canvas.bind("<ButtonRelease-1>", self._on_release)

    def _desenhar_conteudo(
        self,
        titulo: str,
        subtitulo: str,
        kicker: str,
        pills: list[tuple[str, str, str, str]],
    ) -> int:
        c = self.canvas
        x_ini = 18
        w_texto = self.largura - 36

        self._close_id = c.create_text(
            self.largura - 16,
            17,
            text="×",
            fill=_COR_MUTED,
            font=tk_font(12, "bold"),
            anchor="center",
            tags="close_btn",
        )

        cur_x = x_ini
        if kicker:
            kid = c.create_text(
                cur_x,
                16,
                text=kicker.upper(),
                fill=self._kicker_fg,
                font=tk_font(7, "bold"),
                anchor="w",
            )
            kb = c.bbox(kid)
            cur_x = (kb[2] if kb else cur_x + 70) + 8

        limite_pills = self.largura - 34
        for texto_pill, fg, bg, borda in pills[:3]:
            tid = c.create_text(
                0,
                0,
                text=texto_pill,
                fill=fg,
                font=tk_font(7, "bold"),
                anchor="center",
            )
            tb = c.bbox(tid)
            tw = (tb[2] - tb[0]) if tb else len(texto_pill) * 5
            pw = tw + 12
            ph = 15
            if cur_x + pw > limite_pills:
                c.delete(tid)
                continue
            pts = _pontos_retangulo_arredondado(
                cur_x, 16 - (ph / 2.0), cur_x + pw, 16 + (ph / 2.0), ph / 2.0, passos=5
            )
            bid = c.create_polygon(pts, fill=bg, outline=borda, width=1, tags="pill_bg")
            c.coords(tid, cur_x + (pw / 2.0), 16)
            c.tag_lower(bid, tid)
            cur_x += pw + 5

        tid_titulo = c.create_text(
            x_ini,
            29,
            text=_encurtar(titulo, 52),
            fill=_COR_TEXTO,
            font=tk_font(10, "bold"),
            anchor="nw",
            width=w_texto,
        )
        tb_titulo = c.bbox(tid_titulo)
        y_sub = (tb_titulo[3] if tb_titulo else 46) + 3

        fim_y = y_sub
        if subtitulo:
            sid = c.create_text(
                x_ini,
                y_sub,
                text=_encurtar(subtitulo, 92),
                fill=_COR_SUBTEXTO,
                font=tk_font(8, "normal"),
                anchor="nw",
                width=w_texto,
            )
            sb = c.bbox(sid)
            fim_y = sb[3] if sb else y_sub + 14

        return max(70, int(fim_y) + 12)

    def _desenhar_fundo(self) -> None:
        c = self.canvas
        c.delete("toast_bg")
        pts = _pontos_retangulo_arredondado(1, 1, self.largura - 2, self.altura - 2, _TOAST_RAIO)
        c.create_polygon(
            pts,
            fill=_COR_CARD,
            outline=self._border,
            width=1,
            tags="toast_bg",
        )
        pts_accent = _pontos_retangulo_arredondado(
            5, 11, 8.5, max(16, self.altura - 11), 2, passos=4
        )
        c.create_polygon(pts_accent, fill=self._accent, outline="", tags="toast_bg")
        c.tag_lower("toast_bg")

    def posicionar(self, x: int, y: int) -> None:
        self._pos_x = int(x)
        self._pos_y = int(y)
        if not self._destruido:
            try:
                self.win.geometry(f"{self.largura}x{self.altura}+{self._pos_x}+{self._pos_y}")
            except tk.TclError:
                pass

    def exibir(self) -> None:
        if self._destruido:
            return
        try:
            self.win.update_idletasks()
            _aplicar_estilo_nao_ativavel_windows(self.win)
            self.win.deiconify()
            self.win.lift()
        except tk.TclError:
            self.destruir_agora()
            return
        self._animar_entrada()

    def _cancelar_timers(self) -> None:
        if self._after_anim:
            try:
                self._root.after_cancel(self._after_anim)
            except (RuntimeError, tk.TclError):
                pass
            self._after_anim = None
        if self._after_auto:
            try:
                self._root.after_cancel(self._after_auto)
            except (RuntimeError, tk.TclError):
                pass
            self._after_auto = None

    def _agendar(self, delay_ms: int, fn: Callable[[], None]) -> Optional[str]:
        try:
            return self._root.after(delay_ms, fn)
        except (RuntimeError, tk.TclError):
            return None

    def _set_alpha(self, valor: float) -> None:
        self._alpha = max(0.0, min(_ALPHA_ALVO, valor))
        if not self._destruido:
            try:
                self.win.attributes("-alpha", self._alpha)
            except tk.TclError:
                pass

    def _animar_entrada(self) -> None:
        if self._fechando or self._destruido:
            return
        proximo = self._alpha + 0.16
        if proximo >= _ALPHA_ALVO:
            self._set_alpha(_ALPHA_ALVO)
            self._after_anim = None
            if not self._hover:
                self._after_auto = self._agendar(self._duracao_ms, self.fechar)
            return
        self._set_alpha(proximo)
        self._after_anim = self._agendar(_FADE_STEP_MS, self._animar_entrada)

    def _animar_saida(self) -> None:
        if self._destruido:
            return
        proximo = self._alpha - 0.14
        if proximo <= 0.02:
            self.destruir_agora()
            return
        self._set_alpha(proximo)
        self._after_anim = self._agendar(_FADE_STEP_MS, self._animar_saida)

    def _on_enter(self, _event=None) -> None:
        self._hover = True
        if self._after_auto:
            try:
                self._root.after_cancel(self._after_auto)
            except (RuntimeError, tk.TclError):
                pass
            self._after_auto = None
        if not self._destruido:
            self.canvas.itemconfigure(self._close_id, fill=_COR_TEXTO)

    def _on_leave(self, _event=None) -> None:
        self._hover = False
        if not self._destruido:
            self.canvas.itemconfigure(self._close_id, fill=_COR_MUTED)
        if not self._fechando and not self._destruido and self._after_anim is None:
            self._after_auto = self._agendar(2000, self.fechar)

    def _on_release(self, event) -> None:
        clicou_fechar = event.x >= (self.largura - 30) and event.y <= 30
        if not clicou_fechar and callable(self._on_click):
            try:
                self._on_click()
            except Exception:
                pass
        self.fechar()

    def fechar(self) -> None:
        if self._fechando or self._destruido:
            return
        self._fechando = True
        self._cancelar_timers()
        self._ao_fechar(self)
        self._animar_saida()

    def destruir_agora(self) -> None:
        if self._destruido:
            return
        self._destruido = True
        self._fechando = True
        self._cancelar_timers()
        self._ao_fechar(self)
        try:
            self.win.destroy()
        except tk.TclError:
            pass


class ToastManager:
    """Gerencia toasts flutuantes empilhados no canto inferior direito sem roubar foco."""

    def __init__(
        self,
        root: tk.Misc,
        *,
        habilitado: bool = True,
        max_visiveis: int = 3,
        duracao_padrao_ms: int = 5200,
        exibir_duplicados: bool = False,
        exibir_ignorados: bool = False,
        ao_clicar_toast: Optional[Callable[[], None]] = None,
    ):
        self._root = root
        self.habilitado = bool(habilitado)
        self.max_visiveis = max(1, int(max_visiveis))
        self.duracao_padrao_ms = int(duracao_padrao_ms)
        self.exibir_duplicados = bool(exibir_duplicados)
        self.exibir_ignorados = bool(exibir_ignorados)
        self._ao_clicar_toast = ao_clicar_toast
        self._ativos: list[_ToastWindow] = []

    def definir_habilitado(self, habilitado: bool) -> None:
        self.habilitado = bool(habilitado)
        if not self.habilitado:
            self.fechar_todos()

    def _executar_na_ui(self, fn: Callable[[], None]) -> None:
        if threading.current_thread() is threading.main_thread():
            fn()
            return
        try:
            self._root.after(0, fn)
        except (RuntimeError, tk.TclError):
            pass

    def _remover_e_reposicionar(self, toast: _ToastWindow) -> None:
        if toast in self._ativos:
            self._ativos.remove(toast)
            self._reposicionar()

    def _reposicionar(self) -> None:
        _left, _top, right, bottom = _obter_area_util(self._root)
        x = right - _TOAST_LARGURA - _TOAST_MARGEM_DIR
        y_cursor = bottom - _TOAST_MARGEM_INF
        for toast in reversed(self._ativos):
            y_cursor -= toast.altura
            toast.posicionar(x, y_cursor)
            y_cursor -= _TOAST_GAP

    def mostrar(
        self,
        titulo: str,
        subtitulo: str = "",
        *,
        tipo: str = "info",
        kicker: str = "",
        pills: Optional[list[tuple[str, str, str, str]]] = None,
        duracao_ms: Optional[int] = None,
        on_click: Optional[Callable[[], None]] = None,
    ) -> None:
        if not self.habilitado:
            return

        def _criar():
            if not self.habilitado:
                return
            try:
                if not self._root.winfo_exists():
                    return
            except (RuntimeError, tk.TclError):
                return

            while len(self._ativos) >= self.max_visiveis:
                antigo = self._ativos.pop(0)
                antigo.destruir_agora()

            toast = _ToastWindow(
                self._root,
                titulo=titulo,
                subtitulo=subtitulo,
                kicker=kicker,
                tipo=tipo,
                pills=list(pills or []),
                duracao_ms=duracao_ms if duracao_ms is not None else self.duracao_padrao_ms,
                on_click=on_click if on_click is not None else self._ao_clicar_toast,
                ao_fechar=self._remover_e_reposicionar,
            )
            self._ativos.append(toast)
            self._reposicionar()
            toast.exibir()

        self._executar_na_ui(_criar)

    def mostrar_resultado_combate(
        self,
        status: str,
        msg: str,
        categoria: str,
        meta: Optional[dict] = None,
        contexto_log: Optional[dict] = None,
    ) -> None:
        """Formata e exibe toast pós-luta a partir de `enviar_combate_bruto_com_metadados`."""
        if not self.habilitado:
            return
        if status == "ignorado" and not self.exibir_ignorados:
            return
        if status == "duplicado" and not self.exibir_duplicados:
            return

        info = meta if isinstance(meta, dict) else {}
        ctx = contexto_log if isinstance(contexto_log, dict) else {}
        cat = str(categoria or info.get("categoria") or "common").strip().casefold()
        total_lote = int(info.get("total_lote") or 1)
        dungeon = str(info.get("dungeon_name") or "").strip()
        venceu = info.get("venceu")

        estase = info.get("stasis_level")
        if estase is None and cat in ("pvm_ranked", "ranked"):
            estase = ctx.get("estase")

        nivel_mod = info.get("nivel_modulado")
        if nivel_mod is None and ctx.get("esta_modulado"):
            nivel_mod = ctx.get("nivel_modulado")

        pills: list[tuple[str, str, str, str]] = []
        if status == "ok":
            if venceu is True:
                pills.append(("VITÓRIA", _COR_VERDE_TXT, "#09251F", _COR_VERDE))
            elif venceu is False:
                pills.append(("DERROTA", _COR_VERMELHO_TXT, COLORS["loss_surface"], _COR_VERMELHO))
            if isinstance(estase, int) and estase > 0:
                pills.append((f"E{estase}", COLORS["gold_hover"], "#241F13", _COR_OURO))
            if isinstance(nivel_mod, int) and nivel_mod > 0:
                pills.append((f"MOD {nivel_mod}", _COR_CIANO, "#062730", _COR_CIANO))

            if cat == "pvp":
                kicker = "PvP Competitivo"
                tipo = "pvp"
                titulo = f"{total_lote} partidas PvP enviadas" if total_lote > 1 else "Partida PvP enviada"
                subtitulo = "Sincronizada na nuvem • registro PvP"
            elif cat in ("pvm_ranked", "ranked"):
                kicker = "PvM Rankeado"
                tipo = "ranked"
                titulo = f"{total_lote} partidas enviadas" if total_lote > 1 else (dungeon or "Partida rankeada enviada")
                subtitulo = "Sincronizada na nuvem • Elo em atualização"
            else:
                kicker = "Luta Comum"
                tipo = "common"
                titulo = f"{total_lote} lutas registradas" if total_lote > 1 else (dungeon or "Combate registrado")
                subtitulo = "Salvo no seu histórico do TikTatics"
        elif status == "duplicado":
            kicker = "Já Sincronizada"
            tipo = "info"
            titulo = dungeon or "Partida ignorada (duplicada)"
            subtitulo = "Esta luta já estava registrada na conta."
        elif status == "erro":
            na_fila = "fila offline" in str(msg or "").lower()
            kicker = "Salvo na Fila Offline" if na_fila else "Erro de Envio"
            tipo = "warning" if na_fila else "error"
            titulo = "Sem conexão — reenvio agendado" if na_fila else "Falha ao enviar combate"
            subtitulo = _encurtar(msg, 88)
        else:
            kicker = "Log Ignorado"
            tipo = "info"
            titulo = "Combate sem dados suficientes"
            subtitulo = _encurtar(msg, 88)

        self.mostrar(titulo, subtitulo, tipo=tipo, kicker=kicker, pills=pills)

    def fechar_todos(self) -> None:
        def _fechar():
            for toast in list(self._ativos):
                toast.destruir_agora()
            self._ativos.clear()

        self._executar_na_ui(_fechar)
