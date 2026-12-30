# Task: add the Ask CoRE Stack chat to Commons Connect

You are working in the **Commons Connect** repo (Vite, React 18, Zustand, Tailwind, `react-i18next`; plain JavaScript, no TypeScript). Add a **Chat** tab next to the existing graphs in the Analyze sheet, and connect it to the Ask CoRE Stack API described here.

The API is already built. Do not change it, and do not invent endpoints or fields that are not in this file.

## 1. What to build

On three screens, the Analyze sheet gets two tabs:

- **Analysis**: the graphs that are there today, unchanged. They keep loading from GeoServer.
- **Chat**: the user asks questions about the place they tapped and gets answers from the AI.

| Screen | Component today | `entity.kind` | Id of the tapped place | `screen` value |
|---|---|---|---|---|
| Groundwater | `src/components/analyze/GroundwaterAnalyze.jsx` | `mws` | `MainStore.selectedResource.uid` | `groundwater` |
| Agriculture | `src/components/analyze/AgricultureAnalyze.jsx` | `mws` | `MainStore.selectedResource.uid` | `agriculture` |
| Surface waterbodies | `src/components/analyze/SurfaceWaterbodyAnalyze.jsx` | `waterbody` | `MainStore.selectedResource.UID` (upper case) | `surface_waterbodies` |

These components are chosen in `renderBody()` in `src/components/BottomSheet.jsx`. Wrap them there, so the tabs are written once.

Build Groundwater first, check it works, then add the other two.

**Not part of this task:** the Site Analysis sheet, the planning steps, the ODK forms, answering CoRE Stack's follow-up questions, and showing the API's `analysis`.

## 2. Order of API calls

```text
User opens Analyze            -> no API call; graphs load from GeoServer as today
User opens the Chat tab       -> 1. POST /v1/sessions                        (no login token)
   status "preparing"         -> 2. GET  /v1/sessions/{session_id}, repeated (no login token)
   status "ready"             -> enable the question box
User sends a question         -> 3. POST /v1/sessions/{session_id}/diagnose  (login token needed)
User sends the next question  -> only call 3 again, with the same session_id
```

Reuse of a session:

- Same place again (tab switched, sheet closed and reopened): reuse its `session_id` and messages. Do not create a new one.
- Another place tapped: create a new session for it.
- Keep sessions in memory, keyed by kind and id, for example `mws:12_318817`.
- If an answer arrives after the user has moved to another place, add it to the chat it belongs to, not to the one on screen.

## 3. Settings

Add to `.env` and `.env.example` (leave the values empty in `.env.example`):

```bash
VITE_ASK_API_URL = ""    # e.g. http://localhost:8000, no slash at the end
VITE_ASK_API_KEY = ""    # the key issued to Commons Connect
```

Do not write either value in the code. If one is missing, the Chat tab shows "Chat is not available" and nothing else breaks.

## 4. Headers

| Header | Value | Sent with |
|---|---|---|
| `Content-Type` | `application/json` | every call |
| `X-API-Key` | `VITE_ASK_API_KEY` | every call |
| `X-User-Id` | `String(authService.getUserId())` | every call; must stay the same for a session |
| `Authorization` | `Bearer ${authService.getAccessToken()}` | `/diagnose` and the chat list only |

Use plain `fetch` for these calls, not `authService.makeAuthenticatedRequest`: that one can go through the Flutter app, and it sends the token with every request.

### Adding the login token

The user is already logged in through the Flutter app, which gives this app a CoRE Stack access token. Do not build a login screen and do not ask for a password. Read the token with `authService` and send it in the `Authorization` header:

```http
POST /v1/sessions/f122c7096a864a0e97063bc9939985a9/diagnose
Content-Type: application/json
X-API-Key: <VITE_ASK_API_KEY>
X-User-Id: 165
Authorization: Bearer <access token>
```

The value is the word `Bearer`, one space, then the token, with no quotes. Send the **access** token, not the refresh token. Never put it in the URL or the body.

Reference code for `src/services/askCoreStack.js`:

