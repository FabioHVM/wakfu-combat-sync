from dataclasses import dataclass, field
from datetime import datetime
import re
from typing import Dict, List, Optional, Tuple
import pandas as pd

from models.combat import Combat
from models.combat_event import CombatEvent
from models.combat_state import CombatParserState
from parser.regex_patterns import (
    RE_APLICA_ESTADO, RE_ARMADURA_DANO, RE_ARMADURA_GANHO, RE_BASE,
    RE_BAU_CALABOUCO, RE_CURA, RE_DANO, RE_FICHA_CALABOUCO, RE_INVOCA,
    RE_JOGO_BASE, RE_KO, RE_LANCA, RE_NIVEL_AJUSTADO, RE_NIVEL_REAL,
    RE_RECURSO, RE_RESIST, RE_SAIU_GRUPO,
)
from services.class_detector import (
    descobrir_classe_magia, eh_chefe_pvm, eh_companheiro, eh_invocacao,
    eh_monstro_comum, eh_monstro_ou_invocacao, normalizar_classe,
    obter_info_calabouco_chefe,
)
from services.telemetry import gerar_match_id

PARSER_VERSION = "1.3"

_FICHAS_IGNORADAS = {"modulox", "almaficha", "almach", "doze", "relíquia", "reliquia"}
_GATILHOS_FIM = (
    "o combate terminou", "fim do combate",
    "the fight is over", "end of fight",
    "le combat est terminé", "fin du combat",
    "el combate ha terminado", "fin del combate",
)
_GATILHOS_EXP = (
    "pontos de exp", "experience points", "puntos de exp", "points d'exp",
)
_RE_NIVEL_ESTADO_COMBATE = re.compile(
    r"^(.+?):\s+.+?\((?:N[ií]v\.|Lv\.|Niv\.)\s*(\d+)\)",
    re.IGNORECASE,
)


@dataclass
class _ContextoCalaboucoLuta:
    """Sinais transitórios da luta atual extraídos do chat de jogo e combate."""
    bau_calabouco: Optional[str] = None
    qtd_baus: int = 0
    qtd_fichas: int = 0
    vitoria_exp: bool = False
    niveis_estados_jogadores: Dict[str, set] = field(default_factory=dict)

    def reset(self) -> None:
        self.bau_calabouco = None
        self.qtd_baus = 0
        self.qtd_fichas = 0
        self.vitoria_exp = False
        self.niveis_estados_jogadores.clear()

    @property
    def tem_bau_calabouco(self) -> bool:
        return bool(self.bau_calabouco or self.qtd_baus > 0)

    @property
    def vitoria_confirmada(self) -> bool:
        return self.vitoria_exp or self.qtd_baus > 0 or self.qtd_fichas > 0


def _parse_int_pt(valor_str: str) -> int:
    return int(valor_str.replace(".", ""))


def _resolver_dono(state: CombatParserState, entidade: str) -> str:
    return state.donos_invocacoes.get(entidade, entidade)


def _registrar_entidade_se_desconhecida(state: CombatParserState, entidade: str) -> None:
    if not eh_invocacao(entidade, state.donos_invocacoes) and entidade not in state.classes_detectadas:
        state.classes_detectadas[entidade] = "Desconhecida"


def _atribuir_fonte(
    state: CombatParserState,
    fonte: str,
    alvo: str,
    estado_chave: Optional[str] = None,
) -> str:
    if estado_chave and estado_chave in state.donos_estados:
        bruto = state.donos_estados[estado_chave]
    elif fonte in state.donos_invocacoes:
        bruto = state.donos_invocacoes[fonte]
    elif state.personagem_ativo != "Sistema":
        bruto = state.personagem_ativo
    else:
        bruto = alvo
    return _resolver_dono(state, bruto)


