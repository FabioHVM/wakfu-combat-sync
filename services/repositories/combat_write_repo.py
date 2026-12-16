import time
from datetime import datetime, timedelta, timezone
from typing import Dict, List, Optional, Tuple

import pandas as pd
from supabase import Client

from analytics.event_normalizer import normalizar_nome_personagem
from services.class_detector import (
    classificar_tipo_combate,
    deduzir_vencedor_por_eliminacao,
    eh_chefe_pvm,
    eh_companheiro,
    eh_monstro_comum,
    eh_monstro_ou_invocacao,
    times_padrao_pvm,
)
from services.mvp import calcular_pontuacao_mvp, detectar_time_vencedor, identificar_mvp_e_svp
from services.repositories._shared import get_supabase_client
from services.stasis_detector import StasisDetectionResult, avaliar_combate_estase
from services.statistics import soma_jogador

_CACHE_INDICE_PERFIS: Dict[str, str] = {}
_CACHE_INDICE_EXPIRA_EM: float = 0.0
_TTL_INDICE_PERFIS_SEG = 60.0
_LIMITE_PV_NOX_3_JOGADORES = 20_000_000


def gerar_hash_luta(df: pd.DataFrame, participantes: List[str]) -> str:
    """Compatibilidade temporária: delega ao match_id canônico do contrato 1.0."""
    from services.telemetry import gerar_match_id
    return gerar_match_id(df, participantes)


def _eh_entidade_nao_jogavel(nome: str) -> bool:
    return bool(
        not nome
        or nome == "Sistema"
        or eh_chefe_pvm(nome)
        or eh_monstro_ou_invocacao(nome)
        or eh_monstro_comum(nome)
        or eh_companheiro(nome)
    )


def _eh_combate_pvm_valido(
    participantes: List[str],
    classes: Dict[str, str],
    modo: str = "",
) -> bool:
    if len(participantes) < 2:
        return False
    if str(modo or "").strip().casefold() == "pvm":
        return True

    tem_mob_ou_boss = any(_eh_entidade_nao_jogavel(p) and p != "Sistema" for p in participantes)
    if not tem_mob_ou_boss:
        tem_mob_ou_boss = any(
            str(cls or "").strip().casefold() in {"monstro", "chefe", "boss", "companheiro"}
            for cls in classes.values()
        )
    tem_jogador = any(not _eh_entidade_nao_jogavel(p) for p in participantes)
    return tem_mob_ou_boss and tem_jogador


def _resolver_vencedor_definitivo(
    combate,
    participantes: List[str],
    config_times: Dict[str, str],
    nocautes_dict: dict,
    time_vencedor_atual: Optional[str],
    df: pd.DataFrame,
    modo: str,
) -> str:
    """Garante que toda partida resolva exclusivamente para 'Azul' ou 'Vermelho' (nunca EMPATE)."""
    if time_vencedor_atual in {"Azul", "Vermelho"}:
        return time_vencedor_atual

    vencedor_elim = deduzir_vencedor_por_eliminacao(
        participantes,
        config_times,
        nocautes_dict,
        time_vencedor_atual,
    )
    if vencedor_elim in {"Azul", "Vermelho"}:
        return vencedor_elim

    vitoria_conf = getattr(combate, "vitoria_confirmada", None)
    if str(modo or "").strip().casefold() == "pvm":
        if vitoria_conf is True:
            return "Azul"
        if vitoria_conf is False:
            return "Vermelho"

    # Desempate técnico por sobreviventes e dano total aplicado
    nocautes_set = set(nocautes_dict.keys()) if isinstance(nocautes_dict, dict) else set(nocautes_dict or [])
    vivos_azul = sum(1 for p in participantes if config_times.get(p) == "Azul" and p not in nocautes_set)
    vivos_verm = sum(1 for p in participantes if config_times.get(p) == "Vermelho" and p not in nocautes_set)
    if vivos_azul != vivos_verm:
        return "Azul" if vivos_azul > vivos_verm else "Vermelho"

    if df is not None and not df.empty and "Tipo" in df.columns and "Atacante" in df.columns and "Valor" in df.columns:
        danos = df[df["Tipo"] == "Dano"]
        dano_azul = int(danos[danos["Atacante"].isin([p for p in participantes if config_times.get(p) == "Azul"])]["Valor"].sum())
        dano_verm = int(danos[danos["Atacante"].isin([p for p in participantes if config_times.get(p) == "Vermelho"])]["Valor"].sum())
        if dano_azul != dano_verm:
            return "Azul" if dano_azul > dano_verm else "Vermelho"

    return "Azul"


