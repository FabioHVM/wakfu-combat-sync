from datetime import datetime, timezone
from html import escape
from typing import Optional

from config.seasons import (
    DEFAULT_SEASON_ID,
    ORDEM_ELOS,
    TIERS_ELO_PVM,
    acumular_vitorias_pvm_temporada,
    avaliar_tier_pvm,
    calcular_pontos_vitoria_pvm,  # noqa: F401 (mantido para compatibilidade de imports externos)
    get_season_config,
    ids_temporada,
    obter_temporada,
)
from services.supabase_client import get_supabase_client

BADGES_PERMANENTES_CATALOGO = {
    "fundador_era_zero": {
        "icone": "💠",
        "nome": "Fundador da Era Zero",
        "tooltip": "Membro fundador da fase de testes fechados. Presente desde o primeiro log sincronizado.",
        "cor_texto": "#0AC8B9",
        "cor_borda": "rgba(10, 200, 185, 0.55)",
        "bg": "linear-gradient(135deg, rgba(10, 200, 185, 0.16) 0%, rgba(168, 85, 247, 0.16) 100%)",
    },
}


def _obter_temporada_ativa(temporada: Optional[dict] = None) -> dict:
    if isinstance(temporada, dict) and temporada.get("id"):
        base = get_season_config(str(temporada["id"]))
        return {**base, **temporada}
    return get_season_config(DEFAULT_SEASON_ID)


def determinar_tier_pvm(
    vitorias_calabouco: int,
    vitorias_supremo: int,
    pontos: int | None = None,
    vitorias_supremo_141: int | None = None,
    *,
    vitorias_estase_3: int | None = None,
    vitorias_estase_4: int | None = None,
    vitorias_estase_5: int | None = None,
) -> dict:
    """Wrapper de compatibilidade sobre `config.seasons.avaliar_tier_pvm`."""
    total_vitorias = int(vitorias_calabouco) + int(vitorias_supremo)
    pontos_totais = int(pontos) if pontos is not None else (int(vitorias_calabouco) + (int(vitorias_supremo) * 3))
    ub_141 = int(vitorias_supremo_141) if vitorias_supremo_141 is not None else int(vitorias_supremo)
    e3 = int(vitorias_estase_3) if vitorias_estase_3 is not None else total_vitorias
    e4 = int(vitorias_estase_4) if vitorias_estase_4 is not None else total_vitorias
    e5 = int(vitorias_estase_5) if vitorias_estase_5 is not None else total_vitorias

    return avaliar_tier_pvm(
        pontos=pontos_totais,
        vitorias_dg=int(vitorias_calabouco),
        vitorias_ub=int(vitorias_supremo),
        vitorias_ub_141=ub_141,
        e3=e3,
        e4=e4,
        e5=e5,
    )


def calcular_elo_temporada_historico(historico: list, temporada: dict | None = None) -> dict:
    """Delega o cálculo completo de Elo PvM sazonal para `config.seasons.acumular_vitorias_pvm_temporada`."""
    temp = _obter_temporada_ativa(temporada)
    resultado = acumular_vitorias_pvm_temporada(historico or [], season_id=str(temp["id"]))
    resultado["season_id"] = temp["id"]
    resultado["season_short_id"] = temp.get("short_code") or temp["id"]
    resultado["season_nome"] = temp["nome"]
    return resultado


