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

import requests
from requests.adapters import HTTPAdapter

from config.constants import SERVIDORES_DISPONIVEIS
from models.telemetry_contract import PARSER_VERSION, TELEMETRY_SCHEMA_VERSION
from parser.combat_parser import extrair_combates_do_log
from services.ankama_profile import buscar_personagens_ankama
from services.class_detector import classificar_tipo_combate
from services.telemetry import gerar_match_id

# ----------------------------------------------------------------------
# Constantes de Domínio, Temporada e Tiers PvM
# ----------------------------------------------------------------------

_TIPOS_EVENTO_DIAGNOSTICO = frozenset({"sync_match", "offline_queue", "parse_ignored", "parser_ignored"})
_RESULTADOS_DIAGNOSTICO = frozenset({"ok", "duplicado", "erro", "ignorado"})
MIN_NICKNAME_LEN = 3

_TELEMETRY_MAX_BYTES = 512 * 1024  # 512 KB
_TELEMETRY_KEEP_LINES = 2000
_PERFIL_CACHE_TTL_SEC = 15.0

_TEMPORADA_ATUAL_AGENTE = {
    "id": "T0",
    "nome": "Temporada 0 (Beta)",
    "inicio": "2026-11-01",
    "fim": "2027-02-01",
}

_BADGES_CATALOGO_AGENTE = {
    "fundador_era_zero": {
        "icone": "💠",
        "nome": "Fundador da Era Zero",
        "cor_texto": "#0AC8B9",
        "cor_borda": "#0E7490",
        "bg": "#0B2230",
    },
}

_TIERS_ELO_PVM = [
    {"nome": "Divindade do Inglorium", "icone": "👑", "pontos_min": 320, "supremos_min": 15, "supremos_141_min": 10, "estase_5_min": 2, "cor": "#C8AA6E", "borda": "#C8AA6E"},
    {"nome": "Semideus", "icone": "⚡", "pontos_min": 260, "supremos_min": 11, "supremos_141_min": 7, "estase_5_min": 2, "cor": "#0AC8B9", "borda": "#0AC8B9"},
    {"nome": "Mestre dos Doze", "icone": "📜", "pontos_min": 205, "supremos_min": 8, "supremos_141_min": 4, "estase_5_min": 2, "cor": "#A855F7", "borda": "#A855F7"},
    {"nome": "Diamante Polido", "icone": "💎", "pontos_min": 150, "supremos_min": 5, "supremos_141_min": 2, "estase_5_min": 2, "cor": "#38BDF8", "borda": "#38BDF8"},
    {"nome": "Esmeralda Polida", "icone": "💚", "pontos_min": 100, "supremos_min": 3, "supremos_141_min": 0, "estase_5_min": 2, "cor": "#10B981", "borda": "#10B981"},
    {"nome": "Ouro de Kama", "icone": "🪙", "pontos_min": 60, "supremos_min": 1, "supremos_141_min": 0, "estase_5_min": 2, "cor": "#EAB308", "borda": "#EAB308"},
    {"nome": "Prata Astral", "icone": "✨", "pontos_min": 35, "supremos_min": 0, "supremos_141_min": 0, "estase_5_min": 1, "cor": "#CBD5E1", "borda": "#64748B"},
    {"nome": "Bronze Rúnico", "icone": "🛡️", "pontos_min": 20, "supremos_min": 0, "supremos_141_min": 0, "estase_4_min": 1, "cor": "#D97706", "borda": "#B45309"},
    {"nome": "Ferro de Incarnam", "icone": "⛏️", "pontos_min": 8, "supremos_min": 0, "supremos_141_min": 0, "estase_3_min": 1, "cor": "#94A3B8", "borda": "#475569"},
    {"nome": "Madeira de Freixo", "icone": "🪵", "pontos_min": 1, "supremos_min": 0, "supremos_141_min": 0, "cor": "#C89B3C", "borda": "#855A1E"},
]

