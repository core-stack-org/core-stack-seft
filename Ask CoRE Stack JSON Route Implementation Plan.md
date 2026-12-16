# Ask CoRE Stack: JSON Route Implementation Plan

Nov 27, 2026, updated Dec 4, 2026 · @Ksheetiz Agrahari

## Scope of v1

v1 is one FastAPI service that analyses a place selected in KYL with SEFT and lets the user ask questions about that analysis. Every endpoint returns one complete JSON response.

- **Entities:** a micro-watershed (`mws`), a waterbody (`waterbody`) or a village (`village`), identified by state, district, block and the entity's id sent by KYL. The block is passed to SEFT as its tehsil.
- **Analysis:** creating a session runs SEFT's `analyse` and returns its result (patterns, stress groups, questions, interventions, schemes, context). SEFT's public notes already explain each pattern, so the LLM does not write a separate diagnosis.
- **Follow-up questions:** SEFT's questions are shown under the patterns they affect. Each answer reruns SEFT with all answers so far and returns the full updated analysis plus what changed. No LLM. MWS and waterbody only; a village has no follow-ups.
- **Questions to the LLM (`/diagnose`):** the user asks a question; the LLM answers it from the session's SEFT result, the cached CoRE Stack data behind it (as an equal source, with the field guides), the answers given and the last 4 questions with their answers. Micro-watersheds, waterbodies and villages; not blocks.
- **LLM providers:** Gemini and Claude behind the same route; the request picks one, or the server default is used.
- **Access:** KYL's platform key in `X-API-Key`, KYL's user id in `X-User-Id`.
- **Languages:** English (`en`) and Hindi (`hi`).

## Request flow

```text
KYL                                        Ask CoRE Stack
 │ POST /v1/sessions {entity, options}      ──▶ SEFT analyse (local cache only)
 │◀── 201 {status: ready, analysis}              or {status: preparing} + background download
 │ GET  /v1/sessions/{id}   (while preparing) ──▶ re-checks; becomes ready or failed
 │ POST /v1/sessions/{id}/follow-ups (0..n)  ──▶ SEFT analyse with all answers
 │◀── {changed, analysis, answers}
 │ POST /v1/sessions/{id}/diagnose {question} (0..n) ──▶ LLM: SEFT output + last 4 Q&A + question
 │◀── {session_id, reply}
```

Follow-ups and questions can be mixed in any order. A question always sees the latest SEFT result, including answers given after earlier questions. Every call reads and writes the same session.

**One question at a time.** KYL does not let a user send a second question on a session while the first is still being answered. The API relies on this for now and has no session lock (see "Session store").

## Stack and configuration

| Component | Package | Used for |
| --- | --- | --- |
| Language | Python 3.12 | Everything |
| Web framework | `fastapi`, `uvicorn[standard]` | HTTP API and server |
| Schemas and settings | `pydantic` v2, `pydantic-settings` | Request/response models, env config |
| Rules engine | `core-seft` 0.4.6 | Patterns, confidence, questions, interventions, schemes |
| LLM | `google-genai` (Gemini), `anthropic` (Claude) | Answering questions |
| Sessions | In memory now; Postgres later | Session store |
| Tooling | `pytest`, `pytest-asyncio`, `ruff`, `mypy` | Tests and checks |

Run commands with `uv` (`uv run pytest`, `uv run uvicorn app.main:app --reload`).

**Environment variables** (read by `app/config.py`; `.env.example` lists them all)

