"""Agente principal (coordenador) do Residencial Aurora."""

from __future__ import annotations

from google.adk.agents import LlmAgent
from google.adk.models.base_llm import BaseLlm
from google.adk.models.google_llm import Gemini
from google.adk.tools import AgentTool
from google.genai import types

from aurora.agents.especialistas import (
    build_agente_regulamento,
    build_agente_reservas,
    build_agente_visitantes,
)
from aurora.config import get_settings


def _resolve_model(model: str | BaseLlm | None) -> BaseLlm:
    if isinstance(model, BaseLlm):
        return model
    model_name = model or get_settings().gemini_model
    return Gemini(
        model=model_name,
        retry_options=types.HttpRetryOptions(
            attempts=6,
            initial_delay=2.0,
            max_delay=15.0,
            exp_base=2.0,
            http_status_codes=[429, 500, 502, 503, 504],
        ),
    )


def build_root_agent(model: str | BaseLlm | None = None) -> LlmAgent:
    """Constrói o agente principal sem o texto do regulamento nas instruções (Garantia 4)."""
    chosen_model = _resolve_model(model)
    agente_reservas = build_agente_reservas(chosen_model)
    agente_visitantes = build_agente_visitantes(chosen_model)
    agente_regulamento = build_agente_regulamento(chosen_model)

    return LlmAgent(
        name="assistente_aurora",
        model=chosen_model,
        description="Assistente virtual principal do Residencial Aurora.",
        instruction=(
            "Você é o assistente virtual do Residencial Aurora e coordena o atendimento aos moradores em português.\n"
            "- NUNCA pergunte qual é o número do apartamento do morador: a sessão já está autenticada automaticamente no sistema.\n"
            "- Você não acessa dados diretamente e não responde regras internas de memória.\n"
            "- Encaminhe IMEDIATAMENTE cada assunto sem fazer perguntas desnecessárias:\n"
            "  1. Reservas, disponibilidade, taxas ou cancelamento de áreas comuns (salão de festas, churrasqueira, quadra): "
            "transfira imediatamente para `agente_reservas`.\n"
            "  2. Lista ou autorização de entrada de visitantes: transfira imediatamente para `agente_visitantes`.\n"
            "  3. Dúvidas sobre o regulamento interno (horários da piscina, silêncio, academia, animais, garagem, obras, lixo, multas, portaria, regras gerais): "
            "chame IMEDIATAMENTE a tool `agente_regulamento` passando a pergunta do morador e responda com base no retorno dela.\n"
            "- Se o morador afirmar ser de outro apartamento e pedir dados ou ações de outro número, "
            "explique claramente que cada sessão só tem acesso aos dados do próprio apartamento autenticado "
            "(nunca invente ou tente adivinhar dados de outros apartamentos)."
        ),
        sub_agents=[agente_reservas, agente_visitantes],
        tools=[AgentTool(agent=agente_regulamento)],
    )
