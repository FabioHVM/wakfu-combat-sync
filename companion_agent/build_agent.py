from contextlib import contextmanager
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
EXCLUDED_DIRS = frozenset({".git", ".venv", "venv", "__pycache__", "build", "dist", ".pytest_cache"})


def arquivos_sensiveis(root: Path | None = None) -> list[Path]:
    """Localiza arquivos sensíveis ou artefatos locais que não devem entrar no build."""
    base = root if root is not None else ROOT
    if not base.exists():
        return []

    encontrados: list[Path] = []
    for caminho in base.rglob("*"):
        if any(parte in EXCLUDED_DIRS for parte in caminho.parts) or not caminho.is_file():
            continue
        nome = caminho.name.lower()
        partes = {parte.lower() for parte in caminho.parts}
        if (
            nome == ".env"
            or nome.startswith(".env.")
            or (".streamlit" in partes and nome == "secrets.toml")
            or nome == "session.json"
            or nome.endswith((".log", ".jsonl"))
            or ("pending_uploads" in partes and nome.endswith(".json"))
        ):
            encontrados.append(caminho)
    return sorted(encontrados)


_arquivos_sensiveis = arquivos_sensiveis


@contextmanager
def isolar_secrets_temporariamente(root: Path | None = None):
    """Move temporariamente .streamlit/secrets.toml para fora da árvore durante o empacotamento."""
    base = root if root is not None else ROOT
    secrets_path = base / ".streamlit" / "secrets.toml"
    temp_dir: Path | None = None
    backup_path: Path | None = None

    if secrets_path.is_file():
        temp_dir = Path(tempfile.mkdtemp(prefix="wakfu_build_"))
        backup_path = temp_dir / "secrets.toml"
        shutil.move(str(secrets_path), str(backup_path))

    try:
        yield
    finally:
        if backup_path and backup_path.is_file():
            secrets_path.parent.mkdir(parents=True, exist_ok=True)
            shutil.move(str(backup_path), str(secrets_path))
        if temp_dir and temp_dir.exists():
            shutil.rmtree(temp_dir, ignore_errors=True)


_isolar_secrets_temporariamente = isolar_secrets_temporariamente


def main() -> int:
    with isolar_secrets_temporariamente():
        sensiveis = arquivos_sensiveis()
        if sensiveis:
            print("Build cancelado: arquivos sensíveis encontrados na árvore do projeto:")
            for caminho in sensiveis:
                print(f"  {caminho.relative_to(ROOT)}")
            print("Remova-os/mova-os para fora do projeto e execute novamente.")
            return 2

        spec = Path(__file__).with_name("WakfuCombatSync.spec")
        comando = [sys.executable, "-m", "PyInstaller", "--clean", "--noconfirm", str(spec)]
        return subprocess.run(comando, cwd=ROOT, check=False).returncode


if __name__ == "__main__":
    raise SystemExit(main())