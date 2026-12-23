# [ARQUIVO ESPELHADO AUTOMATICAMENTE DE wakfu_report — NÃO EDITE AQUI]
# Altere o arquivo original em wakfu_report e execute: python sync_core.py

from collections import Counter
from dataclasses import dataclass, field
from datetime import datetime
from functools import lru_cache
import json
from pathlib import Path
import re
from typing import Dict, FrozenSet, List, Optional, Set, Tuple
import unicodedata
import pandas as pd

from models.combat import Combat
from models.combat_event import CombatEvent
from models.combat_state import CombatParserState
from parser.regex_patterns import (
    RE_APLICA_ESTADO, RE_ARMADURA_DANO, RE_ARMADURA_GANHO, RE_BASE,
    RE_BAU_CALABOUCO_V2, RE_CURA, RE_DANO, RE_FICHA_CALABOUCO_V2, RE_INVOCA,
    RE_JOGO_BASE, RE_KO, RE_LANCA, RE_NIVEL_AJUSTADO, RE_NIVEL_REAL,
    RE_RECURSO, RE_RESIST, RE_SAIU_GRUPO,
)
from services.class_detector import (
    descobrir_classe_magia, eh_chefe_pvm, eh_companheiro, eh_invocacao,
    eh_monstro_comum, eh_monstro_ou_invocacao, normalizar_classe,
    obter_info_calabouco_chefe, times_padrao_pvm,
)
from services.telemetry import gerar_match_id

__all__ = [
    "PARSER_VERSION",
    "extrair_combates_do_log",
    "extrair_fichas_das_linhas",
]

PARSER_VERSION = "1.5"

_LEVEL_STATES_CATALOG_PATH = (
    Path(__file__).resolve().parent.parent / "config" / "level_states_catalog.json"
)
_ESTADOS_PILHA_IGNORADOS_PADRAO = {
    "assassino",
    "berserk",
    "veneno de arakne",
    "gangrena",
    "hemorragia",
    "hemofilia",
    "escaldado",
    "paradoxo",
    "armadura",
}

_FICHAS_IGNORADAS = {
    "modulox", "almaficha", "almach", "doze", "relíquia", "reliquia",
    "papai nowel", "nowel", "nataw",
    "guilda", "guildas", "guild", "guilds", "gremio", "gremios", "guilde", "guildes",
}
_TERMOS_FICHA_GUILD_EVENTO = {
    "guilda", "guildas", "guild", "guilds", "gremio", "gremios", "guilde", "guildes",
    "evento", "event", "evento sazonal", "almanax", "nataw", "nowel", "halouine",
}
_GATILHOS_FIM = (
    "o combate terminou", "fim do combate",
    "ganhou o combate", "perdeu o combate",
    "the fight is over", "end of fight",
    "won the fight", "lost the fight",
    "le combat est terminé", "fin du combat",
    "a gagné le combat", "a perdu le combat",
    "el combate ha terminado", "fin del combate",
    "ha ganado el combate", "ha perdido el combate",
)
_GATILHOS_VITORIA_LINHA = (
    "ganhou o combate", "won the fight", "a gagné le combat", "ha ganado el combate",
)
_GATILHOS_DERROTA_LINHA = (
    "perdeu o combate", "lost the fight", "a perdu le combat", "ha perdido el combate",
)
_GATILHOS_EXP = (
    "pontos de exp", "pontos de experiência",
    "experience points", "puntos de exp", "points d'exp",
)
_GATILHOS_TURNO = (
    "segundos adiados para o turno seguinte",
    "carried over to the next turn",
    "reportées au tour suivant",
    "aplazados para el siguiente turno",
    "guardados para el siguiente turno",
)
_GATILHOS_ENTRADA_COMBATE = (
    "entrou automaticamente em um combate",
    "automatically joined a fight",
    "a rejoint automatiquement un combat",
    "se ha unido automáticamente a un combate",
)
_RE_PREFIXO_BAU_GENERICO = re.compile(
    r"^(?:ba[úu]s?\s+d[eo]\s+calabou[cç]o|dungeon\s+chests?|cofres?\s+de(?:\s+la)?\s+mazmorra|coffres?\s+(?:de|du)\s+donjon)(?:\s*[:\-]\s*|\s*)?",
    re.IGNORECASE,
)
_RE_SUFIXO_BAU_EN = re.compile(r"\s+dungeon\s+chests?$", re.IGNORECASE)
_RE_NIVEL_TAG_TRAILING = re.compile(
    r"\s*\((?:n[ií]?v\.?|lv\.?|niv\.?)\s*\d{1,3}\)\s*$",
    re.IGNORECASE,
)
_RE_NIVEL_TAG_SUFIXO = re.compile(
    r"^\s*\(?(?:n[ií]?v\.?|lv\.?|niv\.?)\s*\d{1,3}\)?\s*$",
    re.IGNORECASE,
)
_RE_NIVEL_ESTADO_COMBATE = re.compile(
    r"^(.+?):\s+(.+?)\s*\((?:N[ií]v\.|Lv\.|Niv\.)\s*(\d{1,3})\)",
    re.IGNORECASE,
)
_TIMEOUT_INATIVIDADE_COMBATE_SEG = 600
_JANELA_RECOMPENSA_POS_FIM_SEG = 10
_JANELA_MAX_RECOMPENSA_POS_FIM_SEG = 60


def _normalizar_chave_estado(texto: object) -> str:
    bruto = str(texto or "").strip().casefold()
    if not bruto:
        return ""
    sem_acentos = "".join(
        ch for ch in unicodedata.normalize("NFD", bruto)
        if unicodedata.category(ch) != "Mn"
    )
    return " ".join(sem_acentos.split())


def _ficha_eh_ignorada(nome_ficha: str) -> bool:
    if not nome_ficha:
        return True
    for ig in _FICHAS_IGNORADAS | _TERMOS_FICHA_GUILD_EVENTO:
        norm_ig = _normalizar_chave_estado(ig)
        if norm_ig and re.search(rf"\b{re.escape(norm_ig)}\b", nome_ficha):
            return True
    return False