def _elo_do_registro_salvo(registro: dict, temporada: dict | None = None) -> dict:
    temp = _obter_temporada_ativa(temporada)
    v_dg = int(registro.get("vitorias_calabouco") or 0)
    v_ub = int(registro.get("vitorias_supremo") or 0)
    pontos = int(registro.get("pontos_temporada") or 0)

    ub_141_raw = registro.get("vitorias_supremo_141")
    e3_raw = registro.get("vitorias_estase_3")
    e4_raw = registro.get("vitorias_estase_4")
    e5_raw = registro.get("vitorias_estase_5")

    elo = avaliar_tier_pvm(
        pontos=pontos,
        vitorias_dg=v_dg,
        vitorias_ub=v_ub,
        vitorias_ub_141=int(ub_141_raw) if ub_141_raw is not None else 0,
        e3=int(e3_raw) if e3_raw is not None else 0,
        e4=int(e4_raw) if e4_raw is not None else 0,
        e5=int(e5_raw) if e5_raw is not None else 0,
        elo_salvo_nome=str(registro.get("elo_atual") or "").strip(),
    )
    elo["season_id"] = temp["id"]
    elo["season_short_id"] = temp.get("short_code") or temp["id"]
    elo["season_nome"] = temp["nome"]
    return elo


def _garantir_badge_fundador_era_zero(client, user_id: str, badges_atuais: list[str]) -> list[str]:
    """Concede automaticamente a badge Fundador da Era Zero para contas ativas durante a Temporada 0."""
    if "fundador_era_zero" in badges_atuais:
        return badges_atuais

    temp = _obter_temporada_ativa()
    if "season_0" not in ids_temporada(str(temp.get("id") or "")):
        return badges_atuais

    if not temp.get("is_active", True):
        return badges_atuais

    hoje = datetime.now(timezone.utc).date()
    inicio_str = temp.get("inicio")
    fim_str = temp.get("fim")

    if inicio_str:
        dt_ini = datetime.fromisoformat(str(inicio_str)[:10]).date()
        if hoje < dt_ini:
            return badges_atuais
    if fim_str:
        dt_fim = datetime.fromisoformat(str(fim_str)[:10]).date()
        if hoje > dt_fim:
            return badges_atuais

    if client and user_id:
        try:
            client.table("user_badges").upsert(
                {"user_id": str(user_id), "badge_slug": "fundador_era_zero", "destaque": True},
                on_conflict="user_id,badge_slug",
            ).execute()
        except Exception:
            pass

    return ["fundador_era_zero", *badges_atuais]


def _sincronizar_rank_temporada(
    client,
    user_id: str,
    elo_info: dict,
    registro_existente: dict | None,
    season_id_persistir: str,
):
    """Atualiza o progresso da temporada atual preservando o pico máximo atingido e evitando duplicatas."""
    elo_novo = elo_info.get("elo", "Sem Elo")
    elo_ant_max = (registro_existente or {}).get("elo_maximo") or "Sem Elo"
    elo_maximo = (
        elo_novo
        if ORDEM_ELOS.get(elo_novo, 0) >= ORDEM_ELOS.get(elo_ant_max, 0)
        else elo_ant_max
    )

    payload = {
        "user_id": str(user_id),
        "season_id": season_id_persistir,
        "elo_atual": elo_novo,
        "elo_maximo": elo_maximo,
        "vitorias_calabouco": int(elo_info.get("vitorias_calabouco", 0)),
        "vitorias_supremo": int(elo_info.get("vitorias_supremo", 0)),
        "pontos_temporada": int(elo_info.get("pontos", 0)),
    }
    try:
        client.table("season_ranks").upsert(payload, on_conflict="user_id,season_id").execute()
    except Exception:
        pass


