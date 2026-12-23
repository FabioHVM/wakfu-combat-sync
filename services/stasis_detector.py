# [ARQUIVO ESPELHADO AUTOMATICAMENTE DE wakfu_report — NÃO EDITE AQUI]
# Altere o arquivo original em wakfu_report e execute: python sync_core.py

import calendar
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from functools import lru_cache
import json
import math
import os
from pathlib import Path
import re
from typing import Any, Dict, Iterable, List, Optional, Set, Tuple
import unicodedata
from zoneinfo import ZoneInfo

try:
    from config.constants import STASIS_CATALOG_JSON_PATH
    CATALOG_PATH = Path(STASIS_CATALOG_JSON_PATH)
except Exception:
    CATALOG_PATH = Path(__file__).resolve().parent.parent / "config" / "dungeon_stasis_catalog.json"

_CAMINHO_CATALOGO_PADRAO = CATALOG_PATH
_CAMINHO_CATALOGO_FICHAS_PADRAO = (
    Path(__file__).resolve().parent.parent / "config" / "dungeon_tokens_catalog.json"
)
try:
    _TZ_BRASILIA: Any = ZoneInfo("America/Sao_Paulo")
except Exception:
    # Fallback seguro para Windows/PyInstaller sem pacote tzdata (Brasil sem horário de verão desde 2019).
    _TZ_BRASILIA = timezone(timedelta(hours=-3), name="America/Sao_Paulo")

_RESET_HORA_BRASILIA = 20
_TERMOS_FICHA_IGNORADA = (
    "guilda", "guildas", "guild", "guilds", "gremio", "gremios", "guilde", "guildes",
    "evento", "event", "almanax", "almaficha", "almach", "modulox", "doze",
    "reliquia", "papai nowel", "nowel", "nataw", "halouine",
)
_RE_NIVEL_TEXTO_FICHA = re.compile(r"\((?:n[ií]?v\.?|lv\.?|niv\.?)\s*(\d{1,3})\)", re.IGNORECASE)
_RE_INT_EXATO = re.compile(r"^-?\d+$")

_MULTIPLICADORES_ESTASE: Dict[int, float] = {
    1: 1.00,
    2: 1.35,
    3: 1.85,
    4: 2.50,
    5: 3.40,
    6: 4.50,
    7: 5.90,
    8: 7.70,
    9: 10.00,
    10: 13.00,
}
_MULTIPLICADORES_ESTASE_POR_TIPO: Dict[str, Dict[int, float]] = {
    "2_room": {2: 1.0, 3: 1.6, 4: 2.4, 5: 3.2, 6: 4.0, 7: 4.8, 8: 5.6, 9: 6.4, 10: 7.2},
    "3_player": {2: 1.0, 3: 1.6, 4: 2.4, 5: 3.2, 6: 4.0, 7: 4.8, 8: 5.6, 9: 6.4, 10: 7.2},
    "ultimate_boss": {2: 1.0, 3: 1.6, 4: 2.4, 5: 3.2, 6: 4.0, 7: 4.8, 8: 5.6, 9: 6.4, 10: 7.2},
    "3_room": {2: 1.0, 3: 1.4, 4: 2.1, 5: 2.8, 6: 3.5, 7: 4.2, 8: 4.9, 9: 5.6, 10: 6.3},
    "4_room": {2: 1.0, 3: 1.4, 4: 2.1, 5: 2.8, 6: 3.5, 7: 4.2, 8: 4.9, 9: 5.6, 10: 6.3},
}

_MAX_STASIS_BAUS = 10
_LIMITE_PV_NOX_3_JOGADORES = 20_000_000

_TOLERANCIA_BASE_PISO = 0.90
_TOLERANCIA_BASE_TETO = 1.12
_FATOR_PISO_INFERENCIA = 0.93
_FATOR_TETO_INFERENCIA = 1.07


@dataclass(frozen=True)
class ResultadoEstase:
    accepted: bool
    stasis_level: Optional[int]
    detection_source: str
    content_type: Optional[str]
    boss_name: Optional[str]
    dungeon_name: Optional[str]
    modulated_level: Optional[int]
    boss_max_hp: Optional[int]
    reason: str


@dataclass(frozen=True)
class CicloMensalBaus:
    cycle_id: str
    start_at: datetime
    end_at: datetime


@dataclass(frozen=True)
class ResultadoFichaDG:
    status: str
    token_name: Optional[str]
    dungeon_id: Optional[str]
    dungeon_name: Optional[str]
    dungeon_level: Optional[int]
    level_source: Optional[str]
    reason: str


def _converter_para_datetime_aware(valor: Any) -> datetime:
    if isinstance(valor, datetime):
        dt = valor
    elif isinstance(valor, str) and valor.strip():
        bruto = valor.strip()
        if bruto.endswith("Z"):
            bruto = bruto[:-1] + "+00:00"
        dt = datetime.fromisoformat(bruto)
    else:
        raise ValueError("Timestamp da RUN ausente ou inválido.")
    if dt.tzinfo is None or dt.utcoffset() is None:
        raise ValueError("Timestamp da RUN deve incluir fuso horário explícito (ex.: UTC ou -03:00).")
    return dt


def _ler_int_seguro(valor: Any, default: int = 0) -> Tuple[int, bool]:
    if valor is None:
        return default, True
    if isinstance(valor, bool):
        return default, False
    if isinstance(valor, int):
        return valor, True
    if isinstance(valor, float):
        if math.isfinite(valor) and valor.is_integer():
            return int(valor), True
        return default, False
    texto = str(valor).strip()
    if not texto:
        return default, True
    if _RE_INT_EXATO.match(texto):
        return int(texto), True
    return default, False


