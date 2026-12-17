import glob
import json
import os
import re
import threading
import time
from typing import Callable, Dict, List, Optional, Tuple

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

# Estado persistente entre lutas (modulação, estase e grupo)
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
    "entrou no grupo",
    "joined the group",
    "rejoint le groupe",
    "se ha unido al grupo",
    "estase",
    "stasis",
)

# Recompensas pontuais da luta atual (não devem vazar para lutas futuras)
MARCADORES_RECOMPENSA_JOGO = (
    "baú do calabouço",
    "dungeon chest",
    "cofre de mazmorra",
    "coffre de donjon",
    "ficha",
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
    "won the fight",
    "lost the fight",
    "Le combat est terminé",
    "Fin du combat",
    "a gagné le combat",
    "a perdu le combat",
    "El combate ha terminado",
    "Fin del combate",
    "ha ganado el combate",
    "ha perdido el combate",
)

STATUS_STANDBY = "standby"
STATUS_LOG_AUSENTE = "log_ausente"
STATUS_MONITORANDO = "monitorando"
STATUS_FINALIZANDO_COMBATE = "finalizando_combate"

_GATILHOS_FIM_LOWER = tuple(g.lower() for g in GATILHOS_FIM_COMBATE)
_MIN_LINHAS_COMBATE_PURO = 3
_MAX_HISTORICO_ESTADO_JOGO = 200
_BYTES_SEMEADURA_INICIAL = 256 * 1024  # 256 KB do final do log para recuperar modulação ativa
_JANELA_AGRUPAMENTO_FIM_SEC = 2.0  # Aguarda drops de Baú/Ficha no [Registro de Jogo] após fim da luta

_RE_MODULADO = re.compile(
    r"(?:n[ií]vel\s+ajustado|adjusted\s+to\s+level|niveau\s+modul[ée])[^0-9]{0,25}(\d{1,3})\b",
    re.IGNORECASE,
)
_RE_NIVEL_REAL = re.compile(
    r"(?:n[ií]vel\s+real|real\s+level|niveau\s+r[ée]el)",
    re.IGNORECASE,
)
_RE_NIVEL_REAL_VALOR = re.compile(
    r"(?:n[ií]vel\s+real|real\s+level|niveau\s+r[ée]el)[^0-9]{0,20}(\d{1,3})\b",
    re.IGNORECASE,
)
_RE_ESTASE = re.compile(
    r"(?:estase|stasis|estasis)[^0-9%]{0,25}(\d{1,2})(?!\s*%|\d)",
    re.IGNORECASE,
)


def _tem_prefixo_combate(linha: str) -> bool:
    return any(pref in linha for pref in PREFIXOS_COMBATE)


def _tem_prefixo_jogo(linha: str) -> bool:
    return any(pref in linha for pref in PREFIXOS_JOGO)


def _extrair_corpo_jogo(linha: str) -> str:
    """Remove o timestamp/cabeçalho e devolve apenas a mensagem após o prefixo de jogo."""
    for pref in PREFIXOS_JOGO:
        idx = linha.find(pref)
        if idx != -1:
            return linha[idx + len(pref):].strip()
    return linha.strip()


def _eh_gatilho_fim_combate(linha: str) -> bool:
    low = linha.lower()
    return any(gatilho in low for gatilho in _GATILHOS_FIM_LOWER)


def _eh_linha_persistente_jogo(linha: str) -> bool:
    if not _tem_prefixo_jogo(linha):
        return False
    low = linha.lower()
    return any(m in low for m in MARCADORES_PERSISTENTES_JOGO)


def _eh_linha_relevante(linha: str) -> bool:
    if _tem_prefixo_combate(linha):
        return True
    if _tem_prefixo_jogo(linha):
        low = linha.lower()
        return any(m in low for m in MARCADORES_PERSISTENTES_JOGO) or any(
            m in low for m in MARCADORES_RECOMPENSA_JOGO
        )
    return False


def _contexto_vazio() -> dict:
    return {
        "nivel_modulado": None,
        "esta_modulado": False,
        "nivel_real": None,
        "estase": None,
        "atualizado_em": None,
        "resumo": "",
    }


