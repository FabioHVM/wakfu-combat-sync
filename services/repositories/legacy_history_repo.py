from typing import List, Optional

from analytics.event_normalizer import normalizar_nome_personagem
from services.class_detector import deduzir_vencedor_por_eliminacao, times_padrao_pvm
from services.repositories._shared import get_supabase_client

LIMITE_HISTORICO_SEM_RANKING = 20

_COMBATE_SELECT_COLS = (
    "id, match_id, hash_luta, titulo, modo, turnos, time_vencedor, criado_em, "
    "created_at, is_ranked_pvm, adjusted_level, stasis_level, dungeon_name, "
    "content_type, eventos_json, classes_json, nocautes_json, "
    "combate_participantes(*)"
)


def _chave_ordenacao_historico(registro: dict) -> str:
    combate = registro.get("combates") or {}
    return str(
        combate.get("criado_em")
        or combate.get("created_at")
        or registro.get("created_at")
        or registro.get("id")
        or ""
    )


def _normalizar_vencedor_combate(combate: dict) -> dict:
    if not isinstance(combate, dict) or not combate:
        return combate

    vencedor = str(combate.get("time_vencedor") or "").strip()
    if vencedor in {"Azul", "Vermelho"}:
        return combate

    parts = combate.get("combate_participantes") or []
    nomes = [str(p.get("nome_personagem") or "").strip() for p in parts if p.get("nome_personagem")]
    if not nomes:
        combate["time_vencedor"] = "Azul"
        return combate

    classes = {
        str(p.get("nome_personagem")): str(p.get("classe") or "Desconhecida")
        for p in parts
        if p.get("nome_personagem")
    }
    modo = str(combate.get("modo") or "").strip().casefold()
    if modo == "pvm":
        times = times_padrao_pvm(nomes, classes, combate.get("eventos_json") or None)
    else:
        times = {str(p.get("nome_personagem")): (p.get("time") or "Azul") for p in parts if p.get("nome_personagem")}

    ko_raw = combate.get("nocautes_json")
    nocauteados = set(ko_raw.keys()) if isinstance(ko_raw, dict) else set(ko_raw or [])
    deduzido = deduzir_vencedor_por_eliminacao(nomes, times, nocauteados, vencedor)
    if deduzido in {"Azul", "Vermelho"}:
        combate["time_vencedor"] = deduzido
        return combate

    vivos_azul = sum(1 for n in nomes if times.get(n) == "Azul" and n not in nocauteados)
    vivos_verm = sum(1 for n in nomes if times.get(n) == "Vermelho" and n not in nocauteados)
    if vivos_azul != vivos_verm:
        combate["time_vencedor"] = "Azul" if vivos_azul > vivos_verm else "Vermelho"
        return combate

    dano_azul = sum(int(p.get("dano") or 0) for p in parts if times.get(p.get("nome_personagem")) == "Azul")
    dano_verm = sum(int(p.get("dano") or 0) for p in parts if times.get(p.get("nome_personagem")) == "Vermelho")
    combate["time_vencedor"] = "Azul" if dano_azul >= dano_verm else "Vermelho"
    return combate


def _eh_partida_sem_ranking(combate: dict) -> bool:
    modo = str(combate.get("modo") or "").strip().casefold()
    return modo == "pvm" and not bool(combate.get("is_ranked_pvm"))


def carregar_historico_usuario(
    user_id: str,
    limite: int = 40,
    nomes_personagens: Optional[List[str]] = None,
) -> List[dict]:
    sb = get_supabase_client()
    if not sb or not user_id:
        return []
    try:
        teto = max(1, int(limite))
        janela = max(teto * 3, 120)
        brutos: List[dict] = []

        res_uid = (
            sb.table("combate_participantes")
            .select(f"*, combates({_COMBATE_SELECT_COLS})")
            .eq("user_id", user_id)
            .limit(janela)
            .execute()
        )
        brutos.extend(res_uid.data or [])

        nomes_limpos = sorted({str(n).strip() for n in (nomes_personagens or []) if str(n).strip()})
        if nomes_limpos:
            res_nomes = (
                sb.table("combate_participantes")
                .select(f"*, combates({_COMBATE_SELECT_COLS})")
                .in_("nome_personagem", nomes_limpos)
                .limit(janela)
                .execute()
            )
            brutos.extend(res_nomes.data or [])

        vistos = set()
        dados: List[dict] = []
        for row in brutos:
            combate = row.get("combates") or {}
            if isinstance(combate, dict) and combate:
                _normalizar_vencedor_combate(combate)
            ident_comb = str(combate.get("match_id") or combate.get("id") or row.get("combate_id") or row.get("id") or "")
            chave = (ident_comb, normalizar_nome_personagem(row.get("nome_personagem")))
            if ident_comb and chave in vistos:
                continue
            if ident_comb:
                vistos.add(chave)
            dados.append(row)

        dados.sort(key=_chave_ordenacao_historico, reverse=True)

        filtrados: List[dict] = []
        qtd_sem_ranking = 0
        for row in dados:
            combate = row.get("combates") or {}
            if _eh_partida_sem_ranking(combate):
                if qtd_sem_ranking >= LIMITE_HISTORICO_SEM_RANKING:
                    continue
                qtd_sem_ranking += 1
            filtrados.append(row)
            if len(filtrados) >= teto:
                break

        return filtrados
    except Exception:
        return []


def carregar_combate_por_id(combate_id: str) -> Optional[dict]:
    sb = get_supabase_client()
    if not sb or not combate_id:
        return None
    ident = str(combate_id).strip()
    try:
        res = (
            sb.table("combates")
            .select(_COMBATE_SELECT_COLS)
            .eq("id", ident)
            .limit(1)
            .execute()
        )
        if res.data:
            return _normalizar_vencedor_combate(res.data[0])

        res_match = (
            sb.table("combates")
            .select(_COMBATE_SELECT_COLS)
            .eq("match_id", ident)
            .limit(1)
            .execute()
        )
        return _normalizar_vencedor_combate(res_match.data[0]) if res_match.data else None
    except Exception:
        return None