def _processar_linha_jogo(
    conteudo_jogo: str,
    estado_modulacao: Dict[str, dict],
    ctx_luta: _ContextoCalaboucoLuta,
) -> None:
    if (m_adj := RE_NIVEL_AJUSTADO.match(conteudo_jogo)):
        estado_modulacao[m_adj.group(1).strip().casefold()] = {
            "modulated": True,
            "level": int(m_adj.group(2)),
        }
    elif (m_real := RE_NIVEL_REAL.match(conteudo_jogo)):
        estado_modulacao[m_real.group(1).strip().casefold()] = {
            "modulated": False,
            "level": int(m_real.group(2)),
        }
    elif (m_bau := RE_BAU_CALABOUCO.match(conteudo_jogo)):
        ctx_luta.qtd_baus += int(m_bau.group(1))
        ctx_luta.bau_calabouco = m_bau.group(2).strip()
    elif (m_ficha := RE_FICHA_CALABOUCO.match(conteudo_jogo)):
        nome_ficha = (m_ficha.group(2) or m_ficha.group(3) or "").strip().casefold()
        if nome_ficha and nome_ficha not in _FICHAS_IGNORADAS:
            ctx_luta.qtd_fichas += int(m_ficha.group(1))
    elif (m_saiu := RE_SAIU_GRUPO.match(conteudo_jogo)):
        estado_modulacao.pop(m_saiu.group(1).strip().casefold(), None)


def _avaliar_ranked_pvm(
    participantes: List[str],
    estado_modulacao: Dict[str, dict],
    donos_invocacoes: Dict[str, str],
    ctx_luta: _ContextoCalaboucoLuta,
) -> Tuple[bool, Optional[int], Optional[str]]:
    chefes = [p for p in participantes if eh_chefe_pvm(p)]
    if not chefes:
        return False, None, None

    info_dg = next(
        (info for c in chefes if (info := obter_info_calabouco_chefe(c)) and info.get("expected_modulated_level")),
        None,
    )
    expected_level: Optional[int] = info_dg.get("expected_modulated_level") if info_dg else None
    dungeon_name: Optional[str] = (
        f"Calabouço {ctx_luta.bau_calabouco}"
        if ctx_luta.bau_calabouco
        else (info_dg.get("dungeon_name") if info_dg else None)
    )

    jogadores = [
        p for p in participantes
        if not eh_chefe_pvm(p)
        and not eh_monstro_comum(p)
        and not eh_monstro_ou_invocacao(p, donos_invocacoes)
        and not eh_companheiro(p)
    ]
    if not jogadores:
        return False, expected_level, dungeon_name

    # Baú de Calabouço só dropa em modo competitivo (modulado):
    # valida esta luta e registra a modulação dos jogadores para runs repetidas na mesma sessão.
    if ctx_luta.tem_bau_calabouco:
        nivel_confirmado = expected_level
        if nivel_confirmado is not None:
            for jogador in jogadores:
                estado_modulacao[jogador.strip().casefold()] = {
                    "modulated": True,
                    "level": nivel_confirmado,
                }
        return True, nivel_confirmado, dungeon_name

    niveis_mod: List[int] = []
    for jogador in jogadores:
        chave_j = jogador.strip().casefold()
        st = estado_modulacao.get(chave_j)
        if st is None and expected_level is not None:
            niveis_obs = ctx_luta.niveis_estados_jogadores.get(chave_j) or set()
            if expected_level in niveis_obs and not any(n > expected_level for n in niveis_obs):
                st = {"modulated": True, "level": expected_level}
                estado_modulacao[chave_j] = st
        if st is None or not st.get("modulated"):
            return False, expected_level, dungeon_name
        lvl = st.get("level")
        if expected_level is not None and lvl != expected_level:
            return False, expected_level, dungeon_name
        if isinstance(lvl, int):
            niveis_mod.append(lvl)

    if not niveis_mod or len(set(niveis_mod)) != 1:
        return False, expected_level, dungeon_name

    return True, expected_level or niveis_mod[0], dungeon_name


