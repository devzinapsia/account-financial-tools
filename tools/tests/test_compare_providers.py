"""Tests for the provider comparison script and the shared ai_import_core.

Every HTTP call is simulated: no test ever reaches a real API.

Run with any Python 3.10+ that has ``requests``::

    python3 -m unittest discover -s tools/tests -v
"""

import copy
import io
import json
import os
import sys
import tempfile
import unittest
import zipfile
from unittest import mock

import requests

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(ROOT, "account_vendor_bill_ai_import"))
sys.path.insert(0, os.path.join(ROOT, "tools"))

import compare_providers  # noqa: E402
from ai_import_core import archive, checks, estimate, files, pricing, providers, schema  # noqa: E402

FAKE_KEYS = {
    "ANTHROPIC_API_KEY": "sk-ant-test-SECRET-111",
    "OPENAI_API_KEY": "sk-openai-test-SECRET-222",
    "GEMINI_API_KEY": "gemini-test-SECRET-333",
}
TINY_PDF = b"%PDF-1.4\n1 0 obj << /Type /Catalog /Pages 2 0 R >> endobj\n2 0 obj << /Type /Pages /Kids [3 0 R] /Count 1 >> endobj\n3 0 obj << /Type /Page /Parent 2 0 R >> endobj\ntrailer << /Root 1 0 R >>\n%%EOF\n"
TINY_PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 32


def valid_invoice(**overrides):
    """A schema-valid FA-A with 21% VAT and a gross income perception."""
    data = {
        "schema_version": "1",
        "is_invoice": True,
        "not_invoice_reason": None,
        "processable": True,
        "not_processable_reason": "none",
        "not_processable_detail": None,
        "document": {
            "doc_type_code": "1",
            "doc_type_name": "FACTURA",
            "internal_type": "invoice",
            "letter": "A",
            "point_of_sale": "00003",
            "number": "00001234",
            "issue_date": "2026-11-15",
            "due_date": "2026-12-15",
            "auth_type": "CAE",
            "auth_code": "76123456789012",
            "auth_due_date": "2026-11-25",
            "currency": "ARS",
            "exchange_rate": None,
            "service_start": None,
            "service_end": None,
        },
        "issuer": {
            "vat": "30111111118",
            "name": "Proveedor Ejemplo S.A.",
            "vat_condition": "responsable_inscripto",
            "address": "Calle 123, CABA",
            "country_code": "AR",
            "foreign_tax_id": None,
        },
        "receiver": {"vat": "20222222223", "name": "Cliente SRL"},
        "lines": [
            {
                "description": "Servicio de mantenimiento",
                "vendor_code": None,
                "quantity": 1.0,
                "uom": "un",
                "price_unit": 1000.0,
                "discount_percent": None,
                "subtotal": 1000.0,
                "vat_rate": 21.0,
                "vat_treatment": "taxed",
                "prices_include_vat": False,
            }
        ],
        "taxes": [
            {
                "tax_kind": "vat",
                "label": "IVA 21%",
                "jurisdiction": None,
                "base": 1000.0,
                "rate": 21.0,
                "amount": 210.0,
                "included_in_line_prices": False,
            },
            {
                "tax_kind": "gross_income_perception",
                "label": "Perc. IIBB CABA",
                "jurisdiction": "CABA",
                "base": 1000.0,
                "rate": 3.0,
                "amount": 30.0,
                "included_in_line_prices": False,
            },
        ],
        "totals": {"net_taxed": 1000.0, "net_untaxed": 0.0, "net_exempt": 0.0, "taxes_total": 240.0, "total": 1240.0},
        "references": {"purchase_order_refs": ["OC-0001"], "other_refs": []},
        "warnings": [],
        "confidence": {
            "issuer_vat": 0.99,
            "doc_type": 0.99,
            "letter": 0.99,
            "point_of_sale": 0.99,
            "number": 0.99,
            "issue_date": 0.99,
            "auth_code": 0.95,
            "currency": 0.99,
            "total": 0.99,
            "lines": 0.9,
            "taxes": 0.9,
        },
    }
    data.update(overrides)
    return data


