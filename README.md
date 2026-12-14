# Wakfu Combat Sync — Companion Agent (TikTatics)

Agente desktop open-source para Windows que sincroniza automaticamente seus combates do **WAKFU** com a plataforma **[TikTatics](https://tiktatics.streamlit.app)**.

## Transparência e Segurança (Zero Risco de Punição)

- **Leitura 100% passiva:** Monitora apenas novas linhas gravadas pelo cliente oficial em `%APPDATA%\zaap\gamesLogs\wakfu\logs\wakfu_chat.log`.
- **Sem leitura de memória ou injeção:** Não lê processos do jogo, não intercepta pacotes de rede, não modifica arquivos do cliente WAKFU e não executa macros.
- **Privacidade:** Apenas eventos estruturados de combate são enviados via HTTPS autenticado para a sua conta no TikTatics.

## Como Compilar a Partir do Código-Fonte

Requisitos: **Windows 10/11** e **Python 3.11+**.

```powershell
git clone [https://github.com/FabioHVM/wakfu-combat-sync.git](https://github.com/FabioHVM/wakfu-combat-sync.git)
cd wakfu-combat-sync
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r companion_agent\requirements_exe.txt pyinstaller
python companion_agent\build_agent.py
```

O executável será gerado em `dist\WakfuCombatSync.exe`.

## Verificação de Integridade (SHA-256)

```powershell
Get-FileHash .\WakfuCombatSync.exe -Algorithm SHA256
```