def _registrar_nivel_estado_combate(
    conteudo: str,
    state: CombatParserState,
    ctx_luta: Optional[_ContextoCalaboucoLuta],
) -> None:
    if ctx_luta is None:
        return
    m = _RE_NIVEL_ESTADO_COMBATE.match(conteudo)
    if not m:
        return
    nivel = int(m.group(2))
    if nivel < 20:
        return
    alvo = _resolver_dono(state, m.group(1).strip())
    if alvo and alvo != "Sistema":
        ctx_luta.niveis_estados_jogadores.setdefault(alvo.strip().casefold(), set()).add(nivel)


def _processar_evento_combate(conteudo: str, state: CombatParserState) -> None:
    if (m_inv := RE_INVOCA.match(conteudo)):
        invocador = _resolver_dono(state, m_inv.group(1).strip())
        invocacao = m_inv.group(2).strip()
        state.donos_invocacoes[invocacao] = invocador
        state.classes_detectadas.pop(invocacao, None)
        return

    if (m_ko := RE_KO.match(conteudo)):
        vitima = m_ko.group(1).strip()
        if vitima and vitima != "Sistema" and not eh_invocacao(vitima, state.donos_invocacoes):
            state.classes_detectadas.setdefault(vitima, "Desconhecida")
            state.nocautes_turnos.setdefault(vitima, state.turno_atual)
        return

    if "segundos adiados para o turno seguinte" in conteudo:
        state.turno_atual += 1
        state.magia_ativa = "Fim de Turno / Estado"
        return

    if (m_est := RE_APLICA_ESTADO.match(conteudo)) and state.personagem_ativo != "Sistema":
        state.donos_estados[m_est.group(2)] = _resolver_dono(state, state.personagem_ativo)

    if (m_lanca := RE_LANCA.match(conteudo)):
        quem = m_lanca.group(1).strip()
        state.magia_ativa = m_lanca.group(2).strip()
        if eh_invocacao(quem, state.donos_invocacoes):
            if quem not in state.donos_invocacoes and state.ultimo_jogador_real != "Sistema":
                state.donos_invocacoes[quem] = state.ultimo_jogador_real
            state.personagem_ativo = quem
        else:
            state.personagem_ativo = quem
            state.ultimo_jogador_real = quem
            classe = descobrir_classe_magia(state.magia_ativa)
            if classe:
                state.classes_detectadas[quem] = normalizar_classe(classe)
            else:
                state.classes_detectadas.setdefault(quem, "Desconhecida")
        return

    if (m_dano := RE_DANO.match(conteudo)):
        alvo = m_dano.group(1).strip()
        valor = _parse_int_pt(m_dano.group(2))
        tags = [t for t in (m_dano.group(3), m_dano.group(4), m_dano.group(5)) if t]
        elemento = tags[0] if tags else "Neutro"
        origem = tags[-1] if len(tags) > 1 else state.magia_ativa
        _registrar_entidade_se_desconhecida(state, alvo)
        atacante = _atribuir_fonte(state, origem, alvo, estado_chave=origem)
        if alvo != atacante and _resolver_dono(state, alvo) != atacante:
            state.eventos_atuais.append(CombatEvent(
                turno=state.turno_atual, atacante=atacante, alvo=alvo,
                magia=origem, tipo="Dano", valor=valor, detalhe=elemento,
            ))
        return

    if (m_cura := RE_CURA.match(conteudo)):
        alvo = m_cura.group(1).strip()
        valor = _parse_int_pt(m_cura.group(2))
        if valor <= 0:
            return
        tags = [t for t in (m_cura.group(3), m_cura.group(4), m_cura.group(5)) if t]
        fonte = tags[-1] if len(tags) > 1 else state.magia_ativa
        _registrar_entidade_se_desconhecida(state, alvo)
        if "Gangrena" in fonte:
            curandeiro = _resolver_dono(state, state.donos_estados.get("Gangrena", alvo))
        elif "Marca Eting" in fonte:
            curandeiro = _resolver_dono(state, alvo)
        else:
            curandeiro = _atribuir_fonte(state, fonte, alvo)
        state.eventos_atuais.append(CombatEvent(
            turno=state.turno_atual, atacante=curandeiro, alvo=alvo,
            magia=fonte, tipo="Cura", valor=valor, detalhe="PV",
        ))
        return

    if (m_arm_g := RE_ARMADURA_GANHO.match(conteudo)):
        alvo = m_arm_g.group(1).strip()
        valor = _parse_int_pt(m_arm_g.group(2))
        if valor <= 0:
            return
        tags = [t for t in (m_arm_g.group(3), m_arm_g.group(4)) if t]
        fonte = tags[-1] if tags else state.magia_ativa
        _registrar_entidade_se_desconhecida(state, alvo)
        protetor = _atribuir_fonte(state, fonte, alvo)
        state.eventos_atuais.append(CombatEvent(
            turno=state.turno_atual, atacante=protetor, alvo=alvo,
            magia=fonte, tipo="Armadura", valor=valor, detalhe="Escudo",
        ))
        return

    if (m_arm_d := RE_ARMADURA_DANO.match(conteudo)):
        alvo = m_arm_d.group(1).strip()
        valor = _parse_int_pt(m_arm_d.group(2))
        if valor > 0:
            tags = [t for t in (m_arm_d.group(3), m_arm_d.group(4)) if t]
            origem = tags[-1] if tags else state.magia_ativa
            atacante = _atribuir_fonte(state, origem, alvo, estado_chave=origem)
            if alvo != atacante and _resolver_dono(state, alvo) != atacante:
                state.eventos_atuais.append(CombatEvent(
                    turno=state.turno_atual, atacante=atacante, alvo=alvo,
                    magia=origem, tipo="Armadura_Quebrada", valor=valor, detalhe="Escudo Absorvido",
                ))
        return

    if (m_rec := RE_RECURSO.match(conteudo)):
        alvo = m_rec.group(1).strip()
        valor = int(m_rec.group(2))
        recurso = m_rec.group(3)
        fonte = m_rec.group(4) or state.magia_ativa
        if recurso in ("PA", "PM") and valor != 0:
            if valor < 0:
                state.eventos_atuais.append(CombatEvent(
                    turno=state.turno_atual, atacante=_resolver_dono(state, state.personagem_ativo),
                    alvo=alvo, magia=fonte, tipo="PA_PM_Perdido", valor=abs(valor), detalhe=recurso,
                ))
            elif not eh_invocacao(alvo, state.donos_invocacoes):
                gerador = _atribuir_fonte(state, fonte, alvo)
                tipo_ev = "PA_PM_Gerado" if gerador == alvo else "PA_PM_Concedido"
                state.eventos_atuais.append(CombatEvent(
                    turno=state.turno_atual, atacante=gerador, alvo=alvo,
                    magia=fonte, tipo=tipo_ev, valor=valor, detalhe=recurso,
                ))
        return

    if (m_res := RE_RESIST.match(conteudo)):
        alvo = m_res.group(1).strip()
        valor = int(m_res.group(2))
        if valor < 0:
            state.eventos_atuais.append(CombatEvent(
                turno=state.turno_atual, atacante=_resolver_dono(state, state.personagem_ativo),
                alvo=alvo, magia=state.magia_ativa, tipo="RES_Removida", valor=abs(valor), detalhe="Resistência",
            ))


