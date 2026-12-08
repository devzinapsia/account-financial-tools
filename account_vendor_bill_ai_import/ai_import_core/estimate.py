"""Up-front estimate of tokens, cost and time for a set of files.

Shared by the Odoo import wizard and ``tools/compare_providers.py --dry-run``.
The constants are deliberately on the high side (a scanned page costs more
than a text PDF page); the real numbers come back in each call's usage.
"""

from . import pricing

PROMPT_TOKENS = 3500  # system prompt + JSON schema
TOKENS_PER_PAGE = {"anthropic": 4000, "openai": 4000, "gemini": 1200}
DEFAULT_TOKENS_PER_PAGE = 4000
OUTPUT_TOKENS = 3000
SECONDS_PER_FILE = 20


def file_tokens(provider, pages):
    """Estimated (input, output) tokens for one file of ``pages`` pages."""
    per_page = TOKENS_PER_PAGE.get(provider, DEFAULT_TOKENS_PER_PAGE)
    return PROMPT_TOKENS + max(pages or 1, 1) * per_page, OUTPUT_TOKENS


def estimate_cost(provider, model, page_counts, free_tier=False):
    """Estimated USD cost for files with the given page counts (None if the model has no price)."""
    total = 0.0
    for pages in page_counts:
        input_tokens, output_tokens = file_tokens(provider, pages)
        cost = pricing.estimate_cost(model, input_tokens, output_tokens, free_tier=free_tier)
        if cost is None:
            return None
        total += cost
    return total


def estimate_seconds(file_count, concurrency):
    """Rough wall-clock seconds to process ``file_count`` files with ``concurrency`` parallel calls."""
    if not file_count:
        return 0
    return SECONDS_PER_FILE * -(-file_count // max(concurrency or 1, 1))
