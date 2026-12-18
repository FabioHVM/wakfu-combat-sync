# [ARQUIVO ESPELHADO AUTOMATICAMENTE DE wakfu_report — NÃO EDITE AQUI]
# Altere o arquivo original em wakfu_report e execute: python sync_core.py

from collections import Counter
from functools import lru_cache
import json
import os
import re
from typing import Dict, Iterable, List, Optional
import unicodedata

from config.constants import (
    BOSSES_JSON_PATH,
    CATALOG_JSON_PATH,
    CHEFES_PVM_CONHECIDOS,
    ENTIDADES_PVM_IGNORADAS,
    FEITICOS_BASE,
    INVOCACOES_CONHECIDAS,
    INVOCACOES_SUBSTRINGS,
    MAX_PLAYERS_PER_TEAM,
    MONSTROS_CONHECIDOS,
    MONSTROS_SUBSTRINGS,
)

try:
    from services.stasis_detector import (
        buscar_chefe_catalogo,
        obter_faixa_modulada_chefe,
    )
except Exception:
    buscar_chefe_catalogo = None  # type: ignore[assignment]
    obter_faixa_modulada_chefe = None  # type: ignore[assignment]

__all__ = [
    "CATEGORIAS_COMBATE",
    "CATEGORIA_COMMON",
    "CATEGORIA_PVP",
    "CATEGORIA_PVM_RANKED",
    "CLASSES_JOGAVEIS_WAKFU",
    "FAIXAS_MODULADAS_WAKFU",
    "MONSTERS_JSON_PATH",
    "calcular_faixa_modulada_por_nivel",
    "carregar_catalogo_ankama",
    "carregar_catalogo_chefes_detalhado",
    "carregar_nomes_chefes_catalogo",
    "carregar_nomes_monstros_catalogo",
    "classificar_categoria_combate",
    "classificar_tipo_combate",
    "deduzir_vencedor_por_eliminacao",
    "descobrir_classe_magia",
    "eh_chefe_pvm",
    "eh_companheiro",
    "eh_invocacao",
    "eh_monstro",
    "eh_monstro_comum",
    "eh_monstro_ou_invocacao",
    "inferir_classes_por_eventos",
    "limpar_caches_detector",
    "normalizar_classe",
    "obter_info_calabouco_chefe",
    "resolver_classe_para_nome",
    "times_padrao_pvm",
]

MONSTERS_JSON_PATH = os.path.join(os.path.dirname(BOSSES_JSON_PATH), "wakfu_monsters_pt.json")

FAIXAS_MODULADAS_WAKFU = (
    20, 35, 50, 65, 80, 95, 110, 125,
    140, 155, 170, 185, 200, 215, 230, 245,
)

CLASSES_JOGAVEIS_WAKFU = frozenset({
    "Belefone",
    "Cra",
    "Ecaflip",
    "Eliotrope",
    "Eniripsa",
    "Enutrof",
    "Feca",
    "Huppermago",
    "Iop",
    "Ladino",
    "Osamodas",
    "Ouginak",
    "Pandawa",
    "Sacrier",
    "Sadida",
    "Sram",
    "Steamer",
    "Xelor",
    "Zobal",
})

CATEGORIA_PVM_RANKED = "pvm_ranked"
CATEGORIA_PVP = "pvp"
CATEGORIA_COMMON = "common"
CATEGORIAS_COMBATE = frozenset({
    CATEGORIA_PVM_RANKED,
    CATEGORIA_PVP,
    CATEGORIA_COMMON,
})

_CLASSES_JOGAVEIS_NORM = frozenset(c.casefold() for c in CLASSES_JOGAVEIS_WAKFU)


@lru_cache(maxsize=2048)
def _normalizar_texto(texto: object) -> str:
    bruto = str(texto or "").strip().casefold()
    if not bruto:
        return ""
    sem_acentos = "".join(
        ch for ch in unicodedata.normalize("NFD", bruto)
        if unicodedata.category(ch) != "Mn"
    )
    return " ".join(sem_acentos.split())


