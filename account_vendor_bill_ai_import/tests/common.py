import base64
import copy
import io
import json
import zipfile
from unittest import mock

from odoo import Command
from odoo.addons.l10n_ar.tests.common import TestArCommon
from odoo.tests import new_test_user
from odoo.tools import BinaryBytes

from ..ai_import_core import providers

FAKE_KEY = "sk-ant-test-NEVER-SHOW-0123456789"
TINY_PDF = (
    b"%PDF-1.4\n1 0 obj << /Type /Catalog /Pages 2 0 R >> endobj\n"
    b"2 0 obj << /Type /Pages /Kids [3 0 R] /Count 1 >> endobj\n"
    b"3 0 obj << /Type /Page /Parent 2 0 R >> endobj\ntrailer << /Root 1 0 R >>\n%%EOF\n"
)


def pdf_bytes(tag):
    """A distinct tiny PDF per tag (different content, different hash)."""
    return TINY_PDF + b"% " + tag.encode() + b"\n"


def zip_bytes(entries):
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        for name, content in entries:
            archive.writestr(name, content)
    return buffer.getvalue()


def fake_response(status=200, body=None, headers=None):
    response = mock.Mock()
    response.status_code = status
    response.headers = headers or {}
    response.text = json.dumps(body or {})
    response.json.return_value = body or {}
    return response


def anthropic_answer(data):
    return fake_response(
        body={
            "content": [{"type": "text", "text": json.dumps(data)}],
            "stop_reason": "end_turn",
            "usage": {"input_tokens": 5000, "output_tokens": 1500},
        }
    )


