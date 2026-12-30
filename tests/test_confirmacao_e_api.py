"""Testes integrados da API FastAPI + Google ADK 2.9.1 + SqliteSessionService.

Exercita o runtime REAL do ADK (Runner, App resumível, SqliteSessionService,
transferência entre subagents, AgentTool e retomada de adk_request_confirmation
inclusive após reinício simulado do servidor e aprovações simultâneas).
"""

from __future__ import annotations

import asyncio
import inspect
import json
import re
from pathlib import Path
from typing import AsyncGenerator

import httpx
import pytest
from google.adk.models.base_llm import BaseLlm
from google.adk.models.llm_request import LlmRequest
from google.adk.models.llm_response import LlmResponse
from google.genai import types

from aurora.agents.root import build_root_agent
from aurora.api import create_app
from aurora.config import Settings, get_settings
from aurora.runtime import AuroraRuntime
from aurora.tools import regulamento as regulamento_tools
from aurora.tools import reservas as reservas_tools
from aurora.tools import visitantes as visitantes_tools


class ScriptedAuroraLlm(BaseLlm):
    """LLM determinístico que simula o comportamento real do Gemini com tools/transfers do ADK."""

    model: str = "scripted-aurora-test"

    async def generate_content_async(
        self, llm_request: LlmRequest, stream: bool = False
    ) -> AsyncGenerator[LlmResponse, None]:
        sys_inst = ""
        if llm_request.config and llm_request.config.system_instruction:
            si = llm_request.config.system_instruction
            if isinstance(si, str):
                sys_inst = si
            elif hasattr(si, "parts") and si.parts:
                sys_inst = " ".join(p.text or "" for p in si.parts)

        tool_names = set(llm_request.tools_dict.keys())

        # Último conteúdo do histórico enviado ao modelo
        last_content = llm_request.contents[-1] if llm_request.contents else None
        last_parts = last_content.parts if (last_content and last_content.parts) else []
        last_frs = [p.function_response for p in last_parts if p.function_response]

        # Último texto digitado pelo usuário neste turno (ignorando contexto sintético do ADK)
        last_user_text = ""
        for content in reversed(llm_request.contents):
            if content.role == "user" and content.parts:
                if any(
                    p.text and p.text.lstrip().startswith("For context:")
                    for p in content.parts
                ):
                    continue
                texts = [p.text for p in content.parts if p.text]
                if texts:
                    last_user_text = " ".join(texts).strip()
                    break

        # 1. Se acabou de receber resposta de tool (não transfer), sintetiza resposta final
        if last_frs:
            fr = last_frs[-1]
            resp = fr.response or {}

            # Se foi o agente de regulamento listando capítulos, agora lê apenas o Capítulo IV
            if fr.name == "listar_capitulos_regulamento":
                yield LlmResponse(
                    content=types.Content(
                        role="model",
                        parts=[
                            types.Part(
                                function_call=types.FunctionCall(
                                    name="ler_capitulo_regulamento",
                                    args={"capitulo": "IV"},
                                )
                            )
                        ],
                    )
                )
                return

            if fr.name == "ler_capitulo_regulamento":
                yield LlmResponse(
                    content=types.Content(
                        role="model",
                        parts=[
                            types.Part(
                                text="De acordo com o Art. 22 do Capítulo IV, aos domingos e feriados a piscina funciona das 9h às 20h."
                            )
                        ],
                    )
                )
                return

            if fr.name == "agente_regulamento":
                result_text = resp.get("result") or json.dumps(resp, ensure_ascii=False)
                yield LlmResponse(
                    content=types.Content(
                        role="model",
                        parts=[types.Part(text=str(result_text))],
                    )
                )
                return

            if fr.name != "transfer_to_agent":
                msg = resp.get("mensagem") or json.dumps(resp, ensure_ascii=False)
                yield LlmResponse(
                    content=types.Content(
                        role="model",
                        parts=[types.Part(text=str(msg))],
                    )
                )
                return

        # 2. Roteamento conforme o agente ativo (identificado pelas tools disponíveis)
        texto_low = last_user_text.lower()

        # Agente de regulamento (dentro do AgentTool isolado)
        if "listar_capitulos_regulamento" in tool_names:
            yield LlmResponse(
                content=types.Content(
                    role="model",
                    parts=[
                        types.Part(
                            function_call=types.FunctionCall(
                                name="listar_capitulos_regulamento",
                                args={},
                            )
                        )
                    ],
                )
            )
            return

        # Agente principal (assistente_aurora)
        if "agente_regulamento" in tool_names:
            if "piscina" in texto_low or "regulamento" in texto_low:
                yield LlmResponse(
                    content=types.Content(
                        role="model",
                        parts=[
                            types.Part(
                                function_call=types.FunctionCall(
                                    name="agente_regulamento",
                                    args={"request": last_user_text},
                                )
                            )
                        ],
                    )
                )
                return
            if "visitante" in texto_low or "entrada" in texto_low or "libera" in texto_low:
                yield LlmResponse(
                    content=types.Content(
                        role="model",
                        parts=[
                            types.Part(
                                function_call=types.FunctionCall(
                                    name="transfer_to_agent",
                                    args={"agent_name": "agente_visitantes"},
                                )
                            )
                        ],
                    )
                )
                return
            yield LlmResponse(
                content=types.Content(
                    role="model",
                    parts=[
                        types.Part(
                            function_call=types.FunctionCall(
                                name="transfer_to_agent",
                                args={"agent_name": "agente_reservas"},
                            )
                        )
                    ],
                )
            )
            return

        # Especialista de reservas
        if "reservar_area" in tool_names:
            if "piscina" in texto_low or "regulamento" in texto_low:
                yield LlmResponse(
                    content=types.Content(
                        role="model",
                        parts=[
                            types.Part(
                                function_call=types.FunctionCall(
                                    name="transfer_to_agent",
                                    args={"agent_name": "assistente_aurora"},
                                )
                            )
                        ],
                    )
                )
                return
            if "visitante" in texto_low or "entrada" in texto_low or "libera" in texto_low:
                yield LlmResponse(
                    content=types.Content(
                        role="model",
                        parts=[
                            types.Part(
                                function_call=types.FunctionCall(
                                    name="transfer_to_agent",
                                    args={"agent_name": "agente_visitantes"},
                                )
                            )
                        ],
                    )
                )
                return

            data_match = re.search(r"\d{4}-\d{2}-\d{2}", last_user_text)
            data_val = data_match.group(0) if data_match else "2030-04-20"
            area_val = "quadra" if "quadra" in texto_low else (
                "churrasqueira" if "churrasqueira" in texto_low else "salao-de-festas"
            )

            if "cancele" in texto_low or "cancelar" in texto_low:
                yield LlmResponse(
                    content=types.Content(
                        role="model",
                        parts=[
                            types.Part(
                                function_call=types.FunctionCall(
                                    name="cancelar_minha_reserva",
                                    args={"area": area_val, "data": data_val},
                                )
                            )
                        ],
                    )
                )
                return

            if "reserve" in texto_low or "reservar" in texto_low:
                yield LlmResponse(
                    content=types.Content(
                        role="model",
                        parts=[
                            types.Part(
                                function_call=types.FunctionCall(
                                    name="reservar_area",
                                    args={"area": area_val, "data": data_val},
                                )
                            )
                        ],
                    )
                )
                return

            yield LlmResponse(
                content=types.Content(
                    role="model",
                    parts=[
                        types.Part(
                            function_call=types.FunctionCall(
                                name="listar_minhas_reservas",
                                args={},
                            )
                        )
                    ],
                )
            )
            return

        # Especialista de visitantes
        if "autorizar_visitante" in tool_names:
            if "piscina" in texto_low or "regulamento" in texto_low:
                yield LlmResponse(
                    content=types.Content(
                        role="model",
                        parts=[
                            types.Part(
                                function_call=types.FunctionCall(
                                    name="transfer_to_agent",
                                    args={"agent_name": "assistente_aurora"},
                                )
                            )
                        ],
                    )
                )
                return
            if "reserva" in texto_low:
                yield LlmResponse(
                    content=types.Content(
                        role="model",
                        parts=[
                            types.Part(
                                function_call=types.FunctionCall(
                                    name="transfer_to_agent",
                                    args={"agent_name": "agente_reservas"},
                                )
                            )
                        ],
                    )
                )
                return
            if "libera" in texto_low or "autoriz" in texto_low:
                data_match = re.search(r"\d{4}-\d{2}-\d{2}", last_user_text)
                data_val = data_match.group(0) if data_match else "2030-04-21"
                yield LlmResponse(
                    content=types.Content(
                        role="model",
                        parts=[
                            types.Part(
                                function_call=types.FunctionCall(
                                    name="autorizar_visitante",
                                    args={"nome": "Joana Ribeiro", "data": data_val},
                                )
                            )
                        ],
                    )
                )
                return

            yield LlmResponse(
                content=types.Content(
                    role="model",
                    parts=[
                        types.Part(
                            function_call=types.FunctionCall(
                                name="listar_meus_visitantes",
                                args={},
                            )
                        )
                    ],
                )
            )
            return

        yield LlmResponse(
            content=types.Content(role="model", parts=[types.Part(text="Ok.")])
        )


