from typing import Dict, List, Set
import pandas as pd
from services.mvp import calcular_pontuacao_mvp
from services.statistics import formatar_milhar_py


def calcular_timeline_mvp(
    df: pd.DataFrame,
    participantes: List[str],
    nocauteados: Set[str],
    pesos: Dict[str, float]
) -> pd.DataFrame:
    turnos_unicos = sorted(df["Turno"].unique())
    if not turnos_unicos:
        return pd.DataFrame()

    ultimo_turno = turnos_unicos[-1]
    registros = []

    for t in turnos_unicos:
        df_ate_t = df[df["Turno"] <= t]
        nocauteados_no_turno = nocauteados if t == ultimo_turno else set()
        scores_t, _ = calcular_pontuacao_mvp(df_ate_t, participantes, nocauteados_no_turno, pesos)

        for p in participantes:
            registros.append({
                "Turno": t,
                "Jogador": p,
                "Valor": scores_t.get(p, 0.0)
            })

    return pd.DataFrame(registros)


def calcular_serie_turnos(
    df: pd.DataFrame,
    aba_escolhida: str,
    participantes: List[str],
    nocauteados: Set[str],
    pesos_mvp: Dict[str, float]
) -> pd.DataFrame:
    if aba_escolhida == "Ranking MVP":
        return calcular_timeline_mvp(df, participantes, nocauteados, pesos_mvp)

    mapa_tipos = {
        "Dano": ["Dano"],
        "Curas": ["Cura"],
        "Armadura": ["Armadura"],
        "PA/PM Ganho": ["PA_PM_Gerado", "PA_PM_Concedido"],
        "PA/PM Removido": ["PA_PM_Perdido"],
        "RES Removida": ["RES_Removida"],
    }
    tipos = mapa_tipos.get(aba_escolhida, [])
    df_f = df[(df["Tipo"].isin(tipos)) & (df["Atacante"].isin(participantes))].copy()
    df_f = df_f.rename(columns={"Atacante": "Jogador"})

    turnos_unicos = sorted(df["Turno"].unique())
    if not turnos_unicos:
        return pd.DataFrame()

    grid = pd.MultiIndex.from_product([turnos_unicos, participantes], names=["Turno", "Jogador"]).to_frame(index=False)
    if df_f.empty:
        grid["Valor"] = 0
        return grid

    agrup = df_f.groupby(["Turno", "Jogador"], as_index=False)["Valor"].sum()
    return pd.merge(grid, agrup, on=["Turno", "Jogador"], how="left").fillna(0)