def _mes_anterior(ano: int, mes: int) -> Tuple[int, int]:
    return (ano - 1, 12) if mes == 1 else (ano, mes - 1)


def _mes_seguinte(ano: int, mes: int) -> Tuple[int, int]:
    return (ano + 1, 1) if mes == 12 else (ano, mes + 1)


def obter_ciclo_mensal_baus(run_timestamp: Any) -> CicloMensalBaus:
    """
    Retorna o ciclo mensal [start_at, end_at) em America/Sao_Paulo.
    Reset fixo às 20:00:00 do último dia de cada mês (28/29/30/31 + virada de ano).
    """
    dt_sp = _converter_para_datetime_aware(run_timestamp).astimezone(_TZ_BRASILIA)
    ultimo_dia = calendar.monthrange(dt_sp.year, dt_sp.month)[1]
    reset_mes_atual = datetime(
        dt_sp.year, dt_sp.month, ultimo_dia, _RESET_HORA_BRASILIA, 0, 0, tzinfo=_TZ_BRASILIA
    )
    if dt_sp >= reset_mes_atual:
        ciclo_ano, ciclo_mes = _mes_seguinte(dt_sp.year, dt_sp.month)
    else:
        ciclo_ano, ciclo_mes = dt_sp.year, dt_sp.month

    ant_ano, ant_mes = _mes_anterior(ciclo_ano, ciclo_mes)
    ultimo_ant = calendar.monthrange(ant_ano, ant_mes)[1]
    ultimo_ciclo = calendar.monthrange(ciclo_ano, ciclo_mes)[1]

    inicio = datetime(ant_ano, ant_mes, ultimo_ant, _RESET_HORA_BRASILIA, 0, 0, tzinfo=_TZ_BRASILIA)
    fim = datetime(ciclo_ano, ciclo_mes, ultimo_ciclo, _RESET_HORA_BRASILIA, 0, 0, tzinfo=_TZ_BRASILIA)
    return CicloMensalBaus(cycle_id=f"{ciclo_ano:04d}-{ciclo_mes:02d}", start_at=inicio, end_at=fim)


def gerar_tabela_stasis_hp(base_hp: int, content_type: str) -> Dict[int, int]:
    """Calcula a curva teórica de PV do Estase 2 ao 10 a partir do PV base e tipo de sala."""
    hp_base = int(base_hp or 0)
    if hp_base <= 0:
        return {}
    tipo = str(content_type or "3_room").strip().casefold()
    mults = _MULTIPLICADORES_ESTASE_POR_TIPO.get(tipo, _MULTIPLICADORES_ESTASE_POR_TIPO["3_room"])
    return {estase: round(hp_base * fator) for estase, fator in mults.items()}


def _ler_int_positivo(valor: Any) -> Optional[int]:
    try:
        num = float(valor)
        if not math.isfinite(num):
            return None
        inteiro = int(round(num))
        return inteiro if inteiro > 0 else None
    except (TypeError, ValueError):
        return None


def _normalizar_chave(texto: Any) -> str:
    bruto = str(texto or "").strip().casefold()
    if not bruto:
        return ""
    sem_acentos = "".join(
        c for c in unicodedata.normalize("NFD", bruto) if unicodedata.category(c) != "Mn"
    )
    return " ".join(sem_acentos.split())


def _obter_mtime_ns(caminho_str: str) -> int:
    try:
        return Path(caminho_str).stat().st_mtime_ns
    except OSError:
        return -1


@lru_cache(maxsize=8)
def _carregar_catalogo_por_caminho_cached(caminho_str: str, mtime_ns: int) -> Dict[str, Any]:
    if mtime_ns < 0:
        return {}
    caminho = Path(caminho_str)
    if not caminho.is_file():
        return {}
    try:
        with caminho.open("r", encoding="utf-8") as arq:
            dados = json.load(arq)
            return dados if isinstance(dados, dict) else {}
    except Exception:
        return {}


def _carregar_catalogo_por_caminho(caminho_str: str) -> Dict[str, Any]:
    return _carregar_catalogo_por_caminho_cached(caminho_str, _obter_mtime_ns(caminho_str))


