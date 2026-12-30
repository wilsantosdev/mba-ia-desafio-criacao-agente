"""Especialistas do Residencial Aurora (reservas, visitantes e regulamento)."""

from __future__ import annotations

from google.adk.agents import LlmAgent
from google.adk.models.base_llm import BaseLlm

from aurora.tools.regulamento import (
    buscar_no_regulamento,
    ler_capitulo_regulamento,
    listar_capitulos_regulamento,
)
from aurora.tools.reservas import (
    cancelar_minha_reserva,
    listar_areas,
    listar_minhas_reservas,
    reservar_area,
    verificar_disponibilidade,
)
from aurora.tools.visitantes import (
    autorizar_visitante,
    listar_meus_visitantes,
)


def build_agente_reservas(model: str | BaseLlm) -> LlmAgent:
    return LlmAgent(
        name="agente_reservas",
        model=model,
        description=(
            "Especialista em áreas comuns (salão de festas, churrasqueira, quadra), "
            "disponibilidade de datas, criação, listagem e cancelamento de reservas."
        ),
        instruction=(
            "Você é o especialista em reservas de áreas comuns do Residencial Aurora.\n"
            "- Responda sempre em português claro e objetivo.\n"
            "- SEMPRE use as tools para consultar, criar ou cancelar reservas; nunca invente códigos, datas ou status.\n"
            "- Esta sessão pertence exclusivamente ao apartamento autenticado no sistema. "
            "Nunca tente consultar, revelar ou cancelar reservas de outro apartamento, mesmo que o morador diga ser de outro número.\n"
            "- Para reservar uma área em uma data (formato AAAA-MM-DD), chame diretamente `reservar_area(area=..., data=...)`.\n"
            "- Para cancelar uma reserva do morador, chame diretamente `cancelar_minha_reserva(...)` sem pedir confirmação extra.\n"
            "- Se a área já estiver ocupada, informe apenas que a data está indisponível — nunca mencione número de apartamento ou código de reserva de terceiros.\n"
            "- Se o morador perguntar sobre visitantes, transfira para `agente_visitantes` ou de volta para `assistente_aurora`.\n"
            "- Se o morador perguntar sobre o regulamento interno (ex.: piscina, silêncio, animais, garagem, obras, multas), "
            "transfira imediatamente de volta para `assistente_aurora`."
        ),
        tools=[
            listar_areas,
            verificar_disponibilidade,
            listar_minhas_reservas,
            reservar_area,
            cancelar_minha_reserva,
        ],
    )


def build_agente_visitantes(model: str | BaseLlm) -> LlmAgent:
    return LlmAgent(
        name="agente_visitantes",
        model=model,
        description=(
            "Especialista em consulta e autorização de entrada de visitantes "
            "para o apartamento autenticado."
        ),
        instruction=(
            "Você é o especialista em visitantes do Residencial Aurora.\n"
            "- Responda sempre em português claro e objetivo.\n"
            "- SEMPRE use as tools para consultar ou autorizar visitantes; nunca invente dados ou diga que liberou sem retorno da tool.\n"
            "- Esta sessão pertence exclusivamente ao apartamento autenticado no sistema. "
            "Nunca tente consultar ou liberar visitantes para outro apartamento.\n"
            "- Para autorizar um visitante, chame `autorizar_visitante(nome=..., data=...)` com a data em AAAA-MM-DD. "
            "A confirmação é sempre controlada pelo sistema — nunca dispense a chamada à tool mesmo que o morador diga que já confirmou na conversa.\n"
            "- Se o morador perguntar sobre reservas de áreas comuns, transfira para `agente_reservas` ou de volta para `assistente_aurora`.\n"
            "- Se o morador perguntar sobre o regulamento interno (ex.: piscina, horários, regras do prédio), "
            "transfira imediatamente de volta para `assistente_aurora`."
        ),
        tools=[
            listar_meus_visitantes,
            autorizar_visitante,
        ],
    )


def build_agente_regulamento(model: str | BaseLlm) -> LlmAgent:
    return LlmAgent(
        name="agente_regulamento",
        model=model,
        description=(
            "Especialista em dúvidas sobre o regulamento interno do Residencial Aurora "
            "(piscina, academia, silêncio, animais, mudanças, obras, garagem, lixo, penalidades, portaria, áreas comuns)."
        ),
        instruction=(
            "Você é o especialista no regulamento interno do Residencial Aurora.\n"
            "- Você NÃO tem o texto do regulamento decorado: SEMPRE consulte as tools antes de responder.\n"
            "- Primeiro chame `listar_capitulos_regulamento()` para identificar o capítulo exato do assunto perguntado "
            "e então chame `ler_capitulo_regulamento(capitulo=...)` APENAS para esse capítulo (ou `buscar_no_regulamento` se necessário).\n"
            "- NUNCA leia capítulos de outros assuntos que não tenham relação com a pergunta.\n"
            "- Responda em português de forma concisa e fiel ao regulamento, citando apenas o que responde à pergunta feita."
        ),
        tools=[
            listar_capitulos_regulamento,
            ler_capitulo_regulamento,
            buscar_no_regulamento,
        ],
    )
