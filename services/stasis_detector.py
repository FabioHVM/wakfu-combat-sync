# [ARQUIVO ESPELHADO AUTOMATICAMENTE DE wakfu_report — NÃO EDITE AQUI]
# Altere o arquivo original em wakfu_report e execute: python sync_core.py

"""Motor canônico de detecção de calabouços, Chefes Supremos e nível de Estase (1..10, aceitando 2..10)."""

from dataclasses import dataclass
from functools import lru_cache
import json
from pathlib import Path
from typing import Dict, Iterable, List, Optional, Set, Tuple
import unicodedata

import pandas as pd

try:
    from config.constants import STASIS_CATALOG_JSON_PATH
    CATALOG_PATH = Path(STASIS_CATALOG_JSON_PATH)
except Exception:
    CATALOG_PATH = Path(__file__).resolve().parent.parent / "config" / "dungeon_stasis_catalog.json"

_MULTIPLICADORES_ESTASE: Dict[str, Dict[int, float]] = {
    "2_room": {2: 1.0, 3: 1.6, 4: 2.4, 5: 3.2, 6: 4.0, 7: 4.8, 8: 5.6, 9: 6.4, 10: 7.2},
    "3_player": {2: 1.0, 3: 1.6, 4: 2.4, 5: 3.2, 6: 4.0, 7: 4.8, 8: 5.6, 9: 6.4, 10: 7.2},
    "ultimate_boss": {2: 1.0, 3: 1.6, 4: 2.4, 5: 3.2, 6: 4.0, 7: 4.8, 8: 5.6, 9: 6.4, 10: 7.2},
    "3_room": {2: 1.0, 3: 1.4, 4: 2.1, 5: 2.8, 6: 3.5, 7: 4.2, 8: 4.9, 9: 5.6, 10: 6.3},
    "4_room": {2: 1.0, 3: 1.4, 4: 2.1, 5: 2.8, 6: 3.5, 7: 4.2, 8: 4.9, 9: 5.6, 10: 6.3},
}

_LIMITE_PV_NOX_3_JOGADORES = 20_000_000
_TOLERANCIA_INFERIOR_HP_MORTE = 0.12
_TOLERANCIA_SUPERIOR_HP_MORTE = 0.35
_TOLERANCIA_AMOSTRA_DB = 0.06


@dataclass(frozen=True)
class StasisDetectionResult:
    accepted: bool
    reason: str = ""
    boss_name: Optional[str] = None
    canonical_boss_name: Optional[str] = None
    dungeon_name: Optional[str] = None
    modulated_level: Optional[int] = None
    content_type: Optional[str] = None
    stasis_level: Optional[int] = None
    boss_max_hp: Optional[int] = None
    pv_piso: int = 0
    pv_teto: int = 0
    confidence: float = 0.0
    detection_source: str = "unknown"


# ---------------------------------------------------------------------------
# Normalização e Carregamento do Catálogo Canônico
# ---------------------------------------------------------------------------

def _normalizar_chave(texto: object) -> str:
    bruto = str(texto or "").strip().casefold()
    if not bruto:
        return ""
    sem_acentos = "".join(
        ch for ch in unicodedata.normalize("NFD", bruto)
        if unicodedata.category(ch) != "Mn"
    )
    return " ".join(sem_acentos.split())


def gerar_tabela_stasis_hp(base_hp: int, content_type: str) -> Dict[int, int]:
    """Calcula a curva teórica de PV do Estase 2 ao 10 a partir do PV base e tipo de sala."""
    hp_base = int(base_hp or 0)
    if hp_base <= 0:
        return {}
    tipo = str(content_type or "3_room").strip().casefold()
    mults = _MULTIPLICADORES_ESTASE.get(tipo, _MULTIPLICADORES_ESTASE["3_room"])
    return {estase: round(hp_base * fator) for estase, fator in mults.items()}


