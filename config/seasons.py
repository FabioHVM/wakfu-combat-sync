# [ARQUIVO ESPELHADO AUTOMATICAMENTE DE wakfu_report — NÃO EDITE AQUI]
# Altere o arquivo original em wakfu_report e execute: python sync_core.py

"""Definição oficial das temporadas competitivas e regras de Elo PvM do TikTatics."""

from dataclasses import dataclass
from datetime import datetime, timezone
import math
import re
from typing import Callable, Dict, Iterable, List, Optional, Tuple
import unicodedata


@dataclass(frozen=True)
class Season:
    id: str
    name: str
    start_at: Optional[str] = None
    end_at: Optional[str] = None
    is_active: bool = False
    short_code: Optional[str] = None
    aliases: Tuple[str, ...] = ()


SEASONS: Dict[str, Season] = {
    "season_0": Season(
        id="season_0",
        name="Pré Temporada 0 (Beta)",
        start_at="2026-11-01T00:00:00+00:00",
        end_at=None,
        is_active=True,
        short_code="T0",
        aliases=("T0",),
    ),
    "all_time": Season(
        id="all_time",
        name="Histórico Geral (All-Time)",
        start_at=None,
        end_at=None,
        is_active=False,
        short_code="ALL",
    ),
}

DEFAULT_SEASON_ID = "season_0"

# Fonte única de aliases legados de chefes/calabouços (compartilhada com as views e o anti-farm).
ALIASES_BOSS_LEGADO: Dict[str, str] = {
    "arvraknela": "Arvraknela",
    "arvraknes": "Arvraknela",
    "calabouco arakne": "Arvraknela",
    "calabouço arakne": "Arvraknela",
    "calabouco arvrakne": "Arvraknela",
    "calabouço arvrakne": "Arvraknela",
}

_EPOCH_MIN_UTC = datetime.min.replace(tzinfo=timezone.utc)
_PREFIXOS_CONTEUDO_RE = re.compile(r"^(?:calabouco|dg|dungeon)(?:\s*[-:]\s*|\s+)")
_ESPACOS_RE = re.compile(r"\s+")

TIERS_ELO_PVM: List[dict] = [
    {
        "nome": "Divindade do Inglorium",
        "icone": "👑",
        "pontos_min": 320,
        "supremos_min": 15,
        "supremos_141_min": 10,
        "estase_5_min": 2,
        "cor": "#C8AA6E",
        "borda": "#C8AA6E",
        "borda_css": "#C8AA6E",
    },
    {
        "nome": "Semideus",
        "icone": "⚡",
        "pontos_min": 260,
        "supremos_min": 11,
        "supremos_141_min": 7,
        "estase_5_min": 2,
        "cor": "#0AC8B9",
        "borda": "#0AC8B9",
        "borda_css": "rgba(10,200,185,0.55)",
    },
    {
        "nome": "Mestre dos Doze",
        "icone": "📜",
        "pontos_min": 205,
        "supremos_min": 8,
        "supremos_141_min": 4,
        "estase_5_min": 2,
        "cor": "#A855F7",
        "borda": "#A855F7",
        "borda_css": "rgba(168,85,247,0.5)",
    },
    {
        "nome": "Diamante Polido",
        "icone": "💎",
        "pontos_min": 150,
        "supremos_min": 5,
        "supremos_141_min": 2,
        "estase_5_min": 2,
        "cor": "#38BDF8",
        "borda": "#38BDF8",
        "borda_css": "rgba(56,189,248,0.5)",
    },
    {
        "nome": "Esmeralda Polida",
        "icone": "💚",
        "pontos_min": 100,
        "supremos_min": 3,
        "supremos_141_min": 0,
        "estase_5_min": 2,
        "cor": "#10B981",
        "borda": "#10B981",
        "borda_css": "rgba(16,185,129,0.5)",
    },
    {
        "nome": "Ouro de Kama",
        "icone": "🪙",
        "pontos_min": 60,
        "supremos_min": 1,
        "supremos_141_min": 0,
        "estase_5_min": 2,
        "cor": "#EAB308",
        "borda": "#EAB308",
        "borda_css": "rgba(234,179,8,0.5)",
    },
    {
        "nome": "Prata Astral",
        "icone": "✨",
        "pontos_min": 35,
        "supremos_min": 0,
        "supremos_141_min": 0,
        "estase_5_min": 1,
        "cor": "#CBD5E1",
        "borda": "#64748B",
        "borda_css": "rgba(148,163,184,0.45)",
    },
    {
        "nome": "Bronze Rúnico",
        "icone": "🛡️",
        "pontos_min": 20,
        "supremos_min": 0,
        "supremos_141_min": 0,
        "estase_4_min": 1,
        "cor": "#D97706",
        "borda": "#B45309",
        "borda_css": "rgba(217,119,6,0.45)",
    },
    {
        "nome": "Ferro de Incarnam",
        "icone": "⛏️",
        "pontos_min": 8,
        "supremos_min": 0,
        "supremos_141_min": 0,
        "estase_3_min": 1,
        "cor": "#94A3B8",
        "borda": "#475569",
        "borda_css": "rgba(148,163,184,0.35)",
    },
    {
        "nome": "Madeira de Freixo",
        "icone": "🪵",
        "pontos_min": 1,
        "supremos_min": 0,
        "supremos_141_min": 0,
        "cor": "#C89B3C",
        "borda": "#855A1E",
        "borda_css": "rgba(161,98,7,0.45)",
    },
]

