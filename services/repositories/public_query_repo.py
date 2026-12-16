from typing import Dict, Iterable, List, Optional

from analytics.event_normalizer import normalizar_eventos, normalizar_nome_personagem
from services.class_detector import (
    classificar_tipo_combate,
    deduzir_vencedor_por_eliminacao,
    eh_chefe_pvm,
    eh_companheiro,
    eh_monstro_comum,
    eh_monstro_ou_invocacao,
    inferir_classes_por_eventos,
    times_padrao_pvm,
)
from services.mvp import identificar_mvp_e_svp
from services.repositories._shared import get_supabase_client

LIMITE_HISTORICO_SEM_RANKING = 20

MATCH_SELECT_COLUMNS = (
    "match_id, match_type, winner_team, turn_count, match_timestamp, "
    "is_ranked_pvm, adjusted_level, stasis_level, dungeon_name, "
    "telemetry_json, classes_json, knockouts_json, is_public, sent_by"
)
PUBLIC_PROFILE_COLUMNS = "id, nickname_wakfu, ankama_tag, personagens, servidor, elo_pvp"
PARTICIPANT_SUMMARY_COLS = "match_id, profile_id, character_name, team, class_name, role, score_mvp, is_mvp, is_svp"
PARTICIPANT_FULL_COLS = f"{PARTICIPANT_SUMMARY_COLS}, damage, healing, armor"
_IN_QUERY_CHUNK_SIZE = 150


def _dividir_em_lotes(itens: List[str], tamanho: int = _IN_QUERY_CHUNK_SIZE) -> Iterable[List[str]]:
    for idx in range(0, len(itens), tamanho):
        yield itens[idx : idx + tamanho]


def _filtrar_partidas_com_visibilidade_publica(sb, partidas: List[dict]) -> List[dict]:
    return [partida for partida in partidas if partida.get("is_public") is True]


def _eh_entidade_pvm(nome: str) -> bool:
    return bool(
        nome
        and (
            eh_chefe_pvm(nome)
            or eh_monstro_ou_invocacao(nome)
            or eh_monstro_comum(nome)
            or eh_companheiro(nome)
        )
    )


def _eh_combate_pvm_valido(
    participantes: List[dict],
    partida: Optional[dict] = None,
    classes: Optional[Dict[str, str]] = None,
) -> bool:
    nomes = [str(p.get("character_name") or "").strip() for p in (participantes or []) if p.get("character_name")]
    if len(nomes) < 2:
        return False

    modo_salvo = str((partida or {}).get("match_type") or "").strip().casefold()
    if modo_salvo == "pvm":
        return True

    tem_mob_ou_boss = any(_eh_entidade_pvm(nome) for nome in nomes)
    if not tem_mob_ou_boss and classes:
        tem_mob_ou_boss = any(
            str(cls or "").strip().casefold() in {"monstro", "chefe", "boss", "companheiro"}
            for cls in classes.values()
        )
    tem_jogador = any(not _eh_entidade_pvm(nome) for nome in nomes)
    return tem_mob_ou_boss and tem_jogador


def _partida_eh_ignorada(
    participantes: List[dict],
    partida: Optional[dict] = None,
    somente_ranked_pvm: bool = True,
) -> bool:
    classes = {
        normalizar_nome_personagem(p.get("character_name")): str(p.get("class_name") or "Desconhecida")
        for p in (participantes or [])
        if p.get("character_name")
    }
    if not classes:
        return True

    tipo = classificar_tipo_combate(classes, (partida or {}).get("match_type"))
    if tipo == "Ignorado":
        if not somente_ranked_pvm and _eh_combate_pvm_valido(participantes, partida, classes):
            return False
        return True

    return bool(somente_ranked_pvm and tipo == "PvM" and not (partida or {}).get("is_ranked_pvm"))


