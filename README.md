# 🐾 PawPal+ — A Pet-Care Planning Assistant

## Title and Summary

**PawPal+** helps a busy pet owner stay consistent with pet care. The owner enters
their pets and care tasks (walks, feeding, meds, grooming, enrichment) along with
constraints — how much time they have today, each task's priority, and preferred
time of day — and PawPal+ produces a **prioritized daily plan and explains why it
chose that plan**.

The project has two layers that work together:

1. **A deterministic scheduler** (`pawpal_system.py`) — the `Calendar` engine does
   priority-first budget selection, chronological layout, conflict detection, and
   recurrence, recording a human-readable reason for every decision.
2. **An AI agentic workflow** (`pawpal_agent.py`) — a natural-language "Ask PawPal"
   assistant, powered by Claude, that lets the owner just *say* what they want
   ("add a 20-minute morning walk for Mochi and build my plan") and calls the
   scheduler's methods as tools to carry it out.

**Why it matters:** scheduling under real constraints (limited time, competing
priorities, clashing windows) is exactly the kind of task people procrastinate on.
PawPal+ removes the friction two ways — a reliable rule-based engine you can trust,
plus a conversational front door for when typing into forms is too much work — and
it always *explains itself* so the owner stays in control.

## Architecture Overview

The full system diagram is in [`diagrams/architecture.mmd`](diagrams/architecture.mmd)
(Mermaid). The class model is in [`diagrams/uml.mmd`](diagrams/uml.mmd). At a glance:

```
                    ┌─────────────────────────────────────────────┐
   Pet owner  ──►   │  Streamlit UI (app.py)                       │
   (typing or       │   • forms: owner, pets, tasks, schedule      │
    plain English)  │   • "🤖 Ask PawPal" box                      │
                    └───────────────┬───────────────┬─────────────┘
                                    │               │
              "Generate schedule"   │               │  natural-language request
                                    ▼               ▼
                    ┌──────────────────┐   ┌──────────────────────────────┐
                    │  Scheduler       │   │  Agentic workflow            │
                    │  pawpal_system.py│◄──┤  pawpal_agent.py             │
                    │                  │   │   PawPalAgent.run  ↔  Claude │
                    │  Owner  Pet Task │   │   TOOLS: add_pet, add_task,  │
                    │  Calendar        │   │   list_tasks, mark_task_done,│
                    │  (build_plan…)   │   │   build_daily_plan           │
                    └──────────────────┘   └──────────────────────────────┘
```

- **`Owner`, `Pet`, `Task`** are plain data holders. **`Calendar`** holds *all* the
  scheduling logic (`build_plan`, `sort_by_priority`, `sort_by_time`,
  `_detect_conflicts`, `explain`).
- **The agent adds no scheduling logic of its own.** Each of its five tools is a
  thin wrapper over an existing `Owner`/`Pet`/`Task`/`Calendar` method, so the
  scheduler remains the single source of truth. `PawPalAgent.run` runs a manual
  tool-use loop: send the request to Claude → execute whatever tools it asks for →
  feed the results back → repeat until the model finishes (`end_turn`) or a
  `max_turns` safety cap is hit.
- **Both entry points share the same domain objects**, so the deterministic UI path
  and the AI path produce identical, explainable plans.

## Setup Instructions

```bash
# 1. Create and activate a virtual environment
python -m venv .venv
source .venv/bin/activate          # Windows (PowerShell): .venv\Scripts\Activate.ps1

# 2. Install dependencies (streamlit, pytest, anthropic)
pip install -r requirements.txt

# 3. Run the tests (no API key needed — the live test auto-skips)
pytest

# 4a. Try the command-line demo
python main.py

# 4b. Or launch the interactive app
streamlit run app.py
```

**Enabling the AI assistant (optional).** The "Ask PawPal" assistant needs an
Anthropic API key; everything else works without one.