def extrair_momentos_chave(
    df: pd.DataFrame,
    participantes: List[str],
    config_times: Dict[str, str],
    nocautes_turnos: Dict[str, int]
) -> List[dict]:
    momentos = []
    df_danos = df[(df["Tipo"] == "Dano") & (df["Atacante"].isin(participantes))]
    df_curas = df[(df["Tipo"] == "Cura") & (df["Atacante"].isin(participantes))]
    df_armaduras = df[(df["Tipo"] == "Armadura") & (df["Atacante"].isin(participantes))]
    df_ctrl = df[(df["Tipo"] == "PA_PM_Perdido") & (df["Atacante"].isin(participantes))]

    if not df_danos.empty:
        fb = df_danos.iloc[0]
        fb_detalhe = str(fb.get("Detalhe") or "").strip()
        momentos.append({
            "turno": int(fb["Turno"]),
            "ordem": 1,
            "time": config_times.get(fb["Atacante"], "Azul").lower(),
            "magia": fb["Magia"],
            "emoji": "🩸",
            "tag": '<span class="tl-tag tl-tag-fb">First Blood</span>',
            "titulo": f"<b>{fb['Atacante']}</b> abriu contra <b>{fb['Alvo']}</b> ({formatar_milhar_py(fb['Valor'])} PV)",
            "sub": f"{fb['Magia']} ({fb_detalhe})" if fb_detalhe else str(fb["Magia"]),
        })

        limiar_dano = df_danos["Valor"].quantile(0.75)
        top_danos = df_danos[df_danos["Valor"] >= max(limiar_dano, 500)].nlargest(4, "Valor")
        fb_idx = df_danos.index[0]
        for idx, row in top_danos.iterrows():
            if idx == fb_idx and len(df_danos) > 1:
                continue
            row_detalhe = str(row.get("Detalhe") or "").strip()
            momentos.append({
                "turno": int(row["Turno"]),
                "ordem": 2,
                "time": config_times.get(row["Atacante"], "Azul").lower(),
                "magia": row["Magia"],
                "emoji": "💥",
                "tag": '<span class="tl-tag tl-tag-burst">Burst</span>',
                "titulo": f"<b>{row['Atacante']}</b> causou <b>{formatar_milhar_py(row['Valor'])} PV</b> em <b>{row['Alvo']}</b>",
                "sub": f"{row['Magia']} ({row_detalhe})" if row_detalhe else str(row["Magia"]),
            })

    if not df_curas.empty:
        top_curas = df_curas[df_curas["Valor"] >= 400].nlargest(2, "Valor")
        for _, row in top_curas.iterrows():
            alvo_txt = "si mesmo" if row["Atacante"] == row["Alvo"] else f"<b>{row['Alvo']}</b>"
            momentos.append({
                "turno": int(row["Turno"]),
                "ordem": 3,
                "time": config_times.get(row["Atacante"], "Azul").lower(),
                "magia": row["Magia"],
                "emoji": "💚",
                "tag": '<span class="tl-tag tl-tag-cura">Cura</span>',
                "titulo": f"<b>{row['Atacante']}</b> curou <b>+{formatar_milhar_py(row['Valor'])} PV</b> em {alvo_txt}",
                "sub": f"{row['Magia']}"
            })

    if not df_armaduras.empty:
        top_arms = df_armaduras[df_armaduras["Valor"] >= 400].nlargest(2, "Valor")
        for _, row in top_arms.iterrows():
            alvo_txt = "si mesmo" if row["Atacante"] == row["Alvo"] else f"<b>{row['Alvo']}</b>"
            momentos.append({
                "turno": int(row["Turno"]),
                "ordem": 3,
                "time": config_times.get(row["Atacante"], "Azul").lower(),
                "magia": row["Magia"],
                "emoji": "🛡️",
                "tag": '<span class="tl-tag tl-tag-cura">Escudo</span>',
                "titulo": f"<b>{row['Atacante']}</b> gerou <b>+{formatar_milhar_py(row['Valor'])} Armadura</b> em {alvo_txt}",
                "sub": f"{row['Magia']}"
            })

    if not df_ctrl.empty:
        ctrl_agrup = df_ctrl.groupby(["Turno", "Atacante", "Alvo", "Magia"], as_index=False)["Valor"].sum()
        top_ctrl = ctrl_agrup[ctrl_agrup["Valor"] >= 3].nlargest(2, "Valor")
        for _, row in top_ctrl.iterrows():
            momentos.append({
                "turno": int(row["Turno"]),
                "ordem": 4,
                "time": config_times.get(row["Atacante"], "Azul").lower(),
                "magia": row["Magia"],
                "emoji": "⏳",
                "tag": '<span class="tl-tag tl-tag-ctrl">Controle</span>',
                "titulo": f"<b>{row['Atacante']}</b> drenou <b>{int(row['Valor'])} PA/PM</b> de <b>{row['Alvo']}</b>",
                "sub": f"{row['Magia']}"
            })

    for vitima, turno_ko in nocautes_turnos.items():
        if vitima in participantes:
            momentos.append({
                "turno": int(turno_ko),
                "ordem": 5,
                "time": "ko",
                "magia": None,
                "emoji": "💀",
                "tag": '<span class="tl-tag tl-tag-ko">K.O.</span>',
                "titulo": f"<b>{vitima}</b> foi nocauteado!",
                "sub": f"Equipe {config_times.get(vitima, '')}"
            })

    momentos.sort(key=lambda m: (m["turno"], m["ordem"]))
    return momentos


