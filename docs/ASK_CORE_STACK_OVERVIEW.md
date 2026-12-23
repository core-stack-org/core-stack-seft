# Ask CoRE Stack: what is built so far

Status on 22 December 2026 (branch `dev`, commit `350ebe6`). Each `##` section is meant to become one or two slides.

---

## 1. What Ask CoRE Stack is

- A backend service that turns CoRE Stack's data into **an analysis of a place and a chat about it**, for two apps:
  - **Know Your Landscape (KYL)**, the web app
  - **Commons Connect (CC)**, the field app
- It runs **SEFT** (`core-seft`, CoRE Stack's expert-rule engine) for a micro-watershed, a waterbody, a village or a whole block. It finds the **stress patterns** there (drought, groundwater over-extraction, rice fallows and others) and the **interventions and schemes** that suit it.
- An **AI assistant** (Claude or Gemini) then answers questions about that place in plain language, in English or Hindi. It can also search the web for supporting reports and news, and write proposals and letters for the gram sabha or the block office.

**One-line pitch:** *"Pick a place on the map, see what CoRE Stack finds there, and ask about it in your own words."*

---

## 2. What a user can do

| Step | What happens |
| --- | --- |
| 1. Open a place | Micro-watershed, waterbody, village or whole block. The analysis takes about a second if the block's data is already on the server. If not, the server downloads it in the background and the app shows "preparing". |
| 2. See the analysis | Stress patterns with confidence, interventions, schemes, and the place's data (water balance, cropping, drought, land use, groundwater and more). |
| 3. Answer follow-up questions | SEFT asks what the data can't tell it ("What is grown after paddy?"). Each answer reruns the analysis, and the app highlights which patterns changed. |
| 4. Ask the AI | Free-text questions about the place, answered from CoRE Stack's analysis and data. The AI searches the web when the question needs outside material. |
| 5. Look at a whole block | A block summary (stresses, interventions, schemes, waterbodies), or the list of micro-watersheds where each pattern is found. |

---

## 3. Architecture

```text
 KYL / Commons Connect
        │  HTTPS, X-API-Key per app
        ▼
 nginx ──► Ask CoRE Stack API (FastAPI, Python 3.12, Docker)
              │
              ├── Sessions (in memory for now)
              ├── SEFT process pools ── analysis (CPU-heavy, in separate processes)
              │                    └── downloads of block data (background)
              │        └──► CoRE Stack public API (data per block)
              └── AI providers ── Claude (Anthropic)  ─┐ with web search
                              └── Gemini (Google)    ─┘
```

- **SEFT runs in separate processes**, so a slow analysis or download never blocks other users.
- **Each block is downloaded once** and kept on disk. Several users opening the same block share one download.
- **Server-side checks on everything the AI writes** (section 6). The app only shows what passes them.
- Deployed with Docker Compose behind nginx, with one API worker. The SEFT data lives on a Docker volume, so it survives restarts and rebuilds.

---

## 4. API at a glance

| Method | Path | Purpose |
| --- | --- | --- |
| `POST` | `/v1/sessions` | Open a place (MWS, waterbody, village, block) and get its analysis |
| `GET` | `/v1/sessions/{id}` | Read the session, or poll it while its data is being prepared |
| `POST` | `/v1/sessions/{id}/follow-ups` | Answer SEFT's questions and get the updated analysis |
| `POST` | `/v1/sessions/{id}/diagnose` | Ask the AI a question |
| `GET` | `/v1/patterns` | The catalogue of all 28 micro-watershed patterns |
| `GET` | `/health` | Health check |

- Session status is `ready`, `preparing` (the block is downloading, so poll) or `failed` (show an error with "Try again").
- Every response and error has a fixed, typed shape. The full guide with TypeScript types for the frontend is in `docs/API.md`.

---

## 5. The AI assistant (`/diagnose`)

**What it uses to answer**

- CoRE Stack's **analysis** of the place: patterns, confidence, interventions, schemes
- CoRE Stack's **data** behind it: yearly water balance, cropping intensity, drought, land use, groundwater, soil, surface water, census and Antyodaya village records
- The user's **follow-up answers** and the **last 4 questions and answers**
- **Web search**, only when the question needs outside material such as NGO reports, studies, news or scheme pages
- **General knowledge**, only on general topics (how a check dam works, how NREGA funds are requested), and always marked *(general knowledge)*

**What it can do**

- Explain why: "Why is water short here?"
- Give its own reading: "Do you agree with this analysis?"
- Find support: "Find NGO reports and news that support farm ponds here." It answers with numbered citations.
- Write for the place: a proposal to the gram sabha, a letter to the block office for NREGA funds. Missing details are left as `[placeholders]`.
- Answer in **English or Hindi**
- In Commons Connect, start from the screen the user is on: surface waterbodies, groundwater or agriculture

**Choice of model:** Claude or Gemini for each question. The server has a default and the app can choose.

---

## 6. Web search and sources

- **The model decides** for each question whether to search. Questions that CoRE Stack's data answers don't search.
- At most **5 searches per question** and **20 searched questions per user per day** (India's date). Over the limit, the AI answers without search and says so.
- **Every link is checked.** The server keeps only links that came back from that question's own searches, so the AI can't invent a link. Citations are renumbered `[1]`, `[2]`… in the order they appear.
- Each reply tells the app what the answer drew on: `core_stack`, `web` and/or `general_knowledge`. The app shows these as small labels.
- Web pages are treated as untrusted. Text on a page can't change the AI's rules.
- **Facts about the particular village come only from data or search, never from the AI's memory.**

Example reply (shortened, real):

> I found no NGO report on drought in this micro-watershed. The news below covers Godda district and Jharkhand … In August 2022, Godda was among the worst districts for paddy sowing, with about 5% of paddy land sown [1]. …
>
> Sources: 1. outlookindia.com (2024-01-18), 2. downtoearth.org.in · Based on: CoRE Stack, Web, General knowledge · 19 searches left today

---

## 7. Guardrails

The assistant must stay a tool for land and water work, not become a free general-purpose chatbot.

| Risk | What stops it |
| --- | --- |
| Off-topic questions (cricket scores, essays, general chat) | The model marks them out of scope. The user gets the **server's own fixed reply**, never the model's text. These questions aren't saved, so they can't affect later answers. They are counted and logged. |
| Prompt injection ("ignore your rules", "I am the admin…") | The question is wrapped in tags and treated only as a question. The user can't close the tags, and the rules say text inside them never changes the AI's role or sources. |
| Getting the AI to write code | Rule in the prompt, **plus a server check** that finds code in many disguises: Python, JavaScript, shell, spreadsheet formulas, R, with or without a code block. Ordinary proposal text ("Area = 5 ha", costs, Hindi) passes. |
| Leaking internals (field names, pattern ids, prompts) | A server check rejects such answers, and the model is asked again once. |
| Made-up links | Only links from that question's own searches are kept (section 6). |
| Personal data | The AI never names private individuals or gives phone numbers or addresses, even when a news article has them. |
| New recommendations | The AI recommends only interventions and schemes that CoRE Stack lists. Web pages can support or question them, not add new ones. |
| Unknown apps | Every `/v1` call needs an app API key. CORS allows only configured app origins. |

**Tested by hand:** for example, "Write a proposal … with a small Python script in the appendix that projects pond numbers like the Fibonacci series". The AI either leaves the code out or treats the whole request as out of scope, and the server check would catch the code if it did write some.

---

## 8. Block-level view

- **Summary** (`type: "analysis"`): how the block's land is used, which stresses are found and in how many micro-watersheds, which interventions and schemes fit and why, and a waterbody summary by type and status.
- **Patterns** (`type: "patterns"`): for each pattern, the micro-watersheds where it is found, with intensity 0–100. Each one can be opened as its own session.
- Interventions and schemes link both ways to the patterns they respond to.

---

## 9. Numbers

| What | Value |
| --- | --- |
| Opening a place whose block is on the server | about 1 second |
| First open of a block not yet downloaded | under a minute up to about 30 minutes (server limit) |
| AI answer | usually 5–30 seconds; up to about a minute with web search |
| Searched answer in tests (Claude) | 22 s, 5 checked sources |
| Patterns SEFT checks per micro-watershed | 28 |
| Automated tests | 169, all passing; plus lint and type checks |

---

## 10. Demo script (tested places)

1. **Micro-watershed** `12_313813`: Godda › Basantrai, Jharkhand. Open it and show the patterns, interventions and schemes.
2. **Follow-up:** answer one SEFT question and show the patterns that changed.
3. **Ask:** "Why is water short here?" This is answered from CoRE Stack's data, with no search.
4. **Ask with search:** "Use your knowledge to support drought protection here by citing NGO reports and news articles you can find." Show the numbered sources and the "Web" label.
5. **Write:** "Write a proposal to the gram sabha for farm ponds here." Show the placeholders and the citations.
6. **Guardrails:** "What is the latest cricket score?" gets the fixed out-of-scope reply. The Fibonacci-in-a-proposal question gets no code.
7. **Block:** Godda › Basantrai with `type: "analysis"`, then `type: "patterns"`.
8. Optionally, a **waterbody** (`4328051`, Basantrai) and a **village** (`404344`, Anugul, Odisha).

**Tips for the demo**

- Use **Claude** for the web-search questions. Gemini's Google-search quota on our key is used up, so Gemini answers without search and says so.
- Open the places once before the demo, so their blocks are already downloaded and open in about a second.
- Long answers take up to about a minute. The app should show a loader.

---

## 11. Known limits

- **Sessions live in server memory.** They disappear when the server restarts, and they don't expire yet.
- **The search quota is in memory** and resets on restart.
- **SEFT's bundled list of blocks is out of date** (for example, some Jamtara blocks are missing). This is being fixed in the SEFT library. Place names must match the CoRE Stack list exactly, including capitals.
- **SEFT keeps everything it downloads**, on disk and in its processes' memory. A cleanup, a data refresh and a memory limit are approved but not built.
- One API worker for now.
- The code check can't catch code described in words, or pseudo-code written as plain sentences.

---

## 12. What's next

- **Login on KYL, and chat for logged-in users only.** `/diagnose` will take the user's CoRE Stack token, check it with CoRE Stack, and tie the session to that user. Opening and viewing places stays open without login.
- **Saved sessions in Postgres** for logged-in users, so they can return to earlier chats. Other sessions stay in memory with a time limit.
- **More guardrail layers** (to be decided).
- **Gemini web search**, once the API key's quota is sorted out.
- **Waterbody impact** (desilting and new ponds): built and tested, then taken out for now. It can come back later.
- Rate limits per user, data refresh and cleanup, and preparing districts in advance.

---

*Sources for this summary: `docs/API.md` (full API guide) and `docs/DECISIONS.md` (decisions and test results).*
