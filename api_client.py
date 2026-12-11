"""
Robust API client with retry logic and error handling.

Supports two backends:
  1. OpenAI SDK (when OPENAI_API_KEY is set)
  2. Codex app-server (when no API key — uses OAuth session)
"""
import fnmatch
import time
import logging
from typing import Optional

from config import (
    OPENAI_BASE_URL, OPENAI_API_KEY,
    OPENAI_TOKEN_PARAM, OPENAI_REASONING_MODELS, OPENAI_REASONING_HEADROOM,
)

logger = logging.getLogger(__name__)

# Default settings
DEFAULT_TIMEOUT = 60  # seconds
DEFAULT_MAX_RETRIES = 3
DEFAULT_RETRY_DELAY = 2  # seconds (will be multiplied exponentially)

# Always import OpenAI types — needed for test patching and the OpenAI code path.
# The openai package is a required dependency regardless of backend.
from openai import (
    OpenAI, APIError, APIConnectionError, RateLimitError, APITimeoutError, BadRequestError,
)

if not OPENAI_API_KEY:
    logger.info("No OPENAI_API_KEY — will route through Codex app-server")


class APIClientError(Exception):
    """Custom exception for API client errors."""

    def __init__(self, message: str, original_error: Optional[Exception] = None):
        super().__init__(message)
        self.original_error = original_error


# Per-model request shape, seeded from config and corrected by the API's own 400s.
_capabilities: dict[str, dict] = {}
_MAX_ADAPTATIONS = 2  # token parameter, then temperature


def reset_capabilities():
    """Forget learned per-model request shapes."""
    _capabilities.clear()


def is_reasoning_model(model: str) -> bool:
    """True if the model matches an OPENAI_REASONING_MODELS pattern."""
    name = (model or "").lower()
    return any(fnmatch.fnmatch(name, p) for p in OPENAI_REASONING_MODELS)


def _caps(model: str) -> dict:
    caps = _capabilities.get(model)
    if caps is None:
        if OPENAI_TOKEN_PARAM in ("max_tokens", "max_completion_tokens"):
            token_param = OPENAI_TOKEN_PARAM
        else:
            token_param = "max_completion_tokens" if is_reasoning_model(model) else "max_tokens"
        caps = {"token_param": token_param, "temperature": True}
        _capabilities[model] = caps
    return caps


def divergence_hint(temperature: float) -> Optional[str]:
    """Prompt-level stand-in for temperature on models that refuse it."""
    if temperature >= 1.1:
        return ("Sampling note: maximal divergence. Favour strange, low-probability and mutually "
                "incompatible ideas over safe ones; do not repeat earlier framings.")
    if temperature >= 0.8:
        return ("Sampling note: high divergence. Prefer surprising, non-obvious ideas; "
                "discard the first idea that comes to mind.")
    if temperature <= 0.5:
        return "Sampling note: low divergence. Be precise, conservative and analytical."
    return None


def _with_hint(messages: list[dict], hint: Optional[str]) -> list[dict]:
    if not hint:
        return messages
    if any(m.get("role") == "system" for m in messages):
        return [
            {**m, "content": m["content"] + "\n\n" + hint} if m.get("role") == "system" else m
            for m in messages
        ]
    return [{"role": "system", "content": hint}] + messages


def build_request(
    model: str,
    messages: list[dict],
    temperature: float,
    max_tokens: int,
    json_response: bool = True,
    reasoning_effort: Optional[str] = None,
) -> dict:
    """Chat completion kwargs for this model's known capabilities.

    Classic models get temperature + max_tokens unchanged. Reasoning models get
    max_completion_tokens, reasoning_effort if given, and temperature only while they
    accept it (effort none/unset and no earlier refusal); otherwise a prompt-level hint.
    """
    caps = _caps(model)
    reasoning = caps["token_param"] == "max_completion_tokens"
    effort = reasoning_effort if reasoning else None
    send_temperature = caps["temperature"] and effort in (None, "none")

    kwargs = {"model": model}
    if send_temperature:
        kwargs["messages"] = messages
        kwargs["temperature"] = temperature
    else:
        kwargs["messages"] = _with_hint(messages, divergence_hint(temperature))

    budget = max_tokens
    if reasoning and effort not in (None, "none"):
        budget += OPENAI_REASONING_HEADROOM
    kwargs[caps["token_param"]] = budget

    if effort:
        kwargs["reasoning_effort"] = effort
    if json_response:
        kwargs["response_format"] = {"type": "json_object"}
    return kwargs


