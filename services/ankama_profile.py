import re
from typing import Dict, List, Tuple
from urllib.parse import quote
import requests

CLASSES_ANKAMA_HTML = {
    "feca", "osamodas", "enutrof", "sram", "xelor", "ecaflip", "eniripsa",
    "iop", "cra", "sadida", "sacrier", "sacrieur", "pandawa", "rogue", "roublard",
    "ladino", "masqueraider", "zobal", "foggernaut", "steamer", "eliotrope",
    "huppermage", "huppermago", "ouginak", "kilorf"
}

TRADUCAO_CLASSES = {
    "feca": "Feca", "osamodas": "Osamodas", "enutrof": "Enutrof", "sram": "Sram",
    "xelor": "Xelor", "ecaflip": "Ecaflip", "eniripsa": "Eniripsa", "iop": "Iop",
    "cra": "Cra", "sadida": "Sadida", "sacrier": "Sacrier", "sacrieur": "Sacrier",
    "pandawa": "Pandawa", "rogue": "Ladino", "roublard": "Ladino", "ladino": "Ladino",
    "masqueraider": "Zobal", "zobal": "Zobal", "foggernaut": "Steamer", "steamer": "Steamer",
    "eliotrope": "Eliotrope", "huppermage": "Huppermago", "huppermago": "Huppermago",
    "ouginak": "Kilorf", "kilorf": "Kilorf"
}


def formatar_ankama_tag(tag: str) -> Tuple[str, str]:
    limpa = (tag or "").strip()
    if "#" not in limpa:
        return limpa, ""
    nome, numero = limpa.split("#", 1)
    nome, numero = nome.strip(), numero.strip()
    if not nome or not numero.isdigit():
        return limpa, ""
    slug_nome = re.sub(r"\s+", "-", nome)
    return f"{nome}#{numero}", f"{slug_nome}-{numero}"


def buscar_personagens_ankama(ankama_tag: str, servidor_alvo: str = "Ogrest") -> Tuple[bool, str, List[Dict[str, str]]]:
    tag_padrao, slug = formatar_ankama_tag(ankama_tag)
    if not slug:
        return False, "Informe o nome da conta e a # numérico (ex: Daarc #7516).", []

    url = f"https://account.ankama.com/en/ankama-profile/{quote(slug, safe='-')}/Wakfu"
    headers = {
        "User-Agent": (
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
            "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/128.0.0.0 Safari/537.36"
        ),
        "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
        "Accept-Language": "en-US,en;q=0.9,pt-BR;q=0.8",
        "Referer": "https://account.ankama.com/"
    }

    try:
        resp = requests.get(url, headers=headers, timeout=12)
        if resp.status_code == 404:
            return False, f"Perfil '{tag_padrao}' não encontrado na Ankama.", []
        if resp.status_code == 403:
            return False, "Acesso bloqueado pela Ankama (use o campo manual abaixo).", []
        if resp.status_code == 405:
            return False, "A Ankama recusou temporariamente esta consulta (HTTP 405). Aguarde alguns minutos e tente novamente.", []
        if resp.status_code == 429:
            return False, "Muitas consultas à Ankama foram feitas. Aguarde alguns minutos antes de tentar novamente.", []
        resp.raise_for_status()

        html = resp.text
        if "This profile is private" in html or "profil est privé" in html.lower():
            return False, f"O perfil de {tag_padrao} está privado na Ankama.", []

        personagens_encontrados: List[Dict[str, str]] = []
        vistos = set()

        # Extrai exclusivamente linhas <tr> de tabela: [..., Nome, Classe, Lvl X, Servidor]
        linhas_tr = re.findall(r"<tr[^>]*>(.*?)</tr>", html, flags=re.DOTALL | re.IGNORECASE)
        for tr in linhas_tr:
            celulas_raw = re.findall(r"<t[dh][^>]*>(.*?)</t[dh]>", tr, flags=re.DOTALL | re.IGNORECASE)
            celulas = [
                re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", c)).strip()
                for c in celulas_raw
            ]
            celulas = [c for c in celulas if c]

            for idx, val in enumerate(celulas):
                if val.lower() == servidor_alvo.lower() and idx >= 3:
                    tok_nivel = celulas[idx - 1]
                    tok_classe = celulas[idx - 2]
                    tok_nome = celulas[idx - 3]

                    eh_nivel = bool(re.match(r"^(?:lvl|level|nível|nivel)\s*\d+$", tok_nivel, flags=re.IGNORECASE))
                    eh_classe = tok_classe.lower() in CLASSES_ANKAMA_HTML

                    if eh_nivel and eh_classe and tok_nome.lower() not in vistos:
                        vistos.add(tok_nome.lower())
                        nivel_num = re.sub(r"\D+", "", tok_nivel)
                        personagens_encontrados.append({
                            "nome": tok_nome,
                            "classe": TRADUCAO_CLASSES.get(tok_classe.lower(), tok_classe),
                            "nivel": int(nivel_num) if nivel_num else 0,
                            "servidor": servidor_alvo
                        })

        if not personagens_encontrados:
            return (
                False,
                f"Nenhum personagem encontrado em {servidor_alvo} para {tag_padrao} (ou perfil privado).",
                []
            )

        return (
            True,
            f"{len(personagens_encontrados)} personagem(ns) encontrado(s) em {servidor_alvo}!",
            personagens_encontrados
        )
    except Exception as e:
        return False, f"Erro ao consultar perfil Ankama: {e}", []