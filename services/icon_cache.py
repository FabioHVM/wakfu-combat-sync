import base64
import json
import os
import re
import unicodedata
from functools import lru_cache
from typing import Dict, Optional

from config.constants import CATALOG_JSON_PATH, CSS_DIR, ICONS_DIR

ROOT_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA_DIR = os.path.join(ROOT_DIR, "data")
SPELLS_DIR = os.path.join(ROOT_DIR, "assets", "spells")
MOBS_DIR = os.path.join(ROOT_DIR, "assets", "mobs")
MONSTERS_JSON_PATH = os.path.join(DATA_DIR, "wakfu_monsters_pt.json")
BOSSES_JSON_PATH = os.path.join(DATA_DIR, "wakfu_bosses_pt.json")

_EXTENSOES_IMAGEM = {".png", ".jpg", ".jpeg", ".webp"}
_ROTULOS_NAO_CLASSE = {
    "",
    "desconhecida",
    "monstro",
    "chefe",
    "boss",
    "companheiro",
    "invocacao",
    "invocação",
}


def _normalizar_chave_texto(texto: str) -> str:
    sem_acento = unicodedata.normalize("NFKD", texto or "").encode("ascii", "ignore").decode("ascii")
    return re.sub(r"\s+", " ", sem_acento).strip().casefold()


def _slugify_magia(texto: str) -> str:
    sem_acento = unicodedata.normalize("NFKD", texto or "").encode("ascii", "ignore").decode("ascii")
    return re.sub(r"[^a-zA-Z0-9]+", "_", sem_acento.strip().lower()).strip("_")


def _chave_compacta(texto: str) -> str:
    sem_acento = unicodedata.normalize("NFKD", texto or "").encode("ascii", "ignore").decode("ascii")
    return re.sub(r"[^a-z0-9]+", "", sem_acento.casefold())


def _remover_ids_nome_arquivo(nome_sem_ext: str) -> str:
    limpo = re.sub(r"^(?:mob[_-]?)?\d+[\s._-]+", "", nome_sem_ext.strip(), flags=re.IGNORECASE)
    limpo = re.sub(r"[\s._-]+\d+$", "", limpo)
    return limpo.strip()


def _registrar_chaves_mob(indice: Dict[str, str], rotulo: str, caminho: str) -> None:
    if not rotulo or not caminho:
        return
    for chave in (
        rotulo.strip().casefold(),
        _normalizar_chave_texto(rotulo),
        _slugify_magia(rotulo),
        _chave_compacta(rotulo),
    ):
        if chave and chave not in indice:
            indice[chave] = caminho


def _arquivo_valido(caminho: str) -> bool:
    return bool(caminho and os.path.isfile(caminho) and os.path.getsize(caminho) > 0)


def _arquivo_para_data_uri(caminho: str) -> Optional[str]:
    if not _arquivo_valido(caminho):
        return None
    ext = os.path.splitext(caminho)[1].lower()
    mime_map = {
        ".png": "image/png",
        ".jpg": "image/jpeg",
        ".jpeg": "image/jpeg",
        ".webp": "image/webp",
    }
    mime = mime_map.get(ext, "image/png")
    with open(caminho, "rb") as img_file:
        b64 = base64.b64encode(img_file.read()).decode("ascii")
    return f"data:{mime};base64,{b64}"


@lru_cache(maxsize=1)
def _indice_catalogo_magias() -> dict:
    if not os.path.exists(CATALOG_JSON_PATH):
        return {}
    try:
        with open(CATALOG_JSON_PATH, "r", encoding="utf-8") as f:
            dados = json.load(f)
    except Exception:
        return {}
    if not isinstance(dados, dict):
        return {}

    indice = {}
    for nome, info in dados.items():
        if not isinstance(info, dict):
            continue
        indice[nome.strip().casefold()] = info
        indice[_normalizar_chave_texto(nome)] = info
    return indice