def carregar_badges_e_elos_perfil(
    user_id: str,
    historico: list | None = None,
    *,
    sincronizar: bool = False,
    client=None,
) -> dict:
    """Carrega badges permanentes, calcula/atualiza elo da temporada atual e lista temporadas anteriores."""
    sb = client or get_supabase_client()
    temp = _obter_temporada_ativa()
    season_ids_atuais = set(ids_temporada(str(temp["id"])))

    badges_permanentes: list[str] = []
    ranks_salvos: list[dict] = []

    if sb and user_id:
        try:
            resp_b = (
                sb.table("user_badges")
                .select("badge_slug")
                .eq("user_id", str(user_id))
                .eq("destaque", True)
                .order("concedida_em")
                .execute()
            )
            badges_permanentes = [str(r["badge_slug"]) for r in (resp_b.data or []) if r.get("badge_slug")]
        except Exception:
            pass

        try:
            resp_r = (
                sb.table("season_ranks")
                .select("season_id, elo_atual, elo_maximo, vitorias_calabouco, vitorias_supremo, pontos_temporada")
                .eq("user_id", str(user_id))
                .execute()
            )
            ranks_salvos = list(resp_r.data or [])
        except Exception:
            pass

    if sincronizar and user_id:
        badges_permanentes = _garantir_badge_fundador_era_zero(sb, str(user_id), badges_permanentes)

    rank_atual_salvo = next(
        (r for r in ranks_salvos if str(r.get("season_id") or "").strip() in season_ids_atuais),
        None,
    )
    season_id_persistir = str((rank_atual_salvo or {}).get("season_id") or temp["id"]).strip()

    if historico is not None:
        elo_atual = calcular_elo_temporada_historico(historico, temp)
        if not historico and rank_atual_salvo and int(rank_atual_salvo.get("pontos_temporada") or 0) > 0:
            elo_atual = _elo_do_registro_salvo(rank_atual_salvo, temp)
        elif sincronizar and sb and user_id:
            _sincronizar_rank_temporada(sb, str(user_id), elo_atual, rank_atual_salvo, season_id_persistir)
    elif rank_atual_salvo:
        elo_atual = _elo_do_registro_salvo(rank_atual_salvo, temp)
    else:
        elo_atual = calcular_elo_temporada_historico([], temp)

    historico_temporadas = [
        r for r in ranks_salvos
        if str(r.get("season_id") or "").strip() not in season_ids_atuais
    ]

    return {
        "badges_permanentes": badges_permanentes,
        "elo_atual": elo_atual,
        "historico_temporadas": historico_temporadas,
    }


def renderizar_badges_cabecalho_html(
    badges_permanentes_slugs: list[str],
    elo_temporada_atual: dict | None = None,
    historico_temporadas: list[dict] | None = None,
) -> str:
    """Gera as pílulas de badges permanentes e sazonais para o cabeçalho do perfil."""
    pilulas = []

    for slug in badges_permanentes_slugs or []:
        meta = BADGES_PERMANENTES_CATALOGO.get(slug)
        if not meta:
            continue
        pilulas.append(
            f'<span title="{escape(meta["tooltip"])}" style="display:inline-flex;align-items:center;gap:5px;'
            f'background:{meta["bg"]};color:{meta["cor_texto"]};border:1px solid {meta["cor_borda"]};'
            f'border-radius:5px;padding:3px 9px;font-size:11.5px;font-weight:800;cursor:help;">'
            f'{meta["icone"]} {escape(meta["nome"])}</span>'
        )

    if elo_temporada_atual and elo_temporada_atual.get("elo") != "Sem Elo":
        label_season = str(
            elo_temporada_atual.get("season_short_id")
            or obter_temporada(str(elo_temporada_atual.get("season_id") or "")).short_code
            or elo_temporada_atual.get("season_id")
            or "T0"
        )
        borda_css = elo_temporada_atual.get("borda_css") or elo_temporada_atual.get("borda") or "#3C3C41"
        tip = (
            f"{elo_temporada_atual['season_nome']}: "
            f"{elo_temporada_atual['vitorias_calabouco']} calabouços e "
            f"{elo_temporada_atual['vitorias_supremo']} Chefes Supremos vencidos "
            f"({elo_temporada_atual['pontos']} pts)"
        )
        pilulas.append(
            f'<span title="{escape(tip)}" style="display:inline-flex;align-items:center;gap:5px;'
            f'background:rgba(15,23,42,0.85);color:{elo_temporada_atual["cor"]};'
            f'border:1px solid {borda_css};'
            f'border-radius:5px;padding:3px 9px;font-size:11.5px;font-weight:800;cursor:help;">'
            f'{elo_temporada_atual["icone"]} {escape(label_season)} · {escape(elo_temporada_atual["elo"])}</span>'
        )

    tiers_por_nome = {t["nome"]: t for t in TIERS_ELO_PVM}
    for reg_ant in historico_temporadas or []:
        sid_raw = str(reg_ant.get("season_id") or "").strip()
        elo_max = str(reg_ant.get("elo_maximo") or "").strip()
        if not sid_raw or not elo_max or elo_max == "Sem Elo":
            continue
        temp_ant = obter_temporada(sid_raw)
        sid_label = temp_ant.short_code or sid_raw
        tier_ref = tiers_por_nome.get(elo_max)
        cor = tier_ref["cor"] if tier_ref else "#A09B8C"
        icone = tier_ref["icone"] if tier_ref else "🏅"
        pilulas.append(
            f'<span title="Pico alcançado na {escape(temp_ant.name)}: {escape(elo_max)}" '
            f'style="display:inline-flex;align-items:center;gap:4px;background:rgba(15,23,42,0.55);'
            f'color:{cor};border:1px solid rgba(255,255,255,0.14);border-radius:5px;'
            f'padding:2px 7px;font-size:11px;font-weight:700;opacity:0.9;cursor:help;">'
            f'{icone} {escape(sid_label)} · {escape(elo_max)}</span>'
        )

    if not pilulas:
        return ""
    return f'<div style="display:flex;flex-wrap:wrap;gap:6px;margin-top:8px;">{"".join(pilulas)}</div>'