def _formatar_resumo_contexto(ctx: dict) -> str:
    partes: List[str] = []
    estase = ctx.get("estase")
    if isinstance(estase, int) and 1 <= estase <= 10:
        partes.append(f"Estase {estase}")
    if ctx.get("esta_modulado") and isinstance(ctx.get("nivel_modulado"), int):
        partes.append(f"Mod. Nvl {ctx['nivel_modulado']}")
    elif isinstance(ctx.get("nivel_real"), int):
        partes.append(f"Nvl real {ctx['nivel_real']}")
    return " • ".join(partes)


def _assinatura_contexto(ctx: dict) -> Tuple[Optional[int], bool, Optional[int], Optional[int]]:
    return (
        ctx.get("nivel_modulado"),
        bool(ctx.get("esta_modulado")),
        ctx.get("nivel_real"),
        ctx.get("estase"),
    )


def _atualizar_contexto_com_linha(ctx: dict, linha: str) -> bool:
    """Atualiza o dicionário `ctx` a partir de uma linha persistente de jogo. Retorna True se mudou."""
    if not _eh_linha_persistente_jogo(linha):
        return False

    corpo = _extrair_corpo_jogo(linha)
    antes = _assinatura_contexto(ctx)

    m_mod = _RE_MODULADO.search(corpo)
    m_real = _RE_NIVEL_REAL.search(corpo)

    if m_mod and (not m_real or m_mod.start() > m_real.start()):
        nivel = int(m_mod.group(1))
        if 1 <= nivel <= 245:
            ctx["esta_modulado"] = True
            ctx["nivel_modulado"] = nivel
    elif m_real:
        ctx["esta_modulado"] = False
        ctx["nivel_modulado"] = None
        m_val = _RE_NIVEL_REAL_VALOR.search(corpo)
        if m_val:
            nivel_real = int(m_val.group(1))
            if 1 <= nivel_real <= 245:
                ctx["nivel_real"] = nivel_real

    m_est = _RE_ESTASE.search(corpo)
    if m_est:
        estase = int(m_est.group(1))
        if 1 <= estase <= 10:
            ctx["estase"] = estase

    if _assinatura_contexto(ctx) != antes:
        ctx["atualizado_em"] = time.time()
        ctx["resumo"] = _formatar_resumo_contexto(ctx)
        return True
    return False


def extrair_contexto_de_linhas(linhas: List[str]) -> dict:
    """Extrai o último estado conhecido de Estase/modulação a partir de linhas brutas."""
    ctx = _contexto_vazio()
    for linha in linhas:
        _atualizar_contexto_com_linha(ctx, linha)
    return ctx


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

    existentes = list(dict.fromkeys(
        os.path.abspath(caminho) for caminho in candidatos if os.path.isfile(caminho)
    ))
    if not existentes:
        return None

    existentes.sort(key=lambda p: os.path.getmtime(p), reverse=True)
    return existentes[0]


def _segmentar_combates_de_linhas(linhas: List[str]) -> List[List[str]]:
    """Segmenta uma sequência de linhas brutas em blocos completos de combates finalizados."""
    linhas_relevantes = [l.strip() for l in linhas if _eh_linha_relevante(l)]
    if not linhas_relevantes:
        return []

    combates: List[List[str]] = []
    historico_estado: List[str] = []
    buffer_atual: List[str] = []
    fim_detectado = False

    def _concluir_buffer():
        nonlocal buffer_atual, fim_detectado
        if not buffer_atual:
            fim_detectado = False
            return
        linhas_combate_puro = [l for l in buffer_atual if _tem_prefixo_combate(l)]
        if len(linhas_combate_puro) >= _MIN_LINHAS_COMBATE_PURO:
            combates.append(list(historico_estado[-100:]) + list(buffer_atual))
        buffer_atual = []
        fim_detectado = False

    for linha in linhas_relevantes:
        if _tem_prefixo_jogo(linha):
            if _eh_linha_persistente_jogo(linha):
                historico_estado.append(linha)
                if len(historico_estado) > _MAX_HISTORICO_ESTADO_JOGO:
                    historico_estado = historico_estado[-_MAX_HISTORICO_ESTADO_JOGO:]
            buffer_atual.append(linha)
            continue

        if _eh_gatilho_fim_combate(linha):
            buffer_atual.append(linha)
            fim_detectado = True
            continue

        if fim_detectado:
            _concluir_buffer()

        buffer_atual.append(linha)

    if fim_detectado:
        _concluir_buffer()

    return combates


