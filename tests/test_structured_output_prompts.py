from __future__ import annotations

import pytest

from deeptracer.agents import (
    memory_agent,
    performance_agent,
    refactor_agent,
    structure_agent,
    teaching_agent,
)
from deeptracer.agents.utils import invoke_structured_or_fallback


class _FakeResult:
    def model_dump(self) -> dict:
        return {"ok": True}


class _FakeChain:
    def invoke(self, payload: dict) -> _FakeResult:
        return _FakeResult()


class _FakePrompt:
    def __or__(self, other) -> _FakeChain:
        return _FakeChain()


class _FakePromptFactory:
    def __init__(self) -> None:
        self.messages = None

    def from_messages(self, messages):
        self.messages = messages
        return _FakePrompt()


class _FakeLlm:
    def with_structured_output(self, schema, method=None):
        return object()


def _install_fakes(monkeypatch: pytest.MonkeyPatch, module):
    prompt_factory = _FakePromptFactory()
    monkeypatch.setattr(module, "ChatPromptTemplate", prompt_factory)
    monkeypatch.setattr(module, "get_chat_model", lambda optional=True: _FakeLlm())
    return prompt_factory


@pytest.mark.parametrize(
    ("module", "runner", "args"),
    [
        (
            structure_agent,
            structure_agent.run_structure_agent,
            (
                "def demo():\n    return 1\n",
                {"analysisMap": {"ast": {"summary": "s", "cards": [{}, {}, {"value": "demo"}], "points": []}}},
            ),
        ),
        (
            memory_agent,
            memory_agent.run_memory_agent,
            (
                "def demo():\n    return 1\n",
                {"analysisMap": {"memory": {"summary": "s", "cards": [{"value": "heap"}], "points": []}}},
            ),
        ),
        (
            performance_agent,
            performance_agent.run_performance_agent,
            (
                "def demo():\n    return 1\n",
                {"analysisMap": {"performance": {"summary": "s", "cards": [{}, {"value": "demo"}], "points": []}}},
            ),
        ),
        (
            refactor_agent,
            refactor_agent.run_refactor_agent,
            (
                "def demo():\n    return 1\n",
                {"suggestions": []},
                {"summary": "structure"},
                {"summary": "performance"},
                {"summary": "memory"},
            ),
        ),
        (
            teaching_agent,
            teaching_agent.run_teaching_agent,
            (
                "def demo():\n    return 1\n",
                {"focus_function": "demo"},
                {"summary": "performance"},
                {"summary": "memory"},
                {"suggestions": []},
            ),
        ),
    ],
)
def test_structured_output_prompts_include_json(monkeypatch: pytest.MonkeyPatch, module, runner, args):
    prompt_factory = _install_fakes(monkeypatch, module)

    runner(*args)

    assert prompt_factory.messages is not None
    rendered = " ".join(content for _, content in prompt_factory.messages).lower()
    assert "json" in rendered
    assert "简体中文" in rendered


def test_structured_agent_failure_is_marked_as_fallback():
    class FailingChain:
        def invoke(self, payload):
            raise RuntimeError("upstream unavailable")

    result = invoke_structured_or_fallback(
        FailingChain(),
        {},
        {"summary": "local"},
    )

    assert result["summary"] == "local"
    assert result["_agentStatus"] == "fallback"
    assert "upstream unavailable" in result["_agentError"]


def test_structured_agent_success_is_marked_as_model_output():
    class SuccessfulChain:
        def invoke(self, payload):
            return {"summary": "model"}

    result = invoke_structured_or_fallback(
        SuccessfulChain(),
        {},
        {"summary": "local"},
    )

    assert result == {"summary": "model", "_agentStatus": "model"}