_MOBS_COMUNS_BUILTIN = frozenset(
    _normalizar_texto(m)
    for m in (
        "valili",
        "valili real",
        "valili agressivo",
        "porcolina",
        "kid porquito",
        "mímiko rúnico",
    )
)

_COMPANHEIROS_CONHECIDOS = frozenset(
    _normalizar_texto(c)
    for c in (
        "cavaleiro de astrub",
        "astrub knight",
        "chevalier d'astrub",
        "caballero de astrub",
        "lumino",
        "krosmoglob",
        "protoflex",
        "sombra",
        "shadow",
        "ombre",
        "skale",
        "hipólito",
        "hippolytus",
        "beelzebug",
        "pandalida",
        "pandora",
        "archiduk",
        "fraktal",
        "bworko",
        "trevor",
        "massacre",
        "gottfried",
        "chama",
        "flamme",
        "virgílio",
        "virgile",
        "krobax",
        "mallefisk",
        "ekrin",
        "cavaleiro nuvem",
        "cloud knight",
        "cavaleiro gota",
        "drop knight",
        "cavaleiro folha",
        "leaf knight",
        "cavaleiro chama",
        "flame knight",
        "cavaleiro trevas",
        "darkness knight",
    )
)

_CLASSES_NAO_JOGAVEIS = frozenset({
    "",
    "unknown",
    "mob",
    "chefe",
    "boss",
    "invocacao",
    "invocação",
    "npc",
    "sistema",
})

_TIPOS_HOSTIS_PVM = frozenset({
    "dano",
    "armadura_quebrada",
    "pa_pm_perdido",
    "res_removida",
})

_TIPOS_SUPORTE_PVM = frozenset({
    "cura",
    "armadura",
    "pa_pm_concedido",
})

_PADROES_CLASSES_CANONICAS = (
    (re.compile(r"\bbelefone\b"), "Belefone"),
    (re.compile(r"\beliotrop(?:e)?\b"), "Eliotrope"),
    (re.compile(r"\bouginak\b|\bkilorf\b"), "Ouginak"),
    (re.compile(r"\bladino\b|\broublard\b"), "Ladino"),
    (re.compile(r"\bsacri(?:er|eur)\b"), "Sacrier"),
    (re.compile(r"\bhuppermag(?:o|e)\b"), "Huppermago"),
    (re.compile(r"\bsteamer\b|\bfoggernaut\b"), "Steamer"),
    (re.compile(r"\bzobal\b|\bmasqueraider\b"), "Zobal"),
    (re.compile(r"\bfeca\b"), "Feca"),
    (re.compile(r"\bosamodas\b"), "Osamodas"),
    (re.compile(r"\benutrof\b"), "Enutrof"),
    (re.compile(r"\bsram\b"), "Sram"),
    (re.compile(r"\bxelor\b"), "Xelor"),
    (re.compile(r"\becaflip\b"), "Ecaflip"),
    (re.compile(r"\beniripsa\b"), "Eniripsa"),
    (re.compile(r"\biop\b"), "Iop"),
    (re.compile(r"\bcra\b"), "Cra"),
    (re.compile(r"\bsadida\b"), "Sadida"),
    (re.compile(r"\bpandawa\b"), "Pandawa"),
)

_TITULOS_CHEFE_SUBSTR = (
    ", o ",
    ", a ",
    ", os ",
    ", as ",
    ", the ",
    ", le ",
    ", la ",
    ", l'",
    ", el ",
)