```bash
export ANTHROPIC_API_KEY=sk-ant-...          # macOS / Linux
$env:ANTHROPIC_API_KEY = "sk-ant-..."        # Windows (PowerShell)
```

Without a key the app shows a hint and disables the assistant; the scheduler, CLI,
and all offline tests still run.

> **Windows console note:** `main.py` prints emoji. On the default Windows console
> (cp1252) set `PYTHONUTF8=1` before running it (`$env:PYTHONUTF8=1; python main.py`)
> so the emoji encode correctly.

## Sample Interactions

### Example 1 — Deterministic scheduler (real captured output from `python main.py`)

Owner **Purva** has 120 minutes and 5 tasks due today totalling 135 minutes, with
two `medical` tasks both set for the afternoon. PawPal+ fits what it can by
priority, **flags the window clash**, and explains every decision:

```
TODAY'S SCHEDULE FOR PURVA
=============================================
Planning 5 task(s) due by 2026-07-29 for Purva within a 120-minute budget, highest priority first.
Ignored 2 already-completed task(s).
Deferred 1 task(s) not due until after 2026-07-29.
Heads up: 5 tasks need 135 min but only 120 min are available — lower-priority tasks may be cut.
Skipped 'Playtime' (20 min): only 5 min left in the budget.
8:00-8:45: Vet appointment for Whiskers (high priority, 45 min) — owner prefers afternoon
8:45-9:15: Grooming for Whiskers (medium priority, 30 min) — owner prefers afternoon
9:15-9:25: Feed Whiskers for Whiskers (medium priority, 10 min) — owner prefers evening | repeats daily
9:25-9:55: Evening walk for Bruno (medium priority, 30 min) — owner prefers evening | repeats weekly
Conflict: 2 medical tasks ('Vet appointment', 'Grooming') all set for afternoon — they may collide.
Scheduled 4 of 5 task(s); 5 of 120 minutes left unused.

  ⚠️  CONFLICTS DETECTED:
  →  2 medical tasks ('Vet appointment', 'Grooming') all set for afternoon — they may collide.
```

### Example 2 — AI assistant: add a task and build a plan

**Input:** *"Add a 20-minute high-priority morning walk for Mochi, then build my
plan."* (Mochi has a 60-minute budget.) The agent calls two tools; the tool-result
strings below are produced by PawPal+ code, and the closing reply is representative
of Claude's natural-language summary:

```
🔧 add_task   {pet_name: "Mochi", title: "Morning walk", duration_minutes: 20,
               priority: "high", preferred_time: "morning"}
   → Added task 'Morning walk' (20 min, high) for Mochi.

🔧 build_daily_plan   {}
   → { "plan": [ {"start": "8:00", "end": "8:20", "task": "Morning walk",
                  "pet": "Mochi", "priority": "high"} ],
       "conflicts": [] }

💬 PawPal says:
   Done! I scheduled Mochi's 20-minute morning walk for 8:00–8:20. That uses
   20 of your 60 minutes with no conflicts — you've got plenty of room left. 🐾
```

### Example 3 — AI assistant: mark a task done and review what's left

**Input:** *"Mochi already had breakfast — mark the feeding done and tell me
what's still pending."*

```
🔧 mark_task_done   {pet_name: "Mochi", title: "Feed"}
   → Marked 'Feed' done. Next daily occurrence queued for 2026-07-30.

🔧 list_tasks   {status: "pending"}
   → [ {"title": "Morning walk", "pet": "Mochi", "duration_minutes": 20,
        "priority": "high", "preferred_time": "morning", "status": "pending"} ]

💬 PawPal says:
   Nice — I marked breakfast done and queued tomorrow's feeding automatically.
   The only thing still pending today is Mochi's 20-minute morning walk.
```

> Examples 2–3 show the **exact tool calls and PawPal+-generated tool results**; the
> assistant's final prose is representative (the model chooses its own wording each
> run). Reproduce them live with an API key set and `streamlit run app.py`.

## Design Decisions