@lru_cache(maxsize=8)
def _carregar_catalogo_por_caminho(caminho_str: str) -> Dict[str, dict]:
    caminho = Path(caminho_str)
    if not caminho.exists():
        return {}
    try:
        with caminho.open("r", encoding="utf-8") as fp:
            dados = json.load(fp)
    except Exception:
        return {}

    brutos = dados.get("bosses") if isinstance(dados, dict) and "bosses" in dados else dados
    if not isinstance(brutos, dict):
        return {}

    catalogo: Dict[str, dict] = {}
    for chave_item, meta in brutos.items():
        if str(chave_item).startswith("_") or not isinstance(meta, dict):
            continue
        entrada = dict(meta)
        nome_chefe = str(entrada.get("boss") or chave_item).strip()
        if not nome_chefe:
            continue
        entrada["name"] = nome_chefe
        if not entrada.get("dungeon_name") and entrada.get("dungeon"):
            entrada["dungeon_name"] = str(entrada["dungeon"]).strip()

        content_type = str(entrada.get("content_type") or "3_room").strip().casefold()
        entrada["content_type"] = content_type

        stasis_raw = entrada.get("stasis_hp") or {}
        stasis_int: Dict[int, int] = {}
        if isinstance(stasis_raw, dict):
            for k, v in stasis_raw.items():
                try:
                    s_lvl = int(k)
                    s_hp = int(v)
                    if 1 <= s_lvl <= 10 and s_hp > 0:
                        stasis_int[s_lvl] = s_hp
                except (TypeError, ValueError):
                    continue

        if not stasis_int and content_type != "ignored" and int(entrada.get("base_hp") or 0) > 0:
            stasis_int = gerar_tabela_stasis_hp(int(entrada["base_hp"]), content_type)

        entrada["stasis_hp_int"] = stasis_int
        catalogo[nome_chefe] = entrada

    return catalogo


def carregar_catalogo_calaboucos() -> Dict[str, dict]:
    """Carrega o catálogo canônico de chefes e calabouços a partir de CATALOG_PATH."""
    return _carregar_catalogo_por_caminho(str(CATALOG_PATH))


@lru_cache(maxsize=8)
def _indice_busca_por_caminho(caminho_str: str) -> Dict[str, dict]:
    indice: Dict[str, dict] = {}
    for nome, meta in _carregar_catalogo_por_caminho(caminho_str).items():
        chave = _normalizar_chave(nome)
        if chave:
            indice[chave] = meta
    return indice


def limpar_cache_catalogo() -> None:
    """Invalida os caches em memória do catálogo de calabouços e chefes."""
    _carregar_catalogo_por_caminho.cache_clear()
    _indice_busca_por_caminho.cache_clear()


def buscar_chefe_catalogo(nome_entidade: Optional[str]) -> Optional[dict]:
    """Busca metadados canônicos de um chefe pelo nome (case/accent-insensitive)."""
    chave = _normalizar_chave(nome_entidade)
    if not chave:
        return None
    return _indice_busca_por_caminho(str(CATALOG_PATH)).get(chave)


def eh_chefe_catalogado(nome_entidade: Optional[str]) -> bool:
    meta = buscar_chefe_catalogo(nome_entidade)
    return bool(meta and meta.get("content_type") != "ignored")


def obter_faixa_modulada_chefe(nome_entidade: Optional[str]) -> Optional[int]:
    """Retorna o nível modulado oficial do chefe no catálogo canônico."""
    meta = buscar_chefe_catalogo(nome_entidade)
    if not meta:
        return None
    pai = meta.get("parent_boss")
    if pai:
        meta_pai = buscar_chefe_catalogo(pai)
        if meta_pai and meta_pai.get("modulated_level") is not None:
            return int(meta_pai["modulated_level"])
    lvl = meta.get("modulated_level")
    return int(lvl) if lvl is not None else None


# ---------------------------------------------------------------------------
# Extração de Entidades e Cálculo de PV Líquido do Chefe
# ---------------------------------------------------------------------------

def _extrair_nomes_nocautes(nocautes_json: Optional[object]) -> List[str]:
    if not nocautes_json:
        return []
    if isinstance(nocautes_json, dict):
        return [str(k).strip() for k in nocautes_json.keys() if str(k).strip()]
    if isinstance(nocautes_json, (set, list, tuple, frozenset)):
        return [str(k).strip() for k in nocautes_json if str(k).strip()]
    return []