@lru_cache(maxsize=1)
def _indice_icones_mobs() -> Dict[str, str]:
    """Indexa imagens de monstros e chefes cruzando assets/mobs com os catálogos JSON."""
    candidatos_dir = [
        MOBS_DIR,
        os.path.join(ICONS_DIR, "mobs"),
        os.path.join(os.path.dirname(ICONS_DIR), "mobs"),
        os.path.abspath(os.path.join("assets", "mobs")),
    ]
    diretorios = []
    for pasta in candidatos_dir:
        if pasta and os.path.isdir(pasta) and pasta not in diretorios:
            diretorios.append(pasta)

    indice: Dict[str, str] = {}
    mapa_por_id: Dict[str, str] = {}

    for pasta_base in diretorios:
        for raiz, _, arquivos in os.walk(pasta_base):
            for arquivo in sorted(arquivos):
                caminho = os.path.join(raiz, arquivo)
                nome_sem_ext, ext = os.path.splitext(arquivo)
                if ext.lower() not in _EXTENSOES_IMAGEM or not _arquivo_valido(caminho):
                    continue

                stem = nome_sem_ext.strip()
                if stem.isdigit():
                    mapa_por_id.setdefault(stem, caminho)
                else:
                    _registrar_chaves_mob(indice, stem, caminho)
                    sem_ids = _remover_ids_nome_arquivo(stem)
                    if sem_ids and sem_ids != stem:
                        _registrar_chaves_mob(indice, sem_ids, caminho)

    for caminho_catalogo in (BOSSES_JSON_PATH, MONSTERS_JSON_PATH):
        if not os.path.isfile(caminho_catalogo):
            continue
        try:
            with open(caminho_catalogo, "r", encoding="utf-8") as f:
                registros = json.load(f)
        except Exception:
            continue

        if isinstance(registros, dict):
            registros = [
                {"name": k, **v} if isinstance(v, dict) else {"name": k, "image_path": str(v)}
                for k, v in registros.items()
            ]
        if not isinstance(registros, list):
            continue

        for item in registros:
            if not isinstance(item, dict):
                continue
            nome_mob = str(item.get("name") or item.get("nome") or "").strip()
            if not nome_mob:
                continue

            mob_id = str(item.get("id") or "").strip()
            img_rel = str(item.get("image_path") or item.get("icone_local") or "").strip()

            caminho_img = ""
            if img_rel:
                candidato = os.path.join(ROOT_DIR, img_rel.replace("/", os.sep))
                if _arquivo_valido(candidato):
                    caminho_img = candidato
            if not caminho_img and mob_id:
                caminho_img = mapa_por_id.get(mob_id, "")

            if caminho_img:
                _registrar_chaves_mob(indice, nome_mob, caminho_img)
                if mob_id:
                    indice.setdefault(mob_id, caminho_img)

    for mob_id, caminho_img in mapa_por_id.items():
        indice.setdefault(mob_id, caminho_img)

    return indice


@lru_cache(maxsize=16)
def ler_css(nome_arquivo: str) -> str:
    caminho = os.path.join(CSS_DIR, nome_arquivo)
    if os.path.exists(caminho):
        with open(caminho, "r", encoding="utf-8") as f:
            return f.read()
    return ""


@lru_cache(maxsize=512)
def obter_icone_mob_b64(nome_mob: str) -> Optional[str]:
    """Retorna o data URI da imagem do monstro/chefe em assets/mobs, se existir."""
    if not nome_mob or not str(nome_mob).strip():
        return None

    indice = _indice_icones_mobs()
    if not indice:
        return None

    bruto = str(nome_mob).strip()
    sem_parenteses = re.sub(r"\s*[\(\[].*?[\)\]]\s*$", "", bruto).strip()
    sem_sufixo_num = re.sub(r"[\s#_-]+\d+\s*$", "", sem_parenteses).strip()
    sem_subtitulo = re.split(r"\s+[-–—:]\s+", sem_sufixo_num, maxsplit=1)[0].strip()

    candidatos = []
    for cand in (bruto, sem_parenteses, sem_sufixo_num, sem_subtitulo):
        if cand and cand not in candidatos:
            candidatos.append(cand)

    for cand in candidatos:
        for chave in (
            cand.casefold(),
            _normalizar_chave_texto(cand),
            _slugify_magia(cand),
            _chave_compacta(cand),
        ):
            caminho = indice.get(chave)
            if caminho:
                data_uri = _arquivo_para_data_uri(caminho)
                if data_uri:
                    return data_uri

    compacto_alvo = _chave_compacta(sem_sufixo_num)
    if len(compacto_alvo) >= 5:
        for chave_idx, caminho in indice.items():
            if not chave_idx.isdigit() and len(chave_idx) >= 5 and (
                chave_idx.startswith(compacto_alvo) or compacto_alvo.startswith(chave_idx)
            ):
                data_uri = _arquivo_para_data_uri(caminho)
                if data_uri:
                    return data_uri

    return None