@lru_cache(maxsize=8)
def _indice_busca_por_caminho_cached(caminho_str: str, mtime_ns: int) -> Dict[str, Dict[str, Any]]:
    catalogo = _carregar_catalogo_por_caminho_cached(caminho_str, mtime_ns)
    chefes = catalogo.get("bosses") if isinstance(catalogo, dict) and "bosses" in catalogo else catalogo
    if not isinstance(chefes, dict):
        return {}

    indice: Dict[str, Dict[str, Any]] = {}
    for chave_item, bruto in chefes.items():
        if str(chave_item).startswith("_") or not isinstance(bruto, dict):
            continue
        nome_canonico = str(bruto.get("boss") or chave_item).strip()
        if not nome_canonico:
            continue

        content_type = str(bruto.get("content_type") or "3_room").strip().casefold()
        dungeon_name = bruto.get("dungeon_name") or bruto.get("dungeon")
        stasis_hp_bruto = bruto.get("stasis_hp", {})
        stasis_hp_int: Dict[int, int] = {}
        if isinstance(stasis_hp_bruto, dict):
            for k, v in stasis_hp_bruto.items():
                try:
                    nivel = int(k)
                    hp = _ler_int_positivo(v)
                    if 1 <= nivel <= _MAX_STASIS_BAUS and hp is not None:
                        stasis_hp_int[nivel] = hp
                except (TypeError, ValueError):
                    continue

        if not stasis_hp_int and content_type != "ignored":
            base_hp = _ler_int_positivo(bruto.get("base_hp"))
            if base_hp is not None:
                stasis_hp_int = gerar_tabela_stasis_hp(base_hp, content_type)

        meta = {
            "name": nome_canonico,
            "dungeon_name": dungeon_name,
            "modulated_level": _ler_int_positivo(bruto.get("modulated_level")),
            "content_type": content_type,
            "aliases": list(bruto.get("aliases") or []),
            "stasis_hp_int": stasis_hp_int,
            "parent_boss": bruto.get("parent_boss"),
            "alt_3_player_key": bruto.get("alt_3_player_key"),
        }

        chaves: Set[str] = {_normalizar_chave(chave_item), _normalizar_chave(nome_canonico)}
        for alias in meta["aliases"]:
            chave_alias = _normalizar_chave(alias)
            if chave_alias:
                chaves.add(chave_alias)

        for chave in chaves:
            if chave and chave not in indice:
                indice[chave] = meta

    return indice


def _indice_busca_por_caminho(caminho_str: str) -> Dict[str, Dict[str, Any]]:
    return _indice_busca_por_caminho_cached(caminho_str, _obter_mtime_ns(caminho_str))


def limpar_cache_catalogo() -> None:
    _carregar_catalogo_por_caminho_cached.cache_clear()
    _indice_busca_por_caminho_cached.cache_clear()


def _caminho_catalogo_efetivo(catalog_path: Optional[Path] = None) -> str:
    caminho = catalog_path or Path(os.getenv("WAKFU_STASIS_CATALOG_PATH", str(_CAMINHO_CATALOGO_PADRAO)))
    return str(caminho.resolve())


def carregar_catalogo_calaboucos(catalog_path: Optional[Path] = None) -> Dict[str, Dict[str, Any]]:
    """Carrega o catálogo canônico de chefes e calabouços mapeado por nome canônico."""
    indice = _indice_busca_por_caminho(_caminho_catalogo_efetivo(catalog_path))
    return {meta["name"]: meta for meta in indice.values()}


def buscar_chefe_catalogo(
    nome_chefe: Any,
    catalog_path: Optional[Path] = None,
) -> Optional[Dict[str, Any]]:
    chave = _normalizar_chave(nome_chefe)
    if not chave:
        return None
    indice = _indice_busca_por_caminho(_caminho_catalogo_efetivo(catalog_path))
    return indice.get(chave)


def eh_chefe_catalogado(
    nome_chefe: Any,
    catalog_path: Optional[Path] = None,
) -> bool:
    meta = buscar_chefe_catalogo(nome_chefe, catalog_path=catalog_path)
    return bool(meta and meta.get("content_type") != "ignored")


def obter_faixa_modulada_chefe(
    nome_chefe: Any,
    catalog_path: Optional[Path] = None,
) -> Optional[int]:
    meta = buscar_chefe_catalogo(nome_chefe, catalog_path=catalog_path)
    if not meta:
        return None
    if meta.get("modulated_level") is not None:
        return meta["modulated_level"]
    pai = meta.get("parent_boss")
    if pai:
        meta_pai = buscar_chefe_catalogo(pai, catalog_path=catalog_path)
        if meta_pai and meta_pai.get("modulated_level") is not None:
            return meta_pai["modulated_level"]
    return None


