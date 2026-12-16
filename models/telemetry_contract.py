# [ARQUIVO ESPELHADO AUTOMATICAMENTE DE wakfu_report — NÃO EDITE AQUI]
# Altere o arquivo original em wakfu_report e execute: python sync_core.py

"""Contrato canonico da telemetria de combate.

Este modulo separa:
- dados brutos normalizados (eventos por turno);
- contexto da partida (participantes, equipes e resultado);
- metricas agregadas derivadas dos eventos.
"""

from dataclasses import asdict, dataclass, field
from datetime import datetime, timedelta
from typing import Dict, List, Optional


TELEMETRY_SCHEMA_VERSION = "1.0"
PARSER_VERSION = "1.0"


@dataclass(frozen=True)
class TelemetryParticipant:
    entity_id: str
    display_name: str
    character_class: str = "Desconhecida"
    team: Optional[str] = None
    is_summon: bool = False


@dataclass(frozen=True)
class TelemetryTeam:
    team_id: str
    display_name: str
    participant_ids: List[str] = field(default_factory=list)


@dataclass(frozen=True)
class TelemetryEvent:
    sequence: int
    turn: int
    actor_id: Optional[str]
    target_id: Optional[str]
    action: str
    event_type: str
    value: int
    detail: str = ""


@dataclass(frozen=True)
class MatchOutcome:
    winner_team_id: Optional[str] = None
    ended_by: str = "unknown"
    knockouts: Dict[str, int] = field(default_factory=dict)


@dataclass(frozen=True)
class ParticipantAggregate:
    participant_id: str
    damage_dealt: int = 0
    damage_received: int = 0
    healing_done: int = 0
    armor_granted: int = 0
    armor_absorbed: int = 0
    ap_pm_removed: int = 0
    ap_pm_granted: int = 0
    resistance_removed: int = 0
    knockouts: int = 0
    score_op: float = 0.0
    role: str = "Destaque"


@dataclass(frozen=True)
class MatchAggregate:
    total_turns: int
    participant_totals: Dict[str, ParticipantAggregate] = field(default_factory=dict)


@dataclass(frozen=True)
class TelemetryMatch:
    match_id: str
    schema_version: str
    parser_version: str
    source: str
    mode: str
    started_at: Optional[str]
    ended_at: Optional[str]
    participants: List[TelemetryParticipant]
    teams: List[TelemetryTeam]
    outcome: MatchOutcome
    events: List[TelemetryEvent]
    aggregate: MatchAggregate
    is_ranked_pvm: bool = False
    adjusted_level: Optional[int] = None
    dungeon_name: Optional[str] = None

    def to_dict(self) -> dict:
        return asdict(self)


def validate_telemetry_match(match: TelemetryMatch) -> None:
    """Valida as invariantes essenciais do contrato."""
    if not match.match_id:
        raise ValueError("match_id e obrigatorio")
    if match.schema_version != TELEMETRY_SCHEMA_VERSION:
        raise ValueError("schema_version incompativel")
    if not match.events:
        raise ValueError("A partida deve possuir ao menos um evento")

    participant_ids = {p.entity_id for p in match.participants}
    if not participant_ids:
        raise ValueError("A partida deve possuir participantes")

    team_ids = {t.team_id for t in match.teams}
    if match.outcome.winner_team_id is not None:
        if match.outcome.winner_team_id not in team_ids:
            raise ValueError("winner_team_id desconhecido")

    if match.aggregate.total_turns < 1:
        raise ValueError("total_turns deve ser maior ou igual a 1")

    if match.adjusted_level is not None and match.adjusted_level < 1:
        raise ValueError("adjusted_level deve ser maior ou igual a 1")

    if match.started_at and match.ended_at:
        try:
            started = datetime.strptime(match.started_at, "%H:%M:%S")
            ended = datetime.strptime(match.ended_at, "%H:%M:%S")
            if ended < started:
                ended = ended + timedelta(days=1)
            if ended - started > timedelta(hours=24):
                raise ValueError("intervalo temporal da partida inconsistente")
        except (TypeError, ValueError) as exc:
            if str(exc) == "intervalo temporal da partida inconsistente":
                raise

    sequences = [event.sequence for event in match.events]
    if len(sequences) != len(set(sequences)):
        raise ValueError("sequence deve ser unico dentro da partida")

    for event in match.events:
        if event.turn < 1:
            raise ValueError("turn deve ser maior ou igual a 1")
        if event.value < 0:
            raise ValueError("value nao pode ser negativo")
        if event.actor_id is not None and event.actor_id not in participant_ids:
            raise ValueError("actor_id desconhecido")
        if event.target_id is not None and event.target_id not in participant_ids:
            raise ValueError("target_id desconhecido")

    for participant_id in match.outcome.knockouts:
        if participant_id not in participant_ids:
            raise ValueError("Nocaute referencia participante desconhecido")