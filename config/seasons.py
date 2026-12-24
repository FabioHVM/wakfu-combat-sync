# [ARQUIVO ESPELHADO AUTOMATICAMENTE DE wakfu_report — NÃO EDITE AQUI]
# Altere o arquivo original em wakfu_report e execute: python sync_core.py

"""Definição oficial das temporadas competitivas e regras de Elo PvM do TikTatics."""

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
import math
import re
from typing import Callable, Dict, Iterable, List, Optional, Tuple
import unicodedata
try:
    from zoneinfo import ZoneInfo
    _TZ_BRASILIA = ZoneInfo("America/Sao_Paulo")
except Exception:
    _TZ_BRASILIA = timezone(timedelta(hours=-3), name="America/Sao_Paulo")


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
}

_EPOCH_MIN_UTC = datetime.min.replace(tzinfo=timezone.utc)
_PREFIXOS_CONTEUDO_RE = re.compile(r"^(?:calabouco|dg|dungeon)(?:\s*[-:]\s*|\s+)")
_ESPACOS_RE = re.compile(r"\s+")

# Cada elo regular possui 3 subdivisões (III → II → I) de 100 pts cada (300 pts por elo).
# Portas existem SOMENTE na subida de elo (ex.: Madeira de Freixo I → Ferro de Incarnam III).
# Divindade do Inglorium é o tier máximo (ápice), sem subdivisões — apenas ranking por pontos.
DIVISOES_ELO: Tuple[str, ...] = ("III", "II", "I")
PONTOS_POR_SUBDIVISAO: int = 100
PONTOS_POR_ELO: int = PONTOS_POR_SUBDIVISAO * len(DIVISOES_ELO)

# Mantido vazio apenas para compatibilidade de imports externos.
# Promoções internas entre subdivisões (III→II e II→I) usam exclusivamente pontos.
PORTAS_DIVISAO_PVM: Dict[Tuple[str, str], dict] = {}