def _reconciliar_partida_salva(partida: dict) -> dict:
    parts = partida.get("participants") or []
    nomes = [str(p["character_name"]) for p in parts if p.get("character_name")]
    if not nomes:
        return partida

    classes_json = partida.get("classes_json") if isinstance(partida.get("classes_json"), dict) else {}
    classes = {
        str(p["character_name"]): str(classes_json.get(p["character_name"]) or p.get("class_name") or "Desconhecida")
        for p in parts
        if p.get("character_name")
    }

    eventos_brutos = partida.get("telemetry_json")
    eventos = normalizar_eventos(eventos_brutos, parts) if eventos_brutos else []
    if eventos:
        classes = inferir_classes_por_eventos(classes, eventos)

    tipo_detectado = classificar_tipo_combate(classes, partida.get("match_type"))
    tem_pvm = (
        tipo_detectado in {"PvM", "Ignorado"}
        or str(partida.get("match_type") or "").strip().casefold() == "pvm"
        or any(_eh_entidade_pvm(n) for n in nomes)
    )
    if tem_pvm:
        partida["match_type"] = "PvM"
        times = times_padrao_pvm(nomes, classes, eventos or None)
    else:
        times = {str(p["character_name"]): (p.get("team") or "Azul") for p in parts if p.get("character_name")}

    for p in parts:
        nome = p.get("character_name")
        if nome in classes:
            p["class_name"] = classes[nome]
        if nome in times:
            p["team"] = times[nome]

    partida["classes_json"] = classes

    ko_raw = partida.get("knockouts_json")
    nocauteados = set(ko_raw.keys()) if isinstance(ko_raw, dict) else set(ko_raw or [])

    winner = deduzir_vencedor_por_eliminacao(nomes, times, nocauteados, partida.get("winner_team"))
    if winner not in {"Azul", "Vermelho"}:
        vivos_azul = sum(1 for n in nomes if times.get(n) == "Azul" and n not in nocauteados)
        vivos_verm = sum(1 for n in nomes if times.get(n) == "Vermelho" and n not in nocauteados)
        if vivos_azul != vivos_verm:
            winner = "Azul" if vivos_azul > vivos_verm else "Vermelho"
        else:
            dano_azul = sum(int(p.get("damage") or 0) for p in parts if times.get(p.get("character_name")) == "Azul")
            dano_verm = sum(int(p.get("damage") or 0) for p in parts if times.get(p.get("character_name")) == "Vermelho")
            winner = "Azul" if dano_azul >= dano_verm else "Vermelho"

    partida["winner_team"] = winner
    if not any(p.get("is_mvp") for p in parts):
        scores = {str(p["character_name"]): float(p.get("score_mvp") or 0.0) for p in parts if p.get("character_name")}
        mvp, svp = identificar_mvp_e_svp(nomes, times, scores, winner, nocauteados)
        for p in parts:
            nome = p.get("character_name")
            p["is_mvp"] = bool(mvp and nome == mvp)
            p["is_svp"] = bool(svp and nome == svp)

    return partida


def _enriquecer_participantes_com_perfis(sb, rows: List[dict]) -> None:
    """Resolve `profile_id` faltantes e anexa `ankama_tag` sob demanda apenas para os participantes atuais."""
    if not rows:
        return

    mapa_nome_pid: Dict[str, str] = {}
    mapa_pid_tag: Dict[str, str] = {}
    nomes_sem_pid = sorted({
        str(r.get("character_name") or "").strip()
        for r in rows
        if not r.get("profile_id")
        and r.get("character_name")
        and not _eh_entidade_pvm(str(r.get("character_name") or "").strip())
    })

    if nomes_sem_pid:
        try:
            for lote_nomes in _dividir_em_lotes(nomes_sem_pid):
                chars = (
                    sb.table("characters")
                    .select("profile_id, name")
                    .in_("name", lote_nomes)
                    .execute()
                    .data or []
                )
                for c in chars:
                    pid = str(c.get("profile_id") or "").strip()
                    chave = normalizar_nome_personagem(c.get("name"))
                    if pid and chave:
                        mapa_nome_pid[chave] = pid
        except Exception:
            pass

    pids_alvo = sorted({
        *(str(r.get("profile_id") or "").strip() for r in rows if r.get("profile_id")),
        *mapa_nome_pid.values(),
    })

    if pids_alvo:
        try:
            for lote_pids in _dividir_em_lotes(pids_alvo):
                perfis = (
                    sb.table("public_profiles")
                    .select("id, ankama_tag")
                    .in_("id", lote_pids)
                    .execute()
                    .data or []
                )
                for p in perfis:
                    pid = str(p.get("id") or "").strip()
                    tag = str(p.get("ankama_tag") or "").strip()
                    if pid and tag:
                        mapa_pid_tag[pid] = tag
        except Exception:
            pass

    for row in rows:
        pid = str(row.get("profile_id") or "").strip()
        if not pid and row.get("character_name"):
            pid = mapa_nome_pid.get(normalizar_nome_personagem(row.get("character_name")), "")
            if pid:
                row["profile_id"] = pid
        if pid and not row.get("ankama_tag") and pid in mapa_pid_tag:
            row["ankama_tag"] = mapa_pid_tag[pid]


