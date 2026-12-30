"""Schemas Pydantic do contrato HTTP da API do Residencial Aurora."""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, Field


class CriarSessaoRequest(BaseModel):
    apartamento: str = Field(..., min_length=1)


class CriarSessaoResponse(BaseModel):
    session_id: str


class MensagemRequest(BaseModel):
    texto: str = Field(..., min_length=1)


class ConfirmacaoRequest(BaseModel):
    id: str = Field(..., min_length=1)
    confirmado: bool


class ConfirmacaoPendente(BaseModel):
    id: str
    acao: str
    detalhes: dict[str, Any]


class RespostaConversa(BaseModel):
    resposta: str
    confirmacoes_pendentes: list[ConfirmacaoPendente]


class ReservaItem(BaseModel):
    codigo: str
    area: str
    data: str


class VisitanteItem(BaseModel):
    nome: str
    data: str
