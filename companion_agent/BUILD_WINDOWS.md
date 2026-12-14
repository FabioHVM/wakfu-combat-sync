# Build Windows do Companion Agent

Execute em Windows com Python instalado, a partir desta pasta:

```powershell
python -m pip install -r requirements_exe.txt
python build_agent.py
```

O script aborta se encontrar `.env`, `.streamlit/secrets.toml`, `session.json`, arquivos `.log`/`.jsonl` ou payloads da fila offline dentro do projeto. O arquivo `.spec` inclui somente o agente e o ícone de bandeja necessários. O executável one-file, sem console, será criado em `../dist/WakfuCombatSync.exe`.

Antes de publicar em GitHub Releases, gere e registre o SHA-256 do binário:

```powershell
Get-FileHash ..\dist\WakfuCombatSync.exe -Algorithm SHA256
```

Publique o valor da coluna `Hash` junto ao artefato para que os testadores possam verificar a integridade do download.