def _parse_int_qtd(valor_str: str) -> int:
    limpo = re.sub(r"[.,\s]", "", str(valor_str or "").strip())
    return int(limpo) if limpo else 0


def _extrair_qtd_v2(match: re.Match) -> Tuple[int, bool]:
    gd = match.groupdict()
    q_pre = gd.get("qty_pre")
    q_post = gd.get("qty_post") or gd.get("qty_post_paren")
    if q_pre and q_post:
        n_pre = _parse_int_qtd(q_pre)
        n_post = _parse_int_qtd(q_post)
        if n_pre == n_post or n_pre == 1:
            return max(0, n_post), False
        if n_post == 1:
            return max(0, n_pre), False
        return max(0, n_pre), True
    bruto = q_pre or q_post
    if bruto:
        return max(0, _parse_int_qtd(bruto)), False
    return 1, False


def _extrair_nome_item_v2(match: re.Match) -> str:
    gd = match.groupdict()
    return str(gd.get("item_bracket") or gd.get("item_plain") or "").strip()


def _extrair_sufixo_bau(item_bau: str) -> str:
    limpo = _RE_PREFIXO_BAU_GENERICO.sub("", item_bau).strip()
    limpo = _RE_SUFIXO_BAU_EN.sub("", limpo).strip()
    limpo = _RE_NIVEL_TAG_TRAILING.sub("", limpo).strip()
    limpo = limpo.strip(" :-().")
    if not limpo or _RE_NIVEL_TAG_SUFIXO.match(limpo):
        return ""
    return limpo


def _resolver_dica_por_fichas(
    fichas_coletadas: List[Tuple[str, int]],
) -> Tuple[Optional[str], Optional[int]]:
    """Consulta opcionalmente o catálogo de fichas sem risco de import circular."""
    if not fichas_coletadas:
        return None, None
    try:
        from services.stasis_detector import identificar_dg_por_ficha
    except Exception:
        return None, None
    for nome_ficha, _ in fichas_coletadas:
        res = identificar_dg_por_ficha(nome_ficha)
        if res.status == "matched":
            return res.dungeon_name, res.dungeon_level
    return None, None


def extrair_fichas_das_linhas(linhas_brutas: List[str]) -> List[Tuple[str, int]]:
    """Extrai (nome_completo_ficha, quantidade) de linhas brutas [Registro de Jogo] sem descartar identidade."""
    encontradas: List[Tuple[str, int]] = []
    for linha in linhas_brutas or []:
        m_jogo = RE_JOGO_BASE.match(str(linha).strip())
        if not m_jogo:
            continue
        m_ficha = RE_FICHA_CALABOUCO_V2.match(m_jogo.group(2))
        if not m_ficha:
            continue
        nome_item = _extrair_nome_item_v2(m_ficha)
        if _ficha_eh_ignorada(_normalizar_chave_estado(nome_item)):
            continue
        qtd, ambiguo = _extrair_qtd_v2(m_ficha)
        if not ambiguo and qtd > 0:
            encontradas.append((nome_item, qtd))
    return encontradas


@lru_cache(maxsize=8)
def _carregar_catalogo_estados_nivel_cached(
    caminho_str: str,
    mtime_ns: int,
) -> Tuple[FrozenSet[str], FrozenSet[str]]:
    confirmados: Set[str] = set()
    ignorados: Set[str] = set(_ESTADOS_PILHA_IGNORADOS_PADRAO)
    caminho = Path(caminho_str)
    if not caminho.is_file():
        return frozenset(confirmados), frozenset(ignorados)
    try:
        dados = json.loads(caminho.read_text(encoding="utf-8"))
        if isinstance(dados, dict):
            for item in (dados.get("confirmed_states") or []):
                if isinstance(item, str):
                    norm = _normalizar_chave_estado(item)
                    if norm:
                        confirmados.add(norm)
            for item in (dados.get("ignored_stack_states") or []):
                if isinstance(item, str):
                    norm = _normalizar_chave_estado(item)
                    if norm:
                        ignorados.add(norm)
    except Exception:
        pass
    return frozenset(confirmados), frozenset(ignorados)


def _carregar_catalogo_estados_nivel() -> Tuple[Set[str], Set[str]]:
    """
    Carrega opcionalmente config/level_states_catalog.json:
    {
        "confirmed_states": ["..."],
        "ignored_stack_states": ["..."]
    }
    Recarrega automaticamente quando o arquivo é modificado (mtime_ns).
    """
    try:
        mtime_ns = _LEVEL_STATES_CATALOG_PATH.stat().st_mtime_ns
    except OSError:
        return set(), set(_ESTADOS_PILHA_IGNORADOS_PADRAO)
    confirmados, ignorados = _carregar_catalogo_estados_nivel_cached(
        str(_LEVEL_STATES_CATALOG_PATH),
        mtime_ns,
    )
    return set(confirmados), set(ignorados)


_carregar_catalogo_estados_nivel.cache_clear = _carregar_catalogo_estados_nivel_cached.cache_clear


@dataclass
class _ContextoCalaboucoLuta:
    """Sinais transitórios da luta atual extraídos do chat de jogo e combate."""
    bau_calabouco: Optional[str] = None
    qtd_baus: int = 0
    bau_ambiguo: bool = False
    qtd_fichas: int = 0
    fichas_coletadas: List[Tuple[str, int]] = field(default_factory=list)
    vitoria_exp: bool = False
    derrota_explicitada: bool = False
    autor_acao_atual: Optional[str] = None
    niveis_estados_jogadores: Dict[str, Set[int]] = field(default_factory=dict)
    estados_proprios_niveis: Dict[str, Dict[str, Set[int]]] = field(default_factory=dict)
    estados_todos_niveis: Dict[str, Dict[str, Set[int]]] = field(default_factory=dict)

    def reset(self) -> None:
        self.bau_calabouco = None
        self.qtd_baus = 0
        self.bau_ambiguo = False
        self.qtd_fichas = 0
        self.fichas_coletadas.clear()
        self.vitoria_exp = False
        self.derrota_explicitada = False
        self.autor_acao_atual = None
        self.niveis_estados_jogadores.clear()
        self.estados_proprios_niveis.clear()
        self.estados_todos_niveis.clear()

    @property
    def tem_bau_calabouco(self) -> bool:
        return bool(self.bau_calabouco or self.qtd_baus > 0)

    @property
    def tem_bau_valido(self) -> bool:
        return self.qtd_baus > 0 and not self.bau_ambiguo

    @property
    def tem_recompensa_vitoria(self) -> bool:
        return self.tem_bau_valido

    @property
    def vitoria_confirmada(self) -> bool:
        # Drop válido de Baú do Calabouço ou Ficha de Calabouço confirma vitória.
        # Apenas o Baú promove a luta a PvM Ranked; Ficha serve como auditoria.
        if self.tem_bau_valido or self.qtd_fichas > 0:
            return True
        if self.derrota_explicitada:
            return False
        return self.vitoria_exp


