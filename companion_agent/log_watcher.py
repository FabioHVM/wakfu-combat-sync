import glob
import json
import os
import re
import time
from typing import Callable, List, Optional

PREFIXOS_COMBATE = (
    "[Registro de Lutas]",
    "[Information (combat)]",
    "[Information (combat) ]",
    "[Información (combate)]",
)

PREFIXOS_JOGO = (
    "[Registro de Jogo]",
    "[Information (game)]",
    "[Información (juego)]",
    "[Information (jeu)]",
)

# Estado persistente entre lutas (modulação e grupo)
MARCADORES_PERSISTENTES_JOGO = (
    "nível ajustado",
    "nível real",
    "adjusted to level",
    "real level",
    "nivel ajustado",
    "nivel real",
    "niveau modulé",
    "niveau réel",
    "saiu do grupo",
    "left the group",
)

# Recompensas pontuais da luta atual (não devem vazar para lutas futuras)
MARCADORES_RECOMPENSA_JOGO = (
    "baú do calabouço",
    "dungeon chest",
    "cofre de mazmorra",
    "coffre de donjon",
    "ficha ",
    "token",
    "jeton",
)

GATILHOS_FIM_COMBATE = (
    "O combate terminou",
    "Fim do combate",
    "ganhou o combate",
    "perdeu o combate",
    "The fight is over",
    "End of fight",
    "Le combat est terminé",
    "Fin du combat",
    "El combate ha terminado",
    "Fin del combate",
)


def _eh_linha_persistente_jogo(linha: str) -> bool:
    if not any(pref in linha for pref in PREFIXOS_JOGO):
        return False
    low = linha.lower()
    return any(m in low for m in MARCADORES_PERSISTENTES_JOGO)


def _eh_linha_relevante(linha: str) -> bool:
    if any(pref in linha for pref in PREFIXOS_COMBATE):
        return True
    if any(pref in linha for pref in PREFIXOS_JOGO):
        low = linha.lower()
        return any(m in low for m in MARCADORES_PERSISTENTES_JOGO) or any(
            m in low for m in MARCADORES_RECOMPENSA_JOGO
        )
    return False


def _pasta_dados_usuario() -> str:
    appdata = os.environ.get("APPDATA") or os.path.join(os.path.expanduser("~"), "AppData", "Roaming")
    return os.path.join(appdata, "WakfuCombatReport")


def salvar_caminho_log(caminho: str, arquivo_config: Optional[str] = None) -> None:
    destino = arquivo_config or os.path.join(_pasta_dados_usuario(), "config.json")
    try:
        os.makedirs(os.path.dirname(destino), exist_ok=True)
        with open(destino, "w", encoding="utf-8") as arquivo:
            json.dump({"caminho_log": os.path.abspath(caminho)}, arquivo, ensure_ascii=False, indent=2)
    except OSError:
        pass


def _caminho_salvo(arquivo_config: Optional[str] = None) -> Optional[str]:
    origem = arquivo_config or os.path.join(_pasta_dados_usuario(), "config.json")
    try:
        with open(origem, "r", encoding="utf-8") as arquivo:
            caminho = json.load(arquivo).get("caminho_log")
        if isinstance(caminho, str) and os.path.isfile(caminho):
            return caminho
    except (OSError, ValueError, AttributeError):
        pass
    return None


def _bibliotecas_steam(raizes: List[str]) -> List[str]:
    bibliotecas = list(raizes)
    for raiz in raizes:
        arquivo_vdf = os.path.join(raiz, "steamapps", "libraryfolders.vdf")
        try:
            with open(arquivo_vdf, "r", encoding="utf-8", errors="ignore") as arquivo:
                conteudo = arquivo.read()
        except OSError:
            continue
        for caminho in re.findall(r'"path"\s+"([^"]+)"', conteudo):
            bibliotecas.append(caminho.replace("\\\\", "\\"))
    return list(dict.fromkeys(os.path.normpath(caminho) for caminho in bibliotecas))


