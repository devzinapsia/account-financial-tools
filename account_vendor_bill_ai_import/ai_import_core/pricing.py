"""Per-model prices used for cost estimates (USD per million tokens).

Prices come from the providers' official pricing pages, read on
PRICES_AS_OF. They only feed estimates; the provider's invoice is the truth.
Reasoning / thinking tokens are billed as output tokens by all three
providers and are counted in ``output_tokens``.

Sources:
- https://platform.claude.com/docs/en/about-claude/pricing
- https://developers.openai.com/api/docs/pricing
- https://aistudio.google.com/docs/pricing
"""

PRICES_AS_OF = "2026-12-08"

# Each entry: list of tiers (max_prompt_tokens or None, input, output).
# The first tier whose max_prompt_tokens covers the prompt applies.
MODEL_PRICES = {
    "claude-haiku-5-5": [(100_000, 0.10, 0.50), (None, 0.50, 2.50)],
    "claude-sonnet-5-5": [(None, 2.00, 10.00)],
    "gpt-6-luna": [(None, 0.10, 0.50)],
    "gemini-3.5-flash-lite": [(None, 0.30, 2.50)],
    "gemini-3.1-flash-lite": [(None, 0.25, 1.50)],
}

DEFAULT_MODELS = {
    "anthropic": "claude-haiku-5-5",
    "openai": "gpt-6-luna",
    "gemini": "gemini-3.5-flash-lite",
}

# Batch APIs of the three providers bill 50% of the standard price.
BATCH_DISCOUNT = 0.5


def estimate_cost(model, input_tokens, output_tokens, free_tier=False, batch=False):
    """Estimated cost in USD, or None when the model has no known price."""
    if free_tier:
        return 0.0
    tiers = MODEL_PRICES.get(model)
    if not tiers:
        return None
    input_tokens = input_tokens or 0
    output_tokens = output_tokens or 0
    for max_prompt, input_price, output_price in tiers:
        if max_prompt is None or input_tokens <= max_prompt:
            cost = (input_tokens * input_price + output_tokens * output_price) / 1_000_000
            return cost * (BATCH_DISCOUNT if batch else 1.0)
    return None
