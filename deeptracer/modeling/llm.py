from __future__ import annotations

import contextlib
import os
from functools import lru_cache

from deeptracer.workflow.env_utils import build_env_local


_last_model_error: str | None = None


def _socks_proxy_keys() -> list[str]:
    keys: list[str] = []
    for name in ("ALL_PROXY", "all_proxy"):
        if (os.getenv(name) or "").strip().lower().startswith("socks"):
            keys.append(name)
    return keys


def _has_http_proxy() -> bool:
    return any(
        (os.getenv(name) or "").strip()
        for name in ("HTTP_PROXY", "http_proxy", "HTTPS_PROXY", "https_proxy")
    )


@contextlib.contextmanager
def _without_unsupported_socks_proxy():
    """Hide a socks:// ALL_PROXY while the HTTP client is constructed.

    httpx rejects the ``socks://`` scheme (it only understands ``socks5://``
    and requires the optional socksio package). When HTTP(S)_PROXY is already
    configured, dropping ALL_PROXY for this construction keeps proxying intact
    and avoids a hard failure that would otherwise disable every agent.
    """

    keys = _socks_proxy_keys()
    if not keys or not _has_http_proxy():
        yield
        return
    saved = {name: os.environ.pop(name) for name in keys}
    try:
        yield
    finally:
        os.environ.update(saved)


@lru_cache(maxsize=1)
def _load_local_model_env() -> str:
    builder = build_env_local()
    return str(builder.load(override=False))


def agents_enabled() -> bool:
    value = os.getenv("DEEPTRACER_AGENTS_ENABLED", "true").strip().lower()
    return value not in {"0", "false", "no", "off", "disabled"}


@lru_cache(maxsize=1)
def get_chat_model(optional: bool = False):
    global _last_model_error

    _load_local_model_env()
    if not agents_enabled():
        if optional:
            return None
        raise ValueError("DeepTracer agents are disabled by configuration.")
    provider = os.getenv("DEEPTRACER_MODEL_PROVIDER", "openai").lower().strip()
    model_name = os.getenv("DEEPTRACER_MODEL_NAME") or os.getenv("OPENAI_MODEL") or "gpt-4.1-mini"

    if provider != "openai":
        if optional:
            return None
        raise ValueError(f"Unsupported model provider: {provider}")

    api_key = os.getenv("OPENAI_API_KEY")
    if not api_key:
        if optional:
            return None
        raise ValueError("OPENAI_API_KEY is missing. Please configure your model API first.")

    try:
        from langchain_openai import ChatOpenAI

        kwargs = {
            "model": model_name,
            "temperature": float(os.getenv("DEEPTRACER_MODEL_TEMPERATURE", "0.2")),
            "api_key": api_key,
            "timeout": float(os.getenv("DEEPTRACER_MODEL_TIMEOUT_SECONDS", "30.0")),
            "max_retries": int(os.getenv("DEEPTRACER_MODEL_MAX_RETRIES", "0")),
        }
        base_url = os.getenv("OPENAI_BASE_URL")
        if base_url:
            kwargs["base_url"] = base_url

        with _without_unsupported_socks_proxy():
            model = ChatOpenAI(**kwargs)
        _last_model_error = None
        return model
    except Exception as exc:
        _last_model_error = f"{type(exc).__name__}: {exc}"
        if optional:
            return None
        raise


def describe_model_runtime() -> dict[str, object]:
    _load_local_model_env()
    provider = os.getenv("DEEPTRACER_MODEL_PROVIDER", "openai").lower().strip()
    model_name = os.getenv("DEEPTRACER_MODEL_NAME") or os.getenv("OPENAI_MODEL") or "gpt-4.1-mini"
    has_api_key = bool(os.getenv("OPENAI_API_KEY"))
    enabled = agents_enabled()
    return {
        "provider": provider,
        "model": model_name,
        "agentsEnabled": enabled,
        "llmConfigured": enabled and has_api_key and provider == "openai",
        "llmError": _last_model_error,
    }
