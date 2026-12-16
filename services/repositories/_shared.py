def get_supabase_client():
    """Resolve the facade's current provider, preserving existing patch points."""
    from services.database import get_supabase_client as get_client

    return get_client()