def fake_response(status=200, body=None, headers=None, text=None):
    response = mock.Mock()
    response.status_code = status
    response.headers = headers or {}
    response.text = text if text is not None else json.dumps(body or {})
    if body is None and text is not None:
        response.json.side_effect = ValueError("no json")
    else:
        response.json.return_value = body or {}
    return response


def _as_text(data):
    return data if isinstance(data, str) else json.dumps(data)


def anthropic_ok(data, stop_reason="end_turn"):
    return fake_response(
        body={
            "content": [{"type": "text", "text": _as_text(data)}],
            "stop_reason": stop_reason,
            "usage": {"input_tokens": 5000, "output_tokens": 1500},
        }
    )


def openai_ok(data):
    return fake_response(
        body={
            "status": "completed",
            "output": [{"type": "message", "content": [{"type": "output_text", "text": _as_text(data)}]}],
            "usage": {"input_tokens": 6000, "output_tokens": 1800},
        }
    )


def gemini_ok(data):
    return fake_response(
        body={
            "candidates": [
                {
                    "finishReason": "STOP",
                    "content": {"parts": [{"text": "thinking...", "thought": True}, {"text": _as_text(data)}]},
                }
            ],
            "usageMetadata": {"promptTokenCount": 2000, "candidatesTokenCount": 1200, "thoughtsTokenCount": 300},
        }
    )


class TestSchema(unittest.TestCase):
    def test_valid_invoice(self):
        self.assertEqual(schema.validate(valid_invoice()), [])

    def test_invalid_invoice(self):
        data = valid_invoice()
        del data["totals"]
        data["document"]["letter"] = "Z"
        data["document"]["issue_date"] = "15/11/2026"
        data["extra"] = 1
        data["lines"][0]["quantity"] = "uno"
        errors = schema.validate(data)
        joined = "\n".join(errors)
        self.assertIn("totals: missing required field", joined)
        self.assertIn("document.letter: value 'Z' not allowed", joined)
        self.assertIn("document.issue_date: expected a YYYY-MM-DD date", joined)
        self.assertIn("extra: unexpected field", joined)
        self.assertIn("lines.0.quantity: expected number/null", joined)

    def test_schema_is_strict_everywhere(self):
        """Every object lists all its properties as required and forbids extras (OpenAI strict mode)."""

        def walk(node, path):
            if node.get("type") == "object" or "properties" in node:
                self.assertIs(node.get("additionalProperties"), False, path)
                self.assertEqual(set(node.get("required", [])), set(node.get("properties", {})), path)
                for name, child in node.get("properties", {}).items():
                    walk(child, path + "." + name)
            if "items" in node:
                walk(node["items"], path + "[]")
            for forbidden in ("minimum", "maximum", "minLength", "maxLength", "pattern"):
                self.assertNotIn(forbidden, node, path)

        walk(schema.load_schema(), "$")

    def test_claude_dialect_fits_claude_limits(self):
        canonical = schema.load_schema()
        self.assertGreater(schema.count_union_parameters(canonical), schema.CLAUDE_MAX_UNION_PARAMETERS)
        claude_schema = schema.to_claude_dialect(canonical)
        self.assertLessEqual(schema.count_union_parameters(claude_schema), schema.CLAUDE_MAX_UNION_PARAMETERS)
        self.assertNotIn('["string", "null"]', json.dumps(claude_schema))
        due = claude_schema["properties"]["document"]["properties"]["due_date"]
        self.assertEqual(due["type"], "string")
        self.assertNotIn("format", due)
        total = claude_schema["properties"]["totals"]["properties"]["total"]
        self.assertEqual(total["anyOf"][1], {"type": "null"})

    def test_restore_nulls(self):
        data = valid_invoice()
        data["document"]["due_date"] = ""
        data["issuer"]["foreign_tax_id"] = " "
        data["lines"][0]["vendor_code"] = ""
        data["lines"][0]["description"] = "Kept as is"
        self.assertTrue(schema.validate(data))  # "" is not a valid date in the canonical schema
        schema.restore_nulls(data)
        self.assertIsNone(data["document"]["due_date"])
        self.assertIsNone(data["issuer"]["foreign_tax_id"])
        self.assertIsNone(data["lines"][0]["vendor_code"])
        self.assertEqual(data["lines"][0]["description"], "Kept as is")
        self.assertEqual(data["references"]["purchase_order_refs"], ["OC-0001"])
        self.assertEqual(schema.validate(data), [])


