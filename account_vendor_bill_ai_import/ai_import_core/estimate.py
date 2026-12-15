"""Up-front estimate of tokens and time for a set of files.

Shared by the Odoo import wizard and ``tools/compare_providers.py --dry-run``.
The constants are deliberately on the high side (a scanned page costs more
than a text PDF page); the real numbers come back in each call's usage.
"""

PROMPT_TOKENS = 3500  # system prompt + JSON schema
TOKENS_PER_PAGE = {"anthropic": 4000, "openai": 4000, "gemini": 1200}
DEFAULT_TOKENS_PER_PAGE = 4000
OUTPUT_TOKENS = 3000
SECONDS_PER_FILE = 20
SECONDS_PER_EXTRA_PAGE = 5


def file_tokens(provider, pages):
    """Estimated (input, output) tokens for one file of ``pages`` pages."""
    per_page = TOKENS_PER_PAGE.get(provider, DEFAULT_TOKENS_PER_PAGE)
    return PROMPT_TOKENS + max(pages or 1, 1) * per_page, OUTPUT_TOKENS


def direct_seconds(page_counts):
    """Rough wall-clock seconds to read files right away: all at once, so the longest one counts."""
    if not page_counts:
        return 0
    return SECONDS_PER_FILE + SECONDS_PER_EXTRA_PAGE * (max(max(page_counts), 1) - 1)


def estimate_seconds(file_count, concurrency):
    """Rough wall-clock seconds to process ``file_count`` files with ``concurrency`` parallel calls."""
    if not file_count:
        return 0
    return SECONDS_PER_FILE * -(-file_count // max(concurrency or 1, 1))
