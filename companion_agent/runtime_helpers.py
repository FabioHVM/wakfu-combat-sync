"""Helpers de infraestrutura (IPC, prefs, caminhos) e formatação de sessão/partidas."""

from __future__ import annotations

from datetime import datetime
import json
import os
import socket
import sys
import tempfile
import tkinter as tk
from tkinter import messagebox
from typing import Any

from config.constants import SERVIDORES_DISPONIVEIS
from config.seasons import DEFAULT_SEASON_ID, obter_temporada
from ui.theme import ativar_dpi_awareness

PORTA_INSTANCIA_UNICA = 47631
_APPDATA_BASE = os.environ.get("APPDATA") or os.path.expanduser("~")
ARQUIVO_PREFS_UI = os.path.join(_APPDATA_BASE, "WakfuCombatReport", "ui_prefs.json")


def carregar_prefs_ui() -> dict:
    padrao = {"toasts_habilitados": True}
    try:
        with open(ARQUIVO_PREFS_UI, "r", encoding="utf-8") as arq:
            dados = json.load(arq)
        if isinstance(dados, dict):
            padrao["toasts_habilitados"] = bool(dados.get("toasts_habilitados", True))
    except (OSError, ValueError, TypeError):
        pass
    return padrao


def salvar_prefs_ui(prefs: dict) -> None:
    pasta = os.path.dirname(ARQUIVO_PREFS_UI)
    try:
        os.makedirs(pasta, exist_ok=True)
        fd, tmp_path = tempfile.mkstemp(prefix=".tmp_ui_", suffix=".json", dir=pasta)
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as arq:
                json.dump(prefs, arq, ensure_ascii=False, indent=2)
            os.replace(tmp_path, ARQUIVO_PREFS_UI)
        except Exception:
            if os.path.exists(tmp_path):
                os.remove(tmp_path)
    except OSError:
        pass


def caminho_recurso(caminho_relativo: str) -> str:
    raiz = getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(__file__)))
    return os.path.join(raiz, caminho_relativo)


def tentar_iniciar_servidor_instancia() -> socket.socket | None:
    servidor = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    if os.name != "nt":
        servidor.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    try:
        servidor.bind(("127.0.0.1", PORTA_INSTANCIA_UNICA))
        servidor.listen(5)
        return servidor
    except OSError:
        servidor.close()
        return None


def notificar_instancia_existente() -> bool:
    try:
        with socket.create_connection(("127.0.0.1", PORTA_INSTANCIA_UNICA), timeout=2.0) as cliente:
            cliente.sendall(b"SHOW")
        return True
    except OSError:
        return False


def exibir_aviso_instancia_unica() -> None:
    ativar_dpi_awareness()
    root_temp = tk.Tk()
    root_temp.withdraw()
    messagebox.showwarning(
        "Wakfu Combat Sync",
        "Já existe uma instância do Wakfu Combat Sync aberta.",
        parent=root_temp,
    )
    root_temp.destroy()


def fmt_milhar(valor: int | float) -> str:
    return f"{int(round(float(valor))):,}".replace(",", ".")


def fmt_compacto(valor: int | float) -> str:
    """Formata valores altos para tiles compactos (ex.: 142,5k / 1,24M)."""
    num = int(round(float(valor)))
    if abs(num) >= 1_000_000:
        return f"{num / 1_000_000:.2f}M".replace(".", ",")
    if abs(num) >= 100_000:
        return f"{num / 1_000:.1f}k".replace(".", ",")
    return fmt_milhar(num)


def formatar_data_curta(valor: Any) -> str:
    texto = str(valor or "").strip()
    if not texto:
        return ""
    if texto.endswith("Z"):
        texto = texto[:-1] + "+00:00"
    try:
        dt = datetime.fromisoformat(texto)
        if dt.tzinfo is not None:
            dt = dt.astimezone()
        return dt.strftime("%d/%m")
    except ValueError:
        return ""


def nome_temporada_atual() -> str:
    try:
        temp = obter_temporada(DEFAULT_SEASON_ID)
        if temp and getattr(temp, "name", None):
            return str(temp.name).upper()
    except Exception:
        pass
    return "TEMPORADA 0 (BETA)"


def servidor_padrao() -> str:
    return SERVIDORES_DISPONIVEIS[0] if SERVIDORES_DISPONIVEIS else "Ogrest"