class TestChecks(unittest.TestCase):
    def test_cuit_check_digit(self):
        self.assertTrue(checks.is_valid_cuit("30-11111111-8"))
        self.assertTrue(checks.is_valid_cuit("20222222223"))
        self.assertFalse(checks.is_valid_cuit("30111111119"))
        self.assertFalse(checks.is_valid_cuit("3050001091"))
        self.assertFalse(checks.is_valid_cuit(None))

    def test_totals_letter_a(self):
        ok, _detail = checks.totals_check(valid_invoice(), tolerance=0.5)
        self.assertTrue(ok)

    def test_totals_letter_b_with_vat_contained(self):
        data = valid_invoice()
        data["document"]["letter"] = "B"
        data["lines"][0].update(subtotal=1210.0, price_unit=1210.0, prices_include_vat=True)
        data["taxes"] = [
            {
                "tax_kind": "vat",
                "label": "IVA contenido",
                "jurisdiction": None,
                "base": None,
                "rate": None,
                "amount": 210.0,
                "included_in_line_prices": True,
            }
        ]
        data["totals"]["total"] = 1210.0
        ok, detail = checks.totals_check(data, tolerance=0.5)
        self.assertTrue(ok, detail)

    def test_totals_mismatch(self):
        data = valid_invoice()
        data["totals"]["total"] = 1300.0
        ok, detail = checks.totals_check(data, tolerance=1.0)
        self.assertFalse(ok)
        self.assertIn("difference -60.00", detail)

    def test_run_checks_receiver_and_letter(self):
        results = {r["check"]: r for r in checks.run_checks(valid_invoice(), company_cuit="30-11111111-8")}
        self.assertFalse(results["receiver_cuit"]["ok"])
        self.assertIn("does NOT match", results["receiver_cuit"]["detail"])
        self.assertTrue(results["issuer_cuit"]["ok"])
        self.assertTrue(results["letter"]["ok"])
        mono = valid_invoice()
        mono["issuer"]["vat_condition"] = "monotributo"
        results = {r["check"]: r for r in checks.run_checks(mono)}
        self.assertFalse(results["letter"]["ok"])

    def test_future_date(self):
        data = valid_invoice()
        data["document"]["issue_date"] = "2999-01-01"
        results = {r["check"]: r for r in checks.run_checks(data)}
        self.assertFalse(results["issue_date"]["ok"])


class TestFiles(unittest.TestCase):
    def test_sniff_by_content(self):
        self.assertEqual(files.sniff_mime_type(TINY_PDF), files.MIME_PDF)
        self.assertEqual(files.sniff_mime_type(TINY_PNG), files.MIME_PNG)
        self.assertEqual(files.sniff_mime_type(b"\xff\xd8\xff\xe0rest"), files.MIME_JPEG)
        self.assertIsNone(files.sniff_mime_type(b"PK\x03\x04zip"))
        self.assertIsNone(files.sniff_mime_type(b""))

    def test_pdf_pages(self):
        self.assertEqual(files.count_pages(TINY_PDF, files.MIME_PDF), 1)
        self.assertEqual(files.count_pages(TINY_PNG, files.MIME_PNG), 1)


class TestPricing(unittest.TestCase):
    def test_haiku_tiers(self):
        self.assertAlmostEqual(pricing.estimate_cost("claude-haiku-5-5", 10_000, 2_000), 0.002)
        # Over 100K prompt tokens the higher tier applies to the whole request.
        self.assertAlmostEqual(pricing.estimate_cost("claude-haiku-5-5", 200_000, 2_000), 0.105)

    def test_free_tier_and_unknown(self):
        self.assertEqual(pricing.estimate_cost("gemini-3.5-flash-lite", 10_000, 2_000, free_tier=True), 0.0)
        self.assertIsNone(pricing.estimate_cost("unknown-model", 1, 1))