- **Keep all scheduling logic in one place (`Calendar`).** `Owner`/`Pet`/`Task` stay
  as plain data holders so the planning rules live in a single, testable class.
  *Trade-off:* `Calendar` is doing several jobs (selection, layout, conflicts,
  explanation) rather than being split into smaller strategy objects — accepted for
  a small project because it keeps the data flow obvious.
- **Greedy priority-first selection over an optimal solver.** Tasks are filled
  `high → medium → low` (shorter-first tiebreak) until the budget runs out. *Trade-off:*
  a greedy fill can occasionally leave a better-packed combination on the table, but
  it's simple, fast, and — crucially — **explainable**, which matters more here than
  squeezing out the last few minutes.
- **Explain every decision.** Budget checks, each scheduled slot, skips, deferrals,
  and conflicts are all recorded as plain-English lines. This is what lets the owner
  trust and correct the plan instead of treating it as a black box.
- **Add AI as an orchestration layer, not a replacement.** The agent's tools wrap
  existing methods and add no planning logic, so the AI can be wrong about *what to
  do* but never about *how scheduling works* — the deterministic engine stays
  authoritative. *Trade-off:* the assistant can't invent new scheduling behavior on
  its own; that's intentional.
- **Make the AI feature runnable and testable without a key.** The LLM client is
  injected into `PawPalAgent`, and a real client is built lazily only when the agent
  actually runs. That keeps `import pawpal_agent`, the CLI, and the whole test suite
  working offline, and lets tests drive the agent loop with a scripted fake client.
  *Trade-off:* a bit more plumbing than hard-coding `anthropic.Anthropic()`, well
  worth it for offline CI.
- **Manual tool-use loop instead of an SDK auto-runner.** Owning the loop makes the
  control flow (tool dispatch, `is_error` results, the `max_turns` guard) explicit
  and trivial to unit-test.

## Testing Summary

The suite has **23 tests across two files**, all passing (the one live test skips
without an API key):

```
tests\test_agent.py .........s                                           [ 43%]
tests\test_pawpal.py .............                                       [100%]
======================== 22 passed, 1 skipped in 0.12s ========================
```

**Scheduler tests — `tests/test_pawpal.py` (13):** status/recurrence transitions,
task storage and pet back-references, pet/status filtering, budget skipping,
chronological ordering anchored to the day start, same-window conflict detection
(including when a clashing task is cut for budget), due-date deferral of future
recurrences, and recurrence-label normalization.

**AI assistant tests — `tests/test_agent.py` (10, fully offline):**
- **Tool wrappers in isolation** — `add_task` attaches to the right pet (and rejects
  unknown pets), `list_tasks` serializes and filters by status, `mark_task_done`
  completes a task and queues its recurring next occurrence, and `build_daily_plan`
  returns scheduled slots plus a same-window conflict.
- **Agent loop with a mocked LLM** — a scripted `add_task → end_turn` run mutates
  state and returns the reply; a `add_task → build_daily_plan → end_turn` run
  produces a populated plan; an unknown tool yields an `is_error` result without
  crashing; and a model that never stops calling tools hits the `max_turns` guard
  instead of looping forever.
- **Opt-in live smoke test** — `test_agent_live_smoke` runs the real agent
  end-to-end and is auto-skipped unless `ANTHROPIC_API_KEY` is set, so CI stays
  offline.

**What worked:** injecting a fake LLM client made the agentic workflow just as
deterministically testable as the scheduler — every tool call, error path, and the
loop's termination are verified without touching the network.

**What didn't (and how it's handled):** the model's *natural-language reply* and
*which optional tools it picks* are inherently non-deterministic, so those aren't
asserted in the offline tests — the opt-in live test exists specifically to
exercise that real behavior when a key is available. Separately, `main.py`'s emoji
output can crash on the default Windows console (cp1252); the fix is documented in
Setup (`PYTHONUTF8=1`).

