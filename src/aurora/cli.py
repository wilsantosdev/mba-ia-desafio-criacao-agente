"""Comandos CLI do Residencial Aurora (aurora-restaurar e aurora-api)."""

from __future__ import annotations

import uvicorn

from aurora.config import get_settings
from aurora.db import CondominioRepository


def restaurar_tudo() -> None:
    """Restaura reservas/visitantes aos dados iniciais e limpa sessões persistidas."""
    settings = get_settings()
    settings.storage_dir.mkdir(parents=True, exist_ok=True)

    # Remove sessões antigas para estado inicial completamente limpo
    for sufixo in ("", "-wal", "-shm"):
        arq = settings.sessoes_db_path.with_name(settings.sessoes_db_path.name + sufixo)
        if arq.exists():
            arq.unlink()

    repo = CondominioRepository(
        db_path=settings.condominio_db_path,
        dados_dir=settings.dados_dir,
    )
    repo.restaurar_dados_iniciais()


def run_restaurar() -> None:
    restaurar_tudo()
    settings = get_settings()
    print(f"Dados restaurados com sucesso em {settings.condominio_db_path}")


def run_api() -> None:
    settings = get_settings()
    repo = CondominioRepository(
        db_path=settings.condominio_db_path,
        dados_dir=settings.dados_dir,
    )
    repo.garantir_inicializado()
    uvicorn.run("aurora.api:app", host="0.0.0.0", port=8000)
