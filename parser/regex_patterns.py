# [ARQUIVO ESPELHADO AUTOMATICAMENTE DE wakfu_report — NÃO EDITE AQUI]
# Altere o arquivo original em wakfu_report e execute: python sync_core.py

import re

_COMBAT_HEADERS = r"Registro de Lutas|Information \(combat\)|Información \(combate\)"
_GAME_HEADERS = r"Registro de Jogo|Information \(game\)|Información \(juego\)|Information \(jeu\)"
_QTY_TOKEN = r"(?:\d{1,3}(?:[.,\s]\d{3})+|\d+)"
_PICKUP_VERB = r"(?:Você pegou|You picked up|Has recogido|Vous avez ramassé)"
_PICKUP_PREFIX = rf"{_PICKUP_VERB}\s+(?:({_QTY_TOKEN})\s*(?:x(?:\s+|(?=\[))|(?=\[)|(?=[A-Za-zÀ-ÿ])))?"
# Impede fichas de guilda em qualquer posição do nome (inclusive após separadores).
_GUILD_LOOKAHEAD_PT_ES_FR = r"(?![^\[\]\n.]*\b(?:guildas?|gr[eê]mios?|guildes?)\b)"
_GUILD_LOOKAHEAD_EN = r"(?![^\[\]\n.]*\bguilds?\b)"
_CHEST_CORE = r"(?:Ba[úu]s?\s+d[eo]\s+Calabou[cç]o|Dungeon\s+Chests?|Cofres?\s+de(?:\s+la)?\s+mazmorra|Coffres?\s+(?:de|du)\s+donjon)"
# Valor após o item: xN, +N ou (xN), tolerando "]" colado a "xN" e separadores ": xN" / "- xN".
_QTY_POST = (
    rf"(?:(?:"
    rf"(?:(?<=\])\s*|\s*[:\-]\s*|\s+)x\s*"
    rf"|(?:\s*[:\-]\s*|\s*)\+\s*"
    rf")(?P<qty_post>{_QTY_TOKEN})"
    rf"|(?:\s*[:\-]\s*|\s*)\(\s*x\s*(?P<qty_post_paren>{_QTY_TOKEN})\s*\))?"
)
_TRAILING_NOTE = rf"(?:\s*\(\s*(?!x\s*{_QTY_TOKEN}\s*\))[^)]*\))?"

RE_BASE = re.compile(
    rf"^\[?(\d{{2}}:\d{{2}}:\d{{2}})(?:,\d+)?\]?\s*(?:-\s*)?\[(?:{_COMBAT_HEADERS})\s*\]\s+(.*)$"
)
RE_JOGO_BASE = re.compile(
    rf"^\[?(\d{{2}}:\d{{2}}:\d{{2}})(?:,\d+)?\]?\s*(?:-\s*)?\[(?:{_GAME_HEADERS})\s*\]\s+(.*)$"
)

# Modulação e recompensas de calabouço ([Registro de Jogo])
# Compatibilidade posicional: RE_NIVEL_AJUSTADO -> (jogador, nivel) | RE_NIVEL_REAL -> (jogador, nivel ou None)
RE_NIVEL_AJUSTADO = re.compile(
    r"^(.+?)\s+(?:agora está no nível (?:ajustado|modulado)|is now (?:at )?(?:adjusted|modulated)(?: to)? level|está ahora en el nivel (?:ajustado|modulado)|est maintenant au niveau modulé)\s*:?\s*(\d+)\s*\.?\s*$",
    re.IGNORECASE,
)
RE_NIVEL_REAL = re.compile(
    r"^(.+?)\s+(?:agora está (?:em seu|no(?: seu)?) nível real|is now at (?:(?:their|his|her|its)\s+)?real level|está ahora en (?:su\s+)?nivel real|est maintenant à (?:son\s+)?niveau réel)\s*:?\s*(\d+)?\s*\.?\s*$",
    re.IGNORECASE,
)

