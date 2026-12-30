"""Tools de consulta sob demanda ao regulamento interno (Garantia 4)."""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Any

from aurora.config import get_settings
from aurora.regulamento import RegulamentoIndex


@lru_cache(maxsize=4)
def _get_index(path_str: str) -> RegulamentoIndex:
    return RegulamentoIndex(Path(path_str))


def _index() -> RegulamentoIndex:
    settings = get_settings()
    return _get_index(str(settings.dados_dir / "regulamento.md"))


def listar_capitulos_regulamento() -> dict[str, Any]:
    """Lista apenas os números e títulos dos capítulos do regulamento interno."""
    return {"capitulos": _index().listar_capitulos()}


def ler_capitulo_regulamento(capitulo: str) -> dict[str, Any]:
    """Lê apenas o texto de um único capítulo específico do regulamento (ex.: 'IV' ou 'Piscina')."""
    encontrado = _index().ler_capitulo(capitulo)
    if encontrado is None:
        return {
            "status": "nao_encontrado",
            "mensagem": f"Capítulo '{capitulo}' não encontrado. Use listar_capitulos_regulamento para ver os títulos disponíveis.",
        }
    return encontrado


def buscar_no_regulamento(consulta: str) -> dict[str, Any]:
    """Busca apenas os artigos mais relevantes para uma dúvida específica do regulamento."""
    artigos = _index().buscar_artigos(consulta, limite=4)
    return {"artigos": artigos}
