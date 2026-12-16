from typing import Dict, List
import pandas as pd
from services.icon_cache import obter_icone_magia_b64


def soma_jogador(df: pd.DataFrame, tipo: str, coluna: str, participantes: List[str]) -> Dict[str, int]:
    df_f = df[df["Tipo"] == tipo]
    if df_f.empty:
        return {p: 0 for p in participantes}
    agrupado = df_f.groupby(coluna)["Valor"].sum().to_dict()
    return {p: int(agrupado.get(p, 0)) for p in participantes}


def formatar_milhar_py(valor: float) -> str:
    return f"{int(valor):,}".replace(",", ".")


def calcular_relatorio_magias_jogador(df: pd.DataFrame, participantes: List[str]) -> Dict[str, list]:
    relatorio = {}
    for p in participantes:
        df_p = df[df["Atacante"] == p]
        if df_p.empty:
            relatorio[p] = []
            continue

        magias_lista = []
        for magia, grupo in df_p.groupby("Magia"):
            dano_tot = int(grupo[grupo["Tipo"] == "Dano"]["Valor"].sum())
            dano_max = int(grupo[grupo["Tipo"] == "Dano"]["Valor"].max()) if not grupo[grupo["Tipo"] == "Dano"].empty else 0
            cura_tot = int(grupo[grupo["Tipo"] == "Cura"]["Valor"].sum())
            cura_max = int(grupo[grupo["Tipo"] == "Cura"]["Valor"].max()) if not grupo[grupo["Tipo"] == "Cura"].empty else 0
            armadura_tot = int(grupo[grupo["Tipo"] == "Armadura"]["Valor"].sum())
            papm_gain = int(grupo[grupo["Tipo"].isin(["PA_PM_Gerado", "PA_PM_Concedido"])]["Valor"].sum())
            papm_rem = int(grupo[grupo["Tipo"] == "PA_PM_Perdido"]["Valor"].sum())
            res_rem = int(grupo[grupo["Tipo"] == "RES_Removida"]["Valor"].sum())
            ocorrencias = len(grupo)

            relevancia = (
                dano_tot
                + (cura_tot * 1.2)
                + (armadura_tot * 1.1)
                + ((papm_gain + papm_rem) * 300)
                + (res_rem * 10)
            )

            magias_lista.append({
                "nome": magia,
                "icone": obter_icone_magia_b64(magia) or "",
                "ocorrencias": ocorrencias,
                "dano_tot": dano_tot,
                "dano_max": dano_max,
                "cura_tot": cura_tot,
                "cura_max": cura_max,
                "armadura_tot": armadura_tot,
                "papm_gain": papm_gain,
                "papm_rem": papm_rem,
                "res_rem": res_rem,
                "relevancia": relevancia
            })

        magias_lista.sort(key=lambda x: x["relevancia"], reverse=True)
        relatorio[p] = magias_lista
    return relatorio