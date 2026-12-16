"""Validação e pontuação de qualidade da telemetria antes da ingestão."""

from dataclasses import asdict, dataclass, field
from datetime import datetime, timedelta
from typing import Dict, List, Optional, Set

from models.combat import Combat


ALLOWED_EVENT_TYPES = {
    "Dano",
    "Cura",
    "Armadura",
    "Armadura_Quebrada",
    "PA_PM_Perdido",
    "PA_PM_Gerado",
    "PA_PM_Concedido",
    "RES_Removida",
}


@dataclass
class QualityReport:
    valid: bool
    confidence: float
    errors: List[str] = field(default_factory=list)
    warnings: List[str] = field(default_factory=list)
    event_count: int = 0
    participant_count: int = 0
    turn_count: int = 0
    unknown_event_types: List[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        return asdict(self)


def analisar_integridade(
    combate: Combat,
    teams: Optional[Dict[str, str]] = None,
    winner_team_id: Optional[str] = None,
) -> QualityReport:
    teams = teams or {}
    participantes = list(combate.participantes)
    df = combate.df
    errors: List[str] = []
    warnings: List[str] = []

    if not combate.match_id:
        errors.append("match_id ausente")
    elif len(combate.match_id) != 64:
        errors.append("match_id inválido")

    if len(participantes) < 2:
        errors.append("a partida precisa ter pelo menos dois participantes")

    if df is None or df.empty:
        errors.append("a partida não possui eventos")
    else:
        required = {"Turno", "Atacante", "Alvo", "Tipo", "Valor"}
        missing = required - set(df.columns)
        if missing:
            errors.append("colunas obrigatórias ausentes: " + ", ".join(sorted(missing)))
        else:
            if (df["Turno"] < 1).any():
                errors.append("existe turno menor que 1")
            if (df["Valor"] < 0).any():
                errors.append("existe valor negativo")

            unknown = sorted(set(df["Tipo"].astype(str)) - ALLOWED_EVENT_TYPES)
            if unknown:
                warnings.append("tipos de evento não reconhecidos: " + ", ".join(unknown))

            participant_set = set(participantes)
            if "Atacante" in df.columns:
                atores = set(df["Atacante"].dropna().astype(str)) - participant_set - {"Sistema", ""}
                if atores:
                    warnings.append("atores fora dos participantes: " + ", ".join(sorted(atores)))
            if "Alvo" in df.columns:
                alvos = set(df["Alvo"].dropna().astype(str)) - participant_set - {"Sistema", ""}
                if alvos:
                    warnings.append("alvos fora dos participantes: " + ", ".join(sorted(alvos)))

            turnos = df["Turno"] if "Turno" in df.columns else None
            if turnos is not None:
                valores = turnos.dropna().tolist()
                if valores and any(atual < anterior for anterior, atual in zip(valores, valores[1:])):
                    warnings.append("turnos não aparecem em ordem monotônica")

    def parse_clock(value: Optional[str]) -> Optional[datetime]:
        if not value:
            return None
        try:
            return datetime.strptime(str(value).strip(), "%H:%M:%S")
        except ValueError:
            return None

    started = parse_clock(combate.started_at)
    ended = parse_clock(combate.ended_at)
    if started is not None and ended is not None:
        if ended < started:
            ended = ended + timedelta(days=1)
        if (ended - started).total_seconds() > 24 * 60 * 60:
            errors.append("intervalo temporal da partida inconsistente")

    team_ids = {teams.get(p) for p in participantes if teams.get(p)}
    if winner_team_id is not None and winner_team_id not in team_ids:
        errors.append("equipe vencedora não pertence aos participantes")

    for participant_id, turn in combate.nocautes_turnos.items():
        if participant_id not in participantes:
            errors.append("nocaute referencia participante desconhecido")
        if turn < 1:
            errors.append("turno de nocaute inválido")

    event_count = 0 if df is None or df.empty else len(df)
    turn_count = 0 if df is None or df.empty else int(df["Turno"].max())
    unknown_types: List[str] = []
    if df is not None and not df.empty and "Tipo" in df.columns:
        unknown_types = sorted(set(df["Tipo"].astype(str)) - ALLOWED_EVENT_TYPES)

    confidence = 100.0
    if unknown_types:
        confidence -= min(40.0, len(unknown_types) * 10.0)
    if not teams:
        confidence -= 10.0
    if winner_team_id is None:
        confidence -= 10.0
    if errors:
        confidence -= min(70.0, len(errors) * 20.0)

    confidence = round(max(0.0, confidence), 2)

    return QualityReport(
        valid=not errors,
        confidence=confidence,
        errors=errors,
        warnings=warnings,
        event_count=event_count,
        participant_count=len(participantes),
        turn_count=turn_count,
        unknown_event_types=unknown_types,
    )
