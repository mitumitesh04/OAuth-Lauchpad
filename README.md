# OAuth Launchpad - https://o-auth-lauchpad.vercel.app/

OAuth Launchpad is a local developer tool for preparing third-party OAuth integrations. It focuses on the provider-side application setup that must happen before an end user can click a product's “Connect” button.

Given an application name, a public website or developer URL, and an optional use case, the backend searches for OAuth documentation, fetches candidate pages, extracts readable content, validates provider/OAuth relevance, converts retrieved content into source-linked findings, and generates a structured readiness guide. A guide can then be opened as a shareable read-only page or converted into a persisted setup workspace with checklist tasks.

The repository is an MVP. It does not implement end-user OAuth connections, provider app creation, token storage, authentication for Launchpad users, or provider approval submission.

## Implemented capabilities

- App Library with four seeded guides: Google / Gmail, Slack, GitHub, and Notion.
- Searchable UI entry point for investigating an arbitrary public application URL.
- OAuth documentation discovery using the `ddgs` package when available, with a dependency-free DuckDuckGo HTML fallback.
- Direct retrieval of the supplied URL and same-site documentation links.
- HTML, JSON, and documentation-shell text extraction with HTTPX and BeautifulSoup.
- SSRF-oriented URL checks that reject localhost and private IP addresses before research fetches.
- OAuth/provider relevance filtering before a page becomes evidence.
- Claim extraction for redirect URIs, authorization and token endpoints, OAuth flow, credentials, scopes, prerequisites, and verification language.
- Gemini structured-guide generation through Google's Generative Language REST API.
- Configurable primary and fallback Gemini models with retries for transient HTTP errors.
- Evidence-based fallback guide when Gemini is unavailable or returns invalid JSON.
- Source URLs attached to guide claims, setup steps, configuration entries, and permissions.
- Persisted generated guides and checklist task status in SQLite.
- Read-only share pages and separate setup workspace pages.
- Automated backend tests for documentation discovery, linked-page extraction, relevance filtering, source grounding, and multi-provider guide generation.

The current application does not use Supabase/PostgreSQL, OpenRouter, AI Gateway, Playwright, SSE, or a background job queue.

## Architecture

### Components

`frontend/` is a Next.js App Router application. It renders the App Library, investigation form, guide-first share page, setup workspace, and workspace index. Browser/server components call the backend through `frontend/lib/api.ts`. The frontend never receives the Gemini key.

`backend/main.py` exposes the FastAPI API. It validates investigation URLs, invokes the research agent, saves generated guides, creates checklist tasks, and updates task status.

`backend/research_engine.py` is provider-independent. It owns candidate collection, URL canonicalization, safe URL checks, fetching orchestration, provider/OAuth relevance checks, evidence collection, source conversion, and completeness validation. It has no provider-specific URLs.

`backend/research_agent.py` orchestrates the engine and guide generation. It passes retrieved official evidence excerpts to Gemini, requires source URLs from the retrieved set, normalizes the response, and falls back to an evidence-derived guide when an LLM response is unavailable. `provider_profiles.py` contains source-backed seed/fallback profiles for known providers; those profiles are not required by the generic evidence collector.

`backend/search.py` first tries `ddgs`. If that package is missing or produces no results, it queries DuckDuckGo's HTML endpoint with HTTPX. The user-supplied URL is preserved as a candidate, including its path, rather than being reduced to the provider homepage.

`backend/extractor.py` fetches pages with HTTPX, extracts the main/article content, collects same-site links, handles JSON responses, and extracts conservative source-linked OAuth claims. Fetch errors retain their transport reason in research traces.

`backend/database.py` uses SQLite. It stores seeded apps, generated guide JSON, source JSON, and checklist tasks. The schema is JSON-oriented so guide sections can evolve without a migration for every provider field.

### End-to-end flow

