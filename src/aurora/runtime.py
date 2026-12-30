"""Runtime do Google ADK com persistência em SQLite e retomada de confirmações."""

from __future__ import annotations

import sqlite3
import uuid
from dataclasses import dataclass
from typing import Any

from google.adk.apps.app import App, ResumabilityConfig
from google.adk.events import Event
from google.adk.runners import Runner
from google.adk.sessions.session import Session
from google.adk.sessions.sqlite_session_service import SqliteSessionService
from google.genai import types

from aurora.agents.root import build_root_agent
from aurora.config import Settings, get_settings
from aurora.confirmacoes import (
    REQUEST_CONFIRMATION_CALL_NAME,
    extrair_confirmacoes_pendentes,
)
from aurora.db import CondominioRepository


class SessaoNaoEncontradaError(Exception):
    """Levantada quando session_id não existe na persistência."""


class ConfirmacaoInvalidaError(Exception):
    """Levantada quando o id não corresponde a uma confirmação pendente nesta sessão."""


@dataclass(frozen=True)
class ResultadoTurno:
    resposta: str
    confirmacoes_pendentes: list[dict[str, Any]]


def _extrair_texto_final(eventos_turno: list[Event]) -> str:
    """Extrai o texto de resposta do assistente gerado neste turno (vazio se pausado)."""
    ultimo_texto = ""
    for event in eventos_turno:
        if event.author == "user" or not event.content or not event.content.parts:
            continue
        partes_texto = [
            part.text.strip()
            for part in event.content.parts
            if part.text and not getattr(part, "thought", False)
        ]
        if partes_texto:
            ultimo_texto = "\n".join(partes_texto)
    return ultimo_texto


class AuroraRuntime:
    """Encapsula Runner, App resumível, SqliteSessionService e CondominioRepository."""

    def __init__(
        self,
        settings: Settings | None = None,
        root_agent: Any | None = None,
    ) -> None:
        self.settings = settings or get_settings()
        self.settings.storage_dir.mkdir(parents=True, exist_ok=True)

        self.repo = CondominioRepository(
            db_path=self.settings.condominio_db_path,
            dados_dir=self.settings.dados_dir,
        )
        self.repo.garantir_inicializado()

        # Garante WAL + busy_timeout no SQLite de sessões para suportar aprovações concorrentes
        self._preparar_sqlite_sessoes()

        self.session_service = SqliteSessionService(
            db_path=str(self.settings.sessoes_db_path)
        )
        self.root_agent = root_agent or build_root_agent(self.settings.gemini_model)
        self.app = App(
            name=self.settings.app_name,
            root_agent=self.root_agent,
            resumability_config=ResumabilityConfig(is_resumable=True),
        )
        self.runner = Runner(
            app=self.app,
            session_service=self.session_service,
        )

    def _preparar_sqlite_sessoes(self) -> None:
        conn = sqlite3.connect(str(self.settings.sessoes_db_path), timeout=10.0)
        try:
            conn.execute("PRAGMA journal_mode=WAL;")
            conn.execute("PRAGMA busy_timeout=5000;")
        finally:
            conn.close()

    async def criar_sessao(self, apartamento: str) -> str:
        """Cria sessão vinculada imutavelmente a um único apartamento (Garantia 2)."""
        session_id = str(uuid.uuid4())
        await self.session_service.create_session(
            app_name=self.settings.app_name,
            user_id=session_id,
            session_id=session_id,
            state={"apartamento": str(apartamento).strip()},
        )
        return session_id

    async def obter_sessao(self, session_id: str) -> Session:
        session = await self.session_service.get_session(
            app_name=self.settings.app_name,
            user_id=session_id,
            session_id=session_id,
        )
        if session is None:
            raise SessaoNaoEncontradaError(f"Sessão '{session_id}' não encontrada.")
        return session

    async def enviar_mensagem(self, session_id: str, texto: str) -> ResultadoTurno:
        await self.obter_sessao(session_id)

        user_message = types.Content(
            role="user",
            parts=[types.Part(text=texto)],
        )
        eventos_turno: list[Event] = []
        async for event in self.runner.run_async(
            user_id=session_id,
            session_id=session_id,
            new_message=user_message,
        ):
            eventos_turno.append(event)

        sessao_atualizada = await self.obter_sessao(session_id)
        pendentes = [
            c.to_public_dict()
            for c in extrair_confirmacoes_pendentes(sessao_atualizada.events)
        ]
        return ResultadoTurno(
            resposta=_extrair_texto_final(eventos_turno),
            confirmacoes_pendentes=pendentes,
        )

    async def responder_confirmacao(
        self,
        session_id: str,
        confirmacao_id: str,
        confirmado: bool,
    ) -> ResultadoTurno:
        """Valida pendência e retoma o especialista exato que pediu confirmação (Garantia 1)."""
        session = await self.obter_sessao(session_id)
        pendentes = extrair_confirmacoes_pendentes(session.events)
        alvo = next((item for item in pendentes if item.id == confirmacao_id), None)
        if alvo is None:
            raise ConfirmacaoInvalidaError(
                f"Não existe confirmação pendente com id '{confirmacao_id}' nesta sessão."
            )

        decision_message = types.Content(
            role="user",
            parts=[
                types.Part(
                    function_response=types.FunctionResponse(
                        id=confirmacao_id,
                        name=REQUEST_CONFIRMATION_CALL_NAME,
                        response={"confirmed": bool(confirmado)},
                    )
                )
            ],
        )

        eventos_turno: list[Event] = []
        async for event in self.runner.run_async(
            user_id=session_id,
            session_id=session_id,
            new_message=decision_message,
        ):
            eventos_turno.append(event)

        sessao_atualizada = await self.obter_sessao(session_id)
        restantes = [
            c.to_public_dict()
            for c in extrair_confirmacoes_pendentes(sessao_atualizada.events)
        ]
        return ResultadoTurno(
            resposta=_extrair_texto_final(eventos_turno),
            confirmacoes_pendentes=restantes,
        )

    async def listar_eventos(self, session_id: str) -> list[dict[str, Any]]:
        session = await self.obter_sessao(session_id)
        return [
            event.model_dump(mode="json", exclude_none=True)
            for event in session.events
        ]