_ENTIDADES_IGNORADAS_NORM = frozenset(_normalizar_texto(e) for e in ENTIDADES_PVM_IGNORADAS if e)
_CHEFES_CONHECIDOS_NORM = frozenset(_normalizar_texto(c) for c in CHEFES_PVM_CONHECIDOS if c)
_MONSTROS_CONHECIDOS_NORM = frozenset(_normalizar_texto(m) for m in MONSTROS_CONHECIDOS if m)
_MONSTROS_SUBSTRINGS_NORM = tuple(_normalizar_texto(s) for s in MONSTROS_SUBSTRINGS if s)
_INVOCACOES_CONHECIDAS_NORM = frozenset(_normalizar_texto(i) for i in INVOCACOES_CONHECIDAS if i)
_INVOCACOES_SUBSTRINGS_NORM = tuple(_normalizar_texto(s) for s in INVOCACOES_SUBSTRINGS if s)


# ---------------------------------------------------------------------------
# Catálogos e Níveis Modulados
# ---------------------------------------------------------------------------

def calcular_faixa_modulada_por_nivel(nivel_texto: str) -> Optional[int]:
    """
    Converte o texto de nível do chefe (ex: 'Nív. 53 - 58' ou 'Nív. 203 - 208')
    na faixa modulada competitiva oficial do calabouço no Wakfu.
    """
    if not nivel_texto:
        return None
    numeros = [int(n) for n in re.findall(r"\d+", str(nivel_texto))]
    if not numeros:
        return None
    nivel_min = min(numeros)
    nivel_base_dg = max(20, nivel_min - 3)
    for faixa in FAIXAS_MODULADAS_WAKFU:
        if faixa >= nivel_base_dg:
            return faixa
    return FAIXAS_MODULADAS_WAKFU[-1]


@lru_cache(maxsize=1)
def carregar_catalogo_ankama() -> Dict[str, dict]:
    if not os.path.exists(CATALOG_JSON_PATH):
        return {}
    try:
        with open(CATALOG_JSON_PATH, "r", encoding="utf-8") as f:
            dados = json.load(f)
        return dados if isinstance(dados, dict) else {}
    except Exception:
        return {}


@lru_cache(maxsize=1)
def _carregar_catalogo_ankama_normalizado() -> Dict[str, dict]:
    return {
        _normalizar_texto(chave): valor
        for chave, valor in carregar_catalogo_ankama().items()
        if isinstance(valor, dict) and _normalizar_texto(chave)
    }


@lru_cache(maxsize=1)
def _carregar_feiticos_base_normalizado() -> Dict[str, str]:
    return {
        _normalizar_texto(chave): valor
        for chave, valor in FEITICOS_BASE.items()
        if _normalizar_texto(chave)
    }


@lru_cache(maxsize=4)
def _carregar_catalogo_chefes_por_caminho(caminho: str) -> Dict[str, dict]:
    if not os.path.exists(caminho):
        return {}

    with open(caminho, "r", encoding="utf-8") as f:
        catalogo = json.load(f)

    if not isinstance(catalogo, list):
        raise ValueError(f"Catálogo de chefes inválido: {caminho}")

    detalhes: Dict[str, dict] = {}
    for registro in catalogo:
        if not isinstance(registro, dict) or not isinstance(registro.get("name"), str):
            raise ValueError(f"Registro inválido no catálogo de chefes: {caminho}")
        nome_orig = registro["name"].strip()
        nome_key = _normalizar_texto(nome_orig)
        if not nome_key:
            continue
        familia = str(registro.get("family") or "").strip() or None
        faixa_canonica = (
            obter_faixa_modulada_chefe(nome_orig)
            if callable(obter_faixa_modulada_chefe)
            else None
        )
        faixa_modulada = faixa_canonica or calcular_faixa_modulada_por_nivel(str(registro.get("level") or ""))
        detalhes[nome_key] = {
            "boss_name": nome_orig,
            "dungeon_name": familia,
            "expected_modulated_level": faixa_modulada,
        }
    return detalhes


def carregar_catalogo_chefes_detalhado() -> Dict[str, dict]:
    return _carregar_catalogo_chefes_por_caminho(BOSSES_JSON_PATH)


def carregar_nomes_chefes_catalogo() -> frozenset:
    return frozenset(carregar_catalogo_chefes_detalhado().keys())