```mermaid
flowchart TD
    A[User enters app name, website, and use case] --> B[POST /investigate]
    B --> C[search_docs]
    C --> C1[DDGS search or DuckDuckGo HTML fallback]
    C --> C2[Preserve supplied documentation URL]
    C1 --> D[Candidate URL queue]
    C2 --> D
    D --> E[Canonicalize URL and reject private/local URLs]
    E --> F[HTTPX fetch]
    F --> G[BeautifulSoup / JSON content extraction]
    G --> H[Follow relevant documentation links]
    H --> F
    G --> I[OAuth and provider relevance validation]
    I -->|Rejected| D
    I -->|Accepted| J[Structured claim extraction]
    J --> K[Official evidence set and source URLs]
    K --> L{Gemini configured and available?}
    L -->|Yes| M[Gemini JSON guide generation using retrieved excerpts]
    L -->|No or invalid response| N[Evidence-derived fallback guide]
    M --> O[Source grounding and completeness validation]
    N --> O
    O --> P[SQLite generated_guides and guide_tasks]
    P --> Q[Guide-first share page]
    Q --> R[Setup workspace and persisted task updates]
```

Research runs synchronously inside the `POST /investigate` request. The returned `progress` array represents completed research stages after the request finishes; it is not a live SSE stream.

## Technology stack

| Area | Technology | Use in this repository |
| --- | --- | --- |
| Frontend | Next.js 14 App Router | Pages, server rendering, routing, and development server |
| Frontend | React 18 | UI components and client-side form/workspace state |
| Frontend | TypeScript | Static typing for pages and API calls |
| Frontend | Plain CSS with CSS variables | Layout, typography, colors, tables, forms, and responsive behavior |
| Backend | Python 3.10+ | API and research implementation |
| API | FastAPI | HTTP endpoints and request validation |
| Validation | Pydantic 2 | Investigation and task request schemas |
| HTTP | HTTPX | Provider page retrieval, search fallback, and Gemini REST calls |
| HTML parsing | BeautifulSoup4 | Main-content and link extraction |
| Search | `ddgs` plus DuckDuckGo HTML fallback | Public documentation discovery |
| LLM | Google Gemini Generative Language API | Structured OAuth guide generation when configured |
| Persistence | SQLite | Seeded guides, generated guides, sources, and checklist tasks |
| Server | Uvicorn | Local ASGI server for FastAPI |

## Repository structure

```text
.
├── .env.example
├── .gitignore
├── README.md
├── backend/
│   ├── main.py                  # FastAPI application and routes
│   ├── database.py              # SQLite schema and persistence helpers
│   ├── schemas.py               # Pydantic request models
│   ├── seed.py                  # Four seeded application guides
│   ├── provider_profiles.py     # Source-backed known-provider fallback data
│   ├── search.py                # DDGS and HTML search discovery
│   ├── extractor.py             # HTTP fetch, HTML/JSON extraction, claims
│   ├── research_engine.py       # Provider-independent evidence pipeline
│   ├── research_agent.py        # Gemini orchestration and guide assembly
│   ├── requirements.txt
│   └── tests/
│       ├── test_research_engine.py
│       └── test_research_pipeline.py
└── frontend/
    ├── app/
    │   ├── page.tsx             # App Library dashboard
    │   ├── investigate/page.tsx  # New investigation form
    │   ├── apps/[id]/page.tsx   # Seed app guide
    │   ├── guides/[id]/share/   # Read-only generated guide
    │   ├── guides/[id]/         # Setup workspace
    │   ├── guides/new/          # Convert seed app to workspace
    │   └── workspace/page.tsx   # Generated guide list
    ├── components/Layout.tsx
    ├── lib/api.ts
    ├── package.json
    └── next.config.mjs
```

## Prerequisites

- Windows PowerShell, macOS/Linux shell, or an equivalent terminal.
- Python 3.10 or newer.
- Node.js compatible with the Next.js 14 toolchain and npm.
- Network access from the backend process to provider documentation, DuckDuckGo, and Google's Generative Language API if Gemini is enabled.
- A Gemini API key for LLM guide generation. The application can still create evidence-based fallback guides without it.

