"""Catálogo estruturado de novidades, patch notes e mudanças de regras do TikTatics."""

from typing import List

CHANGELOG_ENTRIES: List[dict] = [
    {
        "id": "2026-12-11-rework-elo-estase2",
        "versao": "Atualização T0 · 11/12/2026",
        "data": "11/12/2026",
        "categoria": "Elos & Ranking PvM",
        "tipo_badge": "REWORK DE ELO",
        "cor_badge": "#0AC8B9",
        "is_new": True,
        "titulo": "Novo Sistema de Elos PvM: Entrada em Estase 2+ e Madeira de Freixo Imediato",
        "resumo": (
            "Reformulamos a porta de entrada e a escada de progressão da Temporada 0 (Beta) para que "
            "grupos em progressão já conquistem seu primeiro elo logo na primeira DG modulada válida."
        ),
        "antes": [
            "O elo inicial Madeira de Freixo exigia acumular 15 pontos antes de aparecer no perfil.",
            "Apenas calabouços modulados a partir de Estase 5+ contavam pontos para o ranking.",
            "Os cards de partida e relatórios não exibiam o nível de Estase da run.",
        ],
        "hoje": [
            "Venceu sua primeira DG modulada rankeada (Estase 2+)? Você desbloqueia imediatamente o elo 🪵 Madeira de Freixo (1 pt).",
            "Progressão gradual por dificuldade: Ferro de Incarnam (8 pts + Estase 3+), Bronze Rúnico (20 pts + Estase 4+), Prata Astral (35 pts + Estase 5+) e Ouro de Kama (60 pts + 2 DGs Estase 5+ e 1 Chefe Supremo).",
            "Runs em Estase 5+ continuam concedendo bônus de pontuação para acelerar a subida até Divindade do Inglorium.",
            "Badge ⚡ Estase X exibida nos cards do feed público, histórico do perfil e relatório da partida.",
        ],
    },
    {
        "id": "2026-12-11-detector-estase-companion",
        "versao": "Atualização T0 · 11/12/2026",
        "data": "11/12/2026",
        "categoria": "Companion & Telemetria",
        "tipo_badge": "TELEMETRIA",
        "cor_badge": "#3b82f6",
        "is_new": True,
        "titulo": "Detecção Automática de Estase 2+ e Calabouços no Log",
        "resumo": (
            "Aprimoramos o parser de combate para identificar automaticamente o nível de Estase "
            "e o calabouço ou Chefe Supremo diretamente do arquivo wakfu_chat.log."
        ),
        "antes": [
            "Runs moduladas entre Estase 2 e Estase 4 eram ignoradas ou registradas sem o nível exato de dificuldade.",
            "Históricos antigos não diferenciavam o nível de Estase nas estatísticas de temporada.",
        ],
        "hoje": [
            "Leitura passiva e automática de Estase 2+ em tempo real pelo WakfuCombatSync.exe.",
            "Classificação automática de calabouços modulados e Chefes Supremos (UBs) para alimentar o Ranking e o Meta.",
        ],
    },
    {
        "id": "2026-12-08-perfis-opgg-privacidade",
        "versao": "Atualização T0 · 08/12/2026",
        "data": "08/12/2026",
        "categoria": "Perfis & Privacidade",
        "tipo_badge": "NOVO RECURSO",
        "cor_badge": "#C8AA6E",
        "is_new": False,
        "titulo": "Perfis Públicos Estilo OP.GG, Radar de 6 Atributos e Privacidade de Alts",
        "resumo": (
            "Agora qualquer jogador sincronizado em partidas públicas possui uma página de perfil "
            "completa com radar tático e histórico expansível, preservando a privacidade de personagens secundários."
        ),
        "antes": [
            "Apenas contas cadastradas possuíam visualização detalhada de histórico.",
            "A busca podia expor personagens secundários não relacionados à partida consultada.",
        ],
        "hoje": [
            "Perfil público com gráfico de rosca (Win Rate / MVP / SVP), Radar de 6 Atributos (Dano, Cura, Escudo, Tank, Controle PA/PM e Remoção de RES) e maestria por classe.",
            "Privacidade garantida: apenas o personagem consultado ou participante da luta aparece publicamente.",
        ],
    },
    {
        "id": "2026-12-04-score-tt-mvp",
        "versao": "Atualização T0 · 04/12/2026",
        "data": "04/12/2026",
        "categoria": "Score TT & Meta",
        "tipo_badge": "SISTEMA BASE",
        "cor_badge": "#a855f7",
        "is_new": False,
        "titulo": "Score TT Tático e Eleição de MVP / SVP por Impacto Real",
        "resumo": (
            "Criamos uma métrica própria para valorizar suportes, tanques, posicionadores e DPS de forma equilibrada."
        ),
        "antes": [
            "Métricas simples baseadas apenas em dano bruto ignoravam curas, escudos e controle de PA/PM.",
        ],
        "hoje": [
            "O Score TT pondera dano causado, cura em aliados, geração de armadura, dano absorvido, controle de PA/PM, remoção de resistência e sobrevivência.",
            "O maior Score TT do time vencedor recebe 👑 MVP e o destaque do time perdedor recebe 🛡️ SVP.",
        ],
    },
]


def obter_novidades(categoria: str = "Todas") -> List[dict]:
    if not categoria or categoria == "Todas":
        return list(CHANGELOG_ENTRIES)
    return [item for item in CHANGELOG_ENTRIES if item.get("categoria") == categoria]


def tem_novidades_recentes() -> bool:
    return any(bool(item.get("is_new")) for item in CHANGELOG_ENTRIES)