TIERS_ELO_PVM: List[dict] = [
    {
        "nome": "Divindade do Inglorium",
        "icone": "👑",
        "pontos_min": 2700,
        "pontos_base": 2700,
        "tem_divisoes": False,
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
        "pontos_min": 2400,
        "pontos_base": 2400,
        "tem_divisoes": True,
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
        "pontos_min": 2100,
        "pontos_base": 2100,
        "tem_divisoes": True,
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
        "pontos_min": 1800,
        "pontos_base": 1800,
        "tem_divisoes": True,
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
        "pontos_min": 1500,
        "pontos_base": 1500,
        "tem_divisoes": True,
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
        "pontos_min": 1200,
        "pontos_base": 1200,
        "tem_divisoes": True,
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
        "pontos_min": 900,
        "pontos_base": 900,
        "tem_divisoes": True,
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
        "pontos_min": 600,
        "pontos_base": 600,
        "tem_divisoes": True,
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
        "pontos_min": 300,
        "pontos_base": 300,
        "tem_divisoes": True,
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
        "pontos_base": 0,
        "tem_divisoes": True,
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
_SUFIXO_DIVISAO_RE = re.compile(r"\s+(III|II|I)$")

TIER_SEM_ELO: dict = {
    "nome": "Sem Elo",
    "icone": "⚔️",
    "cor": "#94A3B8",
    "borda": "#334155",
    "borda_css": "#3C3C41",
    "pontos_min": 0,
    "pontos_base": 0,
    "tem_divisoes": False,
    "supremos_min": 0,
    "supremos_141_min": 0,
}

# Pesos crescentes distintos para cada subdivisão (III < II < I) e entrada única
# para Divindade do Inglorium no topo (sem subdivisões).
ORDEM_ELOS: Dict[str, int] = {}
_ordem_cursor = 1
for _tier_elo in reversed(TIERS_ELO_PVM):
    ORDEM_ELOS[_tier_elo["nome"]] = _ordem_cursor
    if _tier_elo.get("tem_divisoes", True):
        for _div_suf in DIVISOES_ELO:
            ORDEM_ELOS[f"{_tier_elo['nome']} {_div_suf}"] = _ordem_cursor
            _ordem_cursor += 1
    else:
        _ordem_cursor += 1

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


_STASIS_MULTIPLIERS: Dict[int, float] = {
    2: 1.00,
    3: 1.10,
    4: 1.20,
    5: 1.35,
    6: 1.50,
    7: 1.65,
    8: 1.80,
    9: 1.95,
    10: 2.15,
}


def _chave_semana_domingo_20h(ts_utc: Optional[datetime], fallback_idx: int) -> Tuple[int, int]:
    """Retorna (ano, semana) com virada todo domingo às 20:00 (America/Sao_Paulo)."""
    if ts_utc is None:
        return 0, fallback_idx
    dt_brt = ts_utc.astimezone(_TZ_BRASILIA)
    # Desloca +4h no domingo 20:00 para alinhar com a virada de segunda 00:00 do calendário ISO.
    dt_ajustado = dt_brt + timedelta(hours=4)
    iso = dt_ajustado.isocalendar()
    return int(iso[0]), int(iso[1])


def _contar_equipe_e_sobreviventes(item: dict, comb: dict) -> Tuple[int, int]:
    """Extrai (jogadores_humanos, sobreviventes_humanos) a partir de classes_json/participants e knockouts."""
    classes = comb.get("classes_json") or {}
    humanos: List[str] = []
    if isinstance(classes, dict) and classes:
        for nome, cls in classes.items():
            cls_low = str(cls or "").strip().casefold()
            if nome and cls_low not in {"monstro", "chefe", "boss", "companheiro", "sistema"}:
                humanos.append(str(nome).strip())
    if not humanos:
        parts = comb.get("combate_participantes") or comb.get("participants") or []
        for p in parts:
            if not isinstance(p, dict):
                continue
            nome = str(p.get("nome_personagem") or p.get("character_name") or "").strip()
            cls_low = str(p.get("classe") or p.get("class_name") or "").strip().casefold()
            if nome and cls_low not in {"monstro", "chefe", "boss", "companheiro", "sistema"}:
                humanos.append(nome)
    total_humanos = max(1, len(humanos))
    knockouts_raw = comb.get("knockouts_json") or comb.get("nocautes_json") or {}
    if isinstance(knockouts_raw, dict) and humanos:
        ko_low = {str(k).strip().casefold() for k in knockouts_raw.keys()}
        vivos = sum(1 for h in humanos if h.casefold() not in ko_low)
    else:
        vivos = total_humanos
    return total_humanos, max(0, vivos)


def calcular_pontos_vitoria_pvm(
    content_type: str,
    adjusted_level: int = 0,
    stasis_level: int = 0,
    *,
    turn_count: int = 0,
    team_size: int = 1,
    survivors: Optional[int] = None,
) -> int:
    """
    Calcula os pontos de uma vitória PvM considerando:
    - Nível modulado da DG e tipo de conteúdo;
    - Multiplicador de Estase (E2–E10);
    - Bônus por velocidade (turnos), equipe e sobreviventes.
    """
    tipo = str(content_type or "").strip().casefold()
    if tipo == "ignored":
        return 0
    nivel = _to_int(adjusted_level)
    estase = _to_int(stasis_level)

    if tipo == "ultimate_boss":
        base = 15 if nivel >= 201 else (10 if nivel >= 141 else 6)
    elif tipo == "3_player":
        base = 9 if nivel >= 186 else (6 if nivel >= 111 else 4)
    else:
        base = 7 if nivel >= 186 else (5 if nivel >= 111 else 3)

    mult_estase = _STASIS_MULTIPLIERS.get(min(10, max(2, estase)), 1.00) if estase >= 2 else 1.00

    turnos = _to_int(turn_count)
    bonus_turnos = 0.0
    if turnos > 0:
        if turnos <= 4:
            bonus_turnos = 0.20
        elif turnos <= 7:
            bonus_turnos = 0.12
        elif turnos <= 10:
            bonus_turnos = 0.06

    equipe = max(1, _to_int(team_size, 1))
    bonus_equipe = 0.20 if equipe >= 4 else (0.10 if equipe >= 2 else 0.0)

    vivos = equipe if survivors is None else max(0, _to_int(survivors, equipe))
    bonus_sobreviventes = 0.0
    if equipe >= 2:
        if vivos >= equipe:
            bonus_sobreviventes = 0.10
        elif vivos * 2 >= equipe:
            bonus_sobreviventes = 0.05

    total = base * mult_estase * (1.0 + bonus_turnos + bonus_equipe + bonus_sobreviventes)
    return max(1, int(round(total)))


def _listar_requisitos_porta(
    *,
    vitorias_dg: int = 0,
    vitorias_ub: int,
    vitorias_ub_141: int,
    e3: int,
    e4: int,
    e5: int,
    alvo_reqs: dict,
) -> List[str]:
    """Lista apenas os requisitos de porta (sem pontos) pendentes para subida de elo."""
    requisitos: List[str] = []
    faltam_dg = max(0, int(alvo_reqs.get("vitorias_dg_min", 0)) - vitorias_dg)
    if faltam_dg > 0:
        requisitos.append(f"{faltam_dg} DG{'s' if faltam_dg > 1 else ''}")

    for nivel_estase, chave_min, atual_val in (
        (3, "estase_3_min", e3),
        (4, "estase_4_min", e4),
        (5, "estase_5_min", e5),
    ):
        faltam_e = max(0, int(alvo_reqs.get(chave_min, 0)) - atual_val)
        if faltam_e > 0:
            requisitos.append(f"{faltam_e} DG{'s' if faltam_e > 1 else ''} Estase {nivel_estase}+")

    faltam_ub = max(0, int(alvo_reqs.get("supremos_min", 0)) - vitorias_ub)
    faltam_ub_141 = max(0, int(alvo_reqs.get("supremos_141_min", 0)) - vitorias_ub_141)
    if faltam_ub > 0 and faltam_ub_141 > 0:
        requisitos.append(f"{faltam_ub} Supremo{'s' if faltam_ub > 1 else ''} ({faltam_ub_141} Nvl 141+)")
    elif faltam_ub > 0:
        requisitos.append(f"{faltam_ub} Chefe{'s' if faltam_ub > 1 else ''} Supremo{'s' if faltam_ub > 1 else ''}")
    elif faltam_ub_141 > 0:
        requisitos.append(f"{faltam_ub_141} Supremo{'s' if faltam_ub_141 > 1 else ''} Nvl 141+")

    return requisitos


def listar_requisitos_faltantes_tier(
    *,
    pontos: int,
    vitorias_ub: int,
    vitorias_ub_141: int,
    e3: int,
    e4: int,
    e5: int,
    proximo_tier: dict,
    vitorias_dg: int = 0,
) -> List[str]:
    """Retorna os requisitos pendentes (pontos + porta) para alcançar `proximo_tier`."""
    requisitos: List[str] = []
    faltam_pts = max(0, int(proximo_tier["pontos_min"]) - pontos)
    if faltam_pts > 0:
        requisitos.append(f"{faltam_pts} pt{'s' if faltam_pts > 1 else ''}")

    requisitos.extend(
        _listar_requisitos_porta(
            vitorias_dg=vitorias_dg,
            vitorias_ub=vitorias_ub,
            vitorias_ub_141=vitorias_ub_141,
            e3=e3,
            e4=e4,
            e5=e5,
            alvo_reqs=proximo_tier,
        )
    )
    return requisitos


def _formatar_nome_com_divisao(nome_base: str, divisao: str) -> str:
    return f"{nome_base} {divisao}".strip() if divisao else nome_base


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
    """
    Converte métricas acumuladas de PvM no Elo + subdivisão (III/II/I) correspondente.
    - Cada elo regular possui 3 subdivisões de 100 pts (300 pts por elo), sem portas internas.
    - Portas de promoção são exigidas somente na subida de elo (ex.: Madeira I → Ferro III).
    - Divindade do Inglorium não possui subdivisões: a disputa ocorre apenas no ranking por pontos.
    - `progresso_pct` reflete exclusivamente os pontos da subdivisão atual (0–100%),
      sem ser distorcido por portas de promoção pendentes.
    """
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

    if elo_salvo_nome:
        elo_salvo_base = _SUFIXO_DIVISAO_RE.sub("", elo_salvo_nome.strip())
        if elo_salvo_base in _MAPA_TIERS_POR_NOME:
            i_salvo, t_salvo = _MAPA_TIERS_POR_NOME[elo_salvo_base]
            ordem_atual = ORDEM_ELOS.get(tier_atual["nome"], 0)
            ordem_salva = ORDEM_ELOS.get(elo_salvo_base, 0)
            if tier_atual["nome"] == "Sem Elo" or (
                ordem_salva > ordem_atual and pontos >= t_salvo["pontos_min"]
            ):
                tier_atual = t_salvo
                proximo_tier = TIERS_ELO_PVM[i_salvo - 1] if i_salvo > 0 else None

    elo_base = tier_atual["nome"]
    tem_divisoes = bool(tier_atual.get("tem_divisoes", False))
    pontos_base_elo = int(tier_atual.get("pontos_base", tier_atual.get("pontos_min", 0)))

    aguardando_porta = False
    ranking_por_pontos = False
    requisitos_porta: List[str] = []
    requisitos_faltantes: List[str] = []
    proximo_alvo: Optional[dict] = None
    divisao = ""

    if elo_base == "Sem Elo":
        pontos_no_elo = 0
        pontos_na_divisao = 0
        progresso_pct = 0
        progresso_elo_pct = 0
        faltam_pts_divisao = 0
        faltam_pts_elo = 0
        if proximo_tier:
            prox_div_ini = DIVISOES_ELO[0] if proximo_tier.get("tem_divisoes", False) else ""
            nome_prox = _formatar_nome_com_divisao(proximo_tier["nome"], prox_div_ini)
            proximo_alvo = {
                "nome": nome_prox,
                "elo_base": proximo_tier["nome"],
                "divisao": prox_div_ini,
                "icone": proximo_tier["icone"],
                "pontos_min": int(proximo_tier["pontos_min"]),
                "requisitos_porta": [],
                "tipo": "elo",
            }
            condicao = f"Vença 1 DG Modulada (Estase 2+) para {proximo_tier['icone']} {nome_prox}"
        else:
            condicao = ""
    elif not proximo_tier:
        ranking_por_pontos = True
        tem_divisoes = False
        pontos_no_elo = PONTOS_POR_ELO
        pontos_na_divisao = PONTOS_POR_SUBDIVISAO
        progresso_pct = 100
        progresso_elo_pct = 100
        faltam_pts_divisao = 0
        faltam_pts_elo = 0
        condicao = f"👑 Sem subdivisões · Ranking por pontos ({pontos} pts)"
    else:
        offset_elo = max(0, pontos - pontos_base_elo)
        max_div_idx = len(DIVISOES_ELO) - 1 if tem_divisoes else 0

        if tem_divisoes:
            div_idx = min(max_div_idx, offset_elo // PONTOS_POR_SUBDIVISAO)
            divisao = DIVISOES_ELO[div_idx]
        else:
            div_idx = 0

        piso_div_rel = div_idx * PONTOS_POR_SUBDIVISAO
        teto_div_rel = (div_idx + 1) * PONTOS_POR_SUBDIVISAO

        pontos_no_elo = min(PONTOS_POR_ELO, offset_elo)
        pontos_na_divisao = min(PONTOS_POR_SUBDIVISAO, max(0, offset_elo - piso_div_rel))
        progresso_pct = min(100, max(0, round((pontos_na_divisao / PONTOS_POR_SUBDIVISAO) * 100)))
        progresso_elo_pct = min(100, max(0, round((pontos_no_elo / PONTOS_POR_ELO) * 100)))

        faltam_pts_divisao = max(0, (pontos_base_elo + teto_div_rel) - pontos)
        faltam_pts_elo = max(0, int(proximo_tier["pontos_min"]) - pontos)

        if tem_divisoes and div_idx < max_div_idx:
            # Subida interna (III→II ou II→I): sem portas, somente pontos.
            prox_div = DIVISOES_ELO[div_idx + 1]
            nome_prox_div = _formatar_nome_com_divisao(elo_base, prox_div)
            requisitos_faltantes = (
                [f"{faltam_pts_divisao} pt{'s' if faltam_pts_divisao > 1 else ''}"]
                if faltam_pts_divisao > 0
                else []
            )
            proximo_alvo = {
                "nome": nome_prox_div,
                "elo_base": elo_base,
                "divisao": prox_div,
                "icone": tier_atual["icone"],
                "pontos_min": pontos_base_elo + teto_div_rel,
                "requisitos_porta": [],
                "tipo": "divisao",
            }
            if requisitos_faltantes:
                condicao = f"Faltam {' e '.join(requisitos_faltantes)} para {tier_atual['icone']} {nome_prox_div}"
            else:
                condicao = f"Pronto para subir para {tier_atual['icone']} {nome_prox_div}!"
        else:
            # Subida de elo (ex.: Madeira I → Ferro III ou Semideus I → Divindade): aplica porta.
            prox_elo_div = DIVISOES_ELO[0] if proximo_tier.get("tem_divisoes", False) else ""
            nome_prox_elo = _formatar_nome_com_divisao(proximo_tier["nome"], prox_elo_div)
            requisitos_porta = _listar_requisitos_porta(
                vitorias_dg=vitorias_dg,
                vitorias_ub=vitorias_ub,
                vitorias_ub_141=vitorias_ub_141,
                e3=e3,
                e4=e4,
                e5=e5,
                alvo_reqs=proximo_tier,
            )
            requisitos_faltantes = listar_requisitos_faltantes_tier(
                pontos=pontos,
                vitorias_ub=vitorias_ub,
                vitorias_ub_141=vitorias_ub_141,
                e3=e3,
                e4=e4,
                e5=e5,
                proximo_tier=proximo_tier,
                vitorias_dg=vitorias_dg,
            )
            proximo_alvo = {
                "nome": nome_prox_elo,
                "elo_base": proximo_tier["nome"],
                "divisao": prox_elo_div,
                "icone": proximo_tier["icone"],
                "pontos_min": int(proximo_tier["pontos_min"]),
                "requisitos_porta": requisitos_porta,
                "tipo": "elo",
            }
            if faltam_pts_elo == 0 and requisitos_porta:
                aguardando_porta = True
                condicao = f"Aguardando porta: {' e '.join(requisitos_porta)} para {proximo_tier['icone']} {nome_prox_elo}"
            elif requisitos_faltantes:
                condicao = f"Faltam {' e '.join(requisitos_faltantes)} para {proximo_tier['icone']} {nome_prox_elo}"
            else:
                condicao = f"Pronto para subir para {proximo_tier['icone']} {nome_prox_elo}!"

    elo_completo = _formatar_nome_com_divisao(elo_base, divisao)

    return {
        "elo": elo_base,
        "elo_base": elo_base,
        "divisao": divisao,
        "elo_completo": elo_completo,
        "tem_divisoes": tem_divisoes,
        "ranking_por_pontos": ranking_por_pontos,
        "icone": tier_atual["icone"],
        "cor": tier_atual["cor"],
        "borda": tier_atual["borda"],
        "borda_css": tier_atual.get("borda_css", tier_atual["borda"]),
        "pontos": pontos,
        "pontos_min_atual": int(tier_atual.get("pontos_min", 0)),
        "pontos_base_elo": pontos_base_elo,
        "pontos_no_elo": pontos_no_elo,
        "meta_elo": PONTOS_POR_ELO,
        "pontos_na_divisao": pontos_na_divisao,
        "meta_divisao": PONTOS_POR_SUBDIVISAO,
        "faltam_pts_divisao": faltam_pts_divisao,
        "faltam_pts_elo": faltam_pts_elo,
        "vitorias_calabouco": vitorias_dg,
        "vitorias_supremo": vitorias_ub,
        "vitorias_supremo_141": vitorias_ub_141,
        "vitorias_estase_3": e3,
        "vitorias_estase_4": e4,
        "vitorias_estase_5": e5,
        "proximo_tier": proximo_tier,
        "proximo_alvo": proximo_alvo,
        "progresso_pct": progresso_pct,
        "progresso_elo_pct": progresso_elo_pct,
        "aguardando_porta": aguardando_porta,
        "requisitos_porta": requisitos_porta,
        "requisitos_faltantes": requisitos_faltantes,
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
    - Ordena cronologicamente e aplica a regra anti-farm semanal (domingo 20:00 America/Sao_Paulo).
    """
    temp, is_all_time, ids_cf, inicio, fim = _compilar_escopo_temporada(season_id)
    vitorias_validas: List[Tuple[Optional[datetime], int, dict, dict]] = []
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
        vitorias_validas.append((ts_utc, idx, comb, item))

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

    for ts_utc, idx, comb, item_origem in vitorias_validas:
        content_type = str(comb.get("content_type") or "").strip().casefold()
        adjusted_level = _to_int(comb.get("adjusted_level"), 0)
        stasis_level = _to_int(comb.get("stasis_level"), 0)
        turnos_luta = _to_int(comb.get("turn_count") or comb.get("turnos"), 0)
        tam_equipe, sobreviventes = _contar_equipe_e_sobreviventes(item_origem, comb)
        pontos_base = calcular_pontos_vitoria_pvm(
            content_type,
            adjusted_level,
            stasis_level,
            turn_count=turnos_luta,
            team_size=tam_equipe,
            survivors=sobreviventes,
        )
        nome_conteudo = _normalizar_chave_conteudo(
            comb, adjusted_level, normalizar_nome_fn=normalizar_nome_fn
        )

        ano_sem, num_sem = _chave_semana_domingo_20h(ts_utc, idx)

        chave_semanal = (ano_sem, num_sem, nome_conteudo, adjusted_level)
        prev_stasis, prev_pontos = melhor_semana.get(chave_semanal, (-1, 0))
        if prev_stasis < 0:
            pontos_ganhos = pontos_base
            melhor_semana[chave_semanal] = (stasis_level, pontos_base)
        elif stasis_level > prev_stasis:
            # Repetição semanal em Estase maior com baú rende 70% dos pontos da run.
            pontos_ganhos = max(1, int(round(pontos_base * 0.70)))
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