def _parse_int_pt(valor_str: str) -> int:
    return int(str(valor_str).strip().replace(".", ""))


def _parse_hora_rapido(hora: str) -> datetime:
    """Converte 'HH:MM:SS' em datetime sem o custo de strptime por linha."""
    try:
        return datetime(1900, 1, 1, int(hora[0:2]), int(hora[3:5]), int(hora[6:8]))
    except (ValueError, IndexError):
        return datetime.strptime(hora, "%H:%M:%S")


def _delta_segundos_hora(anterior: datetime, atual: datetime) -> float:
    delta = (atual - anterior).total_seconds()
    if delta < -43200:  # Virada de meia-noite (ex.: 23:59 -> 00:01)
        delta += 86400
    return delta


def _resolver_dono(state: CombatParserState, entidade: str) -> str:
    return state.donos_invocacoes.get(entidade, entidade)


def _registrar_entidade_se_desconhecida(state: CombatParserState, entidade: str) -> None:
    if not eh_invocacao(entidade, state.donos_invocacoes) and entidade not in state.classes_detectadas:
        state.classes_detectadas[entidade] = "Desconhecida"


def _atribuir_fonte(
    state: CombatParserState,
    fonte: str,
    alvo: str,
    estado_chave: Optional[str] = None,
) -> str:
    if estado_chave and estado_chave in state.donos_estados:
        bruto = state.donos_estados[estado_chave]
    elif fonte in state.donos_invocacoes:
        bruto = state.donos_invocacoes[fonte]
    elif state.personagem_ativo != "Sistema":
        bruto = state.personagem_ativo
    else:
        bruto = alvo
    return _resolver_dono(state, bruto)


def _eh_linha_mudanca_estado_grupo(conteudo_jogo: str) -> bool:
    return bool(
        RE_NIVEL_AJUSTADO.match(conteudo_jogo)
        or RE_NIVEL_REAL.match(conteudo_jogo)
        or RE_SAIU_GRUPO.match(conteudo_jogo)
    )


def _eh_linha_recompensa_jogo(conteudo_jogo: str) -> bool:
    if RE_BAU_CALABOUCO_V2.match(conteudo_jogo):
        return True
    if (m_ficha := RE_FICHA_CALABOUCO_V2.match(conteudo_jogo)):
        nome_item = _extrair_nome_item_v2(m_ficha)
        return not _ficha_eh_ignorada(_normalizar_chave_estado(nome_item))
    return False


def _processar_linha_jogo(
    conteudo_jogo: str,
    estado_modulacao: Dict[str, dict],
    ctx_luta: _ContextoCalaboucoLuta,
    linha_bruta: Optional[str] = None,
    linhas_estado_ativo: Optional[Dict[str, str]] = None,
    capturar_recompensas: bool = True,
) -> None:
    if (m_adj := RE_NIVEL_AJUSTADO.match(conteudo_jogo)):
        chave = m_adj.group(1).strip().casefold()
        estado_modulacao[chave] = {
            "modulated": True,
            "level": int(m_adj.group(2)),
        }
        if linhas_estado_ativo is not None and linha_bruta:
            linhas_estado_ativo[chave] = linha_bruta
    elif (m_real := RE_NIVEL_REAL.match(conteudo_jogo)):
        chave = m_real.group(1).strip().casefold()
        raw_lvl = m_real.group(2)
        estado_modulacao[chave] = {
            "modulated": False,
            "level": int(raw_lvl) if raw_lvl is not None else None,
        }
        if linhas_estado_ativo is not None:
            linhas_estado_ativo.pop(chave, None)
    elif (m_bau := RE_BAU_CALABOUCO_V2.match(conteudo_jogo)):
        if capturar_recompensas:
            qtd_bau, ambiguo = _extrair_qtd_v2(m_bau)
            if ambiguo:
                ctx_luta.bau_ambiguo = True
            elif qtd_bau > 0:
                ctx_luta.qtd_baus += qtd_bau
            nome_bau = _extrair_sufixo_bau(_extrair_nome_item_v2(m_bau))
            if nome_bau:
                ctx_luta.bau_calabouco = nome_bau
    elif (m_ficha := RE_FICHA_CALABOUCO_V2.match(conteudo_jogo)):
        if capturar_recompensas:
            nome_item_ficha = _extrair_nome_item_v2(m_ficha)
            if not _ficha_eh_ignorada(_normalizar_chave_estado(nome_item_ficha)):
                qtd_ficha, ambiguo = _extrair_qtd_v2(m_ficha)
                if not ambiguo and qtd_ficha > 0:
                    ctx_luta.qtd_fichas += qtd_ficha
                    ctx_luta.fichas_coletadas.append((nome_item_ficha, qtd_ficha))
    elif (m_saiu := RE_SAIU_GRUPO.match(conteudo_jogo)):
        chave = m_saiu.group(1).strip().casefold()
        estado_modulacao.pop(chave, None)
        if linhas_estado_ativo is not None:
            linhas_estado_ativo.pop(chave, None)


