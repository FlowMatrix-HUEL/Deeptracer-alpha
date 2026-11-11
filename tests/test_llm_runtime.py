from __future__ import annotations

import os
from unittest.mock import patch

import pytest

from deeptracer.agents import utils as agent_utils
from deeptracer.modeling import llm


_ENV_KEYS = (
    "DEEPTRACER_AGENTS_ENABLED",
    "OPENAI_API_KEY",
    "OPENAI_BASE_URL",
    "DEEPTRACER_MODEL_NAME",
    "OPENAI_MODEL",
    "DEEPTRACER_STRUCTURED_OUTPUT_METHOD",
    "ALL_PROXY",
    "all_proxy",
    "HTTP_PROXY",
    "http_proxy",
    "HTTPS_PROXY",
    "https_proxy",
)


def _clean(monkeypatch: pytest.MonkeyPatch, **env: str) -> None:
    for key in _ENV_KEYS:
        monkeypatch.delenv(key, raising=False)
    for key, value in env.items():
        monkeypatch.setenv(key, value)
    monkeypatch.setattr(llm, "_load_local_model_env", lambda: "")
    monkeypatch.setattr(llm, "_last_model_error", None, raising=False)
    llm.get_chat_model.cache_clear()


@pytest.fixture(autouse=True)
def _clear_model_cache():
    yield
    llm.get_chat_model.cache_clear()


def test_socks_all_proxy_is_bypassed_when_http_proxy_exists(monkeypatch):
    """A socks:// ALL_PROXY breaks httpx construction; HTTP_PROXY already routes traffic."""
    _clean(
        monkeypatch,
        DEEPTRACER_AGENTS_ENABLED="true",
        OPENAI_API_KEY="test-key",
        DEEPTRACER_MODEL_NAME="deepseek-flash",
        OPENAI_BASE_URL="https://api.deepseek.com",
        ALL_PROXY="socks://127.0.0.1:7897/",
        HTTP_PROXY="http://127.0.0.1:7897/",
    )
    seen: dict[str, object] = {}

    class FakeChatOpenAI:
        def __init__(self, **kwargs):
            seen["all_proxy"] = os.getenv("ALL_PROXY")
            seen["model"] = kwargs.get("model")

    with patch("langchain_openai.ChatOpenAI", FakeChatOpenAI):
        model = llm.get_chat_model(optional=True)

    assert model is not None
    assert seen["all_proxy"] is None
    assert seen["model"] == "deepseek-flash"
    # The caller's environment must be restored afterwards.
    assert os.getenv("ALL_PROXY") == "socks://127.0.0.1:7897/"


def test_construction_failure_is_exposed_in_runtime(monkeypatch):
    _clean(
        monkeypatch,
        DEEPTRACER_AGENTS_ENABLED="true",
        OPENAI_API_KEY="test-key",
        DEEPTRACER_MODEL_NAME="deepseek-flash",
        OPENAI_BASE_URL="https://api.deepseek.com",
    )

    class BrokenChatOpenAI:
        def __init__(self, **kwargs):
            raise ValueError("unknown scheme")

    with patch("langchain_openai.ChatOpenAI", BrokenChatOpenAI):
        assert llm.get_chat_model(optional=True) is None

    runtime = llm.describe_model_runtime()
    assert "unknown scheme" in (runtime.get("llmError") or "")


def test_deepseek_uses_json_mode(monkeypatch):
    monkeypatch.setenv("DEEPTRACER_MODEL_NAME", "deepseek-flash")
    monkeypatch.setenv("OPENAI_BASE_URL", "https://api.deepseek.com")
    monkeypatch.delenv("DEEPTRACER_STRUCTURED_OUTPUT_METHOD", raising=False)

    assert agent_utils.structured_output_method() == "json_mode"


def test_non_deepseek_keeps_provider_default(monkeypatch):
    monkeypatch.setenv("DEEPTRACER_MODEL_NAME", "gpt-4.1-mini")
    monkeypatch.setenv("OPENAI_BASE_URL", "https://api.openai.com/v1")
    monkeypatch.delenv("DEEPTRACER_STRUCTURED_OUTPUT_METHOD", raising=False)

    assert agent_utils.structured_output_method() is None


def test_explicit_structured_method_wins(monkeypatch):
    monkeypatch.setenv("DEEPTRACER_STRUCTURED_OUTPUT_METHOD", "function_calling")
    monkeypatch.setenv("DEEPTRACER_MODEL_NAME", "deepseek-flash")

    assert agent_utils.structured_output_method() == "function_calling"


def test_build_structured_chain_passes_json_mode_for_deepseek(monkeypatch):
    monkeypatch.setenv("DEEPTRACER_MODEL_NAME", "deepseek-flash")
    monkeypatch.setenv("OPENAI_BASE_URL", "https://api.deepseek.com")
    monkeypatch.delenv("DEEPTRACER_STRUCTURED_OUTPUT_METHOD", raising=False)
    calls: dict[str, object] = {}

    class FakeLlm:
        def with_structured_output(self, schema, method=None):
            calls["method"] = method
            return "chain"

    assert agent_utils.build_structured_chain(FakeLlm(), object()) == "chain"
    assert calls["method"] == "json_mode"


def test_build_structured_chain_keeps_provider_default(monkeypatch):
    monkeypatch.setenv("DEEPTRACER_MODEL_NAME", "gpt-4.1-mini")
    monkeypatch.setenv("OPENAI_BASE_URL", "https://api.openai.com/v1")
    monkeypatch.delenv("DEEPTRACER_STRUCTURED_OUTPUT_METHOD", raising=False)
    calls: dict[str, object] = {}

    class FakeLlm:
        def with_structured_output(self, schema, method=None):
            calls["method"] = method
            return "chain"

    assert agent_utils.build_structured_chain(FakeLlm(), object()) == "chain"
    assert calls["method"] is None
