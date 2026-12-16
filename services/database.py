"""Fachada de compatibilidade para os repositórios Supabase do TikTatics."""

from config.constants import SERVIDORES_DISPONIVEIS
from services.repositories.auth_profile_repo import (
    atualizar_nickname_usuario,
    atualizar_privacidade_usuario,
    excluir_dados_usuario,
    login_usuario,
    registrar_evento_telemetria,
    registrar_usuario,
    restaurar_sessao_por_user_id,
    verificar_nickname_disponivel,
)
from services.repositories.combat_write_repo import (
    _carregar_historico_classe_comunitaria,
    _inferir_classes_comunitarias,
    _mapear_donos_participantes,
    _sincronizar_modelo_canonico,
    buscar_logs_pendentes_usuario,
    gerar_hash_luta,
    marcar_log_pendente_processado,
    salvar_combate_nuvem,
)
from services.repositories.legacy_history_repo import (
    carregar_combate_por_id,
    carregar_historico_usuario,
)
from services.repositories.public_query_repo import (
    _filtrar_partidas_com_visibilidade_publica,
    _partida_eh_ignorada,
    buscar_partidas_publicas,
    buscar_perfis_publicos,
    carregar_historico_publico,
    carregar_partida_publica,
    carregar_perfil_publico,
    obter_perfil_publico,
)
from services.supabase_client import get_supabase_client

__all__ = [
    "SERVIDORES_DISPONIVEIS",
    "get_supabase_client",
    # Auth & Perfil
    "atualizar_nickname_usuario",
    "atualizar_privacidade_usuario",
    "excluir_dados_usuario",
    "login_usuario",
    "registrar_evento_telemetria",
    "registrar_usuario",
    "restaurar_sessao_por_user_id",
    "verificar_nickname_disponivel",
    # Ingestão & Escrita de Combates
    "buscar_logs_pendentes_usuario",
    "gerar_hash_luta",
    "marcar_log_pendente_processado",
    "salvar_combate_nuvem",
    # Consultas Públicas
    "buscar_partidas_publicas",
    "buscar_perfis_publicos",
    "carregar_historico_publico",
    "carregar_partida_publica",
    "carregar_perfil_publico",
    "obter_perfil_publico",
    # Histórico do Usuário
    "carregar_combate_por_id",
    "carregar_historico_usuario",
]