def _formatar_nome_dungeon(bau_calabouco: Optional[str], fallback_dungeon: Optional[str]) -> Optional[str]:
    if bau_calabouco:
        limpo = bau_calabouco.strip()
        low = limpo.casefold()
        if low.startswith(("calabouço", "calabouco", "dungeon", "mazmorra", "donjon", "baú", "bau", "cofre", "coffre")):
            return limpo
        return f"Calabouço {limpo}"
    return fallback_dungeon


def _avaliar_estados_nivel_jogador(
    chave_jogador: str,
    expected_level: Optional[int],
    ctx_luta: _ContextoCalaboucoLuta,
) -> Optional[Tuple[str, int, bool]]:
    """
    Infere nível efetivo de forma agnóstica de classe:
    1) Prioriza estados confirmados em config/level_states_catalog.json (se presente).
    2) Como fallback sem catálogo, usa apenas estados aplicados pelo próprio jogador em si
       que mantiveram exatamente 1 único valor na luta inteira (descartando pilhas) e
       coincidem com expected_level, sem nenhum estado próprio acima de expected_level.

    Retorna (status, nivel, veio_do_catalogo) onde status in {"modulated", "unmodulated"}.
    """
    confirmados, ignorados = _carregar_catalogo_estados_nivel()
    proprios = ctx_luta.estados_proprios_niveis.get(chave_jogador) or {}
    todos_jogador = ctx_luta.estados_todos_niveis.get(chave_jogador) or {}

    if not proprios:
        return None

    # 1) Catálogo multi-classe explícito (alta confiança)
    if confirmados:
        niveis_cat: Set[int] = set()
        for est_norm, niveis_prop in proprios.items():
            if est_norm not in confirmados or est_norm in ignorados:
                continue
            hist_completo = todos_jogador.get(est_norm) or niveis_prop
            if len(hist_completo) == 1:
                niveis_cat.update(niveis_prop)
        niveis_cat_validos = {n for n in niveis_cat if n >= 20}
        if niveis_cat_validos:
            if expected_level is not None:
                if expected_level in niveis_cat_validos and not any(n > expected_level for n in niveis_cat_validos):
                    return "modulated", expected_level, True
                maiores = [n for n in niveis_cat_validos if n > expected_level]
                if maiores:
                    return "unmodulated", max(maiores), True
            elif len(niveis_cat_validos) == 1:
                return "modulated", next(iter(niveis_cat_validos)), True

    # 2) Fallback genérico (sem fixar magia de uma única classe)
    if expected_level is None:
        return None

    niveis_unicos_proprios: Set[int] = set()
    for est_norm, niveis_prop in proprios.items():
        if est_norm in ignorados:
            continue
        hist_completo = todos_jogador.get(est_norm) or niveis_prop
        if len(hist_completo) == 1:
            niveis_unicos_proprios.update(n for n in niveis_prop if n >= 20)

    if (
        expected_level in niveis_unicos_proprios
        and not any(n > expected_level for n in niveis_unicos_proprios)
    ):
        return "modulated", expected_level, False

    return None


def _consenso_nivel(valores: List[int]) -> Optional[int]:
    if not valores:
        return None
    contagem = Counter(valores)
    max_freq = max(contagem.values())
    return min(lvl for lvl, freq in contagem.items() if freq == max_freq)


def _resolver_nivel_consenso_luta(
    jogadores: List[str],
    expected_level: Optional[int],
    niveis_mod_confirmados: List[int],
    ctx_luta: _ContextoCalaboucoLuta,
    token_level_hint: Optional[int] = None,
) -> Optional[int]:
    confirmados, ignorados = _carregar_catalogo_estados_nivel()
    niveis_cat_jogadores: List[int] = []
    niveis_estados_estaveis: List[int] = []
    for j in jogadores:
        chave_j = j.strip().casefold()
        proprios_j = ctx_luta.estados_proprios_niveis.get(chave_j) or {}
        todos_j = ctx_luta.estados_todos_niveis.get(chave_j) or {}

        if confirmados:
            cat_prop = [
                next(iter(nvs_p))
                for est_n, nvs_p in proprios_j.items()
                if est_n in confirmados
                and est_n not in ignorados
                and len(todos_j.get(est_n) or nvs_p) == 1
                and next(iter(nvs_p)) >= 20
            ]
            cat_todos = [
                next(iter(nvs))
                for est_n, nvs in todos_j.items()
                if est_n in confirmados
                and est_n not in ignorados
                and len(nvs) == 1
                and next(iter(nvs)) >= 20
            ]
            escolhidos_cat = cat_prop or cat_todos
            if escolhidos_cat:
                nivel_cat_j = _consenso_nivel(escolhidos_cat)
                if nivel_cat_j is not None:
                    niveis_cat_jogadores.append(nivel_cat_j)

        candidatos_j = [
            next(iter(nvs))
            for est_n, nvs in todos_j.items()
            if est_n not in ignorados and len(nvs) == 1 and next(iter(nvs)) >= 20
        ]
        if candidatos_j:
            nivel_est_j = _consenso_nivel(candidatos_j)
            if nivel_est_j is not None:
                niveis_estados_estaveis.append(nivel_est_j)

    return (
        expected_level
        or _consenso_nivel(niveis_mod_confirmados)
        or _consenso_nivel(niveis_cat_jogadores)
        or token_level_hint
        or _consenso_nivel(niveis_estados_estaveis)
    )


