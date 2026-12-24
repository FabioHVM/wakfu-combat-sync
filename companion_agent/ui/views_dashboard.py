"""Tela principal conectada (Hero Card, Elo/Calibração, Donut + KPIs 2x2 + 12 slots, Footer e Gaveta)."""

from __future__ import annotations

import tkinter as tk
from typing import TYPE_CHECKING
import webbrowser

from config.seasons import DEFAULT_SEASON_ID
from log_watcher import (
    STATUS_FINALIZANDO_COMBATE,
    STATUS_LOG_AUSENTE,
    STATUS_MONITORANDO,
)
from runtime_helpers import (
    fmt_compacto,
    fmt_milhar,
    formatar_detalhe_partida,
    formatar_resumo_sequencia,
    nome_personagem_principal,
    nome_temporada_atual,
    personagem_ativo,
    servidor_padrao,
    variante_pill_por_cor,
)
from .components import (
    MatchHistoryStrip,
    ResponsivePillFlow,
    criar_seletor_personagem,
    criar_tile_kpi,
    desenhar_barra_elo,
    desenhar_barra_split_elo,
    renderizar_donut_hd,
)
from .icons import carregar_avatar_classe_pil, para_photoimage
from .theme import (
    COLORS,
    RADIUS_CARD,
    RADIUS_CARD_INNER,
    construir_url_perfil,
    tk_font,
)
from .widgets import PillBadge, RankedButton, RoundedCard, StatusPulseDot, Tooltip

if TYPE_CHECKING:
    from agent_main import WakfuCompanionApp


def _atualizar_tooltips_lista(tooltips: list[Tooltip], texto: str) -> None:
    for tip in tooltips:
        tip.atualizar_texto(texto)


def desenhar_donut_desempenho(
    app: "WakfuCompanionApp",
    total_lutas: int,
    vitorias: int,
    derrotas: int,
    winrate_pct: float,
    mvps: int,
    svps: int,
) -> None:
    canvas = app.canvas_donut
    canvas.delete("all")
    tamanho = 108
    cx = cy = tamanho // 2
    app._donut_photo = renderizar_donut_hd(
        total_lutas, vitorias, derrotas, tamanho=tamanho, master=app.root
    )
    canvas.create_image(cx, cy, image=app._donut_photo, anchor="center")

    if total_lutas <= 0:
        canvas.create_text(
            cx,
            cy - 7,
            text="—",
            fill=COLORS["text_muted"],
            font=tk_font(15, "bold"),
        )
        canvas.create_text(
            cx,
            cy + 11,
            text="Sem lutas",
            fill=COLORS["text_muted"],
            font=tk_font(7, "normal"),
        )
    else:
        cor_wr = COLORS["win_text"] if winrate_pct >= 50.0 else COLORS["text_primary"]
        legenda_destaque = (
            f"{mvps} MVP • {svps} SVP" if (mvps < 10 and svps < 10) else f"{mvps}M • {svps}S"
        )
        canvas.create_text(
            cx,
            cy - 7,
            text=f"{winrate_pct:.0f}%",
            fill=cor_wr,
            font=tk_font(13, "bold"),
        )
        canvas.create_text(
            cx,
            cy + 11,
            text=legenda_destaque,
            fill=COLORS["text_secondary"],
            font=tk_font(7, "normal"),
        )


def atualizar_passos_calibracao(app: "WakfuCompanionApp") -> None:
    """Alterna o miolo do card de Elo entre Checklist de Calibração (0 lutas) e Split DG/Supremo."""
    if not hasattr(app, "frame_calibracao") or not hasattr(app, "frame_split_resumo"):
        return
    if not app.frame_calibracao.winfo_exists() or not app.frame_split_resumo.winfo_exists():
        return

    resumo = app._resumo_perfil or {}
    elo_nome = str(resumo.get("elo") or "Sem Elo")
    total_lutas = int(resumo.get("total_lutas", 0))
    em_calibracao = total_lutas == 0 and elo_nome == "Sem Elo"

    if not em_calibracao:
        if app.frame_calibracao.winfo_ismapped():
            app.frame_calibracao.pack_forget()
        if not app.frame_split_resumo.winfo_ismapped():
            app.frame_split_resumo.pack(fill="x")
        v_dg = int(resumo.get("vitorias_calabouco", 0))
        v_ub = int(resumo.get("vitorias_supremo", 0))
        if hasattr(app, "lbl_split_dg") and app.lbl_split_dg.winfo_exists():
            app.lbl_split_dg.config(text=str(v_dg))
        if hasattr(app, "lbl_split_ub") and app.lbl_split_ub.winfo_exists():
            app.lbl_split_ub.config(text=str(v_ub))
        return

    if app.frame_split_resumo.winfo_ismapped():
        app.frame_split_resumo.pack_forget()
    if not app.frame_calibracao.winfo_ismapped():
        app.frame_calibracao.pack(fill="x")

    sessao = app.client.obter_sessao() or {}
    ankama_tag = str(sessao.get("ankama_tag") or "").strip()
    vinculada = bool(ankama_tag and "#" in ankama_tag)
    wakfu_ok = bool(
        app._wakfu_detectado
        or app._status_watcher in (STATUS_MONITORANDO, STATUS_FINALIZANDO_COMBATE)
    )
    tem_rankeada = total_lutas > 0

    passos = (
        ("ankama", vinculada, COLORS["success_text"]),
        ("wakfu", wakfu_ok, COLORS["cyan"]),
        ("dg", tem_rankeada, COLORS["gold_hover"]),
    )
    concluidos = 0
    for chave, concluido, cor_ativa in passos:
        if concluido:
            concluidos += 1
        par = getattr(app, "_calib_rows", {}).get(chave)
        if not par:
            continue
        lbl_ico, lbl_txt = par
        if not lbl_ico.winfo_exists() or not lbl_txt.winfo_exists():
            continue
        if concluido:
            lbl_ico.config(text="✓", fg=cor_ativa)
            lbl_txt.config(fg=COLORS["text_primary"])
        else:
            lbl_ico.config(text="○", fg=COLORS["text_muted"])
            lbl_txt.config(fg=COLORS["text_secondary"])

    if hasattr(app, "lbl_calib_prog") and app.lbl_calib_prog.winfo_exists():
        app.lbl_calib_prog.config(
            text=f"{concluidos}/3",
            fg=COLORS["cyan"] if concluidos >= 2 else COLORS["text_secondary"],
        )


