"""Extração determinística de confirmações pendentes a partir dos eventos do ADK (Garantia 1)."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from google.adk.events import Event

REQUEST_CONFIRMATION_CALL_NAME = "adk_request_confirmation"


@dataclass(frozen=True)
class ConfirmacaoPendenteInfo:
    id: str
    acao: str
    detalhes: dict[str, Any]
    invocation_id: str | None = None

    def to_public_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "acao": self.acao,
            "detalhes": self.detalhes,
        }


def _extrair_acao_e_detalhes(args: dict[str, Any]) -> tuple[str, dict[str, Any]]:
    tool_conf = args.get("toolConfirmation") or args.get("tool_confirmation") or {}
    original_fc = args.get("originalFunctionCall") or args.get("original_function_call") or {}

    payload = tool_conf.get("payload") if isinstance(tool_conf, dict) else {}
    if not isinstance(payload, dict):
        payload = {}

    acao = str(
        payload.get("acao")
        or (original_fc.get("name") if isinstance(original_fc, dict) else None)
        or "confirmacao"
    )

    detalhes_raw = payload.get("detalhes")
    if isinstance(detalhes_raw, dict):
        detalhes = dict(detalhes_raw)
    elif isinstance(original_fc, dict) and isinstance(original_fc.get("args"), dict):
        detalhes = dict(original_fc["args"])
    else:
        detalhes = {}

    return acao, detalhes


def extrair_confirmacoes_pendentes(events: list[Event]) -> list[ConfirmacaoPendenteInfo]:
    """Deriva as confirmações ainda pendentes a partir do histórico persistido da sessão.

    Uma confirmação está pendente se existe um FunctionCall `adk_request_confirmation`
    sem um FunctionResponse correspondente (mesmo `id`) nos eventos da sessão.
    """
    respondidas: set[str] = set()
    pendentes_ordenadas: list[ConfirmacaoPendenteInfo] = []

    for event in events:
        for fr in event.get_function_responses():
            if fr.name == REQUEST_CONFIRMATION_CALL_NAME and fr.id:
                respondidas.add(fr.id)

    for event in events:
        for fc in event.get_function_calls():
            if fc.name != REQUEST_CONFIRMATION_CALL_NAME or not fc.id:
                continue
            if fc.id in respondidas:
                continue
            args = fc.args if isinstance(fc.args, dict) else {}
            acao, detalhes = _extrair_acao_e_detalhes(args)
            pendentes_ordenadas.append(
                ConfirmacaoPendenteInfo(
                    id=fc.id,
                    acao=acao,
                    detalhes=detalhes,
                    invocation_id=event.invocation_id,
                )
            )

    return pendentes_ordenadas