def _extrair_entidades_combate(df_eventos: pd.DataFrame, nocautes_json: Optional[object]) -> List[str]:
    vistas: List[str] = []
    seen: Set[str] = set()

    if isinstance(df_eventos, pd.DataFrame) and not df_eventos.empty:
        for col in ("Alvo", "Atacante"):
            if col in df_eventos.columns:
                for val in df_eventos[col].dropna().tolist():
                    nome = str(val).strip()
                    if nome and nome not in seen:
                        seen.add(nome)
                        vistas.append(nome)

    for nome in _extrair_nomes_nocautes(nocautes_json):
        if nome not in seen:
            seen.add(nome)
            vistas.append(nome)

    return vistas


def _localizar_chefe_na_luta(
    entidades: Iterable[str],
    dungeon_name_hint: Optional[str] = None,
) -> Tuple[Optional[dict], Optional[dict], Optional[str]]:
    candidatos: List[Tuple[int, dict, str]] = []
    hint_norm = _normalizar_chave(dungeon_name_hint)

    for nome in entidades:
        meta = buscar_chefe_catalogo(nome)
        if not meta:
            continue

        if meta.get("content_type") == "ignored":
            prioridade = 1
        elif meta.get("parent_boss"):
            prioridade = 20
        elif meta.get("content_type") == "ultimate_boss":
            prioridade = 40
        else:
            prioridade = 30

        if hint_norm and _normalizar_chave(meta.get("dungeon_name")) == hint_norm:
            prioridade += 5

        candidatos.append((prioridade, meta, nome))

    if not candidatos:
        return None, None, None

    candidatos.sort(key=lambda item: -item[0])
    _, meta_obs, nome_obs = candidatos[0]

    meta_principal = meta_obs
    if meta_obs.get("parent_boss"):
        pai_meta = buscar_chefe_catalogo(meta_obs["parent_boss"])
        if pai_meta:
            meta_principal = pai_meta

    return meta_obs, meta_principal, nome_obs


def _coletar_chaves_familia_chefe(
    entidades: Iterable[str],
    nome_chefe_log: str,
    meta_principal: dict,
) -> Set[str]:
    """Agrupa o chefe principal e suas fases/formas vinculadas por parent_boss presentes na luta."""
    principal_norm = _normalizar_chave(meta_principal.get("name"))
    chaves: Set[str] = {_normalizar_chave(nome_chefe_log)}
    if principal_norm:
        chaves.add(principal_norm)

    for nome in entidades:
        meta = buscar_chefe_catalogo(nome)
        if not meta:
            continue
        nome_norm = _normalizar_chave(nome)
        pai_norm = _normalizar_chave(meta.get("parent_boss"))
        if nome_norm == principal_norm or (pai_norm and pai_norm == principal_norm):
            chaves.add(nome_norm)

    chaves.discard("")
    return chaves


def _calcular_metricas_hp_chefe(
    df_eventos: pd.DataFrame,
    chaves_chefe: Set[str],
    nocautes_json: Optional[object],
) -> Tuple[int, int, Optional[int], bool]:
    """Calcula (pv_piso, pv_teto, boss_max_hp, chefe_derrotado) descontando curas no chefe."""
    chefe_derrotado = any(
        _normalizar_chave(k) in chaves_chefe for k in _extrair_nomes_nocautes(nocautes_json)
    )

    if not isinstance(df_eventos, pd.DataFrame) or df_eventos.empty:
        return 0, 0, None, chefe_derrotado

    if not {"Alvo", "Tipo", "Valor"}.issubset(df_eventos.columns):
        return 0, 0, None, chefe_derrotado

    mask_alvo = df_eventos["Alvo"].astype(str).map(_normalizar_chave).isin(chaves_chefe)
    eventos_alvo = df_eventos[mask_alvo]
    if eventos_alvo.empty:
        return 0, 0, None, chefe_derrotado

    dano_liquido_atual = 0
    dano_liquido_pico = 0
    dano_bruto_total = 0

    for row in eventos_alvo.itertuples(index=False):
        tipo = str(getattr(row, "Tipo", "") or "").strip().casefold()
        valor = int(getattr(row, "Valor", 0) or 0)
        if valor <= 0:
            continue
        if tipo == "dano":
            dano_bruto_total += valor
            dano_liquido_atual += valor
            if dano_liquido_atual > dano_liquido_pico:
                dano_liquido_pico = dano_liquido_atual
        elif tipo == "cura":
            dano_liquido_atual = max(0, dano_liquido_atual - valor)

    if dano_liquido_pico <= 0:
        return 0, 0, None, chefe_derrotado

    if chefe_derrotado:
        hp_estimado = dano_liquido_atual if dano_liquido_atual > 0 else dano_liquido_pico
        pv_piso = max(1, int(round(hp_estimado * 0.96)))
        pv_teto = max(pv_piso, int(round(max(hp_estimado, dano_bruto_total) * 1.05)))
        return pv_piso, pv_teto, hp_estimado, True

    pv_piso = max(1, int(dano_liquido_pico))
    return pv_piso, 0, None, False