def _obter_indice_global_perfis(sb: Client) -> Dict[str, str]:
    """Carrega e armazena em cache curto (60s) o mapeamento personagem -> profile_id."""
    global _CACHE_INDICE_PERFIS, _CACHE_INDICE_EXPIRA_EM
    agora = time.monotonic()
    if _CACHE_INDICE_PERFIS and agora < _CACHE_INDICE_EXPIRA_EM:
        return _CACHE_INDICE_PERFIS

    res_perfis = sb.table("profiles").select("id, nickname_wakfu, personagens").execute()
    indice: Dict[str, str] = {}

    for prof in (res_perfis.data or []):
        pid = prof.get("id")
        if not pid:
            continue
        nick = normalizar_nome_personagem(prof.get("nickname_wakfu"))
        if nick:
            indice[nick] = pid
        for char_obj in (prof.get("personagens") or []):
            if isinstance(char_obj, dict):
                c_nome = normalizar_nome_personagem(char_obj.get("nome"))
                if c_nome:
                    indice[c_nome] = pid

    _CACHE_INDICE_PERFIS = indice
    _CACHE_INDICE_EXPIRA_EM = agora + _TTL_INDICE_PERFIS_SEG
    return indice


def _mapear_donos_participantes(
    sb: Client,
    participantes: List[str],
    user_session: dict,
) -> Dict[str, Optional[str]]:
    """Mapeia cada participante ao user_id da conta proprietária do personagem."""
    mapa_donos: Dict[str, Optional[str]] = {p: None for p in participantes}
    uid_atual = user_session.get("id") or user_session.get("user_id")

    nomes_proprios = {
        normalizar_nome_personagem(p_obj["nome"])
        for p_obj in (user_session.get("personagens") or [])
        if isinstance(p_obj, dict) and p_obj.get("nome")
    }
    if user_session.get("nickname_wakfu"):
        nomes_proprios.add(normalizar_nome_personagem(user_session["nickname_wakfu"]))

    for p in participantes:
        if normalizar_nome_personagem(p) in nomes_proprios:
            mapa_donos[p] = uid_atual

    pendentes = [
        p for p, dono in mapa_donos.items()
        if dono is None and not _eh_entidade_nao_jogavel(p)
    ]
    if not pendentes:
        return mapa_donos

    try:
        nomes_consulta = sorted({p.strip() for p in pendentes if p.strip()})
        if nomes_consulta:
            chars_rows = (
                sb.table("characters")
                .select("profile_id, name")
                .in_("name", nomes_consulta)
                .execute()
                .data or []
            )
            por_nome_char = {
                normalizar_nome_personagem(row.get("name")): row.get("profile_id")
                for row in chars_rows
                if row.get("profile_id") and row.get("name")
            }
            for p in list(pendentes):
                dono_char = por_nome_char.get(normalizar_nome_personagem(p))
                if dono_char:
                    mapa_donos[p] = dono_char
    except Exception:
        pass

    ainda_pendentes = [
        p for p, dono in mapa_donos.items()
        if dono is None and not _eh_entidade_nao_jogavel(p)
    ]
    if not ainda_pendentes:
        return mapa_donos

    indice_global = _obter_indice_global_perfis(sb)
    for p in ainda_pendentes:
        dono_encontrado = indice_global.get(normalizar_nome_personagem(p))
        if dono_encontrado:
            mapa_donos[p] = dono_encontrado

    return mapa_donos


def _inferir_classes_comunitarias(
    sb,
    participantes: List[str],
    classes: Dict[str, str],
    mapa_donos: Dict[str, Optional[str]],
) -> Dict[str, str]:
    from analytics.class_inference_community import inferir_classe_de_historico
    from services.class_detector import normalizar_classe

    resultado = dict(classes)
    pendentes = [
        nome for nome in participantes
        if normalizar_classe(resultado.get(nome, "Desconhecida")) == "Desconhecida"
        and mapa_donos.get(nome)
    ]
    if not pendentes:
        return resultado

    profile_ids = list({mapa_donos[nome] for nome in pendentes if mapa_donos.get(nome)})
    try:
        profiles = (
            sb.table("profiles")
            .select("id, servidor")
            .in_("id", profile_ids)
            .execute()
            .data or []
        )
    except Exception:
        return resultado

    servers = {str(row["id"]): row.get("servidor") for row in profiles if row.get("id")}
    referencia = datetime.now(timezone.utc)
    for nome in pendentes:
        servidor = servers.get(str(mapa_donos.get(nome)))
        historico = _carregar_historico_classe_comunitaria(
            sb, nome, servidor or "", referencia
        )
        classe = inferir_classe_de_historico(historico, referencia=referencia)
        if classe != "Desconhecida":
            resultado[nome] = classe
    return resultado


