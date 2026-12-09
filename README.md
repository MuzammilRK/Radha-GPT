# RADHA GPT

Turn a goal typed in plain language, with optional files, into a verified result.
RADHA GPT plans the work as dependent tasks, routes each task to a specialized
agent, checks every result against the source, repairs failures, and pauses for
your approval before any sensitive action.

## Quick start (Windows)

```bash
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt

# terminal 1 — backend
python -m app                      # http://127.0.0.1:8000/docs

# terminal 2 — interface
streamlit run ui/streamlit_app.py  # http://127.0.0.1:8501
```

Or start it as a desktop application — one window, no terminal, services
supervised:

```bash
start_radha.cmd            # starts API + interface and opens an app window
start_radha_admin.cmd      # same, after a Windows consent prompt
```

`start_radha.cmd` reuses anything already running and only stops what it started
when the window closes. `start_radha_admin.cmd` asks Windows for administrator
rights and hands the stack over to a new elevated process (`--takeover`);
nothing in the app can raise its own rights silently.

The app runs fully offline with deterministic agents. Set `OPENAI_API_KEY`
(see `.env.example`) to let the planner, writer and document agents call an
OpenAI-compatible model; answers are cached in SQLite.

## Demo scenario

1. Open **New run**, keep the sample goal
   `schedule the joining formalities and email the student the checklist`,
   attach an offer letter (text or PDF), and create the run.
2. Review the plan on **Plan preview** — edit, remove or add tasks, then approve.
3. Watch it on **Live monitor**. The email task pauses; approve it on
   **Approvals** (or from the monitor).
4. Open **Evaluation** and **Audit log** to see the metrics and every event.

Without the interface:

```bash
python scripts/demo_run.py                                  # clean run
python scripts/demo_run.py --inject capability:text.write   # failure + recovery
```

The second command corrupts the draft on its first attempt, so the verifier
fails it and recovery re-runs only that task and the tasks depending on it.

## Voice

RADHA GPT listens and speaks through ElevenLabs. Put the key in `.env`:

```bash
ELEVENLABS_API_KEY=...
RADHA_VOICE_ID=EXAVITQu4vr4xnSDxMaL   # Sarah (premade; change freely)
RADHA_VOICE_MODEL=eleven_turbo_v2_5
RADHA_STT_MODEL=scribe_v1
```

- **Speech in** — a recording is transcribed by ElevenLabs Scribe
  (`POST /voice/transcribe`); the interface sends WebM/Opus straight from the
  browser recorder.
- **Speech out** — replies are synthesised with Turbo v2.5 and cached per exact
  text, so a repeated answer is instant (`POST /voice/speak`).
- **Conversation** — replies are grounded in the live database: runs, pending
  approvals, agents, plans, battery and system health. With `OPENAI_API_KEY`
  set, the grounded facts are rewritten by the model; without it the
  deterministic answers are used, so voice still works offline.
- **Small talk and memory** — greetings follow the clock, it remembers the name
  you give it (`call me Aarav`), and it answers "how are you", jokes, thanks and
  goodbyes like a person rather than a search box (`app/persona.py`).
- **Emotion** — every turn carries a register — calm, warm, playful, focused,
  gentle — mapped onto stability, style and pace before synthesis, so the
  delivery matches the words. Toggle **Manual tuning** on the Voice console to
  take over.
- **Internet and device** — "search for…", "how's my battery", "what's using
  memory" and "open calculator" (after you confirm) are answered from the live
  tools, not from the model's memory.
- **Natural wording** — before synthesis, markdown is stripped, dates become
  "December 10th, 2026", times become "2:30 PM", and long answers are cut on a
  sentence boundary (`app/voice.py:normalize_for_speech`).

Open **Voice console** to talk. The microphone is a dedicated component
(`ui/components/recorder/index.html`), not `st.audio_input`: it asks for the mic,
shows a live level meter, reports the actual reason when a browser blocks it
(permission, missing device, no API), stops itself after a pause, and offers
**Speak again** plus an audio-file upload as fallbacks. Each turn is stored in
SQLite. Spoken requests can *read* approvals but never approve one unless
`RADHA_VOICE_APPROVALS=true`.