def _avaliar_ranked_pvm(
    participantes: List[str],
    estado_modulacao: Dict[str, dict],
    donos_invocacoes: Dict[str, str],
    ctx_luta: _ContextoCalaboucoLuta,
    vitoria_confirmada: Optional[bool] = None,
    nocautes: Optional[Set[str]] = None,
    inimigos_derrotados: Optional[bool] = None,
    audit_flags: Optional[List[str]] = None,
) -> Tuple[bool, Optional[int], Optional[str]]:
    def _marcar(flag: str) -> None:
        if audit_flags is not None and flag not in audit_flags:
            audit_flags.append(flag)

    chefes = [p for p in participantes if eh_chefe_pvm(p)]
    if not chefes and not ctx_luta.tem_bau_calabouco:
        return False, None, None

    info_dg = next(
        (info for c in chefes if (info := obter_info_calabouco_chefe(c)) and info.get("expected_modulated_level")),
        None,
    )
    expected_level: Optional[int] = info_dg.get("expected_modulated_level") if info_dg else None
    dungeon_fallback = info_dg.get("dungeon_name") if info_dg else None
    token_level_hint: Optional[int] = None
    if not chefes and ctx_luta.fichas_coletadas:
        dg_ficha, token_level_hint = _resolver_dica_por_fichas(ctx_luta.fichas_coletadas)
        if not dungeon_fallback and dg_ficha:
            dungeon_fallback = dg_ficha

    dungeon_name: Optional[str] = _formatar_nome_dungeon(
        ctx_luta.bau_calabouco,
        dungeon_fallback,
    )

    jogadores = [
        p for p in participantes
        if not eh_chefe_pvm(p)
        and not eh_monstro_comum(p)
        and not eh_monstro_ou_invocacao(p, donos_invocacoes)
        and not eh_companheiro(p)
    ]
    if not jogadores:
        return False, expected_level, dungeon_name

    niveis_mod_confirmados: List[int] = []
    divergencia_modulacao = False

    for jogador in jogadores:
        chave_j = jogador.strip().casefold()
        st = estado_modulacao.get(chave_j)
        st_efetivo = st

        sinal_estado = _avaliar_estados_nivel_jogador(
            chave_jogador=chave_j,
            expected_level=expected_level,
            ctx_luta=ctx_luta,
        )
        if sinal_estado is not None:
            status_est, nivel_est, eh_catalogo = sinal_estado
            if status_est == "modulated":
                if st is None or not st.get("modulated") or st.get("level") != nivel_est:
                    st_efetivo = {"modulated": True, "level": nivel_est}
            elif status_est == "unmodulated" and eh_catalogo:
                st_efetivo = {"modulated": False, "level": nivel_est}

        if st is not None and not st.get("modulated"):
            st_efetivo = st

        if st_efetivo is not None:
            if not st_efetivo.get("modulated"):
                divergencia_modulacao = True
                continue
            lvl = st_efetivo.get("level")
            if expected_level is not None and lvl != expected_level:
                divergencia_modulacao = True
                continue
            if isinstance(lvl, int):
                niveis_mod_confirmados.append(lvl)

    vitoria_eff = ctx_luta.vitoria_confirmada if vitoria_confirmada is None else bool(vitoria_confirmada)
    if ctx_luta.bau_ambiguo:
        _marcar("ambiguous_chest_qty")

    nivel_confirmado = _resolver_nivel_consenso_luta(
        jogadores=jogadores,
        expected_level=expected_level,
        niveis_mod_confirmados=niveis_mod_confirmados,
        ctx_luta=ctx_luta,
        token_level_hint=token_level_hint,
    )

    # Regra provisória: qualquer derrota contra chefe catalogado entra como PvM Ranked
    # (sem contabilizar baú/Estase) até haver mais dados de estados/magias.
    if not vitoria_eff:
        if chefes:
            _marcar("provisional_boss_defeat_ranked")
            return True, nivel_confirmado, dungeon_name
        return False, nivel_confirmado, dungeon_name

    # Em vitória, somente drop válido de Baú do Calabouço promove a luta para PvM Ranked.
    # Estado antigo de modulação não bloqueia drop válido de baú (registra em auditoria).
    if not ctx_luta.tem_bau_valido:
        return False, nivel_confirmado, dungeon_name

    if ctx_luta.qtd_fichas == 0:
        _marcar("chest_without_tokens")
    if divergencia_modulacao:
        _marcar("stale_modulation_overridden_by_chest")

    if chefes:
        chefe_derrotado = True if nocautes is None else any(c in nocautes for c in chefes)
        if not chefe_derrotado:
            return False, nivel_confirmado, dungeon_name
        return True, nivel_confirmado, dungeon_name

    # Chefe ausente em eh_chefe_pvm, mas houve vitória com Baú do Calabouço válido:
    # aceita se houve derrota de inimigo (ou se chamador não passou nocautes/inimigos_derrotados).
    if inimigos_derrotados is not None:
        teve_inimigo_derrotado = bool(inimigos_derrotados)
    elif nocautes is not None:
        teve_inimigo_derrotado = bool(nocautes)
    else:
        teve_inimigo_derrotado = True

    if not teve_inimigo_derrotado:
        return False, nivel_confirmado, dungeon_name

    _marcar("unmapped_boss_with_chest")
    return True, nivel_confirmado, dungeon_name


def _registrar_nivel_estado_combate(
    conteudo: str,
    state: CombatParserState,
    ctx_luta: Optional[_ContextoCalaboucoLuta],
) -> None:
    if ctx_luta is None:
        return
    m = _RE_NIVEL_ESTADO_COMBATE.match(conteudo)
    if not m:
        return
    estado_bruto = m.group(2).strip()
    if not estado_bruto or ":" in estado_bruto or len(estado_bruto) > 45:
        return
    nivel = int(m.group(3))
    if nivel <= 0:
        return
    alvo = _resolver_dono(state, m.group(1).strip())
    if (
        not alvo
        or alvo == "Sistema"
        or eh_chefe_pvm(alvo)
        or eh_monstro_comum(alvo)
        or eh_companheiro(alvo)
    ):
        return

    chave_alvo = alvo.strip().casefold()
    chave_estado = _normalizar_chave_estado(estado_bruto)
    if not chave_estado:
        return

    # Registra todos os níveis (inclusive < 20) para identificar estados de pilha que variam.
    ctx_luta.estados_todos_niveis.setdefault(chave_alvo, {}).setdefault(chave_estado, set()).add(nivel)

    if nivel >= 20:
        ctx_luta.niveis_estados_jogadores.setdefault(chave_alvo, set()).add(nivel)

    if ctx_luta.autor_acao_atual and ctx_luta.autor_acao_atual == chave_alvo:
        ctx_luta.estados_proprios_niveis.setdefault(chave_alvo, {}).setdefault(chave_estado, set()).add(nivel)