**What I learned:** designing for testability up front (an injectable client, a
manual loop, tool wrappers that return plain strings) is what made an "AI feature"
verifiable at all — the seams that make code testable are the same seams that keep
the AI layer honest.

## Reflection (Responsible AI)

Building PawPal+ reinforced that the hard part of an AI system usually isn't the
model call — it's the *boundary* around it. Wrapping the existing scheduler as tools
forced a clean separation between "deciding what to do" (the LLM) and "knowing how
scheduling works" (deterministic code), which made the system both more trustworthy
and far easier to test. The explainable reasoning log turned out to matter as much
as the plan itself: a schedule you can't question is a schedule you can't fix.

### How I collaborated with AI

I used an AI coding assistant as a design and implementation partner, not an
autopilot. I drove the direction — choosing an *agentic workflow* over RAG or
fine-tuning because the scheduler's methods already mapped cleanly onto tools — and
used the AI to draft the tool definitions, the `PawPalAgent` loop, the offline test
harness, and this documentation. For every suggestion I checked it against two
questions: *does it keep the deterministic scheduler authoritative?* and *can I test
it without an API key?* Anything that failed either test I changed. I also ran the
code and the test suite myself to confirm behavior rather than trusting that
generated code worked.

### One helpful AI suggestion

The most valuable suggestion was to **make the LLM client injectable and expose the
agent's tools as thin wrappers that return plain strings**. Instead of the agent
calling `anthropic.Anthropic()` directly and improvising scheduling logic, `PawPalAgent`
accepts a `client` argument, and each tool just forwards to an existing
`Owner`/`Pet`/`Task`/`Calendar` method. This one decision paid off twice: the
deterministic engine stays the single source of truth (the model can be wrong about
*what* to do but never about *how* scheduling works), and the whole agent loop became
unit-testable offline — a scripted fake client drives it with zero network calls,
which is why `tests/test_agent.py` runs in CI without a key.

### One flawed AI suggestion

An early version constructed the real Anthropic client eagerly (at import / in
`__init__`). That looked fine but was a real mistake: it meant simply *importing*
`pawpal_agent` — or running the test suite — would fail on any machine without
`ANTHROPIC_API_KEY` set, defeating the whole point of offline testing. I caught it
because `import pawpal_agent` and `pytest` errored out with no key, and fixed it by
**building the client lazily** inside `run()` only when one wasn't injected. (A
related honesty issue I corrected: draft docs were tempted to present the model's
sample replies as *captured* transcripts — I relabeled them as *representative*,
since the model's wording varies per run, and kept only the deterministic
tool-result strings as literal output.)

### System limitations

- **Not veterinary advice.** PawPal+ organizes *when* to do tasks the owner defines;
  it does not decide *what* care an animal actually needs. It should never be used for
  medical, dosage, or safety-critical decisions.
- **Non-determinism in the AI layer.** The assistant's wording and its choice of which
  optional tools to call vary run-to-run; only the underlying scheduler is
  deterministic and fully tested.
- **Coarse time model.** `preferred_time` is a window (morning/afternoon/evening/
  night), not a clock time, so conflict detection catches *window contention*, not
  minute-level overlaps.
- **Greedy, not optimal.** Priority-first budget filling is simple and explainable but
  not guaranteed to be the best possible packing of tasks into the time budget.
- **Privacy / dependency.** When the assistant is enabled, the request text and
  pet/task details are sent to the Anthropic API — so don't enter sensitive personal
  information — and it needs a network connection and an API key. Without a key the
  assistant is disabled and the rest of PawPal+ still works fully offline.
- **Not hardened for untrusted input.** The agent only ever executes the five
  predefined tools (never arbitrary code), but it is designed for a single owner
  planning their own day, not a multi-tenant or adversarial deployment.

---

## Appendix: Scheduler algorithms in detail

All scheduling logic lives in the `Calendar` class in `pawpal_system.py`; `Owner`,
`Pet`, and `Task` are plain data holders.