> A free ElevenLabs account cannot use **library** voices through the API; use a
> premade voice (the default, Sarah) or upgrade the account.

## Agent packs

The frameworks in `user ai agents/` are catalogued rather than vendored: they are
complete projects with their own runtimes, so importing them would mean
maintaining twenty forks. **Agent packs** discovers each one (including the
double-nested `name/name/README.md` layout), reads its description, kind,
language, licence, requirements and any declared command, and offers to adopt
it:

- **Adopt** registers an `AgentSpec` named `pack-<slug>` with the scoped
  capability `pack.<slug>`, `status="testing"` (so the router never picks it
  unprompted) and a JSON manifest in `data/pack-manifests/<slug>.json`.
- **Run** appears only for packs that declare a command line. It needs device
  mode `control`, checks the runtime and requirements, has a timeout, passes the
  brief on stdin and audits the exit code.
- Packs without a command say so plainly: run those in their own environment
  instead of pretending a generic subprocess bridge exists.

`POST /packs/scan` re-reads the folder; discovery also refreshes on first visit.

## Device and internet

Two tools and two agents give RADHA reach beyond the database.

| Capability | What it does |
| --- | --- |
| `web.search` | DuckDuckGo HTML results, then instant answers, then Wikipedia; no key |
| `web.fetch` | Reads a public page as text; private and non-http URLs are refused |
| `device.inspect` / `device.control` | CPU, memory, disk, battery, processes; allowlisted apps, paths and commands |

Device access is a three-level switch, set in **Device & web** or with
`RADHA_DEVICE_MODE` (`off`, `read`, `control`, default `read`):

- `off` — no device access at all; web search still works.
- `read` — inspection only; nothing changes.
- `control` — also opens allowlisted apps (notepad, calculator, explorer,
  browsers, editors…), opens paths, and runs commands. Destructive command
  patterns are refused and every action is written to the audit log.

Administrator rights stay explicit: **Restart with administrator rights** on the
Device page calls `POST /device/elevate`, which asks Windows for consent through
its standard UAC prompt and relaunches the desktop shell with a full token. The
app never assumes admin, never hides a command behind elevation, and agents that
change the machine still pass the approval gate.

## Obsidian vault

Every agent, run, verdict and approval is mirrored as linked markdown:

```bash
RADHA_OBSIDIAN_VAULT=C:/path/to/your/vault   # empty = data/obsidian-vault
```

- `RADHA GPT/Index.md` — map of content with a Dataview block and live metrics.
- `RADHA GPT/Agents.md` — one table row per agent, wikilinked to its note.
- `RADHA GPT/Agents/<name>.md` — front matter (status, capabilities, tools,
  timeout, priority) plus performance. Edit the front matter, then **Sync vault**
  with *import* enabled and the registry updates (and the version bumps).
- `RADHA GPT/Runs/<id>.md` — goal, extracted fields, task table, evidence,
  approvals and outbox, linked back to the agents that worked on it.

Runs are mirrored automatically when they finish; agents are mirrored when they
are edited. `POST /vault/sync` re-creates everything idempotently.

## Admin console and accessibility

`RADHA_ADMIN_KEY` in `.env` unlocks **Admin console**. This is administration of
the app itself — database, vault, caches, sessions — and never escalates the
process to operating-system administrator rights. Sessions are hashed, expire
(`RADHA_ADMIN_SESSION_HOURS`), can be revoked, and every action is audited.

| Action | Role | Effect |
| --- | --- | --- |
| Sync vault | operator | Mirror notes, optionally import agent edits |
| Registry check | operator | Confirm every enabled agent has a runner |
| Clear LLM / voice cache | operator | Free space, force fresh responses |
| Export bundle | operator | One JSON with runs, agents, audit, settings, metrics |
| Vacuum database | admin | Compact SQLite |
| Revoke sessions | admin | Sign every console session out |

