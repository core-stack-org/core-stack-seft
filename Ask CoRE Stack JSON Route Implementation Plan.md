# Ask CoRE Stack: JSON Route Implementation Plan

Nov 27, 2026 · @Ksheetiz Agrahari

## Scope of v1

v1 is one FastAPI service that diagnoses a micro-watershed (MWS) selected in KYL and lets the user chat about that diagnosis. Every endpoint returns one complete JSON response.

- **Entity:** MWS only, identified by state, district, block and MWS id sent by KYL. The block is passed to SEFT as its tehsil.
- **Diagnose:** the fixed option "Diagnose my MWS" runs SEFT's `analyse`, then the LLM turns the result into a structured diagnosis.
- **Follow-up questions:** SEFT's questions are shown under the patterns they affect. Each answer reruns SEFT with all answers so far and returns the changed confidences. No LLM.
- **Chat:** after the diagnosis, the LLM answers questions using only the session's SEFT result, the answers given and recent chat turns.
- **Interventions and schemes:** taken from SEFT's result and returned with the diagnosis.
- **Access:** KYL's platform key in `X-API-Key`, KYL's user id in `X-User-Id`, and a per-user rate limit.
- **Languages:** English (`en`) and Hindi (`hi`).

## Request flow

A KYL user goes through four calls in order: open a session, diagnose, answer follow-ups, then chat. SEFT always runs before the LLM.

&#91;embedded content: v1 request flow · 4 endpoints, 2 repeatable\]

Follow-up answers are optional and only appear for patterns that have questions; the chat box appears only after the diagnosis. Every call reads and writes the same Redis session.

## Stack and configuration

Pin exact versions of every dependency in `pyproject.toml` at setup; `core-seft` is pinned to a git commit.

| Component | Package | Used for |
| --- | --- | --- |
| Language | Python 3.12 | Everything |
| Web framework | `fastapi`, `uvicorn[standard]` | HTTP API and server |
| Schemas and settings | `pydantic` v2, `pydantic-settings` | Request/response models, env config |
| Rules engine | `core-seft` (from `github.com/aaditeshwar/social-ecological-functional-types`) | Patterns, confidence, questions, interventions, schemes |
| LLM | `anthropic` (async client) | Diagnosis and chat |
| Sessions, locks, rate limit | `redis` (asyncio client) | Session store |
| Background jobs | `arq` | District downloads |
| Logging | `structlog` | JSON logs |
| Tooling | `pytest`, `pytest-asyncio`, `ruff`, `mypy` | Tests and checks |

**Environment variables** (read by `app/config.py` through `pydantic-settings`; secrets come from AWS Secrets Manager in deployment)

| Variable | Example | Meaning |
| --- | --- | --- |
| `ASK_PLATFORM_KEYS` | `key1,key2` | Comma-separated keys accepted in `X-API-Key` |
| `CORE_STACK_API_KEY` | (secret) | Service key SEFT uses to download data; SEFT reads this name itself |
| `CORE_SEFT_DATA` | `/mnt/seft-data` | SEFT cache directory; SEFT reads this name itself |
| `ANTHROPIC_API_KEY` | (secret) | LLM key |
| `LLM_MODEL` | `claude-sonnet-5-5` | Model id for diagnosis and chat |
| `LLM_MAX_TOKENS_DIAGNOSIS` | `4000` | Output limit for a diagnosis |
| `LLM_MAX_TOKENS_CHAT` | `1500` | Output limit for a chat answer |
| `LLM_TIMEOUT_S` | `60` | Per-call timeout |
| `REDIS_URL` | `redis://localhost:6379/0` | Sessions, locks, rate limits, arq queue |
| `SESSION_TTL_S` | `86400` | Session lifetime, reset on every write |
| `SEFT_POOL_WORKERS` | `2` | Processes in the SEFT pool per API container |
| `CHAT_HISTORY_TURNS` | `10` | Past user/assistant pairs sent to the LLM |
| `RATE_LIMIT_PER_MIN` | `20` | Requests per user per minute |
| `CORS_ORIGINS` | `https://kyl.example.org` | KYL origins allowed by CORS |
| `LOG_LEVEL` | `INFO` | Log level |