def _agrupar_participantes_por_match(sb, match_ids: List[str], colunas: str) -> Dict[str, List[dict]]:
    if not match_ids:
        return {}

    ids_unicos = list(dict.fromkeys(mid for mid in match_ids if mid))
    rows: List[dict] = []
    for lote in _dividir_em_lotes(ids_unicos):
        lote_rows = sb.table("match_participants").select(colunas).in_("match_id", lote).execute().data or []
        rows.extend(lote_rows)

    _enriquecer_participantes_com_perfis(sb, rows)
    por_match: Dict[str, List[dict]] = {}
    for row in rows:
        por_match.setdefault(row.get("match_id"), []).append(row)
    return por_match


def buscar_partidas_publicas(limite: int = 12, somente_ranked_pvm: bool = True) -> List[dict]:
    sb = get_supabase_client()
    if not sb:
        return []
    try:
        teto_consulta = max(1, min(int(limite) * 3, 1000))
        partidas = (
            sb.table("matches")
            .select(MATCH_SELECT_COLUMNS)
            .eq("is_public", True)
            .order("match_timestamp", desc=True)
            .limit(teto_consulta)
            .execute()
            .data or []
        )
        partidas = _filtrar_partidas_com_visibilidade_publica(sb, partidas)
        match_ids = [p["match_id"] for p in partidas if p.get("match_id")]
        if not match_ids:
            return []

        por_partida = _agrupar_participantes_por_match(sb, match_ids, PARTICIPANT_SUMMARY_COLS)
        validas = []
        for partida in partidas:
            parts = por_partida.get(partida.get("match_id"), [])
            partida["participants"] = parts
            partida = _reconciliar_partida_salva(partida)
            if _partida_eh_ignorada(parts, partida, somente_ranked_pvm=somente_ranked_pvm):
                continue
            validas.append(partida)
            if len(validas) >= limite:
                break
        return validas
    except Exception:
        return []


def carregar_partida_publica(match_id: str) -> Optional[dict]:
    sb = get_supabase_client()
    if not sb or not match_id:
        return None
    try:
        res = (
            sb.table("matches")
            .select(f"{MATCH_SELECT_COLUMNS}, schema_version")
            .eq("match_id", str(match_id).strip())
            .limit(1)
            .execute()
        )
        if not res.data:
            return None
        partida = res.data[0]
        if not _filtrar_partidas_com_visibilidade_publica(sb, [partida]):
            return None
        parts = (
            sb.table("match_participants")
            .select(PARTICIPANT_FULL_COLS)
            .eq("match_id", partida["match_id"])
            .execute()
            .data or []
        )
        _enriquecer_participantes_com_perfis(sb, parts)
        partida["participants"] = parts
        return _reconciliar_partida_salva(partida)
    except Exception:
        return None