@lru_cache(maxsize=1)
def carregar_nomes_monstros_catalogo() -> frozenset:
    if not os.path.exists(MONSTERS_JSON_PATH):
        return frozenset()

    try:
        with open(MONSTERS_JSON_PATH, "r", encoding="utf-8") as f:
            catalogo = json.load(f)
    except Exception:
        return frozenset()

    if not isinstance(catalogo, list):
        return frozenset()

    nomes = set()
    for registro in catalogo:
        if isinstance(registro, dict) and isinstance(registro.get("name"), str):
            nome = _normalizar_texto(registro["name"])
            if nome:
                nomes.add(nome)
    return frozenset(nomes)


@lru_cache(maxsize=512)
def obter_info_calabouco_chefe(nome_chefe: str) -> Optional[dict]:
    """Retorna metadados do calabouço e faixa modulada oficial do chefe."""
    if not nome_chefe:
        return None

    if callable(buscar_chefe_catalogo):
        meta = buscar_chefe_catalogo(nome_chefe)
        if meta and meta.get("content_type") != "ignored":
            pai = meta.get("parent_boss")
            meta_ref = buscar_chefe_catalogo(pai) if pai else meta
            meta_ref = meta_ref or meta
            faixa_canonica = (
                obter_faixa_modulada_chefe(meta_ref["name"])
                if callable(obter_faixa_modulada_chefe)
                else None
            )
            faixa = (
                faixa_canonica
                or meta_ref.get("modulated_level")
                or calcular_faixa_modulada_por_nivel(str(meta_ref.get("level") or ""))
            )
            return {
                "boss_name": meta_ref["name"],
                "dungeon_name": meta_ref.get("dungeon_name"),
                "expected_modulated_level": faixa,
                "content_type": meta_ref.get("content_type"),
            }

    nome_norm = _normalizar_texto(nome_chefe)
    if not nome_norm:
        return None

    catalogo = carregar_catalogo_chefes_detalhado()
    if nome_norm in catalogo:
        return catalogo[nome_norm]

    for key, info in catalogo.items():
        if len(key) >= 5 and (
            re.search(rf"\b{re.escape(key)}\b", nome_norm)
            or re.search(rf"\b{re.escape(nome_norm)}\b", key)
        ):
            return info
    return None


# ---------------------------------------------------------------------------
# Normalização e Descoberta de Classes Jogáveis
# ---------------------------------------------------------------------------

def normalizar_classe(classe: str) -> str:
    nome = (classe or "Desconhecida").strip()
    if not nome:
        return "Desconhecida"
    texto_norm = _normalizar_texto(nome)
    for padrao, canonica in _PADROES_CLASSES_CANONICAS:
        if padrao.search(texto_norm):
            return canonica
    return nome


def descobrir_classe_magia(nome_magia: str) -> Optional[str]:
    magia_norm = _normalizar_texto(nome_magia)
    if not magia_norm:
        return None

    catalogo = _carregar_catalogo_ankama_normalizado()
    info = catalogo.get(magia_norm)
    if info and info.get("classe") and info["classe"] != "Desconhecida":
        classe_norm = normalizar_classe(info["classe"])
        if classe_norm != "Desconhecida":
            return classe_norm

    classe_base = _carregar_feiticos_base_normalizado().get(magia_norm)
    return normalizar_classe(classe_base) if classe_base else None