def localizar_log_wakfu(
    diretorio_appdata: Optional[str] = None,
    diretorios_steam: Optional[List[str]] = None,
    arquivo_config: Optional[str] = None,
) -> Optional[str]:
    salvo = _caminho_salvo(arquivo_config)
    if salvo:
        return salvo

    appdata = diretorio_appdata or os.environ.get("APPDATA") or os.path.join(
        os.path.expanduser("~"), "AppData", "Roaming"
    )
    candidatos = [
        os.path.join(appdata, "zaap", "gamesLogs", "wakfu", "logs", "wakfu_chat.log"),
        os.path.expanduser("~/.config/zaap/gamesLogs/wakfu/logs/wakfu_chat.log"),
        os.path.expanduser("~/Library/Logs/zaap/wakfu/logs/wakfu_chat.log"),
    ]
    candidatos.extend(glob.glob(os.path.join(
        appdata, "zaap", "gamesLogs", "wakfu", "**", "wakfu_chat.log"
    ), recursive=True))

    raizes_steam = diretorios_steam
    if raizes_steam is None:
        raizes_steam = [
            os.environ.get("STEAM_DIR", ""),
            os.path.join(os.environ.get("ProgramFiles(x86)", ""), "Steam"),
            os.path.join(os.environ.get("ProgramFiles", ""), "Steam"),
            os.path.expanduser("~/Steam"),
            os.path.expanduser("~/.steam/steam"),
            os.path.expanduser("~/.local/share/Steam"),
        ]
    raizes_steam = [os.path.abspath(p) for p in raizes_steam if p and os.path.isdir(p)]
    for biblioteca in _bibliotecas_steam(raizes_steam):
        pasta_jogo = os.path.join(biblioteca, "steamapps", "common", "Wakfu")
        candidatos.extend(glob.glob(os.path.join(pasta_jogo, "**", "wakfu_chat.log"), recursive=True))

    for caminho in candidatos:
        if os.path.isfile(caminho):
            return os.path.abspath(caminho)
    return None


def extrair_ultimo_combate_do_arquivo(caminho_log: str, max_linhas: int = 15000) -> List[str]:
    """Lê o final do arquivo e retorna o contexto de modulação + linhas do último combate encerrado."""
    if not caminho_log or not os.path.exists(caminho_log):
        return []

    try:
        with open(caminho_log, "r", encoding="utf-8", errors="ignore") as f:
            linhas = f.readlines()[-max_linhas:]
    except Exception:
        return []

    linhas_relevantes = [l.strip() for l in linhas if _eh_linha_relevante(l)]
    if not linhas_relevantes:
        return []

    idx_fim = -1
    for i in range(len(linhas_relevantes) - 1, -1, -1):
        if any(g.lower() in linhas_relevantes[i].lower() for g in GATILHOS_FIM_COMBATE):
            idx_fim = i
            break

    if idx_fim == -1:
        return []

    idx_cursor = idx_fim
    while idx_cursor > 0 and any(g.lower() in linhas_relevantes[idx_cursor - 1].lower() for g in GATILHOS_FIM_COMBATE):
        idx_cursor -= 1

    idx_inicio = 0
    for i in range(idx_cursor - 1, -1, -1):
        if any(g.lower() in linhas_relevantes[i].lower() for g in GATILHOS_FIM_COMBATE):
            idx_inicio = i + 1
            break

    # Preserva apenas estado de modulação/grupo anterior à luta (sem baús/fichas antigos)
    contexto_previo = [
        l for l in linhas_relevantes[:idx_inicio]
        if _eh_linha_persistente_jogo(l)
    ][-100:]

    bloco_luta = linhas_relevantes[idx_inicio:idx_fim + 1]
    linhas_combate_puro = [l for l in bloco_luta if any(pref in l for pref in PREFIXOS_COMBATE)]
    return (contexto_previo + bloco_luta) if len(linhas_combate_puro) >= 3 else []


