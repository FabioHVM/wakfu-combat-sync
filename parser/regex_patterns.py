# [ARQUIVO ESPELHADO AUTOMATICAMENTE DE wakfu_report — NÃO EDITE AQUI]
# Altere o arquivo original em wakfu_report e execute: python sync_core.py

import re

_COMBAT_HEADERS = r"Registro de Lutas|Information \(combat\)|Información \(combate\)"
_GAME_HEADERS = r"Registro de Jogo|Information \(game\)|Información \(juego\)|Information \(jeu\)"
_PICKUP_PREFIX = r"(?:Você pegou|You picked up|Has recogido|Vous avez ramassé)\s+(?:(\d+)\s*x\s+)?"

RE_BASE = re.compile(
    rf"^\[?(\d{{2}}:\d{{2}}:\d{{2}})(?:,\d+)?\]?\s*(?:-\s*)?\[(?:{_COMBAT_HEADERS})\s*\]\s(.*)$"
)
RE_JOGO_BASE = re.compile(
    rf"^\[?(\d{{2}}:\d{{2}}:\d{{2}})(?:,\d+)?\]?\s*(?:-\s*)?\[(?:{_GAME_HEADERS})\s*\]\s(.*)$"
)

# Modulação e recompensas de calabouço ([Registro de Jogo])
RE_NIVEL_AJUSTADO = re.compile(
    r"^(.+?)\s+(?:agora está no nível ajustado|is now (?:at )?adjusted(?: to)? level|está ahora en el nivel ajustado|est maintenant au niveau modulé)\s+(\d+)\s*\.?\s*$",
    re.IGNORECASE,
)
RE_NIVEL_REAL = re.compile(
    r"^(.+?)\s+(?:agora está em seu nível real|is now at (?:their|his|her|its) real level|está ahora en su nivel real|est maintenant à son niveau réel)\s+(\d+)\s*\.?\s*$",
    re.IGNORECASE,
)
RE_BAU_CALABOUCO = re.compile(
    rf"^{_PICKUP_PREFIX}\[?(?:Ba[úu]s?\s+do\s+Calabou[cç]o|Dungeon\s+Chests?|Cofres?\s+de\s+mazmorra|Coffres?\s+de\s+donjon)\s*:?\s*(.+?)\]?\s*\.?\s*$",
    re.IGNORECASE,
)
RE_FICHA_CALABOUCO = re.compile(
    rf"^{_PICKUP_PREFIX}\[?(?:(?:Fichas?|Jetons?)\s+(.+?)|(.+?)\s+Tokens?)\]?\s*\.?\s*$",
    re.IGNORECASE,
)
RE_SAIU_GRUPO = re.compile(
    r"^(.+?)\s+(?:saiu do grupo|left the group|ha abandonado el grupo|a quitté le groupe)\s*\.?\s*$",
    re.IGNORECASE,
)

# Eventos de combate ([Registro de Lutas])
RE_INVOCA = re.compile(r"^(.*?):\s+Invoca\s+(?:um|uma)\s+(.*)$")
RE_LANCA = re.compile(r"^(.*?)\s+lança\s+(.*?)\.(?:\s*\((Crítico)\))?$")
RE_DANO = re.compile(r"^(.*?):\s+-([\d\.]+)\s+PV\s+\((.*?)\)(?:\s+\((.*?)\))?(?:\s+\((.*?)\))?$")
RE_CURA = re.compile(r"^(.*?):\s+\+([\d\.]+)\s+PV(?:\s+\((.*?)\))?(?:\s+\((.*?)\))?(?:\s+\((.*?)\))?$")
RE_ARMADURA_GANHO = re.compile(
    r"^(.*?):\s+(?:\+|ganha\s+)([\d\.]+)\s+(?:de\s+)?Armadura(?:\s+\((.*?)\))?(?:\s+\((.*?)\))?$",
    re.IGNORECASE,
)
RE_ARMADURA_DANO = re.compile(
    r"^(.*?):\s+-([\d\.]+)\s+(?:de\s+)?Armadura(?:\s+\((.*?)\))?(?:\s+\((.*?)\))?$",
    re.IGNORECASE,
)
RE_RECURSO = re.compile(r"^(.*?):\s+(-?\d+)\s+(PA|PM|PW)(?:\s+\((.*?)\))?$")
RE_RESIST = re.compile(r"^(.*?):\s+(-?\d+)\s+Resistência elementar")
RE_APLICA_ESTADO = re.compile(r"^(.*?):\s+(Gangrena|Hemorragia|Hemofilia)\s+\(")
RE_KO = re.compile(
    r"^(.*?)\s+(?:foi nocautead[oa]|abandonou a batalha|left the fight|ha abandonado el combate|a quitté le combat)!",
    re.IGNORECASE,
)