# ---------------------------------------------------------------------------
# Estratégias de Inferência de Estase
# ---------------------------------------------------------------------------

def _inferir_estase_por_amostras_db(
    pv_piso: int,
    pv_teto: int,
    boss_max_hp: Optional[int],
    chefe_derrotado: bool,
    amostras_db: List[dict],
) -> Optional[int]:
    if not amostras_db or pv_piso <= 0:
        return None

    melhor_estase: Optional[int] = None
    melhor_distancia = float("inf")

    for amostra in amostras_db:
        if not isinstance(amostra, dict):
            continue
        try:
            s_lvl = int(amostra.get("stasis_level") or 0)
            a_piso = int(amostra.get("pv_piso") or 0)
            a_teto = int(amostra.get("pv_teto") or 0)
        except (TypeError, ValueError):
            continue
        if not (1 <= s_lvl <= 10) or a_piso <= 0:
            continue

        limite_inf = int(a_piso * (1.0 - _TOLERANCIA_AMOSTRA_DB))
        limite_sup = int((a_teto if a_teto > 0 else a_piso) * (1.0 + _TOLERANCIA_AMOSTRA_DB))

        if chefe_derrotado and boss_max_hp:
            if limite_inf <= boss_max_hp <= limite_sup:
                centro = (a_piso + (a_teto or a_piso)) / 2.0
                dist = abs(boss_max_hp - centro)
                if dist < melhor_distancia:
                    melhor_distancia = dist
                    melhor_estase = s_lvl
        else:
            if pv_piso <= limite_sup and (melhor_estase is None or s_lvl < melhor_estase):
                melhor_estase = s_lvl

    return melhor_estase


def _inferir_estase_por_tabela_catalogo(
    stasis_hp_map: Dict[int, int],
    pv_piso: int,
    boss_max_hp: Optional[int],
    chefe_derrotado: bool,
) -> Optional[int]:
    if not stasis_hp_map or pv_piso <= 0:
        return None

    if chefe_derrotado and boss_max_hp and boss_max_hp > 0:
        hp_s2 = stasis_hp_map.get(2)
        hp_s3 = stasis_hp_map.get(3)
        if hp_s2 and boss_max_hp < int(hp_s2 * (1.0 - _TOLERANCIA_INFERIOR_HP_MORTE)):
            return 1

        # Qualquer abate entre o piso do Estase 2 e o piso do Estase 3 é garantidamente Estase 2 (absorve overkill alto)
        if hp_s2 and hp_s3:
            piso_s2 = int(hp_s2 * (1.0 - _TOLERANCIA_INFERIOR_HP_MORTE))
            piso_s3 = int(hp_s3 * (1.0 - _TOLERANCIA_INFERIOR_HP_MORTE))
            if piso_s2 <= boss_max_hp < piso_s3:
                return 2

        melhor_estase: Optional[int] = None
        melhor_erro = float("inf")
        for s_lvl, hp_esperado in sorted(stasis_hp_map.items()):
            if hp_esperado <= 0:
                continue
            min_ok = int(hp_esperado * (1.0 - _TOLERANCIA_INFERIOR_HP_MORTE))
            max_ok = int(hp_esperado * (1.0 + _TOLERANCIA_SUPERIOR_HP_MORTE))
            if min_ok <= boss_max_hp <= max_ok:
                erro_rel = abs(boss_max_hp - hp_esperado) / float(hp_esperado)
                if erro_rel < melhor_erro:
                    melhor_erro = erro_rel
                    melhor_estase = s_lvl

        return melhor_estase

    for s_lvl, hp_esperado in sorted(stasis_hp_map.items()):
        if hp_esperado >= int(pv_piso * 0.95):
            return s_lvl

    return None


