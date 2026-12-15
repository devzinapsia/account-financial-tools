"""HTTP adapters for the AI providers (Anthropic, OpenAI, Gemini).

Plain ``requests`` calls (no vendor SDKs) so the module needs no new Python
dependency on odoo.sh. The adapters are thread-safe and never touch a
database: the Odoo module calls them from network-only worker threads.

API keys are only ever placed in request headers. Every error message that
leaves this module goes through ``sanitize``, which removes the key and
truncates the text, so keys can't reach logs, chatter or reports.
"""

import base64
import json
import random
import time

import requests

from .files import MIME_PDF
from .prompt import USER_PROMPT, schema_instructions, system_prompt
from .schema import load_schema, restore_nulls

DEFAULT_TIMEOUT = 180  # seconds; a multi-page invoice can take a while

DEFAULT_MODELS = {
    "anthropic": "claude-haiku-5-5",
    "openai": "gpt-6-luna",
    "gemini": "gemini-3.5-flash-lite",
}
DEFAULT_MAX_OUTPUT_TOKENS = 16000
MAX_ERROR_LENGTH = 300

# Error kinds. Only RATE_LIMIT, TRANSIENT and TIMEOUT are retried.
RATE_LIMIT = "rate_limit"
TRANSIENT = "transient"
TIMEOUT = "timeout"
QUOTA = "quota"  # spend cap / credits exhausted: retrying does not help
AUTH = "auth"
BAD_REQUEST = "bad_request"
REFUSAL = "refusal"
TRUNCATED = "truncated"
INVALID_OUTPUT = "invalid_output"
RETRYABLE_KINDS = (RATE_LIMIT, TRANSIENT, TIMEOUT)


class ProviderError(Exception):
    """A failed provider call, with a sanitized message."""

    def __init__(self, kind, message, status=None, retry_after=None):
        super().__init__(message)
        self.kind = kind
        self.status = status
        self.retry_after = retry_after
        self.attempts = 1

    @property
    def retryable(self):
        return self.kind in RETRYABLE_KINDS

    def __str__(self):
        prefix = "[%s%s] " % (self.kind, " %s" % self.status if self.status else "")
        return prefix + self.args[0]


class ExtractionResult:
    """Outcome of one successful extraction call."""

    def __init__(self, provider, model, data, raw_text, input_tokens, output_tokens, duration, attempts=1):
        self.provider = provider
        self.model = model
        self.data = data
        self.raw_text = raw_text
        self.input_tokens = input_tokens or 0
        self.output_tokens = output_tokens or 0
        self.duration = duration
        self.attempts = attempts


def sanitize(text, secrets=()):
    text = str(text or "")
    for secret in secrets:
        if secret:
            text = text.replace(secret, "***")
    text = " ".join(text.split())
    if len(text) > MAX_ERROR_LENGTH:
        text = text[:MAX_ERROR_LENGTH] + "..."
    return text


def json_object_text(text):
    """The JSON object in a text answer, without code fences or text around it."""
    text = (text or "").strip()
    start, end = text.find("{"), text.rfind("}")
    return text[start : end + 1] if 0 <= start < end else text


def _retry_after_seconds(response):
    value = response.headers.get("retry-after") if response is not None else None
    if not value:
        return None
    try:
        return max(0.0, float(value))
    except ValueError:
        return None


def _json_or_none(response):
    try:
        return response.json()
    except ValueError:
        return None