_MAPA_TIERS_POR_NOME: Dict[str, Tuple[int, dict]] = {
    t["nome"]: (i, t) for i, t in enumerate(TIERS_ELO_PVM)
}

TIER_SEM_ELO: dict = {
    "nome": "Sem Elo",
    "icone": "⚔️",
    "cor": "#94A3B8",
    "borda": "#334155",
    "borda_css": "#3C3C41",
    "pontos_min": 0,
    "supremos_min": 0,
    "supremos_141_min": 0,
}

ORDEM_ELOS: Dict[str, int] = {
    tier["nome"]: idx for idx, tier in enumerate(reversed(TIERS_ELO_PVM), start=1)
}

_CATEGORIAS_NAO_RANKEADAS = frozenset(
    {"pvp", "common", "luta comum", "comum", "pvm_common", "unranked"}
)
_CATEGORIAS_PVM_RANKEADO = frozenset(
    {"pvm_ranked", "pvm rankeado", "ranked", "ranked_pvm"}
)


def normalizar_nome_boss(nome: object) -> str:
    """Resolve aliases legados de chefes/calabouços preservando o nome original quando desconhecido."""
    texto = _ESPACOS_RE.sub(" ", str(nome or "").strip())
    if not texto:
        return ""
    return ALIASES_BOSS_LEGADO.get(texto.casefold(), texto)


def listar_temporadas() -> List[Season]:
    return list(SEASONS.values())


def obter_temporada(season_id: Optional[str] = None) -> Season:
    chave = (season_id or DEFAULT_SEASON_ID).strip()
    if chave in SEASONS:
        return SEASONS[chave]
    chave_low = chave.casefold()
    for temp in SEASONS.values():
        if temp.id.casefold() == chave_low:
            return temp
        if temp.short_code and temp.short_code.casefold() == chave_low:
            return temp
        if any(alias.casefold() == chave_low for alias in temp.aliases):
            return temp
    return SEASONS[DEFAULT_SEASON_ID]


def get_season_config(season_id: Optional[str] = None) -> dict:
    """Compatibilidade em dicionário para módulos web que esperam chaves legadas."""
    temp = obter_temporada(season_id)
    return {
        "id": temp.id,
        "short_code": temp.short_code or temp.id,
        "nome": temp.name,
        "inicio": temp.start_at[:10] if temp.start_at else None,
        "fim": temp.end_at[:10] if temp.end_at else None,
        "start_at": temp.start_at,
        "end_at": temp.end_at,
        "is_active": temp.is_active,
        "aliases": temp.aliases,
    }


def ids_temporada(season_id: Optional[str] = None) -> Tuple[str, ...]:
    """Retorna todos os identificadores válidos associados à temporada (ex.: ('season_0', 'T0'))."""
    temp = obter_temporada(season_id)
    vistos: List[str] = []
    for candidato in (temp.id, temp.short_code, *temp.aliases):
        if candidato and candidato not in vistos:
            vistos.append(candidato)
    return tuple(vistos)