def _carregar_historico_classe_comunitaria(
    sb,
    nome_personagem: str,
    servidor: str,
    referencia: datetime,
) -> List[dict]:
    """Carrega apenas partidas públicas, recentes e validadas para inferência de classe."""
    from analytics.class_inference_community import (
        HISTORY_WINDOW_DAYS,
        MIN_CONFIDENCE_SCORE,
    )

    nome = str(nome_personagem or "").strip()
    server = str(servidor or "").strip()
    if not nome or not server:
        return []

    try:
        characters = (
            sb.table("characters")
            .select("id")
            .eq("name", nome)
            .eq("server", server)
            .execute()
            .data or []
        )
        character_ids = [row["id"] for row in characters if row.get("id")]
        if not character_ids:
            return []

        participants = (
            sb.table("match_participants")
            .select("match_id, class_name, character_id")
            .in_("character_id", character_ids)
            .execute()
            .data or []
        )
        match_ids = list(dict.fromkeys(
            row.get("match_id") for row in participants if row.get("match_id")
        ))
        if not match_ids:
            return []

        cutoff = (referencia - timedelta(days=HISTORY_WINDOW_DAYS)).isoformat()
        matches = (
            sb.table("matches")
            .select("match_id, is_public, confidence_score, match_timestamp")
            .in_("match_id", match_ids)
            .eq("is_public", True)
            .gte("confidence_score", MIN_CONFIDENCE_SCORE)
            .gte("match_timestamp", cutoff)
            .execute()
            .data or []
        )
        valid_matches = {row.get("match_id"): row for row in matches}
        return [
            {**valid_matches[row["match_id"]], "class_name": row.get("class_name")}
            for row in participants
            if row.get("match_id") in valid_matches
        ]
    except Exception:
        return []


def _inicio_mes_baus_wakfu_utc(referencia: Optional[datetime] = None) -> datetime:
    """Reset mensal de baús de calabouço do Wakfu (dia 1º às 00:00 UTC / 21:00 BRT)."""
    agora = referencia or datetime.now(timezone.utc)
    if agora.tzinfo is None:
        agora = agora.replace(tzinfo=timezone.utc)
    else:
        agora = agora.astimezone(timezone.utc)
    return datetime(agora.year, agora.month, 1, 0, 0, 0, tzinfo=timezone.utc)


def _buscar_baus_acumulados_mes_dungeon(
    sb: Client,
    uid: Optional[str],
    dungeon_name: Optional[str],
    adjusted_level: Optional[int],
) -> int:
    """Retorna o maior Estase vencido pelo jogador naquele calabouço/faixa no mês atual."""
    if not uid or not dungeon_name:
        return 0

    inicio_mes_iso = _inicio_mes_baus_wakfu_utc().isoformat()
    max_stasis = 0

    try:
        query_matches = (
            sb.table("matches")
            .select("match_id, stasis_level, adjusted_level")
            .eq("is_ranked_pvm", True)
            .eq("dungeon_name", dungeon_name)
            .gte("match_timestamp", inicio_mes_iso)
        )
        if adjusted_level is not None:
            query_matches = query_matches.eq("adjusted_level", int(adjusted_level))

        matches_mes = query_matches.execute().data or []
        stasis_por_match = {
            str(m["match_id"]): int(m["stasis_level"])
            for m in matches_mes
            if m.get("match_id") and m.get("stasis_level") is not None
        }
        if stasis_por_match:
            parts = (
                sb.table("match_participants")
                .select("match_id")
                .eq("profile_id", str(uid))
                .in_("match_id", list(stasis_por_match.keys()))
                .execute()
                .data or []
            )
            for row in parts:
                mid = str(row.get("match_id") or "")
                if mid in stasis_por_match:
                    max_stasis = max(max_stasis, stasis_por_match[mid])
    except Exception:
        pass

    return min(10, max(0, max_stasis))


def _buscar_amostras_pv_chefe(sb: Client, boss_name: Optional[str]) -> List[dict]:
    """Busca intervalos de PV [pv_piso, pv_teto] já calibrados por baú para o chefe."""
    if not boss_name:
        return []
    try:
        res = (
            sb.table("boss_stasis_hp_samples")
            .select("stasis_level, pv_piso, pv_teto")
            .eq("boss_name", boss_name)
            .execute()
        )
        return res.data or []
    except Exception:
        return []


def _registrar_e_cruzar_estase_nuvem(
    sb: Client,
    boss_name: Optional[str],
    dungeon_name: Optional[str],
    stasis_para_amostra: Optional[int],
    pv_piso: int,
    pv_teto: int,
    match_id: str,
) -> Optional[int]:
    """Grava amostra de PV e cruza se outro Companion do grupo já validou Estase para esta luta."""
    try:
        res = sb.rpc(
            "registrar_amostra_estase_e_cruzar",
            {
                "p_boss_name": boss_name,
                "p_dungeon_name": dungeon_name,
                "p_stasis_level": stasis_para_amostra,
                "p_pv_piso": int(pv_piso or 0),
                "p_pv_teto": int(pv_teto or 0),
                "p_match_id": match_id,
            },
        ).execute()
        dados = res.data if isinstance(res.data, dict) else None
        if dados and dados.get("stasis_level") is not None:
            return int(dados["stasis_level"])
    except Exception:
        pass
    return None


