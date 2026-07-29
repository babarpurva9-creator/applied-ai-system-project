"""PawPal+ agentic workflow — a natural-language planning assistant.

This module adds an *agentic workflow* on top of the deterministic scheduler in
``pawpal_system.py``. A Claude model is given a small set of **tools** that wrap
the existing ``Owner`` / ``Pet`` / ``Task`` / ``Calendar`` methods, and it calls
them in a loop until the owner's natural-language request is satisfied:

    "I have 90 minutes today, add a 30-min morning walk and feeding for Bruno,
     mark his meds high priority, then build my plan."

Design notes
------------
* **No new scheduling logic.** Every tool is a thin wrapper over a method that
  already exists in ``pawpal_system.py``. The ``Calendar`` stays the single
  source of truth for how a day is planned.
* **Injectable client, testable offline.** ``PawPalAgent`` accepts an optional
  LLM ``client``. The real ``anthropic.Anthropic()`` client is built lazily
  inside ``run()`` only when one wasn't supplied, so importing this module and
  running the unit tests never requires an API key or network. Tests pass a
  fake client that returns scripted tool calls.
* The agent loop only reads ``.content`` / ``.stop_reason`` from the response
  and ``.type`` / ``.name`` / ``.input`` / ``.id`` / ``.text`` from content
  blocks, so a lightweight fake object is enough to drive it.
"""

import json
import os
from dataclasses import dataclass, field

from pawpal_system import Owner, Pet, Task, Calendar

# Default model. Claude Opus 5 keeps adaptive thinking on by default, which the
# manual loop preserves correctly by echoing the whole response content back.
DEFAULT_MODEL = "claude-opus-5"

# System prompt template. The owner's live budget/pets are filled in per run so
# the model has current context without us mutating the frozen instructions.
SYSTEM_PROMPT = """You are PawPal+, a friendly pet-care planning assistant.

You help {owner_name} plan care tasks for their pets. {owner_name} has about
{available_minutes} minutes available today. Current pets: {pets}.

Use the provided tools to add pets and tasks, mark tasks done, and build the
daily plan. When the owner asks for a schedule, call build_daily_plan and then
summarize the resulting plan and any conflicts in plain, encouraging language.
Only call tools that are needed, and finish with a short natural-language reply.
"""

# ── Tool definitions (Anthropic tool-use JSON schema) ──────────────────────────
# Each of these maps 1:1 onto a wrapper method on PawPalAgent below.
TOOLS = [
    {
        "name": "add_pet",
        "description": "Register a new pet for the owner so tasks can be added to it.",
        "input_schema": {
            "type": "object",
            "properties": {
                "name": {"type": "string", "description": "The pet's name."},
                "species": {"type": "string", "description": "e.g. dog, cat, other."},
            },
            "required": ["name", "species"],
        },
    },
    {
        "name": "add_task",
        "description": (
            "Add a care task to one of the owner's pets. Priority is high, "
            "medium, or low. preferred_time is one of morning, afternoon, "
            "evening, night, or empty. recurrence is daily, weekly, or none."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "pet_name": {"type": "string", "description": "Which pet the task is for."},
                "title": {"type": "string", "description": "Short task name, e.g. 'Morning walk'."},
                "duration_minutes": {"type": "integer", "description": "How long the task takes."},
                "priority": {
                    "type": "string",
                    "enum": ["high", "medium", "low"],
                    "description": "Task priority.",
                },
                "preferred_time": {
                    "type": "string",
                    "enum": ["", "morning", "afternoon", "evening", "night"],
                    "description": "Preferred time-of-day window, or empty if none.",
                },
                "category": {"type": "string", "description": "e.g. feeding, exercise, medical."},
                "recurrence": {
                    "type": "string",
                    "enum": ["none", "daily", "weekly"],
                    "description": "How often the task repeats.",
                },
            },
            "required": ["pet_name", "title", "duration_minutes"],
        },
    },
    {
        "name": "list_tasks",
        "description": "List the owner's tasks, optionally filtered by pet name and/or status.",
        "input_schema": {
            "type": "object",
            "properties": {
                "pet_name": {"type": "string", "description": "Only tasks for this pet."},
                "status": {
                    "type": "string",
                    "enum": ["pending", "complete"],
                    "description": "Only tasks with this status.",
                },
            },
            "required": [],
        },
    },
    {
        "name": "mark_task_done",
        "description": (
            "Mark a pet's task complete by title. Recurring tasks automatically "
            "queue their next occurrence."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "pet_name": {"type": "string", "description": "Which pet owns the task."},
                "title": {"type": "string", "description": "Exact title of the task to complete."},
            },
            "required": ["pet_name", "title"],
        },
    },
    {
        "name": "build_daily_plan",
        "description": (
            "Build today's schedule from all pending tasks within the owner's "
            "time budget. Returns the ordered plan, any conflicts, and the "
            "scheduler's reasoning."
        ),
        "input_schema": {"type": "object", "properties": {}, "required": []},
    },
]


