import itertools
from datetime import timedelta
from unittest import mock

from odoo import Command, fields
from odoo.exceptions import UserError
from odoo.tests import tagged
from odoo.tools import BinaryBytes

from ..ai_import_core import providers
from ..models import ai_import_file
from .common import FAKE_KEY, AiImportCommon, anthropic_answer, fake_response, pdf_bytes


@tagged("post_install", "-at_install")
class TestAiImportProcessing(AiImportCommon):
    def test_full_flow_creates_draft_bill(self):
        batch = self.make_batch([("fa_a.pdf", pdf_bytes("fa_a"))])
        self.assertEqual(batch.state, "queued")
        self.assertEqual(batch.user_id, self.ai_user)
        self.run_cron()

        file = batch.file_ids
        move = file.move_id
        self.assertEqual(batch.state, "done")
        self.assertEqual(file.state, "done")  # VAT loaded, totals match: nothing to review
        self.assertTrue(move)
        self.assertEqual(move.state, "draft")
        self.assertEqual(move.move_type, "in_invoice")
        self.assertEqual(move.create_uid, self.ai_user, "bills are created as the batch user, not as superuser")
        self.assertEqual(move.company_id, self.company)
        self.assertEqual(move.journal_id, self.journal)
        self.assertEqual(move.partner_id, self.vendor)
        self.assertEqual(move.l10n_latam_document_type_id.code, "1")
        self.assertEqual(move.l10n_latam_document_number, "00003-00001234")
        self.assertEqual(str(move.invoice_date), "2026-11-15")
        self.assertEqual(move.date, move.invoice_date)
        self.assertEqual(move.ai_import_file_id, file)
        self.assertEqual(move.amount_untaxed, 1000.0)
        self.assertEqual(move.invoice_line_ids.tax_ids.tax_group_id.l10n_ar_vat_afip_code, "5")
        self.assertEqual(move.amount_total, 1210.0)
        self.assertEqual((move.l10n_ar_afip_auth_mode, move.l10n_ar_afip_auth_code), ("CAE", "76123456789012"))

        # Original file attached and first chatter message about the origin.
        attachments = self.env["ir.attachment"].search([("res_model", "=", "account.move"), ("res_id", "=", move.id)])
        self.assertIn(file.attachment_id.checksum, attachments.mapped("checksum"))
        messages = move.message_ids.sorted("id")
        bodies = [str(message.body) for message in messages]
        origin = next(body for body in bodies if "Created by the AI vendor bill import" in body)
        self.assertIn(batch.name, origin)
        self.assertIn("claude-haiku-5-5", origin)
        self.assertFalse([body for body in bodies if "Requires review" in body])
        self.assertIn("Account Maintenance expenses", file.warning_message, "learned from the vendor's bills")

        # Usage stored and logged.
        self.assertEqual((file.input_tokens, file.output_tokens), (5000, 1500))
        self.assertTrue(file.raw_json)
        log = self.env["account.ai.import.log"].search([("file_id", "=", file.id)])
        self.assertEqual(log.result, "success")
        self.assertEqual(log.input_tokens, 5000)

        # Summary in the batch chatter, notifying the batch user.
        summary = batch.message_ids.filtered(lambda m: "AI import finished" in str(m.body))
        self.assertTrue(summary)
        self.assertIn(self.ai_user.partner_id, summary.partner_ids)
        self.assertTrue(
            self.env["mail.notification"].search(
                [("mail_message_id", "=", summary.id), ("res_partner_id", "=", self.ai_user.partner_id.id)]
            ),
            "the batch user gets an inbox notification",
        )
        self.assertEqual(move.message_main_attachment_id.checksum, file.attachment_id.checksum)

    def test_references_are_listed_for_review(self):
        invoice = self.invoice_data(number="00000077")
        invoice["references"] = {"purchase_order_refs": ["OC-0042", "OC-0042", " "], "other_refs": ["Remito 0001-00000099"]}
        refund = self.invoice_data(doc_type_code="3", internal_type="credit_note", number="00000078")
        refund["references"] = {"purchase_order_refs": [], "other_refs": ["FA-A 00003-00001234", "<b>x</b>" + "9" * 80]}
        self.answers.update(inv=invoice, nc=refund)
        batch = self.make_batch([("inv.pdf", pdf_bytes("inv")), ("nc.pdf", pdf_bytes("nc"))])
        self.run_cron()
        invoice_file, refund_file = batch.file_ids.sorted("id")

        self.assertEqual(invoice_file.state, "warning", "a printed purchase order always requires review")
        self.assertEqual(invoice_file.warning_message.count("OC-0042"), 1)
        if "ai_import_po_tolerance" not in self.env["res.company"]._fields:  # purchase bridge absent
            self.assertIn("Purchase order on the document: OC-0042.", invoice_file.warning_message)
        self.assertIn("Other references on the document: Remito 0001-00000099.", invoice_file.warning_message)

        self.assertEqual(refund_file.move_id.move_type, "in_refund")
        self.assertIn("Credit note: it is not linked to the original invoice", refund_file.warning_message)
        self.assertIn("FA-A 00003-00001234", refund_file.warning_message)
        self.assertNotIn("9" * 61, refund_file.warning_message, "references are cut to a short length")
        review = next(str(m.body) for m in refund_file.move_id.message_ids if "Check before confirming" in str(m.body))
        self.assertNotIn("<b>x</b>", review, "references are escaped in the chatter")

    def test_not_invoice_and_not_processable(self):
        not_invoice = self.invoice_data()
        not_invoice.update(is_invoice=False, not_invoice_reason="It is a delivery note.")
        several = self.invoice_data()
        several.update(processable=False, not_processable_reason="multiple_documents", not_processable_detail="3 invoices")
        self.answers.update(remito=not_invoice, several=several)
        batch = self.make_batch([("remito.pdf", pdf_bytes("remito")), ("several.pdf", pdf_bytes("several"))])
        self.run_cron()
        by_name = {f.name: f for f in batch.file_ids}
        self.assertEqual(by_name["remito.pdf"].state, "not_invoice")
        self.assertEqual(by_name["remito.pdf"].reason, "It is a delivery note.")
        self.assertEqual(by_name["several.pdf"].state, "not_processable")
        self.assertIn("several invoices", by_name["several.pdf"].reason)
        self.assertFalse(batch.file_ids.move_id)
        self.assertEqual(batch.state, "done")

    def test_invalid_answer_is_an_error_and_can_be_reprocessed(self):
        bad = self.invoice_data()
        del bad["totals"]
        self.answers["bad"] = bad
        batch = self.make_batch([("bad.pdf", pdf_bytes("bad"))])
        self.run_cron()
        file = batch.file_ids
        self.assertEqual(file.state, "error")
        self.assertIn("does not match the expected format", file.error_message)
        self.assertEqual(self.env["account.ai.import.log"].search([("file_id", "=", file.id)]).result, "invalid_schema")

        # Fix the saved answer (e.g. after a schema fix) and rebuild without a new AI call.
        file.raw_json = __import__("json").dumps(self.invoice_data())
        calls = self.post.call_count
        file.with_user(self.ai_user).action_reprocess_saved_answer()
        self.assertEqual(self.post.call_count, calls)
        self.assertEqual(file.state, "done")
        self.assertEqual(file.move_id.create_uid, self.ai_user)

    def test_transient_error_retried_then_error(self):
        self.answers["flaky"] = lambda: fake_response(503, {"error": {"message": "overloaded"}})
        batch = self.make_batch([("flaky.pdf", pdf_bytes("flaky"))])
        with mock.patch.object(ai_import_file, "odoo_config", {"limit_time_real_cron": 0}):
            self.run_cron()
        file = batch.file_ids
        self.assertEqual(file.state, "error")
        self.assertEqual(file.attempts, 4)
        self.assertEqual(self.post.call_count, 4)
        self.assertEqual(batch.state, "done")
        self.assertEqual(batch.error_count, 1)

        # Retry failed files queues them again.
        self.answers.pop("flaky")
        batch.with_user(self.ai_user).action_retry_failed()
        self.assertEqual(batch.state, "queued")
        self.run_cron()
        self.assertEqual(file.state, "done")

    def test_invalid_key_pauses_batch_and_never_leaks(self):
        self.answers["key"] = lambda: fake_response(401, {"error": {"message": "invalid x-api-key %s" % FAKE_KEY}})
        batch = self.make_batch([("key.pdf", pdf_bytes("key"))])
        self.run_cron()
        file = batch.file_ids
        self.assertEqual(batch.state, "paused")
        self.assertEqual(file.state, "pending", "nothing was charged: the file waits for the batch to resume")
        log = self.env["account.ai.import.log"].search([("file_id", "=", file.id)])
        self.assertEqual(log.result, "auth")
        texts = [log.error or "", file.error_message or ""] + [str(m.body) for m in batch.message_ids]
        for text in texts:
            self.assertNotIn(FAKE_KEY, text)
        self.assertIn("***", log.error)

    def test_duplicate_by_hash_skips_ai_call(self):
        content = pdf_bytes("same")
        first = self.make_batch([("a.pdf", content)])
        self.run_cron()
        calls = self.post.call_count
        with self.assertRaisesRegex(UserError, "already exist in Odoo"):
            self.make_batch([("a_again.pdf", content)])
        self.answers["new"] = self.invoice_data(number="00000777")
        second = self.make_batch([("a_again.pdf", content), ("new.pdf", pdf_bytes("new"))])
        again = second.file_ids.filtered(lambda f: f.name == "a_again.pdf")
        self.assertEqual(again.state, "duplicate")
        self.assertEqual(again.move_id, first.file_ids.move_id)
        self.run_cron()
        self.assertEqual(self.post.call_count, calls + 1, "only the new file is read")
        self.assertEqual(second.state, "done")

    def test_duplicate_of_bill_with_same_file_attached(self):
        content = pdf_bytes("manual")
        manual = self.env["account.move"].create(
            {"move_type": "in_invoice", "partner_id": self.vendor.id, "journal_id": self.journal.id, "invoice_date": "2026-11-01"}
        )
        self.env["ir.attachment"].create({"name": "x.pdf", "raw": BinaryBytes(content), "res_model": "account.move", "res_id": manual.id})
        with self.assertRaisesRegex(UserError, "already exist in Odoo"):
            self.make_batch([("x.pdf", content)])
        wizard = self.env["account.ai.import.wizard"].with_user(self.ai_user).create(
            {"journal_id": self.journal.id, "attachment_ids": [Command.create({"name": "x.pdf", "raw": BinaryBytes(content)})]}
        )
        wizard.action_review()
        self.assertEqual((wizard.file_count, wizard.duplicate_count), (0, 1))
        self.assertEqual(wizard.line_ids.move_id, manual)

    def test_duplicate_by_vendor_and_number(self):
        first = self.make_batch([("one.pdf", pdf_bytes("one"))])
        self.run_cron()
        second = self.make_batch([("scan_of_one.pdf", pdf_bytes("scan"))])  # different bytes, same invoice
        self.run_cron()
        self.assertEqual(second.file_ids.state, "duplicate")
        self.assertEqual(second.file_ids.move_id, first.file_ids.move_id)
        self.assertEqual(self.env["account.move"].search_count([("ai_import_file_id", "!=", False)]), 1)

    def test_unknown_vendor_and_foreign_invoice(self):
        foreign = self.invoice_data(doc_type_code=None, letter="none", point_of_sale=None, number="INV-0042",
                                    auth_type="none", auth_code=None, currency="USD")
        foreign["issuer"].update(vat=None, name="Example Inc.", vat_condition="foreign", country_code="US")
        self.answers["foreign"] = foreign
        batch = self.make_batch([("foreign.pdf", pdf_bytes("foreign"))])
        self.run_cron()
        move = batch.file_ids.move_id
        self.assertFalse(move.partner_id)
        self.assertEqual(move.ref, "INV-0042")
        # The batch user may not create contacts: the vendor is left for them to create.
        self.assertIn("not allowed to create contacts", batch.file_ids.warning_message)
        self.assertEqual(batch.file_ids.state, "warning")

    def test_claims_files_per_run_and_resumes(self):
        self.company.ai_import_files_per_cron = 2
        batch = self.make_batch([("f%s.pdf" % i, pdf_bytes("f%s" % i)) for i in range(3)])
        self.answers.update({"f%s" % i: self.invoice_data(number="0000000%s" % i) for i in range(3)})
        self.run_cron()
        self.assertEqual(len(batch.file_ids.filtered(lambda f: f.state == "pending")), 1)
        self.assertEqual(batch.state, "processing")
        self.run_cron()
        self.assertEqual(batch.state, "done")
        self.assertEqual(len(batch.file_ids.move_id), 3)

    def test_stale_processing_file_is_reclaimed(self):
        batch = self.make_batch([("stale.pdf", pdf_bytes("stale"))])
        file = batch.file_ids
        file.write({"state": "processing", "processing_start": fields.Datetime.now() - timedelta(hours=2)})
        batch.state = "processing"
        self.run_cron()
        self.assertEqual(file.stale_count, 1)
        self.assertEqual(file.state, "done")

    def test_pause_resume_cancel(self):
        batch = self.make_batch([("p.pdf", pdf_bytes("p"))])
        batch.with_user(self.ai_user).action_pause()
        self.run_cron()
        self.assertEqual(self.post.call_count, 0)
        self.assertEqual(batch.file_ids.state, "pending")
        batch.with_user(self.ai_user).action_resume()
        self.run_cron()
        self.assertEqual(batch.state, "done")

        other = self.make_batch([("c.pdf", pdf_bytes("c"))])
        other.with_user(self.ai_user).action_cancel()
        calls = self.post.call_count
        self.run_cron()
        self.assertEqual(self.post.call_count, calls)
        self.assertEqual(other.state, "cancelled")
        self.assertEqual(other.file_ids.state, "pending")

    def test_reprocess_answer_from_anthropic_with_empty_strings(self):
        """Claude answers "" for absent strings; they come back as null before validation."""
        data = self.invoice_data(due_date="")
        self.answers["empty"] = lambda: anthropic_answer(data)
        batch = self.make_batch([("empty.pdf", pdf_bytes("empty"))])
        self.run_cron()
        self.assertEqual(batch.file_ids.state, "done")

    def test_time_limits_follow_the_server_limit(self):
        file_model = self.env["account.ai.import.file"]
        params = file_model._ai_import_params()
        with mock.patch.object(ai_import_file, "odoo_config", {"limit_time_real_cron": 120}):
            timeout, attempts, delay, deadline = file_model._call_limits(params)
        worst = timeout * attempts + delay * (attempts - 1)
        self.assertLessEqual(worst, 120 * 0.6)
        self.assertLessEqual(deadline + worst, 120 * 0.9)
        self.assertGreater(deadline, 0)
        with mock.patch.object(ai_import_file, "odoo_config", {"limit_time_real_cron": -1, "limit_time_real": 900}):
            self.assertEqual(file_model._call_limits(params)[:2], (180, 2))
        with mock.patch.object(ai_import_file, "odoo_config", {"limit_time_real_cron": 0}):
            self.assertEqual(file_model._call_limits(params), (180, 4, 60, 300))

    def test_yields_before_a_wave_that_would_not_fit(self):
        self.company.write({"ai_import_files_per_cron": 3, "ai_import_concurrency": 1})
        batch = self.make_batch([("w%s.pdf" % i, pdf_bytes("w%s" % i)) for i in range(3)])
        self.answers.update({"w%s" % i: self.invoice_data(number="0000010%s" % i) for i in range(3)})
        file_model = type(self.env["account.ai.import.file"])
        clock = itertools.chain([0, 0], itertools.repeat(10))
        with mock.patch.object(file_model, "_call_limits", lambda model, params, wave_size=1: (30, 1, 0, 5)), mock.patch.object(
            file_model, "_monotonic", lambda model: next(clock)
        ):
            self.run_cron()
        self.assertEqual(self.post.call_count, 1, "only the first wave starts")
        self.assertEqual(sorted(batch.file_ids.mapped("state")), ["done", "pending", "pending"])
        self.assertFalse(any(batch.file_ids.filtered(lambda f: f.state == "pending").mapped("processing_start")))

    def test_short_server_limit_retries_across_runs(self):
        """With a short cron limit each call gets one attempt; the file waits and retries in later runs."""
        self.answers["slow"] = lambda: fake_response(429, {"error": {"message": "slow down"}}, {"retry-after": "5"})
        batch = self.make_batch([("slow.pdf", pdf_bytes("slow"))])
        file = batch.file_ids
        with mock.patch.object(ai_import_file, "odoo_config", {"limit_time_real_cron": 120}):
            self.run_cron()
            self.assertEqual((file.state, file.attempts), ("pending", 1))
            self.assertTrue(file.retry_at)
            self.assertIn("rate_limit", file.error_message)
            self.run_cron()  # not due yet: nothing is sent
            self.assertEqual(self.post.call_count, 1)
            for expected in (2, 3, 4):
                file.retry_at = fields.Datetime.now() - timedelta(seconds=1)
                self.run_cron()
                self.assertEqual(file.attempts, expected)
        self.assertEqual(file.state, "error")
        self.assertEqual(self.post.call_count, 4)
        self.assertEqual(batch.state, "done")

    def test_ai_notes_in_the_language_of_the_importer(self):
        """The AI writes its own notes in the language of the user who imports; printed values stay as printed."""
        spanish = self.env["res.lang"]._activate_lang("es_AR")
        self.ai_user.lang = "es_AR"
        self.make_batch([("es.pdf", pdf_bytes("es"))])
        self.run_cron()
        system = self.post.call_args.kwargs["json"]["system"]
        self.assertIn("not_processable_detail) in %s." % spanish.name, system)
        self.assertIn("stay exactly as printed", system)

    def test_every_provider_asks_for_the_notes_language(self):
        def sent_prompt(provider, language):
            adapter = providers.make_provider(provider, FAKE_KEY, "model", notes_language=language)
            sent = []

            def capture(url, headers, payload):
                sent.append(payload)
                raise providers.ProviderError(providers.BAD_REQUEST, "stop")

            adapter._post = capture
            with self.assertRaises(providers.ProviderError):
                adapter._call_once(pdf_bytes("x"), "application/pdf", "x.pdf")
            payload = sent[0]
            return (
                payload.get("system")
                or payload.get("instructions")
                or payload["systemInstruction"]["parts"][0]["text"]
            )

        for provider in ("anthropic", "openai", "gemini"):
            with self.subTest(provider=provider):
                self.assertIn("not_processable_detail) in Spanish (AR).", sent_prompt(provider, "Spanish\n(AR)"))
                self.assertNotIn("Write the texts you compose", sent_prompt(provider, None))
