from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import datetime, timezone
import json
import math
import os
import tempfile
import threading
import time
from typing import Callable, Dict, List, Optional, Tuple
from urllib.parse import urlsplit
import zipfile

try:
    import tomllib
except ModuleNotFoundError:  # Python < 3.11
    tomllib = None  # type: ignore[assignment]

import requests
from requests.adapters import HTTPAdapter

from config.constants import SERVIDORES_DISPONIVEIS
from config.seasons import (
    DEFAULT_SEASON_ID,
    acumular_vitorias_pvm_temporada,
    avaliar_tier_pvm as _avaliar_tier_e_requisitos,
    ids_temporada,
    obter_temporada,
    partida_pertence_a_temporada,
)
from models.telemetry_contract import PARSER_VERSION, TELEMETRY_SCHEMA_VERSION
from parser.combat_parser import extrair_combates_do_log
from services.ankama_profile import buscar_personagens_ankama
from services.class_detector import (
    CATEGORIA_COMMON,
    CATEGORIA_PVP,
    CATEGORIA_PVM_RANKED,
    classificar_categoria_combate,
)
from services.telemetry import gerar_match_id

# ----------------------------------------------------------------------
# Constantes de Domínio & Telemetria
# ----------------------------------------------------------------------

_TIPOS_EVENTO_DIAGNOSTICO = frozenset({"sync_match", "offline_queue", "parse_ignored", "parser_ignored"})
_RESULTADOS_DIAGNOSTICO = frozenset({"ok", "duplicado", "erro", "ignorado"})
MIN_NICKNAME_LEN = 3

_TELEMETRY_MAX_BYTES = 512 * 1024  # 512 KB
_TELEMETRY_KEEP_LINES = 2000
_PERFIL_CACHE_TTL_SEC = 15.0
_LIMITE_ULTIMAS_PARTIDAS = 15

_BADGES_CATALOGO_AGENTE = {
    "fundador_era_zero": {
        "icone": "💠",
        "nome": "Fundador da Era Zero",
        "cor_texto": "#0AC8B9",
        "cor_borda": "#0E7490",
        "bg": "#0B2230",
    },
}

_CHAVES_DANO = (
    "dano_causado",
    "damage_dealt",
    "total_damage",
    "damage",
    "dano_total",
    "damage_done",
    "dano",
)
_CHAVES_CURA = (
    "cura_realizada",
    "healing_done",
    "total_healing",
    "healing",
    "cura_total",
    "healing_performed",
    "cura",
)
_CHAVES_SCORE_TT = (
    "score_mvp",
    "score_tt",
    "mvp_score",
    "tt_score",
    "pontuacao_tt",
)


def _servidor_padrao() -> str:
    return SERVIDORES_DISPONIVEIS[0] if SERVIDORES_DISPONIVEIS else "Ogrest"


# ----------------------------------------------------------------------
# Utilitários de Sanitização, Conversão e Persistência Atômica
# ----------------------------------------------------------------------


def _safe_int(valor: object, default: int = 0) -> int:
    if valor is None or isinstance(valor, bool):
        return default
    try:
        num = float(valor)
        return int(num) if math.isfinite(num) else default
    except (TypeError, ValueError):
        return default


def _safe_float(valor: object, default: float = 0.0) -> float:
    if valor is None or isinstance(valor, bool):
        return default
    try:
        num = float(valor)
        return num if math.isfinite(num) else default
    except (TypeError, ValueError):
        return default


def _primeiro_numero_valido(registro: dict, chaves: Tuple[str, ...], default: float = 0.0) -> float:
    for chave in chaves:
        if chave in registro and registro[chave] is not None:
            val = _safe_float(registro[chave], default=math.nan)
            if math.isfinite(val):
                return val
    return default


def _validar_ankama_tag(ankama_tag: str) -> bool:
    tag = str(ankama_tag or "").strip()
    if "#" not in tag:
        return False
    nome, _, sufixo = tag.partition("#")
    return bool(nome.strip()) and sufixo.strip().isdigit()


def _filtrar_personagens(personagens: object) -> List[dict]:
    if not isinstance(personagens, list):
        return []
    return [
        personagem for personagem in personagens
        if isinstance(personagem, dict)
        and isinstance(personagem.get("nome"), str)
        and personagem["nome"].strip()
        and isinstance(personagem.get("classe"), str)
    ]


def _timestamp_diagnostico(valor: object) -> Optional[str]:
    if not isinstance(valor, str) or len(valor) != 20:
        return None
    try:
        parsed = time.strptime(valor, "%Y-%m-%dT%H:%M:%SZ")
        return valor if time.strftime("%Y-%m-%dT%H:%M:%SZ", parsed) == valor else None
    except ValueError:
        return None


def _json_seguro(resp: requests.Response) -> dict:
    try:
        data = resp.json()
        return data if isinstance(data, dict) else {}
    except (ValueError, TypeError):
        return {}


def _traduzir_erro_rede(exc: Exception) -> str:
    if isinstance(exc, requests.Timeout):
        return "Tempo esgotado ao conectar ao servidor. Tente novamente em instantes."
    if isinstance(exc, requests.ConnectionError):
        return "Sem conexão com a internet ou servidor inacessível no momento."
    if isinstance(exc, requests.RequestException):
        return "Falha de comunicação com o servidor. Tente novamente em instantes."
    return str(exc)


def _traduzir_mensagem_auth(mensagem: str, status_code: int = 0) -> str:
    low = (mensagem or "").strip().lower()
    if "invalid login credentials" in low or "invalid credentials" in low:
        return "E-mail ou senha incorretos."
    if "email not confirmed" in low:
        return "Confirme seu e-mail antes de entrar (verifique caixa de entrada e spam)."
    if "user already registered" in low or "already exists" in low:
        return "Já existe uma conta cadastrada com este e-mail."
    if "password should be at least" in low:
        return "A senha não atende ao tamanho mínimo exigido (6+ caracteres)."
    if "rate limit" in low or status_code == 429:
        return "Muitas tentativas em sequência. Aguarde alguns minutos e tente novamente."
    if "unable to validate email" in low or "invalid email" in low:
        return "Informe um endereço de e-mail válido."
    if status_code >= 500:
        return "Servidor temporariamente indisponível. Tente novamente em alguns instantes."
    return mensagem or f"Não foi possível concluir a operação (HTTP {status_code})."


def _escrever_json_atomico(caminho: str, dados: object, indent: Optional[int] = None) -> None:
    """Grava JSON via arquivo temporário e troca atômica para evitar corrupção em disco."""
    pasta = os.path.dirname(caminho) or "."
    os.makedirs(pasta, exist_ok=True)
    fd, tmp_path = tempfile.mkstemp(prefix=".tmp_", suffix=".json", dir=pasta)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as arquivo:
            json.dump(dados, arquivo, ensure_ascii=False, indent=indent)
        os.replace(tmp_path, caminho)
    except Exception:
        try:
            if os.path.exists(tmp_path):
                os.remove(tmp_path)
        except OSError:
            pass
        raise


def _sanitizar_evento_diagnostico(evento: object) -> Optional[dict]:
    if not isinstance(evento, dict):
        return None
    tipo_evento = evento.get("event_type")
    if not isinstance(tipo_evento, str) or tipo_evento not in _TIPOS_EVENTO_DIAGNOSTICO:
        return None

    seguro: dict = {"event_type": tipo_evento}
    timestamp = _timestamp_diagnostico(evento.get("timestamp"))
    if timestamp:
        seguro["timestamp"] = timestamp

    outcome = evento.get("outcome")
    if isinstance(outcome, str) and outcome in _RESULTADOS_DIAGNOSTICO:
        seguro["outcome"] = outcome

    duracao = evento.get("duration_ms")
    if isinstance(duracao, int) and not isinstance(duracao, bool) and 0 <= duracao <= 86400000:
        seguro["duration_ms"] = duracao
    elif isinstance(duracao, float) and math.isfinite(duracao) and 0 <= duracao <= 86400000:
        seguro["duration_ms"] = duracao

    seguro["parser_version"] = PARSER_VERSION
    seguro["schema_version"] = TELEMETRY_SCHEMA_VERSION
    return seguro


def _parse_ts_utc(valor: object) -> Optional[datetime]:
    texto = str(valor or "").strip()
    if not texto:
        return None
    if texto.endswith("Z"):
        texto = texto[:-1] + "+00:00"
    try:
        dt = datetime.fromisoformat(texto)
        return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
    except ValueError:
        try:
            dt = datetime.fromisoformat(texto[:10])
            return dt.replace(tzinfo=timezone.utc)
        except ValueError:
            return None


def _quote_postgrest_in(valores: List[str]) -> str:
    """Formata lista segura para filtro PostgREST `in.(...)`, preservando nomes com espaços."""
    itens = []
    for valor in valores:
        limpo = str(valor or "").strip()
        if limpo:
            escapado = limpo.replace("\\", "\\\\").replace('"', '\\"')
            itens.append(f'"{escapado}"')
    return f"({','.join(itens)})"


# ----------------------------------------------------------------------
# Configuração de Ambiente & Caminhos Locais
# ----------------------------------------------------------------------


