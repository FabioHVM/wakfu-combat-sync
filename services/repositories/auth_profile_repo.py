from typing import List, Optional, Tuple

from supabase import Client

from analytics.event_normalizer import normalizar_nome_personagem
from config.constants import SERVIDORES_DISPONIVEIS
from services.repositories._shared import get_supabase_client

PROFILE_SELECT_COLUMNS = (
    "id,nickname_wakfu,ankama_tag,personagens,servidor,elo_pvp,"
    "is_publico,ankama_tag_publica,consentimento_compartilhamento"
)
MIN_NICKNAME_LEN = 3


# ---------------------------------------------------------------------------
# Helpers internos de validação, persistência e montagem de sessão
# ---------------------------------------------------------------------------

def _mensagem_erro_duplicidade(erro: Exception) -> Optional[str]:
    texto = str(erro or "").lower()
    if "23505" in texto or "duplicate key" in texto or "unique constraint" in texto:
        if "nickname" in texto:
            return "Este nickname da conta TikTatics já está em uso. Escolha outro apelido."
        return "Já existe um cadastro com esses dados."
    return None


def _upsert_perfil(
    sb: Client,
    user_id: str,
    nickname: str,
    ankama_tag: str,
    personagens: List[dict],
    servidor: str,
    ankama_tag_publica: bool = True,
) -> None:
    sb.rpc("upsert_own_profile", {
        "p_expected_user_id": user_id,
        "p_nickname": nickname,
        "p_ankama_tag": ankama_tag,
        "p_personagens": personagens,
        "p_servidor": servidor,
        "p_is_publico": True,
        "p_ankama_tag_publica": bool(ankama_tag_publica),
        "p_consentimento": True,
    }).execute()


def _montar_sessao_usuario(
    user_id: str,
    email: str,
    access_token: str,
    perfil: dict,
    nickname: str,
    ankama_tag: str,
    personagens: List[dict],
    servidor: str,
) -> dict:
    return {
        "id": str(user_id).strip(),
        "email": email,
        "access_token": access_token,
        "ankama_tag": ankama_tag,
        "nickname_wakfu": nickname,
        "personagens": personagens,
        "servidor": servidor,
        "elo_pvp": perfil.get("elo_pvp", 1000),
        "is_publico": bool(perfil.get("is_publico", True)),
        "ankama_tag_publica": bool(perfil.get("ankama_tag_publica", True)),
        "consentimento_compartilhamento": bool(perfil.get("consentimento_compartilhamento", True)),
    }


def _reivindicar_historico_global(sb: Client, user_id: str, personagens: List[dict]) -> None:
    nomes = {
        normalizar_nome_personagem(p.get("nome", ""))
        for p in (personagens or [])
        if p.get("nome")
    }
    if not nomes:
        return

    perfil_resp = sb.table("profiles").select("servidor").eq("id", user_id).limit(1).execute()
    servidor = perfil_resp.data[0].get("servidor", "Ogrest") if perfil_resp.data else "Ogrest"

    for personagem in personagens:
        nome = str(personagem.get("nome", "")).strip()
        if not nome:
            continue
        try:
            sb.table("characters").upsert({
                "profile_id": user_id,
                "name": nome,
                "class_name": str(personagem.get("classe", "Desconhecida")).strip() or "Desconhecida",
                "server": servidor,
            }, on_conflict="profile_id,name,server").execute()
        except Exception:
            pass

    for tabela, coluna_nome, coluna_uid in (
        ("combate_participantes", "nome_personagem", "user_id"),
        ("match_participants", "character_name", "profile_id"),
    ):
        try:
            pendentes = sb.table(tabela).select(f"id, {coluna_nome}").is_(coluna_uid, "null").execute()
            for linha in pendentes.data or []:
                if normalizar_nome_personagem(linha.get(coluna_nome, "")) in nomes:
                    sb.table(tabela).update({coluna_uid: user_id}).eq("id", linha["id"]).execute()
        except Exception:
            pass


# ---------------------------------------------------------------------------
# Validação e gerenciamento de Nickname único da plataforma
# ---------------------------------------------------------------------------