```js
import authService from "./authService";

const BASE_URL = import.meta.env.VITE_ASK_API_URL;
const API_KEY = import.meta.env.VITE_ASK_API_KEY;

export class AskError extends Error {
  constructor(code, message, status) {
    super(message);
    this.code = code;
    this.status = status;
  }
}

async function request(path, { method = "GET", body, token, timeoutMs = 30000 } = {}) {
  const userId = authService.getUserId();
  if (userId == null) throw new AskError("missing_user_id", "No user id");

  const headers = {
    "Content-Type": "application/json",
    "X-API-Key": API_KEY,
    "X-User-Id": String(userId),
  };
  if (token) headers.Authorization = `Bearer ${token}`;

  let response;
  let data;
  try {
    response = await fetch(`${BASE_URL}${path}`, {
      method,
      headers,
      body: body ? JSON.stringify(body) : undefined,
      signal: AbortSignal.timeout(timeoutMs),
    });
    data = await response.json();
  } catch {
    throw new AskError("network_error", "Could not reach the server", response?.status);
  }
  if (!response.ok) {
    throw new AskError(data?.error?.code ?? "http_error", data?.error?.message ?? "", response.status);
  }
  return data;
}

// Calls 1 and 2 need no token
export const createSession = (body) => request("/v1/sessions", { method: "POST", body });
export const getSession = (id) => request(`/v1/sessions/${id}`);

// Call 3 needs the token. An expired one is refreshed once.
export async function askQuestion(sessionId, question, screen) {
  await authService.waitForAuth();
  const send = (token) =>
    request(`/v1/sessions/${sessionId}/diagnose`, {
      method: "POST",
      body: { question, screen, provider: "claude" },
      token,
      timeoutMs: 180000,
    });

  const token = authService.getAccessToken();
  if (!token) throw new AskError("login_required", "Log in to ask questions", 401);

  try {
    return await send(token);
  } catch (error) {
    if (error.code !== "invalid_token") throw error;
    let fresh;
    try {
      fresh = await authService.refreshToken();
    } catch {
      throw error; // no refresh available: show the login message
    }
    const newToken = fresh?.access_token || fresh?.access;
    if (!newToken || newToken === token) throw error;
    return send(newToken);
  }
}
```

- Read the token just before each question. Do not keep a copy in the store or in a component, because it can change.
- After a refresh, use the token that `refreshToken()` returns, as above. `getAccessToken()` can still give the old one from `window.flutterAuth`.
- Wait for `authService.waitForAuth()` before call 1 too, because `X-User-Id` comes from the login data.
- The token decides who owns the chat. A session belongs to the user who asked its first question.

**In local development** there is no Flutter app, so click **Dev Auth** and paste login data of this shape, with a real token and the user's real id:

```json
{
  "access_token": "<access token from a CoRE Stack login>",
  "refresh_token": "<refresh token>",
  "user": { "id": 165, "first_name": "Test", "last_name": "User" }
}
```

The token must come from the same CoRE Stack backend that the API server checks tokens with. A token from another one gives `invalid_token`.

## 5. Call 1: create the session

`POST /v1/sessions`

```json
{
  "platform": "CC",
  "language": "en",
  "entity": {
    "kind": "mws",
    "state": "Jharkhand",
    "district": "Jamtara",
    "block": "Narayanpur",
    "mws_id": "12_318817"
  }
}
```

For a waterbody:

```json
{
  "platform": "CC",
  "language": "en",
  "entity": {
    "kind": "waterbody",
    "state": "Jharkhand",
    "district": "Godda",
    "block": "Basantrai",
    "waterbody_id": "4327989"
  }
}
```

- `platform` is always `"CC"`.
- `language` is `"en"` or `"hi"`: use `i18n.language`, and `"en"` for anything else. It is fixed for the session.
- Send ids as strings. Send only the id that belongs to the `kind`.
- For `state`, `district` and `block`, see section 9. **Do not send `MainStore.blockName`.**

Response `201`:

```json
{
  "session_id": "f122c7096a864a0e97063bc9939985a9",
  "status": "ready",
  "analysis": { "...": "large object, not needed for the chat" },
  "block_analysis": null,
  "block_patterns": null,
  "error": null
}
```

`status` is one of:

| `status` | What to do |
|---|---|
| `ready` | Enable the question box |
| `preparing` | The server is downloading this block's data. `analysis` is `null`. Go to call 2 |
| `failed` | Show `error` and a **Try again** button that does call 2 |

Do not store `analysis`. Keep only `session_id`, `status` and `error`.

## 6. Call 2: wait until it is ready

`GET /v1/sessions/{session_id}`, no body. Only when the status is `preparing`.

- Every 5 seconds; after 2 minutes, every 15 seconds.
- Stop on `ready`, on `failed`, after 35 minutes, or when the sheet closes. Start again if the user comes back to the chat.
- Meanwhile keep the question box disabled and show "Preparing data for this area. This can take a few minutes."
- After a failure the server waits 5 minutes before it tries again. If **Try again** still returns `failed`, show "Please try again in a few minutes".

The response has the same `status` and `error`, plus the messages so far:

```json
{
  "session_id": "f122c7096a864a0e97063bc9939985a9",
  "status": "ready",
  "error": null,
  "turns": [
    { "role": "user", "text": "Why was the water balance negative in 2018-19?", "at": "2026-12-30T11:03:28Z" },
    { "role": "assistant", "text": "The main cause was a very weak monsoon. …", "at": "2026-12-30T11:03:28Z", "sources": [], "based_on": ["core_stack"], "screen": "groundwater" }
  ]
}
```

(Shortened: the real response has more fields. Ignore them.)

## 7. Call 3: ask a question

`POST /v1/sessions/{session_id}/diagnose`

```json
{
  "question": "Why was the water balance negative in 2018-19?",
  "screen": "groundwater",
  "provider": "claude"
}
```

- `question`: 1 to 1000 characters.
- `screen`: from the table in section 1. Any other value is refused.
- `provider`: always `"claude"`.

Response `200`:

```json
{
  "session_id": "f122c7096a864a0e97063bc9939985a9",
  "reply": {
    "turn_index": 1,
    "question": "Why was the water balance negative in 2018-19?",
    "answer": "The main cause was a very weak monsoon. In 2018-19 the water balance was about -6 mm …\n\n- **Rainfall:** about 900 mm in 2018-19, against about 1,200 mm in 2017-18 …",
    "sources": [],
    "based_on": ["core_stack"],
    "search": { "used": false, "limit_reached": false, "remaining_today": 20 },
    "pattern_ids": ["groundwater.water_balance_deficit"],
    "in_scope": true,
    "screen": "groundwater"
  }
}
```

When the AI searched the web, `sources` holds the pages, and the answer refers to them as `[1]`, `[2]`:

```json
"sources": [
  { "id": 1, "title": "Drought hit", "url": "https://www.downtoearth.org.in/environment/drought-hit-33030", "site": "downtoearth.org.in", "date": "2024-12-11" }
]
```

How to show it:

- `answer` is markdown. Add `react-markdown` for it. Do not allow raw HTML.
- `sources`: list as "1. title, site (date)", opening in a new tab. `date` can be `null`. Hide the list when it is empty.
- `in_scope: false`: show the answer as usual. The server does not save that question, so it will be missing if the chat is loaded again.
- `search.limit_reached: true`: add a small note, "Daily web search limit reached".
- Never show `pattern_ids` to the user.

While waiting:

- An answer usually takes 5 to 30 seconds, sometimes more than a minute. Show a loader and set the timeout to **180 seconds**.
- Allow only one question at a time per session. Keep the send button disabled until the answer or an error arrives.
- If the call fails, keep the user's question so they can send it again.

## 8. Errors

Every error has this body. Decide by `error.code`, **never by the status alone**: a wrong API key is also a 401.

```json
{ "error": { "code": "login_required", "message": "Log in to ask questions" } }
```

| `code` | Status | What to do |
|---|---|---|
| `login_required` | 401 | Show "Please log in to ask questions" |
| `invalid_token` | 401 | Refresh the token once and send the question again, as in section 4. If it fails again, show the login message |
| `invalid_api_key` | 401 | Setup problem. Show "Chat is not available" |
| `missing_user_id` | 400 | No user id was sent. Treat as not logged in |
| `not_session_owner` | 403 | Forget this session, create a new one, send the question once more |
| `session_not_found` | 404 | Same as above |
| `entity_not_found` | 404 | Show "No data found for this place" |
| `district_preparing` | 409 | Go back to call 2 |
| `validation_error` | 422 | Show `message` |
| `provider_unavailable` | 422 | Send the question again without `provider` |
| `llm_error` | 502 | Show "Couldn't get an answer. Please try again" |
| `auth_unavailable`, `history_unavailable` | 503 | Show "Please try again". Do not log the user out |
| anything else, or no JSON body | any | Show "Something went wrong. Please try again" |

Send a question again by itself at most once.

## 9. Place names: read this before you write call 1

The API needs the state, district and block names. Two things in the app get in the way:

1. **Block:** `Homepage.jsx` turns `block_name` from the link into lower case with underscores (`narayanpur`) before storing it, because GeoServer needs that. The API answers `404 entity_not_found` for that form. It needs the block's normal name with its capitals: `Narayanpur`.
2. **State:** the app does not have it. The link to `/maps` has only `dist_name`, `block_name`, `block_id` and `language`.

What to do:

- In `src/store/MainStore.jsx`, add `stateLabel`, `districtLabel` and `blockLabel` with setters.
- In `Homepage.jsx`, where `districtName` and `blockName` are set, also store the **unchanged** link values: `state_name`, `dist_name` and `block_name`. `state_name` is a new link parameter that the Flutter app will send.
- Use the three labels only for the chat API. Leave `districtName` and `blockName` as they are: GeoServer and other calls depend on them.
- If one of the labels is missing, show "Chat is not available for this area". Do not guess the state and do not write one in the code.
- Add `state_name` to the example link in `README.md`.

To test in a browser:

```text
http://localhost:5173/maps?state_name=Jharkhand&dist_name=Jamtara&block_name=Narayanpur&block_id=<block_id>&language=en
```

## 10. Suggested files

| File | Purpose |
|---|---|
| `src/services/askCoreStack.js` | The API calls, headers, timeout, and one error class with `code`, `message` and `status` |
| `src/store/AskChatStore.jsx` | Chats by place: `sessionId`, `status`, `error`, `messages`, `pending` |
| `src/components/analyze/AskChat.jsx` | The chat: messages, loader, question box, errors |
| `src/components/analyze/AnalyzeTabs.jsx` | The Analysis and Chat tabs around the existing component |

Change `BottomSheet.jsx`, `Homepage.jsx`, `MainStore.jsx`, `.env.example`, `README.md`, `package.json` and the translation files `src/i18n/locales/en/translations.json` and `src/i18n/locales/hn/translations.json`. All new text on screen goes through `t()`, in both languages.

Look and layout: follow the existing sheet (colours `#592941` and `#D6D5C9`, rounded cards). It runs inside a phone app, so the question box must stay visible above the keyboard, and the message list must scroll by itself. Always open the sheet on the Analysis tab.

Suggested first questions, shown while the chat is empty; tapping one sends it:

| Screen | Questions |
|---|---|
| Groundwater | "How is the water balance here over the years?", "Which was the worst year, and why?", "Which recharge structures suit this area?" |
| Agriculture | "Which years had drought here?", "Is double cropping increasing?", "Which irrigation works suit this area?" |
| Surface waterbodies | "How well does this waterbody hold water?", "Is it holding less water than before?", "What maintenance does it need?" |

The AI cannot see the map, the pin or the year on the slider. Add a small hint near the question box: "Mention the year in your question".

## 11. Later, not now: earlier chats

`GET /v1/sessions?platform=CC&limit=10&offset=0`, with the login token, lists the user's saved chats:

```json
{
  "chats": [
    {
      "session_id": "2488eb1a4e104c13b98fbbe3fccc11ef",
      "platform": "CC",
      "entity": { "kind": "mws", "state": "Jharkhand", "district": "Jamtara", "block": "Narayanpur", "mws_id": "12_318817", "waterbody_id": null, "village_id": null, "type": null },
      "first_question": "Why was the water balance negative in 2018-19?",
      "n_questions": 1,
      "created_at": "2026-12-30T11:03:20Z",
      "updated_at": "2026-12-30T11:03:28Z"
    }
  ],
  "has_more": false
}
```

To open one, call `GET /v1/sessions/{session_id}`, show its `turns`, and go on with call 3. Do not build this now, but keep the store simple enough to add it.

## 12. Security

- Never print the token, the API key or the login data to the console.
- `src/services/authService.js` prints the full login data today, token included: the "Auth loaded from" log in `resolveOnce`, and the log in `setDevAuthData`. Remove the data from both messages.
- Do not save the token or the chat in `localStorage`.

## 13. Done when

- [ ] Opening Analyze makes no call to the chat API; opening the Chat tab makes exactly one `POST /v1/sessions`.
- [ ] Switching tabs, or closing and reopening the sheet for the same place, creates no second session and keeps the messages.
- [ ] Tapping another place starts its own chat, and a late answer lands in the right one.
- [ ] A second question uses the same `session_id`.
- [ ] `preparing`, `failed`, and every error in section 8 show a clear message and never a blank sheet.
- [ ] An expired token is refreshed once, and the question is not lost.
- [ ] A wrong API key does not show a login message.
- [ ] The existing graphs, forms and GeoServer layers work as before.
- [ ] All new text appears in English and Hindi.
- [ ] `npm run build` passes, and `npm run lint` shows no new problems.

"Use Mock Auth Data" in the app gives a made-up token, so `/diagnose` will answer `invalid_token` with it. To test real answers, paste real login data in **Dev Auth**.

The API server must list the app's address (for local work `http://localhost:5173`) in its `CORS_ORIGINS`. If the browser shows a CORS error, that is a server setting: report it, do not work around it in the app.