def buscar_perfis_publicos(termo: str, servidor: str = "", limite: int = 20) -> List[dict]:
    sb = get_supabase_client()
    if not sb or not termo.strip():
        return []
    termo_like = f"%{termo.strip()}%"
    perfis: Dict[str, dict] = {}
    nomes_cobertos = set()

    def _registrar_perfil(perfil: dict, chars_extra: Optional[List[str]] = None):
        pid = perfil.get("id")
        if not pid:
            return
        existente = perfis.get(pid)
        copia = dict(existente) if existente else {**perfil, "is_registrado": perfil.get("is_registrado", True)}
        lista_chars = [dict(c) for c in (copia.get("personagens") or []) if isinstance(c, dict)]
        nomes_atuais = {normalizar_nome_personagem(c.get("nome")) for c in lista_chars if c.get("nome")}

        for nome_extra in (chars_extra or []):
            chave_extra = normalizar_nome_personagem(nome_extra)
            if chave_extra and chave_extra not in nomes_atuais:
                lista_chars.append({"nome": nome_extra, "classe": "Desconhecida"})
                nomes_atuais.add(chave_extra)

        copia["personagens"] = lista_chars
        perfis[pid] = copia
        if copia.get("nickname_wakfu"):
            nomes_cobertos.add(normalizar_nome_personagem(copia["nickname_wakfu"]))
        for c in lista_chars:
            if c.get("nome"):
                nomes_cobertos.add(normalizar_nome_personagem(c["nome"]))

    try:
        for campo in ("nickname_wakfu", "ankama_tag"):
            q = sb.table("public_profiles").select(PUBLIC_PROFILE_COLUMNS).ilike(campo, termo_like)
            if servidor:
                q = q.eq("servidor", servidor)
            for perfil in (q.limit(limite).execute().data or []):
                _registrar_perfil(perfil)

        q_char = sb.table("characters").select("profile_id, name, server").ilike("name", termo_like)
        rows_char = q_char.limit(limite * 2).execute().data or []
        chars_por_pid: Dict[str, List[str]] = {}
        for r in rows_char:
            pid = r.get("profile_id")
            srv_char = str(r.get("server") or "").strip()
            if not pid:
                continue
            if servidor and srv_char and srv_char.casefold() != servidor.casefold():
                continue
            chars_por_pid.setdefault(pid, []).append(str(r.get("name") or "").strip())

        if chars_por_pid:
            q_perf = sb.table("public_profiles").select(PUBLIC_PROFILE_COLUMNS).in_("id", list(chars_por_pid.keys()))
            if servidor:
                q_perf = q_perf.eq("servidor", servidor)
            for perfil in (q_perf.limit(limite).execute().data or []):
                _registrar_perfil(perfil, chars_extra=chars_por_pid.get(perfil.get("id")))
    except Exception:
        pass

    try:
        mp_rows = (
            sb.table("match_participants")
            .select("character_name, class_name")
            .ilike("character_name", termo_like)
            .limit(60)
            .execute()
            .data or []
        )
        agrupado: Dict[str, dict] = {}
        for row in mp_rows:
            c_nome = str(row.get("character_name") or "").strip()
            chave = normalizar_nome_personagem(c_nome)
            if not c_nome or chave in nomes_cobertos:
                continue
            atual = agrupado.setdefault(chave, {"nome": c_nome, "classe": "Desconhecida"})
            if atual["classe"] == "Desconhecida" and row.get("class_name"):
                atual["classe"] = row["class_name"]

        for chave, info in agrupado.items():
            if len(perfis) >= limite:
                break
            nomes_cobertos.add(chave)
            perfis[f"char:{info['nome']}"] = {
                "id": f"char:{info['nome']}",
                "nickname_wakfu": info["nome"],
                "ankama_tag": None,
                "personagens": [{"nome": info["nome"], "classe": info["classe"]}],
                "servidor": servidor or "Ogrest",
                "elo_pvp": 1000,
                "is_registrado": False,
            }
    except Exception:
        pass

    return list(perfis.values())[:limite]


def carregar_perfil_publico(nome: str, servidor: str = "") -> Optional[dict]:
    perfis = sorted(
        buscar_perfis_publicos(nome, servidor, limite=50),
        key=lambda p: 0 if p.get("is_registrado", True) else 1,
    )
    alvo = normalizar_nome_personagem(nome)

    for perfil in perfis:
        nomes_chars = {normalizar_nome_personagem(p.get("nome", "")) for p in (perfil.get("personagens") or [])}
        if alvo in nomes_chars:
            return perfil

    return next(
        (p for p in perfis if normalizar_nome_personagem(p.get("nickname_wakfu")) == alvo),
        None,
    )