def verificar_nickname_disponivel(
    nickname: str,
    exclude_user_id: Optional[str] = None,
) -> Tuple[bool, str]:
    """Verifica se o nickname da conta TikTatics é válido e está livre (case-insensitive)."""
    nick_limpo = str(nickname or "").strip()
    if len(nick_limpo) < MIN_NICKNAME_LEN:
        return False, f"O nickname da conta deve ter pelo menos {MIN_NICKNAME_LEN} caracteres."

    sb = get_supabase_client()
    if not sb:
        return False, "Supabase não configurado."

    uid_ignorar = str(exclude_user_id or "").strip()
    for tabela in ("public_profiles", "profiles"):
        try:
            resp = (
                sb.table(tabela)
                .select("id, nickname_wakfu")
                .ilike("nickname_wakfu", nick_limpo)
                .limit(5)
                .execute()
            )
            for row in resp.data or []:
                if str(row.get("id") or "").strip() != uid_ignorar:
                    return False, f"O nickname '{nick_limpo}' já está em uso por outra conta."
        except Exception:
            continue

    return True, "Nickname disponível."


def atualizar_nickname_usuario(user_session: dict, novo_nickname: str) -> Tuple[bool, str]:
    """Atualiza o nickname público da conta garantindo unicidade."""
    sb = get_supabase_client()
    if not sb or not user_session:
        return False, "Usuário não autenticado."

    uid = str(user_session.get("id") or user_session.get("user_id") or "").strip()
    access_token = user_session.get("access_token")
    if not uid or not access_token:
        return False, "Sessão inválida ou expirada. Faça login novamente."

    nick_limpo = str(novo_nickname or "").strip()
    disponivel, msg = verificar_nickname_disponivel(nick_limpo, exclude_user_id=uid)
    if not disponivel:
        return False, msg

    try:
        sb.postgrest.auth(access_token)
        _upsert_perfil(
            sb,
            user_id=uid,
            nickname=nick_limpo,
            ankama_tag=str(user_session.get("ankama_tag") or "").strip(),
            personagens=user_session.get("personagens") or [],
            servidor=user_session.get("servidor") or "Ogrest",
            ankama_tag_publica=bool(user_session.get("ankama_tag_publica", True)),
        )
        return True, f"Nickname atualizado para '{nick_limpo}'!"
    except Exception as e:
        return False, _mensagem_erro_duplicidade(e) or f"Não foi possível atualizar o nickname: {e}"


# ---------------------------------------------------------------------------
# Autenticação, Sessão, Telemetria e Privacidade
# ---------------------------------------------------------------------------

def registrar_usuario(
    email: str,
    password: str,
    nickname_plataforma: str,
    ankama_tag: str,
    personagens: List[dict],
    servidor: str = "Ogrest",
    consentimento_compartilhamento: bool = True,
) -> Tuple[bool, str]:
    if servidor not in SERVIDORES_DISPONIVEIS:
        return False, f"Servidor indisponível. Atualmente, somente {SERVIDORES_DISPONIVEIS[0]} está liberado."
    sb = get_supabase_client()
    if not sb:
        return False, "Supabase não configurado em secrets.toml."

    nick_limpo = str(nickname_plataforma or "").strip()
    tag_limpa = str(ankama_tag or "").strip()
    if not tag_limpa or "#" not in tag_limpa:
        return False, "Informe uma Conta Ankama válida no formato Conta#1234."

    disponivel, msg_nick = verificar_nickname_disponivel(nick_limpo)
    if not disponivel:
        return False, msg_nick

    try:
        res = sb.auth.sign_up({
            "email": email.strip(),
            "password": password,
            "options": {
                "data": {
                    "nickname_wakfu": nick_limpo,
                    "ankama_tag": tag_limpa,
                    "personagens": personagens,
                    "servidor": servidor,
                    "consentimento_compartilhamento": consentimento_compartilhamento,
                }
            },
        })
        if not res.user:
            return False, "Não foi possível criar a conta."

        if res.session and res.session.access_token:
            sb.postgrest.auth(res.session.access_token)
            try:
                _upsert_perfil(
                    sb,
                    user_id=res.user.id,
                    nickname=nick_limpo,
                    ankama_tag=tag_limpa,
                    personagens=personagens,
                    servidor=servidor,
                    ankama_tag_publica=True,
                )
                _reivindicar_historico_global(sb, res.user.id, personagens)
            except Exception as e:
                msg_dup = _mensagem_erro_duplicidade(e)
                if msg_dup:
                    return False, msg_dup
                return False, f"Conta criada no Auth, mas o perfil não foi salvo: {e}"

        return True, f"Conta '{nick_limpo}' criada com {len(personagens)} personagem(ns) vinculado(s)!"
    except Exception as e:
        return False, _mensagem_erro_duplicidade(e) or f"Erro no cadastro: {e}"


