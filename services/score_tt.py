"""Metodologia oficial do Score TT da tiktatics.gg (inspirada em OP Score / Mobalytics GPI)."""

from dataclasses import dataclass
import math
from typing import Dict, Set, Tuple

import pandas as pd


SCORE_TT_VERSION = "1.0"

DEFAULT_SCORE_TT_WEIGHTS = {
    "dano": 0.8,
    "cura": 0.8,
    "armadura_aliado": 0.6,
    "armadura_sobrevivencia": 0.4,
    "cura_sobrevivencia": 0.4,
    "tanque": 0.5,
    "papm": 4.5,
    "res": 0.5,
}


@dataclass(frozen=True)
class ScoreTTBreakdown:
    dano: float
    cura_aliada: float
    suporte_armadura: float
    cura_propria_sobrevivencia: float
    armadura_propria_sobrevivencia: float
    tanque: float
    controle: float
    resistencia: float

    @property
    def total_bruto(self) -> float:
        return sum((
            self.dano,
            self.cura_aliada,
            self.suporte_armadura,
            self.cura_propria_sobrevivencia,
            self.armadura_propria_sobrevivencia,
            self.tanque,
            self.controle,
            self.resistencia,
        ))


def _curva_controle_sublinear(papm_removido: int, limite_linear: int = 8) -> float:
    """Aplica peso cheio nos primeiros PA/PM drenados e retorno decrescente no excedente."""
    if papm_removido <= 0:
        return 0.0
    if papm_removido <= limite_linear:
        return float(papm_removido)
    excedente = papm_removido - limite_linear
    return float(limite_linear) + 2.5 * math.sqrt(excedente)


def _fator_escala_combate(df: pd.DataFrame, participantes: list) -> float:
    """
    Normaliza utilidade fixa (PA/PM e RES) pela escala de dano/cura da luta.
    Evita que controle domine lutas curtas/nível baixo ou fique irrelevante no endgame.
    """
    if df.empty or not participantes:
        return 1.0
    df_volume = df[
        (df["Tipo"].isin(["Dano", "Cura"]))
        & (df["Atacante"].isin(participantes))
    ]
    if df_volume.empty:
        return 0.75
    media_por_jogador = float(df_volume["Valor"].sum()) / max(len(participantes), 1)
    return max(0.6, min(1.35, media_por_jogador / 12000.0))


def _calcular_multiplicador_kp_sobrevivencia(
    df: pd.DataFrame,
    participante: str,
    participantes: list,
    nocauteados: Set[str],
    config_times: Dict[str, str],
) -> float:
    """Premia sobrevivência e participação efetiva nos turnos de abate (estilo OP.GG)."""
    if not nocauteados:
        return 1.0

    mult = 1.08 if participante not in nocauteados else 1.0

    meu_time = config_times.get(participante)
    if not meu_time or df.empty or "Turno" not in df.columns:
        return mult

    vitimas_inimigas = [
        v for v in nocauteados
        if v in participantes and config_times.get(v) and config_times.get(v) != meu_time
    ]
    if not vitimas_inimigas:
        return mult

    participacoes = 0
    for vitima in vitimas_inimigas:
        df_ko = df[(df["Tipo"] == "Dano") & (df["Alvo"] == vitima)]
        if df_ko.empty:
            continue
        turno_ko = int(df_ko["Turno"].max())
        janela = df[(df["Turno"] >= max(1, turno_ko - 1)) & (df["Turno"] <= turno_ko)]

        bateu_vitima = not janela[
            (janela["Tipo"] == "Dano")
            & (janela["Atacante"] == participante)
            & (janela["Alvo"] == vitima)
        ].empty
        apoiou_time = not janela[
            (janela["Tipo"].isin(["Cura", "Armadura", "PA_PM_Concedido"]))
            & (janela["Atacante"] == participante)
            & (janela["Alvo"] != participante)
        ].empty

        if bateu_vitima or apoiou_time:
            participacoes += 1

    kp_ratio = participacoes / len(vitimas_inimigas)
    return mult * (1.0 + 0.10 * kp_ratio)