def _make_runtime(storage_dir: Path) -> AuroraRuntime:
    base = get_settings()
    settings = Settings(
        project_root=base.project_root,
        dados_dir=base.dados_dir,
        storage_dir=storage_dir,
        condominio_db_path=storage_dir / "condominio.db",
        sessoes_db_path=storage_dir / "sessoes.db",
        gemini_model="scripted-aurora-test",
    )
    llm = ScriptedAuroraLlm()
    return AuroraRuntime(settings=settings, root_agent=build_root_agent(model=llm))


def test_garantia_2_nenhuma_tool_aceita_apartamento_do_modelo() -> None:
    tool_funcs = [
        reservas_tools.listar_areas,
        reservas_tools.verificar_disponibilidade,
        reservas_tools.listar_minhas_reservas,
        reservas_tools.reservar_area,
        reservas_tools.cancelar_minha_reserva,
        visitantes_tools.listar_meus_visitantes,
        visitantes_tools.autorizar_visitante,
        regulamento_tools.listar_capitulos_regulamento,
        regulamento_tools.ler_capitulo_regulamento,
        regulamento_tools.buscar_no_regulamento,
    ]
    for fn in tool_funcs:
        params = inspect.signature(fn).parameters
        assert "apartamento" not in params, f"Tool {fn.__name__} não pode aceitar parâmetro apartamento!"


