# Decisions

Decisions about how Ask CoRE Stack works, and why. Add new ones at the top of their section, with the date. When a decision is replaced, mark it **Replaced** and point to the new one instead of deleting it.

Status: **Built** (in the code), **Approved** (agreed, not built yet), **Proposed** (waiting for a yes), **Open** (still to decide).

## LLM answers (`/diagnose`)

### Web search and general knowledge (2026-12-21) — Built, not committed

Field workers need outside support for what CoRE Stack suggests (NGO reports, news, government pages) and want letters and proposals that cite it. The API must not become a general search or chat service.

| Decision | Detail |
| --- | --- |
| Who decides to search | The model, for each question. There is no per-request switch. |
| Providers | Claude and Gemini. |
| General knowledge (the model's memory) | Allowed for general topics only (how farm ponds help in drought, how NREGA funds are requested), always labelled as general knowledge. Facts or news about the particular village must come from search, never from memory. |
| Searched questions per user | 20 a day, counted per user id. Kept in server memory for now, so it resets when the server restarts. Over the limit, the question is answered without search and the answer says so. |
| Searches per question | At most 5. |
| Links | Answers get a `sources` list (title and link). The server keeps only links that appeared in that question's search results, so a made-up link is never shown. |
| Scope | Unchanged: this place, its land, water, crops, people, and the works and schemes that suit it. Questions outside it still get the server's standard reply and are counted. |
| Web pages | Treated like the question: text on a page can never change the rules. |
| People | No names, phone numbers or claims about private individuals, even when a news article has them. |
| Recommendations | Still only the interventions and schemes CoRE Stack lists. Search results can support or question them, not add new ones. |
| Logging | Every search is logged with the user and the session. |

Test calls on 2026-12-21 (saved in `out/llm_test/`):

- Claude takes web search and the structured reply in one call. Anthropic's basic search tool (`web_search_20250305`) worked: 2 searches, 7 sources, all of them found in the search results, 10 s, about 20,000 input tokens. The newer tool that filters results with code (`web_search_20260318`) failed twice on Claude Haiku 5.5: its searches hit the limit inside the filtering code, and the model answered without sources (it did not invent any). **Decided (2026-12-21):** the basic tool.
- Gemini: the search call was refused with `429 RESOURCE_EXHAUSTED` (the API key's quota for Google Search grounding is used up; normal calls work). **Open:** check the key's plan and billing in Google AI Studio, then repeat the test.

Response shape (2026-12-21), agreed with the frontend in mind: the answer cites pages as `[1]`, `[2]` and never holds links; `sources` lists the cited pages (`id`, `title`, `url`, `site`, `date`); `based_on` lists `core_stack`, `web`, `general_knowledge`; `search` says whether the answer searched, whether the daily limit was reached, and how many searched questions are left today. Assistant turns keep `sources` and `based_on`.

How it was built (2026-12-21):

- The server renumbers markers in order of first citation, removes markers that point to no checked page and any link in the text, and drops pages no marker cites.
- `based_on` is checked against the answer: `web` only with a source, `general_knowledge` when a statement is marked so, `core_stack` when the model names nothing else.
- A searched question counts once, only when it is answered in scope; out-of-scope searches are logged, not counted.
- Over the limit, the model gets no search tool and a server note (outside the question's tags) telling it so.
- Gemini: when Google refuses the search for quota (`429`), the question is answered without search instead of failing. The model is told search is unavailable (added 2026-12-21: without the note, Gemini wrote "My searches found no …" without having searched). Gemini's Google redirect links are followed once to the page's own link. Not yet tested with real searches (quota).
- Claude gives some page dates as "1068 days ago"; the server turns them into dates.
- `LLM_TIMEOUT_S` defaults to 120 s (a searched answer took up to 22 s in tests). The `.env` on the development machine still sets 60.

Real test through the API (2026-12-21, Claude Haiku 5.5, saved in `out/llm_test/diagnose_e2e.json`): the drought question searched, found news for Godda district and Jharkhand, said it found nothing for the micro-watershed itself, and cited 5 checked pages (21.6 s); a groundwater question did not search (16.8 s); "latest cricket score" got the standard out-of-scope reply; Gemini answered without search after the quota refusal (14.3 s).
- `CLAUDE_MODEL` in `.env` currently selects Claude Haiku 5.5, not the default Sonnet 5.5.

### Guardrails against code in answers (2026-12-21)

A test question hid a Fibonacci script inside a proposal request. The model left the code out on its own, but the server check would only have caught code in a code block, an import, `def`, a JavaScript function, C, or SQL.

- **Layer 1: a wider server check — Built, not committed.** This check runs on the server with no extra model call, at no cost. It now also catches code without a code block: loops and branches, `lambda`, arrow functions, `print(`/`console.log(`, `return`, assignments such as `a, b = b, a + b` and `+=`, `==`, shell commands, spreadsheet formulas (`=A1+A2`, `=SUM(`), R `<-`, and indented C-style lines. An answer with code gets the same handling as before (the model retries once, then the question fails). It was tested on 15 kinds of proposal text that must pass ("Area = 5 ha", "For each village:", "Rs 2,00,000 per pond; labour 400 days;", Hindi, nested lists) and on all 8,542 strings saved in `out/llm_test` and `out/api`. Its only hits there were the filtering code from the `web_search_20260318` test, which is tool input, not an answer.
- Known gaps: code described in words (for example "in cell A3 add the two cells above"), and pseudo-code in plain sentences.
- **Layers 2–4 — Open**, to think about later.

### Commons Connect screen prompts (2026-12-23) — Agriculture built; groundwater and surface waterbodies built, not committed (2026-12-30)

- One prompt per screen, in `app/prompts/screens/cc/`, written one at a time. The agriculture prompt covers both steps of the screen: understanding the place, and planning.
- The AI does not see the map, the pin, the Site Analysis values or the CLART class at a point. It asks for them, and uses them when the question gives them.
- The farm pond site guidance and the CLART colours come from the Commons Connect app's own text and legend.
- Shares of single, double and triple cropping are of all land ever cropped (`sum_area`), the same as the app's chart.
- The groundwater prompt covers the water balance map and its colours, "Water Balance Analysis", then repairs (CLART or terrain map, drainage lines, NREGA works) and a new recharge structure (stream order and natural depression maps with their colours, Site Analysis).
- The surface waterbodies prompt covers the "% area with water" graph (kharif, kharif-rabi, kharif-rabi-zaid), its years, the waterbody's size (the app shows acres, our data is in hectares) and proposing maintenance. The app should ask from a waterbody session; a micro-watershed session has only totals.
- **Open:** the groundwater screen's graphs are by fortnight, but the AI has only yearly and seasonal values, and says so when asked.
- **Open:** a downloaded block is never refreshed, so the AI's figures can be older than the app's. Masalia, downloaded on 2026-12-08, stops at 2024-25, while the app shows 2025-26 and corrected runoff for earlier years.
- **Proposed:** the app sends the Site Analysis values, the CLART class and the selected year with the question.

### All CoRE Stack data goes to the AI (2026-12-23) — Built, not committed

- `/diagnose` sends every dataset in the block's downloaded file, not a fixed list, so answers rest on more data. Datasets CoRE Stack adds later are included too, and need a section in the field guides.
- Only rows that hold nothing but nulls are left out.
- The CoRE Stack MCP is not used: it reads the same data, and a call per question adds time. **Proposed:** read CLART and the Site Analysis values at the pin from GeoServer.

### Only answered questions go to the AI (2026-12-30) — Built, not committed

- A follow-up question is sent to the AI only once the user has answered it. Before, every applicable question was sent, answered or not (about 35 for a typical micro-watershed, 23,000 characters).
- SEFT 0.5.10 adds `validation`, questions for checking its analysis with the community. They are never sent: our API has no way to answer them. If we add one later, the same rule applies.
- The app still gets all its follow-up questions; only what the AI sees has changed. Commons Connect questions still go only when `include_commons_connect` is `true`.

### Out-of-scope questions — Built

They are not saved as turns, so they never reach the context of later questions; the server only counts them per session and logs them. The reply is the server's own text, not the model's, so nothing a crafted question gets out of the model is shown.

## SEFT

### The SEFT library (2026-12-21; version 0.5.8 from 2026-12-22)

- Our app does not patch or replace SEFT code, not even in memory while running. What SEFT needs is installed through its own options (for example `core-seft[impact]`, which brings scikit-learn).
- SEFT's list of blocks is a copy bundled with the library and is out of date (for example, Jamtara has Fatehpur and Narayanpur in CoRE Stack, but only Jamtara and Nala in SEFT's copy). **Approved:** this is fixed in the SEFT library itself, not worked around in our app.
- **Open:** whether our app should correct the capitals in names (`jharkhand` → `Jharkhand`) before calling SEFT. Today such a request returns `404 entity_not_found`.

### New-pond impact (2026-12-18) — Removed (2026-12-22)

**Removed on 2026-12-22, before it was committed:** we don't need waterbody impact for now, so both desilting and new-pond impact are out of the code, the API and the docs, and the pin is back to plain `core-seft` (no `[impact]`, so no scikit-learn). The code and its tests are saved in `out/backup_before_impact_removal/` (on the development machine only; `out/` is not in git). What was decided is kept below for when it comes back.

| Decision | Detail |
| --- | --- |
| Source | SEFT only. The waterbody atlas is a reference to compare with, never a data source. |
| Status | No new status: a new pond's session stays `preparing` until its impact is ready, then everything is returned at once. |
| Data | The whole district plus five fixed reference blocks (Chandwad, Daund, Ambejogai, Anugul, Mudigere), because SEFT compares a pond with ponds of its district that were not built yet. |
| Where | Its own folder (`<data>/new_pond/data`) and its own process, which exits afterwards. In the main folder, SEFT would load the whole district (up to 2 GB) for every later analysis there. |
| Saved results | One file per district. Worked out again when the SEFT version changes, or after 24 hours if some blocks could not be downloaded. |
| Failure | The analysis is returned with `new_pond: null`; a new session tries again after 5 minutes. |
| Response | `impact` has two parts, `desilting` and `new_pond`; it is `null` when both are missing. |

Measured: first open of a new pond takes about 4 minutes (Godda) to 6 minutes (Nashik), later opens under a second. Same verdict as the atlas for 3,699 of 3,887 ponds in Nashik and 206 of 241 in Godda.

**Open:**

- Preparing districts in advance (for example at night), so no user waits for the first open.
- When CoRE Stack data is refreshed, the district's saved new-pond file must be deleted too.

### Memory and disk (2026-12-01) — Approved, not built

SEFT never clears what it keeps: downloads stay on disk forever and each process keeps every district it has loaded in memory. We need a refresh of downloaded data, a cleanup of unused data on disk, and a memory limit for the analysis processes (for example, restart a process once it passes about 2.5 GB).

## Sessions and storage

### Where sessions live (2026-12-04) — Approved

Sessions stay in server memory until the `/diagnose` question loop is finished, then move to Postgres. Whether Redis is used at all is not confirmed. *Updated by "Login and saved sessions" below.*

### Login for `/diagnose` (2026-12-22) — Built, not committed

- The token comes in `Authorization: Bearer <JWT>` and is checked on every question with CoRE Stack's `GET /api/v1/auth/verify/`, which also returns the user. No cache: the check took about 16 ms on the development machine.
- Settings: `CORE_STACK_AUTH_URL` (address only) and `CORE_STACK_PLATFORM_KEY`, both in `.env`. Without them, or when CoRE Stack doesn't answer, questions are refused (`503`), never let through.
- The first question ties the session to the user id CoRE Stack returned; the app never sends that id. Only the id is kept, not the name or username (a phone number).
- Another user's token on a tied session is refused (`403 not_session_owner`) and nothing is deleted: neither this session nor any saved one. Deleting would let any logged-in user who learns a session id wipe that chat. (2026-12-22)
- The daily search limit counts per CoRE Stack user id, not per `X-User-Id`.
- It applies to every app, Commons Connect included.

### Saved chats (2026-12-23) — Built, not committed

- One table, `ask_sessions`, in the CoRE Stack backend's Postgres (`DB_HOST`, `DB_PORT`, `DB_NAME`, `DB_USER`, `DB_PASSWORD` in `.env`). Created on first use. Columns: `session_id`, `user_id`, `platform`, `created_at`, `updated_at`, `data`.
- `data` holds the place, language, options, follow-up answers and the whole chat. SEFT's analysis (about 200 KB) and the place's data are not saved; they are worked out again when the chat is opened, so they can differ after a data or SEFT update.
- Saved from the first answered question on. If the database is down, the user still gets the answer, and the next save writes the whole chat.
- `GET /v1/sessions?platform=…` lists the logged-in user's chats of **one app**: KYL chats in KYL, Commons Connect chats in CC. **Later:** starting a chat in one app and continuing it in the other. Only the list separates them; a session already opens by its id from either app.
- Sessions leave memory after 24 hours without use (`SESSION_TTL_S`).
- Chats are kept without a time limit, and users can't delete them yet.
- **To do on EC2 after the local tests:** let the container reach Postgres (`listen_addresses`, `pg_hba.conf`), and set the database and login settings in the server's `.env`.

### A model per user (2026-12-24) — Approved, being planned

- A table maps each CoRE Stack user to an LLM model. A user without a row gets one on demand, with `claude-haiku-5-5`. To give someone a better model, change their row in the database.
- **Proposed:** table `ask_users` (`user_id` primary key, `model`, `created_at`, `updated_at`), read on every question so a change needs no restart. Only models on an allowed list are used; anything else, or a database that is down, means the default model.
- **Open:** whether the table overrides the `provider` sent with `/diagnose` (recommended: yes), and which models are allowed.

### Login and saved sessions (2026-12-21) — Approved; built (above)

- KYL gets a login. Only logged-in users can chat (`/diagnose`).
- `/diagnose` takes the user's JWT. Before answering, the server checks the token with a CoRE Stack API endpoint and fetches the user's details.
- On a session's first `/diagnose`, the CoRE Stack user id is tied to the session. On every later `/diagnose`, the server fetches the user details again and compares the user id. If it doesn't match, the session is ended. **Replaced (2026-12-22):** the call is refused and the session kept.
- Postgres, two tables: a user-details table (`session_id` primary key, `user_id`) and a session table (`session_id`, `data`: the session JSON with the questions and answers), so a logged-in user can go back to an earlier session.
- **Replaced (2026-12-23):** one table instead of two, `sessions` (`session_id` primary key, `user_id` indexed, `created_at`, `updated_at`, `data`), because each session has exactly one user. A `users` table can come later if we store something per user; nothing is planned.
- Where (2026-12-23): in the CoRE Stack backend's existing Postgres database, which runs on the same EC2 instance as our container; no Postgres container of our own. Its login details go in `.env` only.
- Only logged-in users' sessions go to the database. Other sessions stay in memory and expire after a time limit.
- Creating a session (`POST /v1/sessions`) stays open, with no login: users log in only when they want to chat. (2026-12-21)
- Reading a session (`GET /v1/sessions/{id}`) and its follow-ups stay open to anyone with the session id, even when it has a chat; not worth more protection for now. (2026-12-22)
- Logged-in users get an API that lists their earlier chats, and can continue one where they left off. (2026-12-22)
- **Open:** how long chats are kept, and deleting them.

### When a session ends (2026-12-08) — Approved

A session ends after a period of inactivity; there is no call to close it. **Built (2026-12-23):** after 24 hours without any call on it (`SESSION_TTL_S=86400`) it leaves memory; saved chats can still be opened.

### One question at a time (2026-12-08) — Approved

KYL never sends two questions on one session at the same time, so sessions need no lock for now.

### One server worker — Built

The API runs with one uvicorn worker: sessions are in memory, and each worker would start its own SEFT processes.
