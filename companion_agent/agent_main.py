import ctypes
import os
import socket
import sys
import threading
from typing import Any, Callable
import webbrowser

if not getattr(sys, "frozen", False):
    pasta_agente = os.path.dirname(os.path.abspath(__file__))
    raiz_projeto = os.path.dirname(pasta_agente)
    if raiz_projeto not in sys.path:
        sys.path.insert(0, raiz_projeto)
    if pasta_agente not in sys.path:
        sys.path.insert(0, pasta_agente)

import tkinter as tk
from tkinter import filedialog, messagebox
from PIL import ImageTk
import pystray

from api_client import MIN_NICKNAME_LEN, SupabaseAgentClient
from app_updater import APP_VERSION, verificar_atualizacao_github
from log_watcher import (
    STATUS_FINALIZANDO_COMBATE,
    STATUS_LOG_AUSENTE,
    STATUS_MONITORANDO,
    STATUS_STANDBY,
    WakfuLogWatcher,
    localizar_log_wakfu,
    salvar_caminho_log,
)
from runtime_helpers import (
    PORTA_INSTANCIA_UNICA,
    caminho_recurso,
    carregar_prefs_ui,
    exibir_aviso_instancia_unica,
    nome_personagem_principal,
    nome_temporada_atual,
    notificar_instancia_existente,
    salvar_prefs_ui,
    servidor_padrao,
    tentar_iniciar_servidor_instancia,
)
from ui.components import ResponsivePillFlow
from ui.icons import (
    aplicar_icone_janela,
    carregar_badge_marca_pil,
    criar_icone_bandeja,
    para_photoimage,
)
from ui.theme import COLORS, ativar_dpi_awareness, tk_font
from ui.toast import ToastManager
from ui.views_auth import construir_tela_login
from ui.views_dashboard import (
    aplicar_resumo_na_ui,
    atualizar_label_estado_jogo,
    atualizar_pill_contexto,
    construir_tela_conectado,
)
from ui.widgets import HextechHeaderBar, PillBadge, RankedButton, RoundedCard, StatusPulseDot, Tooltip
from windows_startup import (
    definir_iniciar_com_windows,
    esta_iniciando_com_windows,
    sincronizar_caminho_inicializacao,
)

__all__ = [
    "PORTA_INSTANCIA_UNICA",
    "PillBadge",
    "RankedButton",
    "ResponsivePillFlow",
    "RoundedCard",
    "WakfuCompanionApp",
    "caminho_recurso",
    "criar_icone_bandeja",
    "exibir_aviso_instancia_unica",
    "notificar_instancia_existente",
    "tentar_iniciar_servidor_instancia",
]