def calcular_score_tt(
    df: pd.DataFrame,
    participantes: list,
    nocauteados: Set[str],
    pesos: Dict[str, float] = None,
    config_times: Dict[str, str] = None,
) -> Tuple[Dict[str, float], Dict[str, str], Dict[str, ScoreTTBreakdown]]:
    """
    Calcula o Score TT como porcentagem relativa dentro da partida.

    Componentes: dano, cura aliada, escudos concedidos, armadura própria,
    dano recebido/escudo absorvido, controle com retorno decrescente,
    remoção de resistência e eficiência de sobrevivência/KP.
    """
    pesos_merged = dict(DEFAULT_SCORE_TT_WEIGHTS)
    if pesos:
        pesos_merged.update(pesos)
    pesos = pesos_merged
    config_times = config_times or {}
    nocauteados = nocauteados or set()

    pontos_brutos: Dict[str, float] = {}
    detalhes_papel: Dict[str, str] = {}
    breakdown: Dict[str, ScoreTTBreakdown] = {}
    fator_escala = _fator_escala_combate(df, participantes)

    def alvo_do_mesmo_time(ator: str, alvo: str) -> bool:
        time_ator = config_times.get(ator)
        time_alvo = config_times.get(alvo)
        return bool(time_ator and time_alvo and time_ator == time_alvo)

    def alvo_inimigo(ator: str, alvo: str) -> bool:
        time_ator = config_times.get(ator)
        time_alvo = config_times.get(alvo)
        return bool(time_ator and time_alvo and time_ator != time_alvo)

    for participante in participantes:
        df_dano = df[(df["Tipo"] == "Dano") & (df["Atacante"] == participante)]
        dano_inimigo = int(sum(
            int(row["Valor"])
            for _, row in df_dano.iterrows()
            if alvo_inimigo(participante, str(row["Alvo"]))
        ))

        df_cura = df[(df["Tipo"] == "Cura") & (df["Atacante"] == participante)]
        cura_aliada = int(sum(
            int(row["Valor"])
            for _, row in df_cura.iterrows()
            if str(row["Alvo"]) != participante
            and alvo_do_mesmo_time(participante, str(row["Alvo"]))
        ))
        cura_propria = int(sum(
            int(row["Valor"])
            for _, row in df_cura.iterrows()
            if str(row["Alvo"]) == participante
        ))

        df_armadura = df[(df["Tipo"] == "Armadura") & (df["Atacante"] == participante)]
        armadura_propria = int(sum(
            int(row["Valor"])
            for _, row in df_armadura.iterrows()
            if str(row["Alvo"]) == participante
        ))
        armadura_aliados = int(sum(
            int(row["Valor"])
            for _, row in df_armadura.iterrows()
            if str(row["Alvo"]) != participante
            and alvo_do_mesmo_time(participante, str(row["Alvo"]))
        ))

        df_dano_recebido = df[(df["Tipo"] == "Dano") & (df["Alvo"] == participante)]
        dano_recebido = int(sum(
            int(row["Valor"])
            for _, row in df_dano_recebido.iterrows()
            if alvo_inimigo(str(row["Atacante"]), participante)
        ))

        df_escudo_quebrado = df[(df["Tipo"] == "Armadura_Quebrada") & (df["Alvo"] == participante)]
        escudo_absorvido = int(sum(
            int(row["Valor"])
            for _, row in df_escudo_quebrado.iterrows()
            if alvo_inimigo(str(row["Atacante"]), participante)
        ))

        df_papm = df[(df["Tipo"] == "PA_PM_Perdido") & (df["Atacante"] == participante)]
        papm_removido = int(sum(
            int(row["Valor"])
            for _, row in df_papm.iterrows()
            if alvo_inimigo(participante, str(row["Alvo"]))
        ))

        df_res = df[(df["Tipo"] == "RES_Removida") & (df["Atacante"] == participante)]
        resistencia_removida = int(sum(
            int(row["Valor"])
            for _, row in df_res.iterrows()
            if alvo_inimigo(participante, str(row["Alvo"]))
        ))

        papm_efetivo = _curva_controle_sublinear(papm_removido)

        componentes = ScoreTTBreakdown(
            dano=float(dano_inimigo / 100.0 * pesos["dano"]),
            cura_aliada=float(cura_aliada / 100.0 * pesos["cura"]),
            suporte_armadura=float(armadura_aliados / 100.0 * pesos["armadura_aliado"]),
            cura_propria_sobrevivencia=float(cura_propria / 100.0 * pesos["cura_sobrevivencia"]),
            armadura_propria_sobrevivencia=float(armadura_propria / 100.0 * pesos["armadura_sobrevivencia"]),
            tanque=float((dano_recebido + escudo_absorvido) / 100.0 * pesos["tanque"]),
            controle=float(papm_efetivo * pesos["papm"] * fator_escala),
            resistencia=float(resistencia_removida * pesos["res"] * fator_escala),
        )

        breakdown[participante] = componentes
        mult_eficiencia = _calcular_multiplicador_kp_sobrevivencia(
            df, participante, participantes, nocauteados, config_times
        )
        pontos_brutos[participante] = componentes.total_bruto * mult_eficiencia

        categorias = {
            "DPT": componentes.dano,
            "Suporte": componentes.cura_aliada + componentes.suporte_armadura,
            "Sobrevivencia": componentes.cura_propria_sobrevivencia + componentes.armadura_propria_sobrevivencia,
            "Tanque": componentes.tanque,
            "Controle / Debuff": componentes.controle + componentes.resistencia,
        }
        detalhes_papel[participante] = max(categorias, key=categorias.get)

    soma = sum(pontos_brutos.values())
    if soma <= 0:
        notas_tt = {participante: 0.0 for participante in participantes}
    else:
        valores_centecimos = {
            participante: int(round(pontos / soma * 100.0 * 100.0))
            for participante, pontos in pontos_brutos.items()
        }
        diferenca = 10000 - sum(valores_centecimos.values())
        if participantes and diferenca:
            participante_maior = max(participantes, key=lambda p: valores_centecimos.get(p, 0))
            valores_centecimos[participante_maior] += diferenca

        notas_tt = {
            participante: valores_centecimos[participante] / 100.0
            for participante in participantes
        }
    return notas_tt, detalhes_papel, breakdown