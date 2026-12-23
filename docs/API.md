# Ask CoRE Stack API: frontend integration guide

This guide is for integrating the Ask CoRE Stack API into an app: Know Your Landscape (KYL) or Commons Connect (CC). It covers every endpoint, the TypeScript types of every request and response, the session status flow (including polling while data is prepared), the error format, and the order of calls.

The examples are real responses from micro-watershed `12_313813` and block Basantrai in Godda, Jharkhand, shortened where marked.

## 1. Basics

- **Base URL:** configurable, e.g. `http://127.0.0.1:8000` locally. All app routes start with `/v1`.
- **Format:** JSON in, JSON out. Send `Content-Type: application/json` on every `POST`.
- **Headers on every `/v1` request** (`GET /v1/patterns` needs only `X-API-Key`):

  | Header | Value |
  | --- | --- |
  | `X-API-Key` | The platform key issued to your app |
  | `X-User-Id` | An id for the user in your app, 1–128 characters. Not a login: keep sending the same value for a session, before and after the user logs in |

- **Login:** only `POST /v1/sessions/{id}/diagnose` and `GET /v1/sessions` (the user's chats) need one. Send the user's CoRE Stack access token with it, as `Authorization: Bearer <token>` (sections 3.4 and 3.7). Everything else works without a login.

- **Sessions belong to one user.** A session created with one `X-User-Id` is invisible to every other user id (`404 session_not_found`). Once a logged-in user has asked a question in it, the login decides who may ask, and `X-User-Id` no longer matters: the session also opens on the user's other devices, for anyone who has its id.
- **Chats are saved, other sessions are not.** A session with at least one answered question is saved for its user (section 3.7). Any other session lives in server memory: it disappears after 24 hours without use or when the server restarts. On `404 session_not_found` for a session the app created, start a new session.
- **CORS:** the server allows `GET` and `POST` with the headers `Authorization`, `Content-Type`, `X-API-Key` and `X-User-Id`, from the configured app origins.

## 2. Flow

```text
1. POST /v1/sessions                  create a session for an MWS, waterbody, village or whole block
      status "ready"      → show the analysis (for a block: block_analysis or block_patterns)
      status "preparing"  → poll GET /v1/sessions/{id} until "ready" or "failed"  (section 4)
      status "failed"     → show the error, offer "Try again"                     (section 4)
2. POST /v1/sessions/{id}/follow-ups  optional, repeatable: answer SEFT's questions → updated analysis
3. POST /v1/sessions/{id}/diagnose    optional, repeatable: ask a question → AI answer (MWS, waterbody, village)
4. GET  /v1/sessions/{id}             any time: full session, including the questions and answers so far
5. GET  /v1/patterns                  any time, no session needed: every micro-watershed pattern
```

Steps 2 and 3 can be mixed in any order once the session is `ready`. A block session (`kind: "tehsil"`) has neither: it is only step 1 and step 4. An answer from step 3 always reflects the follow-up answers given so far.

## 3. Endpoints

| Method | Path | Body | Success |
| --- | --- | --- | --- |
| `POST` | `/v1/sessions` | `CreateSessionRequest` | `201` `SessionCreated` |
| `GET` | `/v1/sessions/{session_id}` | none | `200` `SessionView` |
| `GET` | `/v1/sessions?platform=KYL` | none; login needed | `200` `ChatList` |
| `POST` | `/v1/sessions/{session_id}/follow-ups` | `FollowUpRequest` | `200` `FollowUpResponse` |
| `POST` | `/v1/sessions/{session_id}/diagnose` | `DiagnoseRequest` | `200` `DiagnoseResponse` |
| `GET` | `/v1/patterns` | none | `200` `PatternCatalogue` |
| `GET` | `/health` | none, no headers | `200` `{"status": "ok"}` |

### 3.1 `POST /v1/sessions`: create a session

Runs SEFT's analysis for one place. Fast (about a second) when the place's block is already downloaded on the server; otherwise the server starts downloading it and answers `preparing` straight away.

**Request**

```json
{
  "entity": {
    "kind": "mws",
    "state": "Jharkhand",
    "district": "Godda",
    "block": "Basantrai",
    "mws_id": "12_313813"
  },
  "language": "en",
  "platform": "KYL",
  "options": {
    "must_ask_only": false,
    "include_commons_connect": false,
    "include_village_raw_data": false
  }
}
```

- `entity.kind` is `"mws"` (default), `"waterbody"`, `"village"` or `"tehsil"` (a whole block, section 3.6). For the first three, send the matching id: `mws_id`, `waterbody_id` or `village_id`. The other two ids are left out or `null`. A block needs no id but needs `type`.
- `language`: `"en"` (default) or `"hi"`. AI answers are written in this language.
- `platform`: the app the session belongs to, `"KYL"` (Know Your Landscape, default) or `"CC"` (Commons Connect), in upper case. It decides which `screen` values `/diagnose` accepts (section 3.4).
- `options` (all optional, default `false`):
  - `must_ask_only`: return only the most important questions (`priority: "must"`).
  - `include_commons_connect`: also return the Commons Connect field-app questions in `analysis.commons_connect`.
  - `include_village_raw_data`: for a village, also return raw `facilities` and `antyodaya` data.

**Request body for each kind**

Which fields each kind uses:

| Field | `mws` | `waterbody` | `village` | `tehsil` (block) |
| --- | --- | --- | --- | --- |
| `entity.state`, `entity.district`, `entity.block` | required | required | required | required |
| id | `mws_id` required | `waterbody_id` required | `village_id` required | none |
| `entity.type` | not allowed | not allowed | not allowed | required: `"analysis"` or `"patterns"` |
| `language` | used | used | used | ignored |
| `platform` | used | used | used | stored only |
| `options.must_ask_only` | used | used | ignored (no questions) | ignored |
| `options.include_commons_connect` | used | used | ignored | ignored |
| `options.include_village_raw_data` | ignored | ignored | used | ignored |

Micro-watershed (the full body is the example above; this is the shortest valid one):

```json
{
  "entity": { "kind": "mws", "state": "Jharkhand", "district": "Godda", "block": "Basantrai", "mws_id": "12_313813" }
}
```

Waterbody:

```json
{
  "entity": { "kind": "waterbody", "state": "Jharkhand", "district": "Godda", "block": "Basantrai", "waterbody_id": "4328051" },
  "language": "en",
  "options": {
    "must_ask_only": false,
    "include_commons_connect": false
  }
}
```

Village:

```json
{
  "entity": { "kind": "village", "state": "Odisha", "district": "Anugul", "block": "Anugul", "village_id": "404344" },
  "language": "en",
  "options": {
    "include_village_raw_data": false
  }
}
```

Block, summary (section 3.6):

```json
{
  "entity": { "kind": "tehsil", "state": "Jharkhand", "district": "Godda", "block": "Basantrai", "type": "analysis" }
}
```

Block, micro-watershed ids per stress (section 3.6):

```json
{
  "entity": { "kind": "tehsil", "state": "Jharkhand", "district": "Godda", "block": "Basantrai", "type": "patterns" }
}
```

**Response `201`: three possible shapes, by `status`**

Ready (block already downloaded):

```json
{
  "session_id": "ac46c354946947c7a543715d2553392b",
  "status": "ready",
  "analysis": { "...": "see Analysis, section 5" },
  "block_analysis": null,
  "block_patterns": null,
  "error": null
}
```

Preparing (block is being downloaded; poll, see section 4):

```json
{
  "session_id": "91dddc8c3e5546f99fac52e62c9e51e0",
  "status": "preparing",
  "analysis": null,
  "block_analysis": null,
  "block_patterns": null,
  "error": null
}
```

Failed (the block's download failed recently):

```json
{
  "session_id": "5d0c…",
  "status": "failed",
  "analysis": null,
  "block_analysis": null,
  "block_patterns": null,
  "error": "Some data for this block could not be downloaded"
}
```

Possible `error` texts: `"Some data for this block could not be downloaded"`, `"The download took too long"`, `"The download failed"`.

**Errors:** `422 validation_error` (bad body, e.g. `kind: "waterbody"` without `waterbody_id`, `kind: "tehsil"` without `type`, or `type` on another kind), `404 entity_not_found` (SEFT has no such MWS, waterbody or village in that block, or no such block in that district), `500 seft_error`.

### 3.2 `GET /v1/sessions/{session_id}`: read a session (and poll it)

Returns the whole session. When the session is `preparing` or `failed`, every GET also checks again on the server, so this is the endpoint to poll.

**Response `200`**

```json
{
  "session_id": "ac46c354946947c7a543715d2553392b",
  "status": "ready",
  "error": null,
  "entity": {
    "kind": "mws",
    "state": "Jharkhand",
    "district": "Godda",
    "block": "Basantrai",
    "mws_id": "12_313813",
    "waterbody_id": null,
    "village_id": null,
    "type": null
  },
  "language": "en",
  "platform": "KYL",
  "options": { "must_ask_only": false, "include_commons_connect": false, "include_village_raw_data": false },
  "analysis": { "...": "see Analysis; null unless status is ready" },
  "block_analysis": null,
  "block_patterns": null,
  "answers": { "sys_after_paddy": "fallow" },
  "turns": [
    { "role": "user", "text": "Why is water short here?", "at": "2026-12-04T10:15:02.120000+00:00", "pattern_ids": [], "in_scope": null, "provider": null, "model": null, "prompt": null, "screen": null },
    { "role": "assistant", "text": "…", "at": "2026-12-04T10:15:09.874000+00:00", "pattern_ids": ["groundwater.over_extraction"], "in_scope": true, "provider": "gemini", "model": "gemini-3.8-flash", "prompt": "answer-6", "screen": null }
  ]
}
```

- `answers`: follow-up answers given so far, `question_id → option_id`.
- `turns`: the questions asked with `/diagnose` and their answers, oldest first. Out-of-scope questions are not saved, so they are not here. Use it to rebuild the chat when the page reloads.
- For a block session, `analysis` is `null` and the result is in `block_analysis` or `block_patterns` (section 3.6), the same as on create.

**Errors:** `404 session_not_found`.

### 3.3 `POST /v1/sessions/{session_id}/follow-ups`: answer SEFT's questions

Answers one or more of the questions in `analysis.questions`. The server reruns SEFT with all answers so far and returns the full new analysis. Works for MWS and waterbody sessions; villages and blocks have no questions.

**Request.** Always a list; send one item for a single answer.

```json
{
  "answers": [
    { "question_id": "sys_after_paddy", "option_id": "fallow" },
    { "question_id": "gw_well_depth", "option_id": "yes" }
  ]
}
```

- 1 to 50 answers per request.
- `question_id` must be the `id` of a question currently in `analysis.questions`, and `option_id` one of that question's `options[].id`.
- Answering a question again replaces the earlier answer.
- All or nothing: if any answer is invalid, nothing is applied.
- For a waterbody, a `kind: "type"` answer can change the waterbody type and therefore the question list. Answer newly shown questions in the next request.

**Response `200`**

```json
{
  "changed": [
    {
      "pattern_id": "productivity.rice_fallow_opportunity",
      "status_before": "none",
      "status_after": "not triggered",
      "confidence_before": 0.0,
      "confidence_after": 0.53,
      "band_before": "none",
      "band_after": "likely"
    },
    {
      "pattern_id": "groundwater.irrigation_expansion",
      "status_before": "not triggered",
      "status_after": "none",
      "confidence_before": 0.22,
      "confidence_after": 0.0,
      "band_before": "unlikely",
      "band_after": "none"
    }
  ],
  "analysis": { "...": "the full new Analysis; replace the old one with it" },
  "answers": { "sys_after_paddy": "fallow", "gw_well_depth": "yes" }
}
```

- `changed` lists only the patterns whose status, confidence or band moved, so the UI can highlight them. `"none"` / `0.0` on one side means the pattern was not in the analysis before (it appeared) or is not after (it disappeared).
- Replace the stored analysis with `analysis`; do not merge.

**Errors:** `422 invalid_answer` (unknown question or option, or the same question twice; the message names the question), `422 validation_error` (empty list or more than 50), `422 not_supported` (block session), `409 district_preparing` (session not ready yet), `404 session_not_found`.

### 3.4 `POST /v1/sessions/{session_id}/diagnose`: ask the AI a question

Answers a free-text question about a micro-watershed, waterbody or village. The AI uses CoRE Stack's analysis of the place, the CoRE Stack data behind it (yearly water balance, cropping, drought, land use, groundwater, soil, surface water, village census and Antyodaya records, …), the follow-up answers given, and the last 4 questions and answers. The analysis and the data count equally: the AI may quote values from the data, work out simple figures from it, and say where the data does not fit the analysis. If the data for the place cannot be loaded, it answers from the analysis alone. Not available for blocks.

When a question needs outside material (NGO reports, studies, news, government or scheme pages), the AI **searches the web** and cites what it found, with links in `sources`. It decides by itself when to search: questions that CoRE Stack's data answers do not search. It may also use general knowledge on general topics (how a check dam works, how NREGA funds are requested), marked *(general knowledge)* in the answer; facts and news about the place itself come only from CoRE Stack's data or from search, never from the AI's memory.

**Login required.** Send the user's CoRE Stack access token in the header `Authorization: Bearer <token>`, besides the usual headers. The server checks it with CoRE Stack on every question.

- The first question ties the session to that user, even if the question fails or is out of scope. The session can be created before the user logs in.
- **A later question with another user's token is refused** (`403 not_session_owner`). The session and its chat stay as they are for their owner. When someone logs out and another user logs in, start a new session.
- A new token of the same user is fine, so refreshing the token does not affect the session.

**Slow:** an answer usually takes 5–30 seconds, and up to about a minute when it searches the web (server timeout 120 s, with retries). Show a loader, set the client timeout to at least 180 s, and **do not let the user send another question on the same session until the answer arrives**.

**Request**

```json
{
  "question": "Why is water short here?",
  "provider": "gemini",
  "include_commons_connect": false,
  "screen": null
}
```

- `question` (required): 1–1000 characters.
- `provider` (optional): `"gemini"` or `"claude"`. Leave it out to use the server's default.
- `include_commons_connect` (optional, default `false`): let the AI also see the Commons Connect questions as background.
- `screen` (optional): the app screen the question is asked from, so the answer starts from what that screen shows. Send it with each question; it can change within a session. The values depend on the session's `platform`; any other value gives `422 validation_error`:
  - `"CC"`: `"surface_waterbodies"`, `"groundwater"`, `"agriculture"`.
  - `"KYL"`: none yet, so leave it out.

**Response `200`**

```json
{
  "session_id": "ac46c354946947c7a543715d2553392b",
  "reply": {
    "turn_index": 1,
    "question": "Why is water short here?",
    "answer": "Most paddy fields are left fallow after the kharif harvest because this is a rainfed sub-humid area …",
    "sources": [],
    "based_on": ["core_stack"],
    "search": { "used": false, "limit_reached": false, "remaining_today": 20 },
    "pattern_ids": ["productivity.rice_fallow_opportunity"],
    "in_scope": true,
    "screen": null
  }
}
```

A reply that searched the web (real answer, shortened):

```json
"reply": {
  "turn_index": 1,
  "question": "Use your knowledge to support drought protection here by citing NGO reports and news articles you can find.",
  "answer": "I found no NGO report on drought in this micro-watershed. The news below covers Godda district and Jharkhand, not this area. In August 2022, Godda was among the worst districts for paddy sowing, with about 5% of paddy land sown [1]. An older 2011 report says Godda's water table fell 5.15 m between 2009 and 2010 [2].\n\n… *(General knowledge)* Check dams and percolation tanks hold monsoon runoff for dry spells and recharge wells, but they need desilting.",
  "sources": [
    {
      "id": 1,
      "title": "Jharkhand Farmers Worried About Low Sowing Coverage Amid Drought-Like Situation",
      "url": "https://www.outlookindia.com/national/jharkhand-farmers-worried-about-low-sowing-coverage-amid-drought-like-situation-news-217244",
      "site": "outlookindia.com",
      "date": "2024-01-18"
    },
    {
      "id": 2,
      "title": "Drought hit",
      "url": "https://www.downtoearth.org.in/environment/drought-hit-33030",
      "site": "downtoearth.org.in",
      "date": "2024-12-11"
    }
  ],
  "based_on": ["core_stack", "web", "general_knowledge"],
  "search": { "used": true, "limit_reached": false, "remaining_today": 19 },
  "pattern_ids": [],
  "in_scope": true,
  "screen": null
}
```

- `answer`: markdown. Render it as markdown. There is no length limit: a proposal or report can be long. `[1]`, `[2]`, … cite `sources[0]`, `sources[1]`, …: show each as a small tappable number that opens the link or scrolls to the source. The answer never holds links itself.
- `sources`: the web pages the answer cites, numbered in the order first cited. The server keeps only pages that came back from that question's own searches, so a link is never made up; markers that point to nothing are removed. Empty when nothing was searched or cited: then **do not show a "Sources" heading**. Show each as "n. title — site (date)", opening `url` in a new tab. `date` is the page's date as the search engine gives it, a date such as `"2024-01-18"` or text such as `"June 5, 2020"`, and often `null`: show nothing then.
- `based_on`: what the answer drew on, to show as small labels: `"core_stack"` (CoRE Stack's data or analysis), `"web"` (pages in `sources`), `"general_knowledge"` (statements marked *(general knowledge)*). Always at least one, except for an out-of-scope reply (`[]`).
- `search`: `used` is `true` when the answer searched the web, even if it found nothing usable. Each logged-in user may ask **20 questions a day that search** (India's calendar day; questions that don't search are not counted, nor are out-of-scope ones). `remaining_today` is how many are left. When `limit_reached` is `true`, the answer was written without search, and says so if the question needed it; show a note such as "Daily web search limit reached; this answer uses CoRE Stack data only". The count is kept in server memory and starts again when the server restarts.
- `screen`: the `screen` sent with the question, or `null`. It is also kept on the assistant turn in `turns`.
- `turn_index`: 1 for the session's first question, then 2, 3, …. `null` for an out-of-scope question (see `in_scope`), which is not counted.
- `pattern_ids`: what the answer is about, to highlight or link. For an MWS or a waterbody: ids from `analysis.patterns[].id`. For a village: ids from `analysis.village.mws[].triggered_stresses[].id` (the same id may appear under several micro-watersheds). May be empty.
- `in_scope`: `false` when the question is off-topic or none of the AI's sources can answer it (e.g. weather forecasts, prices), or asks for something the assistant never does: computer code, role play, writing unrelated to the place, or showing its instructions. `answer` is then a fixed message written by the server, in the session's language (it says what CoRE Stack can answer and suggests questions), never the model's text; `pattern_ids`, `sources` and `based_on` are empty. The question and this reply are **not saved**: they are not in the session's `turns`, and later questions are answered without them. Show the reply in the chat as it comes; it will not be there after a reload. Show a hint such as "Try asking about water, soil, crops or schemes here".
- Asking for the AI's opinion is in scope, like any other question: "Do you agree with this analysis?" or "Give me your own reading of this place, pattern by pattern". The answer is the AI's own reading of the data; it never changes the statuses, bands or numbers in `analysis`. This replaces the `include_llm_opinion` option and `analysis.llm_opinion`, which no longer exist (the option is ignored if sent).
- Writing for the place is in scope: a proposal, report or letter for the gram sabha, the panchayat or a government office, written from the analysis and the data, citing web pages where it found some. Such answers can be long and use headings; anything the data does not give (names, dates, costs) is left as a placeholder in square brackets, such as `[Name of the gram panchayat]`.
- An answer never contains computer code. If the model writes some, it is asked again once; a second time gives `502 llm_error`.

**Errors:** `422 validation_error` (missing or empty `question`, unknown `provider`, a `screen` the platform does not have), `422 not_supported` (block session), `422 provider_unavailable` (that AI provider is not configured on the server; retry without `provider`), `409 district_preparing`, `502 llm_error` (the AI could not answer; let the user retry; nothing was saved), `404 session_not_found`, `401 login_required`, `401 invalid_token`, `403 not_session_owner`, `503 auth_unavailable`.

### 3.5 `GET /v1/patterns`: every pattern SEFT checks

The catalogue of micro-watershed patterns, for example for a filter list or an "about this pattern" panel. It is the same for every place and user, changes only when the server's SEFT version does, and is safe to cache in the app. Needs `X-API-Key`; `X-User-Id` is not needed. Waterbody patterns (`wb.…`) are not in it.

**Response `200`** (about 50 KB; lists shortened to their first items)

```json
{
  "seft": { "library": "0.5.5", "knowledge": "0.5.5" },
  "n_patterns": 28,
  "production_systems": [
    {
      "id": "agriculture",
      "label": "Agriculture",
      "about": "Rainfed and irrigated farming, and orchards and farm trees.",
      "observed_stresses": [
        {
          "id": "agriculture.water_security",
          "label": "Water security issues",
          "type": "stress",
          "public_note": "Water for crops is under pressure: …",
          "pathways": [
            {
              "group": "groundwater",
              "group_label": "Groundwater",
              "patterns": [
                {
                  "id": "groundwater.over_extraction",
                  "label": "Groundwater over-extraction",
                  "type": "stress",
                  "severe_at": 70,
                  "confidence": "high",
                  "public_note": "Groundwater is being pumped faster than it is recharged …",
                  "interpretation": "Extraction exceeds or approaches recharge. …",
                  "signals": {
                    "system": [{ "id": "sys_gw_users", "label": "Groundwater-using systems hold ≥ 10%" }],
                    "stress": [{ "id": "s_soge_stage", "label": "Block stage of groundwater extraction" }],
                    "context": [{ "id": "ctx_hard_rock", "label": "Hard-rock aquifer" }]
                  }
                }
              ]
            }
          ]
        }
      ]
    }
  ]
}
```

- `observed_stresses[].id` is the id used in `analysis.stress_groups[].id` and, for a block, in `observed_stresses[].stresses[].id`; a pattern's `id` is the one in `analysis.patterns[].id`.
- `group` is `null` for a pattern that stands directly under the stress.
- `severe_at`: the intensity, 0 to 100, from which the pattern counts as severe. `confidence`: how well the rule itself is supported, `"low"`, `"medium"` or `"high"`; not the confidence for a place.
- A pattern can sit under several stresses, so it can appear more than once. `n_patterns` counts each one once.

**Errors:** `401 invalid_api_key`, `500 seft_error`.

### 3.6 Blocks (`kind: "tehsil"`)

A session for a whole block. Send the state, district and block names (no id) and a `type`:

- `"analysis"`: SEFT's summary of the block, in `block_analysis`.
- `"patterns"`: for each pattern, the block's micro-watersheds where it is triggered and its intensity in each, in `block_patterns`.

```json
{
  "entity": {
    "kind": "tehsil",
    "state": "Jharkhand",
    "district": "Godda",
    "block": "Basantrai",
    "type": "analysis"
  }
}
```

- `language` and `options` are ignored for a block.
- Status works as for the other kinds: `ready` straight away when the block is downloaded, otherwise `preparing` while it downloads; poll as in section 4.
- `analysis` is always `null` for a block. Only one of `block_analysis` and `block_patterns` is set, as `type` asked; both are `null` until `ready`. To get the other one, create another session with the other `type`.
- Follow-ups and `/diagnose` return `422 not_supported` for a block.
- Counts, shares and ids cover only the micro-watersheds whose home is the block. Micro-watersheds that only touch it from a neighbouring block are left out.

**Response `201` for `"analysis"`** (lists shortened to their first items)

```json
{
  "session_id": "9b1c…",
  "status": "ready",
  "analysis": null,
  "block_analysis": {
    "intro_note": "Basantrai tehsil has 16 micro-watersheds over 184 km2, dominated by rainfed sub-humid farming (62% of the area). …",
    "identity": { "state": "Jharkhand", "district": "Godda", "tehsil": "Basantrai", "n_mws": 16, "n_villages": 85, "area_ha": 18427.4 },
    "mix": {
      "shares": { "rainfed_rice_subhumid": 0.6188, "tree_crops": 0.1713, "groundwater_irrigated": 0.0943, "...": 0 },
      "dominant": "rainfed_rice_subhumid",
      "present": ["rainfed_rice_subhumid", "groundwater_irrigated", "tree_crops"],
      "raw_total": null
    },
    "context": {
      "rainfall": { "humid": 1.0 },
      "aquifer": { "alluvium": 1.0 },
      "gw_category": { "safe": 0.797, "semi_critical": 0.122 },
      "canal": { "no_canal": 0.847, "canal_present": 0.153 }
    },
    "observed_stresses": [
      {
        "id": "agriculture",
        "label": "Agriculture",
        "stresses": [
          {
            "id": "agriculture.water_security",
            "label": "Water security issues",
            "type": "stress",
            "n_mws": 8,
            "share": 0.5,
            "mean_intensity": 61.7,
            "public_note": "Water for crops is under pressure: …",
            "pathways": [
              {
                "group": "groundwater",
                "group_label": "Groundwater",
                "patterns": [
                  {
                    "id": "groundwater.over_extraction",
                    "label": "Groundwater over-extraction",
                    "type": "stress",
                    "n_mws": 3,
                    "share": 0.188,
                    "mean_intensity": 58.0,
                    "public_note": "Groundwater is being pumped faster than it is recharged when …"
                  }
                ]
              }
            ]
          }
        ]
      }
    ],
    "schemes": [
      {
        "id": "mgnrega_nrm",
        "name": "VB-G RAM G (formerly MGNREGS) - natural resource management works",
        "n_mws": 15,
        "share": 0.938,
        "patterns": [
          { "id": "irrigation.rabi_water_shortfall", "label": "Rabi irrigation water falling short", "n_mws": 8 }
        ]
      }
    ],
    "interventions": [
      {
        "id": "farm_pond",
        "name": "Farm ponds (unlined)",
        "side": "supply",
        "category": "storage",
        "n_mws": 9,
        "share": 0.562,
        "patterns": [
          { "id": "productivity.declining_intensity", "label": "Cropping intensity declining", "n_mws": 7 },
          { "id": "irrigation.rabi_water_shortfall", "label": "Rabi irrigation water falling short", "n_mws": 5 },
          { "id": "drought.kharif_drought", "label": "Recurrent kharif drought", "n_mws": 1 }
        ],
        "scheme_ids": ["mgnrega_nrm", "jh_nilambar", "pmksy_pdmc"]
      }
    ],
    "waterbodies": {
      "n_waterbodies": 332,
      "by_type": { "farm_pond": 141, "river_reach": 120, "village_pond": 37, "...": 0 },
      "by_status": { "regular": 268, "rarely_wet": 49, "new": 13 },
      "recent_ponds": 13,
      "rules": {
        "wb.siltation": { "label": "Shrinking or silting", "applicable": 67, "triggered": 13, "insufficient": 0 }
      },
      "note": "Basantrai tehsil has 332 waterbodies covering 231 ha: …"
    },
    "evidence": { "n_scored": 16, "pools": "pack" },
    "versions": { "library": "0.5.5", "knowledge": "0.5.5" }
  },
  "block_patterns": null,
  "error": null
}
```

- `observed_stresses` is nested like `GET /v1/patterns` (section 3.5): production system → `stresses` → `pathways` (groups) → `patterns`. Only what is triggered in at least one micro-watershed is listed, in the catalogue's order.
- `group` and `group_label` are `null` for a pattern directly under its stress, such as `waterbody_shrinkage`.
- `stresses[].id` uses the same ids as `Analysis.stress_groups[].id` of an MWS session; a pattern's `id` is the one in `Analysis.patterns[].id` and in `GET /v1/patterns`, which has the same `public_note` and also the signals.
- A micro-watershed can have several patterns, so don't add up `n_mws` or `share` across patterns or stresses.
- A pattern with `type: "opportunity"` under a stress is not part of the stress's `n_mws`, `share` and `mean_intensity`. When only such opportunities are found, the stress has `n_mws: 0` and `mean_intensity: null`. (MWS sessions list these apart, with the id `"<stress id>:opportunity"`.)
- A pattern counts only where its stress is triggered. SEFT doesn't count a stress in a micro-watershed without its production system, e.g. tree cover loss where there is too little forest.
- `share` values are `n_mws` divided by the block's micro-watersheds (`identity.n_mws`), 0 to 1.
- `interventions[].patterns` and `schemes[].patterns` are the patterns each one responds to, most micro-watersheds first. Their `id` is the pattern `id` in `observed_stresses`, so you can link both ways: to list what is suggested for a pattern or a stress, look for its pattern ids there.
- In those lists `n_mws` is the number of micro-watersheds where the pattern is a reason for that intervention or scheme. One micro-watershed can have several reasons, so they can add up to more than the item's own `n_mws`.
- A linked pattern can be missing from `observed_stresses`: SEFT may suggest forest regeneration for tree cover loss where it doesn't count forest as present. Show its `label` without a link. Some patterns have no intervention or no scheme.
- `interventions[].scheme_ids` are the schemes that fund the intervention, only those in this block's `schemes`; it can be empty.
- `waterbodies` is `null` when the block's waterbodies are not downloaded.

**Response `201` for `"patterns"`** (list shortened)

```json
{
  "session_id": "c19a…",
  "status": "ready",
  "analysis": null,
  "block_analysis": null,
  "block_patterns": {
    "state": "Jharkhand",
    "district": "Godda",
    "tehsil": "Basantrai",
    "n_mws": 16,
    "observed_stresses": [
      {
        "id": "agriculture",
        "label": "Agriculture",
        "stresses": [
          {
            "id": "agriculture.water_security",
            "label": "Water security issues",
            "type": "stress",
            "n_mws": 8,
            "pathways": [
              {
                "group": "groundwater",
                "group_label": "Groundwater",
                "patterns": [
                  {
                    "id": "groundwater.over_extraction",
                    "label": "Groundwater over-extraction",
                    "type": "stress",
                    "n_mws": 3,
                    "mws": [
                      { "id": "12_313813", "intensity": 68.3 },
                      { "id": "12_315443", "intensity": 53.6 },
                      { "id": "12_317253", "intensity": 52.1 }
                    ]
                  }
                ]
              }
            ]
          }
        ]
      }
    ],
    "versions": { "library": "0.5.5", "knowledge": "0.5.5" }
  },
  "error": null
}
```

- `observed_stresses` has the same nesting, ids, order and `n_mws` as in `block_analysis`, so the two can be matched by id. Notes, shares and mean intensities are only in `block_analysis`.
- `n_mws` at the top is the number of micro-watersheds in the block; in a stress or a pattern it is the number where that one is triggered.
- `mws` is listed for patterns only. For all the micro-watersheds of a stress, combine the lists of its patterns with `type: "stress"` and remove duplicates: one micro-watershed can be under several patterns. (A stress that is itself an opportunity, such as `agriculture.agroforestry_opportunity`, has patterns with `type: "opportunity"`; combine the patterns whose `type` is the stress's.)
- `mws` is in SEFT's order, not sorted by intensity. Each `id` can be used as `mws_id` to open an MWS session for that micro-watershed.
- `intensity` is how strong that pattern is in that micro-watershed, 0 to 100. The intensity of a stress, as in a village session's `triggered_stresses`, is the highest of its patterns'.

### 3.7 `GET /v1/sessions`: the user's saved chats

The logged-in user's chats in one app, last used first. Needs `X-API-Key` and `Authorization: Bearer <token>`; `X-User-Id` is not needed.

| Query | Meaning |
| --- | --- |
| `platform` | Required: `KYL` or `CC`. Only that app's chats are returned |
| `limit` | Chats per page, 1 to 100 (default 20) |
| `offset` | Chats to skip (default 0). For the next page, add `limit` while `has_more` is `true` |

**Response `200`**

```json
{
  "chats": [
    {
      "session_id": "2488eb1a4e104c13b98fbbe3fccc11ef",
      "platform": "KYL",
      "entity": { "kind": "mws", "state": "Jharkhand", "district": "Dumka", "block": "Masalia", "mws_id": "12_305795", "waterbody_id": null, "village_id": null, "type": null },
      "first_question": "Which water problem matters most here?",
      "n_questions": 1,
      "created_at": "2026-12-23T09:38:57.198424Z",
      "updated_at": "2026-12-23T09:39:06.485841Z"
    }
  ],
  "has_more": false
}
```

- Use `first_question` as the title (up to 1000 characters, so shorten it) and `updated_at`, the time of the last answer, as the date.
- A chat is listed after its first answered question. Out-of-scope questions don't count.

**To continue a chat:**

1. Call `GET /v1/sessions/{session_id}`. It returns the place (`entity`), the follow-up `answers`, the whole chat (`turns`) and the analysis. The status can be `preparing`: poll as in section 4. `turns` is already there meanwhile.
2. Send the next question to `/diagnose` with the same `session_id`. The AI sees the last 4 questions and answers, as in any chat.

The analysis is worked out again from today's data, so after a data update it can differ from what earlier answers say.

**Errors:** `401 login_required`, `401 invalid_token`, `422 validation_error`, `503 auth_unavailable`, `503 history_unavailable`.

## 4. Polling a `preparing` session

When `POST /v1/sessions` returns `status: "preparing"` (any kind, blocks included), the server is downloading the block's data in the background. This can take from under a minute to about 30 minutes (server timeout 1800 s). Several sessions in the same block share one download.

Poll `GET /v1/sessions/{session_id}`:

- Every **5 seconds**; after the first 2 minutes, every **15 seconds**.
- Stop when `status` is `"ready"` (use `analysis`) or `"failed"` (show `error`).
- Give up after **35 minutes** and show a timeout message.
- Stop polling when the user leaves the screen.

When `status` is `"failed"`:

- Show `error` and a **Try again** button.
- The server retries a failed download only after a cool-down of **5 minutes** since it failed. A GET before then returns `failed` again immediately. So **Try again** should call the same GET; if it is still `failed`, say "Please try again in a few minutes". Once the cool-down has passed, the GET restarts the download and returns `preparing`; resume polling.

While a session is `preparing`, `follow-ups` and `diagnose` return `409 district_preparing`; keep their UI disabled until `ready`.

```ts
type Status = "preparing" | "ready" | "failed";

async function waitUntilReady(
  sessionId: string,
  signal: AbortSignal,
): Promise<SessionView> {
  const started = Date.now();
  for (;;) {
    const session = await api<SessionView>(`/v1/sessions/${sessionId}`, { signal });
    if (session.status !== "preparing") return session; // "ready" or "failed"
    const elapsed = Date.now() - started;
    if (elapsed > 35 * 60_000) throw new Error("Preparing the data took too long");
    await sleep(elapsed < 2 * 60_000 ? 5_000 : 15_000, signal);
  }
}
```

## 5. Types

```ts
// ---------- Requests ----------

type EntityKind = "mws" | "waterbody" | "village" | "tehsil"; // "tehsil" = a whole block
type Language = "en" | "hi";
type Platform = "KYL" | "CC";   // Know Your Landscape, Commons Connect
type Screen = "surface_waterbodies" | "groundwater" | "agriculture"; // platform "CC" only
type Status = "preparing" | "ready" | "failed";

interface Entity {
  kind?: EntityKind;            // default "mws"
  state: string;
  district: string;
  block: string;
  mws_id?: string | null;       // required when kind is "mws", e.g. "12_313813"
  waterbody_id?: string | null; // required when kind is "waterbody", e.g. "4328051"
  village_id?: string | null;   // required when kind is "village", e.g. "404344"
  type?: "analysis" | "patterns" | null; // required when kind is "tehsil"; not allowed otherwise
}

interface AnalysisOptions {
  must_ask_only?: boolean;
  include_commons_connect?: boolean;
  include_village_raw_data?: boolean;
}

interface CreateSessionRequest {
  entity: Entity;
  language?: Language;          // default "en"
  platform?: Platform;          // default "KYL"
  options?: AnalysisOptions;
}

interface FollowUpAnswer {
  question_id: string;
  option_id: string;
}

interface FollowUpRequest {
  answers: FollowUpAnswer[];    // 1 to 50
}

interface DiagnoseRequest {
  question: string;             // 1 to 1000 characters
  provider?: "gemini" | "claude" | null;
  include_commons_connect?: boolean;
  screen?: Screen | null;       // only on a "CC" session
}

// ---------- Responses ----------

interface SessionCreated {
  session_id: string;
  status: Status;
  analysis: Analysis | null;    // set only when status is "ready"; always null for a block
  block_analysis: BlockAnalysis | null; // block with type "analysis", when "ready"
  block_patterns: BlockPatterns | null; // block with type "patterns", when "ready"
  error: string | null;         // set only when status is "failed"
}

interface SessionView {
  session_id: string;
  status: Status;
  error: string | null;
  entity: Required<Entity>;
  language: Language;
  platform: Platform;
  options: Required<AnalysisOptions>;
  analysis: Analysis | null;
  block_analysis: BlockAnalysis | null;
  block_patterns: BlockPatterns | null;
  answers: Record<string, string>; // question_id -> option_id
  turns: Turn[];
}

interface FollowUpResponse {
  changed: PatternChange[];
  analysis: Analysis;
  answers: Record<string, string>;
}

interface ChatList {
  chats: ChatSummary[];         // last used first
  has_more: boolean;
}

interface ChatSummary {
  session_id: string;
  platform: "KYL" | "CC";
  entity: Entity;
  first_question: string;
  n_questions: number;
  created_at: string;           // ISO 8601, UTC
  updated_at: string;           // the last answer
}

interface DiagnoseResponse {
  session_id: string;
  reply: Reply;
}

interface Source {
  id: number;                   // [id] in the answer
  title: string;
  url: string;
  site: string;                 // e.g. "downtoearth.org.in"
  date: string | null;          // "2024-01-18", "June 5, 2020", … or null
}

type Basis = "core_stack" | "web" | "general_knowledge";

interface Reply {
  turn_index: number | null;   // null: out of scope, not saved
  question: string;
  answer: string;               // markdown; [n] cites sources[n - 1]
  sources: Source[];            // empty: show no "Sources" heading
  based_on: Basis[];
  search: { used: boolean; limit_reached: boolean; remaining_today: number };
  pattern_ids: string[];
  in_scope: boolean;
  screen: Screen | null;
}

interface Turn {
  role: "user" | "assistant";
  text: string;                 // the question, or the answer (markdown)
  at: string;                   // ISO 8601 UTC
  // assistant turns only:
  sources: Source[];            // as in the reply
  based_on: Basis[];
  pattern_ids: string[];
  in_scope: boolean | null;
  provider: string | null;
  model: string | null;
  prompt: string | null;
  screen: Screen | null;
}

interface PatternChange {
  pattern_id: string;
  status_before: string;        // "none" = pattern was not present
  status_after: string;         // "none" = pattern is no longer present
  confidence_before: number;
  confidence_after: number;
  band_before: string;
  band_after: string;
}

interface ApiError {
  error: { code: string; message: string };
}

// ---------- Analysis ----------

interface Analysis {
  intro_note: string | null;                // SEFT's summary paragraph about the place
  mws: MwsDetails | null;                   // set when kind is "mws"
  waterbody: WaterbodyDetails | null;       // set when kind is "waterbody"
  village: VillageDetails | null;           // set when kind is "village"
  stress_groups: StressGroup[];
  patterns: Pattern[];
  questions: Question[];
  interventions: Intervention[];
  schemes: Scheme[];
  commons_connect: CommonsConnectQuestion[] | null; // only with include_commons_connect
  context: Record<string, string>;          // e.g. { rainfall, aquifer, terrain, gw_category, canal, cropping }
  versions: { library: string; knowledge: string };
}

interface StressGroup {
  id: string;                   // e.g. "agriculture.water_security"
  label: string;                // e.g. "Water security issues"
  confidence: number;           // 0 to 1
  band: string;                 // "confirmed" | "likely" | "uncertain" | "unlikely"
  pattern_ids: string[];        // patterns behind this stress
}

interface Pattern {
  id: string;                   // e.g. "groundwater.over_extraction"
  label: string;                // e.g. "Groundwater over-extraction"
  status: string;               // "triggered", "not triggered", "insufficient data", ...
  intensity: number | null;     // 0 to 100
  severity: string | null;      // e.g. "moderate"; triggered patterns only
  confidence: number | null;    // 0 to 1
  band: string | null;          // "confirmed" | "likely" | "uncertain" | "unlikely"
  public_note: string | null;   // plain-language explanation; triggered patterns only
  question_ids: string[];       // questions that can change this pattern
  intervention_ids: string[];
  scheme_ids: string[];
}

interface Question {
  id: string;                   // e.g. "sys_rabi_source"
  kind: "system" | "stress" | "type"; // "type": waterbodies only
  text: string;
  options: { id: string; label: string }[];
  priority: "must" | "useful" | "skip";
  pattern_ids: string[];        // patterns it can change; may be empty
  answered_option_id: string | null; // the current answer, if any
}

interface Intervention {
  id: string;                   // e.g. "water_budgeting"
  name: string;
  category: string;             // e.g. "governance"
  fit: string;                  // "suited" | "possible"
  what: string;
  where: string;
  caution: string | null;
  pattern_ids: string[];        // patterns it addresses
  scheme_ids: string[];         // schemes that can fund it
}

interface Scheme {
  id: string;                   // e.g. "mgnrega_nrm"
  name: string;
  level: string;                // e.g. "central", "state"
  status: string;
  caution: string | null;
  pattern_ids: string[];
}

interface CommonsConnectQuestion {
  form: string;
  form_title: string;
  section: string | null;
  id: string;
  label: string;
  type: string | null;
  options: { id: string; label: string }[];
  priority: "must" | "useful" | "skip" | null;
}

interface MwsDetails {
  area_ha: number | null;
  area_km2: number | null;
  n_villages: number | null;
}

interface WaterbodyDetails {
  type: string | null;          // e.g. "village_pond"; type questions can change it
  type_label: string | null;    // e.g. "Village pond"
  type_description: string | null;
  status: string | null;        // e.g. "regular"
  area_ha: number | null;
  home_mws: string | null;      // the MWS it sits in, e.g. "12_317253"
  villages: string[];
  lat: number | null;
  lon: number | null;
  roles: Record<string, number>; // e.g. { role_irrigation: 0.404, role_drought_protection: 0.5 }, 0 to 1
}

interface VillageDetails {
  name: string | null;
  area_ha: number | null;
  population: number | null;
  st_population: number | null;
  sc_population: number | null;
  literacy_rate: number | null;
  livestock: Record<string, number> | null;
  development: {
    groups: { label: string; themes: { id: string; label: string; rating: string | null }[] }[];
    gaps: string[];             // themes rated low
    n_themes: number | null;
    households: { label: string; value: number | null; share: number | null }[];
    access: { label: string; km: number | null; far: boolean | null; limit_km: number | null }[];
    far: string[];              // services that are far, as text
  } | null;
  mws: {
    uid: string;
    tehsil: string | null;
    share: number | null;       // share of the village in this MWS, 0 to 1
    area_ha: number | null;
    largest: boolean;
    intro_note: string | null;
    dominant_system: string | null;
    triggered_stresses: { id: string; label: string | null; intensity: number | null }[];
    error: string | null;       // set when this MWS's data is not downloaded
  }[];
  facilities: Record<string, unknown> | null; // only with include_village_raw_data
  antyodaya: Record<string, unknown> | null;  // only with include_village_raw_data
}

// ---------- Blocks (kind "tehsil") ----------

interface BlockAnalysis {
  intro_note: string | null;
  identity: {
    state: string;
    district: string;
    tehsil: string;
    n_mws: number;
    n_villages: number | null;
    area_ha: number | null;
  };
  mix: {
    shares: Record<string, number>; // production system -> share of the block's area, 0 to 1
    dominant: string;
    present: string[];
    raw_total: number | null;
  };
  context: Record<string, Record<string, number>>; // e.g. { aquifer: { alluvium: 1.0 } }, shares 0 to 1
  observed_stresses: BlockSystem[]; // only what is triggered in the block
  schemes: {
    id: string;
    name: string;
    n_mws: number;
    share: number;
    patterns: BlockReason[];    // most micro-watersheds first
  }[];
  interventions: {
    id: string;
    name: string;
    side: string | null;        // "supply" | "demand"
    category: string | null;
    n_mws: number;
    share: number;
    patterns: BlockReason[];    // most micro-watersheds first
    scheme_ids: string[];       // ids in schemes
  }[];
  waterbodies: {
    n_waterbodies: number;
    by_type: Record<string, number>;
    by_status: Record<string, number>;
    recent_ponds: number | null;
    rules: Record<string, { label: string; applicable: number; triggered: number; insufficient: number }>;
    note: string | null;
  } | null;                     // null when the block's waterbodies are not downloaded
  evidence: Record<string, unknown>;
  versions: { library: string; knowledge: string };
}

interface BlockReason {         // a pattern an intervention or scheme responds to
  id: string;                   // pattern id, usually also in observed_stresses
  label: string;
  n_mws: number;                // micro-watersheds where it is a reason
}

interface BlockSystem {
  id: string;                   // production system, e.g. "agriculture"
  label: string;
  stresses: BlockStress[];
}

interface BlockStress {
  id: string;                   // e.g. "agriculture.water_security"
  label: string;
  type: PatternType;
  n_mws: number;                // micro-watersheds where it is triggered; 0 if only its opportunities are
  share: number;                // n_mws / identity.n_mws, 0 to 1
  mean_intensity: number | null;
  public_note: string | null;
  pathways: {
    group: string | null;       // e.g. "groundwater"; null for a pattern directly under the stress
    group_label: string | null;
    patterns: {
      id: string;               // e.g. "groundwater.over_extraction"
      label: string;
      type: PatternType;        // an "opportunity" is not in the stress's own numbers
      n_mws: number;
      share: number;            // n_mws / identity.n_mws, 0 to 1
      mean_intensity: number | null;
      public_note: string | null; // same text as in GET /v1/patterns
    }[];
  }[];
}

interface BlockPatterns {
  state: string;
  district: string;
  tehsil: string;
  n_mws: number;                // micro-watersheds in the block
  observed_stresses: {          // nested as BlockAnalysis.observed_stresses
    id: string;                 // production system, as BlockSystem.id
    label: string;
    stresses: {
      id: string;               // as BlockStress.id
      label: string;
      type: PatternType;
      n_mws: number;            // micro-watersheds where it is triggered; 0 if only its opportunities are
      pathways: {
        group: string | null;   // null for a pattern directly under the stress
        group_label: string | null;
        patterns: {
          id: string;           // e.g. "groundwater.over_extraction"
          label: string;
          type: PatternType;
          n_mws: number;
          mws: {
            id: string;         // a micro-watershed where it is triggered; usable as Entity.mws_id
            intensity: number | null; // of this pattern there, 0 to 100
          }[];                  // in SEFT's order, not sorted
        }[];
      }[];
    }[];
  }[];
  versions: { library: string; knowledge: string };
}
```

```ts
// ---------- Pattern catalogue (GET /v1/patterns) ----------

type PatternType = "stress" | "opportunity";

interface PatternCatalogue {
  seft: { library: string; knowledge: string };
  n_patterns: number;
  production_systems: {
    id: string;
    label: string;
    about: string | null;
    observed_stresses: {
      id: string;               // same ids as StressGroup.id and BlockStress.id
      label: string;
      type: PatternType | null;
      public_note: string | null;
      pathways: {
        group: string | null;   // null: a pattern directly under the stress
        group_label: string | null;
        patterns: CataloguePattern[];
      }[];
    }[];
  }[];
}

interface CataloguePattern {
  id: string;                   // same ids as Pattern.id
  label: string;
  type: PatternType;
  severe_at: number | null;     // 0 to 100
  confidence: string | null;    // "low", "medium" or "high"
  public_note: string | null;
  interpretation: string | null;
  signals: Record<string, { id: string; label: string | null }[]>; // "system", "stress", "context"
}
```

**How the pieces link.** Everything refers to each other by id within one analysis:

- `Pattern.question_ids` → `Question.id`; `Question.pattern_ids` → `Pattern.id`
- `Pattern.intervention_ids` → `Intervention.id`; `Pattern.scheme_ids` → `Scheme.id`
- `Intervention.scheme_ids` → `Scheme.id`
- `StressGroup.pattern_ids` → `Pattern.id`
- `Reply.pattern_ids` → `Pattern.id`

Patterns to show prominently are those with `status: "triggered"`; the others were checked and not found.

### Example `Analysis` (MWS `12_313813`, lists shortened to their first items)

```json
{
  "intro_note": "A micro-watershed of 1,324 ha with a mix of groundwater-irrigated farming (52%) and orchards, plantations and farm trees (27%). …",
  "mws": { "area_ha": 1324.47, "area_km2": 13.2, "n_villages": 4 },
  "waterbody": null,
  "village": null,
  "stress_groups": [
    {
      "id": "agriculture.water_security",
      "label": "Water security issues",
      "confidence": 0.788,
      "band": "likely",
      "pattern_ids": ["groundwater.over_extraction", "groundwater.water_balance_deficit", "drought.kharif_drought", "irrigation.rabi_water_shortfall"]
    }
  ],
  "patterns": [
    {
      "id": "groundwater.over_extraction",
      "label": "Groundwater over-extraction",
      "status": "triggered",
      "intensity": 48.0,
      "severity": "moderate",
      "confidence": 0.744,
      "band": "likely",
      "public_note": "Groundwater is being pumped faster than it is recharged when …",
      "question_ids": ["sys_rabi_source", "sys_irrigated_share", "gw_borewell_density", "gw_new_wells_rabi", "drinking_summer", "gw_well_depth"],
      "intervention_ids": ["water_budgeting", "crop_diversification", "recharge_pits_shafts", "micro_irrigation", "check_dam"],
      "scheme_ids": ["mgnrega_nrm", "pmksy_pdmc", "jsa_catch_the_rain", "jjm"]
    }
  ],
  "questions": [
    {
      "id": "sys_rabi_source",
      "kind": "system",
      "text": "Where does most of the water for rabi and summer crops come from?",
      "options": [
        { "id": "canal", "label": "Canal" },
        { "id": "bore", "label": "Borewells, tubewells or dug wells" },
        { "id": "tank", "label": "Tanks, ponds or check dams" },
        { "id": "none", "label": "No irrigation; second crops grow on residual moisture" }
      ],
      "priority": "must",
      "pattern_ids": ["groundwater.over_extraction", "groundwater.water_balance_deficit", "waterbody_shrinkage"],
      "answered_option_id": null
    }
  ],
  "interventions": [
    {
      "id": "water_budgeting",
      "name": "Village crop-water budgeting and water security plans",
      "category": "governance",
      "fit": "suited",
      "what": "The village estimates water available from rain, surface storage and groundwater, …",
      "where": "Village or micro-watershed",
      "caution": null,
      "pattern_ids": ["groundwater.over_extraction", "groundwater.water_balance_deficit", "irrigation.rabi_water_shortfall", "drinking_water.scarcity"],
      "scheme_ids": ["atal_bhujal", "mh_pocra", "mgnrega_nrm"]
    }
  ],
  "schemes": [
    {
      "id": "mgnrega_nrm",
      "name": "VB-G RAM G (formerly MGNREGS) - natural resource management works",
      "level": "central",
      "status": "In force since 1 July 2026, replacing MGNREGS (verify the new works list)",
      "caution": null,
      "pattern_ids": ["groundwater.over_extraction", "drought.kharif_drought", "waterbody_shrinkage"]
    }
  ],
  "commons_connect": null,
  "context": {
    "rainfall": "Moist sub-humid / humid (>= 1300 mm)",
    "aquifer": "Alluvium",
    "terrain": "Plain (plain >= 60%)",
    "gw_category": "Semi-critical (70-90%)",
    "canal": "No canal",
    "cropping": "Intensive (CI >= 1.5)"
  },
  "versions": { "library": "0.5.5", "knowledge": "0.5.5" }
}
```

## 6. Errors

Every error has the same body, whatever the endpoint:

```json
{ "error": { "code": "validation_error", "message": "body.question: Field required" } }
```

Switch on `error.code`; `message` is human-readable and may change.

| Code | HTTP | Meaning | What the UI should do |
| --- | --- | --- | --- |
| `invalid_api_key` | 401 | `X-API-Key` missing or wrong | Configuration problem; show a generic error |
| `missing_user_id` | 400 | `X-User-Id` missing | Send it |
| `login_required` | 401 | `/diagnose` without `Authorization: Bearer <token>` | Ask the user to log in, then send the question again |
| `invalid_token` | 401 | The login token is wrong or has expired | Refresh the token or ask the user to log in again, then send the question again |
| `not_session_owner` | 403 | The token belongs to another user than the session; the session is unchanged | Start a new session |
| `history_unavailable` | 503 | Saved chats can't be reached right now | Show "try again"; do not treat the chat as deleted |
| `auth_unavailable` | 503 | CoRE Stack could not check the login | Show "try again"; the session is unchanged |
| `validation_error` | 422 | Request body or header is invalid | Fix the request; for user input, show the message |
| `session_not_found` | 404 | Unknown session, another user's, or a session without a chat that expired or was lost on a server restart | Start a new session |
| `entity_not_found` | 404 | No such MWS, waterbody or village in that block, or no such block in that district | Tell the user the place was not found |
| `district_preparing` | 409 | Session is not `ready` yet (data downloading) | Keep polling (section 4) |
| `invalid_answer` | 422 | Follow-up answer refers to an unknown question or option, or repeats a question | Refresh questions from the latest analysis |
| `not_supported` | 422 | `/diagnose` or follow-ups on a block session | Hide the question box and follow-ups for blocks |
| `provider_unavailable` | 422 | The chosen AI provider is not configured | Retry without `provider` |
| `llm_error` | 502 | The AI could not answer | Show "Couldn't get an answer, try again"; nothing was saved |
| `seft_error` | 500 | The analysis engine failed | Show a generic error |
| `http_error` | varies | Wrong URL or method | Bug in the client |

## 7. Integration checklist

- [ ] Send `platform: "CC"` on `POST /v1/sessions` from Commons Connect; KYL can leave it out.
- [ ] Send `X-API-Key`, `X-User-Id` and `Content-Type: application/json` on every `/v1` call.
- [ ] Show the question box to logged-in users only, and send `Authorization: Bearer <token>` with each `/diagnose` question. Switch on `error.code` for `401`: `invalid_api_key` is not a login problem.
- [ ] After `POST /v1/sessions`, branch on `status`: `ready` → render `analysis` (blocks: `block_analysis` or `block_patterns`); `preparing` → poll; `failed` → show `error` with **Try again**.
- [ ] Poll every 5 s, then every 15 s after 2 minutes; stop on `ready`, `failed`, 35 minutes, or leaving the screen.
- [ ] Disable follow-ups and the question box until `status` is `ready`.
- [ ] After a follow-up, replace the analysis with `response.analysis` and highlight `response.changed`.
- [ ] Show the question box for `kind` `"mws"`, `"waterbody"` and `"village"`, and follow-ups for `"mws"` and `"waterbody"`. A block (`"tehsil"`) has neither.
- [ ] In Commons Connect, send the current `screen` with each `/diagnose` question.
- [ ] To offer an AI opinion, send it as a question to `/diagnose`; `include_llm_opinion` no longer exists.
- [ ] For a block, send `type: "analysis"` or `"patterns"`; link each `mws[].id` under a pattern of `block_patterns` to an MWS session.
- [ ] While `/diagnose` is running, show a loader and block sending another question on that session; client timeout at least 120 s.
- [ ] Render `reply.answer` as markdown; highlight `reply.pattern_ids`; show a hint when `reply.in_scope` is `false`.
- [ ] On page reload, restore the chat from `GET /v1/sessions/{id}` → `turns`.
- [ ] On `404 session_not_found`, create a new session.