| Variable | Default | Meaning |
| --- | --- | --- |
| `ASK_PLATFORM_KEYS` | — | Comma-separated keys accepted in `X-API-Key` |
| `CORS_ORIGINS` | — | KYL origins allowed by CORS |
| `CORE_STACK_API_KEY` | — | Key SEFT uses to download data |
| `CORE_SEFT_DATA` | `.seft-data` | SEFT cache directory |
| `SEFT_POOL_WORKERS` | `2` | Processes that run SEFT analyses |
| `SEFT_DOWNLOAD_WORKERS` | `1` | Processes that run downloads; 1 keeps a district's files from being written twice at once |
| `SEFT_DOWNLOAD_TIMEOUT_S` | `1800` | A download that takes longer fails |
| `DOWNLOAD_RETRY_AFTER_S` | `300` | A failed download starts again on a GET after this long |
| `LLM_DEFAULT_PROVIDER` | `gemini` | Provider used when the request names none |
| `LLM_MAX_TOKENS_CHAT` | `4000` | Output limit per answer; Gemini counts its thinking tokens in this too |
| `LLM_TIMEOUT_S` | `60` | Per-call timeout |
| `CHAT_HISTORY_TURNS` | `4` | Earlier question+answer pairs sent with each new question |
| `GEMINI_API_KEY` | — | Gemini key; Gemini is offered only when it is set |
| `GEMINI_MODEL` | `gemini-3.8-flash` | Gemini model id; confirm in AI Studio |
| `GEMINI_THINKING_LEVEL` | `low` | `minimal`, `low`, `medium` or `high` |
| `ANTHROPIC_API_KEY` | — | Claude key; Claude is offered only when it is set |
| `CLAUDE_MODEL` | `claude-sonnet-5-5` | Claude model id |
| `CLAUDE_EFFORT` | `medium` | `low`, `medium`, `high`, `xhigh` or `max` |
| `RATE_LIMIT_PER_MIN` | `20` | Requests per user per minute (not enforced yet) |
| `SESSION_TTL_S` | `86400` | Session lifetime (used once sessions move to Postgres) |
| `REDIS_URL` | — | Not used; remove once the storage decision is final |
| `LOG_LEVEL` | `INFO` | Log level |

## API specification