def _processar_evento_combate(
    conteudo: str,
    state: CombatParserState,
    ctx_luta: Optional[_ContextoCalaboucoLuta] = None,
) -> None:
    if (m_inv := RE_INVOCA.match(conteudo)):
        invocador = _resolver_dono(state, m_inv.group(1).strip())
        invocacao = m_inv.group(2).strip()
        state.donos_invocacoes[invocacao] = invocador
        state.classes_detectadas.pop(invocacao, None)
        return

    if (m_ko := RE_KO.match(conteudo)):
        vitima = m_ko.group(1).strip()
        if vitima and vitima != "Sistema" and not eh_invocacao(vitima, state.donos_invocacoes):
            state.classes_detectadas.setdefault(vitima, "Desconhecida")
            state.nocautes_turnos.setdefault(vitima, state.turno_atual)
        return

    if any(g in conteudo.lower() for g in _GATILHOS_TURNO):
        state.turno_atual += 1
        state.magia_ativa = "Fim de Turno / Estado"
        if ctx_luta is not None:
            ctx_luta.autor_acao_atual = None
        return

    if (m_est := RE_APLICA_ESTADO.match(conteudo)) and state.personagem_ativo != "Sistema":
        state.donos_estados[m_est.group(2)] = _resolver_dono(state, state.personagem_ativo)

    if (m_lanca := RE_LANCA.match(conteudo)):
        quem = m_lanca.group(1).strip()
        state.magia_ativa = m_lanca.group(2).strip()
        if eh_invocacao(quem, state.donos_invocacoes):
            if quem not in state.donos_invocacoes and state.ultimo_jogador_real != "Sistema":
                state.donos_invocacoes[quem] = state.ultimo_jogador_real
            state.classes_detectadas.pop(quem, None)
            state.personagem_ativo = quem
        else:
            state.personagem_ativo = quem
            state.ultimo_jogador_real = quem
            classe = descobrir_classe_magia(state.magia_ativa)
            if classe:
                state.classes_detectadas[quem] = normalizar_classe(classe)
            else:
                state.classes_detectadas.setdefault(quem, "Desconhecida")
        if ctx_luta is not None:
            ctx_luta.autor_acao_atual = _resolver_dono(state, state.personagem_ativo).strip().casefold()
        return

    if (m_dano := RE_DANO.match(conteudo)):
        alvo = m_dano.group(1).strip()
        valor = _parse_int_pt(m_dano.group(2))
        tags = [t for t in (m_dano.group(3), m_dano.group(4), m_dano.group(5)) if t]
        elemento = tags[0] if tags else "Neutro"
        origem = tags[-1] if len(tags) > 1 else state.magia_ativa
        _registrar_entidade_se_desconhecida(state, alvo)
        atacante = _atribuir_fonte(state, origem, alvo, estado_chave=origem)
        if alvo != atacante and _resolver_dono(state, alvo) != atacante:
            state.eventos_atuais.append(CombatEvent(
                turno=state.turno_atual, atacante=atacante, alvo=alvo,
                magia=origem, tipo="Dano", valor=valor, detalhe=elemento,
            ))
        return

    if (m_cura := RE_CURA.match(conteudo)):
        alvo = m_cura.group(1).strip()
        valor = _parse_int_pt(m_cura.group(2))
        if valor <= 0:
            return
        tags = [t for t in (m_cura.group(3), m_cura.group(4), m_cura.group(5)) if t]
        fonte = tags[-1] if len(tags) > 1 else state.magia_ativa
        _registrar_entidade_se_desconhecida(state, alvo)
        if "Gangrena" in fonte:
            curandeiro = _resolver_dono(state, state.donos_estados.get("Gangrena", alvo))
        elif "Marca Eting" in fonte:
            curandeiro = _resolver_dono(state, alvo)
        else:
            curandeiro = _atribuir_fonte(state, fonte, alvo)
        state.eventos_atuais.append(CombatEvent(
            turno=state.turno_atual, atacante=curandeiro, alvo=alvo,
            magia=fonte, tipo="Cura", valor=valor, detalhe="PV",
        ))
        return

    if (m_arm_g := RE_ARMADURA_GANHO.match(conteudo)):
        alvo = m_arm_g.group(1).strip()
        valor = _parse_int_pt(m_arm_g.group(2))
        if valor <= 0:
            return
        tags = [t for t in (m_arm_g.group(3), m_arm_g.group(4)) if t]
        fonte = tags[-1] if tags else state.magia_ativa
        _registrar_entidade_se_desconhecida(state, alvo)
        protetor = _atribuir_fonte(state, fonte, alvo)
        state.eventos_atuais.append(CombatEvent(
            turno=state.turno_atual, atacante=protetor, alvo=alvo,
            magia=fonte, tipo="Armadura", valor=valor, detalhe="Escudo",
        ))
        return

    if (m_arm_d := RE_ARMADURA_DANO.match(conteudo)):
        alvo = m_arm_d.group(1).strip()
        valor = _parse_int_pt(m_arm_d.group(2))
        if valor > 0:
            tags = [t for t in (m_arm_d.group(3), m_arm_d.group(4)) if t]
            origem = tags[-1] if tags else state.magia_ativa
            atacante = _atribuir_fonte(state, origem, alvo, estado_chave=origem)
            if alvo != atacante and _resolver_dono(state, alvo) != atacante:
                state.eventos_atuais.append(CombatEvent(
                    turno=state.turno_atual, atacante=atacante, alvo=alvo,
                    magia=origem, tipo="Armadura_Quebrada", valor=valor, detalhe="Escudo Absorvido",
                ))
        return

    if (m_rec := RE_RECURSO.match(conteudo)):
        alvo = m_rec.group(1).strip()
        valor = int(m_rec.group(2))
        recurso = m_rec.group(3)
        fonte = m_rec.group(4) or state.magia_ativa
        if recurso in ("PA", "PM") and valor != 0:
            if valor < 0:
                atacante_rec = _resolver_dono(state, state.personagem_ativo)
                if (
                    alvo != atacante_rec
                    and _resolver_dono(state, alvo) != atacante_rec
                    and not eh_invocacao(alvo, state.donos_invocacoes)
                ):
                    state.eventos_atuais.append(CombatEvent(
                        turno=state.turno_atual, atacante=atacante_rec,
                        alvo=alvo, magia=fonte, tipo="PA_PM_Perdido", valor=abs(valor), detalhe=recurso,
                    ))
            elif not eh_invocacao(alvo, state.donos_invocacoes):
                gerador = _atribuir_fonte(state, fonte, alvo)
                tipo_ev = "PA_PM_Gerado" if gerador == alvo else "PA_PM_Concedido"
                state.eventos_atuais.append(CombatEvent(
                    turno=state.turno_atual, atacante=gerador, alvo=alvo,
                    magia=fonte, tipo=tipo_ev, valor=valor, detalhe=recurso,
                ))
        return

    if (m_res := RE_RESIST.match(conteudo)):
        alvo = m_res.group(1).strip()
        valor = int(m_res.group(2))
        if valor < 0:
            atacante_res = _resolver_dono(state, state.personagem_ativo)
            if (
                alvo != atacante_res
                and _resolver_dono(state, alvo) != atacante_res
                and not eh_invocacao(alvo, state.donos_invocacoes)
            ):
                state.eventos_atuais.append(CombatEvent(
                    turno=state.turno_atual, atacante=atacante_res,
                    alvo=alvo, magia=state.magia_ativa, tipo="RES_Removida", valor=abs(valor), detalhe="Resistência",
                ))