@lru_cache(maxsize=256)
def carregar_icone_local(classe_nome: str, nome_entidade: str = "") -> Optional[str]:
    alvo = str(classe_nome or "").lower().strip()

    if alvo not in _ROTULOS_NAO_CLASSE and os.path.exists(ICONS_DIR):
        aliases = {
            "eliotrope": ["eliotrope", "eliotrop"],
            "ouginak": ["ouginak", "kilorf"],
            "huppermage": ["huppermage", "hipermago"],
            "foggernaut": ["foggernaut", "steamer"],
            "masqueraider": ["masqueraider", "zobal"],
            "rogue": ["rogue", "ladino"],
        }
        nomes_validos = aliases.get(alvo, [alvo])

        for raiz, _, arquivos in os.walk(ICONS_DIR):
            if os.path.basename(raiz).lower() in ["magias", "mobs"]:
                continue
            for arquivo in arquivos:
                nome_sem_ext, ext = os.path.splitext(arquivo)
                if nome_sem_ext.lower() in nomes_validos and ext.lower() in _EXTENSOES_IMAGEM:
                    data_uri = _arquivo_para_data_uri(os.path.join(raiz, arquivo))
                    if data_uri:
                        return data_uri

    if nome_entidade:
        icone_mob = obter_icone_mob_b64(nome_entidade)
        if icone_mob:
            return icone_mob

    if alvo not in _ROTULOS_NAO_CLASSE:
        icone_mob_cls = obter_icone_mob_b64(classe_nome)
        if icone_mob_cls:
            return icone_mob_cls

    return None


@lru_cache(maxsize=1)
def obter_icone_neutro_b64() -> str:
    svg = (
        '<svg xmlns="http://www.w3.org/2000/svg" width="32" height="32" viewBox="0 0 32 32">'
        '<circle cx="16" cy="16" r="15" fill="#17212b" stroke="#718096" stroke-width="1.5"/>'
        '<path d="M16 7l7 3v5c0 5-3 8-7 10-4-2-7-5-7-10v-5z" fill="#9ba8b5"/>'
        '<path d="M13 14h6M16 11v9" stroke="#17212b" stroke-width="1.5" stroke-linecap="round"/>'
        '</svg>'
    )
    return f"data:image/svg+xml;base64,{base64.b64encode(svg.encode('utf-8')).decode('ascii')}"


@lru_cache(maxsize=512)
def obter_icone_magia_b64(nome_magia: str) -> Optional[str]:
    if not nome_magia:
        return None

    indice = _indice_catalogo_magias()
    info = indice.get(nome_magia.strip().casefold()) or indice.get(_normalizar_chave_texto(nome_magia))

    if info:
        icone_local = str(info.get("icone_local") or "").strip()
        if icone_local:
            candidato = os.path.join(ROOT_DIR, icone_local.replace("/", os.sep))
            data_uri = _arquivo_para_data_uri(candidato)
            if data_uri:
                return data_uri
            data_uri = _arquivo_para_data_uri(os.path.join(SPELLS_DIR, os.path.basename(icone_local)))
            if data_uri:
                return data_uri

        icone_url = str(info.get("icone_url") or "").strip()
        if icone_url:
            return icone_url

    slug = _slugify_magia(nome_magia)
    if slug and os.path.isdir(SPELLS_DIR):
        for arquivo in os.listdir(SPELLS_DIR):
            nome_sem_ext, _ = os.path.splitext(arquivo)
            if nome_sem_ext == slug or nome_sem_ext.endswith(f"_{slug}"):
                data_uri = _arquivo_para_data_uri(os.path.join(SPELLS_DIR, arquivo))
                if data_uri:
                    return data_uri

    return None