class BaseProvider:
    """Common request / retry logic. Subclasses build payloads and parse responses."""

    name = None

    def __init__(
        self,
        api_key,
        model,
        effort="low",
        timeout=DEFAULT_TIMEOUT,
        max_output_tokens=DEFAULT_MAX_OUTPUT_TOKENS,
        max_attempts=4,
        base_delay=2.0,
        max_delay=60.0,
        sleep=time.sleep,
        schema=None,
        notes_language=None,
    ):
        if not api_key:
            raise ProviderError(AUTH, "missing API key for %s" % self.name)
        self._api_key = api_key
        self.model = model
        self.effort = effort
        self.timeout = timeout
        self.max_output_tokens = max_output_tokens
        self.max_attempts = max(1, max_attempts)
        self.base_delay = base_delay
        self.max_delay = max_delay
        self._sleep = sleep
        self.schema = schema or load_schema()
        self.notes_language = notes_language

    def __repr__(self):
        # Never expose the key, even in debugging output.
        return "<%s model=%s>" % (type(self).__name__, self.model)

    def _system_prompt(self):
        return system_prompt(self.notes_language)

    # -- public API ---------------------------------------------------------

    def extract(self, data, mime_type, filename="document"):
        """Send one file and return an ExtractionResult (data is a dict).

        Retries rate limits and transient errors with growing waits (honoring
        Retry-After when the provider sends it). Raises ProviderError.
        """
        attempt = 0
        while True:
            attempt += 1
            start = time.monotonic()
            try:
                result = self._call_once(data, mime_type, filename)
                result.duration = time.monotonic() - start
                result.attempts = attempt
                return result
            except ProviderError as error:
                error.attempts = attempt
                if not error.retryable or attempt >= self.max_attempts:
                    raise
                self._sleep(self._backoff(attempt, error.retry_after))

    def _backoff(self, attempt, retry_after=None):
        if retry_after is not None:
            return min(self.max_delay, retry_after + random.uniform(0, 1))
        delay = self.base_delay * (2 ** (attempt - 1))
        return min(self.max_delay, delay + random.uniform(0, delay / 2))

    # -- shared helpers -----------------------------------------------------

    def _post(self, url, headers, payload):
        try:
            response = requests.post(url, headers=headers, json=payload, timeout=self.timeout)
        except requests.Timeout as exc:
            raise ProviderError(TIMEOUT, sanitize(exc, [self._api_key])) from None
        except requests.RequestException as exc:
            raise ProviderError(TRANSIENT, sanitize(exc, [self._api_key])) from None
        if response.status_code >= 400:
            raise self._error_from_response(response)
        body = _json_or_none(response)
        if body is None:
            raise ProviderError(TRANSIENT, "response is not JSON", status=response.status_code)
        return body

    def _error_from_response(self, response):
        """Map an HTTP error to a ProviderError. Subclasses refine quota codes."""
        status = response.status_code
        body = _json_or_none(response) or {}
        message = sanitize(self._error_message(body) or response.text, [self._api_key])
        retry_after = _retry_after_seconds(response)
        if status == 429:
            kind = QUOTA if self._is_quota_error(body, status) else RATE_LIMIT
        elif status in (401, 403):
            kind = AUTH
        elif status == 408 or status >= 500:
            kind = TRANSIENT
        elif self._is_quota_error(body, status):
            kind = QUOTA
        else:
            kind = BAD_REQUEST
        return ProviderError(kind, message, status=status, retry_after=retry_after)

    def _error_message(self, body):
        error = body.get("error") if isinstance(body, dict) else None
        if isinstance(error, dict):
            return error.get("message")
        return None

    def _is_quota_error(self, body, status):
        return False

    def _parse_json_text(self, text):
        if not text:
            raise ProviderError(INVALID_OUTPUT, "empty response")
        try:
            data = json.loads(text)
        except ValueError:
            raise ProviderError(INVALID_OUTPUT, "response is not valid JSON") from None
        if not isinstance(data, dict):
            raise ProviderError(INVALID_OUTPUT, "response is not a JSON object")
        return data

    @staticmethod
    def _b64(data):
        return base64.b64encode(data).decode("ascii")

    def _call_once(self, data, mime_type, filename):
        raise NotImplementedError