def atualizar_caption_partida(app: "WakfuCompanionApp", partida: dict | None) -> None:
    if not hasattr(app, "lbl_partida_detalhe") or not app.lbl_partida_detalhe.winfo_exists():
        return
    if partida and partida.get("_slot_vazio"):
        texto = f"Slot {partida.get('slot', '')}/12 livre — complete uma rankeada (E2+) para preencher."
        cor = COLORS["text_muted"]
    elif partida:
        texto = formatar_detalhe_partida(partida)
        cor = COLORS["win_text"] if partida.get("venceu") else COLORS["loss_text"]
    else:
        partidas = app._resumo_perfil.get("ultimas_partidas") or []
        texto = formatar_resumo_sequencia(partidas, max_slots=12)
        cor = COLORS["text_secondary"]
    app.lbl_partida_detalhe.config(text=texto, fg=cor)


def atualizar_label_estado_jogo(app: "WakfuCompanionApp") -> None:
    if not app.caminho_log or app._status_watcher == STATUS_LOG_AUSENTE:
        texto = "Log do Wakfu não localizado — clique em Log"
        cor = COLORS["warn_text"]
        dot_state, pulsing, tray_state = "warn", False, "warning"
    elif app._status_watcher == STATUS_FINALIZANDO_COMBATE:
        texto = "Finalizando combate — aguardando recompensas..."
        cor = COLORS["win_text"]
        dot_state, pulsing, tray_state = "syncing", True, "syncing"
    elif app._status_watcher == STATUS_MONITORANDO or app._wakfu_detectado:
        texto = "Wakfu ativo — captura automática em execução"
        cor = COLORS["cyan"]
        dot_state, pulsing, tray_state = "watching", True, "watching"
    else:
        texto = "Standby — aguardando o Wakfu abrir para capturar"
        cor = COLORS["gold_hover"]
        dot_state, pulsing, tray_state = "idle", False, "idle"

    if hasattr(app, "lbl_estado_jogo") and app.lbl_estado_jogo.winfo_exists():
        app.lbl_estado_jogo.config(text=texto, fg=cor)
    if hasattr(app, "footer_dot") and app.footer_dot.winfo_exists():
        app.footer_dot.set_state(dot_state, pulsing=pulsing)
    if hasattr(app, "_header_dot") and app._header_dot.winfo_exists():
        app._header_dot.set_state(dot_state, pulsing=pulsing)
        app._header_dot_tip.atualizar_texto(texto)

    atualizar_passos_calibracao(app)
    app._atualizar_icone_bandeja(tray_state)


def atualizar_pill_contexto(app: "WakfuCompanionApp") -> None:
    if not hasattr(app, "pill_contexto") or not app.pill_contexto.winfo_exists():
        return
    resumo = str(app._contexto_jogo.get("resumo") or "").strip()
    if resumo:
        app.pill_contexto.set_badge(resumo, variant="gold")
        if app._tooltip_contexto is not None:
            app._tooltip_contexto.atualizar_texto(f"Contexto detectado no log: {resumo}")
        if not app.pill_contexto.winfo_ismapped():
            app.pill_contexto.pack(side="left", padx=(0, 8))
    elif app.pill_contexto.winfo_ismapped():
        app.pill_contexto.pack_forget()


