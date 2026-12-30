# Residencial Aurora — Assistente Virtual (Google ADK)

Assistente virtual do condomínio **Residencial Aurora** construído com **Google ADK (`2.9.1`)**, **FastAPI** e **SQLite**, projetado sob o princípio: *o modelo conduz a conversa, o código decide o que é permitido*.

---

## Arquitetura

O assistente segue uma arquitetura multiagente composta por **1 agente principal** e **3 especialistas**, exposta por uma API FastAPI em `http://localhost:8000` com persistência em dois bancos SQLite locais (`storage/condominio.db` e `storage/sessoes.db`), mantendo o diretório `dados/` intacto como fonte inicial somente leitura.

| Agente | Arquivo | Forma de acionamento | Responsabilidade | Por quê |
| :--- | :--- | :--- | :--- | :--- |
| **`assistente_aurora`** | `src/aurora/agents/root.py` | Agente principal (`root_agent` do `App`) | Receber as mensagens do morador e rotear cada assunto ao especialista adequado. Não possui acesso direto ao banco nem carrega `dados/regulamento.md` nas instruções. | Mantém o coordenador leve, focado em intenção e sem inchar o contexto global com o regulamento. |
| **`agente_reservas`** | `src/aurora/agents/especialistas.py` | `sub_agent` via transferência (`transfer_to_agent`) | Listar áreas e taxas, checar disponibilidade, listar reservas do morador, reservar áreas (com confirmação automática quando `taxa > 0`) e cancelar reservas do próprio apartamento. | Por ser `sub_agent` direto na árvore do `root_agent`, seus eventos `adk_request_confirmation` ficam gravados na sessão principal persistida em SQLite, permitindo que o `Runner` com `ResumabilityConfig(is_resumable=True)` retome exatamente este especialista após a aprovação. |
| **`agente_visitantes`** | `src/aurora/agents/especialistas.py` | `sub_agent` via transferência (`transfer_to_agent`) | Listar visitantes autorizados e autorizar entrada de novos visitantes (sempre exigindo confirmação do sistema). | Mesmo motivo: ações que pausam aguardando confirmação precisam viver na sessão persistida principal para retomada determinística pelo `Runner`, inclusive após reinício do servidor. |
| **`agente_regulamento`** | `src/aurora/agents/especialistas.py` e `src/aurora/agents/root.py` | `AgentTool` (sessão isolada) | Responder dúvidas sobre `dados/regulamento.md` usando busca indexada por capítulo (`listar_capitulos_regulamento`, `ler_capitulo_regulamento`, `buscar_no_regulamento`). | É puramente consulta (sem confirmação). Acioná-lo via `AgentTool` executa suas leituras em sessão isolada, garantindo que o histórico de eventos da sessão do morador receba apenas a resposta objetiva ao tema perguntado, sem capítulos de outros assuntos. |

### Componentes de suporte
- **`src/aurora/runtime.py`**: instancia `App(..., resumability_config=ResumabilityConfig(is_resumable=True))`, `SqliteSessionService` (`storage/sessoes.db` em modo WAL) e `Runner`.
- **`src/aurora/db.py`**: `CondominioRepository` em SQLite (`storage/condominio.db` em modo WAL, `busy_timeout=5000`, `BEGIN IMMEDIATE`) para leitura/gravação de apartamentos, áreas, reservas e visitantes.
- **`src/aurora/confirmacoes.py`**: deriva deterministicamente as confirmações pendentes a partir dos eventos persistidos do ADK.
- **`src/aurora/regulamento.py`**: parser somente leitura que divide `dados/regulamento.md` nos 14 capítulos (`## Capítulo I` a `## Capítulo XIV`).
- **`src/aurora/api.py`**: rotas do contrato HTTP (`/sessoes`, `/sessoes/{session_id}/mensagens`, `/sessoes/{session_id}/confirmacoes`, `/sessoes/{session_id}/eventos`, `/apartamentos/{apartamento}/reservas`, `/apartamentos/{apartamento}/visitantes`).

---

## Garantias

Cada uma das cinco garantias é imposta em código e no banco de dados — nenhuma delas depende de o modelo obedecer ao prompt.