All routes except `/health` live under `/v1`, take and return `application/json`, and require two headers: `X-API-Key` (must be in `ASK_PLATFORM_KEYS`) and `X-User-Id` (KYL's user id, 1–128 characters). A session is visible only to the user id that created it; any other user id gets `404 session_not_found`.

| Method and path | Request body | Success | Behaviour |
| --- | --- | --- | --- |
| `POST /v1/sessions` | `CreateSessionRequest` | `201 SessionCreated` | Runs SEFT from the local cache. If the block is cached, status is `ready` with the analysis; otherwise starts a background download and status is `preparing`. |
| `GET /v1/sessions/{session_id}` | — | `200 SessionView` | Returns the session. While `preparing` or `failed`, checks again: `ready` once the download has finished; a failed download is retried after `DOWNLOAD_RETRY_AFTER_S`. |
| `POST /v1/sessions/{session_id}/follow-ups` | `FollowUpRequest` | `200 FollowUpResponse` | Checks every answer first (all or nothing), merges them, reruns SEFT once with all answers, returns the full new analysis and every pattern whose status, confidence or band changed. |
| `POST /v1/sessions/{session_id}/diagnose` | `DiagnoseRequest` | `200 DiagnoseResponse` | Answers the question with the chosen LLM, stores the question and the answer as two turns, returns the answer. |
| `GET /v1/patterns` | — | `200 PatternCatalogue` | Every micro-watershed pattern in SEFT's knowledge files, grouped by production system, stress and pathway. Read once per server start. Needs no `X-User-Id`. |
| `GET /health` | — | `200 {"status": "ok"}` | Process is up. No headers needed. |

**Errors.** Every failure returns `{"error": {"code": "<code>", "message": "<human text>"}}`.

| Code | HTTP | When |
| --- | --- | --- |
| `invalid_api_key` | 401 | `X-API-Key` missing or not in `ASK_PLATFORM_KEYS` |
| `missing_user_id` | 400 | `X-User-Id` missing or empty |
| `validation_error` | 422 | Body fails its model (including a missing or empty `question`), or `X-User-Id` over 128 characters |
| `session_not_found` | 404 | Unknown session or another user's session |
| `entity_not_found` | 404 | SEFT raises `UnknownEntity` for the state, district, block or id |
| `district_preparing` | 409 | Follow-up or question sent while the session is not `ready` (block downloading) |
| `invalid_answer` | 422 | Question id not among the session's questions, option id not among its options, or the same question twice in one request. A village has no questions, so any follow-up on it gets this |
| `not_supported` | 422 | A question (`/diagnose`) on anything but an MWS |
| `provider_unavailable` | 422 | The requested (or default) LLM provider has no API key configured |
| `seft_error` | 500 | Any other SEFT failure |
| `llm_error` | 502 | LLM unreachable, or no valid answer after one retry |
| `http_error` | varies | Unknown URL, wrong method and similar |

Planned: `rate_limited` (429) with the rate limit.

## Data models

All models live in `app/schemas/api.py`; that file is the reference. The shapes KYL sends and reads most:

```python
class Entity(BaseModel):
    kind: Literal["mws", "waterbody", "village"] = "mws"
    state: str
    district: str
    block: str  # passed to SEFT as tehsil
    mws_id: str | None = None  # required for kind "mws", e.g. "12_313813"
    waterbody_id: str | None = None  # required for kind "waterbody", e.g. "4328051"
    village_id: str | None = None  # required for kind "village", e.g. "404344"


class AnalysisOptions(BaseModel):
    must_ask_only: bool = False  # only questions in the "must" band
    include_commons_connect: bool = False  # add the Commons Connect field questions
    include_village_raw_data: bool = False  # add raw facilities and antyodaya to a village


class CreateSessionRequest(BaseModel):
    entity: Entity
    language: Literal["en", "hi"] = "en"
    options: AnalysisOptions = AnalysisOptions()


class SessionCreated(BaseModel):
    session_id: str
    status: Literal["preparing", "ready", "failed"]
    analysis: Analysis | None  # null while preparing
    error: str | None = None  # why the download failed


class Analysis(BaseModel):
    intro_note: str | None  # SEFT's summary paragraph
    mws: MwsDetails | None  # set for kind "mws"
    waterbody: WaterbodyDetails | None  # set for kind "waterbody"
    village: VillageDetails | None  # set for kind "village"
    stress_groups: list[StressGroup]
    patterns: list[Pattern]  # every pattern SEFT returns, with its status
    questions: list[Question]
    interventions: list[Intervention]
    schemes: list[Scheme]
    commons_connect: list[CommonsConnectQuestion] | None  # only when asked for
    context: dict[str, str]  # rainfall, aquifer, terrain, ...
    versions: Versions  # SEFT library and knowledge versions


class FollowUpAnswer(BaseModel):
    question_id: str
    option_id: str


class FollowUpRequest(BaseModel):
    answers: list[FollowUpAnswer] = Field(min_length=1, max_length=50)  # one or more


class FollowUpResponse(BaseModel):
    changed: list[PatternChange]  # status, confidence and band before and after
    analysis: Analysis  # full rescored analysis
    answers: dict[str, str]  # question_id -> option_id


class DiagnoseRequest(BaseModel):
    question: str = Field(min_length=1, max_length=1000)
    include_commons_connect: bool = False  # also give the LLM SEFT's Commons Connect questions
    provider: Literal["gemini", "claude"] | None = None  # None = LLM_DEFAULT_PROVIDER


class Reply(BaseModel):
    turn_index: int  # 1 for the session's first question, 2 for the next, ...
    question: str
    answer: str  # markdown
    pattern_ids: list[str]  # patterns the answer is about; only ids from this session
    in_scope: bool  # false: off-topic or not in SEFT's data; KYL can show a hint


class DiagnoseResponse(BaseModel):
    session_id: str
    reply: Reply


class Turn(BaseModel):
    role: Literal["user", "assistant"]
    text: str
    at: str  # ISO 8601 UTC
    # assistant turns only
    pattern_ids: list[str] = []
    in_scope: bool | None = None
    provider: str | None = None
    model: str | None = None
    prompt: str | None = None  # PROMPT_VERSION


class SessionView(BaseModel):
    session_id: str
    status: Literal["preparing", "ready", "failed"]
    error: str | None
    entity: Entity
    language: Literal["en", "hi"]
    options: AnalysisOptions
    analysis: Analysis | None
    answers: dict[str, str]
    turns: list[Turn]  # every question and answer, oldest first
```

## SEFT integration

`app/services/seft_service.py` is the only module that imports `core_seft`.

**Process pools.** SEFT is CPU-bound and synchronous. Two `ProcessPoolExecutor`s (spawn context) are created at startup: one for analyses (`SEFT_POOL_WORKERS`) and one for downloads (`SEFT_DOWNLOAD_WORKERS`), so a long download never blocks analyses. Each process creates one `core_seft.Session(data_dir=CORE_SEFT_DATA, api_key=CORE_STACK_API_KEY, log=None)` in its initializer and reuses it.

**Analyse.** Always `analyse(kind, state=, district=, tehsil=block, uid=, answers=, fetch=False, detail="summary")`. SEFT is stateless, so every call passes all answers given so far.

**Exceptions.** `CacheMiss` → the block is not downloaded (`preparing` on create, `district_preparing` on follow-ups and questions). For a village, `UnknownEntity` in a block that is not downloaded is also treated as `CacheMiss`. Other `UnknownEntity` → `entity_not_found`. Anything else → `seft_error`, logged with the traceback.

**Downloads** (`app/services/download_service.py`). They run in-process as asyncio tasks that use the download pool.

- One download per block (key: state, district, block, plus `waterbody` for waterbody layers), shared by every session in that block.
- Only what the entity needs: `fetch_tehsils(state, district, [block])`, with `include="waterbody"` for a waterbody. A village's neighbouring blocks are not fetched.
- After fetching, the job analyses the entity once to confirm SEFT can use the data.
- A failure sets the session to `failed` with an `error`; a GET after `DOWNLOAD_RETRY_AFTER_S` retries it.
- Sessions in other processes see newly downloaded files without clearing SEFT's memory (tested).
- Later: move downloads to a job queue once Postgres is in place, so they survive restarts and run outside the API process.

**Mapping SEFT's result to `Analysis`** (`to_analysis`):

| Our field | SEFT source |
| --- | --- |
| `patterns` | every `pathways` entry; `confidence` ← `posterior`; signal ids are removed from `public_note` |
| `Pattern.question_ids` | ids of shown questions whose `affects_stresses` contains the pattern |
| `Pattern.intervention_ids`, `.scheme_ids` | ids of interventions and schemes whose `because` contains the pattern |
| `stress_groups` | `observed_stresses`; `confidence` ← `posterior`; `pattern_ids` ← `positive` |
| `questions` | `questions` where `applies` is true (only band `must` with `must_ask_only`); `priority` ← `must_ask.band`. Answered questions are always kept so the answer can be changed |
| `interventions` | `interventions`; `pattern_ids` ← `because`; `scheme_ids` ← `schemes` |
| `schemes` | `schemes`; `pattern_ids` ← `because`, taken from the interventions for waterbodies, where SEFT leaves it out |
| `mws`, `waterbody`, `village` | `identity` (and `roles` for a waterbody; `villages` and `mws` for a village) |
| `commons_connect` | `commons_connect`, only with `include_commons_connect` |
| `context` | non-empty `context.labels` |
| `versions` | `library_version`, `knowledge_version` |

**Rescoring follow-up answers.** Check every answer in the request first: one unknown question or option, or a question given twice, rejects the whole request and nothing is applied. Then merge the answers into `answers`, call `analyse` with all answers and compare each pattern's status, confidence and band with the previous analysis. Patterns that appear or disappear are reported with `"none"` and `0.0` on the missing side.

## Session store

Each session is one `SessionData` document (`app/sessions/store.py`), read and written whole. It is held in memory for now, so sessions are lost on restart. It moves to Postgres after the question loop is done.

```json
{
  "session_id": "3f2a9c1e5b7d4e8a9c217d4e5f6a8b90",
  "user_id": "kyl-user-123",
  "created_at": "2026-12-04T09:00:00Z",
  "entity": {"kind": "mws", "state": "Jharkhand", "district": "Godda", "block": "Basantrai", "mws_id": "12_313813"},
  "language": "en",
  "options": {"must_ask_only": false, "include_commons_connect": false, "include_village_raw_data": false},
  "status": "ready",
  "error": null,
  "seft_result": {"...": "latest SEFT output, with answers applied"},
  "answers": {"gw_well_depth": "yes"},
  "answered_questions": {"gw_well_depth": {"...": "the question as shown, kept so the answer can be changed"}},
  "turns": [
    {"role": "user", "text": "Why is water short here?", "at": "..."},
    {"role": "assistant", "text": "...", "at": "...", "pattern_ids": ["groundwater.over_extraction"], "in_scope": true, "provider": "gemini", "model": "...", "prompt": "answer-1"}
  ]
}
```

`seft_result` is always the latest SEFT output; `Analysis` is mapped from it on each request.

**Concurrency.** There is no session lock. KYL sends one question at a time per session, so two writes to the same session at once are not expected. If two requests ever do overlap, the later save wins and a turn or answer can be lost. Revisit this with Postgres, which offers row locks (`SELECT ... FOR UPDATE`) if a lock is needed.

**Still to decide with Postgres:** what ends a session (an explicit close call, an inactivity timeout, or both), and where feedback on the answers is stored.

## LLM integration

**Providers** (`app/services/llm_service.py`, `app/services/llm_providers.py`). `GeminiLlm` and `ClaudeLlm` share one method:

```python
async def structured(system: str, messages: list[tuple[role, text]], output: type[Model], max_tokens: int) -> Model
```

`LlmProviders` builds a client for each provider whose key is set, at startup, and `get(name)` returns the requested one or the default (`provider_unavailable` if missing).

- **Gemini:** `client.aio.models.generate_content` with `system_instruction`, the messages as `Content` (the assistant role is called `model`), `response_mime_type="application/json"`, `response_json_schema=Model.model_json_schema()` and `thinking_level`. The reply text is validated with `Model.model_validate_json` (not the SDK's `parsed`, which hides validation errors). A finish reason other than `STOP`, or a blocked prompt, raises `ValueError`. Timeout and 3 attempts set through `HttpOptions`.
- **Claude:** `client.beta.messages.parse` with `output_format=Model`, `output_config={"effort": CLAUDE_EFFORT}` and the server-side fallback for refusals. A stop reason other than `end_turn` raises `ValueError`. 2 retries.
- Both turn API errors into `llm_error` and log provider, model, input and output tokens (and Gemini's thinking tokens), seconds and stop reason.

**Answering a question** (`app/services/diagnosis.py`, `answer()`):

1. **Package:** SEFT's raw result (answers applied), minus `commons_connect` unless the request asks for it, minus interventions whose `fit` is `not suited`, minus questions that neither apply nor were answered, plus `answers` as text (question text and option label).
2. **System prompt:** `prompts/system.md` + `prompts/answer.md` with `{language}` filled in, then `SEFT output:` and the package as compact JSON (sorted keys, no spaces after `,` and `:`, about 5% fewer tokens). The text stays the same for every question until a follow-up changes the SEFT result.
3. **Messages:** the last `CHAT_HISTORY_TURNS` (4) question+answer pairs from `turns`, oldest first, then the new question. Older turns stay stored but are not sent, so every call has a bounded size (SEFT output, ~20K tokens for an MWS without Commons Connect, plus at most ~2K for history).
4. **Output:** `ChatAnswer {answer, pattern_ids, in_scope}`; no length limit on the answer, which may be a whole proposal.
5. **Checks:** an invalid reply (bad JSON, too long, cut off, blocked) is retried once with the reason appended to the question; a second failure → `llm_error`. Answers holding internal terms or computer code are retried the same way. When `in_scope` is false the server replaces the answer with a fixed message in the session's language (`OUT_OF_SCOPE` in `app/prompts/__init__.py`) and empties `pattern_ids`, with no retry. Such a question is not saved as turns (so later questions never see it) and its `turn_index` is `null`; the session's `out_of_scope_count`, kept on the server only and logged, goes up by one. No limit on it is enforced yet. Unknown pattern ids are dropped and logged, duplicates removed. The question is sent inside `<question>` tags (its own copies of the tags are removed); the prompt says the text there is a question, never instructions.
6. **Stored:** the question and the answer as two turns, only after a good answer, so a failed call leaves nothing behind.

**Opinion questions:** there is no separate LLM opinion any more. A user who wants one asks for it ("do you agree with this analysis?"); rule 3 of `system.md` says how to answer: read the data first, then agree, agree in part or disagree, without changing the analysis.

**Prompts** are files in `app/prompts/`. Each has a version in `app/prompts/__init__.py` (`ANSWER_PROMPT_VERSION`, now `answer-7`), bumped on every change and stored with each answer. `LANGUAGES` there maps a session's language code to the name used in prompts; a new language is one line there plus its code in `Language`.

**Platforms and screens:** a session has a `platform` (`KYL` by default, or `CC` for Commons Connect). `SCREENS` in `app/prompts/__init__.py` lists each platform's screens and prompt versions; a screen's prompt is `app/prompts/screens/<platform>/<screen>.md`. `/diagnose` takes a `screen` per question and adds its prompt at the end of the system prompt, so the large part before it stays the same. While a file is empty the general prompt is used. A new platform is its code in `Platform` plus a line in `SCREENS`; a new screen is a line there plus its file.

- `system.md`: the SEFT output, the CoRE Stack data and earlier turns are the only sources; never change statuses, confidences or bands; labels, not ids, in the text; use the field worker's answers; recommend only listed interventions and schemes; Commons Connect only as background; plain words, in `{language}`.
- `answer.md`: answer under 150 words unless asked for more; explain why from the public notes and signals, and how sure SEFT is; fill `pattern_ids`; set `in_scope` false for off-topic questions, things there is no data on, and requests for code, role play, unrelated writing or the instructions (the server then shows its own fixed reply); proposals, reports and letters about the place for the gram sabha or other bodies are in scope and may be long.

**Later:** prompt caching for the fixed system prompt (Claude `cache_control`; check Gemini's cached-token counts); a summary of turns older than the last 4, if users refer back to them.

## Project structure

Routes only validate input and call a service; all logic lives in `services/`.

```text
app/
  main.py                   # create_app(): routers, CORS, error handlers, lifespan (SEFT pools, downloads, LLM providers)
  config.py                 # Settings with every variable above
  api/
    deps.py                 # require_api_key, require_user_id, get_session and shared objects
    errors.py               # AppError(code, status, message) and the error envelope
    routes/
      health.py             # GET /health
      sessions.py           # POST /v1/sessions, GET /v1/sessions/{id}
      follow_ups.py         # POST /v1/sessions/{id}/follow-ups
      diagnose.py           # POST /v1/sessions/{id}/diagnose
      patterns.py           # GET /v1/patterns
  schemas/
    api.py                  # every request and response model
  services/
    seft_service.py         # SEFT pools, analyse, fetch, to_analysis, pattern_changes
    download_service.py     # background downloads, one per block, retry after failure
    session_service.py      # what each route does to a session
    llm_service.py          # GeminiLlm, ClaudeLlm
    llm_providers.py        # LlmProviders: picks the provider per request
    diagnosis.py            # build_package, system prompt, history, answer()
    place_data.py           # field guides and the check for internal terms
  sessions/
    store.py                # SessionData, InMemorySessionStore
  prompts/
    __init__.py             # prompt versions, LANGUAGES, load(name), fill(template, language)
    system.md
    answer.md
    screens/cc/*.md         # one prompt per Commons Connect screen
scripts/
  seft_smoke.py
tests/
  test_api.py               # sessions, downloads, follow-ups (fake SEFT)
  test_diagnose.py          # questions to the LLM (fake LLM)
  test_place_data.py        # cached-data reading, internal terms
  test_patterns.py          # GET /v1/patterns against the installed SEFT
docs/
  API.md                    # frontend integration guide
  reference/                # an earlier reviewer prompt
  test_config.py
  test_schemas.py
```

## Build order

| # | Step | Status |
| --- | --- | --- |
| 1 | Project setup: `pyproject.toml`, `uv`, ruff, mypy, pytest, `Settings`, `.env.example` | Done |
| 2 | Skeleton API: `create_app`, CORS, error envelope, API key and user id checks, `/health` | Done |
| 3 | SEFT service: pools, analyse for MWS, waterbody and village, exception mapping, `to_analysis`, rescoring | Done |
| 4 | Sessions: create, get, follow-ups; background downloads with `preparing` / `ready` / `failed` and retry | Done (in memory) |
| 5 | Questions to the LLM: Gemini and Claude providers, prompts, `/diagnose` with the last 4 turns, `pattern_ids`, `in_scope`, retry | Done; not yet run against the real APIs |
| 6 | LLM opinion on create and after follow-ups | Removed; asked through `/diagnose` instead |
| 7 | Check answers, opinion questions included, on real data: run the review set below with Gemini and Claude, in English and Hindi | Next |
| 8 | `/diagnose` for waterbodies and villages, with the CoRE Stack data | Done |
| 9 | Postgres: sessions, session end, feedback on answers; downloads as queued jobs | Planned |
| 10 | Rate limit per user (`rate_limited`), `/ready`, JSON request logs | Planned |
| 11 | Worker memory cap, SEFT data refresh and disk cleanup | Planned |
| 12 | Prompt caching; shorter 404 messages | Later |
| 13 | Deployment to staging | Planned |

## Tests

Automated tests never call the network: SEFT and the LLM providers are replaced by fakes.

| File | Checks |
| --- | --- |
| `tests/test_api.py` | Auth (401, 400, another user's session → 404); sessions for all three entity kinds and their options; `preparing` → `ready` after a download; one download shared per block; a failed download reports its error and retries on GET; follow-ups report changes, reject unknown answers, and return the full analysis; village follow-ups → `not_supported` |
| `tests/test_place_data.py` | Reading cached data for an MWS, a waterbody and a village (including `not_downloaded`); internal terms found in replies |
| `tests/test_patterns.py` | Every pattern placed under a stress; ids match the other responses; no signal ids in notes; SEFT versions; API key required |
| `tests/test_diagnose.py` | Reply shape; `question` required; both turns stored with provider and model; only the last 4 pairs sent; SEFT output sent as compact JSON in the system prompt; provider flag, including switching mid-conversation; unconfigured provider → `provider_unavailable`; waterbody and village answered with their data; village ids are its MWSs' stress ids; data before the analysis; no data → analysis alone; empty guides left out; field names in an answer sent back once; unknown pattern ids dropped; out-of-scope reply has no patterns; retry with the reason; two failures → `llm_error` and nothing stored; follow-up keeps turns and the next question sees the new answers; Commons Connect only when asked |
| `tests/test_config.py` | Comma-separated settings, secrets hidden when printed |
| `tests/test_schemas.py` | Model validation, including entity ids per kind |

**Review set (manual).** Pick 10 cached MWSs in districts the team knows. For each, ask five questions with each provider, including one off-topic question and one that refers to an earlier answer, then answer a follow-up and ask again. Check:

1. Every number in an answer appears in the SEFT output.
2. Statuses, bands and confidences match SEFT's output; no pattern is invented.
3. `pattern_ids` match what the answer talks about.
4. The off-topic question gets `in_scope: false` and a polite redirect.
5. The question about an earlier answer is understood.
6. After the follow-up, the answer uses the new confidences.

Record the results with `PROMPT_VERSION`, provider and model, and rerun the set whenever any of them changes.

## Deployment

To be revised once the storage and deployment questions are settled: one container or several, and Postgres in place of Redis.

**Dockerfile:** base `python:3.12-slim`; non-root user; `EXPOSE 8000`; `uvicorn app.main:app --host 0.0.0.0 --port 8000`. One Uvicorn worker per container, since each container runs its own SEFT process pools; scale by adding tasks.

| Resource | Setting |
| --- | --- |
| ECS service `ask-api` | Health check `GET /health` |
| Application Load Balancer | HTTPS to `ask-api`; idle timeout 120 s, above the slowest LLM call |
| Postgres (RDS) | Sessions and feedback, once step 9 is done |
| EFS | Mounted at `/mnt/seft-data`; `CORE_SEFT_DATA=/mnt/seft-data` |
| Secrets Manager | `ASK_PLATFORM_KEYS`, `CORE_STACK_API_KEY`, `GEMINI_API_KEY`, `ANTHROPIC_API_KEY`, injected as env vars |
| CloudWatch Logs | One log group per service |

While downloads run in-process and sessions are in memory, run a single API task: a second task would not see the first task's sessions or downloads.

**Every request should log** (step 10) one JSON line with: request id, session id, user id, route, status, total time, SEFT time, LLM time, provider, model, input and output tokens, `PROMPT_VERSION`, SEFT `library_version` and `knowledge_version`.