def login_usuario(email: str, password: str) -> Tuple[bool, str, Optional[dict]]:
    sb = get_supabase_client()
    if not sb:
        return False, "Supabase não configurado.", None
    try:
        res = sb.auth.sign_in_with_password({"email": email.strip(), "password": password})
        if not (res.user and res.session):
            return False, "Credenciais inválidas.", None

        sb.postgrest.auth(res.session.access_token)
        meta = res.user.user_metadata or {}

        try:
            perfil_resp = sb.table("profiles").select(PROFILE_SELECT_COLUMNS).eq("id", res.user.id).execute()
            perfil = perfil_resp.data[0] if perfil_resp.data else {}
        except Exception:
            perfil = {}

        prefixo_email = email.split("@")[0].strip()
        chars_final = perfil.get("personagens") or meta.get("personagens") or []
        char_principal = chars_final[0]["nome"].strip() if (chars_final and chars_final[0].get("nome")) else ""

        nick_db = (perfil.get("nickname_wakfu") or "").strip()
        nick_meta = (meta.get("nickname_wakfu") or "").strip()

        if nick_db and nick_db.lower() != prefixo_email.lower():
            nick_final = nick_db
        elif nick_meta and nick_meta.lower() != prefixo_email.lower():
            nick_final = nick_meta
        elif char_principal:
            nick_final = char_principal
        else:
            nick_final = nick_db or nick_meta or prefixo_email

        tag_final = perfil.get("ankama_tag") or meta.get("ankama_tag", "")
        srv_final = perfil.get("servidor") or meta.get("servidor", "Ogrest")

        if nick_final != nick_db:
            candidato = nick_final
            livre, _ = verificar_nickname_disponivel(candidato, exclude_user_id=res.user.id)
            if not livre:
                candidato = f"{nick_final}_{str(res.user.id)[:4]}"
            try:
                _upsert_perfil(
                    sb,
                    user_id=res.user.id,
                    nickname=candidato,
                    ankama_tag=tag_final,
                    personagens=chars_final,
                    servidor=srv_final,
                    ankama_tag_publica=bool(perfil.get("ankama_tag_publica", True)),
                )
                nick_final = candidato
            except Exception:
                pass

        user_data = _montar_sessao_usuario(
            user_id=res.user.id,
            email=res.user.email or email.strip(),
            access_token=res.session.access_token,
            perfil=perfil,
            nickname=nick_final,
            ankama_tag=tag_final,
            personagens=chars_final,
            servidor=srv_final,
        )
        return True, "Login realizado!", user_data
    except Exception as e:
        return False, f"Falha no login: {e}", None


def registrar_evento_telemetria(
    user_session: dict,
    event_type: str,
    outcome: str,
    match_id: Optional[str] = None,
    parser_version: str = "1.0",
    schema_version: str = "1.0",
    detail: Optional[str] = None,
    duration_ms: Optional[int] = None,
) -> bool:
    sb = get_supabase_client()
    if not sb or not user_session:
        return False

    uid = user_session.get("id") or user_session.get("user_id")
    if not uid:
        return False
    if user_session.get("access_token"):
        sb.postgrest.auth(user_session["access_token"])

    try:
        sb.table("telemetry_events").insert({
            "user_id": uid,
            "match_id": match_id,
            "parser_version": parser_version,
            "schema_version": schema_version,
            "event_type": event_type,
            "outcome": outcome,
            "detail": detail,
            "duration_ms": duration_ms,
        }).execute()
        return True
    except Exception:
        return False