def extrair_combates_recentes_do_arquivo(caminho_log: str, max_linhas: int = 15000) -> List[List[str]]:
    """Lê o final do arquivo e retorna todos os combates finalizados com seus contextos de modulação."""
    if not caminho_log or not os.path.isfile(caminho_log):
        return []

    try:
        with open(caminho_log, "r", encoding="utf-8", errors="ignore") as f:
            linhas = f.readlines()[-max_linhas:]
    except OSError:
        return []

    return _segmentar_combates_de_linhas(linhas)


def extrair_ultimo_combate_do_arquivo(caminho_log: str, max_linhas: int = 15000) -> List[str]:
    """Lê o final do arquivo e retorna o contexto de modulação + linhas do último combate encerrado."""
    combates = extrair_combates_recentes_do_arquivo(caminho_log, max_linhas=max_linhas)
    return combates[-1] if combates else []


class WakfuLogWatcher:
    def __init__(
        self,
        caminho_log: str,
        ao_finalizar_combate: Callable[[List[str]], None],
        ao_mudar_estado_jogo: Optional[Callable[[bool], None]] = None,
        aguardar_wakfu_aberto: bool = True,
        ao_mudar_status_watcher: Optional[Callable[[str, dict], None]] = None,
        ao_mudar_contexto_jogo: Optional[Callable[[dict], None]] = None,
    ):
        self.caminho_log = caminho_log
        self.ao_finalizar_combate = ao_finalizar_combate
        self.ao_mudar_estado_jogo = ao_mudar_estado_jogo
        self.aguardar_wakfu_aberto = aguardar_wakfu_aberto
        self.ao_mudar_status_watcher = ao_mudar_status_watcher
        self.ao_mudar_contexto_jogo = ao_mudar_contexto_jogo

        self._estado_lock = threading.RLock()
        self.buffer_combate: List[str] = []
        self.historico_estado_jogo: List[str] = []
        self._contexto_jogo: dict = _contexto_vazio()
        self._rodando = False
        self._stop_event = threading.Event()
        self._jogo_ativo: Optional[bool] = None
        self._status_watcher: str = STATUS_STANDBY
        self._status_assinatura: Optional[Tuple[str, bool]] = None
        self._fim_combate_pendente_em: Optional[float] = None

    def obter_estado_contexto(self) -> dict:
        """Retorna cópia thread-safe do último estado conhecido de Estase/modulação."""
        with self._estado_lock:
            return dict(self._contexto_jogo)

    def obter_status_monitoramento(self) -> Dict:
        """Retorna snapshot thread-safe do estado passivo atual do watcher."""
        with self._estado_lock:
            log_existe = bool(self.caminho_log and os.path.isfile(self.caminho_log))
            return {
                "status": self._status_watcher,
                "log_existe": log_existe,
                "jogo_ativo": bool(self._jogo_ativo),
                "em_combate": any(_tem_prefixo_combate(l) for l in self.buffer_combate),
                "caminho_log": self.caminho_log,
                "contexto": dict(self._contexto_jogo),
            }

    def _notificar_estado_jogo(self, ativo: bool) -> None:
        mudou = False
        with self._estado_lock:
            if self._jogo_ativo != ativo:
                self._jogo_ativo = ativo
                mudou = True
        if mudou and self.ao_mudar_estado_jogo:
            try:
                self.ao_mudar_estado_jogo(ativo)
            except Exception:
                pass

    def _notificar_contexto(self, snapshot: dict) -> None:
        if self.ao_mudar_contexto_jogo:
            try:
                self.ao_mudar_contexto_jogo(snapshot)
            except Exception:
                pass

    def _notificar_status(self, status: str, *, log_existe: bool) -> None:
        assinatura = (status, bool(log_existe))
        payload: Optional[dict] = None
        with self._estado_lock:
            if self._status_assinatura != assinatura:
                self._status_assinatura = assinatura
                self._status_watcher = status
                payload = {
                    "log_existe": bool(log_existe),
                    "jogo_ativo": bool(self._jogo_ativo),
                    "em_combate": any(_tem_prefixo_combate(l) for l in self.buffer_combate),
                    "caminho_log": self.caminho_log,
                    "contexto": dict(self._contexto_jogo),
                }
        if payload is not None and self.ao_mudar_status_watcher:
            try:
                self.ao_mudar_status_watcher(status, payload)
            except Exception:
                pass

    def _semear_estado_jogo_do_arquivo(self) -> int:
        """Recupera o estado recente de modulação/estase/grupo já presente no log e retorna o offset EOF."""
        with self._estado_lock:
            antes = _assinatura_contexto(self._contexto_jogo)
            self.historico_estado_jogo.clear()
            self._contexto_jogo = _contexto_vazio()

        if not self.caminho_log or not os.path.isfile(self.caminho_log):
            return 0

        try:
            with open(self.caminho_log, "rb") as f:
                f.seek(0, os.SEEK_END)
                tamanho = f.tell()
                inicio_leitura = max(0, tamanho - _BYTES_SEMEADURA_INICIAL)
                f.seek(inicio_leitura)
                bloco = f.read(tamanho - inicio_leitura)

            texto = bloco.decode("utf-8", errors="ignore")
            linhas = texto.splitlines()
            if inicio_leitura > 0 and linhas:
                linhas = linhas[1:]

            snapshot_notificar: Optional[dict] = None
            with self._estado_lock:
                for linha in linhas:
                    if _eh_linha_persistente_jogo(linha):
                        limpa = linha.strip()
                        self.historico_estado_jogo.append(limpa)
                        _atualizar_contexto_com_linha(self._contexto_jogo, limpa)
                if len(self.historico_estado_jogo) > _MAX_HISTORICO_ESTADO_JOGO:
                    self.historico_estado_jogo = self.historico_estado_jogo[-_MAX_HISTORICO_ESTADO_JOGO:]
                if _assinatura_contexto(self._contexto_jogo) != antes:
                    snapshot_notificar = dict(self._contexto_jogo)

            if snapshot_notificar is not None:
                self._notificar_contexto(snapshot_notificar)

            return tamanho
        except OSError:
            return 0

    def _flush_buffer_combate(self) -> None:
        bloco_finalizado: Optional[List[str]] = None
        with self._estado_lock:
            self._fim_combate_pendente_em = None
            if not self.buffer_combate:
                return
            linhas_combate_puro = [l for l in self.buffer_combate if _tem_prefixo_combate(l)]
            if len(linhas_combate_puro) >= _MIN_LINHAS_COMBATE_PURO:
                bloco_finalizado = list(self.historico_estado_jogo) + list(self.buffer_combate)
            self.buffer_combate.clear()

        if bloco_finalizado:
            self.ao_finalizar_combate(bloco_finalizado)

    def _resetar_apos_truncamento(self) -> None:
        snapshot_notificar: Optional[dict] = None
        with self._estado_lock:
            antes = _assinatura_contexto(self._contexto_jogo)
            self.buffer_combate.clear()
            self.historico_estado_jogo.clear()
            self._contexto_jogo = _contexto_vazio()
            if _assinatura_contexto(self._contexto_jogo) != antes:
                snapshot_notificar = dict(self._contexto_jogo)
        if snapshot_notificar is not None:
            self._notificar_contexto(snapshot_notificar)

    def iniciar(self) -> None:
        try:
            from companion_agent.windows_startup import wakfu_esta_aberto
        except ImportError:
            from windows_startup import wakfu_esta_aberto

        self._rodando = True
        self._stop_event.clear()
        posicao_atual = self._semear_estado_jogo_do_arquivo()

        while self._rodando and not self._stop_event.is_set():
            log_existe = bool(self.caminho_log and os.path.isfile(self.caminho_log))

            if self.aguardar_wakfu_aberto:
                ativo = wakfu_esta_aberto()
                if not ativo:
                    if self._fim_combate_pendente_em is not None:
                        self._flush_buffer_combate()
                    self._notificar_estado_jogo(False)
                    self._notificar_status(STATUS_STANDBY, log_existe=log_existe)
                    self._stop_event.wait(3.0)
                    continue
                self._notificar_estado_jogo(True)
            else:
                self._notificar_estado_jogo(True)

            if not log_existe:
                if self._fim_combate_pendente_em is not None:
                    self._flush_buffer_combate()
                self._notificar_status(STATUS_LOG_AUSENTE, log_existe=False)
                self._stop_event.wait(2.0)
                continue

            try:
                with open(self.caminho_log, "rb") as f:
                    f.seek(0, os.SEEK_END)
                    tamanho_real = f.tell()

                    if tamanho_real < posicao_atual:
                        if self._fim_combate_pendente_em is not None:
                            self._flush_buffer_combate()
                        self._resetar_apos_truncamento()
                        posicao_atual = 0

                    if tamanho_real > posicao_atual:
                        f.seek(posicao_atual)
                        chunk = f.read(tamanho_real - posicao_atual)
                        ultimo_nl = chunk.rfind(b"\n")
                        if ultimo_nl != -1:
                            posicao_atual += ultimo_nl + 1
                            texto_completo = chunk[:ultimo_nl + 1].decode("utf-8", errors="replace")
                            novas_linhas = texto_completo.splitlines()
                            if novas_linhas:
                                self._processar_linhas(novas_linhas, aguardar_continuacao=True)
            except OSError:
                pass

            if (
                self._fim_combate_pendente_em is not None
                and (time.monotonic() - self._fim_combate_pendente_em) >= _JANELA_AGRUPAMENTO_FIM_SEC
            ):
                self._flush_buffer_combate()

            pendente = self._fim_combate_pendente_em is not None
            novo_status = STATUS_FINALIZANDO_COMBATE if pendente else STATUS_MONITORANDO
            self._notificar_status(novo_status, log_existe=True)

            intervalo = 0.25 if pendente else 0.8
            self._stop_event.wait(intervalo)

        if self._fim_combate_pendente_em is not None:
            self._flush_buffer_combate()

    def parar(self) -> None:
        self._rodando = False
        self._stop_event.set()

    def _processar_linhas(self, linhas: List[str], aguardar_continuacao: bool = False) -> None:
        contexto_mudou = False
        snapshot_ctx: Optional[dict] = None

        for linha in linhas:
            if not _eh_linha_relevante(linha):
                continue

            linha_limpa = linha.strip()

            if _tem_prefixo_jogo(linha_limpa):
                with self._estado_lock:
                    if _eh_linha_persistente_jogo(linha_limpa):
                        self.historico_estado_jogo.append(linha_limpa)
                        if len(self.historico_estado_jogo) > _MAX_HISTORICO_ESTADO_JOGO:
                            self.historico_estado_jogo = self.historico_estado_jogo[-_MAX_HISTORICO_ESTADO_JOGO:]
                        if _atualizar_contexto_com_linha(self._contexto_jogo, linha_limpa):
                            contexto_mudou = True
                            snapshot_ctx = dict(self._contexto_jogo)
                    self.buffer_combate.append(linha_limpa)
                continue

            if _eh_gatilho_fim_combate(linha_limpa):
                with self._estado_lock:
                    self.buffer_combate.append(linha_limpa)
                    self._fim_combate_pendente_em = time.monotonic()
                continue

            if self._fim_combate_pendente_em is not None:
                self._flush_buffer_combate()

            with self._estado_lock:
                self.buffer_combate.append(linha_limpa)

        if contexto_mudou and snapshot_ctx is not None:
            self._notificar_contexto(snapshot_ctx)

        if not aguardar_continuacao and self._fim_combate_pendente_em is not None:
            self._flush_buffer_combate()