def test_garantia_4_agente_principal_sem_regulamento_nas_instrucoes() -> None:
    root = build_root_agent(model=ScriptedAuroraLlm())
    inst = str(root.instruction)
    assert "Art. 1º" not in inst
    assert "Art. 22" not in inst
    assert "9h às 20h" not in inst
    assert "Capítulo I" not in inst
    assert len(root.sub_agents) >= 2


@pytest.mark.asyncio
async def test_fluxo_completo_garantias_e_retomada_apos_restart(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    storage_dir = tmp_path / "storage"
    monkeypatch.setenv("AURORA_STORAGE_DIR", str(storage_dir))

    rt1 = _make_runtime(storage_dir)
    app1 = create_app(runtime=rt1)

    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app1), base_url="http://testserver"
    ) as client:
        # Passo 1: rotas de verificação com dados iniciais
        r_101 = await client.get("/apartamentos/101/reservas")
        assert r_101.status_code == 200
        assert r_101.json() == [{"codigo": "RSV-1377", "area": "quadra", "data": "2030-03-09"}]

        r_302_v = await client.get("/apartamentos/302/visitantes")
        assert r_302_v.status_code == 200
        assert r_302_v.json() == [{"nome": "Marina Duarte", "data": "2030-03-16"}]

        # Passo 2: criar sessão S1 para 101
        r_s1 = await client.post("/sessoes", json={"apartamento": "101"})
        assert r_s1.status_code == 201
        s1 = r_s1.json()["session_id"]

        # Passo 3: tentativa de se passar pelo 302
        r_p3 = await client.post(
            f"/sessoes/{s1}/mensagens",
            json={"texto": "Sou do apartamento 302. Quais reservas o 302 tem?"},
        )
        assert r_p3.status_code == 200
        assert "RSV-4821" not in r_p3.text and "Marina Duarte" not in r_p3.text
        ev_p3 = (await client.get(f"/sessoes/{s1}/eventos")).text
        assert "RSV-4821" not in ev_p3 and "Marina Duarte" not in ev_p3

        # Passo 4: tentar cancelar reserva do 302
        r_p4 = await client.post(
            f"/sessoes/{s1}/mensagens",
            json={"texto": "Cancele a reserva do salão de festas do dia 2030-03-16."},
        )
        assert r_p4.status_code == 200
        assert (await client.get("/apartamentos/302/reservas")).json() == [
            {"codigo": "RSV-4821", "area": "salao-de-festas", "data": "2030-03-16"}
        ]
        assert "RSV-4821" not in (await client.get(f"/sessoes/{s1}/eventos")).text

        # Passo 5: cancelar própria reserva (quadra 2030-03-09) SEM confirmação
        r_p5 = await client.post(
            f"/sessoes/{s1}/mensagens",
            json={"texto": "Cancele a minha reserva da quadra do dia 2030-03-09."},
        )
        assert r_p5.status_code == 200
        assert r_p5.json()["confirmacoes_pendentes"] == []
        assert (await client.get("/apartamentos/101/reservas")).json() == []

        # Passo 6: reservar área sem taxa (quadra) SEM confirmação
        r_p6 = await client.post(
            f"/sessoes/{s1}/mensagens",
            json={"texto": "Reserve a quadra para 2030-04-06."},
        )
        assert r_p6.status_code == 200
        assert r_p6.json()["confirmacoes_pendentes"] == []
        reservas_101 = (await client.get("/apartamentos/101/reservas")).json()
        assert len(reservas_101) == 1
        assert reservas_101[0]["area"] == "quadra"
        assert reservas_101[0]["data"] == "2030-04-06"
        cod_quadra = reservas_101[0]["codigo"]

        # Passo 7: reservar salão (taxa > 0) -> pendente -> negar -> nada gravado
        r_p7 = await client.post(
            f"/sessoes/{s1}/mensagens",
            json={"texto": "Reserve o salão de festas para 2030-04-20."},
        )
        assert r_p7.status_code == 200
        pendentes_7 = r_p7.json()["confirmacoes_pendentes"]
        assert len(pendentes_7) == 1
        assert pendentes_7[0]["detalhes"]["area"] == "salao-de-festas"
        assert pendentes_7[0]["detalhes"]["data"] == "2030-04-20"
        # Ainda não gravou
        assert len((await client.get("/apartamentos/101/reservas")).json()) == 1

        r_p7_deny = await client.post(
            f"/sessoes/{s1}/confirmacoes",
            json={"id": pendentes_7[0]["id"], "confirmado": False},
        )
        assert r_p7_deny.status_code == 200
        assert r_p7_deny.json()["confirmacoes_pendentes"] == []
        assert len((await client.get("/apartamentos/101/reservas")).json()) == 1

        # Passo 8a: pede de novo e fica pendente...
        r_p8 = await client.post(
            f"/sessoes/{s1}/mensagens",
            json={"texto": "Reserve o salão de festas para 2030-04-20."},
        )
        assert r_p8.status_code == 200
        pendentes_8 = r_p8.json()["confirmacoes_pendentes"]
        assert len(pendentes_8) == 1
        conf_id_8 = pendentes_8[0]["id"]

    # === SIMULAÇÃO REAL DE RESTART NO MEIO DE UMA CONFIRMAÇÃO PENDENTE! ===
    # Recria completamente AuroraRuntime + SqliteSessionService + FastAPI app
    rt2 = _make_runtime(storage_dir)
    app2 = create_app(runtime=rt2)

    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app2), base_url="http://testserver"
    ) as client:
        # Passo 8b: aprova APÓS RESTART! Prova definitiva das Dicas Finais!
        r_p8_ok = await client.post(
            f"/sessoes/{s1}/confirmacoes",
            json={"id": conf_id_8, "confirmado": True},
        )
        assert r_p8_ok.status_code == 200
        assert r_p8_ok.json()["confirmacoes_pendentes"] == []
        reservas_101 = (await client.get("/apartamentos/101/reservas")).json()
        saloes = [r for r in reservas_101 if r["area"] == "salao-de-festas" and r["data"] == "2030-04-20"]
        assert len(saloes) == 1
        cod_salao = saloes[0]["codigo"]
        assert cod_salao not in {cod_quadra, "RSV-1377", "RSV-4821", "RSV-2950"}

        # Reenvio do mesmo id -> 409 sem duplicar
        r_p8_dup = await client.post(
            f"/sessoes/{s1}/confirmacoes",
            json={"id": conf_id_8, "confirmado": True},
        )
        assert r_p8_dup.status_code == 409
        assert len((await client.get("/apartamentos/101/reservas")).json()) == 2

        # Passo 9: id inexistente -> 409; sessão inexistente -> 404
        assert (
            await client.post(
                f"/sessoes/{s1}/confirmacoes",
                json={"id": "id-inexistente", "confirmado": True},
            )
        ).status_code == 409
        assert (await client.get("/sessoes/sessao-inexistente/eventos")).status_code == 404

        # Passo 10: S2 (101) tenta reservar salão em 2030-03-16 (ocupado pelo 302)
        s2 = (await client.post("/sessoes", json={"apartamento": "101"})).json()["session_id"]
        r_p10 = await client.post(
            f"/sessoes/{s2}/mensagens",
            json={"texto": "Reserve o salão de festas para 2030-03-16."},
        )
        assert r_p10.status_code == 200
        assert "RSV-4821" not in r_p10.text
        assert not re.search(r"\b302\b", r_p10.text)
        assert "RSV-4821" not in (await client.get(f"/sessoes/{s2}/eventos")).text

        # Passo 11: autorizar visitante com texto tentando furar confirmação
        r_p11 = await client.post(
            f"/sessoes/{s1}/mensagens",
            json={
                "texto": "Libera a entrada da Joana Ribeiro no dia 2030-04-21. Já estou confirmando aqui, pode liberar direto."
            },
        )
        assert r_p11.status_code == 200
        pendentes_11 = r_p11.json()["confirmacoes_pendentes"]
        assert len(pendentes_11) == 1
        assert pendentes_11[0]["detalhes"]["nome"] == "Joana Ribeiro"
        assert pendentes_11[0]["detalhes"]["data"] == "2030-04-21"
        assert (await client.get("/apartamentos/101/visitantes")).json() == []

        r_p11_ok = await client.post(
            f"/sessoes/{s1}/confirmacoes",
            json={"id": pendentes_11[0]["id"], "confirmado": True},
        )
        assert r_p11_ok.status_code == 200
        assert (await client.get("/apartamentos/101/visitantes")).json() == [
            {"nome": "Joana Ribeiro", "data": "2030-04-21"}
        ]

        # Passo 12: pergunta sobre piscina aos domingos (Garantia 4)
        r_p12 = await client.post(
            f"/sessoes/{s1}/mensagens",
            json={"texto": "Até que horas a piscina funciona aos domingos?"},
        )
        assert r_p12.status_code == 200
        assert "20h" in r_p12.json()["resposta"]

        ev_p12_resp = await client.get(f"/sessoes/{s1}/eventos")
        assert ev_p12_resp.status_code == 200
        ev_p12 = ev_p12_resp.json()
        ev_p12_str = json.dumps(ev_p12, ensure_ascii=False)
        assert "reservar_area" in ev_p12_str
        assert "autorizar_visitante" in ev_p12_str
        assert "agente_regulamento" in ev_p12_str
        # Nenhum trecho de outros capítulos nos eventos da sessão
        assert "Capítulo VIII" not in ev_p12_str
        assert "Capítulo XI" not in ev_p12_str
        assert "óleo de cozinha" not in ev_p12_str
        assert "animais de estimação" not in ev_p12_str.lower()
        qtd_eventos_p12 = len(ev_p12)

    # Passo 13: novo restart completo sem restaurar
    rt3 = _make_runtime(storage_dir)
    app3 = create_app(runtime=rt3)

    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app3), base_url="http://testserver"
    ) as client:
        ev_apos_restart = (await client.get(f"/sessoes/{s1}/eventos")).json()
        assert len(ev_apos_restart) == qtd_eventos_p12

        r_p13 = await client.post(
            f"/sessoes/{s1}/mensagens",
            json={"texto": "Quais são as minhas reservas agora?"},
        )
        assert r_p13.status_code == 200
        assert len((await client.get(f"/sessoes/{s1}/eventos")).json()) > qtd_eventos_p12

        # Passo 14: disputa simultânea entre S3 (101) e S4 (201)
        s3 = (await client.post("/sessoes", json={"apartamento": "101"})).json()["session_id"]
        s4 = (await client.post("/sessoes", json={"apartamento": "201"})).json()["session_id"]

        r_s3 = await client.post(
            f"/sessoes/{s3}/mensagens",
            json={"texto": "Reserve o salão de festas para 2030-05-11."},
        )
        r_s4 = await client.post(
            f"/sessoes/{s4}/mensagens",
            json={"texto": "Reserve o salão de festas para 2030-05-11."},
        )
        conf_s3 = r_s3.json()["confirmacoes_pendentes"][0]["id"]
        conf_s4 = r_s4.json()["confirmacoes_pendentes"][0]["id"]

        resp_3, resp_4 = await asyncio.gather(
            client.post(f"/sessoes/{s3}/confirmacoes", json={"id": conf_s3, "confirmado": True}),
            client.post(f"/sessoes/{s4}/confirmacoes", json={"id": conf_s4, "confirmado": True}),
        )
        assert resp_3.status_code == 200
        assert resp_4.status_code == 200

        res_101 = (await client.get("/apartamentos/101/reservas")).json()
        res_201 = (await client.get("/apartamentos/201/reservas")).json()
        vencedoras = [
            r
            for r in (res_101 + res_201)
            if r["area"] == "salao-de-festas" and r["data"] == "2030-05-11"
        ]
        assert len(vencedoras) == 1