class AnthropicProvider(BaseProvider):
    """Claude Messages API; the schema goes in the system prompt.

    Claude's structured outputs (output_config.format) compile the schema into
    a grammar, and the invoice schema is over the size limit of that grammar
    ("The compiled grammar is too large"). The answer is therefore requested
    as JSON in the prompt and validated against the schema afterwards, like
    every provider's answer.
    """

    name = "anthropic"
    url = "https://api.anthropic.com/v1/messages"
    api_version = "2026-10-21"

    def _call_once(self, data, mime_type, filename):
        if mime_type == MIME_PDF:
            file_block = {"type": "document", "source": {"type": "base64", "media_type": mime_type, "data": self._b64(data)}}
        else:
            file_block = {"type": "image", "source": {"type": "base64", "media_type": mime_type, "data": self._b64(data)}}
        payload = {
            "model": self.model,
            "max_tokens": self.max_output_tokens,
            "system": self._system_prompt() + schema_instructions(self.schema),
            "messages": [{"role": "user", "content": [file_block, {"type": "text", "text": USER_PROMPT}]}],
            "output_config": {"effort": self.effort},
        }
        headers = {
            "x-api-key": self._api_key,
            "anthropic-version": self.api_version,
            "content-type": "application/json",
        }
        body = self._post(self.url, headers, payload)
        stop_reason = body.get("stop_reason")
        if stop_reason == "refusal":
            raise ProviderError(REFUSAL, "the model declined to process the document")
        if stop_reason == "max_tokens":
            raise ProviderError(TRUNCATED, "output reached max_tokens")
        text = "".join(block.get("text", "") for block in body.get("content") or [] if block.get("type") == "text")
        usage = body.get("usage") or {}
        input_tokens = (
            (usage.get("input_tokens") or 0)
            + (usage.get("cache_creation_input_tokens") or 0)
            + (usage.get("cache_read_input_tokens") or 0)
        )
        data = restore_nulls(self._parse_json_text(json_object_text(text)), self.schema)
        return ExtractionResult(self.name, self.model, data, text, input_tokens, usage.get("output_tokens"), 0.0)

    def _is_quota_error(self, body, status):
        error = body.get("error") if isinstance(body, dict) else None
        if not isinstance(error, dict):
            return False
        code = (error.get("details") or {}).get("error_code")
        if code == "enforced_spend_limit_reached":
            return True
        # A spend limit set by the user answers 400 with this message.
        return status == 400 and "usage limits" in (error.get("message") or "")


class OpenAIProvider(BaseProvider):
    """OpenAI Responses API with strict json_schema output."""

    name = "openai"
    url = "https://api.openai.com/v1/responses"
    quota_codes = {
        "insufficient_quota",
        "billing_hard_limit_reached",
        "credit_balance_exhausted",
        "organization_spend_limit_exceeded",
        "project_spend_limit_exceeded",
        "api_key_spend_limit_exceeded",
        "organization_usage_limit_exceeded",
    }

    def _call_once(self, data, mime_type, filename):
        data_url = "data:%s;base64,%s" % (mime_type, self._b64(data))
        if mime_type == MIME_PDF:
            file_item = {"type": "input_file", "filename": filename or "document.pdf", "file_data": data_url}
        else:
            file_item = {"type": "input_image", "image_url": data_url, "detail": "high"}
        payload = {
            "model": self.model,
            "instructions": self._system_prompt(),
            "input": [{"role": "user", "content": [file_item, {"type": "input_text", "text": USER_PROMPT}]}],
            "text": {"format": {"type": "json_schema", "name": "vendor_invoice", "schema": self.schema, "strict": True}},
            "reasoning": {"effort": self.effort},
            "max_output_tokens": self.max_output_tokens,
            "store": False,
        }
        headers = {"authorization": "Bearer %s" % self._api_key, "content-type": "application/json"}
        body = self._post(self.url, headers, payload)
        if body.get("status") == "incomplete":
            reason = (body.get("incomplete_details") or {}).get("reason")
            if reason == "max_output_tokens":
                raise ProviderError(TRUNCATED, "output reached max_output_tokens")
            raise ProviderError(REFUSAL, "response incomplete: %s" % sanitize(reason))
        text_parts = []
        for item in body.get("output") or []:
            if item.get("type") != "message":
                continue
            for content in item.get("content") or []:
                if content.get("type") == "refusal":
                    raise ProviderError(REFUSAL, "the model declined to process the document")
                if content.get("type") == "output_text":
                    text_parts.append(content.get("text") or "")
        text = "".join(text_parts)
        usage = body.get("usage") or {}
        return ExtractionResult(
            self.name,
            self.model,
            self._parse_json_text(text),
            text,
            usage.get("input_tokens"),
            usage.get("output_tokens"),
            0.0,
        )

    def _is_quota_error(self, body, status):
        error = body.get("error") if isinstance(body, dict) else None
        if not isinstance(error, dict):
            return False
        return error.get("code") in self.quota_codes or error.get("type") == "insufficient_quota"