class AiImportCommon(TestArCommon):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env = cls.env(context=dict(cls.env.context, lang="en_US"))
        cls.env.user.group_ids += cls.env.ref("account_vendor_bill_ai_import.group_ai_import_manager")
        cls.company = cls.company_ri
        cls.company.write(
            {
                "ai_import_provider": "anthropic",
                "ai_import_anthropic_key": FAKE_KEY,
                "ai_import_files_per_cron": 10,
                "ai_import_concurrency": 2,
            }
        )
        # Most tests go through the queue and the scheduled action; test_direct turns the direct import back on.
        cls.env["ir.config_parameter"].sudo().set_int("account_vendor_bill_ai_import.direct_max_files", 0)
        cls.journal = cls.company_data["default_journal_purchase"]
        cls.vendor = cls.res_partner_adhoc  # RI, CUIT 30714295698
        groups = "account.group_account_invoice,account_vendor_bill_ai_import.group_ai_import_user"
        common = {"company_id": cls.company.id, "company_ids": [Command.set(cls.company.ids)], "lang": "en_US"}
        cls.ai_user = new_test_user(cls.env, login="ai_user", groups=groups, **common)
        cls.ai_user2 = new_test_user(cls.env, login="ai_user2", groups=groups, **common)
        cls.ai_manager = new_test_user(
            cls.env,
            login="ai_manager",
            groups="account.group_account_invoice,account_vendor_bill_ai_import.group_ai_import_manager",
            **common,
        )

        # The test vendor's history: two posted bills with the default line description.
        cls.maintenance_account = cls.env["account.account"].create(
            {"name": "Maintenance expenses", "code": "599901", "account_type": "expense"}
        )
        cls.vat_21 = cls.env["account.tax"].search(
            [
                ("company_id", "=", cls.company.id),
                ("type_tax_use", "=", "purchase"),
                ("tax_group_id.l10n_ar_vat_afip_code", "=", "5"),
            ],
            limit=1,
        )
        for number in ("0009-00000001", "0009-00000002"):
            cls.make_posted_bill(
                cls.vendor,
                number,
                [{"name": "Maintenance service", "price_unit": 500.0, "account_id": cls.maintenance_account.id}],
            )

    @classmethod
    def make_posted_bill(cls, partner, number, lines, **values):
        """A posted Factura A from ``partner``; lines take VAT 21% unless they say otherwise."""
        bill = cls.env["account.move"].create(
            {
                "move_type": "in_invoice",
                "partner_id": partner.id,
                "journal_id": cls.company_data["default_journal_purchase"].id,
                "invoice_date": "2026-01-15",
                "l10n_latam_document_type_id": cls.env.ref("l10n_ar.dc_a_f").id,
                "l10n_latam_document_number": number,
                "invoice_line_ids": [
                    Command.create(dict({"quantity": 1.0, "tax_ids": [Command.set(cls.vat_21.ids)]}, **line))
                    for line in lines
                ],
                **values,
            }
        )
        bill.action_post()
        return bill

    def setUp(self):
        super().setUp()
        # Outside a real cron run _commit_progress would commit the test transaction.
        self.patch(self.registry["ir.cron"], "_commit_progress", lambda model, processed=0, **kwargs: 1000.0)
        self.patch(providers.BaseProvider, "_backoff", lambda provider, attempt, retry_after=None: 0)
        self.answers = {}  # file tag -> response factory
        self.post_mock = mock.patch.object(providers.requests, "post", side_effect=self._fake_post)
        self.post = self.post_mock.start()
        self.addCleanup(self.post_mock.stop)

    def _fake_post(self, url, headers=None, json=None, timeout=None):  # noqa: A002 - mirrors requests.post
        content = base64.b64decode(json["messages"][0]["content"][0]["source"]["data"])
        tag = content.rsplit(b"% ", 1)[-1].strip().decode() if b"% " in content else ""
        answer = self.answers.get(tag, self.invoice_data())
        if callable(answer):
            return answer()
        return anthropic_answer(answer)

    @classmethod
    def invoice_data(cls, **document):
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
                "due_date": None,
                "auth_type": "CAE",
                "auth_code": "76123456789012",
                "auth_due_date": "2026-11-25",
                "currency": "ARS",
                "exchange_rate": None,
                "service_start": None,
                "service_end": None,
            },
            "issuer": {
                "vat": "30714295698",
                "name": "ADHOC SA",
                "vat_condition": "responsable_inscripto",
                "address": None,
                "country_code": "AR",
                "foreign_tax_id": None,
            },
            "receiver": {"vat": "30111111118", "name": "Test company"},
            "lines": [
                {
                    "description": "Maintenance service",
                    "vendor_code": None,
                    "quantity": 1.0,
                    "uom": None,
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
                }
            ],
            "totals": {"net_taxed": 1000.0, "net_untaxed": 0.0, "net_exempt": 0.0, "taxes_total": 210.0, "total": 1210.0},
            "references": {"purchase_order_refs": [], "other_refs": [], "customer_identifiers": []},
            "warnings": [],
            "confidence": {
                key: 0.99
                for key in (
                    "issuer_vat", "doc_type", "letter", "point_of_sale", "number", "issue_date",
                    "auth_code", "currency", "total", "lines", "taxes",
                )
            },  # fmt: skip
        }
        data = copy.deepcopy(data)
        data["document"].update(document)
        return data

    @staticmethod
    def review_items(file):
        """The "requires review" lines of a file's warnings."""
        text = (file.warning_message or "").split("For your information:")[0]
        return [line[2:] for line in text.splitlines() if line.startswith("- ")]

    def make_batch(self, files, user=None):
        """Run the upload wizard as ``user`` and return the created batch(es)."""
        user = user or self.ai_user
        wizard = (
            self.env["account.ai.import.wizard"]
            .with_user(user)
            .with_company(self.company)
            .create(
                {
                    "journal_id": self.journal.id,
                    "attachment_ids": [Command.create({"name": name, "raw": BinaryBytes(content)}) for name, content in files],
                }
            )
        )
        wizard.action_review()
        action = wizard.action_confirm()
        batch_model = self.env["account.ai.import.batch"]
        if action["type"] == "ir.actions.client":  # direct import: notification, then the bill or the batch
            return batch_model.search([("user_id", "=", user.id)], order="id desc", limit=1)
        if action.get("res_id"):
            return batch_model.browse(action["res_id"])
        return batch_model.search(action["domain"])

    def run_cron(self):
        self.env["account.ai.import.file"]._cron_process()