def identificar_dg_por_ficha(
    token_name: Optional[str],
    boss_name: Optional[str] = None,
    token_catalog: Optional[Dict[str, Dict[str, Any]]] = None,
    catalog_path: Optional[Path] = None,
    token_catalog_path: Optional[Path] = None,
) -> ResultadoFichaDG:
    """
    Identifica DG e nível pela identidade completa da ficha (NUNCA pela quantidade).
    Não inventa mapeamentos: sem entrada confirmada no catálogo, retorna pendência explícita.
    """
    nome_limpo = str(token_name or "").strip()
    if not nome_limpo:
        return ResultadoFichaDG("missing_token", None, None, None, None, None, "Nenhuma ficha informada.")

    norm = _normalizar_chave(nome_limpo)
    if any(re.search(rf"\b{re.escape(t)}\b", norm) for t in _TERMOS_FICHA_IGNORADA):
        return ResultadoFichaDG("ignored_token", nome_limpo, None, None, None, None, "Ficha de guilda/evento ignorada.")

    catalogo_explicitamente_passado = token_catalog is not None
    mapa_bruto = token_catalog
    if mapa_bruto is None:
        caminho = token_catalog_path or Path(
            os.getenv("WAKFU_TOKEN_CATALOG_PATH", str(_CAMINHO_CATALOGO_FICHAS_PADRAO))
        )
        dados = _carregar_catalogo_por_caminho(str(caminho.resolve()))
        tokens_json = dados.get("tokens") if isinstance(dados, dict) else None
        mapa_bruto = tokens_json if isinstance(tokens_json, dict) else None

    if mapa_bruto is None:
        m_lvl = _RE_NIVEL_TEXTO_FICHA.search(nome_limpo)
        lvl_txt = int(m_lvl.group(1)) if m_lvl else None
        return ResultadoFichaDG(
            "catalog_missing" if lvl_txt is None else "pending_token_verification",
            nome_limpo,
            None,
            None,
            lvl_txt,
            "token_text_level" if lvl_txt is not None else None,
            "Catálogo oficial de fichas ausente; nível não atribuído automaticamente."
            if lvl_txt is None
            else f"Nível {lvl_txt} extraído do texto da ficha; pendente de catálogo oficial.",
        )

    if not mapa_bruto and not catalogo_explicitamente_passado:
        m_lvl = _RE_NIVEL_TEXTO_FICHA.search(nome_limpo)
        lvl_txt = int(m_lvl.group(1)) if m_lvl else None
        return ResultadoFichaDG(
            "catalog_missing" if lvl_txt is None else "pending_token_verification",
            nome_limpo,
            None,
            None,
            lvl_txt,
            "token_text_level" if lvl_txt is not None else None,
            "Catálogo oficial de fichas vazio; nível não atribuído automaticamente."
            if lvl_txt is None
            else f"Nível {lvl_txt} extraído do texto da ficha; pendente de catálogo oficial.",
        )

    entrada = None
    for chave_raw, meta in mapa_bruto.items():
        if not isinstance(meta, dict):
            continue
        chaves_norm = {_normalizar_chave(chave_raw)}
        for al in meta.get("aliases") or []:
            chaves_norm.add(_normalizar_chave(al))
        if norm in chaves_norm:
            entrada = meta
            break

    if not entrada:
        m_lvl = _RE_NIVEL_TEXTO_FICHA.search(nome_limpo)
        lvl_txt = int(m_lvl.group(1)) if m_lvl else None
        return ResultadoFichaDG(
            "unknown_token",
            nome_limpo,
            None,
            None,
            lvl_txt,
            "token_text_level" if lvl_txt is not None else None,
            f"Ficha '{nome_limpo}' não consta no catálogo confirmado.",
        )

    dg_id = str(entrada.get("dungeon_id") or "").strip() or None
    dg_nome = str(entrada.get("dungeon_name") or "").strip() or None
    dg_lvl = _ler_int_positivo(entrada.get("dungeon_level"))
    if boss_name:
        meta_boss = buscar_chefe_catalogo(boss_name, catalog_path=catalog_path)
        if meta_boss:
            boss_dg = _normalizar_chave(meta_boss.get("dungeon_name"))
            if dg_nome and boss_dg and _normalizar_chave(dg_nome) != boss_dg:
                return ResultadoFichaDG(
                    "mismatch_with_boss",
                    nome_limpo,
                    dg_id,
                    dg_nome,
                    dg_lvl,
                    "token_catalog",
                    f"Ficha '{nome_limpo}' ({dg_nome}) diverge do chefe '{meta_boss['name']}' ({meta_boss.get('dungeon_name')}).",
                )
    return ResultadoFichaDG(
        "matched",
        nome_limpo,
        dg_id,
        dg_nome,
        dg_lvl,
        "token_catalog",
        f"Ficha '{nome_limpo}' associada a '{dg_nome}' (Nív. {dg_lvl}).",
    )


