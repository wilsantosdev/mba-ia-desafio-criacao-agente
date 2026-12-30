"""Configurações centrais do assistente do Residencial Aurora."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv

APP_NAME = "residencial_aurora"


def _discover_project_root() -> Path:
    env_root = os.getenv("AURORA_PROJECT_ROOT")
    if env_root:
        return Path(env_root).resolve()

    current = Path(__file__).resolve()
    for parent in current.parents:
        if (parent / "dados").is_dir() and (parent / "pyproject.toml").is_file():
            return parent
    return Path.cwd().resolve()


@dataclass(frozen=True)
class Settings:
    project_root: Path
    dados_dir: Path
    storage_dir: Path
    condominio_db_path: Path
    sessoes_db_path: Path
    gemini_model: str
    app_name: str = APP_NAME


def get_settings() -> Settings:
    project_root = _discover_project_root()
    load_dotenv(project_root / ".env", override=False)

    dados_dir = Path(os.getenv("AURORA_DADOS_DIR", str(project_root / "dados"))).resolve()
    storage_dir = Path(os.getenv("AURORA_STORAGE_DIR", str(project_root / "storage"))).resolve()
    condominio_db_path = storage_dir / "condominio.db"
    sessoes_db_path = storage_dir / "sessoes.db"
    gemini_model = os.getenv("GEMINI_MODEL", "gemini-3.5-flash-lite").strip() or "gemini-3.5-flash-lite"

    return Settings(
        project_root=project_root,
        dados_dir=dados_dir,
        storage_dir=storage_dir,
        condominio_db_path=condominio_db_path,
        sessoes_db_path=sessoes_db_path,
        gemini_model=gemini_model,
    )
