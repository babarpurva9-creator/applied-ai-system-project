"""Tests for the PawPal+ agentic workflow (pawpal_agent.py).

These run fully offline: a FakeClient returns scripted Claude responses so the
agent loop can be exercised without an API key or network. One opt-in live test
runs the real agent only when ANTHROPIC_API_KEY is set.
"""

import json
import os
import sys
from types import SimpleNamespace

import pytest

# Make the project root importable when running pytest from anywhere.
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from pawpal_system import Owner, Pet, Task
from pawpal_agent import PawPalAgent, AgentResult


# ── Fake Claude client ─────────────────────────────────────────────────────────
# The agent loop only reads .content / .stop_reason from a response and
# .type / .name / .input / .id / .text from blocks, so SimpleNamespace suffices.

def text_block(text):
    """Build a fake assistant text block."""
    return SimpleNamespace(type="text", text=text)


def tool_use_block(name, tool_input, block_id="tu_1"):
    """Build a fake tool_use block."""
    return SimpleNamespace(type="tool_use", name=name, input=tool_input, id=block_id)


def message(content, stop_reason):
    """Build a fake Claude Message (content list + stop_reason)."""
    return SimpleNamespace(content=content, stop_reason=stop_reason)


class FakeMessages:
    """Stand-in for client.messages — pops scripted responses in order."""

    def __init__(self, scripted):
        self._scripted = list(scripted)
        self.calls = []  # each create() call's kwargs, for assertions

    def create(self, **kwargs):
        self.calls.append(kwargs)
        if not self._scripted:
            raise AssertionError("FakeMessages.create called more times than scripted")
        return self._scripted.pop(0)


class FakeClient:
    """Stand-in for anthropic.Anthropic() with a scripted messages endpoint."""

    def __init__(self, scripted):
        self.messages = FakeMessages(scripted)


def make_owner():
    """An owner with a single dog, matching the app's typical setup."""
    owner = Owner("Sam", available_minutes=120, preferred_times=["morning"])
    owner.add_pet(Pet("Bruno", "dog"))
    return owner


# ── Tool wrappers in isolation (no LLM involved) ───────────────────────────────

def test_add_task_tool_adds_activity_to_pet():
    """add_task should create a Task and attach it to the named pet."""
    agent = PawPalAgent(make_owner(), client=FakeClient([]))
    result = agent._tool_add_task("Bruno", "Morning walk", 20, priority="high",
                                  preferred_time="morning", category="exercise")

    pet = agent._find_pet("Bruno")
    assert len(pet.activities) == 1
    task = pet.activities[0]
    assert task.title == "Morning walk"
    assert task.priority == "high"
    assert task.pet is pet          # back-reference set via add_activity
    assert "Morning walk" in result


def test_add_task_tool_rejects_unknown_pet():
    """add_task for a missing pet should not raise and should report the problem."""
    agent = PawPalAgent(make_owner(), client=FakeClient([]))
    result = agent._tool_add_task("Ghost", "Feed", 10)
    assert "No pet named 'Ghost'" in result
    assert agent._find_pet("Bruno").activities == []


def test_list_tasks_tool_serializes_and_filters_by_status():
    """list_tasks should return JSON and honor the status filter."""
    agent = PawPalAgent(make_owner(), client=FakeClient([]))
    agent._tool_add_task("Bruno", "Walk", 20, priority="high")
    agent._tool_add_task("Bruno", "Feed", 10, priority="high")
    agent._tool_mark_task_done("Bruno", "Walk")

    pending = json.loads(agent._tool_list_tasks(status="pending"))
    titles = [t["title"] for t in pending]
    assert titles == ["Feed"]                     # completed Walk excluded
    assert pending[0]["pet"] == "Bruno"           # serialized back-reference


def test_mark_task_done_tool_queues_recurrence():
    """Completing a daily task should queue tomorrow's occurrence."""
    agent = PawPalAgent(make_owner(), client=FakeClient([]))
    agent._tool_add_task("Bruno", "Feed", 10, priority="high", recurrence="daily")

    result = agent._tool_mark_task_done("Bruno", "Feed")

    pet = agent._find_pet("Bruno")
    statuses = sorted(t.status for t in pet.activities)
    assert statuses == ["complete", "pending"]    # original done + next queued
    assert "Next daily occurrence" in result


