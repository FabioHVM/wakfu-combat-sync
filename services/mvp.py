from typing import Dict, List, Optional, Set, Tuple
import pandas as pd

from services.class_detector import (
    deduzir_vencedor_por_eliminacao,
    eh_chefe_pvm,
    eh_monstro_comum,
    eh_monstro_ou_invocacao,
)


def _eh_entidade_pvm(nome: str) -> bool:
    return eh_chefe_pvm(nome) or eh_monstro_ou_invocacao(nome) or eh_monstro_comum(nome)


def detectar_time_vencedor(
    participantes: List[str],
    config_times: Dict[str, str],
    nocauteados: Set[str],
    opcao_manual: str
) -> Optional[str]:
    manual = opcao_manual if opcao_manual in ["Azul", "Vermelho"] else None
    return deduzir_vencedor_por_eliminacao(participantes, config_times, nocauteados, manual)


def calcular_pontuacao_mvp(
    df: pd.DataFrame,
    participantes: List[str],
    nocauteados: Set[str],
    pesos: Dict[str, float],
    config_times: Dict[str, str] = None,
) -> Tuple[Dict[str, float], Dict[str, str]]:
    """Alias legado para calcular_pontuacao_score_tt."""
    return calcular_pontuacao_score_tt(df, participantes, nocauteados, pesos, config_times)


def calcular_pontuacao_score_tt(
    df: pd.DataFrame,
    participantes: List[str],
    nocauteados: Set[str],
    pesos: Dict[str, float],
    config_times: Dict[str, str] = None,
) -> Tuple[Dict[str, float], Dict[str, str]]:
    """API pública do Score TT; mantém nomenclatura compatível com a UI atual."""
    from services.score_tt import calcular_score_tt
    notas, papeis, _ = calcular_score_tt(df, participantes, nocauteados, pesos, config_times)
    return notas, papeis


def identificar_mvp_e_svp(
    participantes: List[str],
    config_times: Dict[str, str],
    scores_mvp: Dict[str, float],
    time_vencedor: Optional[str],
    nocauteados: Optional[Set[str]] = None,
) -> Tuple[Optional[str], Optional[str]]:
    if not scores_mvp:
        return None, None

    nocauteados = nocauteados or set()

    if time_vencedor in ["Azul", "Vermelho"]:
        time_perdedor = "Vermelho" if time_vencedor == "Azul" else "Azul"
        jogadores_venc = [
            p for p in participantes
            if config_times.get(p) == time_vencedor
            and p not in nocauteados
            and not _eh_entidade_pvm(p)
        ]
        jogadores_perd = [
            p for p in participantes
            if config_times.get(p) == time_perdedor
            and not _eh_entidade_pvm(p)
        ]

        if not jogadores_venc:
            jogadores_venc = [
                p for p in participantes
                if config_times.get(p) == time_vencedor
                and not _eh_entidade_pvm(p)
            ]

        mvp = max(jogadores_venc, key=lambda p: scores_mvp.get(p, 0)) if jogadores_venc else None
        svp = max(jogadores_perd, key=lambda p: scores_mvp.get(p, 0)) if jogadores_perd else None
        return mvp, svp

    return None, None