def make_zip(entries, encrypt_flag_for=None):
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as zf:
        for name, content in entries:
            info = zipfile.ZipInfo(name)
            info.compress_type = zipfile.ZIP_DEFLATED
            zf.writestr(info, content)
    data = buffer.getvalue()
    if encrypt_flag_for:
        # Flip the "encrypted" bit of one entry in the central directory.
        with zipfile.ZipFile(io.BytesIO(data)) as zf:
            offset = zf.getinfo(encrypt_flag_for).header_offset
        data = bytearray(data)
        pos = 0
        while True:
            pos = data.find(b"PK\x01\x02", pos)
            if pos < 0:
                break
            if int.from_bytes(data[pos + 42 : pos + 46], "little") == offset:
                data[pos + 8] |= 0x1
            pos += 4
        data = bytes(data)
    return data


class TestArchive(unittest.TestCase):
    def test_extract_keeps_supported_and_reports_the_rest(self):
        data = make_zip(
            [
                ("dir/a.pdf", TINY_PDF),
                ("b.png", TINY_PNG),
                ("c.txt", b"text"),
                ("../x.pdf", TINY_PDF),
                ("/abs.pdf", TINY_PDF),
                ("C:/win.pdf", TINY_PDF),
                ("in.zip", make_zip([("z.pdf", TINY_PDF)])),
                (".hidden.pdf", TINY_PDF),
            ]
        )
        members, skipped = archive.extract_zip(data, max_entries=50, max_entry_size=10_000, max_total_size=100_000)
        self.assertEqual([(m[0], m[2]) for m in members], [("a.pdf", files.MIME_PDF), ("b.png", files.MIME_PNG)])
        self.assertEqual(
            dict(skipped),
            {
                "c.txt": archive.SKIP_UNSUPPORTED,
                "../x.pdf": archive.SKIP_UNSAFE_PATH,
                "/abs.pdf": archive.SKIP_UNSAFE_PATH,
                "C:/win.pdf": archive.SKIP_UNSAFE_PATH,
                "in.zip": archive.SKIP_NESTED_ZIP,
                ".hidden.pdf": archive.SKIP_HIDDEN,
            },
        )

    def test_limits_on_real_bytes(self):
        bomb = make_zip([("big.pdf", b"%PDF-" + b"0" * 200_000), ("ok.pdf", TINY_PDF)])
        self.assertLess(len(bomb), 5_000)
        members, skipped = archive.extract_zip(bomb, max_entries=10, max_entry_size=100_000, max_total_size=10**9)
        self.assertEqual([m[0] for m in members], ["ok.pdf"])
        self.assertEqual(skipped, [("big.pdf", archive.SKIP_TOO_LARGE)])
        with self.assertRaises(archive.ArchiveError) as ctx:
            archive.extract_zip(bomb, max_entries=10, max_entry_size=10**6, max_total_size=100_000)
        self.assertEqual(ctx.exception.code, "total_too_large")
        with self.assertRaises(archive.ArchiveError) as ctx:
            archive.extract_zip(bomb, max_entries=1, max_entry_size=10**6, max_total_size=10**9)
        self.assertEqual(ctx.exception.code, "too_many_entries")
        with self.assertRaises(archive.ArchiveError):
            archive.extract_zip(b"PK\x03\x04 broken", 10, 10, 10)

    def test_encrypted_entry_skipped(self):
        data = make_zip([("secret.pdf", TINY_PDF), ("open.pdf", TINY_PDF + b" ")], encrypt_flag_for="secret.pdf")
        members, skipped = archive.extract_zip(data, max_entries=10, max_entry_size=10_000, max_total_size=100_000)
        self.assertEqual([m[0] for m in members], ["open.pdf"])
        self.assertEqual(skipped, [("secret.pdf", archive.SKIP_ENCRYPTED)])