## API specification

All routes except `/health` and `/ready` live under `/v1`, take and return `application/json`, and require two headers: `X-API-Key` (must be in `ASK_PLATFORM_KEYS`) and `X-User-Id` (KYL's user id, 1–128 characters). A session is visible only to the user id that created it; any other user id gets `404 session_not_found`.

| Method and path | Request body | Success | Behaviour |
| --- | --- | --- | --- |
| `POST /v1/sessions` | `CreateSessionRequest` | `201 SessionCreated` | Creates the session. If the MWS's tehsil is in the SEFT cache, status is `ready`; otherwise enqueues the download job and status is `preparing`. |
| `GET /v1/sessions/{session_id}` | — | `200 SessionView` | Returns the stored session. While `preparing`, re-checks the cache and flips to `ready` when the download has finished. |
| `POST /v1/sessions/{session_id}/diagnose` | — | `200 DiagnoseResponse` | Runs SEFT, then the LLM, stores both, returns them. If a diagnosis is already stored, returns it without new calls. |
| `POST /v1/sessions/{session_id}/follow-ups` | `FollowUpAnswer` | `200 FollowUpResponse` | Adds or replaces the answer, reruns SEFT with all answers, stores the new result, returns every pattern whose confidence or band changed. |
| `POST /v1/sessions/{session_id}/messages` | `MessageRequest` | `200 MessageResponse` | Calls the LLM with the session context and the question, appends both turns, returns the answer. |
| `GET /health` | — | `200 {"status": "ok"}` | Process is up. No headers needed. |
| `GET /ready` | — | `200 {"status": "ready"}` | Redis answers and SEFT's knowledge pack loads; otherwise `503`. No headers needed. |

**Errors.** Every failure returns `{"error": {"code": "<code>", "message": "<human text>"}}`.

| Code | HTTP | When |
| --- | --- | --- |
| `invalid_api_key` | 401 | `X-API-Key` missing or not in `ASK_PLATFORM_KEYS` |
| `missing_user_id` | 400 | `X-User-Id` missing or empty |
| `validation_error` | 422 | Body fails its Pydantic model |
| `rate_limited` | 429 | User exceeded `RATE_LIMIT_PER_MIN`; `Retry-After` header set |
| `session_not_found` | 404 | Unknown, expired or another user's session |
| `session_busy` | 409 | Another request on the same session is still running |
| `entity_not_found` | 404 | SEFT raises `UnknownEntity` for the state, district, block or MWS id |
| `district_preparing` | 409 | Diagnose called while status is `preparing` |
| `diagnosis_required` | 409 | Follow-up or message sent before a diagnosis exists |
| `invalid_answer` | 422 | Question id not among the session's questions, or option id not among its options |
| `seft_error` | 500 | Any other SEFT failure, including `KnowledgeError` |
| `llm_error` | 502 | LLM call failed, timed out, or returned an invalid diagnosis after one retry |

## Data models

These live in `app/schemas/`. Field sources from SEFT are given in "SEFT integration" below.

```python
from typing import Literal
from pydantic import BaseModel, Field

Language = Literal["en", "hi"]
Status = Literal["preparing", "ready"]

class Entity(BaseModel):
    state: str
    district: str
    block: str          # passed to SEFT as tehsil
    mws_id: str         # passed to SEFT as uid, e.g. "12_313813"

class CreateSessionRequest(BaseModel):
    entity: Entity
    language: Language = "en"

class SessionCreated(BaseModel):
    session_id: str     # uuid4 hex
    status: Status

class Option(BaseModel):
    id: str
    label: str

class Question(BaseModel):
    id: str
    text: str
    options: list[Option]
    priority: Literal["must", "useful", "skip"]
    pattern_ids: list[str]              # patterns this question can change
    answered_option_id: str | None = None

class Pattern(BaseModel):
    id: str                             # e.g. "groundwater.over_extraction"
    label: str
    intensity: int                      # 0-100
    severity: str
    confidence: float                   # 0-1
    band: str                           # e.g. "confirmed", "likely", "uncertain"
    public_note: str
    question_ids: list[str]
    intervention_ids: list[str]
    scheme_ids: list[str]

class StressGroup(BaseModel):
    id: str
    label: str
    confidence: float
    band: str
    pattern_ids: list[str]

class Intervention(BaseModel):
    id: str
    name: str
    category: str
    fit: str
    what: str
    where: str
    caution: str | None = None
    pattern_ids: list[str]
    scheme_ids: list[str]

class Scheme(BaseModel):
    id: str
    name: str
    level: str
    status: str
    caution: str | None = None
    pattern_ids: list[str]

class DiagnosisSection(BaseModel):
    pattern_id: str
    heading: str
    explanation: str = Field(max_length=1200)

class Diagnosis(BaseModel):
    summary: str = Field(max_length=800)
    sections: list[DiagnosisSection]

class Versions(BaseModel):
    library: str        # SEFT library_version
    knowledge: str      # SEFT knowledge_version
    prompt: str         # app PROMPT_VERSION
    model: str          # LLM_MODEL

class DiagnoseResponse(BaseModel):
    diagnosis: Diagnosis
    stress_groups: list[StressGroup]
    patterns: list[Pattern]
    questions: list[Question]
    interventions: list[Intervention]
    schemes: list[Scheme]
    context: dict[str, str]             # SEFT context labels: rainfall, aquifer, terrain, ...
    versions: Versions

class FollowUpAnswer(BaseModel):
    question_id: str
    option_id: str

class PatternChange(BaseModel):
    pattern_id: str
    confidence_before: float
    confidence_after: float
    band_before: str
    band_after: str

class FollowUpResponse(BaseModel):
    changed: list[PatternChange]        # every pattern whose confidence or band moved
    patterns: list[Pattern]             # full updated list
    answers: dict[str, str]             # question_id -> option_id

class MessageRequest(BaseModel):
    text: str = Field(min_length=1, max_length=1000)
    focus_pattern_id: str | None = None

class Turn(BaseModel):
    role: Literal["user", "assistant"]
    text: str
    at: str                             # ISO 8601 UTC

class MessageResponse(BaseModel):
    answer: str                         # markdown
    turn_index: int

class SessionView(BaseModel):
    session_id: str
    status: Status
    entity: Entity
    language: Language
    diagnosis: DiagnoseResponse | None
    answers: dict[str, str]
    turns: list[Turn]
```

## SEFT integration

`app/services/seft_service.py` is the only module that imports `core_seft`. The API never downloads data inline: it always calls `analyse` with `fetch=False`, and downloads run in the arq worker.

**Process pool.** SEFT is CPU-bound and synchronous, so it runs in a `concurrent.futures.ProcessPoolExecutor(max_workers=SEFT_POOL_WORKERS)` created at app startup and shut down at app shutdown. Each pool process creates one `core_seft.Session(data_dir=CORE_SEFT_DATA, api_key=CORE_STACK_API_KEY, log=None)` in the pool initializer and reuses it. Routes call it with `await loop.run_in_executor(pool, run_analyse, ...)`.

```python
# runs inside a pool process
def run_analyse(state: str, district: str, tehsil: str, uid: str,
                answers: dict[str, str] | None) -> dict:
    result = _session.analyse(
        "mws", state=state, district=district, tehsil=tehsil, uid=uid,
        answers=answers or None, fetch=False, detail="summary",
    )
    return result.to_dict()
```

**Exceptions.** `core_seft.errors.CacheMiss` → the tehsil is not downloaded (`preparing` on create, `district_preparing` on diagnose). `UnknownEntity` → `entity_not_found`. `KnowledgeError` and anything else → `seft_error`, logged with the traceback.

**Cache check on session create.** Call `run_analyse` with no answers. Success → `ready` (keep the result in the session so diagnose does not rerun it). `CacheMiss` → enqueue the download job and set `preparing`.

**Download job** (`app/workers/district_fetch.py`, arq): `fetch_tehsil(ctx, state, district, tehsil)` calls `core_seft.Session(...).fetch_tehsils(state, district, [tehsil])`. Enqueue with `_job_id=f"fetch:{state}:{district}:{tehsil}"` so concurrent sessions in the same tehsil share one download. Job timeout 1800 s, no retries beyond arq's default of one.

**Mapping SEFT's result** (`result.to_dict()`) to the response models, in `seft_service.to_models()`:

| Our field | SEFT source |
| --- | --- |
| `patterns` | `pathways` where `status == "triggered"`; `confidence` ← `posterior`; `id`, `label`, `intensity`, `severity`, `band`, `public_note` copied |
| `Pattern.question_ids` | ids of `questions` where `applies` is true and the pattern id is in `affects_stresses` |
| `Pattern.intervention_ids` | ids of `interventions` whose `because` contains the pattern id |
| `Pattern.scheme_ids` | ids of `schemes` whose `because` contains the pattern id |
| `stress_groups` | `observed_stresses`; `confidence` ← `posterior`; `pattern_ids` ← `positive` |
| `questions` | `questions` where `applies` is true; `priority` ← `must_ask.band`; `pattern_ids` ← `affects_stresses` filtered to triggered patterns; questions left with no pattern are dropped |
| `interventions` | `interventions` (SEFT's summary detail already omits unsuited ones); `pattern_ids` ← `because`; `scheme_ids` ← `schemes` |
| `schemes` | `schemes`; `pattern_ids` ← `because` |
| `context` | `context.labels` |
| `Versions.library`, `.knowledge` | `library_version`, `knowledge_version` |

Before building, confirm on a cached district that the ids in `interventions[].because` and `schemes[].because` are pathway ids; if they are stress-group ids, map through `observed_stresses[].positive` instead.

**Rescoring a follow-up answer.** Merge `{question_id: option_id}` into the session's `answers`, call `run_analyse` with all answers, map the new result, and compare each pattern's `confidence` and `band` with the stored ones. Every pattern that changed goes into `FollowUpResponse.changed`; patterns that appear or disappear are reported with `0.0` and `"none"` on the missing side. The new result replaces the stored one.

**Block names.** KYL's block name is passed as SEFT's `tehsil`. Task in step 3: check on three districts that KYL block names equal SEFT tehsil names; if any differ, add `app/services/block_map.json` (`{"<state>|<district>|<kyl block>": "<seft tehsil>"}`) and apply it before every SEFT call.

## Session store

Each session is one JSON document in Redis, read and written whole by `app/sessions/store.py`.

| Redis key | Type | Value | Expiry |
| --- | --- | --- | --- |
| `ask:session:{session_id}` | string | Session JSON (below) | `SESSION_TTL_S`, reset on every write |
| `ask:lock:{session_id}` | string | Request id | 120 s; set with `SET NX PX 120000` |
| `ask:rl:{user_id}:{epoch_minute}` | integer | Requests this minute | 60 s; `INCR` then `EXPIRE` |

**Session JSON**

```json
{
  "session_id": "3f2a9c1e5b7d4e8a9c217d4e5f6a8b90",
  "user_id": "kyl-user-123",
  "created_at": "2026-11-27T09:00:00Z",
  "language": "en",
  "entity": {"state": "Jharkhand", "district": "Godda", "block": "Sundarpahari", "mws_id": "12_313813"},
  "status": "ready",
  "seft_result": { "...": "latest result.to_dict(), with answers applied" },
  "answers": {"gw_borewell_density": "many"},
  "diagnosis": null,
  "turns": []
}
```

`diagnosis` holds the stored `DiagnoseResponse` once diagnose has run. `seft_result` is always the latest SEFT output; models in responses are mapped from it on each request.

**Locking.** Every route that writes a session (`diagnose`, `follow-ups`, `messages`) takes `ask:lock:{session_id}` first and releases it in a `finally` block, deleting only if the value is still its own request id. If the lock is held, return `409 session_busy`.

**Rate limit.** A FastAPI dependency on every `/v1` route increments `ask:rl:{user_id}:{epoch_minute}`; above `RATE_LIMIT_PER_MIN` it returns `429 rate_limited` with `Retry-After` set to the seconds left in the minute.

## LLM integration

`app/services/llm_service.py` holds one `anthropic.AsyncAnthropic(api_key=ANTHROPIC_API_KEY, timeout=LLM_TIMEOUT_S, max_retries=2)` created at startup. Every call uses `model=LLM_MODEL` and `temperature=0`, and logs input tokens, output tokens and latency.

**The package.** `app/services/context_builder.py` builds one JSON object from the session; it is the only SEFT information the LLM sees.

```json
{
  "entity": {"state": "...", "district": "...", "block": "...", "mws_id": "..."},
  "context": {"rainfall": "...", "aquifer": "...", "terrain": "..."},
  "stress_groups": [{"id": "...", "label": "...", "band": "...", "confidence": 0.81, "pattern_ids": ["..."]}],
  "patterns": [{"id": "...", "label": "...", "band": "...", "confidence": 0.81, "intensity": 72, "severity": "...", "public_note": "..."}],
  "signals_on": [{"id": "...", "value": null, "threshold": 0.7}],
  "answers": [{"question": "...", "answer": "..."}],
  "interventions": [{"name": "...", "what": "...", "where": "...", "caution": null, "pattern_ids": ["..."]}],
  "schemes": [{"name": "...", "level": "...", "pattern_ids": ["..."]}]
}
```

`signals_on` = SEFT's `signals` where `on` is true. `answers` uses the question text and option label, not ids.

**Diagnosis call** (`app/services/diagnosis.py`)

- `system` = `prompts/system.md` + `prompts/diagnosis.md`, with `{language}` filled in.
- One user message: the package as JSON.
- `tools` = one tool, `submit_diagnosis`, whose `input_schema` is `Diagnosis.model_json_schema()`; `tool_choice={"type": "tool", "name": "submit_diagnosis"}`; `max_tokens=LLM_MAX_TOKENS_DIAGNOSIS`.
- Parse the tool input with `Diagnosis.model_validate`. Then check: every `section.pattern_id` is a pattern in the package, and every pattern has exactly one section. On any failure, retry once with the validation error appended to the user message; a second failure → `llm_error`.

**Chat call** (`app/services/chat.py`)

- `system` = `prompts/system.md` + `prompts/chat.md`, with `{language}` filled in.
- Messages, in order: a user message with the package; an assistant message with the stored diagnosis summary and sections as text; the last `CHAT_HISTORY_TURNS` user/assistant pairs from `turns`; the new question. If `focus_pattern_id` is set, the question is prefixed with ` About pattern <label>:  `.
- No tools; `max_tokens=LLM_MAX_TOKENS_CHAT`. The text of the reply is the answer, returned as markdown.

**Prompt rules.** Prompts are files in `app/prompts/`; `PROMPT_VERSION` in `app/prompts/__init__.py` is bumped on every change and logged with each call.

`system.md` must state:

1. You explain the output of SEFT, a rules engine, for one micro-watershed. The package is your only source.
2. Never add, drop or rename a pattern. Never change a confidence, band or number. Never calculate new numbers.
3. Refer to patterns by their label, not their id.
4. If a question cannot be answered from the package, say so in one sentence and suggest a question that can.
5. Write for a field worker: plain words, short paragraphs. Answer in {language} (`en` = English, `hi` = Hindi).

`diagnosis.md` asks for a 2–3 sentence summary of the MWS and one section per pattern: what it means here, why SEFT found it (from its public note and signals), and the related interventions and schemes.

`chat.md` asks for an answer to the user's question about this MWS, under 200 words unless the user asks for more.

## Project structure

Routes only validate input, take the lock and call a service; all logic lives in `services/`.

```
ask-core-stack/
  app/
    main.py                 # create_app(): routers, CORS, error handlers, lifespan (pool, Redis, LLM client)
    config.py               # Settings(BaseSettings) with every env var above
    logging.py              # structlog JSON setup, request id middleware
    api/
      deps.py               # require_api_key, require_user_id, rate_limit, get_session, session_lock
      errors.py             # AppError(code, status, message) + handler producing the error envelope
      routes/
        health.py           # GET /health, GET /ready
        sessions.py         # POST /v1/sessions, GET /v1/sessions/{id}
        diagnose.py         # POST /v1/sessions/{id}/diagnose
        follow_ups.py       # POST /v1/sessions/{id}/follow-ups
        messages.py         # POST /v1/sessions/{id}/messages
    schemas/
      api.py                # every model in "Data models"
    services/
      seft_service.py       # pool, run_analyse, to_models, rescore
      block_map.json        # only if block and tehsil names differ
      context_builder.py    # build_package(session) -> dict
      llm_service.py        # AsyncAnthropic client, call helpers, token logging
      diagnosis.py          # diagnose(session) -> DiagnoseResponse
      chat.py               # answer(session, MessageRequest) -> MessageResponse
    sessions/
      store.py              # create, get, save, lock, unlock
    workers/
      district_fetch.py     # fetch_tehsil job + WorkerSettings for arq
    prompts/
      __init__.py           # PROMPT_VERSION, load(name, language)
      system.md
      diagnosis.md
      chat.md
  tests/
  Dockerfile
  docker-compose.yml        # api, worker, redis for local runs
  pyproject.toml
  .env.example
```

## Build order

Seven steps, each ending in something that runs and is tested.

### 1. Project setup

- [ ] Repo with the structure above, `pyproject.toml`, ruff, mypy (strict on `app/`), pytest
- [ ] `Settings` with every variable; `.env.example` listing them
- [ ] `docker-compose.yml` with `api`, `worker` and `redis`
- [ ] CI: ruff, mypy, pytest on every push

Done when: `docker compose up` starts all three services and CI passes on an empty test.

### 2. Skeleton API

- [ ] `create_app()` with lifespan, CORS from `CORS_ORIGINS`, request id middleware, JSON logging
- [ ] `AppError` and the error envelope for every code in the error table, including FastAPI's own validation errors
- [ ] `require_api_key`, `require_user_id`, `rate_limit` dependencies
- [ ] `/health` and `/ready`

Done when: tests show 401 for a bad key, 400 without a user id, 429 past the limit, and 200 from `/health`.

### 3. SEFT service

- [ ] Process pool with the per-process `core_seft.Session`
- [ ] `run_analyse`, exception mapping, `to_models`, `rescore`
- [ ] Check KYL block names against SEFT tehsil names; add `block_map.json` if needed
- [ ] Confirm the ids in interventions' and schemes' `because` lists, and adjust the mapping
- [ ] arq `fetch_tehsil` job with the shared job id

Done when: on a cached district, `to_models` returns patterns, questions, interventions and schemes, and a follow-up answer produces a non-empty `changed` list.

### 4. Sessions

- [ ] `store.py`: create, get, save with TTL, lock and unlock
- [ ] `POST /v1/sessions` with the cache check and job enqueue; `GET /v1/sessions/{id}` with the `preparing` re-check
- [ ] `POST /v1/sessions/{id}/follow-ups` with answer validation and rescoring

Done when: a session for an uncached tehsil goes from `preparing` to `ready` after the worker runs, and follow-ups work end to end without the LLM.

### 5. Diagnosis

- [ ] `llm_service`, prompts and `PROMPT_VERSION`
- [ ] `context_builder.build_package`
- [ ] `diagnosis.diagnose` with the forced tool call, validation, coverage check and one retry
- [ ] `POST /v1/sessions/{id}/diagnose`, stored and returned on repeat calls

Done when: diagnose on a cached MWS returns a `DiagnoseResponse` whose sections cover every pattern, in English and in Hindi.

### 6. Chat

- [ ] `chat.answer` with the message order above and history trimmed to `CHAT_HISTORY_TURNS`
- [ ] `POST /v1/sessions/{id}/messages`, appending both turns
- [ ] `diagnosis_required` before a diagnosis exists

Done when: a five-turn conversation answers from the patterns and declines a question about something outside the package.

### 7. Deployment to staging

- [ ] Dockerfile and the AWS resources in "Deployment"
- [ ] Secrets in Secrets Manager, injected as environment variables
- [ ] Run the review set (see "Tests") on staging

Done when: KYL's staging build can open a session, diagnose, answer a follow-up and chat against the staging service.

## Tests

Automated tests never call the network: the LLM client is replaced by a fake, and SEFT runs on the offline sample records that `core-seft` ships in its own tests.

| File | Checks |
| --- | --- |
| `tests/test_auth.py` | Missing or wrong key → 401; missing user id → 400; another user's session → 404; rate limit → 429 with `Retry-After` |
| `tests/test_errors.py` | Every error code returns the envelope with the right HTTP status |
| `tests/test_seft_mapping.py` | `to_models` on the sample record: only triggered pathways become patterns; question, intervention and scheme links are correct; questions without a pattern are dropped |
| `tests/test_rescore.py` | Changed patterns are reported with before and after values; an invalid question or option → `invalid_answer` |
| `tests/test_sessions.py` | Create, get, TTL set, lock blocks a second request with `session_busy`, `CacheMiss` → `preparing` and a job enqueued once per tehsil |
| `tests/test_context_builder.py` | The package contains exactly the session's patterns, `signals_on`, answers as text, interventions and schemes |
| `tests/test_diagnosis.py` | Fake LLM returns a valid diagnosis → 200; a section for an unknown pattern or a missing pattern → one retry, then `llm_error`; repeat call returns the stored diagnosis without calling the LLM |
| `tests/test_chat.py` | Message order sent to the LLM; history trimmed to `CHAT_HISTORY_TURNS`; `focus_pattern_id` prefix; `diagnosis_required` before diagnose |

**Review set (manual, on staging).** Pick 10 cached MWSs in districts the team knows. For each, run diagnose and three chat questions, including one off-topic question, and check:

1. Every number in the text appears in the package.
2. Every pattern has a section, and no pattern is invented.
3. Bands and confidences match SEFT's output.
4. The off-topic question is declined.

Record the results with `PROMPT_VERSION` and `LLM_MODEL`, and rerun the set whenever either changes.

## Deployment

One Docker image runs both the API and the worker on AWS ECS Fargate.

**Dockerfile:** base `python:3.12-slim`; install the package with `pip install .`; non-root user; `EXPOSE 8000`; default command `uvicorn app.main:app --host 0.0.0.0 --port 8000`. One Uvicorn worker per container, since each container already runs its own SEFT process pool; scale by adding tasks.

| Resource | Setting |
| --- | --- |
| ECS service `ask-api` | Default command; health check `GET /health`; at least 2 tasks |
| ECS service `ask-worker` | Command `arq app.workers.district_fetch.WorkerSettings`; 1 task |
| Application Load Balancer | HTTPS listener to `ask-api`; idle timeout 120 s, above the slowest diagnose call |
| ElastiCache Redis | One node; `REDIS_URL` for both services |
| EFS | Mounted at `/mnt/seft-data` in both services; `CORE_SEFT_DATA=/mnt/seft-data` |
| Secrets Manager | `ASK_PLATFORM_KEYS`, `CORE_STACK_API_KEY`, `ANTHROPIC_API_KEY`, injected as env vars |
| CloudWatch Logs | One log group per service |

**Every request logs** one JSON line with: request id, session id, user id, route, status, total time, SEFT time, LLM time, input and output tokens, `LLM_MODEL`, `PROMPT_VERSION`, SEFT `library_version` and `knowledge_version`.