def _parse_iso_datetime(valor: Optional[str]) -> Optional[datetime]:
    if isinstance(valor, datetime):
        return valor if valor.tzinfo else valor.replace(tzinfo=timezone.utc)
    if not valor:
        return None
    texto = str(valor).strip()
    if not texto:
        return None
    if texto.endswith(("Z", "z")):
        texto = texto[:-1] + "+00:00"
    try:
        dt = datetime.fromisoformat(texto)
    except ValueError:
        try:
            dt = datetime.fromisoformat(texto[:10])
        except ValueError:
            return None
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def _compilar_escopo_temporada(
    season_id: Optional[str] = None,
) -> Tuple[Season, bool, frozenset[str], Optional[datetime], Optional[datetime]]:
    temporada = obter_temporada(season_id)
    if temporada.id == "all_time":
        return temporada, True, frozenset(), None, None
    ids_cf = frozenset(ident.casefold() for ident in ids_temporada(temporada.id))
    inicio = _parse_iso_datetime(temporada.start_at)
    fim = _parse_iso_datetime(temporada.end_at)
    return temporada, False, ids_cf, inicio, fim


def _partida_no_escopo_temporada(
    partida: dict,
    *,
    is_all_time: bool,
    ids_cf: frozenset[str],
    inicio: Optional[datetime],
    fim: Optional[datetime],
    campo_timestamp: str = "match_timestamp",
) -> bool:
    if is_all_time:
        return True

    season_partida = str(partida.get("season_id") or "").strip()
    if season_partida:
        return season_partida.casefold() in ids_cf

    if inicio is None and fim is None:
        return True

    ts_bruto = (
        partida.get(campo_timestamp)
        or partida.get("match_timestamp")
        or partida.get("created_at")
        or partida.get("criado_em")
    )
    dt_partida = _parse_iso_datetime(ts_bruto)
    if dt_partida is None:
        return False

    if inicio is not None and dt_partida < inicio:
        return False
    if fim is not None and dt_partida > fim:
        return False
    return True


def partida_pertence_a_temporada(
    partida: dict,
    season_id: Optional[str] = None,
    campo_timestamp: str = "match_timestamp",
) -> bool:
    _, is_all_time, ids_cf, inicio, fim = _compilar_escopo_temporada(season_id)
    return _partida_no_escopo_temporada(
        partida,
        is_all_time=is_all_time,
        ids_cf=ids_cf,
        inicio=inicio,
        fim=fim,
        campo_timestamp=campo_timestamp,
    )


def filtrar_por_temporada(
    partidas: Iterable[dict],
    season_id: Optional[str] = None,
    campo_timestamp: str = "match_timestamp",
) -> List[dict]:
    _, is_all_time, ids_cf, inicio, fim = _compilar_escopo_temporada(season_id)
    return [
        p
        for p in partidas
        if _partida_no_escopo_temporada(
            p,
            is_all_time=is_all_time,
            ids_cf=ids_cf,
            inicio=inicio,
            fim=fim,
            campo_timestamp=campo_timestamp,
        )
    ]


def _to_int(valor: object, default: int = 0) -> int:
    if valor is None or isinstance(valor, bool):
        return default
    try:
        num = float(valor)
        return int(num) if math.isfinite(num) else default
    except (TypeError, ValueError, OverflowError):
        return default


def _to_bool(valor: object) -> bool:
    if isinstance(valor, bool):
        return valor
    if isinstance(valor, (int, float)):
        return valor != 0 and math.isfinite(float(valor))
    if isinstance(valor, str):
        return valor.strip().casefold() in {"true", "1", "yes", "sim", "t", "y"}
    return False


def _primeiro_texto_nao_vazio(*valores: object) -> str:
    for valor in valores:
        if valor is None:
            continue
        texto = str(valor).strip()
        if texto:
            return texto
    return ""


def _eh_combate_pvm_rankeado(item: dict, comb: dict) -> bool:
    raw_cat = _primeiro_texto_nao_vazio(
        comb.get("combat_category"),
        comb.get("_combat_category"),
        item.get("combat_category"),
        item.get("_combat_category"),
    ).casefold()
    modo = _primeiro_texto_nao_vazio(
        comb.get("modo"),
        comb.get("match_type"),
        comb.get("_modo_detectado"),
    ).casefold()

    if raw_cat in _CATEGORIAS_NAO_RANKEADAS or modo == "pvp":
        return False
    if raw_cat in _CATEGORIAS_PVM_RANKEADO:
        return True

    ranked_raw = (
        comb.get("is_ranked_pvm")
        if comb.get("is_ranked_pvm") is not None
        else comb.get("_is_ranked_pvm")
    )
    return modo == "pvm" and _to_bool(ranked_raw)