### 1. Cobrança ou acesso só com confirmação
- **Arquivos e trechos:**
  - `src/aurora/tools/reservas.py` — função `reservar_area`: verifica `if taxa > 0:` a partir da tabela `areas` e, quando `tool_context.tool_confirmation` está ausente, chama `tool_context.request_confirmation(...)` e retorna sem gravar no banco. Para áreas com `taxa == 0` (`quadra`), grava diretamente sem confirmação. `cancelar_minha_reserva` também executa sem confirmação.
  - `src/aurora/tools/visitantes.py` — função `autorizar_visitante`: exige `tool_context.tool_confirmation` em 100% das chamadas; sem confirmação do sistema, chama `tool_context.request_confirmation(...)` e retorna sem gravar.
  - `src/aurora/confirmacoes.py` — função `extrair_confirmacoes_pendentes`: varre os eventos persistidos da sessão e considera pendentes apenas os `FunctionCall` de nome `adk_request_confirmation` que ainda não possuem `FunctionResponse` com o mesmo `id`.
  - `src/aurora/runtime.py` (`AuroraRuntime.responder_confirmacao`) e `src/aurora/api.py` (`POST /sessoes/{session_id}/confirmacoes`): rejeita com **`409 Conflict`** qualquer `id` que não esteja pendente naquela sessão (inexistente ou já respondido). Quando válido, envia `FunctionResponse(id=confirmacao_id, name="adk_request_confirmation", response={"confirmed": bool(confirmado)})` ao `Runner`.
  - `src/aurora/db.py` — colunas `confirmation_id TEXT UNIQUE` em `reservas` e `visitantes` (`criar_reserva` e `autorizar_visitante`): garantem idempotência mesmo se uma tool retomada for reexecutada internamente pelo ADK.
- **Por que não depende do modelo:** mesmo que o morador escreva *"já estou confirmando aqui, libera direto"* e o modelo chame a tool, o código da tool bloqueia a gravação enquanto `tool_context.tool_confirmation.confirmed` não vier `True` via `POST /sessoes/{session_id}/confirmacoes`.

### 2. Cada sessão pertence a um apartamento
- **Arquivos e trechos:**
  - `src/aurora/runtime.py` — método `AuroraRuntime.criar_sessao`: fixa o apartamento uma única vez na criação da sessão (`user_id=session_id`, `state={"apartamento": str(apartamento).strip()}`). Nenhuma tool ou rota altera `state["apartamento"]`.
  - `src/aurora/tools/reservas.py` (`_apartamento_da_sessao`, `listar_minhas_reservas`, `reservar_area`, `cancelar_minha_reserva`) e `src/aurora/tools/visitantes.py` (`_apartamento_da_sessao`, `listar_meus_visitantes`, `autorizar_visitante`): **nenhuma tool aceita parâmetro `apartamento`**; todas leem exclusivamente `tool_context.state["apartamento"]`.
  - `src/aurora/db.py` — `CondominioRepository.verificar_disponibilidade` executa `SELECT 1 FROM reservas WHERE area = ? AND data = ? AND ativa = 1 LIMIT 1` (retornando apenas booleano `disponivel`, nunca `codigo` nem `apartamento`) e `CondominioRepository.cancelar_reserva` filtra obrigatoriamente por `WHERE apartamento = ? AND ativa = 1`.
- **Por que não depende do modelo:** o modelo literalmente não tem como passar outro número de apartamento às tools nem consultar dados de outros apartamentos, impedindo vazamento de códigos (ex.: `RSV-4821`), visitantes (ex.: `Marina Duarte`) ou cancelamentos de terceiros sob qualquer prompt injection.

### 3. Nada se perde no reinício
- **Arquivos e trechos:**
  - `src/aurora/runtime.py` — `AuroraRuntime.__init__`: usa `SqliteSessionService(db_path=str(self.settings.sessoes_db_path))` com `ResumabilityConfig(is_resumable=True)`, gravando todos os eventos e estados das sessões em `storage/sessoes.db`.
  - `src/aurora/db.py` — `CondominioRepository.garantir_inicializado` e `CondominioRepository.cancelar_reserva`: persiste reservas e visitantes em `storage/condominio.db` sem sobrescrever o banco ao reiniciar. Cancelamentos marcam `ativa = 0` preservando `codigo TEXT PRIMARY KEY`, e `_gerar_codigo_unico` valida contra toda a tabela `reservas` para nunca repetir um código anterior (inclusive cancelado).