class TestEstimate(unittest.TestCase):
    def test_estimates(self):
        self.assertEqual(estimate.file_tokens("gemini", 2), (3500 + 2400, 3000))
        cost = estimate.estimate_cost("anthropic", "claude-haiku-5-5", [1, 3])
        self.assertAlmostEqual(cost, pricing.estimate_cost("claude-haiku-5-5", 7500 + 15500, 6000))
        self.assertEqual(estimate.estimate_cost("gemini", "gemini-3.5-flash-lite", [1], free_tier=True), 0.0)
        self.assertIsNone(estimate.estimate_cost("openai", "unknown", [1]))
        self.assertEqual(estimate.estimate_seconds(9, 4), 60)
        self.assertEqual(estimate.estimate_seconds(0, 4), 0)


class ProviderTestMixin:
    provider_name = None
    model = None
    key = None
    ok_response = None

    def make(self, **kwargs):
        kwargs.setdefault("sleep", lambda _seconds: None)
        return providers.make_provider(self.provider_name, self.key, self.model, **kwargs)

    def test_success(self):
        with mock.patch.object(providers.requests, "post", return_value=self.ok_response(valid_invoice())) as post:
            result = self.make().extract(TINY_PDF, files.MIME_PDF, "a.pdf")
        self.assertEqual(result.data["document"]["number"], "00001234")
        self.assertGreater(result.input_tokens, 0)
        self.assertGreater(result.output_tokens, 0)
        url = post.call_args.args[0]
        self.assertNotIn(self.key, url)
        self.assertNotIn(self.key, json.dumps(post.call_args.kwargs["json"]))
        self.assertIn(self.key, json.dumps(post.call_args.kwargs["headers"]))
        return post

    def test_image(self):
        with mock.patch.object(providers.requests, "post", return_value=self.ok_response(valid_invoice())) as post:
            self.make().extract(TINY_PNG, files.MIME_PNG, "a.png")
        self.assertIn("image/png", json.dumps(post.call_args.kwargs["json"]))

    def test_rate_limit_is_retried_with_retry_after(self):
        sleeps = []
        responses = [
            fake_response(429, {"error": {"message": "rate limited"}}, headers={"retry-after": "7"}),
            self.ok_response(valid_invoice()),
        ]
        with mock.patch.object(providers.requests, "post", side_effect=responses):
            result = self.make(sleep=sleeps.append).extract(TINY_PDF, files.MIME_PDF)
        self.assertEqual(result.attempts, 2)
        self.assertEqual(len(sleeps), 1)
        self.assertGreaterEqual(sleeps[0], 7)

    def test_transient_errors_stop_at_max_attempts(self):
        with mock.patch.object(providers.requests, "post", side_effect=requests.Timeout("timed out")) as post:
            with self.assertRaises(providers.ProviderError) as ctx:
                self.make(max_attempts=3).extract(TINY_PDF, files.MIME_PDF)
        self.assertEqual(post.call_count, 3)
        self.assertEqual(ctx.exception.kind, providers.TIMEOUT)

    def test_server_error_is_retried(self):
        responses = [fake_response(503, {"error": {"message": "overloaded"}}), self.ok_response(valid_invoice())]
        with mock.patch.object(providers.requests, "post", side_effect=responses):
            result = self.make().extract(TINY_PDF, files.MIME_PDF)
        self.assertEqual(result.attempts, 2)

    def test_invalid_key_not_retried_and_not_leaked(self):
        body = {"error": {"message": "invalid x-api-key %s" % self.key}}
        with mock.patch.object(providers.requests, "post", return_value=fake_response(401, body)) as post:
            with self.assertRaises(providers.ProviderError) as ctx:
                self.make().extract(TINY_PDF, files.MIME_PDF)
        self.assertEqual(post.call_count, 1)
        self.assertEqual(ctx.exception.kind, providers.AUTH)
        self.assertNotIn(self.key, str(ctx.exception))
        self.assertNotIn(self.key, repr(self.make()))

    def test_bad_request_not_retried(self):
        with mock.patch.object(
            providers.requests, "post", return_value=fake_response(400, {"error": {"message": "bad"}})
        ) as post:
            with self.assertRaises(providers.ProviderError) as ctx:
                self.make().extract(TINY_PDF, files.MIME_PDF)
        self.assertEqual(post.call_count, 1)
        self.assertEqual(ctx.exception.kind, providers.BAD_REQUEST)

    def test_non_json_output(self):
        with mock.patch.object(providers.requests, "post", return_value=self.ok_response("not json {")):
            with self.assertRaises(providers.ProviderError) as ctx:
                self.make().extract(TINY_PDF, files.MIME_PDF)
        self.assertEqual(ctx.exception.kind, providers.INVALID_OUTPUT)

    def test_long_error_is_truncated(self):
        body = {"error": {"message": "x" * 5000}}
        with mock.patch.object(providers.requests, "post", return_value=fake_response(400, body)):
            with self.assertRaises(providers.ProviderError) as ctx:
                self.make().extract(TINY_PDF, files.MIME_PDF)
        self.assertLess(len(str(ctx.exception)), providers.MAX_ERROR_LENGTH + 40)