def _construir_combate(
    indice: int,
    hora_fim: str,
    state: CombatParserState,
    estado_modulacao: Dict[str, dict],
    ctx_luta: _ContextoCalaboucoLuta,
    somente_ranked_pvm: bool,
    linhas_brutas_luta: Optional[List[str]] = None,
) -> Optional[Combat]:
    if not state.eventos_atuais:
        return None

    eventos_dicts = [e.to_dict() for e in state.eventos_atuais]
    df_c = pd.DataFrame(eventos_dicts)
    participantes = [
        p for p in state.classes_detectadas
        if p != "Sistema" and not eh_invocacao(p, state.donos_invocacoes)
    ]
    classes_participantes = {p: state.classes_detectadas[p] for p in participantes}
    nocautes_filtrados = {
        p: t for p, t in state.nocautes_turnos.items() if p in participantes
    }
    tem_entidade_pvm = any(
        eh_chefe_pvm(p) or eh_monstro_comum(p) or eh_companheiro(p)
        for p in participantes
    )
    modo_final = "pvm" if (ctx_luta.tem_bau_calabouco or tem_entidade_pvm) else state.mode

    audit_flags: List[str] = []
    vitoria_final = ctx_luta.vitoria_confirmada
    inimigos_derrotados: Optional[bool] = None

    if modo_final == "pvm":
        times_pvm = times_padrao_pvm(participantes, classes_participantes, eventos_dicts)
        azuis = [p for p in participantes if times_pvm.get(p) == "Azul"]
        vermelhos = [p for p in participantes if times_pvm.get(p) == "Vermelho"]
        azuis_todos_ko = bool(azuis) and all(p in nocautes_filtrados for p in azuis)
        vermelhos_todos_ko = bool(vermelhos) and all(p in nocautes_filtrados for p in vermelhos)
        sinal_derrota_luta = bool(
            ctx_luta.derrota_explicitada or (azuis_todos_ko and not vermelhos_todos_ko)
        )

        # No Wakfu não existe empate: o golpe fatal não gera "foi nocauteado!" e EXP pode cair em derrota.
        # Baú válido prevalece como vitória rankeada; Ficha válida confirma vitória apenas para auditoria
        # (evitando falsa derrota contra Boss), sem substituir o Baú.
        if ctx_luta.tem_bau_valido:
            vitoria_final = True
            if sinal_derrota_luta:
                audit_flags.append("chest_with_defeat_signal")
        elif ctx_luta.qtd_fichas > 0:
            vitoria_final = True
            audit_flags.append("tokens_without_chest")
            if sinal_derrota_luta:
                audit_flags.append("tokens_with_defeat_signal")
        elif ctx_luta.derrota_explicitada:
            vitoria_final = False
        elif azuis_todos_ko and not vermelhos_todos_ko:
            vitoria_final = False
        elif vermelhos_todos_ko and not azuis_todos_ko:
            vitoria_final = True

        lado_derrotado = "Vermelho" if vitoria_final else "Azul"
        for p in participantes:
            if times_pvm.get(p) == lado_derrotado and p not in nocautes_filtrados:
                nocautes_filtrados[p] = state.turno_atual

        inimigos_derrotados = (
            any(p in nocautes_filtrados for p in vermelhos)
            if vermelhos
            else bool(nocautes_filtrados)
        )

    is_ranked_pvm, adjusted_level, dungeon_name = _avaliar_ranked_pvm(
        participantes,
        estado_modulacao,
        state.donos_invocacoes,
        ctx_luta,
        vitoria_confirmada=vitoria_final,
        nocautes=set(nocautes_filtrados.keys()),
        inimigos_derrotados=inimigos_derrotados,
        audit_flags=audit_flags,
    )
    if somente_ranked_pvm and not is_ranked_pvm:
        return None

    combate = Combat(
        titulo=f"Combate #{indice} ({state.hora_inicio}) — {' vs '.join(participantes[:4])}",
        df=df_c,
        classes=classes_participantes,
        nocauteados=set(nocautes_filtrados.keys()),
        nocautes_turnos=nocautes_filtrados,
        started_at=state.hora_inicio,
        ended_at=hora_fim,
        parser_version=PARSER_VERSION,
        mode=modo_final,
        is_ranked_pvm=is_ranked_pvm,
        adjusted_level=adjusted_level,
        dungeon_name=dungeon_name,
        chest_count=ctx_luta.qtd_baus,
        dungeon_token_count=ctx_luta.qtd_fichas,
        vitoria_confirmada=vitoria_final,
        linhas_brutas=list(linhas_brutas_luta) if linhas_brutas_luta is not None else [],
    )
    # Metadados de auditoria aplicados via setattr para não acoplar ao __init__ de Combat.
    setattr(combate, "fichas_coletadas", list(ctx_luta.fichas_coletadas))
    setattr(combate, "audit_flags", list(audit_flags))
    combate.match_id = gerar_match_id(df_c, participantes)
    return combate


