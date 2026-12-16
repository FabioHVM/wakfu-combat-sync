# [ARQUIVO ESPELHADO AUTOMATICAMENTE DE wakfu_report — NÃO EDITE AQUI]
# Altere o arquivo original em wakfu_report e execute: python sync_core.py

from dataclasses import dataclass, field
from datetime import datetime
from typing import Dict, List, Optional
from models.combat_event import CombatEvent

@dataclass
class CombatParserState:
    eventos_atuais: List[CombatEvent] = field(default_factory=list)
    classes_detectadas: Dict[str, str] = field(default_factory=dict)
    donos_estados: Dict[str, str] = field(default_factory=dict)
    donos_invocacoes: Dict[str, str] = field(default_factory=dict)
    nocautes_turnos: Dict[str, int] = field(default_factory=dict)
    turno_atual: int = 1
    personagem_ativo: str = "Sistema"
    ultimo_jogador_real: str = "Sistema"
    magia_ativa: str = "Passiva / Efeito"
    hora_inicio: Optional[str] = None
    ultimo_timestamp: Optional[datetime] = None
    sequencia_evento: int = 0
    mode: str = "unknown"

    def adicionar_evento(self, **dados) -> None:
        self.sequencia_evento += 1
        dados["sequence"] = self.sequencia_evento
        dados.setdefault("raw_line", None)
        self.eventos_atuais.append(CombatEvent(**dados))

    def reset(self):
        self.eventos_atuais.clear()
        self.classes_detectadas.clear()
        self.donos_estados.clear()
        self.donos_invocacoes.clear()
        self.nocautes_turnos.clear()
        self.turno_atual = 1
        self.personagem_ativo = "Sistema"
        self.ultimo_jogador_real = "Sistema"
        self.magia_ativa = "Passiva / Efeito"
        self.hora_inicio = None
        self.sequencia_evento = 0
        self.mode = "combat"