def extrair_eventos_detalhados_turno(
    df: pd.DataFrame,
    turno: int,
    participantes: List[str],
    config_times: Dict[str, str],
    nocautes_turnos: Dict[str, int]
) -> dict:
    df_t = df[df["Turno"] == turno].copy()
    dano_tot = int(df_t[(df_t["Tipo"] == "Dano") & (df_t["Atacante"].isin(participantes))]["Valor"].sum())
    cura_tot = int(df_t[(df_t["Tipo"] == "Cura") & (df_t["Atacante"].isin(participantes))]["Valor"].sum())
    armadura_tot = int(df_t[(df_t["Tipo"] == "Armadura") & (df_t["Atacante"].isin(participantes))]["Valor"].sum())
    ctrl_tot = int(df_t[(df_t["Tipo"] == "PA_PM_Perdido") & (df_t["Atacante"].isin(participantes))]["Valor"].sum())

    acoes = []
    for _, row in df_t.iterrows():
        atacante = row["Atacante"]
        alvo = row["Alvo"]
        tipo = row["Tipo"]
        valor = int(row["Valor"])
        magia = row["Magia"]
        detalhe = row.get("Detalhe", "")

        if atacante not in participantes and alvo not in participantes:
            continue

        time_cls = config_times.get(atacante, "Azul").lower()
        alvo_txt = "si mesmo" if atacante == alvo else f"<b>{alvo}</b>"

        if tipo == "Dano":
            acoes.append({
                "time": time_cls,
                "magia": magia,
                "emoji": "⚔️",
                "texto": f"<b>{atacante}</b> causou <b style='color:#F87171;'>-{formatar_milhar_py(valor)} PV</b> em {alvo_txt}",
                "sub": f"{magia} • {detalhe}"
            })
        elif tipo == "Cura":
            acoes.append({
                "time": time_cls,
                "magia": magia,
                "emoji": "💚",
                "texto": f"<b>{atacante}</b> curou <b style='color:#34D399;'>+{formatar_milhar_py(valor)} PV</b> em {alvo_txt}",
                "sub": f"{magia}"
            })
        elif tipo == "Armadura":
            acoes.append({
                "time": time_cls,
                "magia": magia,
                "emoji": "🛡️",
                "texto": f"<b>{atacante}</b> aplicou <b style='color:#60A5FA;'>+{formatar_milhar_py(valor)} Armadura</b> em {alvo_txt}",
                "sub": f"{magia}"
            })
        elif tipo == "Armadura_Quebrada":
            acoes.append({
                "time": time_cls,
                "magia": magia,
                "emoji": "🔰",
                "texto": f"<b>{atacante}</b> absorveu/quebrou <b style='color:#93C5FD;'>-{formatar_milhar_py(valor)} Armadura</b> de {alvo_txt}",
                "sub": f"{magia}"
            })
        elif tipo == "PA_PM_Perdido":
            acoes.append({
                "time": time_cls,
                "magia": magia,
                "emoji": "⏳",
                "texto": f"<b>{atacante}</b> removeu <b style='color:#C084FC;'>-{valor} {detalhe}</b> de {alvo_txt}",
                "sub": f"{magia}"
            })
        elif tipo in ["PA_PM_Gerado", "PA_PM_Concedido"]:
            acoes.append({
                "time": time_cls,
                "magia": magia,
                "emoji": "⚡",
                "texto": f"<b>{atacante}</b> concedeu <b style='color:#38BDF8;'>+{valor} {detalhe}</b> para {alvo_txt}",
                "sub": f"{magia}"
            })
        elif tipo == "RES_Removida":
            acoes.append({
                "time": time_cls,
                "magia": magia,
                "emoji": "💥",
                "texto": f"<b>{atacante}</b> reduziu <b style='color:#FBBF24;'>-{valor} RES</b> de {alvo_txt}",
                "sub": f"{magia}"
            })

    for vitima, t_ko in nocautes_turnos.items():
        if int(t_ko) == int(turno) and vitima in participantes:
            acoes.append({
                "time": "ko",
                "magia": None,
                "emoji": "💀",
                "texto": f"<b>{vitima}</b> foi nocauteado neste turno!",
                "sub": f"Equipe {config_times.get(vitima, '')}"
            })

    return {
        "dano": dano_tot,
        "cura": cura_tot,
        "armadura": armadura_tot,
        "controle": ctrl_tot,
        "acoes": acoes
    }