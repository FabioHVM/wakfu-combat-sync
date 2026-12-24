"""Integração nativa com Windows: inicialização automática e detecção do cliente Wakfu."""

from contextlib import contextmanager
import ctypes
from ctypes import wintypes
import os
import subprocess
import sys
from typing import Tuple

RUN_KEY_PATH = r"Software\Microsoft\Windows\CurrentVersion\Run"
APP_RUN_NAME = "WakfuCombatSync"
_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)


def _comando_inicializacao() -> str:
    if getattr(sys, "frozen", False):
        return f'"{os.path.abspath(sys.executable)}" --minimized'
    script = os.path.abspath(os.path.join(os.path.dirname(__file__), "agent_main.py"))
    return f'"{os.path.abspath(sys.executable)}" "{script}" --minimized'


@contextmanager
def _abrir_chave_run(acesso: int):
    import winreg
    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY_PATH, 0, acesso) as chave:
        yield chave


def esta_iniciando_com_windows() -> bool:
    if os.name != "nt":
        return False
    try:
        import winreg
        with _abrir_chave_run(winreg.KEY_READ) as chave:
            valor, _ = winreg.QueryValueEx(chave, APP_RUN_NAME)
            return bool(valor)
    except OSError:
        return False


def sincronizar_caminho_inicializacao() -> None:
    """Atualiza o caminho no Registro do Windows se a inicialização já estiver ativa em outro .exe."""
    if os.name != "nt" or not getattr(sys, "frozen", False):
        return
    try:
        import winreg
        with _abrir_chave_run(winreg.KEY_READ) as chave:
            atual, _ = winreg.QueryValueEx(chave, APP_RUN_NAME)
        esperado = _comando_inicializacao()
        if atual and str(atual).strip() != esperado:
            with _abrir_chave_run(winreg.KEY_SET_VALUE) as chave:
                winreg.SetValueEx(chave, APP_RUN_NAME, 0, winreg.REG_SZ, esperado)
    except OSError:
        pass


def definir_iniciar_com_windows(ativar: bool) -> Tuple[bool, str]:
    if os.name != "nt":
        return False, "Disponível apenas no Windows."
    try:
        import winreg
        with _abrir_chave_run(winreg.KEY_SET_VALUE) as chave:
            if ativar:
                winreg.SetValueEx(chave, APP_RUN_NAME, 0, winreg.REG_SZ, _comando_inicializacao())
            else:
                try:
                    winreg.DeleteValue(chave, APP_RUN_NAME)
                except FileNotFoundError:
                    pass
        return True, "Configuração de inicialização atualizada."
    except OSError as exc:
        return False, f"Não foi possível alterar o registro do Windows: {exc}"


def _tem_janela_wakfu() -> bool:
    encontrado = False
    WNDENUMPROC = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)

    def _callback(hwnd, _lparam):
        nonlocal encontrado
        if not ctypes.windll.user32.IsWindowVisible(hwnd):
            return True
        tamanho = ctypes.windll.user32.GetWindowTextLengthW(hwnd)
        if tamanho > 0:
            buf = ctypes.create_unicode_buffer(tamanho + 1)
            ctypes.windll.user32.GetWindowTextW(hwnd, buf, tamanho + 1)
            titulo = buf.value.strip().upper()
            if "WAKFU" in titulo and "WAKFU COMBAT" not in titulo and "WAKFUSYNC" not in titulo:
                encontrado = True
                return False
        return True

    try:
        ctypes.windll.user32.EnumWindows(WNDENUMPROC(_callback), 0)
    except Exception:
        pass
    return encontrado


def _tem_processo_wakfu() -> bool:
    try:
        tasks = subprocess.check_output(
            ["tasklist", "/FO", "CSV", "/NH"],
            stderr=subprocess.DEVNULL,
            text=True,
            timeout=2.0,
            creationflags=_NO_WINDOW,
        ).lower()
    except Exception:
        return False

    if '"wakfu.exe"' in tasks:
        return True
    if '"javaw.exe"' not in tasks and '"java.exe"' not in tasks:
        return False

    try:
        cmd = subprocess.check_output(
            [
                "powershell", "-NoProfile", "-NonInteractive", "-Command",
                "(Get-CimInstance Win32_Process -Filter \"Name='javaw.exe' OR Name='java.exe'\" "
                "| Select-Object -ExpandProperty CommandLine) -join \"`n\"",
            ],
            stderr=subprocess.DEVNULL,
            text=True,
            timeout=2.5,
            creationflags=_NO_WINDOW,
        ).lower()
        return "wakfuclient" in cmd or "com.ankamagames.wakfu" in cmd
    except Exception:
        return False


def wakfu_esta_aberto() -> bool:
    """Detecta se o cliente do Wakfu está em execução no Windows (Ankama Launcher, Java ou Steam)."""
    if os.name != "nt":
        return True
    return _tem_janela_wakfu() or _tem_processo_wakfu()