def _construir_combate(
    indice: int,
    hora_fim: str,
    state: CombatParserState,
    estado_modulacao: Dict[str, dict],
    ctx_luta: _ContextoCalaboucoLuta,
    somente_ranked_pvm: bool,
) -> Optional[Combat]:
    if not state.eventos_atuais:
        return None

    df_c = pd.DataFrame([e.to_dict() for e in state.eventos_atuais])
    participantes = [
        p for p in state.classes_detectadas
        if p != "Sistema" and not eh_invocacao(p, state.donos_invocacoes)
    ]
    nocautes_filtrados = {
        p: t for p, t in state.nocautes_turnos.items() if p in participantes
    }
    is_ranked_pvm, adjusted_level, dungeon_name = _avaliar_ranked_pvm(
        participantes, estado_modulacao, state.donos_invocacoes, ctx_luta
    )

    # No Wakfu, o último inimigo abatido que encerra o combate não gera linha "foi nocauteado!"
    if ctx_luta.vitoria_confirmada:
        for p in participantes:
            if eh_chefe_pvm(p) and p not in nocautes_filtrados:
                nocautes_filtrados[p] = state.turno_atual

    if somente_ranked_pvm and not is_ranked_pvm:
        return None

    tem_entidade_pvm = any(
        eh_chefe_pvm(p) or eh_monstro_comum(p) or eh_companheiro(p)
        for p in participantes
    )
    modo_final = "pvm" if (is_ranked_pvm or tem_entidade_pvm) else state.mode

    combate = Combat(
        titulo=f"Combate #{indice} ({state.hora_inicio}) — {' vs '.join(participantes[:4])}",
        df=df_c,
        classes={p: state.classes_detectadas[p] for p in participantes},
        nocauteados=set(nocautes_filtrados.keys()),
        nocautes_turnos=nocautes_filtrados,
        started_at=state.hora_inicio,
        ended_at=hora_fim,
        parser_version=PARSER_VERSION,
        mode=modo_final,
    )
    setattr(combate, "is_ranked_pvm", is_ranked_pvm)
    setattr(combate, "adjusted_level", adjusted_level)
    setattr(combate, "dungeon_name", dungeon_name)
    setattr(combate, "chest_count", ctx_luta.qtd_baus)
    setattr(combate, "dungeon_token_count", ctx_luta.qtd_fichas)
    combate.match_id = gerar_match_id(df_c, participantes)
    return combate