def _learn_from_error(model: str, error: Exception) -> bool:
    """Adjust the model's request shape from a 400; True if a retry is worthwhile."""
    msg = str(error).lower()
    caps = _caps(model)
    if "max_tokens" in msg and "max_completion_tokens" in msg and caps["token_param"] != "max_completion_tokens":
        caps["token_param"] = "max_completion_tokens"
        logger.info(f"{model}: switching to max_completion_tokens")
        return True
    if "temperature" in msg and ("unsupported" in msg or "not support" in msg) and caps["temperature"]:
        caps["temperature"] = False
        logger.info(f"{model}: temperature refused, using prompt-level divergence")
        return True
    return False


def _create_adaptive(client, model, messages, temperature, max_tokens, json_response, reasoning_effort):
    args = (model, messages, temperature, max_tokens, json_response, reasoning_effort)
    for _ in range(_MAX_ADAPTATIONS):
        try:
            return client.chat.completions.create(**build_request(*args))
        except BadRequestError as e:
            if not _learn_from_error(model, e):
                raise
    return client.chat.completions.create(**build_request(*args))


def split_meta(result) -> tuple:
    """(content, meta) from chat_completion(..., return_meta=True), tolerant of plain strings."""
    if isinstance(result, tuple) and len(result) == 2:
        return result
    return result, {}


def _finish_reason(response) -> Optional[str]:
    try:
        fr = response.choices[0].finish_reason
        return fr if isinstance(fr, str) else None
    except Exception:
        return None


def _usage(response) -> dict:
    u = getattr(response, "usage", None)
    out = {}
    for k in ("prompt_tokens", "completion_tokens"):
        v = getattr(u, k, None)
        if isinstance(v, int):
            out[k] = v
    details = getattr(u, "completion_tokens_details", None)
    rt = getattr(details, "reasoning_tokens", None)
    if isinstance(rt, int):
        out["reasoning_tokens"] = rt
    return out


def get_client(timeout: int = DEFAULT_TIMEOUT) -> "OpenAI":
    """Create OpenAI client with configured settings."""
    if not OPENAI_API_KEY:
        raise APIClientError(
            "OPENAI_API_KEY not set. Set it in environment or .env file.\n"
            "Or install Codex CLI and run 'codex login' to use OAuth instead."
        )

    return OpenAI(
        base_url=OPENAI_BASE_URL,
        api_key=OPENAI_API_KEY,
        timeout=timeout
    )