def _resolver_nivel_estase(
    stasis_hp_map: Dict[int, int],
    pv_piso: int,
    pv_teto: int,
    boss_max_hp: Optional[int],
    chefe_derrotado: bool,
    chest_count: int,
    dungeon_token_count: int,
    amostras_db: Optional[List[dict]],
    baus_acumulados_mes: int,
) -> Tuple[Optional[int], str, float]:
    """Executa a cadeia de inferência de Estase retornando (stasis_level, fonte, confianca)."""
    stasis_tabela = _inferir_estase_por_tabela_catalogo(
        stasis_hp_map=stasis_hp_map,
        pv_piso=pv_piso,
        boss_max_hp=boss_max_hp,
        chefe_derrotado=chefe_derrotado,
    )

    stasis_amostra = (
        _inferir_estase_por_amostras_db(
            pv_piso=pv_piso,
            pv_teto=pv_teto,
            boss_max_hp=boss_max_hp,
            chefe_derrotado=chefe_derrotado,
            amostras_db=amostras_db,
        )
        if amostras_db
        else None
    )

    baus_drop = int(chest_count or 0)
    baus_previos = max(0, int(baus_acumulados_mes or 0))
    if baus_drop > 0:
        # E1 = 1 baú, E2 = 2 baús, ..., E10 = 10 baús.
        # Em nova run do mesmo mês, o jogo entrega max(0, E - baus_previos).
        stasis_min_bau = min(10, max(1, baus_previos + baus_drop))
        if stasis_tabela is not None and stasis_tabela >= stasis_min_bau:
            return stasis_tabela, "chest_plus_catalog_hp", 0.94
        if stasis_amostra is not None and stasis_amostra >= stasis_min_bau:
            return stasis_amostra, "chest_plus_db_sample", 0.92
        return stasis_min_bau, "dungeon_chest", 0.98

    if stasis_amostra is not None:
        return stasis_amostra, "calibrated_db_sample", 0.90

    if stasis_tabela is not None:
        return stasis_tabela, "catalog_hp_table", 0.85

    # Fichas sempre dropam ao derrotar o chefe, inclusive em E1 e desmodulado.
    # Não é possível inferir Estase >= 2 apenas pela presença de ficha.
    if int(dungeon_token_count or 0) > 0:
        return None, "dungeon_tokens_only", 0.55

    return None, "uncalibrated", 0.55


# ---------------------------------------------------------------------------
# Ponto de Entrada Principal
# ---------------------------------------------------------------------------

