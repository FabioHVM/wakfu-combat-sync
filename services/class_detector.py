import json
import os
import re
import unicodedata
from functools import lru_cache
from typing import Dict, Optional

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
        eh_chefe_catalogado,
        obter_faixa_modulada_chefe,
    )
except Exception:
    buscar_chefe_catalogo = None  # type: ignore[assignment]
    eh_chefe_catalogado = None  # type: ignore[assignment]
    obter_faixa_modulada_chefe = None  # type: ignore[assignment]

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

_CLASSES_JOGAVEIS_NORM = frozenset(c.casefold() for c in CLASSES_JOGAVEIS_WAKFU)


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
    "desconhecida",
    "unknown",
    "mob",
    "chefe",
    "boss",
    "invocacao",
    "invocação",
    "npc",
    "sistema",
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
    if os.path.exists(CATALOG_JSON_PATH):
        with open(CATALOG_JSON_PATH, "r", encoding="utf-8") as f:
            return json.load(f)
    return {}


@lru_cache(maxsize=1)
def _carregar_catalogo_ankama_normalizado() -> Dict[str, dict]:
    return {
        _normalizar_texto(chave): valor
        for chave, valor in carregar_catalogo_ankama().items()
        if _normalizar_texto(chave)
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
            faixa = (
                obter_faixa_modulada_chefe(meta_ref["name"])
                if callable(obter_faixa_modulada_chefe)
                else meta_ref.get("modulated_level")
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
    sem_acento = (
        unicodedata.normalize("NFKD", nome)
        .encode("ascii", "ignore")
        .decode("ascii")
        .lower()
    )
    for padrao, canonica in _PADROES_CLASSES_CANONICAS:
        if padrao.search(sem_acento):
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


def inferir_classes_por_eventos(classes_participantes: Dict[str, str], eventos: list) -> Dict[str, str]:
    classes: Dict[str, str] = {}
    pendentes: set[str] = set()

    for nome, classe in classes_participantes.items():
        if _eh_entidade_pvm_inimiga(nome):
            classes[nome] = "Desconhecida"
        else:
            classe_norm = normalizar_classe(str(classe or "Desconhecida"))
            classes[nome] = classe_norm
            if classe_norm == "Desconhecida":
                pendentes.add(nome)

    if not pendentes or not eventos:
        return classes

    for evento in eventos:
        if not pendentes:
            break
        atacante = str(evento.get("Atacante") or "").strip()
        if atacante not in pendentes:
            continue
        magia = str(evento.get("Magia") or "").strip()
        classe = descobrir_classe_magia(magia)
        if classe and classe != "Desconhecida":
            classes[atacante] = normalizar_classe(classe)
            pendentes.discard(atacante)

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


def eh_invocacao(nome: str, donos_invocacoes: Dict[str, str]) -> bool:
    if nome in donos_invocacoes:
        return True
    nome_norm = _normalizar_texto(nome)
    if not nome_norm:
        return False
    if nome_norm in _INVOCACOES_CONHECIDAS_NORM:
        return True
    return any(p in nome_norm for p in _INVOCACOES_SUBSTRINGS_NORM)


def eh_monstro(nome: str, donos_monstros: Dict[str, str]) -> bool:
    if nome in donos_monstros:
        return True
    nome_norm = _normalizar_texto(nome)
    if not nome_norm:
        return False
    if (
        nome_norm in _MONSTROS_CONHECIDOS_NORM
        or nome_norm in _MOBS_COMUNS_BUILTIN
        or nome_norm in carregar_nomes_monstros_catalogo()
    ):
        return True
    return any(p in nome_norm for p in _MONSTROS_SUBSTRINGS_NORM)


@lru_cache(maxsize=512)
def eh_chefe_pvm(nome: str) -> bool:
    nome_norm = _normalizar_texto(nome)
    if not nome_norm or nome_norm in _ENTIDADES_IGNORADAS_NORM:
        return False

    if callable(buscar_chefe_catalogo):
        meta = buscar_chefe_catalogo(nome)
        if meta is not None:
            return meta.get("content_type") != "ignored"

    if nome_norm in _CHEFES_CONHECIDOS_NORM or nome_norm in carregar_nomes_chefes_catalogo():
        return True
    if "missiz frizz" in nome_norm or "miss frizz" in nome_norm:
        return True
    return ", o " in f" {nome_norm}" or ", a " in f" {nome_norm}"


@lru_cache(maxsize=512)
def eh_monstro_comum(nome: str) -> bool:
    nome_norm = _normalizar_texto(nome)
    if not nome_norm:
        return False
    if callable(buscar_chefe_catalogo):
        meta = buscar_chefe_catalogo(nome)
        if meta is not None:
            return meta.get("content_type") == "ignored"
    if eh_chefe_pvm(nome):
        return False
    if nome_norm in _ENTIDADES_IGNORADAS_NORM:
        return True
    if (
        nome_norm in _MONSTROS_CONHECIDOS_NORM
        or nome_norm in _MOBS_COMUNS_BUILTIN
        or nome_norm in carregar_nomes_monstros_catalogo()
    ):
        return True
    return any(substr in nome_norm for substr in _MONSTROS_SUBSTRINGS_NORM)


@lru_cache(maxsize=512)
def _eh_monstro_ou_invocacao_estatico(nome: str) -> bool:
    if eh_chefe_pvm(nome):
        return False
    nome_norm = _normalizar_texto(nome)
    if not nome_norm:
        return False
    if (
        nome_norm in _MONSTROS_CONHECIDOS_NORM
        or nome_norm in _MOBS_COMUNS_BUILTIN
        or nome_norm in carregar_nomes_monstros_catalogo()
    ):
        return True
    if eh_invocacao(nome, {}):
        return True
    return any(substr in nome_norm for substr in _MONSTROS_SUBSTRINGS_NORM)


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
    participantes: list,
    classes: Optional[Dict[str, str]] = None,
    eventos: Optional[list] = None,
) -> Dict[str, str]:
    """
    Em PvM, mantém no Azul apenas jogadores, companheiros ou aliados comprovados (máx. 6)
    e envia automaticamente todos os chefes e mobs não-jogadores para o Vermelho.
    """
    if classes is None:
        return {
            nome: ("Vermelho" if _eh_entidade_pvm_inimiga(nome) else "Azul")
            for nome in participantes
        }

    aliados: list[str] = []
    for nome in participantes:
        if len(aliados) >= MAX_PLAYERS_PER_TEAM:
            break
        if eh_chefe_pvm(nome):
            continue
        classe_bruta = classes.get(nome)
        # Jogadores com classe reconhecida têm prioridade sobre heurísticas de substring de mobs
        if _possui_classe_jogavel(classe_bruta):
            aliados.append(nome)
            continue
        if _eh_entidade_pvm_inimiga(nome):
            continue
        classe_norm = str(classe_bruta or "Desconhecida").strip().casefold()
        if classe_norm not in _CLASSES_NAO_JOGAVEIS or eh_companheiro(nome):
            aliados.append(nome)

    if aliados and len(aliados) < MAX_PLAYERS_PER_TEAM and eventos:
        aliados_set = set(aliados)
        for nome in participantes:
            if len(aliados) >= MAX_PLAYERS_PER_TEAM:
                break
            if nome in aliados_set or _eh_entidade_pvm_inimiga(nome):
                continue
            recebeu_ou_deu_suporte = False
            atacou_aliado = False
            for ev in eventos:
                tipo = str(ev.get("Tipo") or "").casefold()
                ator = str(ev.get("Atacante") or "")
                alvo = str(ev.get("Alvo") or "")
                if tipo == "dano" and (
                    (ator == nome and alvo in aliados_set)
                    or (ator in aliados_set and alvo == nome)
                ):
                    atacou_aliado = True
                    break
                if tipo in {"cura", "armadura", "pa_pm_concedido"} and (
                    (ator == nome and alvo in aliados_set)
                    or (ator in aliados_set and alvo == nome)
                ):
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
    participantes: list,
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
        if p != "Sistema" and cls != "Sistema"
    }
    if len(participantes) < 2:
        return "PvM"

    # 1. Chefes catalogados têm prioridade (mesmo acompanhados de trash mobs na sala)
    if any(eh_chefe_pvm(p) for p in participantes):
        return "PvM"

    # 2. Lutas apenas contra monstros comuns ou entidades PvM ignoradas (ex: Lágrima de Ogrest)
    if any(
        not _possui_classe_jogavel(cls) and eh_monstro_comum(p)
        for p, cls in participantes.items()
    ):
        return "Ignorado"

    modo_normalizado = (modo or "").strip().lower()
    if modo_normalizado == "pvp":
        return "PvP"
    if modo_normalizado == "pvm":
        return "PvM"

    entidades_pvm = {
        p for p, cls in participantes.items()
        if not _possui_classe_jogavel(cls) and _eh_monstro_ou_invocacao_estatico(p)
    }
    humanos = {p: cls for p, cls in participantes.items() if p not in entidades_pvm}
    classes_conhecidas = {
        cls for cls in humanos.values()
        if cls and cls != "Desconhecida"
    }

    if entidades_pvm:
        return "PvM"

    if len(humanos) == 2:
        return "PvP" if len(classes_conhecidas) >= 1 else "PvM"

    return "PvP" if len(classes_conhecidas) >= 2 else "PvM"


def limpar_caches_detector() -> None:
    """Invalida todos os caches internos de catálogos e classificação de entidades."""
    carregar_catalogo_ankama.cache_clear()
    _carregar_catalogo_ankama_normalizado.cache_clear()
    _carregar_feiticos_base_normalizado.cache_clear()
    _carregar_catalogo_chefes_por_caminho.cache_clear()
    carregar_nomes_monstros_catalogo.cache_clear()
    obter_info_calabouco_chefe.cache_clear()
    eh_chefe_pvm.cache_clear()
    eh_monstro_comum.cache_clear()
    _eh_monstro_ou_invocacao_estatico.cache_clear()


def _limpar_caches_chefes() -> None:
    _carregar_catalogo_chefes_por_caminho.cache_clear()
    obter_info_calabouco_chefe.cache_clear()
    eh_chefe_pvm.cache_clear()
    eh_monstro_comum.cache_clear()
    _eh_monstro_ou_invocacao_estatico.cache_clear()


carregar_catalogo_chefes_detalhado.cache_clear = _limpar_caches_chefes  # type: ignore[attr-defined]
carregar_nomes_chefes_catalogo.cache_clear = _limpar_caches_chefes  # type: ignore[attr-defined]