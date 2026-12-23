# [ARQUIVO ESPELHADO AUTOMATICAMENTE DE wakfu_report — NÃO EDITE AQUI]
# Altere o arquivo original em wakfu_report e execute: python sync_core.py

from dataclasses import dataclass, field
from typing import Dict, List, Optional, Set
import pandas as pd


@dataclass
class Combat:
    titulo: str
    df: pd.DataFrame
    classes: Dict[str, str]
    nocauteados: Set[str]
    nocautes_turnos: Dict[str, int]
    match_id: Optional[str] = None
    mode: str = "unknown"
    source: str = "wakfu_chat.log"
    started_at: Optional[str] = None
    ended_at: Optional[str] = None
    parser_version: str = "1.0"
    combat_category: str = "common"
    is_ranked_pvm: bool = False
    adjusted_level: Optional[int] = None
    dungeon_name: Optional[str] = None
    stasis_level: Optional[int] = None
    boss_max_hp: Optional[int] = None
    content_type: Optional[str] = None
    chest_count: int = 0
    dungeon_token_count: int = 0
    vitoria_confirmada: Optional[bool] = None
    linhas_brutas: List[str] = field(default_factory=list)

    @property
    def participantes(self) -> List[str]:
        return [p for p in self.classes.keys() if p != "Sistema"]

    @property
    def total_turnos(self) -> int:
        return int(self.df["Turno"].max()) if not self.df.empty else 1