## Environment configuration

The repository includes [.env.example](.env.example). Copy it to `backend/.env` for the backend process. Do not put real credentials in `.env.example` or commit `backend/.env`.

```env
GEMINI_API_KEY=
GEMINI_MODEL=gemini-3.5-flash-lite
GEMINI_FALLBACK_MODELS=gemini-flash-lite-latest,gemini-flash-latest
NEXT_PUBLIC_API_URL=http://localhost:8000
DATABASE_PATH=./oauth_launchpad.db
```

| Variable | Required | Description |
| --- | --- | --- |
| `GEMINI_API_KEY` | Optional for fallback mode; required for Gemini generation | Google Gemini API key. It is read only by the backend and never sent to the frontend. |
| `GEMINI_MODEL` | No | Primary Gemini model name. Defaults to `gemini-3.5-flash-lite`. |
| `GEMINI_FALLBACK_MODELS` | No | Comma-separated fallback models tried after transient errors or unavailable models. |
| `NEXT_PUBLIC_API_URL` | Yes for non-default backend URLs | Frontend API base URL. Defaults in code to `http://localhost:8000`. Set this in `frontend/.env.local` when the backend uses another port. |
| `DATABASE_PATH` | No | SQLite path. When running from `backend/`, `./oauth_launchpad.db` resolves to `backend/oauth_launchpad.db`. |
| `RESEARCH_DEBUG` | No | Set to `1`, `true`, or `yes` to include the detailed research trace in an investigation response. The trace contains URLs, counts, relevance decisions, and guide-generation metrics; do not enable it for public responses. |
| `GOOGLE_API_KEY` | Optional compatibility alias | The backend also accepts this name if `GEMINI_API_KEY` is absent. `GEMINI_API_KEY` is the documented variable. |
| `NEXT_DIST_DIR` | No | Optional Next.js build directory override. Defaults to `.next`. |

For the frontend, create `frontend/.env.local` only when the API is not at the default URL:

```env
NEXT_PUBLIC_API_URL=http://localhost:8000
```

The root `.env.example` also contains `NEXT_PUBLIC_API_URL` for convenience, but Next.js is started from `frontend/`, so `frontend/.env.local` is the unambiguous location for frontend-only configuration.

## Installation and local run

### 1. Backend

From the repository root in PowerShell:

```powershell
cd backend
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
python -m pip install -r requirements.txt
Copy-Item ..\.env.example .env
python seed.py
python -m uvicorn main:app --reload --host 127.0.0.1 --port 8000
```

If PowerShell blocks activation, either run:

```powershell
Set-ExecutionPolicy -Scope Process Bypass
```

or invoke the virtual environment interpreter directly:

```powershell
\.venv\Scripts\python.exe -m pip install -r requirements.txt
\.venv\Scripts\python.exe -m uvicorn main:app --reload --host 127.0.0.1 --port 8000
```

The API is then available at `http://127.0.0.1:8000`. FastAPI's interactive schema is at `http://127.0.0.1:8000/docs`.

### 2. Frontend

Open a second terminal:

```powershell
cd frontend
npm install
npm run dev
```

Open `http://localhost:3000`.

If the backend uses port 8001, create `frontend/.env.local` with:

```env
NEXT_PUBLIC_API_URL=http://127.0.0.1:8001
```

Then restart the Next.js development server.

### 3. Production-style frontend check

```powershell
cd frontend
npm run build
npm run start
```

The project currently uses the default Next.js start behavior and does not include a deployment manifest.

## Backend API

All endpoints return JSON. There is no authentication layer. Generated guide IDs are UUIDs.

### `GET /health`

Returns a process health response.

```json
{"status":"ok"}
```

### `GET /apps`

Returns the seeded App Library metadata. Guide JSON is omitted from each row.

```json
[
  {
    "id": "slack",
    "name": "Slack",
    "website": "https://api.slack.com/authentication/oauth-v2",
    "last_researched_at": "2026-12-04T00:00:00+00:00",
    "difficulty": "Medium",
    "active_effort": "1–3 hours",
    "approval_wait": "Not publicly specified"
  }
]
```