| Feature | Method(s) | Notes |
|---------|-----------|-------|
| Priority-first budget selection | `sort_by_priority`, `fits_in_budget`, `build_plan` | Greedy fill by priority (`high → medium → low`, shorter-first tiebreak) while tasks fit `available_minutes`. |
| Sorting by time of day | `sort_by_time`, `time_rank` | Multi-key sort `(window, priority, duration)`; untimed tasks sort last. |
| Conflict warnings | `_detect_conflicts` | Flags same-category same-window collisions and over-stuffed preferred windows. |
| Daily / weekly recurrence | `Task.mark_complete` | Completing a recurring task auto-creates its next occurrence (tomorrow / +7 days). |
| Due-date deferral | `build_plan`, `all_tasks` | Future occurrences stay out of today's plan (`due_date <= for_date`). |
| Completed-task filtering | `build_plan`, `all_tasks` | Done tasks never consume budget or reappear. |
| Explainable reasoning | `reasoning`, `explain` | Every decision is recorded as a human-readable line. |

1. **Priority-first budget selection** — A greedy fill: tasks are sorted by priority (`high → medium → low`, with shorter duration as a tiebreak), then added one at a time while they fit the owner's remaining `available_minutes`. The most important tasks win scarce time; anything that doesn't fit is recorded in the reasoning log rather than dropped silently.
2. **Sorting by time of day** — A multi-key sort on `(time window, priority, duration)`. Windows order as `morning → afternoon → evening → night`; tasks with no `preferred_time` always sort last (`UNTIMED_RANK`). Selected tasks are then laid out **back-to-back** from the owner's `day_start_minutes`, so slots read as real clock times (e.g. `8:00–8:20`).
3. **Conflict warnings** — Tasks are grouped by `preferred_time` window, then flagged for **same-category collisions** (two+ tasks of the same category in one window) and **preferred-window overload** (more than two tasks stacked into a window the owner prefers). Because `preferred_time` is a coarse window and tasks are placed back-to-back, this detects *window contention* rather than minute-level overlap. Conflicts are computed over **all** due-today tasks — including ones cut for budget — so a real clash isn't hidden by trimming.
4. **Daily / weekly recurrence** — Completing a recurring task auto-generates its next occurrence (`daily` → tomorrow, `weekly` → +7 days), copying title/duration/priority/time/category, starting `pending`, and attaching to the pet. One-off tasks return `None`.
5. **Due-date deferral** — Only tasks `due_date <= for_date` (default today) are planned, so a freshly created tomorrow occurrence stays out of today's plan.
6. **Completed-task filtering** — Done tasks never consume budget or reappear; `all_tasks(status=...)` supports pending/complete views.
7. **Explainable reasoning log** — Every decision is recorded as a human-readable line, surfaced in both the CLI and the UI.

## Appendix: Demo walkthrough

### CLI demo — `main.py`

Builds owner **Purva** (120 min, prefers morning/evening) with pets **Bruno** (dog)
and **Whiskers** (cat) and seven tasks added **deliberately out of order** to
exercise sorting, filtering, recurrence, and conflict detection, then prints the
plan via `explain()` (see Example 1 above for the real output).

### Interactive demo — `app.py` (Streamlit)

1. **Owner & Pet** — set name, available minutes, pet, species, and day-start hour.
2. **Add tasks** — a form captures title, duration, category, priority, preferred
   time, and repeat; tasks persist in `session_state`.
3. **Task list** — **Mark done** completes a task and queues the next occurrence for
   daily/weekly tasks.
4. **Generate schedule** — renders conflict warnings first, then metrics + a
   time-ordered table, tasks cut for budget, and the full "Why this plan" log.
5. **🤖 Ask PawPal** — type a plain-English request; the agent adds tasks / builds
   the plan and shows its reply plus a transcript of what it did (needs an API key).

**Screenshot:** ![PawPal+ Streamlit UI](image.png)