class TestAnthropicProvider(ProviderTestMixin, unittest.TestCase):
    provider_name = "anthropic"
    model = "claude-haiku-5-5"
    key = FAKE_KEYS["ANTHROPIC_API_KEY"]
    ok_response = staticmethod(anthropic_ok)

    def test_success(self):
        post = super().test_success()
        payload = post.call_args.kwargs["json"]
        self.assertEqual(payload["messages"][0]["content"][0]["type"], "document")
        self.assertEqual(payload["output_config"]["format"]["type"], "json_schema")
        self.assertEqual(payload["output_config"]["effort"], "low")
        sent_schema = payload["output_config"]["format"]["schema"]
        self.assertLessEqual(schema.count_union_parameters(sent_schema), schema.CLAUDE_MAX_UNION_PARAMETERS)

    def test_empty_strings_become_null(self):
        claude_answer = valid_invoice()
        claude_answer["document"]["due_date"] = ""
        claude_answer["not_invoice_reason"] = ""
        with mock.patch.object(providers.requests, "post", return_value=anthropic_ok(claude_answer)):
            result = self.make().extract(TINY_PDF, files.MIME_PDF)
        self.assertIsNone(result.data["document"]["due_date"])
        self.assertIsNone(result.data["not_invoice_reason"])
        self.assertEqual(schema.validate(result.data), [])

    def test_spend_cap_429_not_retried(self):
        body = {"error": {"type": "rate_limit_error", "message": "limit", "details": {"error_code": "enforced_spend_limit_reached"}}}
        with mock.patch.object(providers.requests, "post", return_value=fake_response(429, body)) as post:
            with self.assertRaises(providers.ProviderError) as ctx:
                self.make().extract(TINY_PDF, files.MIME_PDF)
        self.assertEqual(post.call_count, 1)
        self.assertEqual(ctx.exception.kind, providers.QUOTA)

    def test_refusal_and_truncation(self):
        for stop_reason, kind in (("refusal", providers.REFUSAL), ("max_tokens", providers.TRUNCATED)):
            with mock.patch.object(providers.requests, "post", return_value=anthropic_ok(valid_invoice(), stop_reason)):
                with self.assertRaises(providers.ProviderError) as ctx:
                    self.make().extract(TINY_PDF, files.MIME_PDF)
            self.assertEqual(ctx.exception.kind, kind)