def variante_pill_por_cor(cor_hex: Any, texto: str = "") -> str:
    """Mapeia cores/rótulos dinâmicos da API para as variantes suportadas por `PillBadge`."""
    cor = str(cor_hex or "").strip().lower()
    low = str(texto or "").strip().lower()

    if any(k in low for k in ("ouro", "gold", "mestre", "lend", "champ", "top 1", "desafiante")):
        return "gold"
    if any(k in low for k in ("esmer", "eleg", "verific", "vincul")):
        return "success"
    if any(k in low for k in ("diam", "plat", "prata", "suprem", "ciano", "estase")):
        return "cyan"
    if any(k in low for k in ("bronze", "cobre", "ferro", "aviso", "sem tag")):
        return "warn"
    if any(k in low for k in ("rubi", "sang", "derrot", "erro")):
        return "loss"

    if cor.startswith("#") and len(cor) >= 7:
        try:
            r = int(cor[1:3], 16)
            g = int(cor[3:5], 16)
            b = int(cor[5:7], 16)
        except ValueError:
            return "neutral"
        if r > 190 and g > 140 and b < 130:
            return "gold"
        if r > 190 and g < 110:
            return "loss"
        if g > 165 and b > 155 and r < 110:
            return "cyan"
        if g > 150 and r < 120 and b < 150:
            return "success"
        if b > 175 and r < 120:
            return "win"
        if r > 180 and g > 100 and b < 90:
            return "warn"
    return "neutral"


def formatar_detalhe_partida(partida: dict) -> str:
    partes = ["Vitória" if partida.get("venceu") else "Derrota"]
    calabouco = str(partida.get("calabouco") or "").strip()
    if calabouco:
        if len(calabouco) > 22:
            calabouco = calabouco[:21].rstrip() + "…"
        partes.append(calabouco)
    estase = int(partida.get("estase") or 0)
    if estase > 0:
        partes.append(f"E{estase}")
    dano = int(partida.get("dano") or 0)
    if dano > 0:
        partes.append(f"Dano {fmt_milhar(dano)}")
    if partida.get("mvp"):
        partes.append("⭐ MVP")
    elif partida.get("svp"):
        partes.append("SVP")
    data_curta = formatar_data_curta(partida.get("timestamp"))
    if data_curta:
        partes.append(data_curta)
    return " • ".join(partes)


def formatar_resumo_sequencia(partidas: list[dict], max_slots: int = 12) -> str:
    if not partidas:
        return f"0/{max_slots} preenchidos • Complete uma rankeada (E2+) para iniciar a faixa."
    visiveis = partidas[:max_slots]
    primeiro = bool(visiveis[0].get("venceu"))
    seq = 0
    for item in visiveis:
        if bool(item.get("venceu")) == primeiro:
            seq += 1
        else:
            break
    letra = "V" if primeiro else "D"
    sufixo = "seguida" if seq == 1 else "seguidas"
    return f"Últimas {len(visiveis)}/{max_slots} • Sequência: {seq}{letra} ({sufixo})"


def personagem_ativo(sessao: dict) -> dict | None:
    personagens = sessao.get("personagens")
    if not isinstance(personagens, list):
        return None
    validos = [
        p for p in personagens
        if isinstance(p, dict) and p.get("nome") and p.get("classe")
    ]
    if not validos:
        return None

    escolhido_manual = str(sessao.get("personagem_ativo_nome") or "").strip().casefold()
    if escolhido_manual:
        por_manual = next((
            p for p in validos
            if str(p.get("nome", "")).strip().casefold() == escolhido_manual
        ), None)
        if por_manual:
            return por_manual

    marcado_ativo = next((
        p for p in validos
        if any(p.get(chave) is True for chave in ("ativo", "active", "is_active"))
    ), None)
    if marcado_ativo:
        return marcado_ativo

    nickname = str(sessao.get("nickname_wakfu") or "").strip().casefold()
    correspondente = next((
        p for p in validos
        if str(p.get("nome", "")).strip().casefold() == nickname
    ), None)
    return correspondente or validos[0]


def nome_personagem_principal(sessao: dict, fallback: str = "") -> str:
    personagem = personagem_ativo(sessao)
    return str((personagem or {}).get("nome") or sessao.get("nickname_wakfu") or fallback).strip()