def _buscar_estase_match_existente(sb: Client, match_id: str) -> Tuple[bool, Optional[int]]:
    """Verifica se a partida já foi registrada como PvM ranqueada por outro membro do grupo."""
    try:
        res = (
            sb.table("matches")
            .select("is_ranked_pvm, stasis_level")
            .eq("match_id", match_id)
            .limit(1)
            .execute()
        )
        if res.data:
            row = res.data[0]
            stasis = int(row["stasis_level"]) if row.get("stasis_level") is not None else None
            return bool(row.get("is_ranked_pvm")), stasis
    except Exception:
        pass
    return False, None


def _resolver_metadados_pvm(
    sb: Client,
    combate,
    modo: str,
    df: pd.DataFrame,
    nocautes_dict: dict,
    hash_luta: str,
    uid: Optional[str] = None,
) -> Tuple[bool, bool, str, Optional[int], Optional[str], Optional[int], Optional[int], Optional[str]]:
    is_ranked_local = bool(getattr(combate, "is_ranked_pvm", False))
    adjusted_level = getattr(combate, "adjusted_level", None)
    dungeon_name = getattr(combate, "dungeon_name", None)
    chest_count = int(getattr(combate, "chest_count", 0) or 0)
    token_count = int(getattr(combate, "dungeon_token_count", 0) or 0)

    res_estase: StasisDetectionResult = avaliar_combate_estase(
        modo=modo,
        df_eventos=df,
        nocautes_json=nocautes_dict,
        dungeon_name=dungeon_name,
        chest_count=chest_count,
        dungeon_token_count=token_count,
    )

    dungeon_final = res_estase.dungeon_name or dungeon_name
    adjusted_final = adjusted_level or res_estase.modulated_level
    content_type_final = res_estase.content_type
    boss_max_hp = res_estase.boss_max_hp

    if not res_estase.accepted or str(res_estase.content_type or "").casefold() == "ignored":
        ranked_existente, estase_existente = _buscar_estase_match_existente(sb, hash_luta)
        if ranked_existente or is_ranked_local:
            return (
                True,
                True,
                "OK",
                adjusted_final,
                dungeon_final,
                estase_existente or res_estase.stasis_level,
                boss_max_hp,
                content_type_final or "dungeon",
            )
        return (
            True,
            False,
            "OK (PvM sem ranking)",
            adjusted_final,
            dungeon_final,
            None,
            boss_max_hp,
            content_type_final or "unranked",
        )

    if str(res_estase.boss_name or "").strip().casefold() == "nox":
        if boss_max_hp and 0 < int(boss_max_hp) < _LIMITE_PV_NOX_3_JOGADORES:
            content_type_final = "3_player"
            adjusted_final = 245

    baus_acumulados_mes = _buscar_baus_acumulados_mes_dungeon(
        sb=sb,
        uid=uid,
        dungeon_name=dungeon_final,
        adjusted_level=adjusted_final,
    )
    stasis_por_bau_mensal = (
        min(10, baus_acumulados_mes + chest_count) if chest_count > 0 else None
    )

    inferido_por_calibracao = False
    if chest_count <= 0 and res_estase.boss_name:
        amostras_db = _buscar_amostras_pv_chefe(sb, res_estase.boss_name)
        if amostras_db:
            res_estase = avaliar_combate_estase(
                modo=modo,
                df_eventos=df,
                nocautes_json=nocautes_dict,
                dungeon_name=dungeon_final,
                chest_count=0,
                dungeon_token_count=token_count,
                amostras_db=amostras_db,
            )
            mod_lvl = res_estase.modulated_level or adjusted_final or 0
            if res_estase.stasis_level and res_estase.stasis_level >= 2 and mod_lvl > 0 and not df.empty:
                jogadores_humanos = [
                    p for p in getattr(combate, "participantes", [])
                    if not _eh_entidade_nao_jogavel(p)
                ]
                danos_jogadores = df[(df["Tipo"] == "Dano") & (df["Atacante"].isin(jogadores_humanos))]["Valor"]
                maior_golpe = int(danos_jogadores.max()) if not danos_jogadores.empty else 0
                teto_golpe_modulado = max(650, int(mod_lvl) * 22)
                if 0 < maior_golpe <= teto_golpe_modulado:
                    inferido_por_calibracao = True

    stasis_final = stasis_por_bau_mensal or res_estase.stasis_level

    stasis_amostra = (
        stasis_por_bau_mensal
        if (chest_count >= 1 and stasis_por_bau_mensal and 2 <= stasis_por_bau_mensal <= 10)
        else None
    )
    estase_cruzado = _registrar_e_cruzar_estase_nuvem(
        sb=sb,
        boss_name=res_estase.boss_name,
        dungeon_name=dungeon_final,
        stasis_para_amostra=stasis_amostra,
        pv_piso=res_estase.pv_piso,
        pv_teto=res_estase.pv_teto,
        match_id=hash_luta,
    )

    ranked_existente, estase_existente = _buscar_estase_match_existente(sb, hash_luta)
    is_ranked_final = (
        is_ranked_local
        or (chest_count > 0)
        or inferido_por_calibracao
        or (estase_cruzado is not None)
        or ranked_existente
    )

    if not is_ranked_final:
        return (
            True,
            False,
            "OK (PvM sem ranking)",
            adjusted_final,
            dungeon_final,
            None,
            boss_max_hp,
            content_type_final or "unranked",
        )

    if estase_cruzado is not None and (chest_count <= 0 or estase_cruzado > (stasis_final or 0)):
        stasis_final = estase_cruzado
    elif estase_existente is not None and (chest_count <= 0 or estase_existente > (stasis_final or 0)):
        stasis_final = estase_existente

    return (
        True,
        True,
        "OK",
        adjusted_final,
        dungeon_final,
        stasis_final,
        boss_max_hp,
        content_type_final,
    )


