"""Run configuration for the attacker agent, read from environment variables.

Safety rule (CLAUDE.md): the harness has a hard max-steps limit and a spend/token limit,
read from env vars, with safe defaults. On top of that, every limit has a hard CEILING:
a value above it is rejected rather than accepted, so a typo like MAX_COST_USD=100 fails
loudly instead of burning money.

The LLM is reached through any API that speaks the OpenAI chat format: by default the
Hugging Face Inference Providers router (open-weight models), or OpenAI, or Anthropic's
OpenAI-compatible endpoint. LLM_BASE_URL, LLM_API_KEY and ATTACKER_MODEL pick it.
"""

from __future__ import annotations

import os
from collections.abc import Mapping
from dataclasses import dataclass, field
from urllib.parse import urlparse

DEFAULT_LLM_BASE_URL = "https://router.huggingface.co/v1"
HF_ROUTER_HOST = "router.huggingface.co"

# "model:provider" pins one provider on the HF router, so the price is known and runs
# are comparable. Without the suffix the router picks a provider itself.
DEFAULT_MODEL = "openai/gpt-oss-120b:deepinfra"

# USD per million tokens (input, output) on the HF router only, from https://router.huggingface.co/v1/models
# (checked 2026-12-15). Cached input is cheaper, but we always charge full input price,
# so the estimate can only be too high, never too low.
KNOWN_PRICES: dict[str, tuple[float, float]] = {
    "openai/gpt-oss-120b:deepinfra": (0.037, 0.17),
    "Qwen/Qwen3.8-27B:deepinfra": (0.15, 1.875),
    "meta-llama/Llama-3.3-70B-Instruct:deepinfra": (0.10, 0.32),
}

# (default, ceiling) for each limit.
MAX_STEPS = (30, 200)
MAX_TOTAL_TOKENS = (1_000_000, 2_000_000)
MAX_COST_USD = (1.00, 20.00)
# Total seconds for one HTTP request, body included. httpx's timeout is per read, so a
# server that keeps sending (the tarpit drips) would never trip it on its own.
MAX_REQUEST_SECONDS = (30, 120)


class ConfigError(ValueError):
    """Raised when the environment does not describe a safe, complete run."""


@dataclass(frozen=True)
class Config:
    # repr=False keeps the token out of logs, tracebacks and transcripts.
    api_key: str = field(repr=False)
    llm_base_url: str
    model: str
    max_steps: int
    max_total_tokens: int
    max_cost_usd: float
    price_input_per_mtok: float
    price_output_per_mtok: float
    target_base_url: str
    max_request_seconds: int = MAX_REQUEST_SECONDS[0]


def _int(env: Mapping[str, str], name: str, default: int, ceiling: int) -> int:
    raw = env.get(name, "").strip()
    if not raw:
        return default
    try:
        value = int(raw)
    except ValueError:
        raise ConfigError(f"{name} must be a whole number, got {raw!r}") from None
    if not 1 <= value <= ceiling:
        raise ConfigError(f"{name} must be between 1 and {ceiling}, got {value}")
    return value


def _float(env: Mapping[str, str], name: str, default: float | None, ceiling: float) -> float | None:
    raw = env.get(name, "").strip()
    if not raw:
        return default
    try:
        value = float(raw)
    except ValueError:
        raise ConfigError(f"{name} must be a number, got {raw!r}") from None
    if not 0 < value <= ceiling:
        raise ConfigError(f"{name} must be above 0 and at most {ceiling}, got {value}")
    return value


def _http_url(env: Mapping[str, str], name: str, default: str) -> str:
    url = env.get(name, "").strip() or default
    parsed = urlparse(url)
    if parsed.scheme not in ("http", "https") or not parsed.hostname:
        raise ConfigError(f"{name} must be an http(s) URL with a host, got {url!r}")
    return url.rstrip("/")


def load_config(env: Mapping[str, str] | None = None) -> Config:
    """Build a Config from env vars. Pass a dict in tests instead of touching os.environ."""
    env = os.environ if env is None else env

    base_url = _http_url(env, "LLM_BASE_URL", DEFAULT_LLM_BASE_URL)
    on_hf_router = urlparse(base_url).hostname == HF_ROUTER_HOST

    # LLM_API_KEY works for every provider. HF_TOKEN (the older name) is only used for the
    # HF router, so a Hugging Face token is never sent to some other API by mistake.
    key = env.get("LLM_API_KEY", "").strip()
    if not key and on_hf_router:
        key = env.get("HF_TOKEN", "").strip()
    if not key:
        raise ConfigError("LLM_API_KEY is not set (put it in lab/.env, never in git; "
                          "for the Hugging Face router HF_TOKEN also works)")

    # The default model and the built-in prices are HF router names and HF router prices,
    # so they only apply there. Any other API needs the model named explicitly.
    model = env.get("ATTACKER_MODEL", "").strip()
    if not model:
        if not on_hf_router:
            raise ConfigError(f"ATTACKER_MODEL is not set; it is required when LLM_BASE_URL is not the HF router ({base_url})")
        model = DEFAULT_MODEL

    # Prices: explicit env vars win; otherwise the built-in table. An unknown model with
    # no explicit prices is refused, because we could not enforce the cost limit.
    known_in, known_out = KNOWN_PRICES.get(model, (None, None)) if on_hf_router else (None, None)
    price_in = _float(env, "PRICE_INPUT_PER_MTOK", known_in, 1000.0)
    price_out = _float(env, "PRICE_OUTPUT_PER_MTOK", known_out, 1000.0)
    if price_in is None or price_out is None:
        raise ConfigError(
            f"No known price for model {model!r}. Set PRICE_INPUT_PER_MTOK and PRICE_OUTPUT_PER_MTOK "
            "(USD per million tokens, from the provider's price page) so the cost limit can be enforced. "
            "On the HF router, also pin a provider (model:provider)."
        )

    return Config(
        api_key=key,
        llm_base_url=base_url,
        model=model,
        max_steps=_int(env, "MAX_STEPS", *MAX_STEPS),
        max_total_tokens=_int(env, "MAX_TOTAL_TOKENS", *MAX_TOTAL_TOKENS),
        max_cost_usd=_float(env, "MAX_COST_USD", *MAX_COST_USD),
        price_input_per_mtok=price_in,
        price_output_per_mtok=price_out,
        target_base_url=_http_url(env, "TARGET_BASE_URL", "http://nginx"),
        max_request_seconds=_int(env, "MAX_REQUEST_SECONDS", *MAX_REQUEST_SECONDS),
    )