### `GET /apps/{app_id}`

Returns the full seeded guide for an app such as `slack`, `github`, `notion`, or `google-gmail`.

### `POST /investigate`

Starts a synchronous investigation for any public HTTP or HTTPS application URL.

Request:

```json
{
  "app_name": "Freshdesk",
  "website": "https://freshdesk.com/",
  "use_case": "Let my agent read and update support tickets."
}
```

Validation rules:

- `app_name`: 2–120 characters.
- `website`: valid Pydantic `HttpUrl`.
- `use_case`: optional, maximum 1,000 characters.
- Localhost, loopback, and private IP URLs are rejected by the API and research engine.

The response contains the generated guide, persisted guide `id`, and completed research-stage progress entries. Relevant guide fields include `provider_overview`, `prerequisites`, `oauth_configuration`, `scopes`, `setup_steps`, `verification`, `blockers`, `sources`, `uncertainties`, `evidence_claims`, and `validation_issues`.

### `POST /guides/from-app/{app_id}`

Copies a seeded App Library guide into `generated_guides`, creates checklist tasks, and returns the generated guide with its new UUID.

### `GET /guides`

Returns generated guide summaries and task completion counts.

```json
[
  {
    "id": "generated-guide-uuid",
    "app_name": "Freshdesk",
    "provider": "Freshdesk",
    "status": "researched",
    "completed_tasks": 0,
    "total_tasks": 5
  }
]
```

### `GET /guides/{guide_id}`

Returns a generated guide plus its persisted `tasks` array. The frontend uses this response for both the read-only share page and setup workspace.

### `PATCH /guides/{guide_id}/tasks/{task_id}`

Updates one checklist task.

Request:

```json
{"status":"complete"}
```

`status` accepts only `pending` or `complete`.

## Research pipeline details

1. `POST /investigate` validates the submitted URL.
2. `search_docs()` searches for OAuth developer documentation and adds the exact supplied URL.
3. The search module falls back to DuckDuckGo HTML if the `ddgs` import fails or returns no results.
4. `collect_evidence()` canonicalizes URLs, deduplicates fragments, rejects private/local addresses, and queues candidates.
5. `fetch_document()` retrieves each page with an 18-second HTTPX timeout and follows redirects.
6. The extractor prefers `main`, `article`, or role-main content, removes navigation/chrome, and collects links. JSON and documentation-shell content are supported.
7. `is_oauth_relevant()` requires OAuth vocabulary and provider identity. Linked scope/permission pages can be accepted when reached from a validated OAuth page.
8. `extract_claims()` emits source-linked claims for OAuth flow, redirect URIs, endpoints, credentials, verification, prerequisites, and code-like scopes.
9. Official evidence is preferred for Gemini context. The prompt includes retrieved excerpts and an allowlist of source URLs; it instructs Gemini not to invent missing facts.
10. Gemini is called through the Google REST endpoint using the configured model and fallback models. Transient 429/5xx responses are retried.
11. The result is normalized, claims are attached, source URLs are validated, and `validation_issues` records incomplete or unsupported sections.
12. If Gemini is not configured or fails, the backend creates an evidence-derived guide. If no evidence was retrieved, known-provider seed profiles or an inconclusive guide are used and the result is marked accordingly.
13. `save_generated()` persists the guide and creates one `guide_tasks` row per setup step.

Set `RESEARCH_DEBUG=1` to inspect the `debug_trace` returned by `POST /investigate`. It records search results, candidate scores, fetch outcomes, extracted content sizes, relevance decisions, claim counts, model input metrics, and guide output validation.

## Troubleshooting

### `WinError 10013` or `WinError 10048` from Uvicorn

Port 8000 may be reserved or already used. Start the backend on another port:

```powershell
cd backend
python -m uvicorn main:app --reload --host 127.0.0.1 --port 8001
```