@dataclass
class AgentResult:
    """The outcome of a single ``PawPalAgent.run`` call.

    ``reply`` is the model's final natural-language message; ``tool_calls`` is a
    transcript of every tool the agent invoked, for display and test assertions.
    """

    reply: str
    tool_calls: list = field(default_factory=list)  # list[dict(name, input, result)]


class PawPalAgent:
    """Drives a Claude agent over tools that wrap the PawPal scheduler."""

    def __init__(self, owner, client=None, model=DEFAULT_MODEL):
        """Create an agent bound to ``owner`` (with its pets).

        ``client`` is any object exposing ``messages.create(...)`` — inject a
        fake in tests. When ``None``, a real ``anthropic.Anthropic()`` client is
        constructed lazily on the first ``run()`` so importing this module never
        needs an API key. ``calendar`` holds the most recent built plan.
        """
        self.owner = owner
        self.client = client
        self.model = model
        self.calendar = None  # set by the build_daily_plan tool

    # ── Tool wrappers (thin adapters over pawpal_system methods) ───────────────

    def _find_pet(self, pet_name):
        """Return the owner's pet whose name matches ``pet_name`` (or None)."""
        for pet in self.owner.pets:
            if pet.name == pet_name:
                return pet
        return None

    def _tool_add_pet(self, name, species):
        """Wrap ``Owner.add_pet`` — register a new pet (ignores duplicates)."""
        if self._find_pet(name) is not None:
            return f"Pet '{name}' already exists."
        pet = Pet(name, species)
        self.owner.add_pet(pet)
        return f"Added pet '{name}' ({species})."

    def _tool_add_task(self, pet_name, title, duration_minutes, priority="medium",
                       preferred_time="", category="general", recurrence="none"):
        """Wrap ``Pet.add_activity`` — build a Task and attach it to a pet."""
        pet = self._find_pet(pet_name)
        if pet is None:
            return f"No pet named '{pet_name}'. Add the pet first."
        # Task.__init__ already validates duration and normalizes priority/recurrence.
        task = Task(
            title=title,
            duration_minutes=duration_minutes,
            priority=priority,
            preferred_time=preferred_time or "",
            category=category or "general",
            recurrence=None if recurrence in (None, "none", "") else recurrence,
        )
        pet.add_activity(task)
        return f"Added task '{title}' ({duration_minutes} min, {task.priority}) for {pet_name}."

    def _serialize_task(self, task):
        """Render a Task as a compact dict for tool output."""
        return {
            "title": task.title,
            "pet": task.pet.name if task.pet else None,
            "duration_minutes": task.duration_minutes,
            "priority": task.priority,
            "preferred_time": task.preferred_time or None,
            "category": task.category,
            "recurrence": task.recurrence,
            "status": task.status,
        }

    def _tool_list_tasks(self, pet_name=None, status=None):
        """Wrap ``Owner.all_tasks`` — return serialized, optionally filtered tasks."""
        pet = self._find_pet(pet_name) if pet_name else None
        if pet_name and pet is None:
            return f"No pet named '{pet_name}'."
        tasks = self.owner.all_tasks(pet=pet, status=status)
        return json.dumps([self._serialize_task(t) for t in tasks])

    def _tool_mark_task_done(self, pet_name, title):
        """Wrap ``Task.mark_complete`` — complete a task, queuing recurrences."""
        pet = self._find_pet(pet_name)
        if pet is None:
            return f"No pet named '{pet_name}'."
        for task in pet.activities:
            if task.title == title and not task.is_complete():
                next_task = task.mark_complete(pet=pet)
                if next_task is not None:
                    return (f"Marked '{title}' done. Next {task.recurrence} occurrence "
                            f"queued for {next_task.due_date}.")
                return f"Marked '{title}' done."
        return f"No pending task titled '{title}' for {pet_name}."

    def _tool_build_daily_plan(self):
        """Wrap ``Calendar.build_plan`` — build today's plan and report it."""
        calendar = Calendar()
        calendar.build_plan(self.owner, self.owner.all_tasks())
        self.calendar = calendar
        plan = [
            {
                "start": f"{start // 60}:{start % 60:02d}",
                "end": f"{end // 60}:{end % 60:02d}",
                "task": task.title,
                "pet": task.pet.name if task.pet else None,
                "priority": task.priority,
            }
            for start, end, task in calendar.slots
        ]
        return json.dumps({
            "plan": plan,
            "conflicts": calendar.conflicts,
            "reasoning": calendar.explain(),
        })

    # ── Dispatch ───────────────────────────────────────────────────────────────

    @property
    def _dispatch_table(self):
        """Map each tool name to its wrapper method."""
        return {
            "add_pet": self._tool_add_pet,
            "add_task": self._tool_add_task,
            "list_tasks": self._tool_list_tasks,
            "mark_task_done": self._tool_mark_task_done,
            "build_daily_plan": self._tool_build_daily_plan,
        }

    def _dispatch(self, tool_name, tool_input):
        """Execute a tool by name, returning (result_text, is_error)."""
        handler = self._dispatch_table.get(tool_name)
        if handler is None:
            return f"Unknown tool '{tool_name}'.", True
        try:
            return handler(**tool_input), False
        except Exception as exc:  # surface tool errors back to the model
            return f"Error running '{tool_name}': {exc}", True

    # ── Agent loop ─────────────────────────────────────────────────────────────

    def _system_prompt(self):
        """Fill the system prompt template with the owner's live context."""
        pets = ", ".join(f"{p.name} ({p.species})" for p in self.owner.pets) or "none yet"
        return SYSTEM_PROMPT.format(
            owner_name=self.owner.name,
            available_minutes=self.owner.available_minutes,
            pets=pets,
        )

    def _ensure_client(self):
        """Lazily construct a real Anthropic client if none was injected."""
        if self.client is None:
            import anthropic  # imported here so the module loads without the SDK

            self.client = anthropic.Anthropic()
        return self.client

    def run(self, user_message, max_turns=8):
        """Run the agent on a natural-language request.

        Executes the manual tool-use loop: call the model, run any requested
        tools, feed the results back, and repeat until the model stops calling
        tools (``end_turn``) or ``max_turns`` is reached. Returns an
        ``AgentResult`` with the final reply and a transcript of tool calls.
        """
        client = self._ensure_client()
        system = self._system_prompt()
        messages = [{"role": "user", "content": user_message}]
        tool_calls = []

        for _ in range(max_turns):
            response = client.messages.create(
                model=self.model,
                max_tokens=4096,
                system=system,
                tools=TOOLS,
                messages=messages,
            )

            # Echo the whole assistant turn back (preserves thinking + tool_use).
            messages.append({"role": "assistant", "content": response.content})

            if response.stop_reason != "tool_use":
                reply = "".join(
                    block.text for block in response.content
                    if getattr(block, "type", None) == "text"
                )
                return AgentResult(reply=reply, tool_calls=tool_calls)

            # Execute every tool_use block and collect the results.
            tool_results = []
            for block in response.content:
                if getattr(block, "type", None) != "tool_use":
                    continue
                result_text, is_error = self._dispatch(block.name, block.input or {})
                tool_calls.append({
                    "name": block.name,
                    "input": block.input,
                    "result": result_text,
                })
                tool_results.append({
                    "type": "tool_result",
                    "tool_use_id": block.id,
                    "content": result_text,
                    "is_error": is_error,
                })
            messages.append({"role": "user", "content": tool_results})

        # Hit the turn cap without a natural finish — return what we have.
        return AgentResult(
            reply="(Stopped after reaching the maximum number of tool-use turns.)",
            tool_calls=tool_calls,
        )


def api_key_available():
    """True if an Anthropic API key is configured in the environment."""
    return bool(os.getenv("ANTHROPIC_API_KEY"))