def inferir_classes_por_eventos(classes_participantes: Dict[str, str], eventos: Iterable[dict]) -> Dict[str, str]:
    classes: Dict[str, str] = {}
    pendentes_por_norm: Dict[str, str] = {}

    for nome, classe in classes_participantes.items():
        if _eh_entidade_pvm_inimiga(nome):
            classes[nome] = "Desconhecida"
        else:
            classe_norm = normalizar_classe(str(classe or "Desconhecida"))
            classes[nome] = classe_norm
            if classe_norm == "Desconhecida":
                pendentes_por_norm[_normalizar_texto(nome)] = nome

    if not pendentes_por_norm or not eventos:
        return classes

    votos_por_jogador: Dict[str, Counter[str]] = {}
    for evento in eventos:
        atacante_raw = str(evento.get("Atacante") or "").strip()
        if not atacante_raw:
            continue
        nome_alvo = pendentes_por_norm.get(_normalizar_texto(atacante_raw))
        if not nome_alvo or classes.get(nome_alvo) != "Desconhecida":
            continue

        magia = str(evento.get("Magia") or "").strip()
        classe = descobrir_classe_magia(magia)
        if classe and classe != "Desconhecida":
            votos_por_jogador.setdefault(nome_alvo, Counter())[normalizar_classe(classe)] += 1

    for nome_jogador, contagem in votos_por_jogador.items():
        if contagem:
            classes[nome_jogador] = contagem.most_common(1)[0][0]

    return classes


def resolver_classe_para_nome(
    nome_personagem: str,
    classe_atual: str = "Desconhecida",
    mapa_personagens: Optional[Dict[str, str]] = None,
) -> str:
    classe_normalizada = normalizar_classe(classe_atual)
    if classe_normalizada != "Desconhecida":
        return classe_normalizada

    if mapa_personagens:
        nome_norm = _normalizar_texto(nome_personagem)
        for k, v in mapa_personagens.items():
            if _normalizar_texto(k) == nome_norm:
                return normalizar_classe(v)

    return "Desconhecida"


# ---------------------------------------------------------------------------
# Classificação de Entidades (Companheiros, Chefes, Monstros e Invocações)
# ---------------------------------------------------------------------------

def eh_companheiro(nome: str) -> bool:
    return _normalizar_texto(nome) in _COMPANHEIROS_CONHECIDOS


def _eh_invocacao_estatica(nome_norm: str) -> bool:
    if not nome_norm:
        return False
    if nome_norm in _INVOCACOES_CONHECIDAS_NORM:
        return True
    return any(p in nome_norm for p in _INVOCACOES_SUBSTRINGS_NORM)


def _corresponde_catalogo_monstro(nome_norm: str) -> bool:
    if not nome_norm:
        return False
    if (
        nome_norm in _MONSTROS_CONHECIDOS_NORM
        or nome_norm in _MOBS_COMUNS_BUILTIN
        or nome_norm in carregar_nomes_monstros_catalogo()
    ):
        return True
    return any(substr in nome_norm for substr in _MONSTROS_SUBSTRINGS_NORM)


def eh_invocacao(nome: str, donos_invocacoes: Dict[str, str]) -> bool:
    if nome in donos_invocacoes:
        return True
    return _eh_invocacao_estatica(_normalizar_texto(nome))


def eh_monstro(nome: str, donos_monstros: Dict[str, str]) -> bool:
    if nome in donos_monstros:
        return True
    if eh_companheiro(nome):
        return False
    return _corresponde_catalogo_monstro(_normalizar_texto(nome))


@lru_cache(maxsize=512)
def eh_chefe_pvm(nome: str) -> bool:
    nome_norm = _normalizar_texto(nome)
    if not nome_norm or nome_norm in _ENTIDADES_IGNORADAS_NORM or eh_companheiro(nome):
        return False

    if callable(buscar_chefe_catalogo):
        meta = buscar_chefe_catalogo(nome)
        if meta is not None:
            return meta.get("content_type") != "ignored"

    if nome_norm in _CHEFES_CONHECIDOS_NORM or nome_norm in carregar_nomes_chefes_catalogo():
        return True
    if "missiz frizz" in nome_norm or "miss frizz" in nome_norm:
        return True
    padded = f" {nome_norm}"
    return any(titulo in padded for titulo in _TITULOS_CHEFE_SUBSTR)