def _normalizar_chave_conteudo(
    comb: dict,
    adjusted_level: int,
    normalizar_nome_fn: Optional[Callable[[str], str]] = None,
) -> str:
    nome_bruto = _primeiro_texto_nao_vazio(
        comb.get("canonical_boss_name"),
        comb.get("boss_name"),
        comb.get("dungeon_name"),
        comb.get("titulo"),
    )
    if not nome_bruto:
        return f"lvl:{adjusted_level}"

    resolver = normalizar_nome_fn or normalizar_nome_boss
    nome_resolvido = str(resolver(nome_bruto) or "").strip()
    if nome_resolvido:
        nome_bruto = nome_resolvido

    sem_acentos = "".join(
        ch for ch in unicodedata.normalize("NFKD", nome_bruto) if not unicodedata.combining(ch)
    )
    normalizado = _ESPACOS_RE.sub(" ", sem_acentos.strip().casefold())
    sem_prefixo = _PREFIXOS_CONTEUDO_RE.sub("", normalizado).strip()
    chave_final = sem_prefixo if len(sem_prefixo) >= 3 else normalizado
    # Segunda passada resolve aliases caso o prefixo (ex.: "DG Calabouço Arakne") mascarasse a chave.
    return ALIASES_BOSS_LEGADO.get(chave_final, chave_final).casefold()


def calcular_pontos_vitoria_pvm(content_type: str, adjusted_level: int = 0, stasis_level: int = 0) -> int:
    """Calcula os pontos base de uma vitória PvM ponderando tipo, nível modulado e estase."""
    tipo = str(content_type or "").strip().casefold()
    if tipo == "ignored":
        return 0
    nivel = _to_int(adjusted_level)
    estase = _to_int(stasis_level)

    if tipo == "ultimate_boss":
        pontos = 8 if nivel >= 201 else (5 if nivel >= 141 else 3)
    elif tipo == "3_player":
        pontos = 4 if nivel >= 186 else (3 if nivel >= 111 else 2)
    else:
        pontos = 3 if nivel >= 186 else (2 if nivel >= 111 else 1)

    if estase >= 8:
        pontos += 2
    elif estase >= 5:
        pontos += 1
    return pontos


def listar_requisitos_faltantes_tier(
    *,
    pontos: int,
    vitorias_ub: int,
    vitorias_ub_141: int,
    e3: int,
    e4: int,
    e5: int,
    proximo_tier: dict,
) -> List[str]:
    """Retorna os requisitos pendentes para alcançar `proximo_tier`."""
    requisitos: List[str] = []
    faltam_pts = max(0, int(proximo_tier["pontos_min"]) - pontos)
    if faltam_pts > 0:
        requisitos.append(f"{faltam_pts} pt{'s' if faltam_pts > 1 else ''}")

    for nivel_estase, chave_min, atual_val in (
        (3, "estase_3_min", e3),
        (4, "estase_4_min", e4),
        (5, "estase_5_min", e5),
    ):
        faltam_e = max(0, int(proximo_tier.get(chave_min, 0)) - atual_val)
        if faltam_e > 0:
            requisitos.append(f"{faltam_e} DG{'s' if faltam_e > 1 else ''} Estase {nivel_estase}+")

    faltam_ub = max(0, int(proximo_tier.get("supremos_min", 0)) - vitorias_ub)
    faltam_ub_141 = max(0, int(proximo_tier.get("supremos_141_min", 0)) - vitorias_ub_141)
    if faltam_ub > 0 and faltam_ub_141 > 0:
        requisitos.append(f"{faltam_ub} Supremo{'s' if faltam_ub > 1 else ''} ({faltam_ub_141} Nvl 141+)")
    elif faltam_ub > 0:
        requisitos.append(f"{faltam_ub} Chefe{'s' if faltam_ub > 1 else ''} Supremo{'s' if faltam_ub > 1 else ''}")
    elif faltam_ub_141 > 0:
        requisitos.append(f"{faltam_ub_141} Supremo{'s' if faltam_ub_141 > 1 else ''} Nvl 141+")

    return requisitos


