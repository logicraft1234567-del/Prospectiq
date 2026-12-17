# PROSPECTIQ

AI prospecting: an ICP builder, prospect discovery, an eight-agent research pipeline, transparent qualification,
a verification agent that checks every claim against its source, and an outreach studio with an explicit human approval gate.
**ProspectIQ never sends a message.**

Stack: Django 5 · Django REST Framework · SQLite (dev) / PostgreSQL (prod) · Groq API · Tavily Search · BeautifulSoup ·
Django-Q2 (optional) · Tailwind CSS · Chart.js · Lucide · GSAP · Gunicorn · WhiteNoise · Render.

---
## Design system (v2)
* **Colours:** Primary Cobalt `#1B4FD8` (all main actions), Secondary Navy `#0A1530` (sidebar, headings, dark surfaces), Tertiary Cyan `#0891B2` / `#22D3EE` (data highlights and progress only). Cool neutrals; green, amber and red are reserved for meaning. Light and dark themes share one set of tokens (`frontend/src/input.css`).
* **Type:** Sora for headings, Geist for the interface. Flat surfaces with 1px borders (shadcn-style), no glass blur.
* **Motion:** native CSS/JS patterns adapted from Magic UI (border beam, shimmer button), React Bits / motion-primitives (cursor spotlight), GSAP (SplitText headings, Flip on the board, ScrollTrigger), View Transitions between pages, counters, score rings, skeletons and a top progress bar. All of it respects `prefers-reduced-motion`.
* **Plain language:** the UI says "Find companies", "Your ideal customer", "Messages", "Confirmed on their site / Likely / Unconfirmed guess". Home shows one data-driven "next step". `Ctrl/Cmd+K` jumps anywhere.

## Landing story with real people
`STORYBOARD.md` has the shot list and prompts. Put clips in `tools/video/raw/`, run `python tools/video/prepare_clips.py`, and the landing page shows a story section for every clip present.

## Run locally

```bash
python -m venv .venv && source .venv/bin/activate        # Windows: .venv\Scripts\activate
pip install -r requirements.txt
cp .env.example .env                                     # then edit it (all keys optional)
python manage.py migrate
python manage.py seed_demo                               # optional: sample workspace (demo@prospectiq.test / demo-password-123)
python manage.py runserver
```
Open http://127.0.0.1:8000. Without any API key you can still register, build ICPs, add prospects manually, import CSV,
research a single website (public pages, robots.txt respected), and get template-based drafts.

`python manage.py test tests` runs the 70 automated tests. `python manage.py createsuperuser` for `/admin/`.

### Rebuild the CSS (only if you edit templates or `frontend/src/input.css`)
```bash
cd frontend && npm install && npm run build:css
```
The compiled `static/css/app.css` is committed, so deployment does not need Node.

### Re-render the landing videos (optional)
`tools/cinematic/` holds the scene source (HTML + Playwright + ffmpeg). See the docstring in `render.py`.

## Environment variables
| Variable | Purpose |
|---|---|
| `SECRET_KEY` | Required when `DEBUG=False` (Render generates it). Also derives the key that encrypts user-saved API keys. |
| `DEBUG` | `True` locally, `False` in production |
| `DATABASE_URL` | PostgreSQL URL. Empty ⇒ local SQLite. |
| `ALLOWED_HOSTS`, `CSRF_TRUSTED_ORIGINS` | e.g. `.onrender.com` / `https://*.onrender.com` |
| `GROQ_API_KEY`, `GROQ_MODEL` | AI reasoning/drafting (default model `llama-3.3-70b-versatile`) |
| `TAVILY_API_KEY` | Web discovery and news research  |
| `TASK_MODE` | `thread` (default), `djangoq` (run `python manage.py qcluster`), `sync` |
| `EMAIL_BACKEND`, `DEFAULT_FROM_EMAIL` | Password-reset email (defaults to console output) |

Users can also paste their own keys in **Integrations** (stored encrypted, shown masked, validated with a real test call).

## Deploy to Render (exact steps)
1. Push this folder to a GitHub repository (`.env`, `db.sqlite3`, `node_modules` are git-ignored).
2. Render dashboard → **New → Blueprint** → choose the repo. Render reads `render.yaml`, creates the web service and a free PostgreSQL database, generates `SECRET_KEY`, and runs `build.sh` (install, `collectstatic`, `migrate`).
3. When prompted, set `GROQ_API_KEY`, `TAVILY_API_KEY` (all optional; leave blank to skip).
4. Open the service URL; `/healthz` is the health check. Register an account, or run `python manage.py createsuperuser` from the Render shell.
5. If you use a custom domain, add it to `ALLOWED_HOSTS` and `CSRF_TRUSTED_ORIGINS`.

Notes: the free web tier sleeps when idle and the free database expires after a period set by Render; use paid plans for real use.
Jobs run in a background thread of the web process. If the instance restarts mid-job, the job is marked failed and **Retry** continues
where it stopped (finished prospects are skipped; nothing is duplicated). For stronger isolation use `TASK_MODE=djangoq` and add a Render
background worker with start command `python manage.py qcluster`.

## How the pipeline works
`Discovery → Research → Opportunity → Contact → Verification → Qualification → Report`, coordinated by `intel/orchestrator.py`.
Qualification deliberately runs *after* Verification so scores never rest on claims that failed verification.

* **Discovery** builds queries from the ICP, searches via Tavily, drops directories/social sites, dedupes by domain.
* **Research** fetches public pages through an SSRF-safe, robots.txt-aware fetcher and stores page text as evidence.
* **Verification** requires every finding's quote to appear in the stored source text; otherwise it is downgraded to *Unverified hypothesis*. It also flags contradictions (same fact key, different values) and stale evidence.
* **Qualification** is deterministic and weighted (industry 25 / model 20 / characteristics 15 / problem 20 / evidence 10 / geography 10, editable per ICP). Missing information scores 0 and is labelled *unknown*. AI judgements are only accepted when they carry a verbatim, verified quote.
* **Without a Groq key** the agents use rule-based extraction and say so ("Rule-based" badge). Nothing is faked.

## Honest status
**Implemented and covered by the automated tests (all external services mocked):** auth, ownership isolation (UI + API), ICP builder, manual/CSV/website discovery, CSV
validation + duplicates, SSRF blocking, robots handling, orchestration, retries/dedupe, scoring, verification, outreach workflow (approval gate), analytics, REST API,
integration validation honesty, notifications.

**Not verified against live services:** Groq, Tavily were never called for real (the build sandbox has no access to them), and no live company
website was fetched. Their adapters follow the providers' documented REST APIs and every failure path is handled, but test with your own keys using
**Integrations → Save & test connection**, then run a small discovery. Prompt quality with your chosen Groq model should be reviewed on real output.

**Known limitations:** DNS is resolved once for SSRF validation and again by the HTTP client (rebinding window, documented in `intel/netsafe.py`);
token counts appear only when Groq returns usage; emails/phones are read from page text and links only; the sample-company videos/screenshots on the landing page are illustrative.

See `MANUAL_TESTING.md` for an end-to-end checklist.