class TestOpenAIProvider(ProviderTestMixin, unittest.TestCase):
    provider_name = "openai"
    model = "gpt-6-luna"
    key = FAKE_KEYS["OPENAI_API_KEY"]
    ok_response = staticmethod(openai_ok)

    def test_success(self):
        post = super().test_success()
        payload = post.call_args.kwargs["json"]
        self.assertEqual(payload["input"][0]["content"][0]["type"], "input_file")
        self.assertTrue(payload["text"]["format"]["strict"])
        self.assertFalse(payload["store"])

    def test_insufficient_quota_not_retried(self):
        body = {"error": {"code": "insufficient_quota", "type": "insufficient_quota", "message": "quota"}}
        with mock.patch.object(providers.requests, "post", return_value=fake_response(429, body)) as post:
            with self.assertRaises(providers.ProviderError) as ctx:
                self.make().extract(TINY_PDF, files.MIME_PDF)
        self.assertEqual(post.call_count, 1)
        self.assertEqual(ctx.exception.kind, providers.QUOTA)

    def test_refusal(self):
        body = {"status": "completed", "output": [{"type": "message", "content": [{"type": "refusal", "refusal": "no"}]}]}
        with mock.patch.object(providers.requests, "post", return_value=fake_response(body=body)):
            with self.assertRaises(providers.ProviderError) as ctx:
                self.make().extract(TINY_PDF, files.MIME_PDF)
        self.assertEqual(ctx.exception.kind, providers.REFUSAL)


class TestGeminiProvider(ProviderTestMixin, unittest.TestCase):
    provider_name = "gemini"
    model = "gemini-3.5-flash-lite"
    key = FAKE_KEYS["GEMINI_API_KEY"]
    ok_response = staticmethod(gemini_ok)

    def test_success(self):
        post = super().test_success()
        payload = post.call_args.kwargs["json"]
        self.assertIn("inlineData", payload["contents"][0]["parts"][0])
        self.assertEqual(payload["generationConfig"]["responseJsonSchema"]["title"], "ArgentineVendorInvoice")
        self.assertEqual(post.call_args.kwargs["headers"]["x-goog-api-key"], self.key)

    def test_thought_tokens_count_as_output(self):
        with mock.patch.object(providers.requests, "post", return_value=gemini_ok(valid_invoice())):
            result = self.make().extract(TINY_PDF, files.MIME_PDF)
        self.assertEqual(result.output_tokens, 1500)

    def test_schema_field_fallback(self):
        unknown = fake_response(
            400, {"error": {"message": 'Invalid JSON payload received. Unknown name "responseJsonSchema"'}}
        )
        self.addCleanup(setattr, providers.GeminiProvider, "_schema_style", "responseJsonSchema")
        responses = [unknown, gemini_ok(valid_invoice()), gemini_ok(valid_invoice())]
        with mock.patch.object(providers.requests, "post", side_effect=responses) as post:
            self.make().extract(TINY_PDF, files.MIME_PDF)
            # A new adapter (one per call in the script and the cron) goes straight to the working spelling.
            self.make().extract(TINY_PDF, files.MIME_PDF)
        self.assertEqual(post.call_count, 3)
        self.assertIn("responseFormat", post.call_args_list[1].kwargs["json"]["generationConfig"])
        self.assertIn("responseFormat", post.call_args_list[2].kwargs["json"]["generationConfig"])

    def test_retry_info_delay(self):
        sleeps = []
        body = {
            "error": {
                "status": "RESOURCE_EXHAUSTED",
                "message": "quota",
                "details": [{"@type": "type.googleapis.com/google.rpc.RetryInfo", "retryDelay": "12s"}],
            }
        }
        with mock.patch.object(providers.requests, "post", side_effect=[fake_response(429, body), gemini_ok(valid_invoice())]):
            self.make(sleep=sleeps.append).extract(TINY_PDF, files.MIME_PDF)
        self.assertGreaterEqual(sleeps[0], 12)

    def test_prepaid_depleted_not_retried(self):
        with mock.patch.object(
            providers.requests, "post", return_value=fake_response(402, {"error": {"message": "depleted"}})
        ) as post:
            with self.assertRaises(providers.ProviderError) as ctx:
                self.make().extract(TINY_PDF, files.MIME_PDF)
        self.assertEqual(post.call_count, 1)
        self.assertEqual(ctx.exception.kind, providers.QUOTA)

    def test_blocked_prompt(self):
        with mock.patch.object(
            providers.requests, "post", return_value=fake_response(body={"promptFeedback": {"blockReason": "SAFETY"}})
        ):
            with self.assertRaises(providers.ProviderError) as ctx:
                self.make().extract(TINY_PDF, files.MIME_PDF)
        self.assertEqual(ctx.exception.kind, providers.REFUSAL)


