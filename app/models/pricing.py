"""List prices of Claude models, to work out what a call costs.

Checked on 2026-12-23 against
https://platform.claude.com/docs/en/about-claude/pricing. Nothing updates this
table automatically: check that page when you change a model.
"""

from dataclasses import dataclass
from decimal import Decimal

# Extra charge for US-only inference, which a workspace can turn on by default.
US_INFERENCE_FACTOR = Decimal("1.1")

_MILLION = Decimal(1_000_000)


@dataclass(frozen=True)
class Rates:
    """US dollars per million tokens. Cache writes are for the 5-minute cache."""

    input: Decimal
    cache_write: Decimal
    cache_read: Decimal
    output: Decimal

    def cost(
        self,
        input_tokens: int = 0,
        cache_write_tokens: int = 0,
        cache_read_tokens: int = 0,
        output_tokens: int = 0,
    ) -> Decimal:
        return (
            self.input * input_tokens
            + self.cache_write * cache_write_tokens
            + self.cache_read * cache_read_tokens
            + self.output * output_tokens
        ) / _MILLION


@dataclass(frozen=True)
class ModelPrice:
    rates: Rates
    # Models the API may answer with when this one refuses. Both are paid for.
    fallbacks: tuple[str, ...] = ()
    # Rates for prompts longer than LONG_PROMPT_TOKENS, when they differ.
    long_prompt_rates: Rates | None = None

    def rates_for(self, prompt_tokens: int) -> Rates:
        if self.long_prompt_rates and prompt_tokens > LONG_PROMPT_TOKENS:
            return self.long_prompt_rates
        return self.rates


LONG_PROMPT_TOKENS = 100_000


def _rates(input: str, cache_write: str, cache_read: str, output: str) -> Rates:
    return Rates(*map(Decimal, (input, cache_write, cache_read, output)))


_OPUS_5 = _rates("5", "6.25", "0.50", "25")
_OPUS_5_5 = _rates("4", "5", "0.20", "20")
_SONNET_5 = _rates("2", "2.50", "0.20", "10")
_SONNET_5_5 = _rates("2", "2.50", "0.10", "10")
_FABLE_5_FALLBACKS = ("claude-opus-5", "claude-opus-4-8")

CLAUDE_PRICES = {
    "claude-fable-5-2": ModelPrice(
        _rates("8", "10", "0.20", "40"),
        ("claude-fable-5-1", *_FABLE_5_FALLBACKS),
    ),
    "claude-fable-5-1": ModelPrice(
        _rates("10", "12.50", "0.25", "50"), _FABLE_5_FALLBACKS
    ),
    "claude-fable-5": ModelPrice(
        _rates("10", "12.50", "1", "50"), _FABLE_5_FALLBACKS
    ),
    "claude-opus-5-6": ModelPrice(
        _OPUS_5_5, ("claude-opus-5-5", "claude-opus-5", "claude-opus-4-8")
    ),
    "claude-opus-5-5": ModelPrice(
        _OPUS_5_5, ("claude-opus-5", "claude-opus-4-8")
    ),
    "claude-opus-5": ModelPrice(_OPUS_5, ("claude-opus-4-8",)),
    "claude-opus-4-8": ModelPrice(_OPUS_5),
    "claude-sonnet-5-6": ModelPrice(
        _SONNET_5_5, ("claude-sonnet-5-5", "claude-sonnet-5")
    ),
    "claude-sonnet-5-5": ModelPrice(_SONNET_5_5, ("claude-sonnet-5",)),
    "claude-sonnet-5": ModelPrice(_SONNET_5),
    "claude-haiku-5-5": ModelPrice(
        _rates("0.10", "0.125", "0.01", "0.50"),
        long_prompt_rates=_rates("0.50", "0.625", "0.05", "2.50"),
    ),
}