_TIER_SEM_ELO = {
    "nome": "Sem Elo",
    "icone": "⚔️",
    "cor": "#94A3B8",
    "borda": "#334155",
    "pontos_min": 0,
    "supremos_min": 0,
    "supremos_141_min": 0,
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
# Motor de Cálculo de Elo PvM
# ----------------------------------------------------------------------


def _calcular_pontos_vitoria_pvm_agente(content_type: str, adjusted_level: int = 0, stasis_level: int = 0) -> int:
    tipo = str(content_type or "").strip().casefold()
    if tipo == "ignored":
        return 0
    nivel = _safe_int(adjusted_level)
    estase = _safe_int(stasis_level)

    if tipo == "ultimate_boss":
        pontos = 8 if nivel >= 201 else (5 if nivel >= 141 else 3)
    elif tipo == "3_player":
        pontos = 4 if nivel >= 186 else (3 if nivel >= 111 else 2)
    else:
        pontos = 3 if nivel >= 186 else (2 if nivel >= 111 else 1)

    if estase >= 8:
        pontos += 2
    elif estase >= 5:
        pontos += 1
    return pontos


def _avaliar_tier_e_requisitos(
    *,
    pontos: int,
    vitorias_dg: int,
    vitorias_ub: int,
    vitorias_ub_141: int,
    e3: int,
    e4: int,
    e5: int,
    elo_salvo_nome: str = "",
) -> dict:
    tier_atual = _TIER_SEM_ELO
    proximo_tier = _TIERS_ELO_PVM[-1]

    for idx, tier in enumerate(_TIERS_ELO_PVM):
        cumpre = (
            pontos >= tier["pontos_min"]
            and vitorias_ub >= tier.get("supremos_min", 0)
            and vitorias_ub_141 >= tier.get("supremos_141_min", 0)
            and e3 >= tier.get("estase_3_min", 0)
            and e4 >= tier.get("estase_4_min", 0)
            and e5 >= tier.get("estase_5_min", 0)
        )
        if cumpre:
            tier_atual = tier
            proximo_tier = _TIERS_ELO_PVM[idx - 1] if idx > 0 else None
            break

    if tier_atual["nome"] == "Sem Elo" and elo_salvo_nome:
        mapa_tiers = {t["nome"]: (i, t) for i, t in enumerate(_TIERS_ELO_PVM)}
        if elo_salvo_nome in mapa_tiers:
            i_salvo, t_salvo = mapa_tiers[elo_salvo_nome]
            tier_atual = t_salvo
            proximo_tier = _TIERS_ELO_PVM[i_salvo - 1] if i_salvo > 0 else None

    if proximo_tier:
        piso = int(tier_atual.get("pontos_min", 0))
        alvo = int(proximo_tier["pontos_min"])
        progresso_pct = min(100, max(0, round(((pontos - piso) / max(alvo - piso, 1)) * 100)))

        requisitos = []
        faltam_pts = max(0, alvo - pontos)
        if faltam_pts > 0:
            requisitos.append(f"{faltam_pts} pt{'s' if faltam_pts > 1 else ''}")

        for nivel_estase, chave_min, atual_val in (
            (3, "estase_3_min", e3),
            (4, "estase_4_min", e4),
            (5, "estase_5_min", e5),
        ):
            faltam_e = max(0, int(proximo_tier.get(chave_min, 0)) - atual_val)
            if faltam_e > 0:
                requisitos.append(f"{faltam_e} DG{'s' if faltam_e > 1 else ''} Estase {nivel_estase}+")

        faltam_ub = max(0, int(proximo_tier.get("supremos_min", 0)) - vitorias_ub)
        faltam_ub_141 = max(0, int(proximo_tier.get("supremos_141_min", 0)) - vitorias_ub_141)
        if faltam_ub > 0 and faltam_ub_141 > 0:
            requisitos.append(f"{faltam_ub} Supremo{'s' if faltam_ub > 1 else ''} ({faltam_ub_141} Nvl 141+)")
        elif faltam_ub > 0:
            requisitos.append(f"{faltam_ub} Chefe{'s' if faltam_ub > 1 else ''} Supremo{'s' if faltam_ub > 1 else ''}")
        elif faltam_ub_141 > 0:
            requisitos.append(f"{faltam_ub_141} Supremo{'s' if faltam_ub_141 > 1 else ''} Nvl 141+")

        if tier_atual["nome"] == "Sem Elo" and pontos == 0:
            condicao = f"Vença 1 DG Modulada (Estase 2+) para {proximo_tier['icone']} {proximo_tier['nome']}"
        elif requisitos:
            condicao = f"Faltam {' e '.join(requisitos)} para {proximo_tier['icone']} {proximo_tier['nome']}"
        else:
            condicao = f"Pronto para subir para {proximo_tier['icone']} {proximo_tier['nome']}!"
    else:
        progresso_pct = 100
        condicao = "👑 Tier máximo da temporada alcançado!"

    return {
        "elo": tier_atual["nome"],
        "icone": tier_atual["icone"],
        "cor": tier_atual["cor"],
        "borda": tier_atual["borda"],
        "pontos": pontos,
        "pontos_min_atual": int(tier_atual.get("pontos_min", 0)),
        "vitorias_calabouco": vitorias_dg,
        "vitorias_supremo": vitorias_ub,
        "vitorias_supremo_141": vitorias_ub_141,
        "vitorias_estase_3": e3,
        "vitorias_estase_4": e4,
        "vitorias_estase_5": e5,
        "proximo_tier": proximo_tier,
        "progresso_pct": progresso_pct,
        "condicao_subida": condicao,
    }


# ----------------------------------------------------------------------
# Configuração de Ambiente & Caminhos Locais
# ----------------------------------------------------------------------


def _carregar_config_supabase() -> Tuple[str, str]:
    """Carrega SUPABASE_URL e SUPABASE_ANON_KEY de env, secrets.toml ou fallback."""
    url = os.environ.get("SUPABASE_URL")
    key = os.environ.get("SUPABASE_ANON_KEY") or os.environ.get("SUPABASE_KEY")

    if not url or not key:
        caminhos_secrets = [
            os.path.join(os.path.dirname(__file__), "..", ".streamlit", "secrets.toml"),
            os.path.join(os.getcwd(), ".streamlit", "secrets.toml"),
            os.path.join(os.getcwd(), "wakfu_report", ".streamlit", "secrets.toml"),
        ]
        for caminho in caminhos_secrets:
            if not os.path.exists(caminho):
                continue
            try:
                with open(caminho, "r", encoding="utf-8") as arquivo:
                    for linha in arquivo:
                        limpa = linha.strip()
                        if limpa.startswith("SUPABASE_URL") and not url:
                            url = limpa.split("=", 1)[1].strip().strip('"').strip("'")
                        elif (limpa.startswith("SUPABASE_KEY") or limpa.startswith("SUPABASE_ANON_KEY")) and not key:
                            key = limpa.split("=", 1)[1].strip().strip('"').strip("'")
            except OSError:
                pass
            if url and key:
                break

    url = url or "https://pogdlzbgjiweimwsosxy.supabase.co"
    key = key or "sb_publishable_qdgsBomDjcY6-_iejkmnkQ_grRuGaJl"

    parts = urlsplit(url)
    if parts.scheme and parts.netloc:
        url = f"{parts.scheme}://{parts.netloc}"

    return url.rstrip("/"), key


SUPABASE_URL, SUPABASE_ANON_KEY = _carregar_config_supabase()

PASTA_DADOS = os.path.join(os.path.expandvars(r"%APPDATA%"), "WakfuCombatReport")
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

    def obter_status_operacional(self) -> Dict:
        pendentes = 0
        try:
            pendentes = len([nome for nome in os.listdir(self.pasta_fila) if nome.lower().endswith(".json")])
        except OSError:
            pass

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
            "pendentes": pendentes,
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

        # Retrocompatibilidade com arquivos antigos sem envelope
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
        self.session_data: Optional[dict] = self._carregar_sessao_local()

    @staticmethod
    def _criar_sessao_http() -> requests.Session:
        sess = requests.Session()
        adapter = HTTPAdapter(pool_connections=4, pool_maxsize=8, max_retries=0)
        sess.mount("https://", adapter)
        sess.mount("http://", adapter)
        return sess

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

    def _extrair_mensagem_erro(self, resp: requests.Response) -> str:
        try:
            data = resp.json()
            if isinstance(data, dict):
                msg = data.get("message") or data.get("error_description") or data.get("msg") or data.get("hint")
                if msg:
                    hint = f" ({data.get('hint')})" if data.get("hint") and data.get("hint") != msg else ""
                    return f"{msg}{hint}"
        except Exception:
            pass
        return resp.text[:200].strip() or f"Código HTTP {resp.status_code}"

    # ------------------------------------------------------------------
    # Validação de Nickname, Cadastro e Autenticação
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
        except requests.RequestException:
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
            except requests.RequestException:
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
            try:
                nivel = int(personagem.get("nivel") or 0)
            except (TypeError, ValueError):
                return False, f"Nível inválido para o personagem {nome}."
            personagens_db.append({
                "profile_id": user_id,
                "name": nome,
                "class_name": personagem["classe"].strip() or "Desconhecida",
                "server": str(personagem.get("servidor") or servidor),
                "level": nivel,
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
        resp = self._http.post(
            f"{SUPABASE_URL}/rest/v1/rpc/upsert_own_profile",
            headers=self._headers_base(access_token, prefer="return=minimal"),
            json={
                "p_expected_user_id": user_id,
                "p_nickname": nickname,
                "p_ankama_tag": ankama_tag,
                "p_personagens": personagens,
                "p_servidor": servidor,
                "p_is_publico": True,
                "p_ankama_tag_publica": bool(ankama_tag_publica),
                "p_consentimento": True,
            },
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
            data = resp.json()
            if resp.status_code == 200 and data.get("access_token"):
                user = data.get("user") or {}
                meta = user.get("user_metadata") or {}
                personagens = _filtrar_personagens(meta.get("personagens"))
                if not personagens:
                    personagens = self._carregar_personagens_perfil(user.get("id"), data["access_token"])

                with self._state_lock:
                    sessao_anterior = dict(self.session_data or {})
                char_anterior = str(sessao_anterior.get("personagem_ativo_nome") or "").strip()
                nomes_validos = {p["nome"].strip().casefold() for p in personagens}

                sessao = {
                    "user_id": user.get("id"),
                    "id": user.get("id"),
                    "email": user.get("email"),
                    "nickname_wakfu": meta.get("nickname_wakfu") or email.split("@")[0],
                    "ankama_tag": meta.get("ankama_tag", ""),
                    "servidor": meta.get("servidor", "Ogrest"),
                    "personagens": personagens,
                    "access_token": data["access_token"],
                    "refresh_token": data["refresh_token"],
                }
                if char_anterior and char_anterior.casefold() in nomes_validos:
                    sessao["personagem_ativo_nome"] = char_anterior

                self._salvar_sessao_local(sessao)
                self._invalidar_cache_perfil()
                return True, f"Conectado como {sessao['nickname_wakfu']}!"
            return False, data.get("error_description") or data.get("msg") or "Credenciais inválidas."
        except Exception as exc:
            return False, f"Erro de conexão: {exc}"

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

        if not tag_limpa or "#" not in tag_limpa:
            return False, "Informe uma Conta Ankama válida no formato Conta#1234."
        if servidor not in SERVIDORES_DISPONIVEIS:
            return False, f"Servidor indisponível. Atualmente, somente {SERVIDORES_DISPONIVEIS[0]} está liberado."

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
            data = response.json()
            if response.status_code not in (200, 201):
                return False, (
                    data.get("msg") or data.get("message") or data.get("error_description")
                    or "Não foi possível criar a conta. Verifique os dados e tente novamente."
                )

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
                self._sincronizar_personagens_db(user_id, access_token, personagens, servidor)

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
            return False, f"Falha ao criar conta: {exc}"

    # ------------------------------------------------------------------
    # Personagens Ankama, Perfil Competitivo (Elos, Badges & Métricas)
    # ------------------------------------------------------------------

    def buscar_personagens_ankama(self, ankama_tag: str, servidor: str = "Ogrest"):
        return buscar_personagens_ankama(ankama_tag, servidor)

    def precisa_sincronizar_personagens_hoje(self) -> bool:
        with self._state_lock:
            if not self.session_data:
                return False
            return self.session_data.get("ankama_last_sync_date") != time.strftime("%Y-%m-%d")

    def sincronizar_personagens_ankama(self, forcar: bool = False) -> Tuple[bool, str, int]:
        with self._state_lock:
            sessao = dict(self.session_data) if self.session_data else None
        if not sessao:
            return False, "Entre na sua conta antes de sincronizar personagens.", 0
        if not forcar and not self.precisa_sincronizar_personagens_hoje():
            return True, "Os personagens já foram sincronizados hoje.", len(sessao.get("personagens") or [])

        ankama_tag = str(sessao.get("ankama_tag") or "").strip()
        user_id = sessao.get("user_id") or sessao.get("id")
        access_token = sessao.get("access_token")
        if not ankama_tag or not user_id or not access_token:
            return False, "A sessão não possui Conta Ankama ou credenciais válidas.", 0

        servidor = str(sessao.get("servidor") or "Ogrest")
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

            ok_perfil, erro_perfil = self._upsert_perfil_rpc(
                user_id=user_id,
                access_token=access_token,
                nickname=str(sessao.get("nickname_wakfu") or "Jogador"),
                ankama_tag=ankama_tag,
                personagens=personagens,
                servidor=servidor,
                ankama_tag_publica=bool(sessao.get("ankama_tag_publica", True)),
            )
            if not ok_perfil:
                return False, f"Personagens atualizados, mas falhou a atualização do perfil: {erro_perfil}", 0
        except requests.RequestException as exc:
            return False, f"Falha de conexão ao salvar personagens: {exc}", 0

        with self._state_lock:
            atual = dict(self.session_data or sessao)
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
            if resp.status_code == 401 and self.renovar_token(token_expirado=token_usado):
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

    def obter_resumo_perfil_agente(self, personagem_nome: Optional[str] = None, forcar_refresh: bool = False) -> dict:
        """Carrega badges, Elo PvM da temporada e métricas de desempenho recente idênticas ao perfil web."""
        temp = _TEMPORADA_ATUAL_AGENTE
        char_alvo = str(personagem_nome or "").strip()

        base = _avaliar_tier_e_requisitos(
            pontos=0, vitorias_dg=0, vitorias_ub=0, vitorias_ub_141=0, e3=0, e4=0, e5=0
        )
        base.update({
            "season_id": temp["id"],
            "season_nome": temp["nome"],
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
        })

        with self._state_lock:
            sessao = dict(self.session_data) if self.session_data else None
        if not sessao:
            return base

        uid = str(sessao.get("user_id") or sessao.get("id") or "").strip()
        if not uid:
            return base

        chave_cache = f"{uid}:{temp['id']}:{char_alvo.casefold()}"
        if not forcar_refresh:
            with self._state_lock:
                cache = self._perfil_cache
                if cache and cache.chave == chave_cache and cache.expira_em > time.monotonic():
                    return dict(cache.dados)

        ankama_tag = str(sessao.get("ankama_tag") or "").strip()
        personagens_sessao = _filtrar_personagens(sessao.get("personagens"))
        nomes_conta = [p["nome"] for p in personagens_sessao]
        conta_vinculada = bool(ankama_tag and "#" in ankama_tag and personagens_sessao)

        # Consultas em paralelo para reduzir a latência de carregamento do painel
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
                    "season_id": f"eq.{temp['id']}",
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

        # Fallback durante a T0 se a conta já está vinculada mas ainda não sincronizou a badge no banco
        if not badges_detalhadas and str(temp.get("id")) == "T0":
            hoje = datetime.now(timezone.utc).date()
            dt_ini_t0 = datetime.fromisoformat(temp["inicio"]).date()
            dt_fim_t0 = datetime.fromisoformat(temp["fim"]).date()
            if dt_ini_t0 <= hoje <= dt_fim_t0 and conta_vinculada:
                badges_detalhadas.append({"slug": "fundador_era_zero", **_BADGES_CATALOGO_AGENTE["fundador_era_zero"]})

        rank_salvo = rank_rows[0] if rank_rows else {}

        dt_ini = datetime.fromisoformat(temp["inicio"]).date()
        dt_fim = datetime.fromisoformat(temp["fim"]).date()
        char_alvo_low = char_alvo.casefold()

        vitorias_validas = []
        partidas_vistas: set[str] = set()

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

            ts_utc = _parse_ts_utc(
                comb.get("criado_em") or comb.get("match_timestamp") or comb.get("created_at")
            )
            season_match = str(comb.get("season_id") or "").strip()
            if season_match and season_match != temp["id"]:
                continue
            if not season_match and ts_utc is not None and not (dt_ini <= ts_utc.date() <= dt_fim):
                continue

            vencedor = str(comb.get("time_vencedor") or comb.get("winner_team") or "").strip()
            time_jog = str(row.get("time") or row.get("team") or "").strip()
            venceu = bool(vencedor and time_jog == vencedor)

            nome_row = str(row.get("personagem") or row.get("character_name") or "").strip()
            dano = _primeiro_numero_valido(row, _CHAVES_DANO, 0.0)
            cura = _primeiro_numero_valido(row, _CHAVES_CURA, 0.0)
            score_tt = _primeiro_numero_valido(row, _CHAVES_SCORE_TT, 0.0)
            eh_mvp = bool(row.get("is_mvp") or row.get("mvp"))
            eh_svp = bool(row.get("is_svp") or row.get("svp"))

            reg_m = {
                "venceu": venceu,
                "dano": dano,
                "cura": cura,
                "score_tt": score_tt,
                "mvp": eh_mvp,
                "svp": eh_svp,
            }
            metricas_conta.append(reg_m)
            if char_alvo_low and nome_row.casefold() == char_alvo_low:
                metricas_char.append(reg_m)

            if modo != "pvm" or not bool(comb.get("is_ranked_pvm", False)):
                continue
            if not venceu:
                continue

            match_uid = str(
                comb.get("match_id")
                or comb.get("hash_luta")
                or comb.get("id")
                or row.get("combate_id")
                or row.get("match_id")
                or f"row:{idx}"
            ).strip()
            if match_uid in partidas_vistas:
                continue
            partidas_vistas.add(match_uid)
            vitorias_validas.append((ts_utc, idx, comb))

        vitorias_validas.sort(key=lambda item: (item[0] or datetime.min.replace(tzinfo=timezone.utc), item[1]))

        vitorias_dg = vitorias_ub = vitorias_ub_141 = 0
        e3 = e4 = e5 = pontos_calc = 0
        melhor_semana: Dict[Tuple[int, int, str, int], Tuple[int, int]] = {}

        for ts_utc, idx, comb in vitorias_validas:
            content_type = str(comb.get("content_type") or "").strip().casefold()
            adjusted_level = _safe_int(comb.get("adjusted_level"), 0)
            stasis_level = _safe_int(comb.get("stasis_level"), 0)
            pontos_base = _calcular_pontos_vitoria_pvm_agente(content_type, adjusted_level, stasis_level)

            nome_conteudo = str(
                comb.get("dungeon_name") or comb.get("titulo") or f"lvl:{adjusted_level}"
            ).strip().casefold()
            if ts_utc is not None:
                iso = ts_utc.astimezone(timezone.utc).isocalendar()
                ano_sem, num_sem = int(iso[0]), int(iso[1])
            else:
                ano_sem, num_sem = 0, idx

            chave_sem = (ano_sem, num_sem, nome_conteudo, adjusted_level)
            prev_stasis, prev_pts = melhor_semana.get(chave_sem, (-1, 0))
            if prev_stasis < 0:
                ganho = pontos_base
                melhor_semana[chave_sem] = (stasis_level, pontos_base)
            elif stasis_level > prev_stasis:
                ganho = max(1, pontos_base - prev_pts)
                melhor_semana[chave_sem] = (stasis_level, max(prev_pts, pontos_base))
            else:
                ganho = 0

            pontos_calc += ganho
            if stasis_level >= 3:
                e3 += 1
            if stasis_level >= 4:
                e4 += 1
            if stasis_level >= 5:
                e5 += 1

            if content_type == "ultimate_boss":
                vitorias_ub += 1
                if adjusted_level >= 141:
                    vitorias_ub_141 += 1
            else:
                vitorias_dg += 1

        pts_salvos = _safe_int(rank_salvo.get("pontos_temporada"), 0)
        dg_salvos = _safe_int(rank_salvo.get("vitorias_calabouco"), 0)
        ub_salvos = _safe_int(rank_salvo.get("vitorias_supremo"), 0)

        if pts_salvos > pontos_calc and not vitorias_validas:
            total_salvo = dg_salvos + ub_salvos
            avaliacao = _avaliar_tier_e_requisitos(
                pontos=pts_salvos,
                vitorias_dg=dg_salvos,
                vitorias_ub=ub_salvos,
                vitorias_ub_141=ub_salvos,
                e3=total_salvo,
                e4=total_salvo,
                e5=total_salvo,
                elo_salvo_nome=str(rank_salvo.get("elo_atual") or ""),
            )
        else:
            avaliacao = _avaliar_tier_e_requisitos(
                pontos=max(pontos_calc, pts_salvos),
                vitorias_dg=max(vitorias_dg, dg_salvos),
                vitorias_ub=max(vitorias_ub, ub_salvos),
                vitorias_ub_141=vitorias_ub_141,
                e3=e3,
                e4=e4,
                e5=e5,
                elo_salvo_nome=str(rank_salvo.get("elo_atual") or "") if not vitorias_validas else "",
            )

        alvo_metricas = metricas_char if metricas_char else metricas_conta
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

        avaliacao.update({
            "season_id": temp["id"],
            "season_nome": temp["nome"],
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
        })

        with self._state_lock:
            self._perfil_cache = _CachePerfilResumo(
                chave=chave_cache,
                expira_em=time.monotonic() + _PERFIL_CACHE_TTL_SEC,
                dados=dict(avaliacao),
            )
        return avaliacao

    def obter_elo_personagem_ativo(self, personagem_nome: Optional[str] = None) -> dict:
        return self.obter_resumo_perfil_agente(personagem_nome)

    def renovar_token(self, token_expirado: Optional[str] = None) -> bool:
        with self._refresh_lock:
            with self._state_lock:
                if not self.session_data or not self.session_data.get("refresh_token"):
                    return False
                token_atual = self.session_data.get("access_token")
                # Outra thread já renovou o token enquanto aguardávamos o lock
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
                data = resp.json()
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
                        sessao["servidor"] = meta.get("servidor", "Ogrest")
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
    # Envio de Combates, Fila Offline e Telemetria Local
    # ------------------------------------------------------------------

    def _arquivo_marcas_sincronizadas(self) -> str:
        return os.path.join(PASTA_DADOS, "synced_match_ids.json")

    def _marcas_sincronizadas(self) -> Dict[str, List[str]]:
        try:
            with open(self._arquivo_marcas_sincronizadas(), "r", encoding="utf-8") as arquivo:
                dados = json.load(arquivo)
            return dados if isinstance(dados, dict) else {}
        except (OSError, ValueError, AttributeError):
            return {}

    def _marcar_match_sincronizado(self, user_id: str, match_id: str) -> None:
        with self._state_lock:
            marcas = self._marcas_sincronizadas()
            ids = marcas.get(str(user_id), [])
            if match_id not in ids:
                ids = [*ids, match_id]
            marcas[str(user_id)] = ids[-5000:]
            try:
                _escrever_json_atomico(self._arquivo_marcas_sincronizadas(), marcas)
            except OSError:
                pass

    @staticmethod
    def _avaliar_elegibilidade_envio(combate) -> Optional[str]:
        """Retorna o motivo de descarte local caso o combate não deva subir para a nuvem."""
        tipo_combate = classificar_tipo_combate(combate.classes, combate.mode)
        if tipo_combate == "Ignorado":
            return "Sala comum de calabouco / mob comum (ignorado localmente)."
        is_ranked_pvm = bool(getattr(combate, "is_ranked_pvm", False))
        if tipo_combate == "PvM" and not is_ranked_pvm:
            return "PvM sem modulacao rankeada confirmada (ignorado localmente)."
        return None

    def enviar_combate_bruto(self, linhas_combate: List[str]) -> Tuple[str, str]:
        with self._state_lock:
            sessao = dict(self.session_data) if self.session_data else None
        if not sessao:
            return "erro", "Usuário não autenticado."

        uid = sessao.get("user_id") or sessao.get("id")
        if not uid:
            return "erro", "Sessão inválida: user_id não encontrado."

        combates_extraidos = extrair_combates_do_log(linhas_combate)
        if not combates_extraidos:
            self.registrar_evento_local(
                event_type="parse_ignored",
                outcome="ignorado",
                detail="Bloco de log sem combate valido (ignorado).",
            )
            return "ignorado", "Combate sem eventos validos (ignorado)."

        primeiro = combates_extraidos[0]
        motivo_descarte = self._avaliar_elegibilidade_envio(primeiro)
        if motivo_descarte:
            self.registrar_evento_local(
                event_type="parse_ignored",
                outcome="ignorado",
                match_id=primeiro.match_id,
                detail=motivo_descarte,
            )
            return "ignorado", motivo_descarte

        match_id = primeiro.match_id or gerar_match_id(primeiro.df, primeiro.participantes)
        parser_version = primeiro.parser_version or PARSER_VERSION

        with self._state_lock:
            ja_sincronizado = match_id in self._marcas_sincronizadas().get(str(uid), [])
        if ja_sincronizado:
            self.registrar_evento_local(
                event_type="sync_match",
                outcome="duplicado",
                match_id=match_id,
                detail="Marcador local silencioso: partida já sincronizada por esta conta.",
            )
            return "duplicado", "Esta partida já foi sincronizada anteriormente nesta conta."

        payload = {
            "user_id": uid,
            "match_id": match_id,
            "hash_bruto": match_id,
            "parser_version": parser_version,
            "schema_version": TELEMETRY_SCHEMA_VERSION,
            "linhas_combate": linhas_combate,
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
            self._marcar_match_sincronizado(str(uid), match_id)
            return "duplicado", "Esta partida já foi sincronizada anteriormente."

        if status == "ok":
            self._marcar_match_sincronizado(str(uid), match_id)
            self._invalidar_cache_perfil()
            self.processar_fila_offline()
            return "ok", "Partida enviada com sucesso para a nuvem!"

        self._offline_queue.enfileirar(payload, motivo_erro=msg)
        return "erro", f"Falha ao enviar ({msg}) — salvo na fila offline."

    def _post_payload(self, payload: dict) -> Tuple[str, str]:
        with self._state_lock:
            token_usado = (self.session_data or {}).get("access_token")

        url = f"{SUPABASE_URL}/rest/v1/logs_pendentes"
        try:
            resp = self._http.post(url, headers=self._headers_base(token_usado), json=payload, timeout=15)
            if resp.status_code == 401 and self.renovar_token(token_expirado=token_usado):
                resp = self._http.post(url, headers=self._headers_base(), json=payload, timeout=15)

            if resp.status_code in (200, 201, 204):
                return "ok", "OK"
            if self._eh_conflito_duplicidade(resp):
                return "duplicado", "Partida já sincronizada."
            return "erro", f"HTTP {resp.status_code}: {self._extrair_mensagem_erro(resp)}"
        except Exception as exc:
            return "erro", f"Falha de conexão: {exc}"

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

    def obter_status_operacional(self) -> Dict:
        return self._telemetry.obter_status_operacional()

    def exportar_diagnostico(self, caminho_destino: str) -> Tuple[bool, str]:
        return self._telemetry.exportar_zip(caminho_destino)

    def processar_fila_offline(self, max_tentativas: int = 5, ignorar_backoff: bool = False) -> Dict[str, int]:
        res = self._offline_queue.processar(
            post_fn=self._post_payload,
            max_tentativas=max_tentativas,
            on_synced=self._marcar_match_sincronizado,
            ignorar_backoff=ignorar_backoff,
        )
        if res.get("enviados", 0) > 0:
            self._invalidar_cache_perfil()
        return res