def test_build_daily_plan_tool_returns_slots_and_conflicts():
    """build_daily_plan should schedule tasks and flag same-window conflicts."""
    agent = PawPalAgent(make_owner(), client=FakeClient([]))
    # Two feeding tasks in the same window -> a conflict, per Calendar._detect_conflicts.
    agent._tool_add_task("Bruno", "Feed kibble", 10, priority="high",
                         preferred_time="morning", category="feeding")
    agent._tool_add_task("Bruno", "Feed treats", 10, priority="high",
                         preferred_time="morning", category="feeding")

    payload = json.loads(agent._tool_build_daily_plan())

    assert len(payload["plan"]) == 2
    assert any("feeding" in note for note in payload["conflicts"])
    assert agent.calendar is not None             # cached for the UI


# ── Agent loop with a mocked LLM ───────────────────────────────────────────────

def test_agent_dispatches_single_tool_then_stops():
    """A scripted add_task -> end_turn run mutates state and returns the reply."""
    scripted = [
        message([tool_use_block("add_task",
                                {"pet_name": "Bruno", "title": "Walk",
                                 "duration_minutes": 20, "priority": "high"})],
                stop_reason="tool_use"),
        message([text_block("Added Bruno's walk!")], stop_reason="end_turn"),
    ]
    agent = PawPalAgent(make_owner(), client=FakeClient(scripted))

    result = agent.run("Add a 20 minute high priority walk for Bruno")

    assert isinstance(result, AgentResult)
    assert result.reply == "Added Bruno's walk!"
    assert len(agent._find_pet("Bruno").activities) == 1
    assert result.tool_calls[0]["name"] == "add_task"


def test_agent_runs_multi_tool_sequence():
    """add_task then build_daily_plan should produce a populated plan."""
    scripted = [
        message([tool_use_block("add_task",
                                {"pet_name": "Bruno", "title": "Walk",
                                 "duration_minutes": 20, "priority": "high",
                                 "preferred_time": "morning"},
                                block_id="a")],
                stop_reason="tool_use"),
        message([tool_use_block("build_daily_plan", {}, block_id="b")],
                stop_reason="tool_use"),
        message([text_block("Here's your plan.")], stop_reason="end_turn"),
    ]
    agent = PawPalAgent(make_owner(), client=FakeClient(scripted))

    result = agent.run("Add a walk and build my plan")

    assert [c["name"] for c in result.tool_calls] == ["add_task", "build_daily_plan"]
    assert len(agent.calendar.slots) == 1
    assert agent.calendar.slots[0][2].title == "Walk"


def test_agent_handles_unknown_tool_gracefully():
    """An unknown tool should yield an is_error result and not crash the loop."""
    scripted = [
        message([tool_use_block("teleport_pet", {"pet_name": "Bruno"})],
                stop_reason="tool_use"),
        message([text_block("Sorry, I can't do that.")], stop_reason="end_turn"),
    ]
    agent = PawPalAgent(make_owner(), client=FakeClient(scripted))

    result = agent.run("Teleport Bruno")

    assert "Unknown tool" in result.tool_calls[0]["result"]
    assert result.reply == "Sorry, I can't do that."


def test_agent_stops_at_max_turns():
    """A model that never stops calling tools should hit the max_turns guard."""
    # Every scripted response asks for another tool call — no end_turn ever.
    scripted = [
        message([tool_use_block("list_tasks", {}, block_id=f"t{i}")],
                stop_reason="tool_use")
        for i in range(10)
    ]
    agent = PawPalAgent(make_owner(), client=FakeClient(scripted))

    result = agent.run("Loop forever", max_turns=3)

    assert "maximum number of tool-use turns" in result.reply
    assert len(result.tool_calls) == 3           # exactly max_turns tool calls
    assert len(agent.client.messages.calls) == 3


# ── Opt-in live smoke test (skipped without an API key) ────────────────────────

@pytest.mark.skipif(
    not os.getenv("ANTHROPIC_API_KEY"),
    reason="ANTHROPIC_API_KEY not set; skipping live agent test.",
)
def test_agent_live_smoke():
    """End-to-end run against the real API (only when a key is configured)."""
    agent = PawPalAgent(make_owner())  # real anthropic client built lazily
    result = agent.run(
        "Add a 20-minute high-priority morning walk for Bruno, then build my plan."
    )
    assert isinstance(result.reply, str) and result.reply
    assert any(c["name"] == "add_task" for c in result.tool_calls)
