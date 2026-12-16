import os
from functools import lru_cache
from typing import Optional
from urllib.parse import urlparse

from supabase import Client, create_client


def _streamlit_secrets():
    try:
        import streamlit
    except ImportError:
        return {}
    try:
        return streamlit.secrets
    except Exception:
        return {}


def _secrets_file_values(url: str, key: str) -> tuple[str, str]:
    paths = [
        os.path.join(os.path.dirname(__file__), "..", ".streamlit", "secrets.toml"),
        os.path.join(os.getcwd(), ".streamlit", "secrets.toml"),
        os.path.join(os.getcwd(), "wakfu_report", ".streamlit", "secrets.toml"),
    ]
    for path in paths:
        if not os.path.exists(path):
            continue
        try:
            with open(path, "r", encoding="utf-8") as secrets_file:
                for line in secrets_file:
                    cleaned_line = line.strip()
                    if cleaned_line.startswith("SUPABASE_URL") and not url:
                        url = cleaned_line.split("=", 1)[1].strip().strip('"').strip("'")
                    elif (
                        cleaned_line.startswith("SUPABASE_KEY")
                        or cleaned_line.startswith("SUPABASE_ANON_KEY")
                    ) and not key:
                        key = cleaned_line.split("=", 1)[1].strip().strip('"').strip("'")
        except Exception:
            pass
        if url and key:
            break
    return url, key


@lru_cache(maxsize=8)
def get_supabase_client(url: Optional[str] = None, key: Optional[str] = None) -> Optional[Client]:
    resolved_url = str(url or "").strip() or os.getenv("SUPABASE_URL", "").strip()
    resolved_key = str(key or "").strip() or (
        os.getenv("SUPABASE_KEY", "") or os.getenv("SUPABASE_ANON_KEY", "")
    ).strip()

    if not resolved_url or not resolved_key:
        secrets = _streamlit_secrets()
        if not resolved_url:
            resolved_url = str(secrets.get("SUPABASE_URL", "")).strip()
        if not resolved_key:
            resolved_key = str(
                secrets.get("SUPABASE_KEY", "") or secrets.get("SUPABASE_ANON_KEY", "")
            ).strip()

    if not resolved_url or not resolved_key:
        resolved_url, resolved_key = _secrets_file_values(resolved_url, resolved_key)

    resolved_url = resolved_url or "https://pogdlzbgjiweimwsosxy.supabase.co"
    resolved_key = resolved_key or "sb_publishable_qdgsBomDjcY6-_iejkmnkQ_grRuGaJl"

    parsed_url = urlparse(resolved_url)
    if parsed_url.scheme and parsed_url.netloc:
        resolved_url = f"{parsed_url.scheme}://{parsed_url.netloc}"

    if not resolved_url or not resolved_key:
        return None
    return create_client(resolved_url, resolved_key)


setattr(get_supabase_client, "clear", get_supabase_client.cache_clear)