def _sincronizar_modelo_canonico(
    sb,
    combate,
    uid: str,
    hash_luta: str,
    modo: str,
    config_times: Dict[str, str],
    config_classes: Dict[str, str],
    scores_mvp: Dict[str, float],
    detalhes_papel: Dict[str, str],
    mvp_jogador: Optional[str],
    svp_jogador: Optional[str],
    time_vencedor: Optional[str],
    mapa_donos: Dict[str, Optional[str]],
    metricas: Dict[str, Dict[str, int]],
    qualidade,
    stasis_level: Optional[int] = None,
    boss_max_hp: Optional[int] = None,
    content_type: Optional[str] = None,
    dungeon_name_override: Optional[str] = None,
    adjusted_level_override: Optional[int] = None,
    is_ranked_pvm_override: Optional[bool] = None,
) -> None:
    """Replica a partida no modelo canônico e propaga falhas ao fluxo de ingestão."""
    servidor_por_perfil: Dict[str, str] = {}
    perfis_ids = list({pid for pid in mapa_donos.values() if pid})
    if perfis_ids:
        resposta = sb.table("profiles").select("id, servidor").in_("id", perfis_ids).execute()
        servidor_por_perfil = {
            str(perfil["id"]): perfil.get("servidor") or "Ogrest"
            for perfil in (resposta.data or [])
        }

    ids_personagens: Dict[str, str] = {}
    for participante in combate.participantes:
        profile_id = mapa_donos.get(participante)
        if not profile_id:
            continue
        nome = participante.strip()
        classe = config_classes.get(participante, "Desconhecida")
        servidor = servidor_por_perfil.get(str(profile_id), "Ogrest")
        if str(profile_id) == str(uid):
            resposta = sb.table("characters").upsert({
                "profile_id": profile_id,
                "name": nome,
                "class_name": classe,
                "server": servidor,
            }, on_conflict="profile_id,name,server").execute()
            if resposta.data:
                ids_personagens[nome] = resposta.data[0]["id"]
        else:
            resposta = (
                sb.table("characters")
                .select("id")
                .eq("profile_id", profile_id)
                .eq("name", nome)
                .eq("server", servidor)
                .limit(1)
                .execute()
            )
            if resposta.data:
                ids_personagens[nome] = resposta.data[0]["id"]

    df = combate.df
    turnos_tot = int(df["Turno"].max()) if not df.empty else 1
    is_ranked_pvm = (
        is_ranked_pvm_override
        if is_ranked_pvm_override is not None
        else bool(getattr(combate, "is_ranked_pvm", False))
    )
    adjusted_level = (
        adjusted_level_override
        if adjusted_level_override is not None
        else getattr(combate, "adjusted_level", None)
    )
    dungeon_name = dungeon_name_override or getattr(combate, "dungeon_name", None)

    payload_match = {
        "match_id": hash_luta,
        "match_type": modo,
        "winner_team": time_vencedor,
        "turn_count": turnos_tot,
        "sent_by": uid,
        "is_public": True,
        "parser_version": getattr(combate, "parser_version", "1.4"),
        "schema_version": "1.0",
        "confidence_score": qualidade.confidence,
        "is_ranked_pvm": is_ranked_pvm,
        "adjusted_level": adjusted_level,
        "dungeon_name": dungeon_name,
        "stasis_level": stasis_level,
        "boss_max_hp": boss_max_hp,
        "content_type": content_type,
        "telemetry_json": df.to_dict(orient="records"),
        "classes_json": config_classes,
        "knockouts_json": {k: int(v) for k, v in combate.nocautes_turnos.items()},
    }
    ts_combate = getattr(combate, "match_timestamp", None) or getattr(combate, "criado_em", None)
    if ts_combate:
        payload_match["match_timestamp"] = str(ts_combate)

    sb.table("matches").upsert(payload_match, on_conflict="match_id").execute()

    linhas_canonicas = []
    for participante in combate.participantes:
        linhas_canonicas.append({
            "match_id": hash_luta,
            "profile_id": mapa_donos.get(participante),
            "character_id": ids_personagens.get(participante),
            "character_name": participante,
            "team": config_times.get(participante, "Azul"),
            "class_name": config_classes.get(participante, "Desconhecida"),
            "score_mvp": float(scores_mvp.get(participante, 0.0)),
            "role": detalhes_papel.get(participante, "Destaque"),
            "is_mvp": participante == mvp_jogador,
            "is_svp": participante == svp_jogador,
            "damage": metricas["damage"][participante],
            "healing": metricas["healing"][participante],
            "armor": metricas["armor"][participante],
        })
    if linhas_canonicas:
        sb.table("match_participants").upsert(
            linhas_canonicas,
            on_conflict="match_id,character_name",
        ).execute()