class WakfuLogWatcher:
    def __init__(
        self,
        caminho_log: str,
        ao_finalizar_combate: Callable[[List[str]], None],
        ao_mudar_estado_jogo: Optional[Callable[[bool], None]] = None,
        aguardar_wakfu_aberto: bool = True,
    ):
        self.caminho_log = caminho_log
        self.ao_finalizar_combate = ao_finalizar_combate
        self.ao_mudar_estado_jogo = ao_mudar_estado_jogo
        self.aguardar_wakfu_aberto = aguardar_wakfu_aberto
        self.buffer_combate: List[str] = []
        self.historico_estado_jogo: List[str] = []
        self._rodando = False
        self._jogo_ativo: Optional[bool] = None

    def _notificar_estado_jogo(self, ativo: bool):
        if self._jogo_ativo != ativo:
            self._jogo_ativo = ativo
            if self.ao_mudar_estado_jogo:
                try:
                    self.ao_mudar_estado_jogo(ativo)
                except Exception:
                    pass

    def iniciar(self):
        try:
            from companion_agent.windows_startup import wakfu_esta_aberto
        except ImportError:
            from windows_startup import wakfu_esta_aberto

        self._rodando = True
        posicao_atual = 0
        if os.path.exists(self.caminho_log):
            try:
                with open(self.caminho_log, "r", encoding="utf-8", errors="ignore") as f:
                    f.seek(0, os.SEEK_END)
                    posicao_atual = f.tell()
            except Exception:
                posicao_atual = 0

        while self._rodando:
            if self.aguardar_wakfu_aberto:
                ativo = wakfu_esta_aberto()
                self._notificar_estado_jogo(ativo)
                if not ativo:
                    time.sleep(3.0)
                    continue
            else:
                self._notificar_estado_jogo(True)

            if not os.path.exists(self.caminho_log):
                time.sleep(2)
                continue

            try:
                with open(self.caminho_log, "r", encoding="utf-8", errors="ignore") as f:
                    f.seek(0, os.SEEK_END)
                    tamanho_real = f.tell()

                    if tamanho_real < posicao_atual:
                        posicao_atual = 0
                        self.buffer_combate.clear()
                        self.historico_estado_jogo.clear()

                    if tamanho_real > posicao_atual:
                        f.seek(posicao_atual)
                        novas_linhas = f.readlines()
                        if novas_linhas and not novas_linhas[-1].endswith("\n"):
                            linha_incompleta = novas_linhas.pop()
                            posicao_atual = f.tell() - len(linha_incompleta.encode("utf-8", errors="ignore"))
                        else:
                            posicao_atual = f.tell()

                        if novas_linhas:
                            self._processar_linhas(novas_linhas)
            except Exception:
                pass

            time.sleep(1.0)

    def parar(self):
        self._rodando = False

    def _processar_linhas(self, linhas: List[str]):
        for linha in linhas:
            if not _eh_linha_relevante(linha):
                continue

            linha_limpa = linha.strip()

            if any(pref in linha_limpa for pref in PREFIXOS_JOGO):
                if _eh_linha_persistente_jogo(linha_limpa):
                    self.historico_estado_jogo.append(linha_limpa)
                    if len(self.historico_estado_jogo) > 200:
                        self.historico_estado_jogo = self.historico_estado_jogo[-200:]
                self.buffer_combate.append(linha_limpa)
                continue

            self.buffer_combate.append(linha_limpa)

            if any(gatilho.lower() in linha_limpa.lower() for gatilho in GATILHOS_FIM_COMBATE):
                linhas_combate_puro = [
                    l for l in self.buffer_combate if any(pref in l for pref in PREFIXOS_COMBATE)
                ]
                if len(linhas_combate_puro) >= 3:
                    bloco_finalizado = list(self.historico_estado_jogo) + list(self.buffer_combate)
                    self.buffer_combate.clear()
                    self.ao_finalizar_combate(bloco_finalizado)
                else:
                    self.buffer_combate.clear()