def renderizar_progresso_elo_html(elo_info: dict) -> str:
    """Card compacto de progresso do Elo PvM da temporada para a coluna lateral do perfil."""
    if not elo_info:
        return ""

    elo = elo_info.get("elo", "Sem Elo")
    icone = elo_info.get("icone", "⚔️")
    cor = elo_info.get("cor", "#9BA8B5")
    pontos = int(elo_info.get("pontos", 0))
    v_dg = int(elo_info.get("vitorias_calabouco", 0))
    v_ub = int(elo_info.get("vitorias_supremo", 0))
    prox = elo_info.get("proximo_tier")
    pct = int(elo_info.get("progresso_pct", 0))
    requisitos = elo_info.get("requisitos_faltantes") or []

    if prox:
        txt_prox = (
            f"Faltam <b>{' e '.join(escape(r) for r in requisitos)}</b> para {prox['icone']} {escape(prox['nome'])}"
            if requisitos else f"Pronto para subir para {prox['icone']} {escape(prox['nome'])}!"
        )
    else:
        pct = 100
        txt_prox = "👑 Tier máximo da temporada alcançado!"

    return (
        f'<div style="background:#091428;border:1px solid #1E2328;border-left:3px solid {cor};'
        f'border-radius:8px;padding:11px 13px;margin-bottom:12px;">'
        f'<div style="display:flex;justify-content:space-between;align-items:center;">'
        f'<span style="font-size:10.5px;font-weight:700;color:#A09B8C;text-transform:uppercase;">'
        f'Elo PvM · {escape(elo_info.get("season_nome", "Temporada"))}</span>'
        f'<span style="font-size:11px;font-weight:800;color:{cor};">{pontos} pts</span></div>'
        f'<div style="font-size:17px;font-weight:900;color:{cor};margin:4px 0 2px;">{icone} {escape(elo)}</div>'
        f'<div style="font-size:11px;color:#C8C5BD;margin-bottom:7px;">'
        f'🏰 <b>{v_dg}</b> calabouços &nbsp;•&nbsp; 🐉 <b>{v_ub}</b> Chefes Supremos</div>'
        f'<div style="height:6px;background:#1E2328;border-radius:4px;overflow:hidden;margin-bottom:5px;">'
        f'<div style="width:{pct}%;height:100%;background:{cor};border-radius:4px;"></div></div>'
        f'<div style="font-size:10.5px;color:#A09B8C;">{txt_prox}</div>'
        f'</div>'
    )