def _ler_secrets_toml(caminho: str) -> Tuple[Optional[str], Optional[str]]:
    if not os.path.exists(caminho):
        return None, None
    try:
        if tomllib is not None:
            with open(caminho, "rb") as arquivo:
                dados = tomllib.load(arquivo)
            url = str(dados.get("SUPABASE_URL") or "").strip() or None
            key = str(dados.get("SUPABASE_ANON_KEY") or dados.get("SUPABASE_KEY") or "").strip() or None
            return url, key

        url_found: Optional[str] = None
        key_found: Optional[str] = None
        with open(caminho, "r", encoding="utf-8") as arquivo:
            for linha in arquivo:
                limpa = linha.split("#", 1)[0].strip()
                if limpa.startswith("SUPABASE_URL") and "=" in limpa and not url_found:
                    url_found = limpa.split("=", 1)[1].strip().strip('"').strip("'")
                elif (limpa.startswith("SUPABASE_KEY") or limpa.startswith("SUPABASE_ANON_KEY")) and "=" in limpa and not key_found:
                    key_found = limpa.split("=", 1)[1].strip().strip('"').strip("'")
        return url_found, key_found
    except Exception:
        return None, None


def _carregar_config_supabase() -> Tuple[str, str]:
    """Carrega SUPABASE_URL e SUPABASE_ANON_KEY de env, secrets.toml ou fallback."""
    url = (os.environ.get("SUPABASE_URL") or "").strip() or None
    key = (os.environ.get("SUPABASE_ANON_KEY") or os.environ.get("SUPABASE_KEY") or "").strip() or None

    if not url or not key:
        caminhos_secrets = [
            os.path.join(os.path.dirname(__file__), "..", ".streamlit", "secrets.toml"),
            os.path.join(os.getcwd(), ".streamlit", "secrets.toml"),
            os.path.join(os.getcwd(), "wakfu_report", ".streamlit", "secrets.toml"),
        ]
        for caminho in caminhos_secrets:
            sec_url, sec_key = _ler_secrets_toml(caminho)
            url = url or sec_url
            key = key or sec_key
            if url and key:
                break

    url = url or "https://pogdlzbgjiweimwsosxy.supabase.co"
    key = key or "sb_publishable_qdgsBomDjcY6-_iejkmnkQ_grRuGaJl"

    parts = urlsplit(url)
    if parts.scheme and parts.netloc:
        url = f"{parts.scheme}://{parts.netloc}"

    return url.rstrip("/"), key


SUPABASE_URL, SUPABASE_ANON_KEY = _carregar_config_supabase()

_APPDATA_BASE = os.environ.get("APPDATA") or os.path.expanduser("~")
PASTA_DADOS = os.path.join(_APPDATA_BASE, "WakfuCombatReport")
ARQUIVO_SESSAO = os.path.join(PASTA_DADOS, "session.json")
PASTA_FILA_OFFLINE = os.path.join(PASTA_DADOS, "pending_uploads")

os.makedirs(PASTA_DADOS, exist_ok=True)
os.makedirs(PASTA_FILA_OFFLINE, exist_ok=True)


# ----------------------------------------------------------------------
# Componentes Internos de Armazenamento e Fila Resiliente
# ----------------------------------------------------------------------


class TelemetryStore:
    """Gerencia logs locais de telemetria com cache em memória e rotação automática."""

    def __init__(self, pasta_dados: str, pasta_fila: str):
        self.arquivo_eventos = os.path.join(pasta_dados, "telemetry_events.jsonl")
        self.pasta_fila = pasta_fila
        self._lock = threading.Lock()
        self._cache_assinatura: Optional[Tuple[int, int]] = None
        self._cache_eventos: List[dict] = []

    def registrar(
        self,
        event_type: str,
        outcome: str,
        match_id: Optional[str] = None,
        detail: Optional[str] = None,
        duration_ms: Optional[int] = None,
    ) -> None:
        registro = {
            "timestamp": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
            "event_type": event_type,
            "outcome": outcome,
            "match_id": match_id,
            "parser_version": PARSER_VERSION,
            "schema_version": TELEMETRY_SCHEMA_VERSION,
            "detail": detail,
            "duration_ms": duration_ms,
        }
        with self._lock:
            try:
                os.makedirs(os.path.dirname(self.arquivo_eventos) or ".", exist_ok=True)
                with open(self.arquivo_eventos, "a", encoding="utf-8") as arquivo:
                    arquivo.write(json.dumps(registro, ensure_ascii=False) + "\n")
                self._cache_assinatura = None
                self._rotacionar_se_necessario()
            except OSError:
                pass

    def _rotacionar_se_necessario(self) -> None:
        try:
            stat = os.stat(self.arquivo_eventos)
            if stat.st_size <= _TELEMETRY_MAX_BYTES:
                return
            with open(self.arquivo_eventos, "r", encoding="utf-8") as arquivo:
                linhas = arquivo.readlines()
            if len(linhas) <= _TELEMETRY_KEEP_LINES:
                return
            ultimas = linhas[-_TELEMETRY_KEEP_LINES:]
            pasta = os.path.dirname(self.arquivo_eventos) or "."
            fd, tmp_path = tempfile.mkstemp(prefix=".tmp_tel_", suffix=".jsonl", dir=pasta)
            try:
                with os.fdopen(fd, "w", encoding="utf-8") as tmp_arq:
                    tmp_arq.writelines(ultimas)
                os.replace(tmp_path, self.arquivo_eventos)
                self._cache_assinatura = None
            except Exception:
                if os.path.exists(tmp_path):
                    os.remove(tmp_path)
        except OSError:
            pass

    def ler_eventos(self) -> List[dict]:
        with self._lock:
            try:
                stat = os.stat(self.arquivo_eventos)
                assinatura = (stat.st_mtime_ns, stat.st_size)
                if self._cache_assinatura == assinatura:
                    return list(self._cache_eventos)

                eventos: List[dict] = []
                with open(self.arquivo_eventos, "r", encoding="utf-8") as arquivo:
                    for linha in arquivo:
                        try:
                            item = json.loads(linha)
                            if isinstance(item, dict):
                                eventos.append(item)
                        except json.JSONDecodeError:
                            continue

                self._cache_assinatura = assinatura
                self._cache_eventos = eventos
                return list(eventos)
            except OSError:
                self._cache_assinatura = None
                self._cache_eventos = []
                return []

    def contar_fila(self) -> Dict[str, int]:
        """Contagem rápida da fila offline sem reler o arquivo de eventos."""
        pendentes = 0
        falhas = 0
        corrompidos = 0
        try:
            for nome in os.listdir(self.pasta_fila):
                low = nome.lower()
                if low.endswith(".json"):
                    pendentes += 1
                elif low.endswith(".failed"):
                    falhas += 1
                elif low.endswith(".corrupted"):
                    corrompidos += 1
        except OSError:
            pass
        return {
            "pendentes": pendentes,
            "falhas_fila": falhas,
            "corrompidos_fila": corrompidos,
        }

    def obter_status_operacional(self) -> Dict:
        contagem = self.contar_fila()

        eventos = self.ler_eventos()
        hoje = time.strftime("%Y-%m-%d", time.gmtime())
        eventos_hoje = [e for e in eventos if str(e.get("timestamp", "")).startswith(hoje)]
        sync_events = [e for e in eventos_hoje if e.get("event_type") == "sync_match"]
        ignored_events = [e for e in eventos_hoje if e.get("event_type") in ("parse_ignored", "parser_ignored")]
        failures = [e for e in sync_events if e.get("outcome") not in ("ok", "duplicado")]
        latencias = [int(e["duration_ms"]) for e in sync_events if isinstance(e.get("duration_ms"), (int, float))]

        ultima_sincronizacao = None
        for evento in reversed(eventos):
            if evento.get("event_type") == "sync_match":
                ultima_sincronizacao = {
                    "timestamp": evento.get("timestamp"),
                    "outcome": evento.get("outcome"),
                    "match_id": evento.get("match_id"),
                }
                break

        total_parseados = len(sync_events) + len(ignored_events)
        taxa_ignorados = round(len(ignored_events) * 100.0 / total_parseados, 2) if total_parseados else 0.0
        volume_diario = len([e for e in sync_events if e.get("outcome") in ("ok", "duplicado")])

        return {
            "pendentes": contagem["pendentes"],
            "falhas_fila": contagem["falhas_fila"],
            "corrompidos_fila": contagem["corrompidos_fila"],
            "ultima_sincronizacao": ultima_sincronizacao,
            "taxa_eventos_ignorados_pct": taxa_ignorados,
            "falhas_sincronizacao_hoje": len(failures),
            "latencia_ingestao_ms_media": round(sum(latencias) / len(latencias), 2) if latencias else 0.0,
            "volume_diario_partidas": volume_diario,
            "arquivo_eventos": self.arquivo_eventos,
            "pasta_fila": self.pasta_fila,
            "parser_version": PARSER_VERSION,
            "schema_version": TELEMETRY_SCHEMA_VERSION,
        }

    def exportar_zip(self, caminho_destino: str) -> Tuple[bool, str]:
        try:
            status = self.obter_status_operacional()
            eventos_sanitizados = []
            for evento in self.ler_eventos():
                seguro = _sanitizar_evento_diagnostico(evento)
                if seguro is not None:
                    eventos_sanitizados.append(seguro)

            ultima_sync = status["ultima_sincronizacao"]
            status_sanitizado = {
                "pendentes_fila_offline": status["pendentes"],
                "falhas_fila_offline": status["falhas_fila"],
                "corrompidos_fila_offline": status["corrompidos_fila"],
                "ultima_sincronizacao": {
                    "timestamp": _timestamp_diagnostico(ultima_sync.get("timestamp")),
                    "outcome": ultima_sync.get("outcome")
                    if isinstance(ultima_sync.get("outcome"), str)
                    and ultima_sync.get("outcome") in _RESULTADOS_DIAGNOSTICO else None,
                } if ultima_sync else None,
                "taxa_eventos_ignorados_pct": status["taxa_eventos_ignorados_pct"],
                "falhas_sincronizacao_hoje": status["falhas_sincronizacao_hoje"],
                "latencia_ingestao_ms_media": status["latencia_ingestao_ms_media"],
                "volume_diario_partidas": status["volume_diario_partidas"],
                "parser_version": PARSER_VERSION,
                "schema_version": TELEMETRY_SCHEMA_VERSION,
            }
            with zipfile.ZipFile(caminho_destino, "w", zipfile.ZIP_DEFLATED) as zip_file:
                jsonl = "".join(json.dumps(evento, ensure_ascii=False) + "\n" for evento in eventos_sanitizados)
                zip_file.writestr("telemetry_events.jsonl", jsonl)
                zip_file.writestr("status_operacional.json", json.dumps(status_sanitizado, ensure_ascii=False, indent=2))
            return True, caminho_destino
        except Exception as exc:
            return False, str(exc)


