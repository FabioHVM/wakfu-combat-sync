import os
from functools import lru_cache
from pathlib import Path

URL_DOWNLOAD_COMPANION = (
    "https://github.com/FabioHVM/wakfu-combat-sync/releases/"
    "latest/download/WakfuCombatSync.exe"
)


@lru_cache(maxsize=1)
def carregar_companion_agent():
    caminho = Path(__file__).resolve().parents[1] / "dist" / "WakfuCombatSync.exe"
    try:
        return caminho.read_bytes() if caminho.is_file() else None
    except OSError:
        return None


def obter_url_download_companion() -> str:
    try:
        import streamlit
        url = str(streamlit.secrets.get("COMPANION_DOWNLOAD_URL", "")).strip()
    except Exception:
        url = ""
    return (
        url
        or os.environ.get("COMPANION_DOWNLOAD_URL", "").strip()
        or URL_DOWNLOAD_COMPANION
    )