def atualizar_privacidade_usuario(user_session: dict, is_publico: bool, consentimento: bool) -> Tuple[bool, str]:
    sb = get_supabase_client()
    if not sb or not user_session:
        return False, "Usuário não autenticado."

    uid = user_session.get("id") or user_session.get("user_id")
    if not uid:
        return False, "Sessão inválida."
    if user_session.get("access_token"):
        sb.postgrest.auth(user_session["access_token"])

    ankama_tag_publica = bool(is_publico)
    ankama_tag = str(user_session.get("ankama_tag") or "").strip()

    try:
        update_values = {
            "is_publico": True,
            "ankama_tag_publica": ankama_tag_publica,
            "consentimento_compartilhamento": True,
        }
        if ankama_tag:
            update_values["ankama_tag"] = ankama_tag

        response = (
            sb.table("profiles")
            .update(update_values)
            .eq("id", uid)
            .select("id,is_publico,ankama_tag_publica,consentimento_compartilhamento")
            .execute()
        )
        rows = response.data or []
        if len(rows) != 1:
            return False, f"Nenhuma linha de perfil foi atualizada para o usuário {uid}."
        row = rows[0]
        if not row.get("is_publico") or not row.get("consentimento_compartilhamento"):
            return False, "A atualização não confirmou perfil público e consentimento."
        if bool(row.get("ankama_tag_publica")) != ankama_tag_publica:
            return False, "A atualização não confirmou a preferência da tag Ankama."
        return True, "Preferências de privacidade atualizadas."
    except Exception as e:
        return False, f"Não foi possível atualizar a privacidade: {e}"


def excluir_dados_usuario(user_session: dict) -> Tuple[bool, str]:
    """Remove perfil, filas privadas e vínculos pessoais; partidas comunitárias são preservadas anonimizadas."""
    sb = get_supabase_client()
    if not sb or not user_session:
        return False, "Usuário não autenticado."

    uid = user_session.get("id") or user_session.get("user_id")
    access_token = user_session.get("access_token")
    if not uid or not access_token:
        return False, "Sessão inválida ou expirada. Faça login novamente."

    try:
        sb.postgrest.auth(access_token)
        sb.rpc("delete_own_user_data", {"p_expected_user_id": str(uid)}).execute()
        return True, "Dados pessoais removidos. O histórico comunitário foi anonimizado."
    except Exception as e:
        return False, f"Não foi possível concluir a exclusão: {e}"


def restaurar_sessao_por_user_id(user_id: str, access_token: str = "") -> Optional[dict]:
    sb = get_supabase_client()
    uid = str(user_id or "").strip()
    if not sb or not uid:
        return None
    try:
        if access_token:
            sb.postgrest.auth(access_token)
        perfil_resp = sb.table("profiles").select(PROFILE_SELECT_COLUMNS).eq("id", uid).execute()
        if not perfil_resp.data:
            return None
        perfil = perfil_resp.data[0]
        public_profile = (
            sb.table("public_profiles")
            .select("ankama_tag")
            .eq("id", uid)
            .execute()
            .data or []
        )
        chars = perfil.get("personagens") or []
        char_principal = chars[0]["nome"].strip() if (chars and chars[0].get("nome")) else ""
        nick_db = (perfil.get("nickname_wakfu") or "").strip()
        tag_final = perfil.get("ankama_tag") or (public_profile[0].get("ankama_tag") if public_profile else "")

        return _montar_sessao_usuario(
            user_id=uid,
            email="",
            access_token=access_token,
            perfil=perfil,
            nickname=nick_db or char_principal or "Jogador",
            ankama_tag=tag_final or "",
            personagens=chars,
            servidor=perfil.get("servidor", "Ogrest"),
        )
    except Exception:
        return None