class WakfuCompanionApp:
    def __init__(self, ipc_socket: socket.socket | None = None, iniciar_minimizado: bool = False):
        ativar_dpi_awareness()

        self.ipc_socket = ipc_socket
        self.iniciar_minimizado = iniciar_minimizado
        self._aviso_instancia_aberto = False
        self._encerrando = False
        self.client = SupabaseAgentClient()
        self.personagens_cadastro: list[dict] = []
        self.watcher: WakfuLogWatcher | None = None
        self.watcher_thread: threading.Thread | None = None
        self._watcher_geracao = 0
        self.tray_icon: Any = None
        self._tray_estado_atual = "idle"
        self.caminho_log = ""
        self._busca_log_em_andamento = False
        self.partidas_rankeadas = 0
        self.partidas_sem_ranking = 0
        self.partidas_pvp = 0
        self._sync_personagens_em_andamento = False
        self._login_em_andamento = False
        self._cadastro_em_andamento = False
        self._busca_ankama_em_andamento = False
        self._dreno_fila_em_andamento = False
        self._status_after_id: str | None = None
        self._resumo_request_id = 0
        self._wakfu_detectado = False
        self._status_watcher = STATUS_LOG_AUSENTE
        self._contexto_jogo: dict = {}
        self._info_atualizacao: dict | None = None
        self._detalhes_tecnicos_abertos = False
        self._altura_extra_gaveta = 0
        self._tela_atual = ""
        self._resumo_perfil: dict = {}
        self._donut_photo: ImageTk.PhotoImage | None = None
        self._marca_photo: ImageTk.PhotoImage | None = None
        self.icone_personagem: ImageTk.PhotoImage | None = None
        self._tooltip_contexto: Tooltip | None = None

        self._prefs_ui = carregar_prefs_ui()
        self._toasts_habilitados = bool(self._prefs_ui.get("toasts_habilitados", True))

        self.root = tk.Tk()
        self.root.title("TikTatics — Wakfu Combat Sync")
        self.root.configure(bg=COLORS["bg_canvas"])
        self.root.resizable(True, True)
        self.root.protocol("WM_DELETE_WINDOW", self.minimizar_para_bandeja)
        aplicar_icone_janela(self.root)

        try:
            self._dpi_scale = max(1.0, min(1.35, float(self.root.winfo_fpixels("1i")) / 96.0))
        except tk.TclError:
            self._dpi_scale = 1.0

        w_ini, h_ini = self._escalar_dimensao(760, 520)
        self.root.geometry(f"{w_ini}x{h_ini}")
        self.root.minsize(*self._escalar_dimensao(690, 500))

        sincronizar_caminho_inicializacao()
        self.var_iniciar_windows = tk.BooleanVar(value=esta_iniciando_com_windows())
        self.var_toasts = tk.BooleanVar(value=self._toasts_habilitados)
        self.toasts = ToastManager(
            self.root,
            habilitado=self._toasts_habilitados,
            ao_clicar_toast=self._restaurar_janela,
        )

        self._iniciar_escuta_instancia()
        self._construir_chrome()
        self._iniciar_bandeja()
        self._checar_atualizacoes_em_segundo_plano()

        if self.client.obter_sessao():
            self._mostrar_tela_conectado()
            self._procurar_log_em_segundo_plano(iniciar_ao_encontrar=True)
            self._renovar_sessao_em_segundo_plano()
            if self.iniciar_minimizado:
                self.root.withdraw()
        else:
            self._mostrar_tela_login()
            self._procurar_log_em_segundo_plano(iniciar_ao_encontrar=False)

    # ------------------------------------------------------------------
    # Utilitários de janela, agendamento e header persistente
    # ------------------------------------------------------------------

    def _escalar_dimensao(self, largura_base: int, altura_base: int) -> tuple[int, int]:
        try:
            sw = int(self.root.winfo_screenwidth())
            sh = int(self.root.winfo_screenheight())
        except tk.TclError:
            sw, sh = 1920, 1080
        w = min(max(360, sw - 40), int(round(largura_base * self._dpi_scale)))
        h = min(max(400, sh - 76), int(round(altura_base * self._dpi_scale)))
        return w, h

    def _agendar_ui(self, callback: Callable[[], None], delay_ms: int = 0) -> str | None:
        if self._encerrando:
            return None
        try:
            return self.root.after(delay_ms, callback)
        except (RuntimeError, tk.TclError):
            return None

    def _cancelar_timer_status(self):
        if self._status_after_id:
            try:
                self.root.after_cancel(self._status_after_id)
            except (RuntimeError, tk.TclError):
                pass
            self._status_after_id = None

    def _limpar_container(self):
        self._cancelar_timer_status()
        for widget in self.container.winfo_children():
            widget.destroy()

    def _formatar_texto_contador(self, pendentes: int = 0) -> str:
        return (
            f"PvM Rank: {self.partidas_rankeadas}  •  "
            f"Comuns: {self.partidas_sem_ranking}  •  "
            f"PvP: {self.partidas_pvp}  •  Fila: {pendentes}"
        )

    def _construir_chrome(self):
        header = HextechHeaderBar(self.root, height=50, pad_x=14)
        header.pack(fill="x")

        bg_nav = COLORS["bg_navbar_mid"]
        self._marca_photo = para_photoimage(carregar_badge_marca_pil(30), master=self.root)
        tk.Label(header.body, image=self._marca_photo, bg=bg_nav, bd=0).pack(side="left", pady=8)
        tk.Label(
            header.body, text="Wakfu Combat Sync", font=tk_font(11, "bold"), fg=COLORS["text_primary"], bg=bg_nav
        ).pack(side="left", padx=(9, 6))
        tk.Label(
            header.body, text="// COMPETITIVE", font=tk_font(7, "bold"), fg=COLORS["cyan"], bg=bg_nav
        ).pack(side="left", padx=(0, 8))
        PillBadge(
            header.body, text=f"v{APP_VERSION}", variant="cyan", font_size=7, pad_x=7, pad_y=1, outer_bg=bg_nav
        ).pack(side="left")

        self._header_dot = StatusPulseDot(header.body, size=15, state="idle", pulsing=False, outer_bg=bg_nav)
        self._header_dot.pack(side="right", padx=(8, 0))
        self._header_dot_tip = Tooltip(self._header_dot, "Aguardando login / monitoramento.")
        PillBadge(
            header.body, text=nome_temporada_atual(), variant="gold", font_size=7, pad_x=8, pad_y=1, outer_bg=bg_nav
        ).pack(side="right")

        self.banner_update = tk.Frame(self.root, bg="#062730", padx=12, pady=5)
        self.lbl_update = tk.Label(
            self.banner_update, text="", font=tk_font(8, "bold"), fg=COLORS["cyan"], bg="#062730", anchor="w"
        )
        self.lbl_update.pack(side="left", fill="x", expand=True)
        RankedButton(
            self.banner_update,
            text="Baixar Atualização",
            variant="primary",
            height=26,
            font_size=8,
            pad_x=10,
            outer_bg="#062730",
            command=self._abrir_link_atualizacao,
        ).pack(side="right", padx=(8, 0))

        self.container = tk.Frame(self.root, bg=COLORS["bg_canvas"], padx=12, pady=10)
        self.container.pack(fill="both", expand=True)

    def _mostrar_tela_login(self):
        construir_tela_login(self)

    def _mostrar_tela_conectado(self):
        construir_tela_conectado(self)

    # ------------------------------------------------------------------
    # IPC e Atualizações
    # ------------------------------------------------------------------

    def _iniciar_escuta_instancia(self):
        if not self.ipc_socket:
            return

        def _escutar():
            while not self._encerrando:
                try:
                    conn, _ = self.ipc_socket.accept()
                except OSError:
                    break
                with conn:
                    try:
                        comando = conn.recv(64).strip()
                    except OSError:
                        comando = b""
                    if comando == b"SHOW":
                        self._agendar_ui(self._ativar_instancia_existente)

        threading.Thread(target=_escutar, daemon=True).start()

    def _trazer_janela_para_frente(self):
        if self._encerrando:
            return
        self.root.deiconify()
        self.root.state("normal")
        self.root.lift()
        self.root.attributes("-topmost", True)
        self.root.focus_force()
        if os.name == "nt":
            try:
                hwnd = ctypes.windll.user32.GetParent(self.root.winfo_id()) or self.root.winfo_id()
                ctypes.windll.user32.ShowWindow(hwnd, 9)
                ctypes.windll.user32.SetForegroundWindow(hwnd)
            except Exception:
                pass
        self._agendar_ui(lambda: self.root.attributes("-topmost", False), delay_ms=250)

    def _ativar_instancia_existente(self):
        self._trazer_janela_para_frente()
        if self._aviso_instancia_aberto:
            return
        self._aviso_instancia_aberto = True
        try:
            messagebox.showinfo(
                "Wakfu Combat Sync",
                "Já existe uma instância do Wakfu Combat Sync aberta.",
                parent=self.root,
            )
        finally:
            self._aviso_instancia_aberto = False

    def _checar_atualizacoes_em_segundo_plano(self):
        def _worker():
            info = verificar_atualizacao_github()
            if info:
                self._agendar_ui(lambda i=info: self._exibir_aviso_atualizacao(i))

        threading.Thread(target=_worker, daemon=True).start()

    def _exibir_aviso_atualizacao(self, info: dict):
        self._info_atualizacao = info
        texto = f"🆕 Nova versão v{info['versao']} disponível!"
        if info.get("resumo"):
            texto += f" — {info['resumo']}"
        self.lbl_update.config(text=texto)
        self.banner_update.pack(fill="x", before=self.container)
        if self.tray_icon:
            try:
                self.tray_icon.notify(
                    f"Versão v{info['versao']} disponível. Abra o painel para baixar.",
                    "Wakfu Combat Sync — Atualização",
                )
            except Exception:
                pass

    def _abrir_link_atualizacao(self):
        if self._info_atualizacao and self._info_atualizacao.get("url"):
            webbrowser.open(self._info_atualizacao["url"])

    # ------------------------------------------------------------------
    # Autenticação & Cadastro (workers em thread)
    # ------------------------------------------------------------------

    def _acao_login(self):
        if self._login_em_andamento:
            return
        email = self.entry_email.get().strip()
        senha = self.entry_senha.get()
        if not email or not senha:
            messagebox.showwarning("Aviso", "Preencha e-mail e senha.", parent=self.root)
            return

        self._login_em_andamento = True
        if hasattr(self, "btn_login") and self.btn_login.winfo_exists():
            self.btn_login.configurar_estado("disabled")
            self.btn_login.configurar_texto("⏳ Conectando...")

        def _worker():
            try:
                ok, msg = self.client.login(email, senha)
            except Exception as exc:
                ok, msg = False, f"Falha ao conectar: {exc}"
            self._agendar_ui(lambda: self._finalizar_login(ok, msg))

        threading.Thread(target=_worker, daemon=True).start()

    def _finalizar_login(self, ok: bool, msg: str):
        self._login_em_andamento = False
        if hasattr(self, "btn_login") and self.btn_login.winfo_exists():
            self.btn_login.configurar_estado("normal")
            self.btn_login.configurar_texto("🔐 Conectar e Iniciar Sync")
        if ok:
            self._mostrar_tela_conectado()
            if self.caminho_log:
                self._iniciar_monitoramento()
            else:
                self._procurar_log_em_segundo_plano(iniciar_ao_encontrar=True)
        else:
            messagebox.showerror("Erro no Login", msg, parent=self.root)

    def _acao_buscar_personagens_cadastro(self):
        if self._busca_ankama_em_andamento:
            return
        ankama_tag = self.entry_cadastro_ankama.get().strip()
        if not ankama_tag or "#" not in ankama_tag:
            messagebox.showwarning("Conta Ankama", "Informe a tag no formato Nome#1234.", parent=self.root)
            return

        self._busca_ankama_em_andamento = True
        if hasattr(self, "btn_buscar_ankama") and self.btn_buscar_ankama.winfo_exists():
            self.btn_buscar_ankama.configurar_estado("disabled")
            self.btn_buscar_ankama.configurar_texto("⏳ Consultando Ankama...")
        if hasattr(self, "label_cadastro_busca") and self.label_cadastro_busca.winfo_exists():
            self.label_cadastro_busca.config(
                text="Consultando o perfil público da Ankama...", fg=COLORS["text_secondary"]
            )

        def _worker():
            try:
                ok, msg, personagens = self.client.buscar_personagens_ankama(ankama_tag, servidor_padrao())
            except Exception as exc:
                ok, msg, personagens = False, f"Falha na consulta: {exc}", []
            self._agendar_ui(lambda: self._finalizar_busca_ankama(ok, msg, personagens))

        threading.Thread(target=_worker, daemon=True).start()

    def _finalizar_busca_ankama(self, ok: bool, msg: str, personagens: list[dict]):
        self._busca_ankama_em_andamento = False
        if hasattr(self, "btn_buscar_ankama") and self.btn_buscar_ankama.winfo_exists():
            self.btn_buscar_ankama.configurar_estado("normal")
            self.btn_buscar_ankama.configurar_texto("🔎 Buscar personagens na Ankama")
        self.personagens_cadastro = personagens if ok else []
        if not hasattr(self, "label_cadastro_busca") or not self.label_cadastro_busca.winfo_exists():
            return
        if ok:
            texto = f"{msg}\n{', '.join(p['nome'] for p in personagens)}"
            cor = COLORS["cyan"]
        else:
            texto = f"{msg}\nVocê ainda pode criar a conta sem personagens vinculados."
            cor = COLORS["warn_text"]
        self.label_cadastro_busca.config(text=texto, fg=cor)

    def _acao_cadastro(self):
        if self._cadastro_em_andamento:
            return
        nickname = self.entry_cadastro_nickname.get().strip()
        email = self.entry_cadastro_email.get().strip()
        senha = self.entry_cadastro_senha.get()
        ankama_tag = self.entry_cadastro_ankama.get().strip()
        srv = servidor_padrao()
        personagens_snapshot = list(self.personagens_cadastro)

        if not nickname or not email or not senha or not ankama_tag:
            messagebox.showwarning("Cadastro", "Preencha nickname, Conta Ankama, e-mail e senha.", parent=self.root)
            return
        if len(nickname) < MIN_NICKNAME_LEN:
            messagebox.showwarning("Cadastro", f"O nickname deve ter pelo menos {MIN_NICKNAME_LEN} caracteres.", parent=self.root)
            return
        if "#" not in ankama_tag:
            messagebox.showwarning("Cadastro", "Informe uma Conta Ankama válida no formato Conta#1234.", parent=self.root)
            return
        if len(senha) < 6:
            messagebox.showwarning("Cadastro", "A senha deve ter pelo menos 6 caracteres.", parent=self.root)
            return

        self._cadastro_em_andamento = True
        if hasattr(self, "btn_criar_conta") and self.btn_criar_conta.winfo_exists():
            self.btn_criar_conta.configurar_estado("disabled")
            self.btn_criar_conta.configurar_texto("⏳ Verificando e criando conta...")

        def _worker():
            try:
                ok, msg = self.client.registrar_conta(email, senha, nickname, srv, ankama_tag, personagens_snapshot)
            except Exception as exc:
                ok, msg = False, f"Falha ao criar conta: {exc}"
            self._agendar_ui(lambda: self._finalizar_cadastro(ok, msg, email))

        threading.Thread(target=_worker, daemon=True).start()

    def _finalizar_cadastro(self, ok: bool, msg: str, email: str):
        self._cadastro_em_andamento = False
        if hasattr(self, "btn_criar_conta") and self.btn_criar_conta.winfo_exists():
            self.btn_criar_conta.configurar_estado("normal")
            self.btn_criar_conta.configurar_texto("🚀 Criar Conta e Conectar")
        if not ok:
            messagebox.showerror("Não foi possível criar a conta", msg, parent=self.root)
            return
        if self.client.obter_sessao():
            self._mostrar_tela_conectado()
            if self.caminho_log:
                self._iniciar_monitoramento()
            else:
                self._procurar_log_em_segundo_plano(iniciar_ao_encontrar=True)
            self._atualizar_labels_status(msg)
            return
        messagebox.showinfo("Cadastro criado", msg, parent=self.root)
        self._mostrar_tela_login()
        if hasattr(self, "entry_email") and self.entry_email.winfo_exists():
            self.entry_email.insert(0, email)

    # ------------------------------------------------------------------
    # Sincronização de Log, Sessão, Personagens & Resumo
    # ------------------------------------------------------------------

    def _procurar_log_em_segundo_plano(self, *, iniciar_ao_encontrar: bool = True):
        if self._busca_log_em_andamento or self._encerrando:
            return
        self._busca_log_em_andamento = True

        def _worker():
            try:
                encontrado = localizar_log_wakfu() or ""
            except Exception:
                encontrado = ""
            self._agendar_ui(lambda f=encontrado: self._finalizar_busca_log(f, iniciar_ao_encontrar))

        threading.Thread(target=_worker, daemon=True).start()

    def _finalizar_busca_log(self, log_encontrado: str, iniciar_ao_encontrar: bool):
        self._busca_log_em_andamento = False
        if self._encerrando:
            return
        if log_encontrado:
            mudou = log_encontrado != self.caminho_log
            self.caminho_log = log_encontrado
            salvar_caminho_log(log_encontrado)
            if hasattr(self, "lbl_log") and self.lbl_log.winfo_exists():
                self.lbl_log.config(text=f"Log: ...{self.caminho_log[-60:]}")
            if (iniciar_ao_encontrar or self.client.obter_sessao()) and (mudou or self.watcher is None):
                self._iniciar_monitoramento()
        elif not self.caminho_log and self.client.obter_sessao():
            self._status_watcher = STATUS_LOG_AUSENTE
            atualizar_label_estado_jogo(self)

    def _renovar_sessao_em_segundo_plano(self):
        def _worker():
            try:
                self.client.renovar_token()
            except Exception:
                return
            nome_char = nome_personagem_principal(self.client.obter_sessao() or {})
            if nome_char:
                self._agendar_ui(lambda n=nome_char: self._carregar_resumo_em_segundo_plano(n))

        threading.Thread(target=_worker, daemon=True).start()

    def _agendar_sync_personagens_diaria(self):
        sessao = self.client.obter_sessao() or {}
        if sessao.get("ankama_tag") and self.client.precisa_sincronizar_personagens_hoje():
            self._iniciar_sync_personagens(automatica=True)

    def _iniciar_sync_personagens(self, automatica: bool = False):
        if self._sync_personagens_em_andamento:
            return
        self._sync_personagens_em_andamento = True
        if hasattr(self, "btn_sync_personagens") and self.btn_sync_personagens.winfo_exists():
            self.btn_sync_personagens.configurar_estado("disabled")
            self.btn_sync_personagens.configurar_texto("⏳ Sincronizando...")

        def _worker():
            try:
                res = self.client.sincronizar_personagens_ankama(forcar=not automatica)
            except Exception as exc:
                res = False, f"Falha inesperada na sincronização: {exc}", 0
            self._agendar_ui(lambda r=res: self._finalizar_sync_personagens(*r))

        threading.Thread(target=_worker, daemon=True).start()

    def _finalizar_sync_personagens(self, ok: bool, msg: str, quantidade: int):
        self._sync_personagens_em_andamento = False
        if hasattr(self, "btn_sync_personagens") and self.btn_sync_personagens.winfo_exists():
            self.btn_sync_personagens.configurar_estado("normal")
            self.btn_sync_personagens.configurar_texto("🔄 Atualizar Ankama")
        if ok:
            self._mostrar_tela_conectado()
            self._atualizar_labels_status(f"Personagens sincronizados ({quantidade} encontrado(s)).")
        else:
            self._atualizar_labels_status(msg)

    def _selecionar_personagem_ativo(self, nome_personagem: str):
        if not self.client.definir_personagem_ativo(nome_personagem):
            return
        self._resumo_perfil = {}
        self._mostrar_tela_conectado()

    def _carregar_resumo_em_segundo_plano(self, nome_personagem: str, *, forcar_refresh: bool = False):
        self._resumo_request_id += 1
        req_id = self._resumo_request_id

        def _worker():
            try:
                resumo = self.client.obter_resumo_perfil_agente(
                    nome_personagem,
                    forcar_refresh=forcar_refresh,
                    limite_partidas=20,
                    apenas_rankeadas=True,
                )
            except TypeError:
                resumo = self.client.obter_resumo_perfil_agente(nome_personagem)
            except Exception:
                return
            self._agendar_ui(lambda r=resumo, rid=req_id: aplicar_resumo_na_ui(self, r, request_id=rid))

        threading.Thread(target=_worker, daemon=True).start()

    # ------------------------------------------------------------------
    # Watcher, Status e Ações da Barra Inferior
    # ------------------------------------------------------------------

    def _iniciar_monitoramento(self):
        self._watcher_geracao += 1
        geracao = self._watcher_geracao
        if self.watcher:
            self.watcher.parar()
            self.watcher = None
        if not self.caminho_log:
            self._status_watcher = STATUS_LOG_AUSENTE
            atualizar_label_estado_jogo(self)
            return

        self.watcher = WakfuLogWatcher(
            self.caminho_log,
            self._ao_detectar_combate,
            ao_mudar_estado_jogo=lambda ativo, g=geracao: self._ao_mudar_estado_wakfu(ativo, g),
            aguardar_wakfu_aberto=True,
            ao_mudar_status_watcher=lambda status, info, g=geracao: self._ao_mudar_status_watcher(status, info, g),
            ao_mudar_contexto_jogo=lambda ctx, g=geracao: self._ao_mudar_contexto_jogo(ctx, g),
        )
        self.watcher_thread = threading.Thread(target=self.watcher.iniciar, daemon=True)
        self.watcher_thread.start()

    def _ao_mudar_estado_wakfu(self, ativo: bool, geracao: int):
        def _aplicar():
            if geracao != self._watcher_geracao:
                return
            self._wakfu_detectado = ativo
            if not ativo and self._status_watcher in (STATUS_MONITORANDO, STATUS_FINALIZANDO_COMBATE):
                self._status_watcher = STATUS_STANDBY
            elif ativo and self._status_watcher == STATUS_STANDBY and self.caminho_log:
                self._status_watcher = STATUS_MONITORANDO
            atualizar_label_estado_jogo(self)

        self._agendar_ui(_aplicar)

    def _ao_mudar_status_watcher(self, status: str, info: dict, geracao: int):
        def _aplicar():
            if geracao != self._watcher_geracao:
                return
            self._status_watcher = status
            if isinstance(info, dict):
                self._wakfu_detectado = bool(info.get("jogo_ativo", self._wakfu_detectado))
                ctx = info.get("contexto")
                if isinstance(ctx, dict):
                    self._contexto_jogo = dict(ctx)
            atualizar_label_estado_jogo(self)
            atualizar_pill_contexto(self)

        self._agendar_ui(_aplicar)

    def _ao_mudar_contexto_jogo(self, contexto: dict, geracao: int):
        def _aplicar():
            if geracao != self._watcher_geracao:
                return
            if isinstance(contexto, dict):
                self._contexto_jogo = dict(contexto)
                atualizar_pill_contexto(self)

        self._agendar_ui(_aplicar)

    def _ao_detectar_combate(self, linhas_combate: list):
        contexto_log = self.watcher.obter_estado_contexto() if self.watcher else dict(self._contexto_jogo)
        try:
            if hasattr(self.client, "enviar_combate_bruto_com_metadados"):
                status, msg, categoria, meta = self.client.enviar_combate_bruto_com_metadados(linhas_combate)
            elif hasattr(self.client, "enviar_combate_bruto_detalhado"):
                status, msg, categoria = self.client.enviar_combate_bruto_detalhado(linhas_combate)
                meta = {}
            else:
                status, msg = self.client.enviar_combate_bruto(linhas_combate)
                categoria, meta = "pvm_ranked", {}

            self.toasts.mostrar_resultado_combate(status, msg, categoria, meta=meta, contexto_log=contexto_log)

            def _atualizar_ui():
                if status == "ok":
                    total_lote = max(1, int((meta or {}).get("total_lote") or 1))
                    if categoria == "pvp":
                        self.partidas_pvp += total_lote
                    elif categoria in ("common", "unranked"):
                        self.partidas_sem_ranking += total_lote
                    else:
                        self.partidas_rankeadas += total_lote
                    if categoria in ("pvm_ranked", "ranked"):
                        nome_char = nome_personagem_principal(self.client.obter_sessao() or {})
                        if nome_char:
                            self._carregar_resumo_em_segundo_plano(nome_char, forcar_refresh=True)
                self._atualizar_labels_status(msg)

            self._agendar_ui(_atualizar_ui)
        except Exception as exc:
            self.toasts.mostrar("Falha ao processar combate", str(exc), tipo="error", kicker="Erro Local")
            self._agendar_ui(lambda m=f"Erro no envio: {exc}": self._atualizar_labels_status(m))

    def _atualizar_labels_status(self, msg: str):
        if hasattr(self, "lbl_status") and self.lbl_status.winfo_exists():
            self.lbl_status.config(text=f"Último evento: {msg}")
        self._atualizar_status_operacional()

    def _refresh_status_periodico(self):
        self._status_after_id = None
        if self._encerrando:
            return
        if not self.caminho_log or not os.path.isfile(self.caminho_log):
            self._procurar_log_em_segundo_plano(iniciar_ao_encontrar=True)
        self._atualizar_status_operacional()
        if hasattr(self, "lbl_status") and self.lbl_status.winfo_exists():
            self._status_after_id = self._agendar_ui(self._refresh_status_periodico, delay_ms=10000)

    def _atualizar_status_operacional(self):
        status = self.client.obter_status_operacional()
        pendentes = int(status.get("pendentes", 0))
        falhas_fila = int(status.get("falhas_fila", 0))
        corrompidos = int(status.get("corrompidos_fila", 0))
        hashes = self.client.contar_hashes_sincronizados(apenas_conta_ativa=True)

        if hasattr(self, "lbl_contador") and self.lbl_contador.winfo_exists():
            self.lbl_contador.config(text=self._formatar_texto_contador(pendentes))
        if hasattr(self, "lbl_operacional") and self.lbl_operacional.winfo_exists():
            self.lbl_operacional.config(
                text=(
                    f"Fila: {pendentes} pend. / {falhas_fila} falhas / {corrompidos} corr. | "
                    f"Hashes locais: {hashes} | Falhas hoje: {status.get('falhas_sincronizacao_hoje', 0)} | "
                    f"Latência: {status.get('latencia_ingestao_ms_media', 0)} ms"
                )
            )
        ultima = status.get("ultima_sincronizacao")
        texto_ultima = (
            f"{ultima.get('timestamp', 'sem horário')} ({ultima.get('outcome', 'desconhecido')})"
            if ultima
            else "ainda não registrada"
        )
        if hasattr(self, "lbl_ultima_sync") and self.lbl_ultima_sync.winfo_exists():
            self.lbl_ultima_sync.config(text=f"Última sync: {texto_ultima}")

    def _alternar_iniciar_windows(self):
        desejado = bool(self.var_iniciar_windows.get())
        ok, msg = definir_iniciar_com_windows(desejado)
        if not ok:
            self.var_iniciar_windows.set(not desejado)
            messagebox.showwarning("Inicialização com o Windows", msg, parent=self.root)

    def _alternar_toasts(self):
        habilitado = bool(self.var_toasts.get())
        self._toasts_habilitados = habilitado
        self._prefs_ui["toasts_habilitados"] = habilitado
        salvar_prefs_ui(self._prefs_ui)
        self.toasts.definir_habilitado(habilitado)

    def _alternar_toasts_bandeja(self):
        def _toggle():
            self.var_toasts.set(not self._toasts_habilitados)
            self._alternar_toasts()

        self._agendar_ui(_toggle)

    def _alternar_gaveta_tecnica(self):
        self._detalhes_tecnicos_abertos = not self._detalhes_tecnicos_abertos
        if not hasattr(self, "frame_gaveta_tecnica") or not self.frame_gaveta_tecnica.winfo_exists():
            return

        largura_atual = max(self.root.winfo_width(), 640)
        altura_atual = max(self.root.winfo_height(), 480)
        try:
            altura_max = max(560, int(self.root.winfo_screenheight()) - 64)
        except tk.TclError:
            altura_max = 900

        if self._detalhes_tecnicos_abertos:
            self.btn_toggle_tecnico.configurar_texto("▾ Detalhes")
            self.frame_gaveta_tecnica.pack(fill="x", pady=(7, 0))
            self.root.update_idletasks()
            extra = max(92, self.frame_gaveta_tecnica.body_req_height + 10)
            self._altura_extra_gaveta = extra
            self.root.geometry(f"{largura_atual}x{min(altura_max, altura_atual + extra)}")
        else:
            self.btn_toggle_tecnico.configurar_texto("▸ Detalhes")
            self.frame_gaveta_tecnica.pack_forget()
            extra = self._altura_extra_gaveta or 100
            self._altura_extra_gaveta = 0
            min_h = self._escalar_dimensao(690, 500)[1]
            self.root.geometry(f"{largura_atual}x{max(min_h, altura_atual - extra)}")

    def _selecionar_log_manual(self):
        caminho = filedialog.askopenfilename(
            title="Selecione o arquivo wakfu_chat.log",
            filetypes=[("Arquivo de Log", "*.log"), ("Todos os arquivos", "*.*")],
            parent=self.root,
        )
        if caminho:
            self.caminho_log = caminho
            salvar_caminho_log(caminho)
            self._iniciar_monitoramento()
            self._mostrar_tela_conectado()

    def _acao_reenviar_fila(self):
        if self._dreno_fila_em_andamento:
            return
        self._dreno_fila_em_andamento = True
        if hasattr(self, "btn_reenviar_fila") and self.btn_reenviar_fila.winfo_exists():
            self.btn_reenviar_fila.configurar_estado("disabled")
            self.btn_reenviar_fila.configurar_texto("⏳ Reenviando...")

        def _worker():
            try:
                res = self.client.processar_fila_offline(ignorar_backoff=True)
            except Exception as exc:
                self._agendar_ui(lambda e=exc: self._finalizar_reenvio_fila(None, str(e)))
                return
            self._agendar_ui(lambda r=res: self._finalizar_reenvio_fila(r, ""))

        threading.Thread(target=_worker, daemon=True).start()

    def _finalizar_reenvio_fila(self, resultado: dict | None, erro: str):
        self._dreno_fila_em_andamento = False
        if hasattr(self, "btn_reenviar_fila") and self.btn_reenviar_fila.winfo_exists():
            self.btn_reenviar_fila.configurar_estado("normal")
            self.btn_reenviar_fila.configurar_texto("🔁 Reenviar fila")
        if erro or resultado is None:
            self._atualizar_labels_status(f"Erro ao reenviar fila: {erro}")
            return
        processados = int(resultado.get("processados", 0))
        enviados = int(resultado.get("enviados", 0))
        falhas = int(resultado.get("falhas", 0))
        if processados == 0:
            self._atualizar_labels_status("Nenhum item pendente na fila offline.")
            return
        self._atualizar_labels_status(
            f"Fila reenviada: {enviados} enviado(s), {falhas} falha(s) de {processados}."
        )
        if enviados > 0:
            nome_char = nome_personagem_principal(self.client.obter_sessao() or {})
            if nome_char:
                self._carregar_resumo_em_segundo_plano(nome_char, forcar_refresh=True)

    def _acao_limpar_hashes(self):
        qtd = self.client.contar_hashes_sincronizados(apenas_conta_ativa=True)
        if qtd == 0:
            messagebox.showinfo(
                "Cache de Hashes", "Não há hashes locais salvos para a conta ativa.", parent=self.root
            )
            return
        confirmado = messagebox.askyesno(
            "Limpar cache local de hashes",
            f"Remover {qtd} registro(s) de partidas já sincronizadas do cache local?\n\n"
            "O servidor continua impedindo duplicidades reais. "
            "Use esta opção caso tenha ocorrido um reset de temporada.",
            parent=self.root,
        )
        if confirmado:
            removidos = self.client.limpar_cache_hashes(apenas_conta_ativa=True)
            self._atualizar_labels_status(f"Cache local limpo ({removidos} hash(es) removido(s)).")

    def _acao_testar_toast(self):
        if not self._toasts_habilitados:
            self._atualizar_labels_status("Ative 'Notificações pós-luta' para testar os avisos flutuantes.")
            return
        self.toasts.mostrar_resultado_combate(
            "ok",
            "OK",
            "pvm_ranked",
            meta={
                "dungeon_name": "Calabouço (Teste Visual)",
                "stasis_level": self._contexto_jogo.get("estase") or 4,
                "nivel_modulado": self._contexto_jogo.get("nivel_modulado") or 110,
                "venceu": True,
            },
            contexto_log=self._contexto_jogo,
        )

    def _exportar_diagnostico(self):
        destino = filedialog.asksaveasfilename(
            title="Salvar diagnóstico",
            defaultextension=".zip",
            filetypes=[("Arquivo ZIP", "*.zip")],
            parent=self.root,
        )
        if not destino:
            return
        ok, resultado = self.client.exportar_diagnostico(destino)
        if ok:
            messagebox.showinfo("Diagnóstico exportado", f"Arquivo salvo em:\n{resultado}", parent=self.root)
        else:
            messagebox.showerror("Falha no diagnóstico", resultado, parent=self.root)

    def _acao_sair(self):
        self._cancelar_timer_status()
        self._watcher_geracao += 1
        if self.watcher:
            self.watcher.parar()
            self.watcher = None
        self.toasts.fechar_todos()
        self.partidas_rankeadas = 0
        self.partidas_sem_ranking = 0
        self.partidas_pvp = 0
        self._contexto_jogo = {}
        self._resumo_perfil = {}
        self._wakfu_detectado = False
        self._status_watcher = STATUS_LOG_AUSENTE if not self.caminho_log else STATUS_STANDBY
        self._atualizar_icone_bandeja("idle")
        self.client.sair()
        self._mostrar_tela_login()

    # ------------------------------------------------------------------
    # Bandeja e Encerramento
    # ------------------------------------------------------------------

    def _atualizar_icone_bandeja(self, estado_tray: str):
        if self.tray_icon is None or estado_tray == self._tray_estado_atual:
            return
        self._tray_estado_atual = estado_tray
        try:
            self.tray_icon.icon = criar_icone_bandeja(estado_tray)
        except Exception:
            pass

    def _iniciar_bandeja(self):
        menu = pystray.Menu(
            pystray.MenuItem("Abrir Painel", self._restaurar_janela, default=True),
            pystray.MenuItem(
                "Notificações pós-luta",
                self._alternar_toasts_bandeja,
                checked=lambda _item: bool(self._toasts_habilitados),
            ),
            pystray.MenuItem("Encerrar Sync", self._encerrar_tudo),
        )
        self._tray_estado_atual = "idle"
        self.tray_icon = pystray.Icon(
            "WakfuSync",
            criar_icone_bandeja("idle"),
            f"Wakfu Combat Sync v{APP_VERSION}",
            menu,
        )
        threading.Thread(target=self.tray_icon.run, daemon=True).start()

    def minimizar_para_bandeja(self):
        self.root.withdraw()

    def _restaurar_janela(self):
        self._agendar_ui(self._trazer_janela_para_frente)

    def _encerrar_tudo(self):
        if self._encerrando:
            return
        self._encerrando = True
        self._cancelar_timer_status()
        self._watcher_geracao += 1
        if self.ipc_socket:
            try:
                self.ipc_socket.close()
            except OSError:
                pass
            self.ipc_socket = None
        if self.watcher:
            self.watcher.parar()
            self.watcher = None
        try:
            self.toasts.fechar_todos()
        except Exception:
            pass
        if self.tray_icon:
            try:
                self.tray_icon.stop()
            except Exception:
                pass
            self.tray_icon = None
        try:
            self.client.close()
        except Exception:
            pass

        def _destruir_root():
            try:
                self.root.quit()
                self.root.destroy()
            except (RuntimeError, tk.TclError):
                pass

        try:
            self.root.after(0, _destruir_root)
        except (RuntimeError, tk.TclError):
            pass

    def executar(self):
        self.root.mainloop()


if __name__ == "__main__":
    ipc_socket = tentar_iniciar_servidor_instancia()
    if ipc_socket is None:
        if not notificar_instancia_existente():
            exibir_aviso_instancia_unica()
        sys.exit(0)

    app = WakfuCompanionApp(ipc_socket=ipc_socket, iniciar_minimizado="--minimized" in sys.argv)
    app.executar()