def reconstruir_progressao_baus(runs: Iterable[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """
    Reconstrói progressão mensal por (personagem_id, dungeon_id, cycle_id) em ordem cronológica real.
    - Deduplica por match_id.
    - Não altera acumulado em rejeições, duplicatas, contagens inválidas, empates de timestamp ou overflow > 10.
    """
    vistas_match: Set[str] = set()
    normalizadas: List[Dict[str, Any]] = []
    imediatas: List[Dict[str, Any]] = []

    def _sort_ts_seguro(valor: Any) -> str:
        try:
            return _converter_para_datetime_aware(valor).astimezone(timezone.utc).isoformat()
        except ValueError:
            return str(valor or "")

    # Ordem canônica independente da sequência de importação, inclusive em duplicatas.
    entrada_ordenada = sorted(
        (dict(item) for item in (runs or [])),
        key=lambda item: json.dumps(item, sort_keys=True, ensure_ascii=False, default=str),
    )
    for bruto in entrada_ordenada:
        run = dict(bruto)
        match_id = str(run.get("match_id") or "").strip()
        if match_id:
            if match_id in vistas_match:
                imediatas.append({
                    **run,
                    "_sort_ts": _sort_ts_seguro(run.get("occurred_at")),
                    "status": "duplicate_match_id",
                    "accepted": False,
                    "stasis_level": None,
                })
                continue
            vistas_match.add(match_id)

        personagem_id = str(run.get("personagem_id") or "").strip()
        dungeon_id = str(run.get("dungeon_id") or "").strip()
        if not personagem_id:
            imediatas.append({
                **run,
                "_sort_ts": _sort_ts_seguro(run.get("occurred_at")),
                "status": "missing_recipient_character",
                "accepted": False,
                "stasis_level": None,
            })
            continue
        if not dungeon_id:
            imediatas.append({
                **run,
                "_sort_ts": _sort_ts_seguro(run.get("occurred_at")),
                "status": "missing_dungeon_id",
                "accepted": False,
                "stasis_level": None,
            })
            continue
        try:
            ts_aware = _converter_para_datetime_aware(run.get("occurred_at"))
            ciclo = obter_ciclo_mensal_baus(ts_aware)
        except ValueError as exc:
            imediatas.append({
                **run,
                "_sort_ts": str(run.get("occurred_at") or ""),
                "status": "invalid_timestamp",
                "accepted": False,
                "stasis_level": None,
                "reason": str(exc),
            })
            continue

        run["_ts_sp"] = ts_aware.astimezone(_TZ_BRASILIA)
        run["_sort_ts"] = ts_aware.astimezone(timezone.utc).isoformat()
        run["cycle_id"] = ciclo.cycle_id
        run["_chave"] = (personagem_id, dungeon_id, ciclo.cycle_id)
        normalizadas.append(run)

    grupos: Dict[Tuple[str, str, str], List[Dict[str, Any]]] = {}
    for run in normalizadas:
        grupos.setdefault(run["_chave"], []).append(run)

    resultados_com_sort: List[Dict[str, Any]] = list(imediatas)
    for _, lista in grupos.items():
        lista.sort(key=lambda r: (r["_ts_sp"], str(r.get("match_id") or "")))
        contagem_ts: Dict[datetime, int] = {}
        for r in lista:
            chest_drop, chest_ok = _ler_int_seguro(r.get("chest_count"), default=0)
            if (
                chest_ok
                and chest_drop > 0
                and r.get("vitoria_confirmada") is True
                and r.get("chefe_derrotado") is True
            ):
                contagem_ts[r["_ts_sp"]] = contagem_ts.get(r["_ts_sp"], 0) + 1

        acumulado = 0
        for r in lista:
            chest_drop, chest_ok = _ler_int_seguro(r.get("chest_count"), default=0)
            token_drop, _ = _ler_int_seguro(r.get("dungeon_token_count"), default=0)
            if r.get("vitoria_confirmada") is not True:
                status, accepted, stasis = "defeat_or_unconfirmed_victory", False, None
            elif r.get("chefe_derrotado") is not True:
                status, accepted, stasis = "boss_not_defeated", False, None
            elif not chest_ok or chest_drop < 0:
                status, accepted, stasis = "invalid_chest_count", False, None
            elif chest_drop == 0:
                status = "dungeon_tokens_only" if token_drop > 0 else "no_dungeon_chest"
                accepted, stasis = False, None
            elif contagem_ts.get(r["_ts_sp"], 0) > 1:
                status, accepted, stasis = "timestamp_tie_ambiguous", False, None
            elif acumulado + chest_drop > _MAX_STASIS_BAUS:
                status, accepted, stasis = "chest_overflow_anomaly", False, None
            else:
                acumulado += chest_drop
                stasis = acumulado
                status = "dungeon_chest"
                accepted = stasis >= 2

            resultados_com_sort.append({
                **{k: v for k, v in r.items() if k not in ("_ts_sp", "_chave")},
                "status": status,
                "accepted": accepted,
                "stasis_level": stasis,
                "accumulated_after": acumulado,
            })

    resultados_com_sort.sort(key=lambda item: (
        str(item.get("personagem_id") or ""),
        str(item.get("dungeon_id") or ""),
        str(item.get("cycle_id") or ""),
        str(item.get("_sort_ts") or ""),
        str(item.get("match_id") or ""),
        str(item.get("status") or ""),
    ))
    return [
        {k: v for k, v in item.items() if not k.startswith("_")}
        for item in resultados_com_sort
    ]


def _extrair_nomes_nocautes(nocautes_json: Any) -> Set[str]:
    if not nocautes_json:
        return set()
    if isinstance(nocautes_json, dict):
        return {str(k) for k in nocautes_json.keys() if str(k).strip()}
    if isinstance(nocautes_json, (set, list, tuple, frozenset)):
        return {str(x) for x in nocautes_json if str(x).strip()}
    return set()


def _extrair_entidades_combate(
    eventos: Iterable[Dict[str, Any]],
    nocautes_json: Any,
) -> List[str]:
    vistas: Set[str] = set()
    entidades: List[str] = []

    def _adicionar(nome: Any) -> None:
        texto = str(nome or "").strip()
        if texto and texto != "Sistema" and texto not in vistas:
            vistas.add(texto)
            entidades.append(texto)

    for ev in eventos:
        _adicionar(ev.get("Alvo"))
        _adicionar(ev.get("Atacante"))
    for nome_ko in _extrair_nomes_nocautes(nocautes_json):
        _adicionar(nome_ko)

    return entidades


def _coletar_chaves_familia(
    meta_principal: Dict[str, Any],
    entidades: Iterable[str],
    indice: Dict[str, Dict[str, Any]],
) -> Set[str]:
    principal_norm = _normalizar_chave(meta_principal["name"])
    chaves: Set[str] = {principal_norm}
    for alias in meta_principal.get("aliases") or []:
        alias_norm = _normalizar_chave(alias)
        if alias_norm:
            chaves.add(alias_norm)

    for ent in entidades:
        ent_norm = _normalizar_chave(ent)
        meta_ent = indice.get(ent_norm)
        if not meta_ent:
            continue
        if meta_ent is meta_principal:
            chaves.add(ent_norm)
            continue
        pai = meta_ent.get("parent_boss")
        if pai and _normalizar_chave(pai) == principal_norm:
            chaves.add(ent_norm)
            chaves.add(_normalizar_chave(meta_ent["name"]))
            for alias in meta_ent.get("aliases") or []:
                alias_norm = _normalizar_chave(alias)
                if alias_norm:
                    chaves.add(alias_norm)

    return chaves


def _localizar_chefe_na_luta(
    entidades: List[str],
    indice: Dict[str, Dict[str, Any]],
    dungeon_name_hint: Optional[str] = None,
) -> Tuple[Optional[Dict[str, Any]], Optional[Dict[str, Any]]]:
    dica_norm = _normalizar_chave(dungeon_name_hint)
    candidatos: List[Tuple[int, Dict[str, Any], Dict[str, Any]]] = []

    for ent in entidades:
        meta_obs = indice.get(_normalizar_chave(ent))
        if not meta_obs:
            continue

        pai = meta_obs.get("parent_boss")
        meta_principal = indice.get(_normalizar_chave(pai), meta_obs) if pai else meta_obs

        if meta_obs.get("content_type") == "ignored" or meta_principal.get("content_type") == "ignored":
            prioridade = 0
        elif pai:
            prioridade = 10
        elif meta_principal.get("content_type") == "ultimate_boss":
            prioridade = 30
        else:
            prioridade = 20

        if meta_obs is meta_principal and prioridade > 0:
            prioridade += 2
        if prioridade > 0 and dica_norm and _normalizar_chave(meta_principal.get("dungeon_name")) == dica_norm:
            prioridade += 5

        candidatos.append((prioridade, meta_obs, meta_principal))

    if not candidatos:
        return None, None

    candidatos.sort(key=lambda item: item[0], reverse=True)
    _, melhor_obs, melhor_principal = candidatos[0]
    return melhor_obs, melhor_principal


def _calcular_metricas_hp_chefe(
    eventos: List[Dict[str, Any]],
    nocautes_json: Any,
    chaves_chefe: Set[str],
    chaves_derrota: Optional[Set[str]] = None,
) -> Tuple[int, int, Optional[int], bool]:
    # Desconta curas passo a passo com piso 0 para evitar que overheal subestime o PV máximo do chefe.
    dano_liquido_atual = 0
    dano_liquido_pico = 0

    for ev in eventos:
        alvo = _normalizar_chave(ev.get("Alvo"))
        if alvo not in chaves_chefe:
            continue
        tipo = str(ev.get("Tipo") or "").strip().casefold()
        valor = _ler_int_positivo(ev.get("Valor")) or 0
        if valor <= 0:
            continue
        if tipo == "dano":
            dano_liquido_atual += valor
            if dano_liquido_atual > dano_liquido_pico:
                dano_liquido_pico = dano_liquido_atual
        elif tipo == "cura":
            dano_liquido_atual = max(0, dano_liquido_atual - valor)

    chaves_ko = chaves_derrota if chaves_derrota is not None else chaves_chefe
    chefe_derrotado = any(
        _normalizar_chave(k) in chaves_ko for k in _extrair_nomes_nocautes(nocautes_json)
    )

    if dano_liquido_pico <= 0:
        return 0, 0, None, chefe_derrotado

    if chefe_derrotado:
        hp_estimado = dano_liquido_atual if dano_liquido_atual > 0 else dano_liquido_pico
        pv_piso = max(1, int(round(hp_estimado * 0.96)))
        pv_teto = max(pv_piso, int(round(hp_estimado * 1.05)))
        return pv_piso, pv_teto, hp_estimado, True

    pv_piso = max(1, int(round(dano_liquido_pico)))
    return pv_piso, pv_piso, None, False


def _inferir_estase_por_amostras_db(
    amostras_db: Optional[Dict[int, int]],
    pv_piso: int,
    pv_teto: int,
    chefe_derrotado: bool,
) -> Optional[int]:
    if not amostras_db or pv_piso <= 0:
        return None

    ordenadas = sorted(
        (int(lvl), int(hp))
        for lvl, hp in amostras_db.items()
        if 1 <= int(lvl) <= 10 and int(hp) > 0
    )
    if not ordenadas:
        return None

    mapa_validas = dict(ordenadas)
    if not chefe_derrotado:
        for lvl, hp_ref in ordenadas:
            if pv_piso > hp_ref * 1.08:
                continue
            return lvl
        return None

    hp_obs = pv_teto if pv_teto > 0 else pv_piso
    melhor_nivel: Optional[int] = None
    melhor_dist = float("inf")
    for lvl, hp_ref in mapa_validas.items():
        if hp_obs < hp_ref * 0.85 or hp_obs > hp_ref * 1.15:
            continue
        dist = abs(math.log(hp_obs / hp_ref))
        if dist < melhor_dist:
            melhor_dist = dist
            melhor_nivel = lvl
    return melhor_nivel


def _inferir_estase_por_tabela_catalogo(
    stasis_hp_map: Dict[int, int],
    pv_piso: int,
    pv_teto: int,
    chefe_derrotado: bool,
) -> Optional[int]:
    if not stasis_hp_map or pv_piso <= 0:
        return None

    if not chefe_derrotado:
        for nivel in sorted(stasis_hp_map.keys()):
            hp_ref = stasis_hp_map[nivel]
            if pv_piso <= hp_ref * _TOLERANCIA_BASE_TETO:
                return nivel
        return None

    hp_obs = pv_teto if pv_teto > 0 else pv_piso
    niveis = sorted(stasis_hp_map.keys())
    if not niveis:
        return None

    for idx, nivel in enumerate(niveis):
        hp_ref = stasis_hp_map[nivel]
        if idx == 0:
            piso = hp_ref * _TOLERANCIA_BASE_PISO
        else:
            hp_ant = stasis_hp_map[niveis[idx - 1]]
            piso = math.sqrt(hp_ant * hp_ref) * _FATOR_PISO_INFERENCIA

        if idx == len(niveis) - 1:
            teto = hp_ref * _TOLERANCIA_BASE_TETO
        else:
            hp_prox = stasis_hp_map[niveis[idx + 1]]
            teto = math.sqrt(hp_ref * hp_prox) * _FATOR_TETO_INFERENCIA

        if piso <= hp_obs <= teto:
            return nivel

    melhor_nivel: Optional[int] = None
    melhor_dist = float("inf")
    for nivel in niveis:
        hp_ref = stasis_hp_map[nivel]
        if hp_ref <= 0:
            continue
        dist = abs(math.log(hp_obs / hp_ref))
        if dist < melhor_dist and 0.80 <= (hp_obs / hp_ref) <= 1.25:
            melhor_dist = dist
            melhor_nivel = nivel
    return melhor_nivel


def _resolver_nivel_estase(
    stasis_hp_map: Dict[int, int],
    pv_piso: int,
    pv_teto: int,
    boss_max_hp: Optional[int],
    chefe_derrotado: bool,
    chest_count: int,
    dungeon_token_count: int,
    amostras_db: Optional[Dict[int, int]] = None,
    baus_acumulados_mes: int = 0,
) -> Tuple[Optional[int], str]:
    """Determina o nível de Estase exclusivamente pela progressão mensal de Baús do Calabouço."""
    del stasis_hp_map, pv_piso, pv_teto, boss_max_hp, amostras_db

    if not chefe_derrotado:
        return None, "unknown"

    baus_drop, drop_ok = _ler_int_seguro(chest_count, default=0)
    baus_previos, prev_ok = _ler_int_seguro(baus_acumulados_mes, default=0)
    if not drop_ok or not prev_ok or baus_drop < 0 or baus_previos < 0:
        return None, "invalid_chest_count"

    if baus_drop > 0:
        total = baus_previos + baus_drop
        if total > _MAX_STASIS_BAUS:
            return None, "chest_overflow_anomaly"
        return total, "dungeon_chest"

    tokens_drop, _ = _ler_int_seguro(dungeon_token_count, default=0)
    if tokens_drop > 0:
        return None, "dungeon_tokens_only"

    return None, "no_dungeon_chest"


def avaliar_combate_estase(
    eventos: Iterable[Dict[str, Any]],
    nocautes_json: Any,
    adjusted_level: Optional[int] = None,
    dungeon_name: Optional[str] = None,
    chest_count: int = 0,
    dungeon_token_count: int = 0,
    amostras_db: Optional[Dict[int, int]] = None,
    catalog_path: Optional[Path] = None,
    baus_acumulados_mes: int = 0,
    vitoria_confirmada: Optional[bool] = None,
    token_names: Optional[Iterable[str]] = None,
) -> ResultadoEstase:
    del adjusted_level  # Mantido na assinatura para compatibilidade com chamadores existentes.

    lista_eventos = list(eventos or [])
    caminho_str = _caminho_catalogo_efetivo(catalog_path)
    indice = _indice_busca_por_caminho(caminho_str)

    entidades = _extrair_entidades_combate(lista_eventos, nocautes_json)
    meta_obs, meta_principal = _localizar_chefe_na_luta(
        entidades,
        indice,
        dungeon_name_hint=dungeon_name,
    )

    if not meta_obs or not meta_principal:
        dg_sugerida = dungeon_name
        detalhe_ficha = ""
        for tn in (token_names or []):
            res_ficha = identificar_dg_por_ficha(tn, catalog_path=catalog_path)
            if res_ficha.status == "matched" and res_ficha.dungeon_name:
                dg_sugerida = dg_sugerida or res_ficha.dungeon_name
                detalhe_ficha = f" Ficha '{res_ficha.token_name}' indica '{res_ficha.dungeon_name}'."
                break
        return ResultadoEstase(
            accepted=False,
            stasis_level=None,
            detection_source="unknown",
            content_type=None,
            boss_name=None,
            dungeon_name=dg_sugerida,
            modulated_level=None,
            boss_max_hp=None,
            reason=f"Nenhum chefe catalogado encontrado na luta.{detalhe_ficha}",
        )

    if meta_obs.get("content_type") == "ignored" or meta_principal.get("content_type") == "ignored":
        return ResultadoEstase(
            accepted=False,
            stasis_level=None,
            detection_source="unknown",
            content_type="ignored",
            boss_name=meta_principal["name"],
            dungeon_name=meta_principal.get("dungeon_name") or dungeon_name,
            modulated_level=None,
            boss_max_hp=None,
            reason=f"Chefe '{meta_principal['name']}' marcado como ignorado.",
        )

    chaves_familia = _coletar_chaves_familia(meta_principal, entidades, indice)
    chaves_principal = {_normalizar_chave(meta_principal["name"])} | {
        _normalizar_chave(a) for a in (meta_principal.get("aliases") or []) if _normalizar_chave(a)
    }
    principal_presente = any(_normalizar_chave(e) in chaves_principal for e in entidades)
    chaves_derrota = chaves_principal if principal_presente else chaves_familia
    pv_piso, pv_teto, boss_max_hp, chefe_derrotado = _calcular_metricas_hp_chefe(
        lista_eventos, nocautes_json, chaves_familia, chaves_derrota=chaves_derrota
    )
    # Em chefe multifase confirmado como vitória, aceita nocaute de fase vinculada por parent_boss.
    if not chefe_derrotado and principal_presente and vitoria_confirmada is True:
        _, _, _, chefe_derrotado = _calcular_metricas_hp_chefe(
            lista_eventos, nocautes_json, chaves_familia, chaves_derrota=chaves_familia
        )

    baus_drop_val, baus_drop_ok = _ler_int_seguro(chest_count, default=0)
    if vitoria_confirmada is False:
        fonte_derrota = "defeat_with_chest" if (baus_drop_ok and baus_drop_val > 0) else "defeat"
        return ResultadoEstase(
            False, None, fonte_derrota, meta_principal.get("content_type"),
            meta_principal["name"], meta_principal.get("dungeon_name") or dungeon_name,
            obter_faixa_modulada_chefe(meta_principal["name"], catalog_path=catalog_path),
            boss_max_hp, f"Derrota registrada para '{meta_principal['name']}'; não elegível para progressão de baús/Estase.",
        )

    # Desambiguação Nox UB (99.999.999 PV) vs Nox 3-Jogadores (< 20M PV)
    nox_3_jogadores_fallback = False
    if _normalizar_chave(meta_principal["name"]) == "nox":
        pv_referencia = boss_max_hp or pv_piso
        if 0 < pv_referencia < _LIMITE_PV_NOX_3_JOGADORES:
            alt_key = meta_principal.get("alt_3_player_key") or "Nox (3 Jogadores)"
            alt_meta = buscar_chefe_catalogo(alt_key, catalog_path=catalog_path)
            if alt_meta:
                meta_obs = alt_meta
                meta_principal = alt_meta
            else:
                nox_3_jogadores_fallback = True

    boss_canonico = meta_principal["name"]
    eh_nox_3j = nox_3_jogadores_fallback or _normalizar_chave(boss_canonico) == "nox (3 jogadores)"
    dungeon_final = meta_principal.get("dungeon_name") or dungeon_name
    modulated_level = obter_faixa_modulada_chefe(boss_canonico, catalog_path=catalog_path)
    if modulated_level is None and eh_nox_3j:
        modulated_level = 245
    content_type = "3_player" if eh_nox_3j else meta_principal.get("content_type")

    stasis_hp_map: Dict[int, int] = dict(meta_principal.get("stasis_hp_int") or {})
    chaves_presentes = {
        _normalizar_chave(e) for e in entidades if _normalizar_chave(e) in chaves_familia
    }
    usar_hp_fase_isolada = (
        meta_obs is not meta_principal
        and len(chaves_presentes) == 1
        and bool(meta_obs.get("stasis_hp_int"))
    )
    if usar_hp_fase_isolada:
        stasis_hp_map = dict(meta_obs["stasis_hp_int"])

    aviso_ficha = ""
    for tn in (token_names or []):
        res_ficha = identificar_dg_por_ficha(tn, boss_name=boss_canonico, catalog_path=catalog_path)
        if res_ficha.status == "mismatch_with_boss":
            aviso_ficha = f" | Auditoria ficha: {res_ficha.reason}"
            break

    stasis_detectado, fonte = _resolver_nivel_estase(
        stasis_hp_map=stasis_hp_map,
        pv_piso=pv_piso,
        pv_teto=pv_teto,
        boss_max_hp=boss_max_hp,
        chefe_derrotado=chefe_derrotado,
        chest_count=chest_count,
        dungeon_token_count=dungeon_token_count,
        amostras_db=amostras_db,
        baus_acumulados_mes=baus_acumulados_mes,
    )

    if stasis_detectado is None:
        if not chefe_derrotado:
            motivo = f"Chefe '{boss_canonico}' não foi derrotado."
        elif fonte == "invalid_chest_count":
            motivo = (
                f"Quantidade de baús inválida para '{boss_canonico}' "
                f"(chest_count={chest_count}, acumulado={baus_acumulados_mes})."
            )
        elif fonte == "chest_overflow_anomaly":
            total_anomalo = int(baus_acumulados_mes or 0) + baus_drop_val
            motivo = (
                f"Inconsistência mensal em '{boss_canonico}': {int(baus_acumulados_mes or 0)} "
                f"+ {baus_drop_val} = {total_anomalo} (> 10). Progressão NÃO atualizada; "
                "verificar duplicidade, personagem/DG/ciclo ou captura de baús."
            )
        elif fonte == "dungeon_tokens_only":
            motivo = f"'{boss_canonico}' concedeu apenas fichas, sem Baú do Calabouço."
        else:
            motivo = f"Sem Baú do Calabouço registrado para '{boss_canonico}'."
        return ResultadoEstase(
            accepted=False,
            stasis_level=None,
            detection_source=fonte,
            content_type=content_type,
            boss_name=boss_canonico,
            dungeon_name=dungeon_final,
            modulated_level=modulated_level,
            boss_max_hp=boss_max_hp,
            reason=motivo + aviso_ficha,
        )

    if stasis_detectado < 2:
        return ResultadoEstase(
            accepted=False,
            stasis_level=1,
            detection_source=fonte,
            content_type=content_type,
            boss_name=boss_canonico,
            dungeon_name=dungeon_final,
            modulated_level=modulated_level,
            boss_max_hp=boss_max_hp,
            reason=(
                f"'{boss_canonico}' concluído em Estase 1 (1º baú mensal). "
                "Registrado no progresso mensal; apenas Estase 2+ conta como ranqueado."
                + aviso_ficha
            ),
        )

    return ResultadoEstase(
        accepted=True,
        stasis_level=stasis_detectado,
        detection_source=fonte,
        content_type=content_type,
        boss_name=boss_canonico,
        dungeon_name=dungeon_final,
        modulated_level=modulated_level,
        boss_max_hp=boss_max_hp,
        reason=f"'{boss_canonico}' validado em Estase {stasis_detectado} ({fonte}).{aviso_ficha}",
    )
