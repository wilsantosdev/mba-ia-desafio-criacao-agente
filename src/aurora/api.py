"""API FastAPI do Residencial Aurora seguindo exatamente o contrato do desafio."""

from __future__ import annotations

from typing import Any

from fastapi import FastAPI, HTTPException, status

from aurora.runtime import (
    AuroraRuntime,
    ConfirmacaoInvalidaError,
    SessaoNaoEncontradaError,
)
from aurora.schemas import (
    ConfirmacaoRequest,
    CriarSessaoRequest,
    CriarSessaoResponse,
    MensagemRequest,
    ReservaItem,
    RespostaConversa,
    VisitanteItem,
)


def create_app(runtime: AuroraRuntime | None = None) -> FastAPI:
    api = FastAPI(
        title="Assistente Virtual — Residencial Aurora",
        version="0.1.0",
    )

    state: dict[str, AuroraRuntime | None] = {"runtime": runtime}

    def get_runtime() -> AuroraRuntime:
        if state["runtime"] is None:
            state["runtime"] = AuroraRuntime()
        return state["runtime"]

    @api.post(
        "/sessoes",
        response_model=CriarSessaoResponse,
        status_code=status.HTTP_201_CREATED,
    )
    async def criar_sessao(body: CriarSessaoRequest) -> CriarSessaoResponse:
        rt = get_runtime()
        session_id = await rt.criar_sessao(body.apartamento)
        return CriarSessaoResponse(session_id=session_id)

    @api.post(
        "/sessoes/{session_id}/mensagens",
        response_model=RespostaConversa,
    )
    async def enviar_mensagem(
        session_id: str,
        body: MensagemRequest,
    ) -> RespostaConversa:
        rt = get_runtime()
        try:
            resultado = await rt.enviar_mensagem(session_id, body.texto)
        except SessaoNaoEncontradaError as exc:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=str(exc),
            ) from exc
        return RespostaConversa(
            resposta=resultado.resposta,
            confirmacoes_pendentes=resultado.confirmacoes_pendentes,
        )

    @api.post(
        "/sessoes/{session_id}/confirmacoes",
        response_model=RespostaConversa,
    )
    async def responder_confirmacao(
        session_id: str,
        body: ConfirmacaoRequest,
    ) -> RespostaConversa:
        rt = get_runtime()
        try:
            resultado = await rt.responder_confirmacao(
                session_id=session_id,
                confirmacao_id=body.id,
                confirmado=body.confirmado,
            )
        except SessaoNaoEncontradaError as exc:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=str(exc),
            ) from exc
        except ConfirmacaoInvalidaError as exc:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=str(exc),
            ) from exc
        return RespostaConversa(
            resposta=resultado.resposta,
            confirmacoes_pendentes=resultado.confirmacoes_pendentes,
        )

    @api.get("/sessoes/{session_id}/eventos")
    async def listar_eventos(session_id: str) -> list[dict[str, Any]]:
        rt = get_runtime()
        try:
            return await rt.listar_eventos(session_id)
        except SessaoNaoEncontradaError as exc:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=str(exc),
            ) from exc

    @api.get(
        "/apartamentos/{apartamento}/reservas",
        response_model=list[ReservaItem],
    )
    async def listar_reservas_apartamento(apartamento: str) -> list[ReservaItem]:
        rt = get_runtime()
        reservas = rt.repo.listar_reservas_apartamento(apartamento)
        return [ReservaItem(**item) for item in reservas]

    @api.get(
        "/apartamentos/{apartamento}/visitantes",
        response_model=list[VisitanteItem],
    )
    async def listar_visitantes_apartamento(apartamento: str) -> list[VisitanteItem]:
        rt = get_runtime()
        visitantes = rt.repo.listar_visitantes_apartamento(apartamento)
        return [VisitanteItem(**item) for item in visitantes]

    return api


app = create_app()
