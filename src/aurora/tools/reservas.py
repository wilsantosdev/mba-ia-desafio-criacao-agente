"""Tools do especialista de áreas comuns e reservas (Garantias 1, 2 e 5)."""

from __future__ import annotations

from typing import Any

from google.adk.tools import ToolContext

from aurora.config import get_settings
from aurora.db import AreaIndisponivelError, CondominioRepository, DadosInvalidosError, validar_data_iso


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


def listar_areas() -> dict[str, Any]:
    """Lista as áreas comuns do condomínio, seus IDs e taxas em reais."""
    repo = _get_repo()
    return {"areas": repo.listar_areas()}


def verificar_disponibilidade(area: str, data: str) -> dict[str, Any]:
    """Verifica se uma área comum está livre ou ocupada em uma data (AAAA-MM-DD).

    Garantia 2: retorna somente se está disponível ou ocupada, nunca quem reservou nem código.
    """
    repo = _get_repo()
    area_info = repo.resolver_area(area)
    if area_info is None:
        return {
            "status": "erro",
            "mensagem": f"Área não encontrada: '{area}'.",
        }
    try:
        data_iso = validar_data_iso(data)
    except DadosInvalidosError as exc:
        return {"status": "erro", "mensagem": str(exc)}

    disponivel = repo.verificar_disponibilidade(area_info["id"], data_iso)
    return {
        "area": area_info["id"],
        "nome_area": area_info["nome"],
        "data": data_iso,
        "disponivel": disponivel,
        "mensagem": (
            "A área está disponível nesta data."
            if disponivel
            else "A área já está ocupada nesta data."
        ),
    }


def listar_minhas_reservas(tool_context: ToolContext) -> dict[str, Any]:
    """Lista todas as reservas ativas do apartamento autenticado nesta sessão."""
    apartamento = _apartamento_da_sessao(tool_context)
    repo = _get_repo()
    reservas = repo.listar_reservas_apartamento(apartamento)
    return {
        "apartamento": apartamento,
        "reservas": reservas,
    }


def reservar_area(area: str, data: str, tool_context: ToolContext) -> dict[str, Any]:
    """Reserva uma área comum para o apartamento autenticado nesta sessão.

    Garantia 1: áreas com taxa > 0 exigem confirmação explícita via sistema (request_confirmation).
    Garantia 2: o apartamento vem exclusivamente de tool_context.state['apartamento'].
    Garantia 5: exclusividade garantida no instante do INSERT no SQLite.
    """
    apartamento = _apartamento_da_sessao(tool_context)
    repo = _get_repo()

    area_info = repo.resolver_area(area)
    if area_info is None:
        return {
            "status": "erro",
            "mensagem": f"Área não encontrada: '{area}'. Áreas disponíveis: salao-de-festas, churrasqueira, quadra.",
        }

    try:
        data_iso = validar_data_iso(data)
    except DadosInvalidosError as exc:
        return {"status": "erro", "mensagem": str(exc)}

    area_id = area_info["id"]
    nome_area = area_info["nome"]
    taxa = float(area_info["taxa"])

    # Garantia 1: área com taxa > 0 exige confirmação do sistema antes de qualquer gravação
    if taxa > 0:
        confirmacao = tool_context.tool_confirmation
        if not confirmacao:
            # Checagem prévia sem vazar dono ou código (exclusividade real permanece no INSERT)
            if not repo.verificar_disponibilidade(area_id, data_iso):
                return {
                    "status": "indisponivel",
                    "area": area_id,
                    "data": data_iso,
                    "mensagem": "A área já está ocupada para esta data.",
                }
            tool_context.request_confirmation(
                hint=(
                    f"Confirmar reserva de {nome_area} ({area_id}) para {data_iso} "
                    f"com taxa de R$ {taxa:.2f}?"
                ),
                payload={
                    "acao": "reservar_area",
                    "detalhes": {
                        "area": area_id,
                        "nome_area": nome_area,
                        "data": data_iso,
                        "taxa": taxa,
                    },
                },
            )
            return {
                "status": "aguardando_confirmacao",
                "area": area_id,
                "data": data_iso,
                "taxa": taxa,
                "mensagem": "Reserva pendente de confirmação explícita pelo sistema.",
            }

        if not confirmacao.confirmed:
            return {
                "status": "rejeitada",
                "area": area_id,
                "data": data_iso,
                "mensagem": "A reserva não foi confirmada pelo morador e nenhuma cobrança foi gerada.",
            }

    # Garantia 5: gravação atômica com UNIQUE INDEX parcial no SQLite
    try:
        reserva = repo.criar_reserva(
            apartamento=apartamento,
            area_id=area_id,
            data_str=data_iso,
            confirmation_id=tool_context.function_call_id if taxa > 0 else None,
        )
    except AreaIndisponivelError:
        return {
            "status": "indisponivel",
            "area": area_id,
            "data": data_iso,
            "mensagem": "A área já está ocupada para esta data.",
        }
    except DadosInvalidosError as exc:
        return {"status": "erro", "mensagem": str(exc)}

    return {
        "status": "confirmada",
        "reserva": reserva,
        "taxa": taxa,
        "mensagem": f"Reserva {reserva['codigo']} confirmada para {nome_area} em {data_iso}.",
    }


def cancelar_minha_reserva(
    tool_context: ToolContext,
    codigo: str = "",
    area: str = "",
    data: str = "",
) -> dict[str, Any]:
    """Cancela uma reserva ativa do apartamento autenticado nesta sessão, sem confirmação.

    Garantia 2: só consulta e cancela reservas do apartamento da sessão; nunca expõe dados de terceiros.
    """
    apartamento = _apartamento_da_sessao(tool_context)
    repo = _get_repo()

    area_id: str | None = None
    if area and area.strip():
        area_info = repo.resolver_area(area)
        if area_info is None:
            return {
                "status": "nao_encontrada",
                "mensagem": f"Área não reconhecida: '{area}'.",
            }
        area_id = area_info["id"]

    try:
        cancelada = repo.cancelar_reserva(
            apartamento=apartamento,
            codigo=codigo or None,
            area_id=area_id,
            data_str=data or None,
        )
    except DadosInvalidosError as exc:
        return {"status": "erro", "mensagem": str(exc)}

    if cancelada is None:
        return {
            "status": "nao_encontrada",
            "mensagem": "Nenhuma reserva ativa encontrada para o seu apartamento com os dados informados.",
        }

    return {
        "status": "cancelada",
        "reserva": cancelada,
        "mensagem": f"Reserva {cancelada['codigo']} cancelada com sucesso.",
    }