@lru_cache(maxsize=512)
def eh_monstro_comum(nome: str) -> bool:
    nome_norm = _normalizar_texto(nome)
    if not nome_norm or eh_companheiro(nome):
        return False

    if callable(buscar_chefe_catalogo):
        meta = buscar_chefe_catalogo(nome)
        if meta is not None:
            return meta.get("content_type") == "ignored"

    if nome_norm in _ENTIDADES_IGNORADAS_NORM:
        return True
    if eh_chefe_pvm(nome):
        return False
    return _corresponde_catalogo_monstro(nome_norm)


@lru_cache(maxsize=512)
def _eh_monstro_ou_invocacao_estatico(nome: str) -> bool:
    if eh_chefe_pvm(nome) or eh_companheiro(nome):
        return False
    nome_norm = _normalizar_texto(nome)
    if not nome_norm:
        return False
    return _corresponde_catalogo_monstro(nome_norm) or _eh_invocacao_estatica(nome_norm)


def eh_monstro_ou_invocacao(nome: str, donos_invocacoes: Optional[Dict[str, str]] = None) -> bool:
    if donos_invocacoes and nome in donos_invocacoes:
        return True
    return _eh_monstro_ou_invocacao_estatico(nome)


def _eh_entidade_pvm_inimiga(nome: str) -> bool:
    return eh_chefe_pvm(nome) or _eh_monstro_ou_invocacao_estatico(nome) or eh_monstro_comum(nome)


def _possui_classe_jogavel(classe: Optional[str]) -> bool:
    classe_norm = normalizar_classe(str(classe or "")).strip().casefold()
    return classe_norm in _CLASSES_JOGAVEIS_NORM


# ---------------------------------------------------------------------------
# Formação de Equipes, Vencedor e Classificação do Combate
# ---------------------------------------------------------------------------

def times_padrao_pvm(
    participantes: List[str],
    classes: Optional[Dict[str, str]] = None,
    eventos: Optional[Iterable[dict]] = None,
) -> Dict[str, str]:
    """
    Em PvM, mantém no Azul apenas jogadores, companheiros ou aliados comprovados (máx. 6)
    e envia automaticamente todos os chefes e mobs não-jogadores para o Vermelho.
    """
    classes_map = classes or {}
    aliados: List[str] = []
    candidatos_desconhecidos: List[str] = []

    for nome in participantes:
        if len(aliados) >= MAX_PLAYERS_PER_TEAM:
            break
        if eh_chefe_pvm(nome):
            continue

        classe_bruta = classes_map.get(nome)
        # Jogadores com classe reconhecida têm prioridade sobre heurísticas de substring de mobs
        if _possui_classe_jogavel(classe_bruta):
            aliados.append(nome)
            continue
        if _eh_entidade_pvm_inimiga(nome):
            continue
        if eh_companheiro(nome):
            aliados.append(nome)
            continue

        classe_norm = str(classe_bruta or "").strip().casefold()
        if classe_norm == "desconhecida" or (classes is None and not classe_norm):
            candidatos_desconhecidos.append(nome)
        elif classe_norm not in _CLASSES_NAO_JOGAVEIS:
            aliados.append(nome)

    eventos_lista = list(eventos) if eventos else []

    # Jogadores humanos que não lançaram feitiços de classe (classe == "Desconhecida")
    # entram no Azul desde que não tenham interagido hostilmente com aliados já confirmados
    if candidatos_desconhecidos and len(aliados) < MAX_PLAYERS_PER_TEAM:
        aliados_set = set(aliados)
        for nome in candidatos_desconhecidos:
            if len(aliados) >= MAX_PLAYERS_PER_TEAM:
                break
            if nome in aliados_set:
                continue
            hostil_a_aliado = any(
                str(ev.get("Tipo") or "").casefold() in _TIPOS_HOSTIS_PVM
                and (
                    (str(ev.get("Atacante") or "") == nome and str(ev.get("Alvo") or "") in aliados_set)
                    or (str(ev.get("Atacante") or "") in aliados_set and str(ev.get("Alvo") or "") == nome)
                )
                for ev in eventos_lista
            )
            if not hostil_a_aliado:
                aliados.append(nome)
                aliados_set.add(nome)

    # NPCs aliados ou invocações de suporte que curam/protegem o time Azul sem atacá-lo
    if aliados and len(aliados) < MAX_PLAYERS_PER_TEAM and eventos_lista:
        aliados_set = set(aliados)
        for nome in participantes:
            if len(aliados) >= MAX_PLAYERS_PER_TEAM:
                break
            if nome in aliados_set or eh_chefe_pvm(nome):
                continue
            if _normalizar_texto(nome) in _ENTIDADES_IGNORADAS_NORM:
                continue

            recebeu_ou_deu_suporte = False
            atacou_aliado = False
            for ev in eventos_lista:
                tipo = str(ev.get("Tipo") or "").casefold()
                ator = str(ev.get("Atacante") or "")
                alvo = str(ev.get("Alvo") or "")
                interage_com_aliado = (ator == nome and alvo in aliados_set) or (ator in aliados_set and alvo == nome)
                if not interage_com_aliado:
                    continue
                if tipo in _TIPOS_HOSTIS_PVM:
                    atacou_aliado = True
                    break
                if ator != alvo and tipo in _TIPOS_SUPORTE_PVM:
                    recebeu_ou_deu_suporte = True

            if recebeu_ou_deu_suporte and not atacou_aliado:
                aliados.append(nome)
                aliados_set.add(nome)

    aliados_finais = set(aliados)
    return {
        nome: ("Azul" if nome in aliados_finais else "Vermelho")
        for nome in participantes
    }


