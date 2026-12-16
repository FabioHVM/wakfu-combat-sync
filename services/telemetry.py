# [ARQUIVO ESPELHADO AUTOMATICAMENTE DE wakfu_report — NÃO EDITE AQUI]
# Altere o arquivo original em wakfu_report e execute: python sync_core.py

"""Conversao e agregacao da telemetria de combate."""

import hashlib
import json
from typing import Dict, Optional

import pandas as pd

from models.combat import Combat
from models.telemetry_contract import (
    MatchAggregate,
    MatchOutcome,
    ParticipantAggregate,
    PARSER_VERSION,
    TELEMETRY_SCHEMA_VERSION,
    TelemetryEvent,
    TelemetryMatch,
    TelemetryParticipant,
    TelemetryTeam,
    validate_telemetry_match,
)


def gerar_match_id(df: pd.DataFrame, participantes: list) -> str:
    nomes = sorted((str(p).strip().lower() for p in participantes))
    eventos = df.to_dict(orient="records") if not df.empty else []
    payload = json.dumps(
        {"participants": nomes, "events": eventos},
        sort_keys=True,
        ensure_ascii=False,
    )
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def calcular_agregado(df: pd.DataFrame, participantes: list) -> Dict[str, ParticipantAggregate]:
    totais = {}
    for participante in participantes:
        totais[participante] = ParticipantAggregate(
            participant_id=participante,
            damage_dealt=int(df[(df["Tipo"] == "Dano") & (df["Atacante"] == participante)]["Valor"].sum()),
            damage_received=int(df[(df["Tipo"] == "Dano") & (df["Alvo"] == participante)]["Valor"].sum()),
            healing_done=int(df[(df["Tipo"] == "Cura") & (df["Atacante"] == participante)]["Valor"].sum()),
            armor_granted=int(df[(df["Tipo"] == "Armadura") & (df["Atacante"] == participante)]["Valor"].sum()),
            armor_absorbed=int(df[(df["Tipo"] == "Armadura_Quebrada") & (df["Alvo"] == participante)]["Valor"].sum()),
            ap_pm_removed=int(df[(df["Tipo"] == "PA_PM_Perdido") & (df["Atacante"] == participante)]["Valor"].sum()),
            ap_pm_granted=int(df[(df["Tipo"] == "PA_PM_Concedido") & (df["Atacante"] == participante)]["Valor"].sum()),
            resistance_removed=int(df[(df["Tipo"] == "RES_Removida") & (df["Atacante"] == participante)]["Valor"].sum()),
        )
    return totais


def converter_combate(
    combate: Combat,
    teams: Optional[Dict[str, str]] = None,
    winner_team_id: Optional[str] = None,
) -> TelemetryMatch:
    teams = teams or {}
    participantes = combate.participantes

    team_ids = sorted(set(teams.get(p, "sem_equipe") for p in participantes))
    telemetry_teams = []
    for team_id in team_ids:
        members = [p for p in participantes if teams.get(p, "sem_equipe") == team_id]
        telemetry_teams.append(TelemetryTeam(team_id=team_id, display_name=team_id, participant_ids=members))

    telemetry_participants = [
        TelemetryParticipant(
            entity_id=p,
            display_name=p,
            character_class=combate.classes.get(p, "Desconhecida"),
            team=teams.get(p),
        )
        for p in participantes
    ]

    events = []
    for sequence, row in enumerate(combate.df.to_dict(orient="records"), start=1):
        events.append(
            TelemetryEvent(
                sequence=sequence,
                turn=int(row["Turno"]),
                actor_id=row.get("Atacante") or None,
                target_id=row.get("Alvo") or None,
                action=row.get("Magia") or "",
                event_type=row["Tipo"],
                value=int(row["Valor"]),
                detail=row.get("Detalhe") or "",
            )
        )

    agregado = calcular_agregado(combate.df, participantes)
    resultado = MatchOutcome(
        winner_team_id=winner_team_id,
        ended_by="fight_end",
        knockouts={p: int(turno) for p, turno in combate.nocautes_turnos.items()},
    )

    match = TelemetryMatch(
        match_id=combate.match_id or gerar_match_id(combate.df, participantes),
        schema_version=TELEMETRY_SCHEMA_VERSION,
        parser_version=combate.parser_version,
        source=combate.source,
        mode=combate.mode,
        started_at=combate.started_at,
        ended_at=combate.ended_at,
        participants=telemetry_participants,
        teams=telemetry_teams,
        outcome=resultado,
        events=events,
        aggregate=MatchAggregate(
            total_turns=combate.total_turnos,
            participant_totals=agregado,
        ),
        is_ranked_pvm=bool(getattr(combate, "is_ranked_pvm", False)),
        adjusted_level=getattr(combate, "adjusted_level", None),
        dungeon_name=getattr(combate, "dungeon_name", None),
    )
    validate_telemetry_match(match)
    return match