def avaliar_tier_pvm(
    *,
    pontos: int,
    vitorias_dg: int,
    vitorias_ub: int,
    vitorias_ub_141: int,
    e3: int,
    e4: int,
    e5: int,
    elo_salvo_nome: str = "",
) -> dict:
    """Converte métricas acumuladas de PvM no Elo correspondente e calcula progresso para o próximo tier."""
    tier_atual = TIER_SEM_ELO
    proximo_tier: Optional[dict] = TIERS_ELO_PVM[-1]

    for idx, tier in enumerate(TIERS_ELO_PVM):
        cumpre = (
            pontos >= tier["pontos_min"]
            and vitorias_ub >= tier.get("supremos_min", 0)
            and vitorias_ub_141 >= tier.get("supremos_141_min", 0)
            and e3 >= tier.get("estase_3_min", 0)
            and e4 >= tier.get("estase_4_min", 0)
            and e5 >= tier.get("estase_5_min", 0)
        )
        if cumpre:
            tier_atual = tier
            proximo_tier = TIERS_ELO_PVM[idx - 1] if idx > 0 else None
            break

    if tier_atual["nome"] == "Sem Elo" and elo_salvo_nome in _MAPA_TIERS_POR_NOME:
        i_salvo, t_salvo = _MAPA_TIERS_POR_NOME[elo_salvo_nome]
        tier_atual = t_salvo
        proximo_tier = TIERS_ELO_PVM[i_salvo - 1] if i_salvo > 0 else None

    if proximo_tier:
        piso = int(tier_atual.get("pontos_min", 0))
        alvo = int(proximo_tier["pontos_min"])
        progresso_pct = min(100, max(0, round(((pontos - piso) / max(alvo - piso, 1)) * 100)))
        requisitos = listar_requisitos_faltantes_tier(
            pontos=pontos,
            vitorias_ub=vitorias_ub,
            vitorias_ub_141=vitorias_ub_141,
            e3=e3,
            e4=e4,
            e5=e5,
            proximo_tier=proximo_tier,
        )
        if tier_atual["nome"] == "Sem Elo" and pontos == 0:
            condicao = f"Vença 1 DG Modulada (Estase 2+) para {proximo_tier['icone']} {proximo_tier['nome']}"
        elif requisitos:
            condicao = f"Faltam {' e '.join(requisitos)} para {proximo_tier['icone']} {proximo_tier['nome']}"
        else:
            condicao = f"Pronto para subir para {proximo_tier['icone']} {proximo_tier['nome']}!"
    else:
        progresso_pct = 100
        requisitos = []
        condicao = "👑 Tier máximo da temporada alcançado!"

    return {
        "elo": tier_atual["nome"],
        "icone": tier_atual["icone"],
        "cor": tier_atual["cor"],
        "borda": tier_atual["borda"],
        "borda_css": tier_atual.get("borda_css", tier_atual["borda"]),
        "pontos": pontos,
        "pontos_min_atual": int(tier_atual.get("pontos_min", 0)),
        "vitorias_calabouco": vitorias_dg,
        "vitorias_supremo": vitorias_ub,
        "vitorias_supremo_141": vitorias_ub_141,
        "vitorias_estase_3": e3,
        "vitorias_estase_4": e4,
        "vitorias_estase_5": e5,
        "proximo_tier": proximo_tier,
        "progresso_pct": progresso_pct,
        "requisitos_faltantes": requisitos,
        "condicao_subida": condicao,
    }