def deduzir_vencedor_por_eliminacao(
    participantes: List[str],
    times: Dict[str, str],
    knockouts,
    winner_atual: Optional[str] = None,
) -> Optional[str]:
    """Confirma vitória quando 100% de uma equipe (ou todos os chefes PvM) sofreu K.O."""
    if winner_atual in {"Azul", "Vermelho"}:
        return winner_atual
    if not knockouts:
        return winner_atual

    nocauteados = set(knockouts.keys()) if isinstance(knockouts, dict) else set(knockouts)
    if not nocauteados:
        return winner_atual

    azuis = [p for p in participantes if times.get(p) == "Azul"]
    vermelhos = [p for p in participantes if times.get(p) == "Vermelho"]
    if not azuis or not vermelhos:
        return winner_atual

    azuis_mortos = all(p in nocauteados for p in azuis)
    vermelhos_mortos = all(p in nocauteados for p in vermelhos)

    if vermelhos_mortos and not azuis_mortos:
        return "Azul"
    if azuis_mortos and not vermelhos_mortos:
        return "Vermelho"

    # Em PvM, chefes sempre ficam no Vermelho; se todos os chefes da sala caíram, o Azul venceu
    chefes_vermelhos = [p for p in vermelhos if eh_chefe_pvm(p)]
    if chefes_vermelhos and not azuis_mortos and all(p in nocauteados for p in chefes_vermelhos):
        return "Azul"

    return winner_atual


def classificar_tipo_combate(classes_participantes: Dict[str, str], modo: Optional[str] = None) -> str:
    participantes = {
        p: cls for p, cls in classes_participantes.items()
        if p
        and str(p).strip().casefold() != "sistema"
        and str(cls or "").strip().casefold() != "sistema"
    }
    if len(participantes) < 2:
        return "Ignorado"

    # 1. Chefes, monstros comuns, invocações ou companheiros têm prioridade sobre o modo salvo
    if any(eh_chefe_pvm(p) or eh_companheiro(p) for p in participantes):
        return "PvM"

    entidades_pvm = {
        p for p, cls in participantes.items()
        if not _possui_classe_jogavel(cls) and _eh_entidade_pvm_inimiga(p)
    }
    if entidades_pvm:
        return "PvM"

    modo_normalizado = (modo or "").strip().lower()
    if modo_normalizado == "pvp":
        return "PvP"
    if modo_normalizado == "pvm":
        return "PvM"

    # 2. Sem entidades PvM detectadas: diferencia PvP de PvM contra monstros não catalogados
    jogadores_confirmados = [p for p, cls in participantes.items() if _possui_classe_jogavel(cls)]
    if len(jogadores_confirmados) >= 2:
        return "PvP"

    classes_conhecidas = {
        normalizar_classe(cls)
        for cls in participantes.values()
        if cls and normalizar_classe(cls) != "Desconhecida"
    }
    return "PvP" if len(classes_conhecidas) >= 2 else "PvM"