Then set `NEXT_PUBLIC_API_URL=http://127.0.0.1:8001` in `frontend/.env.local` and restart Next.js.

### Frontend reports a failed fetch or `Failed to fetch`

Confirm the backend responds:

```powershell
Invoke-WebRequest http://127.0.0.1:8000/health -UseBasicParsing
```

If it does, check that `NEXT_PUBLIC_API_URL` matches the backend port and restart the frontend after changing `.env.local`.

### `GEMINI_API_KEY` is missing

The investigation can still run using the evidence-derived fallback. To enable Gemini guide generation, set `GEMINI_API_KEY` in `backend/.env` and restart Uvicorn. Never put the key in frontend code or `.env.example`.

### Gemini returns 404, 429, or 5xx

Check `GEMINI_MODEL` and `GEMINI_FALLBACK_MODELS`. The backend retries transient rate-limit/server errors and tries fallback models. A 404 usually means the configured model is unavailable to the key or API version; use a model available to the account.

### Research returns an inconclusive guide

Enable tracing:

```powershell
$env:RESEARCH_DEBUG="1"
python -m uvicorn main:app --reload --host 127.0.0.1 --port 8000
```

Inspect `debug_trace` in the investigation response. The trace distinguishes search failure, fetch/DNS failure, empty extraction, relevance rejection, no claims, Gemini failure, and evidence fallback.

### External pages cannot be fetched

The backend requires DNS and HTTPS access to provider documentation and DuckDuckGo. A sandbox, firewall, proxy, VPN, or corporate DNS policy can cause `FETCH_FAILED` results. The guide will mark the result partial/inconclusive rather than treating a URL as verified.

### React error about an object not being a valid child

Guide fields such as `testing_steps`, `scopes`, and `setup_steps` may contain structured objects. The current share renderer handles both strings and structured objects. If adding a new guide field, render its object properties explicitly rather than placing the object directly inside JSX.

## Testing and validation

Backend tests use the standard library `unittest` and do not require external network access:

```powershell
cd backend
python -m unittest discover -s tests -v
python -m compileall -q .
```

The tests cover:

- Preservation of a supplied documentation path.
- OAuth documentation discovery and linked scope-page following.
- Rejection of unrelated pages.
- Multiple unfamiliar providers using the same evidence engine.
- Passing provider-specific evidence into the Gemini prompt.
- Source-linked claims and guide output.
- Prevention of repeated extracted claims becoming duplicate configuration rows.

Frontend TypeScript validation:

```powershell
cd frontend
npx tsc --noEmit
```

## Limitations

- Research is synchronous; long-running investigations block the request and do not stream live progress.
- Search and page extraction depend on external DNS and HTTPS access.
- JavaScript-only documentation pages may yield limited content when their article is not present in the initial HTML or serialized data.
- The system does not use Playwright for browser rendering.
- Gemini is optional. Without it, the evidence-derived fallback is intentionally more conservative and may leave difficulty, approval, or provider-specific sections unverified.
- There is no user authentication or authorization. Anyone who can reach the API can request investigations and read generated guide URLs.
- Public guide IDs are unguessable UUIDs, but there is no access-control layer.
- The app does not store OAuth client secrets, access tokens, or refresh tokens and does not create provider applications.
- Provider approval, verification submission, end-user authorization, token exchange, and API calls to the researched providers are not performed by this project.
- SQLite is the only implemented database. Supabase/PostgreSQL persistence is not implemented.
- Seed profiles and guides are manually maintained snapshots. Provider documentation and policies can change after the seed date.
- SSRF protection is basic URL validation and does not replace a production network egress policy.
- There is no background queue, rate-limit coordination, caching layer, or persistent research-job state.

## Security notes

- Keep Gemini credentials in ignored backend environment files.
- Do not submit provider client secrets, access tokens, or refresh tokens as investigation input.
- The research agent only needs public documentation URLs.
- Do not expose `debug_trace` responses publicly; traces contain retrieved URLs and research internals.
- Review source URLs and `validation_issues` before treating a generated guide as authoritative.
