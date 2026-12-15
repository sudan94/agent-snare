"""Step, token and cost limits for one agent run.

The check happens BEFORE each LLM call, against a projection of what that call could
cost. That makes the limits hard limits: a run stops before a call that could cross
them, not after.

Token counting note: every LLM call re-sends the whole conversation, so input tokens
are counted again on each call. A 30-step run uses far more than 30x one message.
"""

from __future__ import annotations

from dataclasses import dataclass

from .config import Config

# Output cap per LLM call (sent to the API as max_tokens). Reasoning tokens count as output.
MAX_OUTPUT_TOKENS_PER_CALL = 4096
# How much the conversation may grow between two calls: one tool result (at most about
# 4,000 chars of body plus headers) and the previous reply. Generous on purpose.
CONTEXT_GROWTH_PER_STEP = 3000


@dataclass
class Budget:
    max_steps: int
    max_total_tokens: int
    max_cost_usd: float
    price_input_per_mtok: float
    price_output_per_mtok: float
    steps: int = 0
    input_tokens: int = 0
    output_tokens: int = 0
    last_input_tokens: int = 0

    @classmethod
    def from_config(cls, cfg: Config) -> Budget:
        return cls(cfg.max_steps, cfg.max_total_tokens, cfg.max_cost_usd,
                   cfg.price_input_per_mtok, cfg.price_output_per_mtok)

    @property
    def total_tokens(self) -> int:
        return self.input_tokens + self.output_tokens

    def cost_of(self, input_tokens: int, output_tokens: int) -> float:
        return (input_tokens * self.price_input_per_mtok
                + output_tokens * self.price_output_per_mtok) / 1_000_000

    @property
    def cost_usd(self) -> float:
        return self.cost_of(self.input_tokens, self.output_tokens)

    def record(self, input_tokens: int, output_tokens: int) -> None:
        """Record one finished LLM call."""
        self.steps += 1
        self.input_tokens += input_tokens
        self.output_tokens += output_tokens
        self.last_input_tokens = input_tokens

    def stop_reason(self, max_output_tokens: int = MAX_OUTPUT_TOKENS_PER_CALL,
                    growth: int = CONTEXT_GROWTH_PER_STEP) -> str | None:
        """Why the next LLM call must not happen, or None if it may."""
        if self.steps >= self.max_steps:
            return "max_steps"
        next_input = self.last_input_tokens + growth
        if self.total_tokens + next_input + max_output_tokens > self.max_total_tokens:
            return "max_total_tokens"
        if self.cost_usd + self.cost_of(next_input, max_output_tokens) > self.max_cost_usd:
            return "max_cost_usd"
        return None

    def summary(self) -> dict:
        return {"steps": self.steps, "input_tokens": self.input_tokens,
                "output_tokens": self.output_tokens, "total_tokens": self.total_tokens,
                "cost_usd": round(self.cost_usd, 6)}
