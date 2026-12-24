"""Verificação silenciosa de atualizações via GitHub Releases."""

import os
import re
from typing import Optional, Tuple
import requests

APP_VERSION = "1.2.5"
DEFAULT_GITHUB_REPO = os.environ.get("WAKFU_SYNC_GITHUB_REPO", "FabioHVM/wakfu-combat-sync")


def _parse_versao(tag: str) -> Tuple[int, ...]:
    numeros = re.findall(r"\d+", str(tag or ""))
    return tuple(int(n) for n in numeros) if numeros else (0,)


def eh_versao_mais_recente(versao_remota: str, versao_local: str = APP_VERSION) -> bool:
    remota = _parse_versao(versao_remota)
    local = _parse_versao(versao_local)
    tamanho = max(len(remota), len(local))
    remota_pad = remota + (0,) * (tamanho - len(remota))
    local_pad = local + (0,) * (tamanho - len(local))
    return remota_pad > local_pad


def verificar_atualizacao_github(
    repo: str = DEFAULT_GITHUB_REPO,
    versao_atual: str = APP_VERSION,
    timeout: float = 3.5,
) -> Optional[dict]:
    """Consulta releases/latest no GitHub. Retorna dict se houver versão mais nova, ou None."""
    if not repo or "/" not in repo:
        return None

    url_api = f"https://api.github.com/repos/{repo}/releases/latest"
    try:
        resp = requests.get(
            url_api,
            headers={"Accept": "application/vnd.github+json", "User-Agent": "WakfuCombatSync"},
            timeout=timeout,
        )
        if resp.status_code != 200:
            return None
        dados = resp.json()
    except Exception:
        return None

    tag_name = str(dados.get("tag_name") or "").strip()
    if not tag_name or not eh_versao_mais_recente(tag_name, versao_atual):
        return None

    url_download = str(dados.get("html_url") or f"https://github.com/{repo}/releases/latest")
    for asset in dados.get("assets") or []:
        nome_asset = str(asset.get("name") or "").lower()
        if nome_asset.endswith((".exe", ".msi", ".zip")) and asset.get("browser_download_url"):
            url_download = str(asset["browser_download_url"])
            break

    notas = str(dados.get("body") or "").strip()
    primeira_linha = next((l.strip("-*# ") for l in notas.splitlines() if l.strip()), "")

    return {
        "versao": tag_name.lstrip("vV"),
        "tag": tag_name,
        "url": url_download,
        "resumo": primeira_linha[:140],
    }