def carregar_historico_publico(
    profile_id: str,
    limite: int = 40,
    somente_ranked_pvm: bool = True,
    nomes_personagens: Optional[List[str]] = None,
) -> List[dict]:
    sb = get_supabase_client()
    if not sb or not profile_id:
        return []
    try:
        teto = max(1, min(int(limite), 100))
        janela_busca = max(teto * 4, 150)
        participantes_brutos: List[dict] = []

        if str(profile_id).startswith("char:"):
            nome_alvo = str(profile_id)[5:].strip()
            participantes_brutos = (
                sb.table("match_participants")
                .select(f"{PARTICIPANT_FULL_COLS}, created_at")
                .ilike("character_name", nome_alvo)
                .order("created_at", desc=True)
                .limit(janela_busca)
                .execute()
                .data or []
            )
        else:
            participantes_brutos = (
                sb.table("match_participants")
                .select(f"{PARTICIPANT_FULL_COLS}, created_at")
                .eq("profile_id", profile_id)
                .order("created_at", desc=True)
                .limit(janela_busca)
                .execute()
                .data or []
            )
            nomes_conta = {str(n).strip() for n in (nomes_personagens or []) if str(n).strip()}
            try:
                chars_db = sb.table("characters").select("name").eq("profile_id", profile_id).execute().data or []
                for c in chars_db:
                    if c.get("name"):
                        nomes_conta.add(str(c["name"]).strip())
            except Exception:
                pass

            if nomes_conta:
                for lote_nomes in _dividir_em_lotes(sorted(nomes_conta)):
                    extras = (
                        sb.table("match_participants")
                        .select(f"{PARTICIPANT_FULL_COLS}, created_at")
                        .in_("character_name", lote_nomes)
                        .order("created_at", desc=True)
                        .limit(janela_busca)
                        .execute()
                        .data or []
                    )
                    participantes_brutos.extend(extras)

        participantes: List[dict] = []
        vistos = set()
        for row in participantes_brutos:
            mid = row.get("match_id")
            chave = (mid, normalizar_nome_personagem(row.get("character_name")))
            if not mid or chave in vistos:
                continue
            vistos.add(chave)
            participantes.append(row)

        match_ids = list(dict.fromkeys(r["match_id"] for r in participantes if r.get("match_id")))
        if not match_ids:
            return []

        partidas: List[dict] = []
        for lote in _dividir_em_lotes(match_ids):
            lote_partidas = (
                sb.table("matches")
                .select(MATCH_SELECT_COLUMNS)
                .eq("is_public", True)
                .in_("match_id", lote)
                .execute()
                .data or []
            )
            partidas.extend(lote_partidas)

        partidas = _filtrar_partidas_com_visibilidade_publica(sb, partidas)
        por_id = {p["match_id"]: p for p in partidas}
        por_match = _agrupar_participantes_por_match(sb, list(por_id.keys()), PARTICIPANT_FULL_COLS)

        historico = []
        for participante in participantes:
            mid = participante.get("match_id")
            partida = por_id.get(mid)
            if not partida:
                continue
            parts_partida = por_match.get(mid, [])
            partida_copia = {**partida, "participants": [dict(p) for p in parts_partida]}
            partida_copia = _reconciliar_partida_salva(partida_copia)
            if _partida_eh_ignorada(parts_partida, partida_copia, somente_ranked_pvm=somente_ranked_pvm):
                continue

            part_atualizado = dict(participante)
            nome_prop = str(part_atualizado.get("character_name") or "").casefold()
            for p_rec in partida_copia["participants"]:
                if str(p_rec.get("character_name") or "").casefold() == nome_prop:
                    for campo in ("team", "class_name", "is_mvp", "is_svp"):
                        part_atualizado[campo] = p_rec.get(campo, part_atualizado.get(campo))
                    break

            historico.append({**part_atualizado, "match": partida_copia})

        historico.sort(key=lambda item: str((item.get("match") or {}).get("match_timestamp") or ""), reverse=True)

        filtrados = []
        qtd_sem_ranking = 0
        for item in historico:
            match_obj = item.get("match") or {}
            modo_m = str(match_obj.get("match_type") or "").strip().casefold()
            if modo_m == "pvm" and not bool(match_obj.get("is_ranked_pvm")):
                if qtd_sem_ranking >= LIMITE_HISTORICO_SEM_RANKING:
                    continue
                qtd_sem_ranking += 1
            filtrados.append(item)
            if len(filtrados) >= teto:
                break

        return filtrados
    except Exception:
        return []


def obter_perfil_publico(identificador: str, servidor: str = "Ogrest") -> Optional[dict]:
    """Alias retrocompatível que delega para `carregar_perfil_publico`."""
    if not identificador or not identificador.strip():
        return None
    ident = identificador.strip()
    perfil = carregar_perfil_publico(ident, servidor)
    if perfil:
        return {**perfil, "is_publico": True}
    return {
        "id": f"char:{ident}",
        "nickname_wakfu": ident,
        "ankama_tag": "",
        "servidor": servidor,
        "elo_pvp": 1000,
        "personagens": [{"nome": ident, "classe": "Desconhecida"}],
        "is_publico": True,
        "is_registrado": False,
    }