def extrair_combates_do_log(
    linhas: List[str],
    somente_ranked_pvm: bool = False,
) -> List[Combat]:
    combates: List[Combat] = []
    state = CombatParserState()
    estado_modulacao: Dict[str, dict] = {}
    linhas_estado_ativo: Dict[str, str] = {}
    mudancas_estado_pendentes: List[Tuple[str, str]] = []
    ctx_luta = _ContextoCalaboucoLuta()
    linhas_bloco_atual: List[str] = []
    ultima_hora_lida = "00:00:00"
    hora_fim_pendente: Optional[str] = None

    def encerrar_bloco(hora_fim: str) -> None:
        nonlocal hora_fim_pendente
        if state.eventos_atuais:
            cabecalho_estado = list(linhas_estado_ativo.values())
            cabecalho_set = set(cabecalho_estado)
            bloco_isolado = cabecalho_estado + [
                l for l in linhas_bloco_atual if l not in cabecalho_set
            ]
            combate = _construir_combate(
                len(combates) + 1,
                hora_fim,
                state,
                estado_modulacao,
                ctx_luta,
                somente_ranked_pvm,
                linhas_brutas_luta=bloco_isolado,
            )
            if combate is not None:
                combates.append(combate)
        state.reset()
        linhas_bloco_atual.clear()
        hora_fim_pendente = None
        ctx_luta.reset()
        if mudancas_estado_pendentes:
            pendentes = list(mudancas_estado_pendentes)
            mudancas_estado_pendentes.clear()
            for cj_pend, lb_pend in pendentes:
                _processar_linha_jogo(
                    cj_pend,
                    estado_modulacao,
                    ctx_luta,
                    linha_bruta=lb_pend,
                    linhas_estado_ativo=linhas_estado_ativo,
                    capturar_recompensas=False,
                )

    for linha in linhas:
        linha_limpa = linha.strip()
        if not linha_limpa:
            continue

        if (m_jogo := RE_JOGO_BASE.match(linha_limpa)):
            hora_jogo, conteudo_jogo = m_jogo.group(1), m_jogo.group(2)
            ts_jogo = _parse_hora_rapido(hora_jogo)

            # Fecha luta abandonada antes de aplicar mudanças de grupo/modulação de outra sessão
            if state.ultimo_timestamp and _delta_segundos_hora(state.ultimo_timestamp, ts_jogo) > _TIMEOUT_INATIVIDADE_COMBATE_SEG:
                encerrar_bloco(hora_fim_pendente or ultima_hora_lida)

            # Após o fim do combate, retém trocas de nível/grupo até o fim da janela de drop
            # e as aplica somente após encerrar a luta atual.
            if hora_fim_pendente is not None:
                delta_pos_fim = _delta_segundos_hora(_parse_hora_rapido(hora_fim_pendente), ts_jogo)
                if delta_pos_fim > _JANELA_MAX_RECOMPENSA_POS_FIM_SEG:
                    encerrar_bloco(hora_fim_pendente)
                elif (
                    not _eh_linha_recompensa_jogo(conteudo_jogo)
                    and not _eh_linha_mudanca_estado_grupo(conteudo_jogo)
                    and delta_pos_fim > _JANELA_RECOMPENSA_POS_FIM_SEG
                ):
                    encerrar_bloco(hora_fim_pendente)
                elif _eh_linha_mudanca_estado_grupo(conteudo_jogo):
                    mudancas_estado_pendentes.append((conteudo_jogo, linha_limpa))
                    continue

            capturar_recompensas = bool(
                state.hora_inicio is not None
                or state.eventos_atuais
                or hora_fim_pendente is not None
            )
            _processar_linha_jogo(
                conteudo_jogo,
                estado_modulacao,
                ctx_luta,
                linha_bruta=linha_limpa,
                linhas_estado_ativo=linhas_estado_ativo,
                capturar_recompensas=capturar_recompensas,
            )
            if capturar_recompensas:
                linhas_bloco_atual.append(linha_limpa)
            continue

        m_base = RE_BASE.match(linha_limpa)
        if not m_base:
            continue

        hora, conteudo = m_base.groups()
        hora_anterior = ultima_hora_lida
        ultima_hora_lida = hora
        ts_atual = _parse_hora_rapido(hora)
        conteudo_lower = conteudo.lower()

        eh_fim = any(g in conteudo_lower for g in _GATILHOS_FIM)
        eh_exp = any(g in conteudo_lower for g in _GATILHOS_EXP)

        # Nova ação de combate após gatilho de encerramento fecha a luta anterior
        if hora_fim_pendente is not None and not eh_fim and not eh_exp:
            encerrar_bloco(hora_fim_pendente)

        if state.ultimo_timestamp and _delta_segundos_hora(state.ultimo_timestamp, ts_atual) > _TIMEOUT_INATIVIDADE_COMBATE_SEG:
            encerrar_bloco(hora_fim_pendente or hora_anterior)

        state.ultimo_timestamp = ts_atual
        if state.hora_inicio is None:
            state.hora_inicio = hora

        linhas_bloco_atual.append(linha_limpa)

        if any(g in conteudo_lower for g in _GATILHOS_ENTRADA_COMBATE):
            state.mode = "pvm"
        if any(g in conteudo_lower for g in _GATILHOS_VITORIA_LINHA):
            ctx_luta.vitoria_exp = True
        if any(g in conteudo_lower for g in _GATILHOS_DERROTA_LINHA):
            ctx_luta.derrota_explicitada = True
        if eh_exp:
            ctx_luta.vitoria_exp = True

        if eh_fim:
            hora_fim_pendente = hora
            continue

        _registrar_nivel_estado_combate(conteudo, state, ctx_luta)
        _processar_evento_combate(conteudo, state, ctx_luta)

    if state.eventos_atuais:
        encerrar_bloco(hora_fim_pendente or ultima_hora_lida)

    return combates