def avaliar_combate_estase(
    modo: str,
    df_eventos: pd.DataFrame,
    nocautes_json: Optional[object] = None,
    dungeon_name: Optional[str] = None,
    chest_count: int = 0,
    dungeon_token_count: int = 0,
    amostras_db: Optional[List[dict]] = None,
    baus_acumulados_mes: int = 0,
) -> StasisDetectionResult:
    """
    Avalia um combate identificando o chefe, nível modulado, tipo de conteúdo
    e o nível de Estase (rejeitando lutas em Estase 1 ou derrotas sem morte do chefe).
    """
    modo_norm = str(modo or "").strip().casefold()
    if modo_norm == "pvp":
        return StasisDetectionResult(
            accepted=True,
            reason="PvP não exige filtro de Estase.",
            detection_source="pvp",
        )

    if modo_norm != "pvm":
        return StasisDetectionResult(accepted=False, reason="Modo de combate inválido.")

    entidades = _extrair_entidades_combate(df_eventos, nocautes_json)
    meta_obs, meta_principal, nome_obs = _localizar_chefe_na_luta(entidades, dungeon_name)

    if not meta_obs or not meta_principal or not nome_obs:
        return StasisDetectionResult(
            accepted=False,
            reason="Nenhum chefe de calabouço ou Chefe Supremo catalogado encontrado no combate.",
            dungeon_name=dungeon_name,
        )

    if meta_obs.get("content_type") == "ignored" or meta_principal.get("content_type") == "ignored":
        return StasisDetectionResult(
            accepted=False,
            reason=f"Luta de missão ignorada ({meta_principal['name']}).",
            boss_name=meta_principal["name"],
            canonical_boss_name=meta_principal["name"],
            dungeon_name=meta_principal.get("dungeon_name") or dungeon_name,
            content_type="ignored",
        )

    chaves_familia = _coletar_chaves_familia_chefe(entidades, nome_obs, meta_principal)
    pv_piso, pv_teto, boss_max_hp, chefe_derrotado = _calcular_metricas_hp_chefe(
        df_eventos, chaves_familia, nocautes_json
    )

    if not chefe_derrotado:
        return StasisDetectionResult(
            accepted=False,
            reason=f"Chefe {meta_principal['name']} não foi derrotado.",
            boss_name=meta_principal["name"],
            canonical_boss_name=meta_principal["name"],
            dungeon_name=meta_principal.get("dungeon_name") or dungeon_name,
            modulated_level=obter_faixa_modulada_chefe(meta_principal["name"]),
            content_type=meta_principal.get("content_type"),
            pv_piso=pv_piso,
        )

    # Desambiguação Nox UB (99.999.999 PV) vs Nox 3-Jogadores (< 20M PV)
    if _normalizar_chave(meta_principal["name"]) == "nox":
        pv_referencia = boss_max_hp or pv_piso
        if 0 < pv_referencia < _LIMITE_PV_NOX_3_JOGADORES:
            alt_key = meta_principal.get("alt_3_player_key") or "Nox (3 Jogadores)"
            alt_meta = buscar_chefe_catalogo(alt_key)
            if alt_meta:
                meta_obs = alt_meta
                meta_principal = alt_meta

    boss_canonico = meta_principal["name"]
    dungeon_final = meta_principal.get("dungeon_name") or dungeon_name
    modulated_level = obter_faixa_modulada_chefe(boss_canonico)
    content_type = meta_principal.get("content_type")
    usar_hp_fase_isolada = (
        meta_obs is not meta_principal
        and len(chaves_familia) == 1
        and bool(meta_obs.get("stasis_hp_int"))
    )
    stasis_hp_map: Dict[int, int] = (
        meta_obs.get("stasis_hp_int")
        if usar_hp_fase_isolada
        else (meta_principal.get("stasis_hp_int") or meta_obs.get("stasis_hp_int") or {})
    )

    stasis_detectado, fonte, confianca = _resolver_nivel_estase(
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

    if stasis_detectado is not None and stasis_detectado < 2:
        return StasisDetectionResult(
            accepted=False,
            reason=f"Estase {stasis_detectado} inferior a 2 não é elegível para ranking (mínimo Estase 2).",
            boss_name=boss_canonico,
            canonical_boss_name=boss_canonico,
            dungeon_name=dungeon_final,
            modulated_level=modulated_level,
            content_type=content_type,
            stasis_level=stasis_detectado,
            boss_max_hp=boss_max_hp,
            pv_piso=pv_piso,
            pv_teto=pv_teto,
            confidence=confianca,
            detection_source=fonte,
        )

    return StasisDetectionResult(
        accepted=True,
        reason="OK",
        boss_name=boss_canonico,
        canonical_boss_name=boss_canonico,
        dungeon_name=dungeon_final,
        modulated_level=modulated_level,
        content_type=content_type,
        stasis_level=stasis_detectado,
        boss_max_hp=boss_max_hp,
        pv_piso=pv_piso,
        pv_teto=pv_teto,
        confidence=confianca,
        detection_source=fonte,
    )
