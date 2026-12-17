"""Telas de autenticação: Login, Recuperação de Senha e Cadastro."""

from __future__ import annotations

import threading
import tkinter as tk
from typing import TYPE_CHECKING

from runtime_helpers import servidor_padrao
from .components import criar_campo_texto
from .theme import COLORS, RADIUS_CARD, tk_font
from .widgets import RankedButton, RoundedCard

if TYPE_CHECKING:
    from agent_main import WakfuCompanionApp


def construir_tela_login(app: "WakfuCompanionApp") -> None:
    app._limpar_container()
    app._tela_atual = "login"
    w_log, h_log = app._escalar_dimensao(460, 445)
    app.root.minsize(*app._escalar_dimensao(420, 420))
    app.root.geometry(f"{w_log}x{h_log}")
    btn_w = max(240, w_log - 24 - 36 - 4)

    app._header_dot.set_state("idle", pulsing=False)
    app._header_dot_tip.atualizar_texto("Desconectado — faça login para iniciar o sync.")

    wrapper = tk.Frame(app.container, bg=COLORS["bg_canvas"])
    wrapper.pack(fill="both", expand=True)

    card = RoundedCard(
        wrapper,
        bg_fill=COLORS["bg_card"],
        border_color=COLORS["border_strong"],
        accent_bar_color=COLORS["gold"],
        radius=RADIUS_CARD,
        pad_x=18,
        pad_y=14,
        outer_bg=COLORS["bg_canvas"],
    )
    card.pack(fill="x", pady=(4, 8))

    tk.Label(
        card.body,
        text="ACESSO AO PAINEL RANKEADO",
        font=tk_font(10, "bold"),
        fg=COLORS["gold"],
        bg=card.body_bg,
        anchor="w",
    ).pack(fill="x", pady=(0, 10))

    app.entry_email = criar_campo_texto(
        card.body, "E-mail da conta:", pad_bottom=8, bg_parent=card.body_bg
    )
    app.entry_senha = criar_campo_texto(
        card.body, "Senha:", show="*", pad_bottom=3, bg_parent=card.body_bg
    )

    linha_link = tk.Frame(card.body, bg=card.body_bg)
    linha_link.pack(fill="x", pady=(0, 10))
    lbl_esqueci = tk.Label(
        linha_link,
        text="Esqueci minha senha?",
        font=tk_font(8, "bold"),
        fg=COLORS["cyan"],
        bg=card.body_bg,
        cursor="hand2",
    )
    lbl_esqueci.pack(side="right")
    lbl_esqueci.bind("<Enter>", lambda _e: lbl_esqueci.config(fg=COLORS["cyan_border"]))
    lbl_esqueci.bind("<Leave>", lambda _e: lbl_esqueci.config(fg=COLORS["cyan"]))
    lbl_esqueci.bind("<ButtonRelease-1>", lambda _e: abrir_modal_recuperar_senha(app))

    app.entry_email.bind("<Return>", lambda _e: app.entry_senha.focus_set())
    app.entry_senha.bind("<Return>", lambda _e: app._acao_login())

    app.btn_login = RankedButton(
        card.body,
        text="🔐 Conectar e Iniciar Sync",
        variant="primary",
        width=btn_w,
        height=36,
        font_size=10,
        outer_bg=card.body_bg,
        command=app._acao_login,
    )
    app.btn_login.pack(pady=(0, 7))

    RankedButton(
        card.body,
        text="✨ Criar Nova Conta TikTatics",
        variant="secondary",
        width=btn_w,
        height=32,
        font_size=9,
        outer_bg=card.body_bg,
        command=lambda: construir_tela_cadastro(app),
    ).pack()

    lbl_dica = tk.Label(
        wrapper,
        text="Use a mesma conta do painel web para acompanhar Elo PvM, histórico detalhado e ranking público.",
        font=tk_font(8, "normal"),
        fg=COLORS["text_secondary"],
        bg=COLORS["bg_canvas"],
        wraplength=max(260, w_log - 50),
        justify="center",
    )
    lbl_dica.pack(fill="x", pady=(6, 0))
    wrapper.bind("<Configure>", lambda e: lbl_dica.config(wraplength=max(260, e.width - 28)))