def classificar_categoria_combate(
    classes_participantes: Dict[str, str],
    modo: Optional[str] = None,
    *,
    is_ranked_pvm: Optional[bool] = None,
    stasis_level: Optional[int] = None,
    content_type: Optional[str] = None,
    df_eventos=None,
    nocautes_json: Optional[object] = None,
    dungeon_name: Optional[str] = None,
    chest_count: int = 0,
    dungeon_token_count: int = 0,
) -> str:
    """
    Classifica deterministicamente todo combate em uma das três categorias:
    - 'pvm_ranked': Chefe/sala elegível de calabouço em modulação competitiva (Estase 2 a 10).
    - 'pvp': Combate entre jogadores com classes válidas.
    - 'common': Salas comuns de DG, monstros de mundo aberto, missões ignoradas ou Estase 1.
    """
    tipo = classificar_tipo_combate(classes_participantes, modo)
    if tipo == "PvP":
        return CATEGORIA_PVP

    if tipo == "Ignorado":
        return CATEGORIA_COMMON

    if str(content_type or "").strip().casefold() == "ignored":
        return CATEGORIA_COMMON

    if stasis_level is not None:
        try:
            stasis_int = int(stasis_level)
            if stasis_int < 2 or stasis_int > 10:
                return CATEGORIA_COMMON
        except (TypeError, ValueError):
            return CATEGORIA_COMMON

    if is_ranked_pvm is True:
        return CATEGORIA_PVM_RANKED

    if is_ranked_pvm is False:
        return CATEGORIA_COMMON

    if df_eventos is not None:
        try:
            from services.stasis_detector import avaliar_combate_estase

            res = avaliar_combate_estase(
                modo="PvM",
                df_eventos=df_eventos,
                nocautes_json=nocautes_json,
                dungeon_name=dungeon_name,
                chest_count=int(chest_count or 0),
                dungeon_token_count=int(dungeon_token_count or 0),
            )
            if (
                res.accepted
                and str(res.content_type or "").casefold() != "ignored"
                and (res.stasis_level is None or 2 <= int(res.stasis_level) <= 10)
                and (int(chest_count or 0) > 0 or (res.stasis_level is not None and int(res.stasis_level) >= 2))
            ):
                return CATEGORIA_PVM_RANKED
        except Exception:
            pass

    return CATEGORIA_COMMON


def _limpar_caches_chefes() -> None:
    _carregar_catalogo_chefes_por_caminho.cache_clear()
    obter_info_calabouco_chefe.cache_clear()
    eh_chefe_pvm.cache_clear()
    eh_monstro_comum.cache_clear()
    _eh_monstro_ou_invocacao_estatico.cache_clear()
    if callable(buscar_chefe_catalogo) and hasattr(buscar_chefe_catalogo, "cache_clear"):
        buscar_chefe_catalogo.cache_clear()


def limpar_caches_detector() -> None:
    """Invalida todos os caches internos de catálogos e classificação de entidades."""
    _normalizar_texto.cache_clear()
    carregar_catalogo_ankama.cache_clear()
    _carregar_catalogo_ankama_normalizado.cache_clear()
    _carregar_feiticos_base_normalizado.cache_clear()
    carregar_nomes_monstros_catalogo.cache_clear()
    _limpar_caches_chefes()


carregar_catalogo_chefes_detalhado.cache_clear = _limpar_caches_chefes  # type: ignore[attr-defined]
carregar_nomes_chefes_catalogo.cache_clear = _limpar_caches_chefes  # type: ignore[attr-defined]