Accessibility (high contrast, larger text, reduced motion, screen-reader labels)
is stored in settings, applied to the whole interface, and also togglable per
session from **Settings**.

## How a run flows

```
goal + files
   │
   ├─ extractor  (input.extract)  → structured data + uncertainty flags
   ├─ planner    (plan.create)    → task graph of capabilities
   ├─ router     capability → best enabled agent (priority, then pass rate)
   ├─ executor   dependency order, independent tasks in parallel, tool allowlist
   ├─ approval   sensitive actions pause until the user decides
   ├─ verifier   (result.verify)  → evidence + passed / failed / needs-review
   └─ recovery   (run.recover)    → re-run failed task + dependents, bounded retries
```

The pipeline is a LangGraph workflow (`app/graph.py`): `plan → execute →
verify → recover → finalize`. Run state lives in SQLite, so an approval can
pause a run and the same phases resume it afterwards.

## Modules and features

| Module | Features |
| --- | --- |
| Input | F1 goal chat, F2 file upload, F3 extraction with uncertainty flags, F4 clarifying questions |
| Planning | F5 task planner with success criteria, F6 editable plan preview, F7 dependency scheduler |
| Agents | F8 agent registry, F9 capability router + fallback, F10 five job agents, F11 shared run state, F20 agent manager |
| Execution | F12 tool and connector layer with allowlist, F13 approval gate, F14 live monitor |
| Verification | F15 evidence-based verifier, F16 verdict per task |
| Recovery | F17 failure classification, F18 selective recovery |
| Personalization | F19 approved preferences only |
| Records | F21 audit log, F22 run history and templates, F23 evaluation dashboard, F24 settings |

## Project layout

```
app/        FastAPI backend, storage, extraction, planner, router, verifier,
            recovery, coordinator and the LangGraph pipeline
agents/     AgentSpec registry, one module per agent (run(task, state, ctx)),
            incl. researcher (web) and sysops (device)
tools/      Tool registry with allowlist + approval gate and built-in tools
schemas/    Pydantic models shared by every module
ui/         Streamlit pages, theme.py (design system), three_orb.py (3D core),
            voice_page.py, pages_extra.py, components/recorder (microphone)
app/        also voice.py (ElevenLabs), persona.py (conversation + emotion),
            packs.py (packs), privileges.py (device), vault.py, admin.py
tests/      Pytest suite (74 tests)
scripts/    demo_run.py (end-to-end demo), radha_desktop.py (desktop shell)
```

## Agents

| Agent | Capabilities | Tools | Sensitive action |
| --- | --- | --- | --- |
| extractor | `input.extract` | file_reader, vision | — |
| planner | `plan.create` | — | — |
| document | `document.read`, `document.summarize` | file_reader, llm | — |
| writer | `text.write` | llm, speak | — |
| scheduler | `schedule.plan`, `schedule.create` | calendar | create event |
| data | `data.query`, `data.update` | records, calculator | update record |
| communication | `message.send` | email, speak | send |
| verifier | `result.verify` | file_reader | — |
| recovery | `run.recover` | — | — |
| researcher | `web.research` | web, llm | open a URL |
| sysops | `device.inspect`, `device.control` | device | open app, path, command |

### Adding an agent (no planner or router changes)

1. Choose a capability tag (for example `ticket.create`).
2. Add Pydantic input/output models if the agent needs new shapes.
3. Create `agents/<name>.py` with `run(task, state, ctx) -> dict`.
4. Set `allowed_tools` and `sensitive_actions` in its spec.
5. Write its `verification_criteria` in plain language.
6. Register the `AgentSpec` in `agents/registry.py` with `status="draft"`.
7. Test it from **Agent manager**, then move it to `enabled`.
8. Map its name to the runner in `agents/__init__.py`.

The planner only names capabilities; the router finds the enabled agent that
offers one (highest priority, then best recent pass rate). Disabling an agent
takes effect on the next task.

## API