def abrir_modal_recuperar_senha(app: "WakfuCompanionApp") -> None:
    email_prefill = ""
    if hasattr(app, "entry_email") and app.entry_email.winfo_exists():
        email_prefill = app.entry_email.get().strip()

    modal = tk.Toplevel(app.root)
    modal.title("Recuperar senha — Wakfu Combat Sync")
    modal.configure(bg=COLORS["bg_canvas"])
    modal.resizable(False, False)
    modal.transient(app.root)
    modal.grab_set()

    largura, altura = app._escalar_dimensao(420, 255)
    try:
        rx = app.root.winfo_rootx() + (app.root.winfo_width() - largura) // 2
        ry = app.root.winfo_rooty() + (app.root.winfo_height() - altura) // 2
        modal.geometry(f"{largura}x{altura}+{max(20, rx)}+{max(20, ry)}")
    except tk.TclError:
        modal.geometry(f"{largura}x{altura}")

    card = RoundedCard(
        modal,
        bg_fill=COLORS["bg_card"],
        border_color=COLORS["border_strong"],
        accent_bar_color=COLORS["cyan"],
        radius=RADIUS_CARD,
        pad_x=16,
        pad_y=12,
        outer_bg=COLORS["bg_canvas"],
        auto_height=False,
        height=altura - 24,
    )
    card.pack(fill="both", expand=True, padx=12, pady=12)

    tk.Label(
        card.body,
        text="REDEFINIR SENHA",
        font=tk_font(10, "bold"),
        fg=COLORS["gold"],
        bg=card.body_bg,
        anchor="w",
    ).pack(fill="x", pady=(0, 3))

    tk.Label(
        card.body,
        text="Informe o e-mail da sua conta para receber o link de redefinição.",
        font=tk_font(8, "normal"),
        fg=COLORS["text_secondary"],
        bg=card.body_bg,
        anchor="w",
        wraplength=max(240, largura - 90),
        justify="left",
    ).pack(fill="x", pady=(0, 8))

    entry_rec = criar_campo_texto(card.body, "E-mail:", pad_bottom=6, bg_parent=card.body_bg)
    if email_prefill:
        entry_rec.insert(0, email_prefill)
    entry_rec.focus_set()

    lbl_feedback = tk.Label(
        card.body,
        text="",
        font=tk_font(8, "normal"),
        fg=COLORS["text_secondary"],
        bg=card.body_bg,
        anchor="w",
        wraplength=max(240, largura - 90),
        justify="left",
    )
    lbl_feedback.pack(fill="x", pady=(0, 8))

    def _fechar():
        try:
            modal.grab_release()
        except tk.TclError:
            pass
        if modal.winfo_exists():
            modal.destroy()

    def _enviar():
        email = entry_rec.get().strip()
        if not email:
            lbl_feedback.config(text="Informe um endereço de e-mail.", fg=COLORS["warn_text"])
            return
        btn_enviar.configurar_estado("disabled")
        btn_enviar.configurar_texto("⏳ Enviando...")
        lbl_feedback.config(text="Solicitando link ao servidor...", fg=COLORS["text_secondary"])

        def _worker():
            try:
                ok, msg = app.client.resetar_senha(email)
            except Exception as exc:
                ok, msg = False, f"Falha ao solicitar recuperação: {exc}"

            def _concluir():
                if not modal.winfo_exists():
                    return
                btn_enviar.configurar_estado("normal")
                btn_enviar.configurar_texto("Enviar link")
                lbl_feedback.config(text=msg, fg=COLORS["cyan"] if ok else COLORS["loss_text"])

            app._agendar_ui(_concluir)

        threading.Thread(target=_worker, daemon=True).start()

    entry_rec.bind("<Return>", lambda _e: _enviar())
    modal.bind("<Escape>", lambda _e: _fechar())
    modal.protocol("WM_DELETE_WINDOW", _fechar)

    rodape = tk.Frame(card.body, bg=card.body_bg)
    rodape.pack(fill="x", side="bottom")
    RankedButton(
        rodape,
        text="Fechar",
        variant="secondary",
        height=28,
        font_size=8,
        pad_x=14,
        outer_bg=card.body_bg,
        command=_fechar,
    ).pack(side="left")
    btn_enviar = RankedButton(
        rodape,
        text="Enviar link",
        variant="primary",
        height=28,
        font_size=8,
        pad_x=16,
        outer_bg=card.body_bg,
        command=_enviar,
    )
    btn_enviar.pack(side="right")