def chat_completion(
    messages: list[dict],
    temperature: float,
    max_tokens: int,
    model: str = None,
    json_response: bool = True,
    reasoning_effort: Optional[str] = None,
    timeout: int = DEFAULT_TIMEOUT,
    max_retries: int = DEFAULT_MAX_RETRIES,
    retry_delay: float = DEFAULT_RETRY_DELAY,
    return_meta: bool = False,
):
    """
    Make a chat completion request with retry logic.

    A reply cut off at the token limit (finish_reason "length") is requested once more with
    twice the budget; if it is still cut off it is returned as is and flagged truncated, so the
    caller can salvage its complete items instead of losing the whole reply.

    Args:
        messages: List of message dicts (role, content)
        temperature: Sampling temperature
        max_tokens: Maximum response tokens
        model: Model to use (default: config.resolve_role("cc"))
        json_response: Request JSON response format
        reasoning_effort: Sent to reasoning models only
        timeout: Request timeout in seconds
        max_retries: Maximum retry attempts
        retry_delay: Base delay between retries (exponential backoff)
        return_meta: Return (content, meta) with finish_reason, truncated, max_tokens, usage

    Returns:
        Response content string, or (content, meta) with return_meta

    Raises:
        APIClientError: If all retries fail
    """
    # Route through Codex app-server when no API key
    if not OPENAI_API_KEY:
        content = _codex_chat_completion(
            messages, temperature, max_tokens, model,
            json_response, max_retries, retry_delay
        )
        meta = {"finish_reason": None, "truncated": False, "max_tokens": max_tokens, "usage": {}}
        return (content, meta) if return_meta else content

    if model is None:
        from config import resolve_role
        model = resolve_role("cc")[0]

    client = get_client(timeout)

    last_error = None

    for attempt in range(max_retries):
        try:
            response = _create_adaptive(
                client, model, messages, temperature, max_tokens, json_response, reasoning_effort
            )
            budget = max_tokens
            if _finish_reason(response) == "length":
                budget = max_tokens * 2
                logger.warning(f"{model}: reply cut at {max_tokens} tokens, retrying with {budget}")
                response = _create_adaptive(
                    client, model, messages, temperature, budget, json_response, reasoning_effort
                )
            content = response.choices[0].message.content
            truncated = _finish_reason(response) == "length"
            if truncated:
                logger.warning(f"{model}: reply still cut at {budget} tokens; caller salvages it")

            # Validate response is not None/empty - these are retryable
            if content is None:
                logger.warning(f"API returned None content (attempt {attempt + 1}/{max_retries})")
                last_error = APIClientError("API returned None content")
                if attempt < max_retries - 1:
                    sleep_time = retry_delay * (2 ** attempt)
                    logger.info(f"Retrying in {sleep_time}s...")
                    time.sleep(sleep_time)
                continue

            if not content.strip():
                logger.warning(f"API returned empty content (attempt {attempt + 1}/{max_retries})")
                last_error = APIClientError("API returned empty content")
                if attempt < max_retries - 1:
                    sleep_time = retry_delay * (2 ** attempt)
                    logger.info(f"Retrying in {sleep_time}s...")
                    time.sleep(sleep_time)
                continue

            if return_meta:
                return content, {"finish_reason": _finish_reason(response), "truncated": truncated,
                                 "max_tokens": budget, "usage": _usage(response)}
            return content

        except APITimeoutError as e:
            last_error = e
            logger.warning(f"API timeout (attempt {attempt + 1}/{max_retries}): {e}")

        except RateLimitError as e:
            last_error = e
            logger.warning(f"Rate limited (attempt {attempt + 1}/{max_retries}): {e}")
            # Rate limits need longer wait
            time.sleep(retry_delay * (2 ** attempt) * 2)
            continue

        except APIConnectionError as e:
            last_error = e
            logger.warning(f"Connection error (attempt {attempt + 1}/{max_retries}): {e}")

        except APIError as e:
            last_error = e
            # Don't retry on 4xx errors (client errors)
            if hasattr(e, 'status_code') and 400 <= e.status_code < 500:
                raise APIClientError(
                    f"API client error (not retryable): {e}",
                    original_error=e
                )
            logger.warning(f"API error (attempt {attempt + 1}/{max_retries}): {e}")

        except Exception as e:
            last_error = e
            logger.error(f"Unexpected error (attempt {attempt + 1}/{max_retries}): {e}")
            # Don't retry unknown errors
            raise APIClientError(
                f"Unexpected error: {e}",
                original_error=e
            )

        # Exponential backoff
        if attempt < max_retries - 1:
            sleep_time = retry_delay * (2 ** attempt)
            logger.info(f"Retrying in {sleep_time}s...")
            time.sleep(sleep_time)

    # All retries exhausted
    raise APIClientError(
        f"API request failed after {max_retries} attempts. Last error: {last_error}",
        original_error=last_error
    )


def _codex_chat_completion(
    messages: list[dict],
    temperature: float,
    max_tokens: int,
    model: str = None,
    json_response: bool = True,
    max_retries: int = DEFAULT_MAX_RETRIES,
    retry_delay: float = DEFAULT_RETRY_DELAY
) -> str:
    """Route chat completion through Codex app-server."""
    from codex_client import codex_chat_completion, CodexClientError

    # When json_response is requested, add explicit instruction
    # (Codex app-server doesn't support response_format parameter)
    if json_response:
        has_system = any(m.get("role") == "system" for m in messages)
        if has_system:
            messages = [
                {**m, "content": m["content"] + "\n\nIMPORTANT: Output ONLY valid JSON, no other text."}
                if m.get("role") == "system" else m
                for m in messages
            ]
        else:
            messages = [{"role": "system", "content": "Output ONLY valid JSON, no other text."}] + messages

    last_error = None
    for attempt in range(max_retries):
        try:
            content = codex_chat_completion(
                messages=messages,
                temperature=temperature,
                model=model,
            )
            if content and content.strip():
                return content
            last_error = APIClientError("Codex returned empty content")
        except CodexClientError as e:
            last_error = e
            logger.warning(f"Codex error (attempt {attempt + 1}/{max_retries}): {e}")

        if attempt < max_retries - 1:
            sleep_time = retry_delay * (2 ** attempt)
            time.sleep(sleep_time)

    raise APIClientError(
        f"Codex request failed after {max_retries} attempts: {last_error}",
        original_error=last_error
    )