| Endpoint | Purpose |
| --- | --- |
| `POST /runs`, `POST /runs/{id}/files`, `POST /runs/{id}/clarify` | Start a run, attach files, answer a question |
| `GET /runs/{id}` | Run, tasks, evidence, approvals and outbox (live monitor polls this) |
| `GET/PUT /runs/{id}/plan`, `POST /runs/{id}/plan/approve` | Read, edit and approve the task graph |
| `POST /runs/{id}/retry`, `POST /runs/{id}/cancel` | Continue a blocked run or cancel it |
| `GET /approvals`, `POST /approvals/{id}` | Sensitive actions waiting for a decision |
| `GET /agents`, `PATCH /agents/{name}`, `POST /agents/{name}/test` | Registry, limits and test mode |
| `GET /preferences`, `POST /preferences/{id}/approve` | Suggested and approved preferences |
| `GET /audit?format=csv` | Filterable audit log with export |
| `GET /metrics`, `POST /metrics/manual` | Dashboard rates and manual verification checks |
| `GET/POST /templates` | Reusable plans |
| `GET /voice/status`, `GET /voice/voices` | Voice engine, catalog |
| `POST /voice/transcribe`, `POST /voice/speak` | Speech in, speech out (cached MP3) |
| `POST /voice/chat`, `GET /voice/turns` | Conversation with audio reply, stored turns |
| `GET /runs/{id}/narrate` | Spoken summary of one run |
| `GET /vault/status`, `POST /vault/sync`, `GET /vault/notes` | Obsidian vault |
| `POST /admin/login`, `POST /admin/logout`, `GET /admin/overview` | Admin session and telemetry |
| `POST /admin/maintenance`, `PUT /admin/accessibility` | Maintenance actions, accessibility |
| `GET /packs`, `POST /packs/scan` | Discovered agent packs, rescan the folder |
| `POST /packs/{slug}/adopt`, `GET /packs/{slug}/manifest`, `POST /packs/{slug}/run` | Adopt, inspect, run a pack |
| `GET /privileges`, `POST /privileges/mode` | Device mode and rights state |
| `GET /device/info`, `GET /device/processes` | CPU, memory, disk, battery, processes |
| `POST /device/open-app`, `/device/open-path`, `/device/command`, `/device/elevate` | Control actions (audited) |
| `GET/POST /web/search`, `POST /web/fetch`, `GET /web/status` | Internet search and page reading |
| `GET/PUT /settings` | Retry limit, parallelism, permission level, voice/vault state |

## Tests

```bash
python -m pytest
```

Covers schemas and cycle rejection, text/PDF extraction, planning, verification
(correct and deliberately wrong results), recovery scope, permissions and the
approval gate, audit ordering, agent routing/disable/fallback, and a full run
through the API including the approval pause. Web, device, persona and pack
tests need no network: provider guards, pure helpers and this machine's own
read-only figures are used. Voice, vault and admin tests use fakes, so no API key
is needed.

## Notes and limits

- Data lives in `data/radha.db` (override with `RADHA_DB_PATH`).
- Email and calendar are local connectors: sent mail is recorded in the
  `outbox` table, calendar writes are recorded in the audit log. Add a real
  provider inside `tools/builtin.py` without changing any agent.
- Image extraction needs a vision model; without one the file is flagged as
  uncertain and the app asks you to confirm its contents.
- Voice needs `ELEVENLABS_API_KEY`; without it the interface stays fully usable
  and explains that speech is off. Transcripts and audio clips are stored in
  `data/radha.db` and `data/voice/`.
- The 3D core is decorative and loads Three.js from a CDN; if the CDN is
  blocked the CSS halo remains and every state is still written in text.
- Nothing is sent, updated or created outside the app without an approval.
- Web search needs a connection but no key. Wikipedia rate-limits shared
  addresses, so a lookup falls back to a search extract.
- Packs are catalogued, not vendored: only packs that declare a command can be
  run from the interface, and they need control mode plus their own runtime.
- The microphone needs a secure context; `127.0.0.1` counts. If a browser still
  blocks it, the recorder says so and the upload path always works.