def extrair_combates_do_log(
    linhas: List[str],
    somente_ranked_pvm: bool = False,
) -> List[Combat]:
    combates: List[Combat] = []
    state = CombatParserState()
    estado_modulacao: Dict[str, dict] = {}
    ctx_luta = _ContextoCalaboucoLuta()
    ultima_hora_lida = "00:00:00"

    def encerrar_bloco(hora_fim: str) -> None:
        teve_eventos = bool(state.eventos_atuais)
        combate = _construir_combate(
            len(combates) + 1, hora_fim, state, estado_modulacao, ctx_luta, somente_ranked_pvm
        )
        if combate is not None:
            combates.append(combate)
        state.reset()
        if teve_eventos:
            ctx_luta.reset()

    for linha in linhas:
        linha_limpa = linha.strip()
        if not linha_limpa:
            continue

        if (m_jogo := RE_JOGO_BASE.match(linha_limpa)):
            _processar_linha_jogo(m_jogo.group(2), estado_modulacao, ctx_luta)
            continue

        m_base = RE_BASE.match(linha_limpa)
        if not m_base:
            continue

        hora, conteudo = m_base.groups()
        ultima_hora_lida = hora
        ts_atual = datetime.strptime(hora, "%H:%M:%S")

        if state.ultimo_timestamp and (ts_atual - state.ultimo_timestamp).total_seconds() > 120:
            encerrar_bloco(hora)
        state.ultimo_timestamp = ts_atual
        if state.hora_inicio is None:
            state.hora_inicio = hora

        conteudo_lower = conteudo.lower()
        if "entrou automaticamente em um combate" in conteudo_lower:
            state.mode = "pvm"
        if any(g in conteudo_lower for g in _GATILHOS_EXP):
            ctx_luta.vitoria_exp = True

        if any(g in conteudo_lower for g in _GATILHOS_FIM):
            encerrar_bloco(hora)
            continue

        _registrar_nivel_estado_combate(conteudo, state, ctx_luta)
        _processar_evento_combate(conteudo, state)

    if state.eventos_atuais:
        encerrar_bloco(ultima_hora_lida)

    return combates