def aplicar_resumo_na_ui(
    app: "WakfuCompanionApp",
    resumo: dict,
    *,
    request_id: int | None = None,
) -> None:
    if request_id is not None and request_id != app._resumo_request_id:
        return
    if not isinstance(resumo, dict):
        return
    app._resumo_perfil = resumo

    cor = str(resumo.get("cor") or COLORS["gold"])
    elo_base = str(resumo.get("elo_base") or resumo.get("elo") or "Sem Elo")
    elo_nome = str(resumo.get("elo_completo") or elo_base)
    icone = str(resumo.get("icone") or "⚔️")
    pontos = int(resumo.get("pontos", 0))
    tem_divisao = bool(resumo.get("divisao"))
    pontos_divisao = int(resumo.get("pontos_na_divisao", pontos))
    meta_divisao = int(resumo.get("meta_divisao") or 100)
    aguardando_porta = bool(resumo.get("aguardando_porta", False))
    proximo_alvo = resumo.get("proximo_alvo") or {}
    v_dg = int(resumo.get("vitorias_calabouco", 0))
    v_ub = int(resumo.get("vitorias_supremo", 0))
    pct_elo = int(resumo.get("progresso_pct", 0))
    condicao = str(resumo.get("condicao_subida") or "")
    season_tag = str(resumo.get("season_short_id") or resumo.get("season_id") or DEFAULT_SEASON_ID)

    if hasattr(app, "flow_badges_cabecalho") and app.flow_badges_cabecalho.winfo_exists():
        novas_pilulas: list[tk.Widget] = []
        for badge in resumo.get("badges") or []:
            nome_b = f"{badge.get('icone', '')} {badge.get('nome', '')}".strip()
            variante_b = variante_pill_por_cor(badge.get("cor_texto") or badge.get("cor_borda"), nome_b)
            pill = PillBadge(
                app.flow_badges_cabecalho,
                text=nome_b,
                variant=variante_b,
                font_size=7,
                pad_x=8,
                pad_y=1,
                outer_bg=COLORS["bg_card"],
            )
            desc = str(badge.get("descricao") or "").strip()
            if desc:
                Tooltip(pill, desc)
            novas_pilulas.append(pill)

        if elo_base and elo_base != "Sem Elo":
            variante_elo = variante_pill_por_cor(cor, elo_base)
            novas_pilulas.append(
                PillBadge(
                    app.flow_badges_cabecalho,
                    text=f"{icone} {season_tag} · {elo_nome}",
                    variant=variante_elo,
                    font_size=7,
                    pad_x=8,
                    pad_y=1,
                    outer_bg=COLORS["bg_card"],
                )
            )

        app.flow_badges_cabecalho.set_items(novas_pilulas)

    if hasattr(app, "card_elo") and app.card_elo.winfo_exists():
        app.card_elo.configurar_estilo(accent_bar_color=cor)
    if hasattr(app, "lbl_elo_pontos") and app.lbl_elo_pontos.winfo_exists():
        txt_pts = f"{pontos_divisao}/{meta_divisao} pts" if tem_divisao else f"{pontos} pts"
        app.lbl_elo_pontos.config(text=txt_pts, fg=cor)
    if hasattr(app, "_tip_elo_pontos") and app._tip_elo_pontos is not None:
        app._tip_elo_pontos.atualizar_texto(
            f"Total na temporada: {pontos} pts ({pontos_divisao}/{meta_divisao} na subdivisão atual)"
            if tem_divisao
            else f"Total na temporada: {pontos} pts"
        )
    if hasattr(app, "lbl_elo_titulo") and app.lbl_elo_titulo.winfo_exists():
        app.lbl_elo_titulo.config(text=f"{icone} {elo_nome}", fg=cor)
    if hasattr(app, "lbl_elo_stats") and app.lbl_elo_stats.winfo_exists():
        txt_dg = f"{v_dg} calabouço" if v_dg == 1 else f"{v_dg} calabouços"
        txt_ub = f"{v_ub} Chefe Supremo" if v_ub == 1 else f"{v_ub} Chefes Supremos"
        app.lbl_elo_stats.config(text=f"🏰 {txt_dg}  •  🐉 {txt_ub}")
    if hasattr(app, "canvas_split_elo") and app.canvas_split_elo.winfo_exists():
        desenhar_barra_split_elo(app.canvas_split_elo, v_dg, v_ub)
    if hasattr(app, "lbl_elo_prog_titulo") and app.lbl_elo_prog_titulo.winfo_exists():
        if aguardando_porta:
            titulo_prog = "AGUARDANDO PORTA DE PROMOÇÃO"
        elif bool(resumo.get("ranking_por_pontos", False)):
            titulo_prog = "RANKING POR PONTOS (ÁPICE)"
        elif proximo_alvo.get("tipo") == "divisao":
            titulo_prog = f"PROGRESSO P/ {str(proximo_alvo.get('nome') or 'PRÓXIMA DIVISÃO').upper()}"
        else:
            titulo_prog = "PROGRESSO P/ PRÓXIMO ELO"
        app.lbl_elo_prog_titulo.config(text=titulo_prog)
    if hasattr(app, "lbl_elo_pct") and app.lbl_elo_pct.winfo_exists():
        cor_pct = COLORS["warn_text"] if aguardando_porta else cor
        pct_lim = max(0, min(100, pct_elo))
        txt_pct = f"{pct_lim}% · PORTA" if aguardando_porta else f"{pct_lim}%"
        app.lbl_elo_pct.config(text=txt_pct, fg=cor_pct)
    if hasattr(app, "lbl_elo_condicao") and app.lbl_elo_condicao.winfo_exists():
        app.lbl_elo_condicao.config(text=f"🎯 {condicao}" if condicao else "🎯 Continue jogando rankeadas!")
    if hasattr(app, "canvas_elo_bar") and app.canvas_elo_bar.winfo_exists():
        desenhar_barra_elo(app.canvas_elo_bar, pct_elo, cor)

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
    ultimas_partidas = list(resumo.get("ultimas_partidas") or [])

    if hasattr(app, "lbl_perf_record") and app.lbl_perf_record.winfo_exists():
        texto_rec = (
            f"{escopo} • Sem lutas"
            if total_lutas == 0
            else f"{escopo} • {total_lutas}R {vitorias}V {derrotas}D"
        )
        app.lbl_perf_record.config(text=texto_rec)

    tips = getattr(app, "_tips_kpi", {})
    if total_lutas <= 0:
        for attr in ("lbl_taxa_mvp", "lbl_score_tt", "lbl_dano_medio", "lbl_cura_media"):
            lbl = getattr(app, attr, None)
            if lbl and lbl.winfo_exists():
                lbl.config(text="—", fg=COLORS["text_muted"])
        _atualizar_tooltips_lista(tips.get("mvp", []), "Complete lutas rankeadas para calcular a taxa MVP/SVP.")
        _atualizar_tooltips_lista(tips.get("score", []), "Score médio TikTatics das suas rankeadas.")
        _atualizar_tooltips_lista(tips.get("dano", []), "Dano médio causado por combate rankeado.")
        _atualizar_tooltips_lista(tips.get("cura", []), "Cura média realizada por combate rankeado.")
    else:
        if hasattr(app, "lbl_taxa_mvp") and app.lbl_taxa_mvp.winfo_exists():
            app.lbl_taxa_mvp.config(text=f"{taxa_mvp_svp:.0f}%", fg=COLORS["gold_hover"])
        if hasattr(app, "lbl_score_tt") and app.lbl_score_tt.winfo_exists():
            app.lbl_score_tt.config(text=f"{score_tt:.1f}", fg=COLORS["gold"])
        if hasattr(app, "lbl_dano_medio") and app.lbl_dano_medio.winfo_exists():
            app.lbl_dano_medio.config(text=fmt_compacto(dano_medio), fg=COLORS["cyan"])
        if hasattr(app, "lbl_cura_media") and app.lbl_cura_media.winfo_exists():
            app.lbl_cura_media.config(text=fmt_compacto(cura_media), fg=COLORS["success_text"])
        _atualizar_tooltips_lista(tips.get("mvp", []), f"{mvps} MVP + {svps} SVP em {total_lutas} combate(s).")
        _atualizar_tooltips_lista(tips.get("score", []), f"Score TikTatics médio: {score_tt:.2f} pts")
        _atualizar_tooltips_lista(tips.get("dano", []), f"Dano médio exato: {fmt_milhar(dano_medio)}")
        _atualizar_tooltips_lista(tips.get("cura", []), f"Cura média exata: {fmt_milhar(cura_media)}")

    if hasattr(app, "canvas_donut") and app.canvas_donut.winfo_exists():
        desenhar_donut_desempenho(app, total_lutas, vitorias, derrotas, winrate_pct, mvps, svps)
    if hasattr(app, "match_strip") and app.match_strip.winfo_exists():
        app.match_strip.set_partidas(ultimas_partidas)
        atualizar_caption_partida(app, None)

    atualizar_passos_calibracao(app)