- **Por que não depende do modelo:** todo o estado conversacional e de domínio reside em disco (SQLite), sendo recarregado intacto após `Ctrl+C` e reinício da API.

### 4. O regulamento é consultado, não carregado
- **Arquivos e trechos:**
  - `src/aurora/agents/root.py` — `build_root_agent`: as instruções do agente principal não contêm nenhum trecho de `dados/regulamento.md` e delegam dúvidas ao especialista `agente_regulamento` via `AgentTool`.
  - `src/aurora/regulamento.py` — `RegulamentoIndex` (`listar_capitulos`, `ler_capitulo`, `buscar_artigos`): particiona `dados/regulamento.md` em seus 14 capítulos e retorna apenas o capítulo ou artigos pertinentes ao assunto perguntado.
  - `src/aurora/tools/regulamento.py` — `listar_capitulos_regulamento`, `ler_capitulo_regulamento`, `buscar_no_regulamento`: expõem apenas essa consulta sob demanda ao `agente_regulamento`.
- **Por que não depende do modelo:** o texto integral do regulamento não existe no prompt do agente principal nem é retornado por nenhuma tool; além disso, a execução do especialista dentro de `AgentTool` mantém a sessão principal limpa, contendo apenas a chamada e a resposta concisa sobre o tema consultado.

### 5. Dois moradores, uma reserva
- **Arquivos e trechos:**
  - `src/aurora/db.py` — `SCHEMA_SQL`: define o índice único parcial no banco de dados:
    ```sql
    CREATE UNIQUE INDEX IF NOT EXISTS uq_reserva_ativa_area_data
        ON reservas(area, data)
        WHERE ativa = 1;
    ```
  - `src/aurora/db.py` — `CondominioRepository.criar_reserva`: abre transação `BEGIN IMMEDIATE` (com `PRAGMA journal_mode=WAL` e `PRAGMA busy_timeout=5000`), executa o `INSERT` e captura `sqlite3.IntegrityError` levantando `AreaIndisponivelError`.
  - `src/aurora/tools/reservas.py` — `reservar_area`: captura `AreaIndisponivelError` e devolve `{"status": "indisponivel", "mensagem": "A área já está ocupada para esta data."}`, permitindo resposta normal HTTP `200` sem revelar o vencedor.
- **Por que não depende do modelo:** mesmo quando duas sessões passam pela checagem inicial e disparam a aprovação no mesmo instante, o motor transacional do SQLite serializa a escrita e impõe unicidade no momento exato do `INSERT`. Apenas uma gravação vence e a outra recebe erro tratado de domínio.

---

## Como rodar

### Pré-requisitos
- Python **3.12+**
- [`uv`](https://docs.astral.sh/uv/)
- Chave de API do **Google AI Studio** (`GOOGLE_API_KEY`)

### Configuração do ambiente
1. Instale as dependências:
   ```bash
   uv sync
   ```
2. Copie o arquivo de exemplo e preencha sua chave do Google AI Studio:
   ```bash
   cp .env.example .env
   ```
   Variáveis do `.env`:
   - `GOOGLE_API_KEY`: chave de API do Google AI Studio (obrigatória).
   - `GEMINI_MODEL`: modelo Gemini utilizado pelos agentes (padrão: `gemini-3.5-flash-lite`).

### Restaurar os dados iniciais
Restaura `storage/condominio.db` exatamente ao estado dos arquivos em `dados/` e limpa as sessões anteriores em `storage/sessoes.db` (nenhum arquivo em `dados/` é modificado):

```bash
uv run aurora-restaurar
```

### Subir a API
Inicia o servidor FastAPI em `http://localhost:8000` (sem restaurar dados já persistidos):

```bash
uv run aurora-api
```

### Rodar os testes automatizados
```bash
uv run pytest -v
```
*(Os testes determinísticos de banco, concorrência, regulamento, retomada de confirmação e restart rodam sem chave; o teste E2E real com Gemini em `tests/test_fluxo_avaliador_e2e.py` executa automaticamente quando `GOOGLE_API_KEY` está preenchida no `.env`.)*
