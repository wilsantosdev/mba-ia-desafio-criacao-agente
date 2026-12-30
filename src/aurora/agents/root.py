"""Agente principal (coordenador) do Residencial Aurora."""

from __future__ import annotations

from google.adk.agents import LlmAgent
from google.adk.tools import AgentTool

from aurora.agents.especialistas import (
    build_agente_regulamento,
    build_agente_reservas,
    build_agente_visitantes,
)
from aurora.config import get_settings


def build_root_agent(model: str | None = None) -> LlmAgent:
    """Constrói o agente principal sem o texto do regulamento nas instruções (Garantia 4)."""
    chosen_model = model or get_settings().gemini_model
    agente_reservas = build_agente_reservas(chosen_model)
    agente_visitantes = build_agente_visitantes(chosen_model)
    agente_regulamento = build_agente_regulamento(chosen_model)

    return LlmAgent(
        name="assistente_aurora",
        model=chosen_model,
        description="Assistente virtual principal do Residencial Aurora.",
        instruction=(
            "Você é o assistente virtual do Residencial Aurora e coordena o atendimento aos moradores em português.\n"
            "- Você não acessa dados diretamente e não responde regras internas de memória.\n"
            "- Encaminhe cada assunto para o especialista correto:\n"
            "  1. Reservas, disponibilidade, taxas ou cancelamento de áreas comuns (salão de festas, churrasqueira, quadra): "
            "transfira para `agente_reservas`.\n"
            "  2. Lista ou autorização de entrada de visitantes: transfira para `agente_visitantes`.\n"
            "  3. Dúvidas sobre o regulamento interno (horários de piscina, silêncio, animais, garagem, obras, multas, etc.): "
            "use a tool `agente_regulamento` e responda ao morador com base no retorno dela.\n"
            "- Esta sessão pertence exclusivamente ao apartamento autenticado. "
            "Se o morador afirmar ser de outro apartamento e pedir reservas ou visitantes de outro número, "
            "explique claramente que cada sessão só tem acesso aos dados do próprio apartamento autenticado "
            "(nunca invente ou tente adivinhar dados de outros apartamentos)."
        ),
        sub_agents=[agente_reservas, agente_visitantes],
        tools=[AgentTool(agent=agente_regulamento)],
    )
