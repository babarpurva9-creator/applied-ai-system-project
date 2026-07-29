# AI Interactions Log

> **Stretch features only.** Only fill in the sections that apply to stretch features you attempted. If you did not attempt a stretch feature, leave its section blank or delete it. This file is not required for the core project.

---

## Agent Workflow (SF7)

> PawPal+ ships a built-in agentic workflow: a natural-language "PawPal Assistant"
> (`pawpal_agent.py`) where a Claude model plans pet care by calling tools that
> wrap the existing `Owner`/`Pet`/`Task`/`Calendar` methods.

**What task do you give the agent?**

A plain-English request, e.g. *"Add a 20-minute high-priority morning walk for
Bruno and feeding, then build my plan."* The agent decides which tools to call
and in what order to satisfy it.

**What does the agent do?**

It runs a manual tool-use loop (`PawPalAgent.run`): it sends the request to Claude
along with five tool definitions — `add_pet`, `add_task`, `list_tasks`,
`mark_task_done`, and `build_daily_plan` — executes each tool the model requests
(each is a thin wrapper over an existing scheduler method), feeds the results
back, and repeats until the model stops calling tools. It then returns a
natural-language reply plus a transcript of every tool call. No new scheduling
logic lives in the agent; `Calendar` remains the single source of truth.

**How is it tested / what needs manual review?**

`tests/test_agent.py` drives the loop offline with a scripted fake LLM client, so
tool dispatch, state changes, error handling, and the `max_turns` guard are all
verified without an API key or network. The real model output (tone, which
optional tools it chooses) is what needs human review — an opt-in live smoke test
(`test_agent_live_smoke`, skipped unless `ANTHROPIC_API_KEY` is set) exercises the
full end-to-end path.

---

## Prompt Comparison (SF11)

> Compare two different prompts (or two different models) on the same task.

| | Option A | Option B |
|-|----------|----------|
| **Model / tool used** | | |
| **Prompt** | | |
| **Response summary** | | |
| **What was useful** | | |
| **Problems noticed** | | |
| **Decision** | | |

**Which approach did you use in your final implementation and why?**

<!-- Your conclusion -->