def acumular_vitorias_pvm_temporada(
    historico: Iterable[dict],
    season_id: Optional[str] = None,
    *,
    normalizar_nome_fn: Optional[Callable[[str], str]] = None,
) -> dict:
    """
    Fonte única de verdade para cálculo de Elo PvM sazonal (usada pelo site e pelo agente desktop):
    - Filtra lutas PvM rankeadas vencidas dentro da temporada;
    - Deduplica partidas onde múltiplos personagens da mesma conta participaram;
    - Ordena cronologicamente e aplica a regra anti-farm semanal ISO (reset segunda 00:00 UTC).
    """
    temp, is_all_time, ids_cf, inicio, fim = _compilar_escopo_temporada(season_id)
    vitorias_validas: List[Tuple[Optional[datetime], int, dict]] = []
    partidas_vistas: set[str] = set()

    for idx, item in enumerate(historico or []):
        if not isinstance(item, dict):
            continue
        comb = item.get("combates") or item.get("matches") or item.get("match") or {}
        if not isinstance(comb, dict) or not comb:
            continue

        if not _eh_combate_pvm_rankeado(item, comb):
            continue

        content_type = str(comb.get("content_type") or "").strip().casefold()
        if content_type == "ignored":
            continue

        vencedor = _primeiro_texto_nao_vazio(comb.get("time_vencedor"), comb.get("winner_team"))
        time_jogador = _primeiro_texto_nao_vazio(item.get("time"), item.get("team"))
        if not vencedor or time_jogador != vencedor:
            continue

        if not _partida_no_escopo_temporada(
            comb,
            is_all_time=is_all_time,
            ids_cf=ids_cf,
            inicio=inicio,
            fim=fim,
            campo_timestamp="criado_em",
        ):
            continue

        match_uid = _primeiro_texto_nao_vazio(
            comb.get("match_id"),
            comb.get("hash_luta"),
            comb.get("id"),
            item.get("match_id"),
            item.get("combate_id"),
        ) or f"row:{idx}"
        if match_uid in partidas_vistas:
            continue
        partidas_vistas.add(match_uid)

        ts_utc = _parse_iso_datetime(
            comb.get("criado_em") or comb.get("match_timestamp") or comb.get("created_at")
        )
        vitorias_validas.append((ts_utc, idx, comb))

    vitorias_validas.sort(
        key=lambda entry: (
            entry[0] or _EPOCH_MIN_UTC,
            entry[1],
        )
    )

    vitorias_dg = vitorias_ub = vitorias_ub_141 = 0
    e3 = e4 = e5 = pontos_acumulados = 0
    runs_sem_pontos_antifarm = 0
    melhor_semana: Dict[Tuple[int, int, str, int], Tuple[int, int]] = {}

    for ts_utc, idx, comb in vitorias_validas:
        content_type = str(comb.get("content_type") or "").strip().casefold()
        adjusted_level = _to_int(comb.get("adjusted_level"), 0)
        stasis_level = _to_int(comb.get("stasis_level"), 0)
        pontos_base = calcular_pontos_vitoria_pvm(content_type, adjusted_level, stasis_level)
        nome_conteudo = _normalizar_chave_conteudo(
            comb, adjusted_level, normalizar_nome_fn=normalizar_nome_fn
        )

        if ts_utc is not None:
            iso = ts_utc.astimezone(timezone.utc).isocalendar()
            ano_sem, num_sem = int(iso[0]), int(iso[1])
        else:
            ano_sem, num_sem = 0, idx

        chave_semanal = (ano_sem, num_sem, nome_conteudo, adjusted_level)
        prev_stasis, prev_pontos = melhor_semana.get(chave_semanal, (-1, 0))
        if prev_stasis < 0:
            pontos_ganhos = pontos_base
            melhor_semana[chave_semanal] = (stasis_level, pontos_base)
        elif stasis_level > prev_stasis:
            # Mantém +1 pt mínimo por degrau de Estase até confirmação da regra de pontuação.
            pontos_ganhos = max(1, pontos_base - prev_pontos)
            melhor_semana[chave_semanal] = (stasis_level, max(prev_pontos, pontos_base))
        else:
            pontos_ganhos = 0
            runs_sem_pontos_antifarm += 1

        pontos_acumulados += pontos_ganhos

        if stasis_level >= 3:
            e3 += 1
        if stasis_level >= 4:
            e4 += 1
        if stasis_level >= 5:
            e5 += 1

        if content_type == "ultimate_boss":
            vitorias_ub += 1
            if adjusted_level >= 141:
                vitorias_ub_141 += 1
        else:
            vitorias_dg += 1

    resultado = avaliar_tier_pvm(
        pontos=pontos_acumulados,
        vitorias_dg=vitorias_dg,
        vitorias_ub=vitorias_ub,
        vitorias_ub_141=vitorias_ub_141,
        e3=e3,
        e4=e4,
        e5=e5,
    )
    resultado["season_id"] = temp.id
    resultado["season_short_id"] = temp.short_code or temp.id
    resultado["season_nome"] = temp.name
    resultado["runs_sem_pontos_antifarm"] = runs_sem_pontos_antifarm
    resultado["vitorias_validas_total"] = len(vitorias_validas)
    return resultado
