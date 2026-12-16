# [ARQUIVO ESPELHADO AUTOMATICAMENTE DE wakfu_report — NÃO EDITE AQUI]
# Altere o arquivo original em wakfu_report e execute: python sync_core.py

from dataclasses import dataclass, asdict
from typing import Optional


@dataclass
class CombatEvent:
    turno: int
    atacante: str
    alvo: str
    magia: str
    tipo: str
    valor: int
    detalhe: str
    sequence: Optional[int] = None
    raw_line: Optional[str] = None

    def to_dict(self) -> dict:
        return {
            "Turno": self.turno,
            "Atacante": self.atacante,
            "Alvo": self.alvo,
            "Magia": self.magia,
            "Tipo": self.tipo,
            "Valor": self.valor,
            "Detalhe": self.detalhe,
        }

    def to_canonical_dict(self) -> dict:
        return {
            "sequence": self.sequence,
            "turn": self.turno,
            "actor_id": self.atacante,
            "target_id": self.alvo,
            "action": self.magia,
            "event_type": self.tipo,
            "value": self.valor,
            "detail": self.detalhe,
            "raw_line": self.raw_line,
        }