class GeminiProvider(BaseProvider):
    """Gemini generateContent with a JSON schema response format.

    The key goes in the x-goog-api-key header, never in the URL (a "?key="
    query string would leak into exception messages and access logs).
    """

    name = "gemini"
    url_template = "https://generativelanguage.googleapis.com/v1beta/models/%s:generateContent"
    # Gemini 3.x thinking levels: minimal, low, medium, high.
    effort_to_thinking_level = {"none": "minimal", "minimal": "minimal", "low": "low", "medium": "medium", "high": "high"}

    # The docs show two REST spellings of the schema field. When the endpoint
    # rejects the first one, the working one is remembered at class level so
    # later adapters (one per call) don't pay the failed round trip again.
    _schema_style = "responseJsonSchema"

    def _generation_config(self):
        config = {
            "maxOutputTokens": self.max_output_tokens,
            "thinkingConfig": {"thinkingLevel": self.effort_to_thinking_level.get(self.effort, "low")},
        }
        if self._schema_style == "responseJsonSchema":
            config["responseMimeType"] = "application/json"
            config["responseJsonSchema"] = self.schema
        else:
            config["responseFormat"] = {"text": {"mimeType": "APPLICATION_JSON", "schema": self.schema}}
        return config

    def _call_once(self, data, mime_type, filename):
        url = self.url_template % self.model
        headers = {"x-goog-api-key": self._api_key, "content-type": "application/json"}
        payload = {
            "systemInstruction": {"parts": [{"text": self._system_prompt()}]},
            "contents": [
                {
                    "role": "user",
                    "parts": [{"inlineData": {"mimeType": mime_type, "data": self._b64(data)}}, {"text": USER_PROMPT}],
                }
            ],
            "generationConfig": self._generation_config(),
        }
        try:
            body = self._post(url, headers, payload)
        except ProviderError as error:
            unknown_field = error.kind == BAD_REQUEST and self._schema_style in str(error)
            if not unknown_field or self._schema_style != "responseJsonSchema":
                raise
            type(self)._schema_style = "responseFormat"
            payload["generationConfig"] = self._generation_config()
            body = self._post(url, headers, payload)

        block_reason = (body.get("promptFeedback") or {}).get("blockReason")
        if block_reason:
            raise ProviderError(REFUSAL, "prompt blocked: %s" % sanitize(block_reason))
        candidates = body.get("candidates") or []
        if not candidates:
            raise ProviderError(INVALID_OUTPUT, "no candidates in the response")
        candidate = candidates[0]
        finish_reason = candidate.get("finishReason")
        if finish_reason == "MAX_TOKENS":
            raise ProviderError(TRUNCATED, "output reached maxOutputTokens")
        if finish_reason not in (None, "STOP"):
            raise ProviderError(REFUSAL, "generation stopped: %s" % sanitize(finish_reason))
        parts = (candidate.get("content") or {}).get("parts") or []
        text = "".join(part.get("text", "") for part in parts if not part.get("thought"))
        usage = body.get("usageMetadata") or {}
        output_tokens = (usage.get("candidatesTokenCount") or 0) + (usage.get("thoughtsTokenCount") or 0)
        return ExtractionResult(
            self.name,
            self.model,
            self._parse_json_text(text),
            text,
            usage.get("promptTokenCount"),
            output_tokens,
            0.0,
        )

    def _error_from_response(self, response):
        error = super()._error_from_response(response)
        body = _json_or_none(response) or {}
        details = (body.get("error") or {}).get("details") or [] if isinstance(body, dict) else []
        for detail in details:
            if isinstance(detail, dict) and str(detail.get("@type", "")).endswith("RetryInfo"):
                delay = str(detail.get("retryDelay") or "").rstrip("s")
                try:
                    error.retry_after = float(delay)
                except ValueError:
                    pass
        if response.status_code == 400 and "API_KEY_INVALID" in response.text:
            error.kind = AUTH
        return error

    def _is_quota_error(self, body, status):
        # 402 RESOURCE_EXHAUSTED = prepaid credit depleted ("Don't retry").
        return status == 402


PROVIDER_CLASSES = {
    "anthropic": AnthropicProvider,
    "openai": OpenAIProvider,
    "gemini": GeminiProvider,
}


def make_provider(provider, api_key, model, **kwargs):
    """Instantiate the adapter for ``provider`` ("anthropic", "openai" or "gemini")."""
    try:
        provider_class = PROVIDER_CLASSES[provider]
    except KeyError:
        raise ValueError("unknown provider %r" % provider) from None
    return provider_class(api_key, model, **kwargs)