class TestCompareScript(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.samples = os.path.join(self.tmp.name, "samples")
        self.output = os.path.join(self.tmp.name, "output")
        os.makedirs(self.samples)
        with open(os.path.join(self.samples, "fa_a.pdf"), "wb") as sample:
            sample.write(TINY_PDF)
        with open(os.path.join(self.samples, "ticket.png"), "wb") as sample:
            sample.write(TINY_PNG)
        with open(os.path.join(self.samples, "notes.txt"), "wb") as sample:
            sample.write(b"not an invoice file")
        with open(os.path.join(self.samples, "fa_a.expected.json"), "w") as expected:
            json.dump({"number": 1234, "total": 1240.0, "issuer_vat": "30111111118"}, expected)

    def tearDown(self):
        self.tmp.cleanup()

    def _fake_post(self, url, headers=None, json=None, timeout=None):  # noqa: A002 - mirrors requests.post
        invoice = valid_invoice()
        if "anthropic" in url:
            return anthropic_ok(invoice)
        if "openai" in url:
            different = copy.deepcopy(invoice)
            different["totals"]["total"] = 1250.0  # disagrees with the others
            return openai_ok(different)
        return fake_response(429, {"error": {"message": "slow down"}})  # gemini always rate limited

    def _read_report(self):
        reports = [f for f in os.listdir(self.output) if f.startswith("report_")]
        self.assertEqual(len(reports), 1)
        with open(os.path.join(self.output, reports[0]), encoding="utf-8") as report:
            return report.read()

    def test_full_run(self):
        argv = [
            "--samples", self.samples,
            "--output", self.output,
            "--company-cuit", "20-22222222-3",
            "--max-attempts", "2",
            "--extra-models", "anthropic=claude-sonnet-5-5",
        ]  # fmt: skip
        with mock.patch.dict(os.environ, FAKE_KEYS), mock.patch.object(
            providers.requests, "post", side_effect=self._fake_post
        ), mock.patch.object(providers.BaseProvider, "_backoff", return_value=0), mock.patch.object(
            providers.time, "sleep"
        ):
            self.assertEqual(compare_providers.main(argv), 0)
        report = self._read_report()
        for key in FAKE_KEYS.values():
            self.assertNotIn(key, report)
        self.assertIn("| notes.txt | UNSUPPORTED |", report)
        self.assertNotIn("may exceed", report)
        self.assertIn("anthropic / claude-sonnet-5-5", report)
        self.assertIn("ERROR: [rate_limit 429]", report)
        self.assertIn("| total |", report)  # OpenAI disagrees on the total
        self.assertIn("Cost of 800", report)
        raw_dir = os.path.join(self.output, "raw")
        raw_files = os.listdir(raw_dir)
        self.assertEqual(len(raw_files), 8)  # 2 supported samples x 4 models
        for name in raw_files:
            with open(os.path.join(raw_dir, name), encoding="utf-8") as raw:
                content = raw.read()
            for key in FAKE_KEYS.values():
                self.assertNotIn(key, content)

    def test_missing_key_skips_provider(self):
        env = {"ANTHROPIC_API_KEY": FAKE_KEYS["ANTHROPIC_API_KEY"]}
        with mock.patch.dict(os.environ, env, clear=True), mock.patch.object(
            providers.requests, "post", side_effect=self._fake_post
        ) as post:
            compare_providers.main(["--samples", self.samples, "--output", self.output])
        self.assertTrue(all("anthropic" in call.args[0] for call in post.call_args_list))
        self.assertNotIn("gemini", self._read_report().split("## Results per invoice")[1])

    def test_dry_run_makes_no_calls(self):
        with mock.patch.object(providers.requests, "post") as post:
            compare_providers.main(["--samples", self.samples, "--output", self.output, "--dry-run", "--gemini-free-tier"])
        post.assert_not_called()
        report = self._read_report()
        self.assertIn("Dry run estimate", report)
        self.assertIn("free tier", report)


if __name__ == "__main__":
    unittest.main()