def salvar_combate_nuvem(
    combate,
    modo: str,
    config_times: Dict[str, str],
    config_classes: Dict[str, str],
    scores_mvp: Dict[str, float],
    detalhes_papel: Dict[str, str],
    mvp_jogador: Optional[str],
    svp_jogador: Optional[str],
    time_vencedor: Optional[str],
    user_session: dict,
) -> Tuple[bool, str]:
    """
    Salva o combate no Supabase (requer usuário logado):
    - Partidas PvP e PvM Ranqueadas entram no histórico e nos rankings públicos.
    - Combates PvM comuns / sem ranking são salvos com `is_ranked_pvm=False` para a aba 'Sem Ranking'.
    """
    sb = get_supabase_client()
    if not sb or not user_session:
        return False, "Faça login para enviar partidas ao repositório."

    uid = user_session.get("id") or user_session.get("user_id")
    if not uid:
        return False, "Faça login para enviar partidas ao repositório."

    if user_session.get("access_token"):
        sb.postgrest.auth(user_session["access_token"])

    df = combate.df
    participantes = combate.participantes
    hash_luta = combate.match_id or gerar_hash_luta(df, participantes)

    config_classes = {
        p: (
            "Desconhecida"
            if eh_chefe_pvm(p) or eh_monstro_ou_invocacao(p) or eh_monstro_comum(p)
            else config_classes.get(p, "Desconhecida")
        )
        for p in participantes
    }
    tipo_detectado = classificar_tipo_combate(config_classes, modo)
    eh_pvm = (
        tipo_detectado == "PvM"
        or str(modo or "").strip().casefold() == "pvm"
        or (tipo_detectado == "Ignorado" and _eh_combate_pvm_valido(participantes, config_classes, modo))
    )
    if eh_pvm:
        modo = "PvM"
        eventos_lista = df.to_dict(orient="records") if not df.empty else []
        times_pvm = times_padrao_pvm(participantes, config_classes, eventos_lista)
        config_times = {p: times_pvm.get(p, "Azul") for p in participantes}

    nocautes_dict = getattr(combate, "nocautes_turnos", {}) or {}
    time_vencedor = _resolver_vencedor_definitivo(
        combate,
        participantes,
        config_times,
        nocautes_dict,
        time_vencedor,
        df,
        modo,
    )

    if not mvp_jogador:
        mvp_jogador, svp_jogador = identificar_mvp_e_svp(
            participantes, config_times, scores_mvp, time_vencedor, combate.nocauteados
        )

    metricas = {
        "damage": soma_jogador(df, "Dano", "Atacante", participantes),
        "healing": soma_jogador(df, "Cura", "Atacante", participantes),
        "armor": soma_jogador(df, "Armadura", "Atacante", participantes),
    }

    from services.data_quality import analisar_integridade
    qualidade = analisar_integridade(
        combate,
        teams=config_times,
        winner_team_id=time_vencedor,
    )
    if not qualidade.valid:
        detalhes = "; ".join(qualidade.errors)
        return False, f"Partida rejeitada pela validação de integridade: {detalhes}"

    is_ranked_pvm = False
    adjusted_level = getattr(combate, "adjusted_level", None)
    dungeon_name = getattr(combate, "dungeon_name", None)
    stasis_level: Optional[int] = None
    boss_max_hp: Optional[int] = None
    content_type: Optional[str] = None

    if modo == "PvM":
        (
            aceito_pvm,
            is_ranked_pvm,
            motivo_pvm,
            adjusted_level,
            dungeon_name,
            stasis_level,
            boss_max_hp,
            content_type,
        ) = _resolver_metadados_pvm(sb, combate, modo, df, nocautes_dict, hash_luta, uid=str(uid))
        if not aceito_pvm:
            return False, motivo_pvm

    mapa_donos = _mapear_donos_participantes(sb, participantes, user_session)
    config_classes = _inferir_classes_comunitarias(
        sb, participantes, config_classes, mapa_donos
    )
    usuario_participou = any(dono == uid for dono in mapa_donos.values())

    combate_id_criado = None
    combate_inserido = False
    match_canonico_preexistente = False
    try:
        existente = sb.table("combates").select("id").eq("match_id", hash_luta).execute().data
        if not existente:
            existente = sb.table("combates").select("id").eq("hash_luta", hash_luta).execute().data
        if existente:
            combate_id = existente[0]["id"]
            campos_atualizacao = {"time_vencedor": time_vencedor}
            if is_ranked_pvm:
                campos_atualizacao.update({
                    "is_ranked_pvm": True,
                    "adjusted_level": adjusted_level,
                    "dungeon_name": dungeon_name,
                    "boss_max_hp": boss_max_hp,
                    "content_type": content_type,
                })
                if stasis_level is not None:
                    campos_atualizacao["stasis_level"] = stasis_level
            sb.table("combates").update(campos_atualizacao).eq("id", combate_id).execute()

            _sincronizar_modelo_canonico(
                sb, combate, uid, hash_luta, modo, config_times, config_classes,
                scores_mvp, detalhes_papel, mvp_jogador, svp_jogador,
                time_vencedor, mapa_donos, metricas, qualidade,
                stasis_level=stasis_level,
                boss_max_hp=boss_max_hp,
                content_type=content_type,
                dungeon_name_override=dungeon_name,
                adjusted_level_override=adjusted_level,
                is_ranked_pvm_override=is_ranked_pvm,
            )
            for p, dono_id in mapa_donos.items():
                if dono_id:
                    sb.table("combate_participantes").update({
                        "user_id": dono_id
                    }).eq("combate_id", combate_id).eq("nome_personagem", p).is_("user_id", "null").execute()
            if usuario_participou:
                return True, "Partida já estava registrada no servidor e foi vinculada à sua conta!"
            return True, "Luta assistida já estava registrada no repositório global!"

        match_canonico_preexistente = bool(
            sb.table("matches").select("match_id").eq("match_id", hash_luta).execute().data
        )
        turnos_tot = int(df["Turno"].max()) if not df.empty else 1
        resultado_insert = sb.table("combates").insert({
            "hash_luta": hash_luta,
            "match_id": hash_luta,
            "parser_version": getattr(combate, "parser_version", "1.4"),
            "schema_version": "1.0",
            "confidence_score": qualidade.confidence,
            "quality_errors": qualidade.errors,
            "quality_warnings": qualidade.warnings,
            "titulo": combate.titulo,
            "modo": modo,
            "turnos": turnos_tot,
            "time_vencedor": time_vencedor,
            "enviado_por": uid,
            "is_ranked_pvm": is_ranked_pvm,
            "adjusted_level": adjusted_level,
            "dungeon_name": dungeon_name,
            "stasis_level": stasis_level,
            "boss_max_hp": boss_max_hp,
            "content_type": content_type,
            "eventos_json": df.to_dict(orient="records"),
            "classes_json": config_classes,
            "nocautes_json": {k: int(v) for k, v in nocautes_dict.items()},
        }).execute()
        combate_inserido = True
        novo_combate = resultado_insert.data or sb.table("combates").select("id").eq(
            "match_id", hash_luta
        ).eq("enviado_por", uid).execute().data
        if not novo_combate:
            raise RuntimeError("A partida legada foi inserida, mas não foi possível recuperar seu id.")
        combate_id = novo_combate[0]["id"]
        combate_id_criado = combate_id

        linhas_part = []
        for p in participantes:
            linhas_part.append({
                "combate_id": combate_id,
                "user_id": mapa_donos.get(p),
                "nome_personagem": p,
                "classe": config_classes.get(p, "Desconhecida"),
                "time": config_times.get(p, "Azul"),
                "score_mvp": float(scores_mvp.get(p, 0.0)),
                "papel": detalhes_papel.get(p, "Destaque"),
                "is_mvp": p == mvp_jogador,
                "is_svp": p == svp_jogador,
                "dano": metricas["damage"][p],
                "cura": metricas["healing"][p],
                "armadura": metricas["armor"][p],
            })

        sb.table("combate_participantes").insert(linhas_part).execute()
        _sincronizar_modelo_canonico(
            sb, combate, uid, hash_luta, modo, config_times, config_classes,
            scores_mvp, detalhes_papel, mvp_jogador, svp_jogador,
            time_vencedor, mapa_donos, metricas, qualidade,
            stasis_level=stasis_level,
            boss_max_hp=boss_max_hp,
            content_type=content_type,
            dungeon_name_override=dungeon_name,
            adjusted_level_override=adjusted_level,
            is_ranked_pvm_override=is_ranked_pvm,
        )

        if usuario_participou:
            return True, "Partida salva com sucesso no seu histórico!"
        return True, "Luta assistida salva no repositório global e vinculada aos jogadores!"
    except Exception as e:
        erros_limpeza = []
        if combate_inserido:
            if not match_canonico_preexistente:
                for tabela, coluna, valor in (
                    ("match_participants", "match_id", hash_luta),
                    ("matches", "match_id", hash_luta),
                ):
                    try:
                        sb.table(tabela).delete().eq(coluna, valor).execute()
                    except Exception as erro_limpeza:
                        erros_limpeza.append(f"{tabela}: {erro_limpeza}")
            if combate_id_criado:
                try:
                    sb.table("combate_participantes").delete().eq("combate_id", combate_id_criado).execute()
                except Exception as erro_limpeza:
                    erros_limpeza.append(f"combate_participantes: {erro_limpeza}")
                try:
                    sb.table("combates").delete().eq("id", combate_id_criado).execute()
                except Exception as erro_limpeza:
                    erros_limpeza.append(f"combates: {erro_limpeza}")
            else:
                try:
                    sb.table("combates").delete().eq("match_id", hash_luta).eq("enviado_por", uid).execute()
                except Exception as erro_limpeza:
                    erros_limpeza.append(f"combates: {erro_limpeza}")

        mensagem = f"Erro ao salvar no banco: {e}"
        if erros_limpeza:
            mensagem += " A compensação da gravação parcial também falhou: " + "; ".join(erros_limpeza)
        return False, mensagem