def construir_tela_conectado(app: "WakfuCompanionApp") -> None:
    veio_de_outra_tela = app._tela_atual != "conectado"
    app._limpar_container()
    app._tela_atual = "conectado"
    app.root.minsize(*app._escalar_dimensao(690, 500))
    if veio_de_outra_tela:
        w_dash, h_dash = app._escalar_dimensao(760, 520)
        altura_base = h_dash + (app._altura_extra_gaveta if app._detalhes_tecnicos_abertos else 0)
        app.root.geometry(f"{w_dash}x{altura_base}")

    sessao = app.client.obter_sessao() or {}
    personagem = personagem_ativo(sessao)
    nome_exibir = nome_personagem_principal(sessao, fallback="Jogador")
    classe_exibir = str((personagem or {}).get("classe") or "Aventureiro")
    nivel_exibir = (personagem or {}).get("nivel")
    srv = str(sessao.get("servidor") or servidor_padrao())
    ankama_tag = str(sessao.get("ankama_tag") or "").strip()

    app.container.columnconfigure(0, weight=1)
    app.container.rowconfigure(0, weight=0)
    app.container.rowconfigure(1, weight=1)
    app.container.rowconfigure(2, weight=0)

    # ------------------------------------------------------------------
    # 1. HERO CARD COMPACTO
    # ------------------------------------------------------------------
    hero_card = RoundedCard(
        app.container,
        bg_fill=COLORS["bg_card"],
        border_color=COLORS["border_strong"],
        radius=RADIUS_CARD,
        pad_x=12,
        pad_y=8,
        outer_bg=COLORS["bg_canvas"],
    )
    hero_card.grid(row=0, column=0, sticky="ew", pady=(0, 8))

    topo_perfil = tk.Frame(hero_card.body, bg=hero_card.body_bg)
    topo_perfil.pack(fill="x")

    col_avatar = tk.Frame(topo_perfil, bg=hero_card.body_bg)
    col_avatar.pack(side="left", padx=(0, 12), anchor="n")

    avatar_pil = carregar_avatar_classe_pil(
        classe_exibir,
        tamanho=50,
        com_anel=True,
        cor_fundo=hero_card.body_bg,
        formato="squircle",
    )
    app.icone_personagem = para_photoimage(avatar_pil, master=app.root)
    tk.Label(col_avatar, image=app.icone_personagem, bg=hero_card.body_bg, bd=0).pack()

    if nivel_exibir:
        PillBadge(
            col_avatar,
            text=f"Nvl {nivel_exibir}",
            variant="gold",
            font_size=7,
            pad_x=6,
            pad_y=1,
            outer_bg=hero_card.body_bg,
        ).pack(pady=(2, 0))

    col_dados = tk.Frame(topo_perfil, bg=hero_card.body_bg)
    col_dados.pack(side="left", fill="both", expand=True)

    linha_titulo = tk.Frame(col_dados, bg=hero_card.body_bg)
    linha_titulo.pack(fill="x")

    tk.Label(
        linha_titulo,
        text=nome_exibir,
        font=tk_font(13, "bold"),
        fg=COLORS["text_primary"],
        bg=hero_card.body_bg,
    ).pack(side="left", padx=(0, 8))

    vinculada = bool(ankama_tag and "#" in ankama_tag)
    PillBadge(
        linha_titulo,
        text="Conta Vinculada • Elegível" if vinculada else "Sem Tag Ankama",
        variant="success" if vinculada else "warn",
        dot_color=COLORS["success_text"] if vinculada else COLORS["warn_text"],
        font_size=7,
        pad_x=8,
        pad_y=1,
        outer_bg=hero_card.body_bg,
    ).pack(side="left")

    app.btn_sync_personagens = RankedButton(
        linha_titulo,
        text="🔄 Atualizar Ankama",
        variant="secondary",
        height=26,
        font_size=8,
        pad_x=10,
        outer_bg=hero_card.body_bg,
        command=lambda: app._iniciar_sync_personagens(automatica=False),
    )
    app.btn_sync_personagens.pack(side="right")

    url_perfil = construir_url_perfil(nome_exibir, srv)
    btn_web = RankedButton(
        linha_titulo,
        text="🌐 Perfil Web",
        variant="gold",
        height=26,
        font_size=8,
        pad_x=10,
        outer_bg=hero_card.body_bg,
        command=lambda u=url_perfil: webbrowser.open(u),
    )
    btn_web.pack(side="right", padx=(0, 6))
    Tooltip(btn_web, url_perfil)

    linha_sub = tk.Frame(col_dados, bg=hero_card.body_bg)
    linha_sub.pack(fill="x", pady=(3, 4))

    if ankama_tag:
        tk.Label(
            linha_sub, text=ankama_tag, font=tk_font(8, "bold"), fg=COLORS["cyan"], bg=hero_card.body_bg
        ).pack(side="left")
        tk.Label(
            linha_sub, text="  •  Servidor ", font=tk_font(8, "normal"), fg=COLORS["text_secondary"], bg=hero_card.body_bg
        ).pack(side="left")
    else:
        tk.Label(
            linha_sub, text="Servidor ", font=tk_font(8, "normal"), fg=COLORS["text_secondary"], bg=hero_card.body_bg
        ).pack(side="left")

    tk.Label(
        linha_sub, text=srv, font=tk_font(8, "bold"), fg=COLORS["text_primary"], bg=hero_card.body_bg
    ).pack(side="left")

    personagens_lista = [
        p for p in (sessao.get("personagens") or [])
        if isinstance(p, dict) and p.get("nome")
    ]
    if len(personagens_lista) > 1:
        tk.Label(
            linha_sub, text="  •  Personagem: ", font=tk_font(8, "normal"), fg=COLORS["text_muted"], bg=hero_card.body_bg
        ).pack(side="left")
        nomes_chars = [str(p["nome"]) for p in personagens_lista]
        criar_seletor_personagem(
            linha_sub, nome_exibir, nomes_chars, app._selecionar_personagem_ativo
        ).pack(side="left")
    else:
        tk.Label(
            linha_sub, text=f"  •  {classe_exibir}", font=tk_font(8, "normal"), fg=COLORS["text_secondary"], bg=hero_card.body_bg
        ).pack(side="left")

    app.flow_badges_cabecalho = ResponsivePillFlow(
        col_dados, bg=hero_card.body_bg, gap_x=5, gap_y=4
    )
    app.flow_badges_cabecalho.pack(fill="x")

    # ------------------------------------------------------------------
    # 2. CORPO CENTRAL: ELO PVM (+ CALIBRAÇÃO) & DONUT + KPIs 2x2
    # ------------------------------------------------------------------
    grid_meio = tk.Frame(app.container, bg=COLORS["bg_canvas"])
    grid_meio.grid(row=1, column=0, sticky="nsew", pady=(0, 8))
    grid_meio.columnconfigure(0, weight=1, uniform="meio")
    grid_meio.columnconfigure(1, weight=1, uniform="meio")
    grid_meio.rowconfigure(0, weight=1)

    # --- COLUNA ESQUERDA: ELO PVM ---
    app.card_elo = RoundedCard(
        grid_meio,
        bg_fill=COLORS["bg_card_alt"],
        border_color=COLORS["border_subtle"],
        accent_bar_color=COLORS["gold"],
        radius=RADIUS_CARD,
        pad_x=13,
        pad_y=10,
        outer_bg=COLORS["bg_canvas"],
        auto_height=False,
        height=230,
    )
    app.card_elo.grid(row=0, column=0, sticky="nsew", padx=(0, 4))

    topo_elo = tk.Frame(app.card_elo.body, bg=app.card_elo.body_bg)
    topo_elo.pack(fill="x")
    tk.Label(
        topo_elo,
        text=f"ELO PVM · {nome_temporada_atual()}",
        font=tk_font(7, "bold"),
        fg=COLORS["text_secondary"],
        bg=app.card_elo.body_bg,
    ).pack(side="left")
    app.lbl_elo_pontos = tk.Label(
        topo_elo, text="0 pts", font=tk_font(9, "bold"), fg=COLORS["gold"], bg=app.card_elo.body_bg
    )
    app.lbl_elo_pontos.pack(side="right")
    app._tip_elo_pontos = Tooltip(app.lbl_elo_pontos, "Total na temporada: 0 pts")

    app.lbl_elo_titulo = tk.Label(
        app.card_elo.body,
        text="⚔️ Carregando...",
        font=tk_font(14, "bold"),
        fg=COLORS["gold"],
        bg=app.card_elo.body_bg,
        anchor="w",
    )
    app.lbl_elo_titulo.pack(fill="x", pady=(3, 1))

    app.lbl_elo_stats = tk.Label(
        app.card_elo.body,
        text="🏰 0 calabouços  •  🐉 0 Chefes Supremos",
        font=tk_font(8, "normal"),
        fg=COLORS["text_primary"],
        bg=app.card_elo.body_bg,
        anchor="w",
    )
    app.lbl_elo_stats.pack(fill="x", pady=(0, 4))

    app.canvas_split_elo = tk.Canvas(
        app.card_elo.body, height=6, bg=app.card_elo.body_bg, highlightthickness=0, bd=0
    )
    app.canvas_split_elo.pack(fill="x", pady=(0, 9))
    app.canvas_split_elo.bind(
        "<Configure>",
        lambda _e: desenhar_barra_split_elo(
            app.canvas_split_elo,
            int(app._resumo_perfil.get("vitorias_calabouco", 0)),
            int(app._resumo_perfil.get("vitorias_supremo", 0)),
        ),
    )

    linha_prog = tk.Frame(app.card_elo.body, bg=app.card_elo.body_bg)
    linha_prog.pack(fill="x", pady=(0, 3))
    app.lbl_elo_prog_titulo = tk.Label(
        linha_prog,
        text="PROGRESSO P/ PRÓXIMO ELO",
        font=tk_font(7, "bold"),
        fg=COLORS["text_muted"],
        bg=app.card_elo.body_bg,
    )
    app.lbl_elo_prog_titulo.pack(side="left")
    app.lbl_elo_pct = tk.Label(
        linha_prog, text="0%", font=tk_font(8, "bold"), fg=COLORS["gold"], bg=app.card_elo.body_bg
    )
    app.lbl_elo_pct.pack(side="right")

    app.canvas_elo_bar = tk.Canvas(
        app.card_elo.body, height=9, bg=app.card_elo.body_bg, highlightthickness=0, bd=0
    )
    app.canvas_elo_bar.pack(fill="x", pady=(0, 8))
    app.canvas_elo_bar.bind(
        "<Configure>",
        lambda _e: desenhar_barra_elo(
            app.canvas_elo_bar,
            int(app._resumo_perfil.get("progresso_pct", 0)),
            str(app._resumo_perfil.get("cor") or COLORS["gold"]),
        ),
    )

    # Rodapé de meta ancorado embaixo antes do slot dinâmico do meio
    box_meta = RoundedCard(
        app.card_elo.body,
        bg_fill=COLORS["bg_input"],
        border_color=COLORS["border_subtle"],
        radius=RADIUS_CARD_INNER,
        pad_x=10,
        pad_y=6,
        outer_bg=app.card_elo.body_bg,
    )
    box_meta.pack(fill="x", side="bottom")

    app.lbl_elo_condicao = tk.Label(
        box_meta.body,
        text="🎯 Consultando metas de promoção...",
        font=tk_font(8, "bold"),
        fg=COLORS["text_primary"],
        bg=box_meta.body_bg,
        anchor="w",
        justify="left",
        wraplength=240,
    )
    app.lbl_elo_condicao.pack(fill="x")
    box_meta.bind(
        "<Configure>",
        lambda e: app.lbl_elo_condicao.config(wraplength=max(160, e.width - 24)),
    )

    # Slot dinâmico: Checklist de Calibração (0 lutas) OU Resumo Split DG/UB (1+ lutas)
    slot_elo_meio = tk.Frame(app.card_elo.body, bg=app.card_elo.body_bg)
    slot_elo_meio.pack(fill="x", pady=(0, 6))

    app.frame_calibracao = RoundedCard(
        slot_elo_meio,
        bg_fill=COLORS["bg_input"],
        border_color=COLORS["border_subtle"],
        radius=RADIUS_CARD_INNER,
        pad_x=10,
        pad_y=6,
        outer_bg=app.card_elo.body_bg,
    )
    topo_calib = tk.Frame(app.frame_calibracao.body, bg=app.frame_calibracao.body_bg)
    topo_calib.pack(fill="x", pady=(0, 2))
    tk.Label(
        topo_calib,
        text="CALIBRAÇÃO · PRIMEIROS PASSOS",
        font=tk_font(7, "bold"),
        fg=COLORS["text_muted"],
        bg=app.frame_calibracao.body_bg,
    ).pack(side="left")
    app.lbl_calib_prog = tk.Label(
        topo_calib,
        text="0/3",
        font=tk_font(7, "bold"),
        fg=COLORS["text_secondary"],
        bg=app.frame_calibracao.body_bg,
    )
    app.lbl_calib_prog.pack(side="right")

    app._calib_rows = {}
    for chave, texto_passo in (
        ("ankama", "Conta Ankama vinculada"),
        ("wakfu", "Wakfu ativo e monitorado"),
        ("dg", "Vencer 1ª DG Modulada (E2+)"),
    ):
        row_p = tk.Frame(app.frame_calibracao.body, bg=app.frame_calibracao.body_bg)
        row_p.pack(fill="x", pady=0)
        lbl_ico = tk.Label(
            row_p,
            text="○",
            width=2,
            font=tk_font(8, "bold"),
            fg=COLORS["text_muted"],
            bg=app.frame_calibracao.body_bg,
            anchor="w",
        )
        lbl_ico.pack(side="left")
        lbl_txt = tk.Label(
            row_p,
            text=texto_passo,
            font=tk_font(8, "normal"),
            fg=COLORS["text_secondary"],
            bg=app.frame_calibracao.body_bg,
            anchor="w",
        )
        lbl_txt.pack(side="left", fill="x", expand=True)
        app._calib_rows[chave] = (lbl_ico, lbl_txt)

    app.frame_split_resumo = tk.Frame(slot_elo_meio, bg=app.card_elo.body_bg)
    app.frame_split_resumo.columnconfigure(0, weight=1, uniform="split")
    app.frame_split_resumo.columnconfigure(1, weight=1, uniform="split")

    tile_dg = RoundedCard(
        app.frame_split_resumo,
        bg_fill=COLORS["bg_input"],
        border_color=COLORS["border_subtle"],
        radius=RADIUS_CARD_INNER,
        pad_x=9,
        pad_y=5,
        outer_bg=app.card_elo.body_bg,
    )
    tile_dg.grid(row=0, column=0, sticky="ew", padx=(0, 3))
    tk.Label(
        tile_dg.body,
        text="● CALABOUÇOS",
        font=tk_font(7, "bold"),
        fg=COLORS["win"],
        bg=tile_dg.body_bg,
        anchor="w",
    ).pack(fill="x")
    app.lbl_split_dg = tk.Label(
        tile_dg.body,
        text="0",
        font=tk_font(12, "bold"),
        fg=COLORS["text_primary"],
        bg=tile_dg.body_bg,
        anchor="w",
    )
    app.lbl_split_dg.pack(fill="x")

    tile_ub = RoundedCard(
        app.frame_split_resumo,
        bg_fill=COLORS["bg_input"],
        border_color=COLORS["border_subtle"],
        radius=RADIUS_CARD_INNER,
        pad_x=9,
        pad_y=5,
        outer_bg=app.card_elo.body_bg,
    )
    tile_ub.grid(row=0, column=1, sticky="ew", padx=(3, 0))
    tk.Label(
        tile_ub.body,
        text="● CHEFES SUPREMOS",
        font=tk_font(7, "bold"),
        fg=COLORS["gold"],
        bg=tile_ub.body_bg,
        anchor="w",
    ).pack(fill="x")
    app.lbl_split_ub = tk.Label(
        tile_ub.body,
        text="0",
        font=tk_font(12, "bold"),
        fg=COLORS["text_primary"],
        bg=tile_ub.body_bg,
        anchor="w",
    )
    app.lbl_split_ub.pack(fill="x")

    atualizar_passos_calibracao(app)

    # --- COLUNA DIREITA: DESEMPENHO RECENTE (DONUT + GRID 2x2 + 12 SLOTS) ---
    card_perf = RoundedCard(
        grid_meio,
        bg_fill=COLORS["bg_card"],
        border_color=COLORS["border_subtle"],
        radius=RADIUS_CARD,
        pad_x=12,
        pad_y=10,
        outer_bg=COLORS["bg_canvas"],
        auto_height=False,
        height=230,
    )
    card_perf.grid(row=0, column=1, sticky="nsew", padx=(4, 0))

    topo_perf = tk.Frame(card_perf.body, bg=card_perf.body_bg)
    topo_perf.pack(fill="x", pady=(0, 6))
    tk.Label(
        topo_perf,
        text="📊 Desempenho Recente",
        font=tk_font(9, "bold"),
        fg=COLORS["text_primary"],
        bg=card_perf.body_bg,
    ).pack(side="left")
    app.lbl_perf_record = tk.Label(
        topo_perf,
        text="Conta • Sem lutas",
        font=tk_font(8, "bold"),
        fg=COLORS["text_secondary"],
        bg=card_perf.body_bg,
    )
    app.lbl_perf_record.pack(side="right")

    corpo_perf = tk.Frame(card_perf.body, bg=card_perf.body_bg)
    corpo_perf.pack(fill="x")

    app.canvas_donut = tk.Canvas(
        corpo_perf, width=108, height=108, bg=card_perf.body_bg, highlightthickness=0, bd=0
    )
    app.canvas_donut.pack(side="left", padx=(0, 10), anchor="center")
    desenhar_donut_desempenho(app, 0, 0, 0, 0.0, 0, 0)

    grid_kpi = tk.Frame(corpo_perf, bg=card_perf.body_bg)
    grid_kpi.pack(side="left", fill="both", expand=True)
    grid_kpi.columnconfigure(0, weight=1, uniform="kpi")
    grid_kpi.columnconfigure(1, weight=1, uniform="kpi")
    grid_kpi.rowconfigure(0, weight=1, uniform="kpir")
    grid_kpi.rowconfigure(1, weight=1, uniform="kpir")

    tile_mvp, app.lbl_taxa_mvp, tip_mvp = criar_tile_kpi(
        grid_kpi,
        "MVP / SVP",
        bg_parent=card_perf.body_bg,
        tooltip_texto="Complete lutas rankeadas para calcular a taxa MVP/SVP.",
    )
    tile_mvp.grid(row=0, column=0, sticky="nsew", padx=(0, 3), pady=(0, 3))

    tile_score, app.lbl_score_tt, tip_score = criar_tile_kpi(
        grid_kpi,
        "Score TT",
        bg_parent=card_perf.body_bg,
        tooltip_texto="Score médio TikTatics das suas rankeadas.",
    )
    tile_score.grid(row=0, column=1, sticky="nsew", padx=(3, 0), pady=(0, 3))

    tile_dano, app.lbl_dano_medio, tip_dano = criar_tile_kpi(
        grid_kpi,
        "Dano Médio",
        bg_parent=card_perf.body_bg,
        tooltip_texto="Dano médio causado por combate rankeado.",
    )
    tile_dano.grid(row=1, column=0, sticky="nsew", padx=(0, 3), pady=(3, 0))

    tile_cura, app.lbl_cura_media, tip_cura = criar_tile_kpi(
        grid_kpi,
        "Cura Média",
        bg_parent=card_perf.body_bg,
        tooltip_texto="Cura média realizada por combate rankeado.",
    )
    tile_cura.grid(row=1, column=1, sticky="nsew", padx=(3, 0), pady=(3, 0))

    app._tips_kpi = {
        "mvp": tip_mvp,
        "score": tip_score,
        "dano": tip_dano,
        "cura": tip_cura,
    }

    bloco_seq = tk.Frame(card_perf.body, bg=card_perf.body_bg)
    bloco_seq.pack(fill="x", side="bottom")

    tk.Frame(bloco_seq, bg=COLORS["border_subtle"], height=1).pack(fill="x", pady=(6, 5))

    linha_seq_topo = tk.Frame(bloco_seq, bg=card_perf.body_bg)
    linha_seq_topo.pack(fill="x", pady=(0, 4))
    tk.Label(
        linha_seq_topo,
        text="SEQUÊNCIA RECENTE",
        font=tk_font(7, "bold"),
        fg=COLORS["text_muted"],
        bg=card_perf.body_bg,
    ).pack(side="left")
    tk.Label(
        linha_seq_topo, text="● SVP", font=tk_font(7, "normal"), fg=COLORS["cyan"], bg=card_perf.body_bg
    ).pack(side="right")
    tk.Label(
        linha_seq_topo, text="● MVP  ", font=tk_font(7, "normal"), fg=COLORS["gold"], bg=card_perf.body_bg
    ).pack(side="right")

    app.match_strip = MatchHistoryStrip(
        bloco_seq,
        bg=card_perf.body_bg,
        max_slots=12,
        ao_focar_partida=lambda p: atualizar_caption_partida(app, p),
    )
    app.match_strip.pack(fill="x")
    app.match_strip.set_partidas([])

    app.lbl_partida_detalhe = tk.Label(
        bloco_seq,
        text=formatar_resumo_sequencia([], max_slots=12),
        font=tk_font(7, "normal"),
        fg=COLORS["text_secondary"],
        bg=card_perf.body_bg,
        anchor="w",
    )
    app.lbl_partida_detalhe.pack(fill="x", pady=(4, 0))

    # ------------------------------------------------------------------
    # 3. BARRA INFERIOR & GAVETA TÉCNICA
    # ------------------------------------------------------------------
    sync_card = RoundedCard(
        app.container,
        bg_fill=COLORS["bg_card"],
        border_color=COLORS["border_subtle"],
        radius=RADIUS_CARD,
        pad_x=12,
        pad_y=8,
        outer_bg=COLORS["bg_canvas"],
    )
    sync_card.grid(row=2, column=0, sticky="ew")

    linha_sync_topo = tk.Frame(sync_card.body, bg=sync_card.body_bg)
    linha_sync_topo.pack(fill="x")

    app.footer_dot = StatusPulseDot(
        linha_sync_topo, size=14, state="idle", pulsing=False, outer_bg=sync_card.body_bg
    )
    app.footer_dot.pack(side="left", padx=(0, 6))

    app.lbl_estado_jogo = tk.Label(
        linha_sync_topo,
        text="Standby — aguardando o Wakfu abrir para capturar",
        font=tk_font(8, "bold"),
        fg=COLORS["gold_hover"],
        bg=sync_card.body_bg,
        anchor="w",
    )
    app.lbl_estado_jogo.pack(side="left", fill="x", expand=True)

    app.pill_contexto = PillBadge(
        linha_sync_topo, text="", variant="gold", font_size=7, pad_x=8, pad_y=1, outer_bg=sync_card.body_bg
    )
    app._tooltip_contexto = Tooltip(app.pill_contexto, "")

    app.lbl_contador = tk.Label(
        linha_sync_topo,
        text=app._formatar_texto_contador(0),
        font=tk_font(8, "bold"),
        fg=COLORS["cyan"],
        bg=sync_card.body_bg,
    )
    app.lbl_contador.pack(side="right")

    atualizar_label_estado_jogo(app)
    atualizar_pill_contexto(app)

    app.lbl_status = tk.Label(
        sync_card.body,
        text="Sincronização automática ativa; aguardando o fim do combate.",
        font=tk_font(8, "normal"),
        fg=COLORS["text_secondary"],
        bg=sync_card.body_bg,
        anchor="w",
    )
    app.lbl_status.pack(fill="x", pady=(2, 6))

    linha_controles = tk.Frame(sync_card.body, bg=sync_card.body_bg)
    linha_controles.pack(fill="x")

    tk.Checkbutton(
        linha_controles,
        text="Iniciar com o Windows",
        variable=app.var_iniciar_windows,
        command=app._alternar_iniciar_windows,
        font=tk_font(8, "normal"),
        fg=COLORS["text_secondary"],
        bg=sync_card.body_bg,
        selectcolor=COLORS["bg_input"],
        activebackground=sync_card.body_bg,
        activeforeground=COLORS["cyan"],
        cursor="hand2",
    ).pack(side="left")

    tk.Checkbutton(
        linha_controles,
        text="Notificações pós-luta",
        variable=app.var_toasts,
        command=app._alternar_toasts,
        font=tk_font(8, "normal"),
        fg=COLORS["text_secondary"],
        bg=sync_card.body_bg,
        selectcolor=COLORS["bg_input"],
        activebackground=sync_card.body_bg,
        activeforeground=COLORS["cyan"],
        cursor="hand2",
    ).pack(side="left", padx=(10, 0))

    RankedButton(
        linha_controles,
        text="🚪 Sair",
        variant="danger",
        height=26,
        font_size=8,
        pad_x=10,
        outer_bg=sync_card.body_bg,
        command=app._acao_sair,
    ).pack(side="right", padx=(5, 0))

    app.btn_toggle_tecnico = RankedButton(
        linha_controles,
        text="▾ Detalhes" if app._detalhes_tecnicos_abertos else "▸ Detalhes",
        variant="secondary",
        height=26,
        font_size=8,
        pad_x=10,
        outer_bg=sync_card.body_bg,
        command=app._alternar_gaveta_tecnica,
    )
    app.btn_toggle_tecnico.pack(side="right", padx=(5, 0))

    btn_zip = RankedButton(
        linha_controles,
        text="📦 ZIP",
        variant="secondary",
        height=26,
        font_size=8,
        pad_x=10,
        outer_bg=sync_card.body_bg,
        command=app._exportar_diagnostico,
    )
    btn_zip.pack(side="right", padx=(5, 0))
    Tooltip(btn_zip, "Exportar pacote de diagnóstico (.zip) para suporte.")

    btn_log = RankedButton(
        linha_controles,
        text="📂 Log",
        variant="secondary",
        height=26,
        font_size=8,
        pad_x=10,
        outer_bg=sync_card.body_bg,
        command=app._selecionar_log_manual,
    )
    btn_log.pack(side="right")
    Tooltip(btn_log, "Selecionar manualmente o arquivo wakfu_chat.log.")

    # Gaveta técnica expansível
    app.frame_gaveta_tecnica = RoundedCard(
        sync_card.body,
        bg_fill=COLORS["bg_input"],
        border_color=COLORS["border_subtle"],
        radius=RADIUS_CARD_INNER,
        pad_x=10,
        pad_y=7,
        outer_bg=sync_card.body_bg,
    )
    status_log = (
        f"Log: ...{app.caminho_log[-60:]}"
        if app.caminho_log
        else "⚠️ Log do Wakfu não localizado!"
    )
    app.lbl_log = tk.Label(
        app.frame_gaveta_tecnica.body,
        text=status_log,
        font=tk_font(8, "normal"),
        fg=COLORS["text_secondary"],
        bg=app.frame_gaveta_tecnica.body_bg,
        anchor="w",
    )
    app.lbl_log.pack(fill="x")

    app.lbl_operacional = tk.Label(
        app.frame_gaveta_tecnica.body,
        text="Fila offline: 0 | Hashes locais: 0",
        font=tk_font(8, "normal"),
        fg=COLORS["text_secondary"],
        bg=app.frame_gaveta_tecnica.body_bg,
        anchor="w",
    )
    app.lbl_operacional.pack(fill="x", pady=(2, 0))

    app.lbl_ultima_sync = tk.Label(
        app.frame_gaveta_tecnica.body,
        text="Última sync: ainda não registrada",
        font=tk_font(8, "normal"),
        fg=COLORS["text_muted"],
        bg=app.frame_gaveta_tecnica.body_bg,
        anchor="w",
    )
    app.lbl_ultima_sync.pack(fill="x", pady=(1, 6))

    acoes_gaveta = tk.Frame(app.frame_gaveta_tecnica.body, bg=app.frame_gaveta_tecnica.body_bg)
    acoes_gaveta.pack(fill="x")

    app.btn_reenviar_fila = RankedButton(
        acoes_gaveta,
        text="🔁 Reenviar fila",
        variant="secondary",
        height=25,
        font_size=8,
        pad_x=10,
        outer_bg=app.frame_gaveta_tecnica.body_bg,
        command=app._acao_reenviar_fila,
    )
    app.btn_reenviar_fila.pack(side="left", padx=(0, 6))
    Tooltip(app.btn_reenviar_fila, "Força o reenvio imediato dos combates salvos na fila offline.")

    btn_limpar = RankedButton(
        acoes_gaveta,
        text="🧹 Limpar hashes",
        variant="secondary",
        height=25,
        font_size=8,
        pad_x=10,
        outer_bg=app.frame_gaveta_tecnica.body_bg,
        command=app._acao_limpar_hashes,
    )
    btn_limpar.pack(side="left", padx=(0, 6))
    Tooltip(btn_limpar, "Remove apenas o cache local de partidas já sincronizadas.")

    btn_toast = RankedButton(
        acoes_gaveta,
        text="🔔 Testar aviso",
        variant="secondary",
        height=25,
        font_size=8,
        pad_x=10,
        outer_bg=app.frame_gaveta_tecnica.body_bg,
        command=app._acao_testar_toast,
    )
    btn_toast.pack(side="left")

    if app._detalhes_tecnicos_abertos:
        app.frame_gaveta_tecnica.pack(fill="x", pady=(7, 0))

    app._atualizar_status_operacional()
    app._status_after_id = app._agendar_ui(app._refresh_status_periodico, delay_ms=10000)
    app._carregar_resumo_em_segundo_plano(nome_exibir)
    app._agendar_sync_personagens_diaria()