def construir_tela_cadastro(app: "WakfuCompanionApp") -> None:
    app._limpar_container()
    app._tela_atual = "cadastro"
    w_cad, h_cad = app._escalar_dimensao(480, 610)
    app.root.minsize(*app._escalar_dimensao(440, 560))
    app.root.geometry(f"{w_cad}x{h_cad}")
    btn_w = max(240, w_cad - 24 - 36 - 4)
    app.personagens_cadastro = []
    srv_oficial = servidor_padrao()

    card = RoundedCard(
        app.container,
        bg_fill=COLORS["bg_card"],
        border_color=COLORS["border_strong"],
        accent_bar_color=COLORS["cyan"],
        radius=RADIUS_CARD,
        pad_x=18,
        pad_y=12,
        outer_bg=COLORS["bg_canvas"],
    )
    card.pack(fill="x")

    tk.Label(
        card.body,
        text="CRIAR CONTA TIKTATICS",
        font=tk_font(10, "bold"),
        fg=COLORS["gold"],
        bg=card.body_bg,
        anchor="w",
    ).pack(fill="x", pady=(0, 8))

    app.entry_cadastro_nickname = criar_campo_texto(
        card.body, "Nickname da conta (único):", pad_bottom=6, bg_parent=card.body_bg
    )
    app.entry_cadastro_ankama = criar_campo_texto(
        card.body, "Conta Ankama (obrigatório, ex. Nome#1234):", pad_bottom=6, bg_parent=card.body_bg
    )

    app.btn_buscar_ankama = RankedButton(
        card.body,
        text="🔎 Buscar personagens na Ankama",
        variant="gold",
        width=btn_w,
        height=30,
        font_size=8,
        outer_bg=card.body_bg,
        command=app._acao_buscar_personagens_cadastro,
    )
    app.btn_buscar_ankama.pack(pady=(0, 4))

    app.label_cadastro_busca = tk.Label(
        card.body,
        text="Busque seus personagens agora ou sincronize após conectar.",
        font=tk_font(8, "normal"),
        fg=COLORS["text_secondary"],
        bg=card.body_bg,
        wraplength=max(240, btn_w - 10),
        justify="left",
    )
    app.label_cadastro_busca.pack(fill="x", pady=(0, 5))

    tk.Label(
        card.body,
        text=f"Servidor Oficial: {srv_oficial}",
        font=tk_font(8, "bold"),
        fg=COLORS["cyan"],
        bg=card.body_bg,
        anchor="w",
    ).pack(fill="x", pady=(0, 5))

    app.entry_cadastro_email = criar_campo_texto(
        card.body, "E-mail:", pad_bottom=6, bg_parent=card.body_bg
    )
    app.entry_cadastro_senha = criar_campo_texto(
        card.body, "Senha (mínimo 6 caracteres):", show="*", pad_bottom=10, bg_parent=card.body_bg
    )
    app.entry_cadastro_senha.bind("<Return>", lambda _e: app._acao_cadastro())

    app.btn_criar_conta = RankedButton(
        card.body,
        text="🚀 Criar Conta e Conectar",
        variant="primary",
        width=btn_w,
        height=34,
        font_size=9,
        outer_bg=card.body_bg,
        command=app._acao_cadastro,
    )
    app.btn_criar_conta.pack(pady=(0, 6))

    RankedButton(
        card.body,
        text="← Voltar para Entrar",
        variant="secondary",
        width=btn_w,
        height=28,
        font_size=8,
        outer_bg=card.body_bg,
        command=lambda: construir_tela_login(app),
    ).pack()
