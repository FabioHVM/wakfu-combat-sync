from typing import Dict, List
import pandas as pd


def calcular_badges_partida(
    df: pd.DataFrame,
    participantes: List[str],
    config_times: Dict[str, str],
    config_classes: Dict[str, str],
    nocautes_turnos: Dict[str, int]
) -> Dict[str, List[dict]]:
    """
    Analisa os eventos do combate e atribui badges competitivas (1º da partida)
    e tags de diagnóstico individual (positivas e alertas estilo Mobalytics).
    """
    jogadores_humanos = [
        p for p in participantes
        if p != "Sistema" and config_classes.get(p, "Desconhecida") != "Desconhecida"
    ]
    badges: Dict[str, List[dict]] = {p: [] for p in participantes}

    if df.empty or not jogadores_humanos:
        return badges

    max_turno = int(df["Turno"].max())
    df_danos = df[(df["Tipo"] == "Dano") & (df["Atacante"].isin(jogadores_humanos)) & (df["Valor"] > 0)]
    df_curas = df[(df["Tipo"] == "Cura") & (df["Atacante"].isin(jogadores_humanos)) & (df["Valor"] > 0)]
    df_arm = df[(df["Tipo"] == "Armadura") & (df["Atacante"].isin(jogadores_humanos)) & (df["Valor"] > 0)]
    df_papm_rem = df[(df["Tipo"] == "PA_PM_Perdido") & (df["Atacante"].isin(jogadores_humanos)) & (df["Valor"] > 0)]
    df_papm_conc = df[(df["Tipo"] == "PA_PM_Concedido") & (df["Atacante"].isin(jogadores_humanos)) & (df["Valor"] > 0)]
    df_res_rem = df[(df["Tipo"] == "RES_Removida") & (df["Atacante"].isin(jogadores_humanos)) & (df["Valor"] > 0)]

    # =========================================================
    # BLOCO A: BADGES EXCLUSIVAS DE DESTAQUE NA PARTIDA (PRIO 1)
    # =========================================================

    # 1. First Blood
    if not df_danos.empty:
        fb_atacante = df_danos.iloc[0]["Atacante"]
        if fb_atacante in badges:
            badges[fb_atacante].append({
                "icone": "🩸", "titulo": "First Blood", "cor": "#E84057", "prio": 1,
                "descricao": "Primeiro jogador a causar dano relevante na luta."
            })

    # 2. Executor
    executores = set()
    for vitima in nocautes_turnos.keys():
        hits_na_vitima = df[(df["Tipo"] == "Dano") & (df["Alvo"] == vitima) & (df["Atacante"].isin(jogadores_humanos))]
        if not hits_na_vitima.empty:
            executores.add(hits_na_vitima.iloc[-1]["Atacante"])

    for killer in executores:
        badges[killer].append({
            "icone": "💀", "titulo": "Executor", "cor": "#C8AA6E", "prio": 1,
            "descricao": "Aplicou o golpe fatal antes de um K.O."
        })

    # 3. Paredão & Alerta de Time: Alvo Focado
    for time in ["Azul", "Vermelho"]:
        membros = [p for p in jogadores_humanos if config_times.get(p) == time]
        if len(membros) >= 2:
            dano_sofrido_time = {
                p: float(df[(df["Tipo"] == "Dano") & (df["Alvo"] == p)]["Valor"].sum())
                for p in membros
            }
            total_time = sum(dano_sofrido_time.values())
            if total_time >= 2000:
                lider_tanque = max(dano_sofrido_time, key=dano_sofrido_time.get)
                if dano_sofrido_time[lider_tanque] / total_time >= 0.40:
                    badges[lider_tanque].append({
                        "icone": "🛡️", "titulo": "Paredão", "cor": "#0AC8B9", "prio": 1,
                        "descricao": "Absorveu mais de 40% do dano sofrido pela equipe."
                    })

            df_early_sofrido = df[(df["Tipo"] == "Dano") & (df["Turno"] <= 2) & (df["Alvo"].isin(membros))]
            tot_early = float(df_early_sofrido["Valor"].sum())
            if tot_early >= 1500:
                por_alvo_early = df_early_sofrido.groupby("Alvo")["Valor"].sum()
                mais_focado = por_alvo_early.idxmax()
                if por_alvo_early[mais_focado] / tot_early >= 0.50:
                    badges[mais_focado].append({
                        "icone": "⚠️", "titulo": "Alvo Focado", "cor": "#FB923C", "prio": 3,
                        "descricao": "Recebeu mais de 50% do dano contra sua equipe nos 2 primeiros turnos."
                    })

    # 4. Carrasco
    if not df_papm_rem.empty:
        soma_rem = df_papm_rem.groupby("Atacante")["Valor"].sum()
        lider_rem = soma_rem.idxmax()
        if soma_rem[lider_rem] >= 3:
            badges[lider_rem].append({
                "icone": "⏳", "titulo": "Carrasco", "cor": "#A855F7", "prio": 1,
                "descricao": f"Maior drenagem de recursos da partida ({int(soma_rem[lider_rem])} PA/PM removidos)."
            })

    # 5. Anjo da Guarda
    if not df_curas.empty:
        soma_cura = df_curas.groupby("Atacante")["Valor"].sum()
        lider_cura = soma_cura.idxmax()
        if soma_cura[lider_cura] >= 2000:
            badges[lider_cura].append({
                "icone": "🚑", "titulo": "Anjo da Guarda", "cor": "#10B981", "prio": 1,
                "descricao": f"Maior volume de curas da partida ({int(soma_cura[lider_cura]):,} PV curados).".replace(",", ".")
            })

    # 6. Cirúrgico
    if not df_danos.empty:
        contagem_hits = df_danos.groupby("Atacante")["Valor"].count()
        elegiveis = contagem_hits[contagem_hits >= 3].index.tolist()
        if elegiveis:
            medias = df_danos[df_danos["Atacante"].isin(elegiveis)].groupby("Atacante")["Valor"].mean()
            lider_media = medias.idxmax()
            if medias[lider_media] >= 800:
                badges[lider_media].append({
                    "icone": "🎯", "titulo": "Cirúrgico", "cor": "#F59E0B", "prio": 1,
                    "descricao": f"Maior dano médio por golpe aplicado ({int(medias[lider_media]):,} PV/hit).".replace(",", ".")
                })

    # =========================================================
    # BLOCO B: TAGS POSITIVAS DE ESTILO DE JOGO (PRIO 2)
    # =========================================================
    for p in jogadores_humanos:
        df_p_dano = df_danos[df_danos["Atacante"] == p]
        dano_tot = float(df_p_dano["Valor"].sum())
        dano_sofrido = float(df[(df["Tipo"] == "Dano") & (df["Alvo"] == p)]["Valor"].sum())
        escudo_quebrado = float(df[(df["Tipo"] == "Armadura_Quebrada") & (df["Alvo"] == p)]["Valor"].sum())
        cura_rec = float(df[(df["Tipo"] == "Cura") & (df["Alvo"] == p)]["Valor"].sum())
        arm_rec = float(df[(df["Tipo"] == "Armadura") & (df["Alvo"] == p)]["Valor"].sum())
        arm_gerada = float(df_arm[df_arm["Atacante"] == p]["Valor"].sum())
        papm_dado = float(df_papm_conc[df_papm_conc["Atacante"] == p]["Valor"].sum())
        papm_drenado = float(df_papm_rem[df_papm_rem["Atacante"] == p]["Valor"].sum())
        res_drenada = float(df_res_rem[df_res_rem["Atacante"] == p]["Valor"].sum())
        papm_sofrido = float(df[(df["Tipo"] == "PA_PM_Perdido") & (df["Alvo"] == p)]["Valor"].sum())
        turno_ko = nocautes_turnos.get(p)

        # Motor da Equipe
        if papm_dado >= 6:
            badges[p].append({
                "icone": "⚡", "titulo": "Motor da Equipe", "cor": "#38BDF8", "prio": 2,
                "descricao": f"Concedeu +{int(papm_dado)} PA/PM aos aliados durante o combate."
            })

        # Bastião
        if arm_gerada >= 2500:
            badges[p].append({
                "icone": "🔰", "titulo": "Bastião", "cor": "#60A5FA", "prio": 2,
                "descricao": f"Gerou +{int(arm_gerada):,} de Armadura protetora na luta.".replace(",", ".")
            })

        # Imortal (Sobreviveu após absorver muito dano/escudo)
        if turno_ko is None and (dano_sofrido + escudo_quebrado) >= 3500:
            badges[p].append({
                "icone": "✨", "titulo": "Imortal", "cor": "#34D399", "prio": 2,
                "descricao": f"Sobreviveu ao combate após suportar {int(dano_sofrido + escudo_quebrado):,} de pressão.".replace(",", ".")
            })

        # Âncora (Controle duplo: PA/PM + Quebra de RES)
        if papm_drenado >= 3 and res_drenada >= 30:
            badges[p].append({
                "icone": "⛓️", "titulo": "Âncora", "cor": "#C084FC", "prio": 2,
                "descricao": f"Neutralizou o alvo drenando {int(papm_drenado)} PA/PM e -{int(res_drenada)} RES."
            })

        if dano_tot >= 2000:
            # Explosivo (Early Aggressor: >45% do dano nos turnos 1-2)
            dano_early = float(df_p_dano[df_p_dano["Turno"] <= 2]["Valor"].sum())
            if max_turno >= 4 and (dano_early / dano_tot) >= 0.45:
                badges[p].append({
                    "icone": "🧨", "titulo": "Explosivo", "cor": "#F97316", "prio": 2,
                    "descricao": f"Concentrou {int((dano_early / dano_tot) * 100)}% do seu dano logo nos 2 primeiros turnos."
                })

            # Clutch (Late Game Carry: >45% do dano nos 2 últimos turnos)
            dano_late = float(df_p_dano[df_p_dano["Turno"] >= max(1, max_turno - 1)]["Valor"].sum())
            if max_turno >= 4 and (dano_late / dano_tot) >= 0.45:
                badges[p].append({
                    "icone": "🔥", "titulo": "Clutch", "cor": "#FBBF24", "prio": 2,
                    "descricao": f"Decidiu o desfecho com {int((dano_late / dano_tot) * 100)}% do seu dano nos turnos finais."
                })

            # Foco Letal (>65% do dano em um único alvo)
            por_alvo = df_p_dano.groupby("Alvo")["Valor"].sum()
            if len(por_alvo) >= 2 and (float(por_alvo.max()) / dano_tot) >= 0.65:
                alvo_principal = por_alvo.idxmax()
                badges[p].append({
                    "icone": "🎯", "titulo": "Foco Letal", "cor": "#F43F5E", "prio": 2,
                    "descricao": f"Direcionou {int((float(por_alvo.max()) / dano_tot) * 100)}% do seu dano em {alvo_principal}."
                })

        # =========================================================
        # BLOCO C: TAGS NEGATIVAS / ALERTAS TÁTICOS (PRIO 3)
        # =========================================================

        # Canhão de Vidro (Alto dano, mas nocauteado até o Turno 3)
        if turno_ko is not None and int(turno_ko) <= 3 and dano_tot >= 2500:
            badges[p].append({
                "icone": "🕯️", "titulo": "Canhão de Vidro", "cor": "#FB7185", "prio": 3,
                "descricao": f"Causou {int(dano_tot):,} PV de dano, mas caiu cedo no Turno {turno_ko}.".replace(",", ".")
            })

        # Disperso (Bateu em 3+ alvos diferentes sem nenhum abate inimigo)
        alvos_atingidos = df_p_dano["Alvo"].nunique()
        abates_inimigos = [
            v for v in nocautes_turnos.keys()
            if v in participantes and config_times.get(v) != config_times.get(p)
        ]
        if dano_tot >= 1500 and alvos_atingidos >= 3 and len(abates_inimigos) == 0:
            badges[p].append({
                "icone": "🪫", "titulo": "Disperso", "cor": "#F59E0B", "prio": 3,
                "descricao": f"Espalhou dano entre {alvos_atingidos} alvos sem conseguir converter nenhum K.O."
            })

        # Congelado (Sofreu 4+ PA/PM removidos)
        if papm_sofrido >= 4:
            badges[p].append({
                "icone": "🧊", "titulo": "Congelado", "cor": "#38BDF8", "prio": 3,
                "descricao": f"Perdeu {int(papm_sofrido)} PA/PM por controle inimigo durante a partida."
            })

        # Exposto (Tomou muito dano com menos de 15% de cobertura de cura/escudo)
        if dano_sofrido >= 3000 and (cura_rec + arm_rec) < (dano_sofrido * 0.15):
            badges[p].append({
                "icone": "🩹", "titulo": "Exposto", "cor": "#F87171", "prio": 3,
                "descricao": f"Sofreu {int(dano_sofrido):,} PV de dano com pouquíssima cobertura de cura ou escudo.".replace(",", ".")
            })

    # Ordena por prioridade (1 = Destaque Partida, 2 = Estilo Positivo, 3 = Alerta Tático)
    # Mantém até 5 tags por jogador (o placar exibe 3, o modal Perfil GPI exibe até 5)
    resultado = {}
    for p, lista in badges.items():
        vistas = set()
        unicas = []
        for item in sorted(lista, key=lambda x: x.get("prio", 2)):
            if item["titulo"] not in vistas:
                vistas.add(item["titulo"])
                unicas.append(item)
        resultado[p] = unicas[:5]

    return resultado