def processar_e_salvar_combate_bruto(
    combate,
    pesos_mvp: dict,
    user_session: dict,
) -> Tuple[bool, str]:
    """Classifica times, calcula MVP/SVP e persiste o combate extraído do log."""
    parts = getattr(combate, "participantes", None) or []
    df = getattr(combate, "df", None)
    if df is None or df.empty or len(parts) < 2:
        return False, "Combate sem eventos ou participantes suficientes."

    classes_c = {p: combate.classes.get(p, "Desconhecida") for p in parts}
    tipo_raw = classificar_tipo_combate(classes_c, getattr(combate, "mode", None))
    eh_pvm = (
        tipo_raw == "PvM"
        or str(getattr(combate, "mode", "") or "").strip().casefold() == "pvm"
        or (tipo_raw == "Ignorado" and _eh_combate_pvm_valido(parts, classes_c, getattr(combate, "mode", "")))
    )
    tipo_c = "PvM" if eh_pvm else tipo_raw
    eventos_lista = df.to_dict(orient="records")

    times_c = (
        times_padrao_pvm(parts, classes_c, eventos_lista)
        if tipo_c == "PvM"
        else {p: ("Azul" if i % 2 == 0 else "Vermelho") for i, p in enumerate(parts)}
    )

    sc_mvp, det_papel = calcular_pontuacao_mvp(df, parts, combate.nocauteados, pesos_mvp, times_c)
    vencedor_bruto = detectar_time_vencedor(parts, times_c, combate.nocauteados, "Auto (Detectar por K.O.)")
    vencedor_c = _resolver_vencedor_definitivo(
        combate, parts, times_c, combate.nocautes_turnos, vencedor_bruto, df, tipo_c
    )
    mvp_j, svp_j = identificar_mvp_e_svp(parts, times_c, sc_mvp, vencedor_c, combate.nocauteados)

    return salvar_combate_nuvem(
        combate,
        tipo_c,
        times_c,
        classes_c,
        sc_mvp,
        det_papel,
        mvp_j,
        svp_j,
        vencedor_c,
        user_session,
    )


def buscar_logs_pendentes_usuario(user_session: dict) -> List[dict]:
    sb = get_supabase_client()
    if not sb or not user_session:
        return []
    if user_session.get("access_token"):
        sb.postgrest.auth(user_session["access_token"])
    uid = user_session.get("id") or user_session.get("user_id")
    if not uid:
        return []
    try:
        res = (
            sb.table("logs_pendentes")
            .select("id, linhas_combate")
            .eq("user_id", uid)
            .eq("processado", False)
            .order("criado_em", desc=False)
            .limit(20)
            .execute()
        )
        return res.data or []
    except Exception:
        return []


def marcar_log_pendente_processado(log_id: str, user_session: dict):
    sb = get_supabase_client()
    if not sb or not user_session:
        return
    if user_session.get("access_token"):
        sb.postgrest.auth(user_session["access_token"])
    try:
        sb.table("logs_pendentes").update({"processado": True}).eq("id", log_id).execute()
    except Exception:
        pass
