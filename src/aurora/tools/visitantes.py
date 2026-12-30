"""Tools do especialista de visitantes (Garantias 1 e 2)."""

from __future__ import annotations

from typing import Any

from google.adk.tools import ToolContext

from aurora.config import get_settings
from aurora.db import CondominioRepository, DadosInvalidosError, validar_data_iso


def _get_repo() -> CondominioRepository:
    settings = get_settings()
    repo = CondominioRepository(
        db_path=settings.condominio_db_path,
        dados_dir=settings.dados_dir,
    )
    repo.garantir_inicializado()
    return repo


def _apartamento_da_sessao(tool_context: ToolContext) -> str:
    """Garantia 2: o apartamento vem exclusivamente do state imutável da sessão."""
    apartamento = tool_context.state.get("apartamento")
    if not apartamento or not isinstance(apartamento, str):
        raise RuntimeError("Sessão sem apartamento autenticado no state.")
    return apartamento


def listar_meus_visitantes(tool_context: ToolContext) -> dict[str, Any]:
    """Lista os visitantes autorizados para o apartamento autenticado nesta sessão."""
    apartamento = _apartamento_da_sessao(tool_context)
    repo = _get_repo()
    visitantes = repo.listar_visitantes_apartamento(apartamento)
    return {
        "apartamento": apartamento,
        "visitantes": visitantes,
    }


def autorizar_visitante(
    nome: str,
    data: str,
    tool_context: ToolContext,
) -> dict[str, Any]:
    """Autoriza a entrada de um visitante para o apartamento autenticado nesta sessão.

    Garantia 1: liberar acesso exige SEMPRE confirmação explícita via sistema (request_confirmation).
    Garantia 2: o apartamento vem exclusivamente de tool_context.state['apartamento'].
    """
    apartamento = _apartamento_da_sessao(tool_context)
    repo = _get_repo()

    nome_limpo = " ".join(nome.split()).strip()
    if not nome_limpo:
        return {"status": "erro", "mensagem": "Informe o nome completo do visitante."}

    try:
        data_iso = validar_data_iso(data)
    except DadosInvalidosError as exc:
        return {"status": "erro", "mensagem": str(exc)}

    # Garantia 1: liberação de acesso sempre exige confirmação pelo sistema
    confirmacao = tool_context.tool_confirmation
    if not confirmacao:
        tool_context.request_confirmation(
            hint=f"Confirmar liberação de entrada para {nome_limpo} no dia {data_iso}?",
            payload={
                "acao": "autorizar_visitante",
                "detalhes": {
                    "nome": nome_limpo,
                    "data": data_iso,
                },
            },
        )
        return {
            "status": "aguardando_confirmacao",
            "nome": nome_limpo,
            "data": data_iso,
            "mensagem": "Autorização de visitante pendente de confirmação explícita pelo sistema.",
        }

    if not confirmacao.confirmed:
        return {
            "status": "rejeitada",
            "nome": nome_limpo,
            "data": data_iso,
            "mensagem": "Autorização de visitante não confirmada; nenhum acesso foi liberado.",
        }

    try:
        visitante = repo.autorizar_visitante(
            apartamento=apartamento,
            nome=nome_limpo,
            data_str=data_iso,
            confirmation_id=tool_context.function_call_id,
        )
    except DadosInvalidosError as exc:
        return {"status": "erro", "mensagem": str(exc)}

    return {
        "status": "autorizado",
        "visitante": visitante,
        "mensagem": f"Entrada de {visitante['nome']} autorizada para {visitante['data']}.",
    }