class OfflineUploadQueue:
    """Fila resiliente em disco com envelope limpo, backoff exponencial e isolamento de falhas."""

    _CHAVES_CONTROLE_LEGADO = frozenset({"tentativas_offline", "ultima_tentativa", "ultimo_erro"})

    def __init__(self, pasta_fila: str, telemetry: TelemetryStore):
        self.pasta_fila = pasta_fila
        self.telemetry = telemetry
        self._lock = threading.Lock()

    def enfileirar(self, payload_limpo: dict, motivo_erro: str = "") -> Optional[str]:
        os.makedirs(self.pasta_fila, exist_ok=True)
        match_id = str(payload_limpo.get("match_id") or "sem_id")
        caminho = os.path.join(self.pasta_fila, f"{int(time.time())}_{match_id}.json")
        envelope = {
            "payload": dict(payload_limpo),
            "meta": {
                "attempts": 0,
                "created_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
                "last_attempt": None,
                "last_error": motivo_erro,
                "next_retry_at": time.time() + 15.0,
            },
        }
        try:
            _escrever_json_atomico(caminho, envelope)
            return caminho
        except OSError:
            return None

    @classmethod
    def _desempacotar(cls, bruto: dict) -> Tuple[dict, dict]:
        if isinstance(bruto.get("payload"), dict) and isinstance(bruto.get("meta"), dict):
            return dict(bruto["payload"]), dict(bruto["meta"])

        payload_limpo = {k: v for k, v in bruto.items() if k not in cls._CHAVES_CONTROLE_LEGADO}
        meta = {
            "attempts": _safe_int(bruto.get("tentativas_offline"), 0),
            "created_at": None,
            "last_attempt": bruto.get("ultima_tentativa"),
            "last_error": str(bruto.get("ultimo_erro") or ""),
            "next_retry_at": 0.0,
        }
        return payload_limpo, meta

    def processar(
        self,
        post_fn: Callable[[dict], Tuple[str, str]],
        max_tentativas: int = 5,
        on_synced: Optional[Callable[[str, str], None]] = None,
        ignorar_backoff: bool = False,
        max_itens: Optional[int] = None,
    ) -> Dict[str, int]:
        resultado = {"processados": 0, "enviados": 0, "falhas": 0}
        if not self._lock.acquire(blocking=False):
            return resultado

        try:
            try:
                arquivos = sorted(nome for nome in os.listdir(self.pasta_fila) if nome.lower().endswith(".json"))
            except OSError:
                return resultado

            agora = time.time()
            for nome in arquivos:
                if max_itens is not None and resultado["processados"] >= max_itens:
                    break

                caminho = os.path.join(self.pasta_fila, nome)
                try:
                    with open(caminho, "r", encoding="utf-8") as arquivo:
                        bruto = json.load(arquivo)
                    if not isinstance(bruto, dict):
                        raise json.JSONDecodeError("Objeto JSON inválido", "", 0)

                    payload, meta = self._desempacotar(bruto)
                    tentativas = _safe_int(meta.get("attempts"), 0)
                    proximo_retry = _safe_float(meta.get("next_retry_at"), 0.0)

                    if not ignorar_backoff and proximo_retry > agora:
                        continue

                    resultado["processados"] += 1
                    status_fila, mensagem = post_fn(payload)
                    tentativas += 1
                    meta["attempts"] = tentativas
                    meta["last_attempt"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
                    meta["last_error"] = mensagem

                    if status_fila in ("ok", "duplicado"):
                        try:
                            os.remove(caminho)
                        except OSError:
                            pass
                        resultado["enviados"] += 1
                        uid = str(payload.get("user_id") or "").strip()
                        mid = str(payload.get("match_id") or "").strip()
                        if uid and mid and callable(on_synced):
                            on_synced(uid, mid)
                        self.telemetry.registrar(
                            event_type="offline_queue",
                            outcome="ok" if status_fila == "ok" else "duplicado",
                            match_id=mid or None,
                            detail=f"Item da fila reenviado na tentativa {tentativas}.",
                        )
                    elif tentativas >= max(1, max_tentativas):
                        resultado["falhas"] += 1
                        try:
                            _escrever_json_atomico(f"{caminho}.failed", {"payload": payload, "meta": meta})
                            os.remove(caminho)
                        except OSError:
                            pass
                        self.telemetry.registrar(
                            event_type="offline_queue",
                            outcome="erro",
                            match_id=payload.get("match_id"),
                            detail=f"Limite de {tentativas} tentativas atingido: {mensagem}",
                        )
                    else:
                        resultado["falhas"] += 1
                        atraso = min(600.0, 15.0 * (2 ** max(0, tentativas - 1)))
                        meta["next_retry_at"] = time.time() + atraso
                        _escrever_json_atomico(caminho, {"payload": payload, "meta": meta})
                        self.telemetry.registrar(
                            event_type="offline_queue",
                            outcome="erro",
                            match_id=payload.get("match_id"),
                            detail=mensagem,
                        )
                except json.JSONDecodeError:
                    resultado["falhas"] += 1
                    try:
                        os.replace(caminho, f"{caminho}.corrupted")
                    except OSError:
                        pass
                    self.telemetry.registrar(
                        event_type="offline_queue",
                        outcome="erro",
                        detail="Arquivo JSON da fila inválido (movido para .corrupted).",
                    )
                except OSError as exc:
                    resultado["falhas"] += 1
                    self.telemetry.registrar(event_type="offline_queue", outcome="erro", detail=str(exc))

            return resultado
        finally:
            self._lock.release()


@dataclass
class _CachePerfilResumo:
    chave: str
    expira_em: float
    dados: dict


# ----------------------------------------------------------------------
# Cliente Principal Supabase & Telemetria do Agente
# ----------------------------------------------------------------------


class SupabaseAgentClient:
    def __init__(self):
        self._state_lock = threading.RLock()
        self._refresh_lock = threading.Lock()
        self._http = self._criar_sessao_http()
        self._telemetry = TelemetryStore(PASTA_DADOS, PASTA_FILA_OFFLINE)
        self._offline_queue = OfflineUploadQueue(PASTA_FILA_OFFLINE, self._telemetry)
        self._perfil_cache: Optional[_CachePerfilResumo] = None
        self._synced_ids_cache: Optional[Dict[str, List[str]]] = None
        self.session_data: Optional[dict] = self._carregar_sessao_local()

    @staticmethod
    def _criar_sessao_http() -> requests.Session:
        sess = requests.Session()
        adapter = HTTPAdapter(pool_connections=4, pool_maxsize=8, max_retries=0)
        sess.mount("https://", adapter)
        sess.mount("http://", adapter)
        return sess

    def close(self) -> None:
        try:
            self._http.close()
        except Exception:
            pass

    def obter_sessao(self) -> Optional[dict]:
        with self._state_lock:
            return dict(self.session_data) if self.session_data else None

    def definir_personagem_ativo(self, nome_personagem: str) -> bool:
        with self._state_lock:
            if not self.session_data:
                return False
            sessao = dict(self.session_data)
            sessao["personagem_ativo_nome"] = str(nome_personagem or "").strip()
            self._salvar_sessao_local(sessao)
            return True

    def _invalidar_cache_perfil(self) -> None:
        with self._state_lock:
            self._perfil_cache = None

    def _headers_base(
        self,
        access_token: Optional[str] = None,
        prefer: str = "resolution=ignore-duplicates,return=minimal",
    ) -> Dict[str, str]:
        with self._state_lock:
            token = access_token or (self.session_data or {}).get("access_token") or SUPABASE_ANON_KEY
        headers = {
            "apikey": SUPABASE_ANON_KEY,
            "Authorization": f"Bearer {token}",
            "Content-Type": "application/json",
        }
        if prefer:
            headers["Prefer"] = prefer
        return headers

    def _carregar_sessao_local(self) -> Optional[dict]:
        if not os.path.exists(ARQUIVO_SESSAO):
            return None
        try:
            with open(ARQUIVO_SESSAO, "r", encoding="utf-8") as arquivo:
                dados = json.load(arquivo)
            if isinstance(dados, dict) and (dados.get("refresh_token") or dados.get("user_id") or dados.get("id")):
                return dados
        except Exception:
            pass
        return None

    def _salvar_sessao_local(self, dados: dict) -> None:
        with self._state_lock:
            self.session_data = dados
            _escrever_json_atomico(ARQUIVO_SESSAO, dados, indent=2)

    def sair(self) -> None:
        with self._state_lock:
            self.session_data = None
            self._perfil_cache = None
            if os.path.exists(ARQUIVO_SESSAO):
                try:
                    os.remove(ARQUIVO_SESSAO)
                except OSError:
                    pass

    @staticmethod
    def _eh_conflito_duplicidade(resp: requests.Response) -> bool:
        texto = resp.text.lower()
        return resp.status_code == 409 or "23505" in texto or "duplicate key" in texto or "unique constraint" in texto

    @staticmethod
    def _eh_token_expirado(resp: requests.Response) -> bool:
        if resp.status_code == 401:
            return True
        texto = resp.text.lower()
        return "jwt expired" in texto or "invalid jwt" in texto

    def _extrair_mensagem_erro(self, resp: requests.Response) -> str:
        data = _json_seguro(resp)
        if data:
            msg = data.get("message") or data.get("error_description") or data.get("msg") or data.get("hint")
            if msg:
                hint = f" ({data.get('hint')})" if data.get("hint") and data.get("hint") != msg else ""
                return f"{msg}{hint}"
        return resp.text[:200].strip() or f"Código HTTP {resp.status_code}"

    # ------------------------------------------------------------------
    # Validação de Nickname, Cadastro, Autenticação e Recuperação
    # ------------------------------------------------------------------

    def verificar_nickname_disponivel(self, nickname: str, exclude_user_id: str = "") -> Tuple[bool, str]:
        nick_limpo = str(nickname or "").strip()
        if len(nick_limpo) < MIN_NICKNAME_LEN:
            return False, f"O nickname da conta deve ter pelo menos {MIN_NICKNAME_LEN} caracteres."

        headers = self._headers_base(SUPABASE_ANON_KEY, prefer="")
        try:
            payload = {"p_nickname": nick_limpo, "p_exclude_user_id": exclude_user_id or None}
            resp = self._http.post(
                f"{SUPABASE_URL}/rest/v1/rpc/check_nickname_available",
                headers=headers,
                json=payload,
                timeout=8,
            )
            if resp.status_code == 200:
                disponivel = resp.json()
                if disponivel is False:
                    return False, f"O nickname '{nick_limpo}' já está em uso por outra conta."
                if disponivel is True:
                    return True, "Nickname disponível."
        except (requests.RequestException, ValueError):
            pass

        for tabela in ("public_profiles", "profiles"):
            try:
                resp = self._http.get(
                    f"{SUPABASE_URL}/rest/v1/{tabela}",
                    headers=headers,
                    params={"select": "id,nickname_wakfu", "nickname_wakfu": f"ilike.{nick_limpo}", "limit": 5},
                    timeout=8,
                )
                if resp.status_code == 200 and isinstance(resp.json(), list):
                    for row in resp.json():
                        if str(row.get("id") or "").strip() != exclude_user_id:
                            return False, f"O nickname '{nick_limpo}' já está em uso por outra conta."
            except (requests.RequestException, ValueError):
                continue

        return True, "Nickname disponível."

    def _sincronizar_personagens_db(
        self,
        user_id: str,
        access_token: str,
        personagens: List[dict],
        servidor: str,
    ) -> Tuple[bool, str]:
        personagens_db = []
        for personagem in personagens:
            nome = personagem["nome"].strip()
            if not nome:
                continue
            nivel_bruto = personagem.get("nivel")
            nivel = _safe_int(nivel_bruto, default=-1)
            if nivel_bruto not in (None, "") and nivel < 0:
                return False, f"Nível inválido para o personagem {nome}."
            personagens_db.append({
                "profile_id": user_id,
                "name": nome,
                "class_name": personagem["classe"].strip() or "Desconhecida",
                "server": str(personagem.get("servidor") or servidor),
                "level": max(0, nivel),
            })

        if not personagens_db:
            return True, ""

        resp = self._http.post(
            f"{SUPABASE_URL}/rest/v1/characters",
            params={"on_conflict": "profile_id,name,server"},
            headers=self._headers_base(access_token, prefer="resolution=merge-duplicates,return=minimal"),
            json=personagens_db,
            timeout=12,
        )
        if self._eh_token_expirado(resp) and self.renovar_token(token_expirado=access_token):
            resp = self._http.post(
                f"{SUPABASE_URL}/rest/v1/characters",
                params={"on_conflict": "profile_id,name,server"},
                headers=self._headers_base(prefer="resolution=merge-duplicates,return=minimal"),
                json=personagens_db,
                timeout=12,
            )
        if resp.status_code not in (200, 201, 204):
            return False, f"Falha ao salvar personagens: {self._extrair_mensagem_erro(resp)}"
        return True, ""

    def _upsert_perfil_rpc(
        self,
        user_id: str,
        access_token: str,
        nickname: str,
        ankama_tag: str,
        personagens: List[dict],
        servidor: str,
        ankama_tag_publica: bool = True,
    ) -> Tuple[bool, str]:
        payload = {
            "p_expected_user_id": user_id,
            "p_nickname": nickname,
            "p_ankama_tag": ankama_tag,
            "p_personagens": personagens,
            "p_servidor": servidor,
            "p_is_publico": True,
            "p_ankama_tag_publica": bool(ankama_tag_publica),
            "p_consentimento": True,
        }
        resp = self._http.post(
            f"{SUPABASE_URL}/rest/v1/rpc/upsert_own_profile",
            headers=self._headers_base(access_token, prefer="return=minimal"),
            json=payload,
            timeout=12,
        )
        if self._eh_token_expirado(resp) and self.renovar_token(token_expirado=access_token):
            resp = self._http.post(
                f"{SUPABASE_URL}/rest/v1/rpc/upsert_own_profile",
                headers=self._headers_base(prefer="return=minimal"),
                json=payload,
                timeout=12,
            )
        if resp.status_code in (200, 204):
            return True, ""
        if self._eh_conflito_duplicidade(resp) and "nickname" in resp.text.lower():
            return False, f"O nickname '{nickname}' já está em uso por outra conta."
        return False, self._extrair_mensagem_erro(resp)

    def login(self, email: str, password: str) -> Tuple[bool, str]:
        try:
            resp = self._http.post(
                f"{SUPABASE_URL}/auth/v1/token?grant_type=password",
                headers={"apikey": SUPABASE_ANON_KEY, "Content-Type": "application/json"},
                json={"email": email.strip(), "password": password},
                timeout=12,
            )
            data = _json_seguro(resp)
            if resp.status_code == 200 and data.get("access_token"):
                user = data.get("user") or {}
                meta = user.get("user_metadata") or {}
                personagens = _filtrar_personagens(meta.get("personagens"))
                if not personagens:
                    personagens = self._carregar_personagens_perfil(user.get("id"), data["access_token"])

                sessao_anterior = self.obter_sessao() or {}
                char_anterior = str(sessao_anterior.get("personagem_ativo_nome") or "").strip()
                nomes_validos = {p["nome"].strip().casefold() for p in personagens}

                sessao = {
                    "user_id": user.get("id"),
                    "id": user.get("id"),
                    "email": user.get("email"),
                    "nickname_wakfu": meta.get("nickname_wakfu") or email.split("@")[0],
                    "ankama_tag": meta.get("ankama_tag", ""),
                    "servidor": meta.get("servidor") or _servidor_padrao(),
                    "personagens": personagens,
                    "access_token": data["access_token"],
                    "refresh_token": data["refresh_token"],
                }
                if char_anterior and char_anterior.casefold() in nomes_validos:
                    sessao["personagem_ativo_nome"] = char_anterior

                self._salvar_sessao_local(sessao)
                self._invalidar_cache_perfil()
                return True, f"Conectado como {sessao['nickname_wakfu']}!"
            bruto = data.get("error_description") or data.get("msg") or self._extrair_mensagem_erro(resp)
            return False, _traduzir_mensagem_auth(bruto, resp.status_code)
        except Exception as exc:
            return False, _traduzir_erro_rede(exc)

    def resetar_senha(self, email: str) -> Tuple[bool, str]:
        """Solicita envio de link de redefinição de senha via Supabase Auth."""
        email_limpo = str(email or "").strip()
        if not email_limpo or "@" not in email_limpo or "." not in email_limpo.split("@")[-1]:
            return False, "Informe um e-mail válido para recuperar a senha."
        try:
            resp = self._http.post(
                f"{SUPABASE_URL}/auth/v1/recover",
                headers={"apikey": SUPABASE_ANON_KEY, "Content-Type": "application/json"},
                json={"email": email_limpo},
                timeout=12,
            )
            if resp.status_code in (200, 204):
                return (
                    True,
                    "Se houver uma conta com esse e-mail, enviamos um link de redefinição. "
                    "Confira sua caixa de entrada e spam.",
                )
            return False, _traduzir_mensagem_auth(self._extrair_mensagem_erro(resp), resp.status_code)
        except Exception as exc:
            return False, _traduzir_erro_rede(exc)

    def registrar_conta(
        self,
        email: str,
        password: str,
        nickname_wakfu: str,
        servidor: str,
        ankama_tag: str = "",
        personagens: Optional[List[dict]] = None,
    ) -> Tuple[bool, str]:
        nick_limpo = str(nickname_wakfu or "").strip()
        tag_limpa = str(ankama_tag or "").strip()
        personagens = _filtrar_personagens(personagens or [])

        if not _validar_ankama_tag(tag_limpa):
            return False, "Informe uma Conta Ankama válida no formato Conta#1234."
        if servidor not in SERVIDORES_DISPONIVEIS:
            return False, f"Servidor indisponível. Atualmente, somente {_servidor_padrao()} está liberado."

        disponivel, msg_nick = self.verificar_nickname_disponivel(nick_limpo)
        if not disponivel:
            return False, msg_nick

        try:
            response = self._http.post(
                f"{SUPABASE_URL}/auth/v1/signup",
                headers={"apikey": SUPABASE_ANON_KEY, "Content-Type": "application/json"},
                json={
                    "email": email.strip(),
                    "password": password,
                    "data": {
                        "nickname_wakfu": nick_limpo,
                        "ankama_tag": tag_limpa,
                        "personagens": personagens,
                        "servidor": servidor,
                        "is_publico": True,
                        "ankama_tag_publica": True,
                        "consentimento_compartilhamento": True,
                    },
                },
                timeout=12,
            )
            data = _json_seguro(response)
            if response.status_code not in (200, 201):
                bruto = (
                    data.get("msg")
                    or data.get("message")
                    or data.get("error_description")
                    or self._extrair_mensagem_erro(response)
                )
                return False, _traduzir_mensagem_auth(bruto, response.status_code)

            user = data.get("user") or data
            user_id = user.get("id")
            if not user_id:
                return False, "O serviço de cadastro não retornou um identificador de conta."

            access_token = data.get("access_token")
            if not access_token:
                self.sair()
                return True, "Conta criada. Confira seu e-mail para confirmar o cadastro e depois entre no agente."

            ok_perfil, erro_perfil = self._upsert_perfil_rpc(
                user_id=user_id,
                access_token=access_token,
                nickname=nick_limpo,
                ankama_tag=tag_limpa,
                personagens=personagens,
                servidor=servidor,
                ankama_tag_publica=True,
            )
            if not ok_perfil:
                return False, f"Não foi possível finalizar o perfil da conta: {erro_perfil}"

            if personagens:
                ok_chars, erro_chars = self._sincronizar_personagens_db(user_id, access_token, personagens, servidor)
                if not ok_chars:
                    self.registrar_evento_local(
                        event_type="sync_match",
                        outcome="erro",
                        detail=f"Aviso ao salvar personagens no cadastro: {erro_chars}",
                    )

            sessao = {
                "id": user_id,
                "user_id": user_id,
                "email": user.get("email") or email.strip(),
                "nickname_wakfu": nick_limpo,
                "ankama_tag": tag_limpa,
                "personagens": personagens,
                "servidor": servidor,
                "ankama_tag_publica": True,
                "access_token": access_token,
                "refresh_token": data.get("refresh_token", ""),
            }
            self._salvar_sessao_local(sessao)
            self._invalidar_cache_perfil()
            return True, f"Conta '{nick_limpo}' criada e conectada com sucesso!"
        except (requests.RequestException, ValueError, TypeError) as exc:
            return False, f"Falha ao criar conta: {_traduzir_erro_rede(exc)}"

    # ------------------------------------------------------------------
    # Personagens Ankama, Perfil Competitivo (Elos, Badges & Métricas)
    # ------------------------------------------------------------------

    def buscar_personagens_ankama(self, ankama_tag: str, servidor: Optional[str] = None):
        return buscar_personagens_ankama(ankama_tag, servidor or _servidor_padrao())

    def precisa_sincronizar_personagens_hoje(self) -> bool:
        sessao = self.obter_sessao()
        if not sessao:
            return False
        return sessao.get("ankama_last_sync_date") != time.strftime("%Y-%m-%d")

    def sincronizar_personagens_ankama(self, forcar: bool = False) -> Tuple[bool, str, int]:
        sessao = self.obter_sessao()
        if not sessao:
            return False, "Entre na sua conta antes de sincronizar personagens.", 0
        if not forcar and not self.precisa_sincronizar_personagens_hoje():
            return True, "Os personagens já foram sincronizados hoje.", len(sessao.get("personagens") or [])

        ankama_tag = str(sessao.get("ankama_tag") or "").strip()
        user_id = sessao.get("user_id") or sessao.get("id")
        access_token = sessao.get("access_token")
        if not ankama_tag or not user_id or not access_token:
            return False, "A sessão não possui Conta Ankama ou credenciais válidas.", 0

        servidor = str(sessao.get("servidor") or _servidor_padrao())
        ok, mensagem, personagens = self.buscar_personagens_ankama(ankama_tag, servidor)
        if not ok:
            return False, mensagem, 0

        personagens = _filtrar_personagens(personagens)
        if not personagens:
            return False, "A consulta não retornou personagens válidos.", 0

        try:
            ok_chars, erro_chars = self._sincronizar_personagens_db(user_id, access_token, personagens, servidor)
            if not ok_chars:
                return False, erro_chars, 0

            token_atualizado = (self.obter_sessao() or {}).get("access_token") or access_token
            ok_perfil, erro_perfil = self._upsert_perfil_rpc(
                user_id=user_id,
                access_token=token_atualizado,
                nickname=str(sessao.get("nickname_wakfu") or "Jogador"),
                ankama_tag=ankama_tag,
                personagens=personagens,
                servidor=servidor,
                ankama_tag_publica=bool(sessao.get("ankama_tag_publica", True)),
            )
            if not ok_perfil:
                return False, f"Personagens atualizados, mas falhou a atualização do perfil: {erro_perfil}", 0
        except requests.RequestException as exc:
            return False, _traduzir_erro_rede(exc), 0

        with self._state_lock:
            if not self.session_data:
                return False, "Sessão encerrada durante a sincronização.", 0
            atual = dict(self.session_data)
            atual["personagens"] = personagens
            atual["ankama_last_sync_date"] = time.strftime("%Y-%m-%d")
            self._salvar_sessao_local(atual)
        self._invalidar_cache_perfil()
        return True, mensagem, len(personagens)

    def _carregar_personagens_perfil(self, user_id: Optional[str], access_token: str) -> List[dict]:
        if not user_id or not access_token:
            return []
        try:
            response = self._http.get(
                f"{SUPABASE_URL}/rest/v1/profiles",
                headers=self._headers_base(access_token, prefer=""),
                params={"select": "personagens", "id": f"eq.{user_id}"},
                timeout=8,
            )
            if response.status_code != 200:
                return []
            perfis = response.json()
            if not isinstance(perfis, list) or not perfis:
                return []
            return _filtrar_personagens(perfis[0].get("personagens"))
        except (requests.RequestException, ValueError, TypeError, AttributeError):
            return []

    def _get_json_autenticado(self, endpoint: str, params: dict, timeout: float = 8.0) -> Optional[list]:
        with self._state_lock:
            if not self.session_data:
                return None
            token_usado = self.session_data.get("access_token")

        url = f"{SUPABASE_URL}/rest/v1/{endpoint}"
        try:
            resp = self._http.get(url, headers=self._headers_base(token_usado, prefer=""), params=params, timeout=timeout)
            if self._eh_token_expirado(resp) and self.renovar_token(token_expirado=token_usado):
                resp = self._http.get(url, headers=self._headers_base(prefer=""), params=params, timeout=timeout)
            if resp.status_code == 200 and isinstance(resp.json(), list):
                return resp.json()
        except Exception:
            pass
        return None

    def _buscar_linhas_historico_conta(self, uid: str, nomes_personagens: List[str]) -> List[dict]:
        """Busca o histórico mais recente da conta compatível com schemas PT e EN."""
        consultas = [
            ("participantes", {"select": "*,combates(*)", "user_id": f"eq.{uid}", "order": "id.desc", "limit": 300}),
            ("participantes", {"select": "*,combates(*)", "user_id": f"eq.{uid}", "limit": 300}),
            ("participantes", {"select": "*,combates(*)", "profile_id": f"eq.{uid}", "limit": 300}),
            ("match_participants", {"select": "*,matches(*)", "profile_id": f"eq.{uid}", "limit": 300}),
            ("match_participants", {"select": "*,matches(*)", "user_id": f"eq.{uid}", "limit": 300}),
        ]
        for tabela, params in consultas:
            rows = self._get_json_autenticado(tabela, params, timeout=7.0)
            if rows:
                return rows

        nomes_limpos = [n.strip() for n in nomes_personagens if str(n).strip()]
        if nomes_limpos:
            filtro_in = _quote_postgrest_in(nomes_limpos)
            for tabela, col_nome, rel in (
                ("participantes", "personagem", "combates(*)"),
                ("match_participants", "character_name", "matches(*)"),
            ):
                rows = self._get_json_autenticado(
                    tabela,
                    {"select": f"*,{rel}", col_nome: f"in.{filtro_in}", "limit": 300},
                    timeout=7.0,
                )
                if rows:
                    return rows
        return []

    def obter_resumo_perfil_agente(
        self,
        personagem_nome: Optional[str] = None,
        forcar_refresh: bool = False,
        limite_partidas: Optional[int] = 20,
        apenas_rankeadas: bool = True,
    ) -> dict:
        """Carrega badges, Elo PvM da temporada, métricas e `ultimas_partidas` (zero requests extras)."""
        temp = obter_temporada(DEFAULT_SEASON_ID)
        season_short = temp.short_code or temp.id
        season_ids_validos = set(ids_temporada(temp.id))
        char_alvo = str(personagem_nome or "").strip()

        base = _avaliar_tier_e_requisitos(
            pontos=0, vitorias_dg=0, vitorias_ub=0, vitorias_ub_141=0, e3=0, e4=0, e5=0
        )
        base.update({
            "season_id": temp.id,
            "season_short_id": season_short,
            "season_nome": temp.name,
            "badges": [],
            "conta_vinculada": False,
            "char_nome": char_alvo,
            "escopo_metricas": char_alvo or "Conta",
            "total_lutas": 0,
            "vitorias": 0,
            "derrotas": 0,
            "winrate_pct": 0.0,
            "mvps": 0,
            "svps": 0,
            "taxa_mvp_svp_pct": 0.0,
            "dano_medio": 0,
            "cura_media": 0,
            "score_tt_medio": 0.0,
            "ultimas_partidas": [],
        })

        sessao = self.obter_sessao()
        if not sessao:
            return base

        uid = str(sessao.get("user_id") or sessao.get("id") or "").strip()
        if not uid:
            return base

        chave_cache = f"{uid}:{temp.id}:{char_alvo.casefold()}:{limite_partidas}:{int(apenas_rankeadas)}"
        if not forcar_refresh:
            with self._state_lock:
                cache = self._perfil_cache
                if cache and cache.chave == chave_cache and cache.expira_em > time.monotonic():
                    copia = dict(cache.dados)
                    copia["ultimas_partidas"] = [dict(p) for p in cache.dados.get("ultimas_partidas", [])]
                    return copia

        ankama_tag = str(sessao.get("ankama_tag") or "").strip()
        personagens_sessao = _filtrar_personagens(sessao.get("personagens"))
        nomes_conta = [p["nome"] for p in personagens_sessao]
        conta_vinculada = bool(_validar_ankama_tag(ankama_tag) and personagens_sessao)

        filtro_season_in = _quote_postgrest_in(list(season_ids_validos))
        with ThreadPoolExecutor(max_workers=3) as executor:
            fut_badges = executor.submit(
                self._get_json_autenticado,
                "user_badges",
                {
                    "select": "badge_slug",
                    "user_id": f"eq.{uid}",
                    "destaque": "eq.true",
                    "order": "concedida_em.asc",
                },
                5.5,
            )
            fut_rank = executor.submit(
                self._get_json_autenticado,
                "season_ranks",
                {
                    "select": "season_id,elo_atual,elo_maximo,vitorias_calabouco,vitorias_supremo,pontos_temporada",
                    "user_id": f"eq.{uid}",
                    "season_id": f"in.{filtro_season_in}",
                    "limit": 1,
                },
                5.5,
            )
            fut_hist = executor.submit(self._buscar_linhas_historico_conta, uid, nomes_conta)

            badges_rows = fut_badges.result()
            rank_rows = fut_rank.result()
            historico_rows = fut_hist.result()

        badges_detalhadas = []
        for row in badges_rows or []:
            slug = str(row.get("badge_slug") or "").strip()
            meta = _BADGES_CATALOGO_AGENTE.get(slug)
            if meta:
                badges_detalhadas.append({"slug": slug, **meta})

        if not badges_detalhadas and temp.id == "season_0" and temp.is_active and conta_vinculada:
            badges_detalhadas.append({"slug": "fundador_era_zero", **_BADGES_CATALOGO_AGENTE["fundador_era_zero"]})

        rank_salvo = rank_rows[0] if rank_rows else {}
        char_alvo_low = char_alvo.casefold()
        metricas_char = []
        metricas_conta = []

        for idx, row in enumerate(historico_rows):
            if not isinstance(row, dict):
                continue
            comb = row.get("combates") or row.get("matches") or row.get("match") or {}
            if not isinstance(comb, dict) or not comb:
                continue

            modo = str(comb.get("modo") or comb.get("match_type") or "").strip().casefold()
            content_type = str(comb.get("content_type") or "").strip().casefold()
            if content_type == "ignored":
                continue

            if not partida_pertence_a_temporada(comb, season_id=temp.id, campo_timestamp="criado_em"):
                continue

            ts_utc = _parse_ts_utc(
                comb.get("criado_em") or comb.get("match_timestamp") or comb.get("created_at")
            )
            cat_comb = str(comb.get("combat_category") or "").strip().casefold()
            if cat_comb:
                eh_rankeada_pvm = cat_comb == CATEGORIA_PVM_RANKED
                categoria_norm = cat_comb
            else:
                eh_rankeada_pvm = modo == "pvm" and bool(comb.get("is_ranked_pvm", False))
                categoria_norm = (
                    CATEGORIA_PVM_RANKED
                    if eh_rankeada_pvm
                    else (CATEGORIA_PVP if modo == "pvp" else CATEGORIA_COMMON)
                )
            if apenas_rankeadas and not eh_rankeada_pvm:
                continue

            vencedor = str(comb.get("time_vencedor") or comb.get("winner_team") or "").strip()
            time_jog = str(row.get("time") or row.get("team") or "").strip()
            venceu = bool(vencedor and time_jog == vencedor)

            nome_row = str(row.get("personagem") or row.get("character_name") or "").strip()
            reg_m = {
                "ts": ts_utc or datetime.min.replace(tzinfo=timezone.utc),
                "timestamp": ts_utc.isoformat() if ts_utc else "",
                "idx": idx,
                "match_id": str(comb.get("match_id") or "").strip(),
                "categoria": categoria_norm,
                "estase": _safe_int(
                    comb.get("stasis_level") or comb.get("estase") or comb.get("nivel_estase"), 0
                ),
                "calabouco": str(
                    comb.get("dungeon_name") or comb.get("calabouco") or comb.get("nome_calabouco") or ""
                ).strip(),
                "venceu": venceu,
                "dano": _primeiro_numero_valido(row, _CHAVES_DANO, 0.0),
                "cura": _primeiro_numero_valido(row, _CHAVES_CURA, 0.0),
                "score_tt": _primeiro_numero_valido(row, _CHAVES_SCORE_TT, 0.0),
                "mvp": bool(row.get("is_mvp") or row.get("mvp")),
                "svp": bool(row.get("is_svp") or row.get("svp")),
            }
            metricas_conta.append(reg_m)
            if char_alvo_low and nome_row.casefold() == char_alvo_low:
                metricas_char.append(reg_m)

        avaliacao = acumular_vitorias_pvm_temporada(historico_rows, season_id=temp.id)
        pts_salvos = _safe_int(rank_salvo.get("pontos_temporada"), 0)
        dg_salvos = _safe_int(rank_salvo.get("vitorias_calabouco"), 0)
        ub_salvos = _safe_int(rank_salvo.get("vitorias_supremo"), 0)

        if pts_salvos > avaliacao["pontos"]:
            if avaliacao.get("vitorias_validas_total", 0) == 0:
                avaliacao = _avaliar_tier_e_requisitos(
                    pontos=pts_salvos,
                    vitorias_dg=dg_salvos,
                    vitorias_ub=ub_salvos,
                    vitorias_ub_141=0,
                    e3=0,
                    e4=0,
                    e5=0,
                    elo_salvo_nome=str(rank_salvo.get("elo_atual") or ""),
                )
            else:
                avaliacao = _avaliar_tier_e_requisitos(
                    pontos=pts_salvos,
                    vitorias_dg=max(avaliacao["vitorias_calabouco"], dg_salvos),
                    vitorias_ub=max(avaliacao["vitorias_supremo"], ub_salvos),
                    vitorias_ub_141=avaliacao.get("vitorias_supremo_141", 0),
                    e3=avaliacao.get("vitorias_estase_3", 0),
                    e4=avaliacao.get("vitorias_estase_4", 0),
                    e5=avaliacao.get("vitorias_estase_5", 0),
                    elo_salvo_nome=str(rank_salvo.get("elo_atual") or ""),
                )

        alvo_metricas = list(metricas_char if metricas_char else metricas_conta)
        alvo_metricas.sort(key=lambda m: (m["ts"], -m["idx"]), reverse=True)
        if limite_partidas is not None and limite_partidas > 0:
            alvo_metricas = alvo_metricas[:limite_partidas]

        escopo_label = char_alvo if metricas_char else "Conta"
        total_lutas = len(alvo_metricas)
        vitorias = sum(1 for m in alvo_metricas if m["venceu"])
        derrotas = max(0, total_lutas - vitorias)
        winrate_pct = round((vitorias / total_lutas) * 100.0, 1) if total_lutas > 0 else 0.0
        mvps = sum(1 for m in alvo_metricas if m["mvp"])
        svps = sum(1 for m in alvo_metricas if m["svp"])
        taxa_mvp_svp = round(((mvps + svps) / total_lutas) * 100.0, 1) if total_lutas > 0 else 0.0
        dano_medio = round(sum(m["dano"] for m in alvo_metricas) / total_lutas) if total_lutas > 0 else 0
        cura_media = round(sum(m["cura"] for m in alvo_metricas) / total_lutas) if total_lutas > 0 else 0
        score_tt_medio = round(sum(m["score_tt"] for m in alvo_metricas) / total_lutas, 1) if total_lutas > 0 else 0.0

        ultimas_partidas = [
            {
                "match_id": m["match_id"],
                "timestamp": m["timestamp"],
                "categoria": m["categoria"],
                "estase": m["estase"],
                "calabouco": m["calabouco"],
                "venceu": m["venceu"],
                "dano": round(m["dano"]),
                "cura": round(m["cura"]),
                "score_tt": round(m["score_tt"], 1),
                "mvp": m["mvp"],
                "svp": m["svp"],
            }
            for m in alvo_metricas[:_LIMITE_ULTIMAS_PARTIDAS]
        ]

        avaliacao.update({
            "season_id": temp.id,
            "season_short_id": season_short,
            "season_nome": temp.name,
            "badges": badges_detalhadas,
            "conta_vinculada": conta_vinculada,
            "char_nome": char_alvo,
            "escopo_metricas": escopo_label,
            "total_lutas": total_lutas,
            "vitorias": vitorias,
            "derrotas": derrotas,
            "winrate_pct": winrate_pct,
            "mvps": mvps,
            "svps": svps,
            "taxa_mvp_svp_pct": taxa_mvp_svp,
            "dano_medio": dano_medio,
            "cura_media": cura_media,
            "score_tt_medio": score_tt_medio,
            "ultimas_partidas": ultimas_partidas,
        })

        with self._state_lock:
            self._perfil_cache = _CachePerfilResumo(
                chave=chave_cache,
                expira_em=time.monotonic() + _PERFIL_CACHE_TTL_SEC,
                dados=dict(avaliacao),
            )
        copia = dict(avaliacao)
        copia["ultimas_partidas"] = [dict(p) for p in ultimas_partidas]
        return copia

    def obter_elo_personagem_ativo(self, personagem_nome: Optional[str] = None) -> dict:
        return self.obter_resumo_perfil_agente(personagem_nome)

    def renovar_token(self, token_expirado: Optional[str] = None) -> bool:
        with self._refresh_lock:
            with self._state_lock:
                if not self.session_data or not self.session_data.get("refresh_token"):
                    return False
                token_atual = self.session_data.get("access_token")
                if token_expirado and token_atual and token_atual != token_expirado:
                    return True
                refresh_token = self.session_data["refresh_token"]

            try:
                resp = self._http.post(
                    f"{SUPABASE_URL}/auth/v1/token?grant_type=refresh_token",
                    headers={"apikey": SUPABASE_ANON_KEY, "Content-Type": "application/json"},
                    json={"refresh_token": refresh_token},
                    timeout=12,
                )
                data = _json_seguro(resp)
                if resp.status_code == 200 and data.get("access_token"):
                    with self._state_lock:
                        if not self.session_data:
                            return False
                        sessao = dict(self.session_data)

                    sessao["access_token"] = data["access_token"]
                    sessao["refresh_token"] = data.get("refresh_token", refresh_token)
                    user = data.get("user") or {}
                    meta = user.get("user_metadata") or {}
                    if not sessao.get("ankama_tag"):
                        sessao["ankama_tag"] = meta.get("ankama_tag", "")
                    if not sessao.get("servidor"):
                        sessao["servidor"] = meta.get("servidor") or _servidor_padrao()
                    if not _filtrar_personagens(sessao.get("personagens")):
                        personagens = _filtrar_personagens(meta.get("personagens")) or self._carregar_personagens_perfil(
                            sessao.get("user_id") or sessao.get("id"),
                            data["access_token"],
                        )
                        sessao["personagens"] = personagens
                    self._salvar_sessao_local(sessao)
                    return True
            except Exception:
                pass
            return False

    # ------------------------------------------------------------------
    # Cache Local de Hashes (synced_match_ids.json)
    # ------------------------------------------------------------------

    def _arquivo_marcas_sincronizadas(self) -> str:
        return os.path.join(PASTA_DADOS, "synced_match_ids.json")

    def _marcas_sincronizadas(self) -> Dict[str, List[str]]:
        if self._synced_ids_cache is not None:
            return self._synced_ids_cache
        try:
            with open(self._arquivo_marcas_sincronizadas(), "r", encoding="utf-8") as arquivo:
                dados = json.load(arquivo)
            self._synced_ids_cache = dados if isinstance(dados, dict) else {}
        except (OSError, ValueError, AttributeError):
            self._synced_ids_cache = {}
        return self._synced_ids_cache

    def _marcar_match_sincronizado(self, user_id: str, match_id: str) -> None:
        with self._state_lock:
            marcas = dict(self._marcas_sincronizadas())
            ids = marcas.get(str(user_id), [])
            if match_id not in ids:
                ids = [*ids, match_id]
            marcas[str(user_id)] = ids[-5000:]
            self._synced_ids_cache = marcas
            try:
                _escrever_json_atomico(self._arquivo_marcas_sincronizadas(), marcas)
            except OSError:
                pass

    def contar_hashes_sincronizados(self, apenas_conta_ativa: bool = True) -> int:
        """Retorna a quantidade de match_ids cacheados localmente."""
        with self._state_lock:
            marcas = self._marcas_sincronizadas()
            if apenas_conta_ativa:
                uid = str((self.session_data or {}).get("user_id") or (self.session_data or {}).get("id") or "").strip()
                ids = marcas.get(uid, []) if uid else []
                return len(ids) if isinstance(ids, list) else 0
            return sum(len(ids) for ids in marcas.values() if isinstance(ids, list))

    def limpar_cache_hashes(self, apenas_conta_ativa: bool = True) -> int:
        """Limpa hashes locais de deduplicação (o servidor continua validando duplicidade)."""
        with self._state_lock:
            marcas = dict(self._marcas_sincronizadas())
            if apenas_conta_ativa:
                uid = str((self.session_data or {}).get("user_id") or (self.session_data or {}).get("id") or "").strip()
                if not uid:
                    return 0
                antigos = marcas.pop(uid, [])
                removidos = len(antigos) if isinstance(antigos, list) else 0
            else:
                removidos = sum(len(ids) for ids in marcas.values() if isinstance(ids, list))
                marcas = {}
            self._synced_ids_cache = marcas
            try:
                _escrever_json_atomico(self._arquivo_marcas_sincronizadas(), marcas)
            except OSError:
                pass
            return removidos

    # ------------------------------------------------------------------
    # Envio de Combates, Metadados para Toast, Fila Offline e Telemetria
    # ------------------------------------------------------------------

    def _match_ja_existe_no_servidor(self, match_id: str) -> bool:
        """Verifica se o match_id já foi registrado em combates/matches ou na fila logs_pendentes."""
        if not match_id:
            return False
        for tabela in ("combates", "matches", "logs_pendentes"):
            rows = self._get_json_autenticado(
                tabela,
                {"select": "match_id", "match_id": f"eq.{match_id}", "limit": 1},
                timeout=4.5,
            )
            if rows:
                return True
        return False

    @staticmethod
    def _avaliar_elegibilidade_envio(combate) -> Optional[str]:
        """Valida apenas integridade estrutural mínima; todos os modos (PvP, PvM e mundo) são enviados."""
        participantes = getattr(combate, "participantes", None) or []
        df_eventos = getattr(combate, "df", None)
        if len(participantes) < 2 or df_eventos is None or getattr(df_eventos, "empty", True):
            return "Combate sem participantes ou eventos validos (ignorado localmente)."
        return None

    @staticmethod
    def _classificar_categoria_combate(combate) -> Tuple[str, str]:
        cat_explicita = str(getattr(combate, "combat_category", "") or "").strip().casefold()
        is_ranked_flag = True if (getattr(combate, "is_ranked_pvm", False) or cat_explicita == CATEGORIA_PVM_RANKED) else None
        categoria = classificar_categoria_combate(
            getattr(combate, "classes", {}) or {},
            getattr(combate, "mode", None),
            is_ranked_pvm=is_ranked_flag,
            stasis_level=getattr(combate, "stasis_level", None),
            content_type=getattr(combate, "content_type", None),
            df_eventos=getattr(combate, "df", None),
            nocautes_json=getattr(combate, "nocautes_turnos", None),
            dungeon_name=getattr(combate, "dungeon_name", None),
            chest_count=int(getattr(combate, "chest_count", 0) or 0),
            dungeon_token_count=int(getattr(combate, "dungeon_token_count", 0) or 0),
        )
        if categoria == CATEGORIA_PVP:
            return CATEGORIA_PVP, "Partida PvP enviada com sucesso para a nuvem!"
        if categoria == CATEGORIA_PVM_RANKED:
            return CATEGORIA_PVM_RANKED, "Partida PvM Rankeada enviada com sucesso para a nuvem!"
        return CATEGORIA_COMMON, "Luta Comum enviada com sucesso para a nuvem!"

    def _inferir_venceu_combate(self, combate) -> Optional[bool]:
        vencedor = str(
            getattr(combate, "winner_team", None) or getattr(combate, "time_vencedor", None) or ""
        ).strip()
        if not vencedor:
            return None

        sessao = self.obter_sessao() or {}
        candidatos = []
        ativo = str(sessao.get("personagem_ativo_nome") or "").strip().casefold()
        if ativo:
            candidatos.append(ativo)
        for p in _filtrar_personagens(sessao.get("personagens")):
            nome_cf = p["nome"].strip().casefold()
            if nome_cf and nome_cf not in candidatos:
                candidatos.append(nome_cf)
        if not candidatos:
            return None

        participantes = getattr(combate, "participantes", None) or []
        for item in participantes:
            if isinstance(item, dict):
                nome_item = str(item.get("personagem") or item.get("nome") or item.get("character_name") or "").strip().casefold()
                time_item = str(item.get("time") or item.get("team") or "").strip()
                if nome_item in candidatos and time_item:
                    return time_item == vencedor

        times = getattr(combate, "teams", None) or getattr(combate, "times", None)
        if isinstance(times, dict):
            for chave_time, membros in times.items():
                if not isinstance(membros, (list, tuple, set)):
                    continue
                membros_cf = {str(m).strip().casefold() for m in membros}
                if any(c in membros_cf for c in candidatos):
                    return str(chave_time).strip() == vencedor
        return None

    def _extrair_metadados_combate(self, combate, categoria: str, match_id: str = "") -> dict:
        stasis_raw = getattr(combate, "stasis_level", None)
        stasis_level = _safe_int(stasis_raw, default=-1) if stasis_raw is not None else -1
        nivel_mod_raw = getattr(combate, "modulated_level", None)
        if nivel_mod_raw is None:
            nivel_mod_raw = getattr(combate, "nivel_modulado", None)
        nivel_modulado = _safe_int(nivel_mod_raw, default=-1) if nivel_mod_raw is not None else -1
        participantes = getattr(combate, "participantes", None) or []
        return {
            "match_id": match_id or str(getattr(combate, "match_id", "") or ""),
            "categoria": categoria,
            "stasis_level": stasis_level if stasis_level > 0 else None,
            "dungeon_name": str(getattr(combate, "dungeon_name", "") or "").strip(),
            "content_type": str(getattr(combate, "content_type", "") or "").strip(),
            "is_ranked_pvm": categoria == CATEGORIA_PVM_RANKED,
            "nivel_modulado": nivel_modulado if nivel_modulado > 0 else None,
            "venceu": self._inferir_venceu_combate(combate),
            "participantes_count": len(participantes),
            "total_lote": 1,
        }

    def _agendar_dreno_fila_offline(self, max_itens: int = 3) -> None:
        threading.Thread(
            target=self.processar_fila_offline,
            kwargs={"max_itens": max_itens},
            daemon=True,
        ).start()

    def _enviar_combate_unico_com_metadados(
        self,
        uid: str,
        combate,
        linhas_brutas: List[str],
    ) -> Tuple[str, str, str, dict]:
        categoria, rotulo_envio = self._classificar_categoria_combate(combate)
        motivo_descarte = self._avaliar_elegibilidade_envio(combate)
        if motivo_descarte:
            meta = self._extrair_metadados_combate(combate, categoria)
            self.registrar_evento_local(
                event_type="parse_ignored",
                outcome="ignorado",
                match_id=combate.match_id,
                detail=motivo_descarte,
            )
            return "ignorado", motivo_descarte, categoria, meta

        match_id = combate.match_id or gerar_match_id(combate.df, combate.participantes)
        meta = self._extrair_metadados_combate(combate, categoria, match_id=match_id)
        parser_version = combate.parser_version or PARSER_VERSION

        with self._state_lock:
            ja_sincronizado = match_id in self._marcas_sincronizadas().get(uid, [])
        if ja_sincronizado:
            self.registrar_evento_local(
                event_type="sync_match",
                outcome="duplicado",
                match_id=match_id,
                detail="Marcador local silencioso: partida já sincronizada por esta conta.",
            )
            return "duplicado", "Esta partida já foi sincronizada anteriormente nesta conta.", categoria, meta

        if self._match_ja_existe_no_servidor(match_id):
            self._marcar_match_sincronizado(uid, match_id)
            self.registrar_evento_local(
                event_type="sync_match",
                outcome="duplicado",
                match_id=match_id,
                detail="Deduplicação remota: partida já registrada no servidor.",
            )
            return "duplicado", "Esta partida já foi sincronizada anteriormente nesta conta.", categoria, meta

        payload = {
            "user_id": uid,
            "match_id": match_id,
            "hash_bruto": match_id,
            "parser_version": parser_version,
            "schema_version": TELEMETRY_SCHEMA_VERSION,
            "combat_category": categoria,
            "linhas_combate": linhas_brutas,
            "processado": False,
        }

        inicio = time.perf_counter()
        status, msg = self._post_payload(payload)
        duration_ms = int((time.perf_counter() - inicio) * 1000)
        self.registrar_evento_local(
            event_type="sync_match",
            outcome=status,
            match_id=match_id,
            detail=msg,
            duration_ms=duration_ms,
        )
        if status == "duplicado":
            self._marcar_match_sincronizado(uid, match_id)
            return "duplicado", "Esta partida já foi sincronizada anteriormente.", categoria, meta

        if status == "ok":
            self._marcar_match_sincronizado(uid, match_id)
            self._invalidar_cache_perfil()
            self._agendar_dreno_fila_offline(max_itens=3)
            return "ok", rotulo_envio, categoria, meta

        self._offline_queue.enfileirar(payload, motivo_erro=msg)
        return "erro", f"Falha ao enviar ({msg}) — salvo na fila offline.", categoria, meta

    def _enviar_combate_unico_detalhado(
        self,
        uid: str,
        combate,
        linhas_brutas: List[str],
    ) -> Tuple[str, str, str]:
        status, msg, categoria, _ = self._enviar_combate_unico_com_metadados(uid, combate, linhas_brutas)
        return status, msg, categoria

    def _enviar_combate_unico(self, uid: str, combate, linhas_brutas: List[str]) -> Tuple[str, str]:
        status, msg, _, _ = self._enviar_combate_unico_com_metadados(uid, combate, linhas_brutas)
        return status, msg

    def enviar_combate_bruto_com_metadados(
        self,
        linhas_combate: List[str],
    ) -> Tuple[str, str, str, dict]:
        """Envia combates extraídos e devolve metadados estruturados (ideal para toast pós-luta)."""
        meta_vazia = {
            "match_id": "",
            "categoria": CATEGORIA_COMMON,
            "stasis_level": None,
            "dungeon_name": "",
            "content_type": "",
            "is_ranked_pvm": False,
            "nivel_modulado": None,
            "venceu": None,
            "participantes_count": 0,
            "total_lote": 0,
        }
        sessao = self.obter_sessao()
        if not sessao:
            return "erro", "Usuário não autenticado.", CATEGORIA_COMMON, meta_vazia

        uid = str(sessao.get("user_id") or sessao.get("id") or "").strip()
        if not uid:
            return "erro", "Sessão inválida: user_id não encontrado.", CATEGORIA_COMMON, meta_vazia

        try:
            combates_extraidos = extrair_combates_do_log(linhas_combate, somente_ranked_pvm=False)
        except TypeError:
            combates_extraidos = extrair_combates_do_log(linhas_combate)

        if not combates_extraidos:
            self.registrar_evento_local(
                event_type="parse_ignored",
                outcome="ignorado",
                detail="Bloco de log sem combate valido (ignorado).",
            )
            return "ignorado", "Combate sem eventos validos (ignorado).", CATEGORIA_COMMON, meta_vazia

        if len(combates_extraidos) == 1:
            comb = combates_extraidos[0]
            linhas_item = getattr(comb, "linhas_brutas", None) or linhas_combate
            return self._enviar_combate_unico_com_metadados(uid, comb, linhas_item)

        resultados = [
            self._enviar_combate_unico_com_metadados(
                uid, comb, getattr(comb, "linhas_brutas", None) or linhas_combate
            )
            for comb in combates_extraidos
        ]
        enviados_ok = [item for item in resultados if item[0] == "ok"]
        if len(enviados_ok) > 1:
            ultimo_cat, ultima_meta = enviados_ok[-1][2], dict(enviados_ok[-1][3])
            ultima_meta["total_lote"] = len(enviados_ok)
            return (
                "ok",
                f"{len(enviados_ok)} partidas enviadas com sucesso para a nuvem!",
                ultimo_cat,
                ultima_meta,
            )

        for prioridade in ("ok", "erro", "duplicado", "ignorado"):
            for status, msg, cat, meta in resultados:
                if status == prioridade:
                    return status, msg, cat, meta
        return resultados[0]

    def enviar_combate_bruto_detalhado(self, linhas_combate: List[str]) -> Tuple[str, str, str]:
        status, msg, cat, _ = self.enviar_combate_bruto_com_metadados(linhas_combate)
        return status, msg, cat

    def enviar_combate_bruto(self, linhas_combate: List[str]) -> Tuple[str, str]:
        status, msg, _, _ = self.enviar_combate_bruto_com_metadados(linhas_combate)
        return status, msg

    def _post_payload(self, payload: dict) -> Tuple[str, str]:
        with self._state_lock:
            token_usado = (self.session_data or {}).get("access_token")

        url = f"{SUPABASE_URL}/rest/v1/logs_pendentes"
        try:
            resp = self._http.post(url, headers=self._headers_base(token_usado), json=payload, timeout=15)
            if self._eh_token_expirado(resp) and self.renovar_token(token_expirado=token_usado):
                resp = self._http.post(url, headers=self._headers_base(), json=payload, timeout=15)

            if resp.status_code == 400 and "combat_category" in payload and "combat_category" in resp.text:
                payload_sem_cat = {k: v for k, v in payload.items() if k != "combat_category"}
                resp = self._http.post(url, headers=self._headers_base(), json=payload_sem_cat, timeout=15)

            if resp.status_code in (200, 201, 204):
                return "ok", "OK"
            if self._eh_conflito_duplicidade(resp):
                return "duplicado", "Partida já sincronizada."
            if resp.status_code >= 500:
                return "erro", f"Servidor indisponível no momento (HTTP {resp.status_code})."
            if resp.status_code == 429:
                return "erro", "Limite temporário de requisições atingido. Reenviaremos em seguida."
            return "erro", f"HTTP {resp.status_code}: {self._extrair_mensagem_erro(resp)}"
        except Exception as exc:
            return "erro", _traduzir_erro_rede(exc)

    def registrar_evento_local(
        self,
        event_type: str,
        outcome: str,
        match_id: Optional[str] = None,
        detail: Optional[str] = None,
        duration_ms: Optional[int] = None,
    ) -> None:
        self._telemetry.registrar(
            event_type=event_type,
            outcome=outcome,
            match_id=match_id,
            detail=detail,
            duration_ms=duration_ms,
        )

    def contar_fila_offline(self) -> Dict[str, int]:
        return self._telemetry.contar_fila()

    def obter_status_operacional(self) -> Dict:
        return self._telemetry.obter_status_operacional()

    def exportar_diagnostico(self, caminho_destino: str) -> Tuple[bool, str]:
        return self._telemetry.exportar_zip(caminho_destino)

    def processar_fila_offline(
        self,
        max_tentativas: int = 5,
        ignorar_backoff: bool = False,
        max_itens: Optional[int] = None,
    ) -> Dict[str, int]:
        res = self._offline_queue.processar(
            post_fn=self._post_payload,
            max_tentativas=max_tentativas,
            on_synced=self._marcar_match_sincronizado,
            ignorar_backoff=ignorar_backoff,
            max_itens=max_itens,
        )
        if res.get("enviados", 0) > 0:
            self._invalidar_cache_perfil()
        return res