# Compatibilidade posicional: group(1)=qtd, group(2)=sufixo/nome (string vazia se ausente, nunca ']' ou '.')
RE_BAU_CALABOUCO = re.compile(
    rf"^{_PICKUP_PREFIX}\[?{_CHEST_CORE}(?:\s*[:\-]\s*|\s+)?([^\]\n.]*?)\]?(?:\s*\([^)]*\))?\s*\.?\s*$",
    re.IGNORECASE,
)

# Compatibilidade posicional: group(1)=qtd, group(2)=nome PT/ES/FR, group(3)=nome EN.
RE_FICHA_CALABOUCO = re.compile(
    rf"^{_PICKUP_PREFIX}\[?(?:"
    rf"(?:Fichas?|Jetons?){_GUILD_LOOKAHEAD_PT_ES_FR}(?:(?:\s*[:\-]\s*|\s+)(?![+(]|x\s*\d)(?!\])([^\]\n.\s][^\]\n.]*?)|(?=\]|$|\.))?"
    rf"|{_GUILD_LOOKAHEAD_EN}([^\[\]\n.]+?)\s+Tokens?"
    rf")\]?(?:\s*\([^)]*\))?\s*\.?\s*$",
    re.IGNORECASE,
)

# V2: mantém grupos nomeados; para quantidade prefira qty_pre, depois qty_post/qty_post_paren.
# O parser que consome estas variantes precisa ler match.groupdict().
RE_BAU_CALABOUCO_V2 = re.compile(
    rf"^{_PICKUP_VERB}\s+"
    rf"(?:(?P<qty_pre>{_QTY_TOKEN})\s*(?:x(?:\s+|(?=\[))|(?=\[)|(?=[A-Za-zÀ-ÿ])))?"
    rf"(?:"
    rf"\[(?P<item_bracket>{_CHEST_CORE}(?:\s*[:\-]\s*[^\]]+|\s+[^\]]+)?|[^\]]+?\s+Dungeon\s+Chests?)\]"
    rf"|(?P<item_plain>{_CHEST_CORE}(?:(?:\s*[:\-]\s*|\s+)(?!x\s*\d|\+\s*\d)[^+.(\n\[\]\s][^+.(\n\[\]]*?)?|[^.(\n\[\],:;]+?\s+Dungeon\s+Chests?)"
    rf")"
    rf"{_TRAILING_NOTE}{_QTY_POST}{_TRAILING_NOTE}\s*\.?\s*$",
    re.IGNORECASE,
)
RE_FICHA_CALABOUCO_V2 = re.compile(
    rf"^{_PICKUP_VERB}\s+"
    rf"(?:(?P<qty_pre>{_QTY_TOKEN})\s*(?:x(?:\s+|(?=\[))|(?=\[)|(?=[A-Za-zÀ-ÿ])))?"
    rf"(?:"
    rf"\[(?P<item_bracket>(?:Fichas?|Jetons?){_GUILD_LOOKAHEAD_PT_ES_FR}(?:\s*[:\-]\s*[^\]]+|\s+[^\]]+)?|Tokens?{_GUILD_LOOKAHEAD_EN}(?:\s*[:\-]\s*[^\]]+|\s+of\s+[^\]]+)|{_GUILD_LOOKAHEAD_EN}[^\]]+?\s+Tokens?)\]"
    rf"|(?P<item_plain>(?:Fichas?|Jetons?){_GUILD_LOOKAHEAD_PT_ES_FR}(?:(?:\s*[:\-]\s*|\s+)(?!x\s*\d|\+\s*\d)[^+.(\n\[\]\s][^+.(\n\[\]]*?)?|Tokens?{_GUILD_LOOKAHEAD_EN}(?:\s*[:\-]\s*(?!x\s*\d|\+\s*\d)[^+.(\n\[\]\s][^+.(\n\[\]]*?|\s+of\s+(?!x\s*\d|\+\s*\d)[^+.(\n\[\]\s][^+.(\n\[\]]*?)|{_GUILD_LOOKAHEAD_EN}[^+.(\n\[\]]+?\s+Tokens?)"
    rf")"
    rf"{_TRAILING_NOTE}{_QTY_POST}{_TRAILING_NOTE}\s*\.?\s*$",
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
