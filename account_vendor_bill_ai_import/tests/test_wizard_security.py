from unittest import mock

from odoo import Command
from odoo.modules.neutralize import get_neutralization_queries
from odoo.exceptions import AccessError, UserError
from odoo.tests import tagged

from ..models import res_company
from .common import FAKE_KEY, TINY_PDF, AiImportCommon, pdf_bytes, zip_bytes


@tagged("post_install", "-at_install")
class TestAiImportWizard(AiImportCommon):
    def _wizard(self, files, user=None):
        wizard = (
            self.env["account.ai.import.wizard"]
            .with_user(user or self.ai_user)
            .with_company(self.company)
            .create(
                {
                    "journal_id": self.journal.id,
                    "attachment_ids": [Command.create({"name": name, "raw": content}) for name, content in files],
                }
            )
        )
        wizard.action_review()
        return wizard

    def test_zip_expansion_and_protections(self):
        inner_zip = zip_bytes([("x.pdf", pdf_bytes("x"))])
        archive = zip_bytes(
            [
                ("folder/a.pdf", pdf_bytes("a")),
                ("b.PDF", pdf_bytes("b")),
                ("notes.txt", b"hello"),
                ("../evil.pdf", pdf_bytes("evil")),
                ("inner.zip", inner_zip),
                ("renamed.pdf", b"\x89PNG\r\n\x1a\n" + b"\x00" * 32),  # real type: PNG
                ("__MACOSX/._a.pdf", b"junk"),
            ]
        )
        wizard = self._wizard([("bundle.zip", archive)])
        status = {line.name: (line.status, line.reason) for line in wizard.line_ids}
        self.assertEqual(status["a.pdf"][0], "ok")
        self.assertEqual(status["b.PDF"][0], "ok")
        self.assertEqual(status["renamed.pdf"][0], "ok")
        self.assertEqual(wizard.line_ids.filtered(lambda l: l.name == "renamed.pdf").mime_type, "image/png")
        self.assertEqual(status["bundle.zip / notes.txt"], ("skipped", "Only PDF, JPG and PNG files are supported."))
        self.assertEqual(status["bundle.zip / ../evil.pdf"][1], "Unsafe path inside the ZIP file.")
        self.assertEqual(status["bundle.zip / inner.zip"][1], "ZIP files inside a ZIP file are not supported.")
        self.assertEqual(wizard.file_count, 3)

    def test_zip_size_limits_use_real_bytes(self):
        self.company.ai_import_max_file_size_mb = 1
        big = b"%PDF-1.4\n" + b"0" * (2 * 1024 * 1024)  # compresses to almost nothing
        wizard = self._wizard([("bomb.zip", zip_bytes([("big.pdf", big), ("ok.pdf", pdf_bytes("ok"))]))])
        status = {line.name: line.status for line in wizard.line_ids}
        self.assertEqual(status["bomb.zip / big.pdf"], "skipped")
        self.assertEqual(status["ok.pdf"], "ok")

    def test_repeated_file_in_upload_and_unsupported_file(self):
        wizard = self._wizard(
            [("a.pdf", pdf_bytes("a")), ("copy_of_a.pdf", pdf_bytes("a")), ("photo.gif", b"GIF89a....")]
        )
        status = {line.name: line.status for line in wizard.line_ids}
        self.assertEqual(status, {"a.pdf": "ok", "copy_of_a.pdf": "skipped", "photo.gif": "skipped"})

    def test_estimate_threshold_and_split(self):
        self.company.write({"ai_import_cost_threshold": 0.0, "ai_import_max_files_per_batch": 2})
        files = [("f%s.pdf" % i, pdf_bytes("f%s" % i)) for i in range(3)]
        wizard = self._wizard(files)
        self.assertGreater(wizard.estimated_cost, 0)
        self.assertTrue(wizard.cost_confirmation_required)
        self.assertTrue(wizard.over_limit)
        self.assertEqual(wizard.batch_count, 2)
        with self.assertRaisesRegex(UserError, "Confirm the estimated cost"):
            wizard.action_confirm()
        batches = self.make_batch(files, confirm_cost=True)
        self.assertEqual(len(batches), 2)
        self.assertEqual(sorted(len(b.file_ids) for b in batches), [1, 2])
        self.assertEqual(set(batches.mapped("state")), {"queued"})

    def test_wizard_requires_configuration_and_bill_rights(self):
        self.company.sudo().ai_import_anthropic_key = False
        with self.assertRaisesRegex(UserError, "API key"):
            self._wizard([("a.pdf", TINY_PDF)])
        self.company.sudo().ai_import_anthropic_key = FAKE_KEY
        no_bills = self.env["res.users"].create(
            {
                "name": "No bills",
                "login": "no_bills",
                "company_id": self.company.id,
                "company_ids": [Command.set(self.company.ids)],
                "group_ids": [Command.set([self.env.ref("account_vendor_bill_ai_import.group_ai_import_user").id])],
            }
        )
        with self.assertRaises(AccessError):
            self._wizard([("a.pdf", TINY_PDF)], user=no_bills)


@tagged("post_install", "-at_install")
class TestAiImportSecurity(AiImportCommon):
    def test_users_see_only_their_batches(self):
        mine = self.make_batch([("mine.pdf", pdf_bytes("mine"))])
        theirs = self.make_batch([("theirs.pdf", pdf_bytes("theirs"))], user=self.ai_user2)
        batch_model = self.env["account.ai.import.batch"]
        self.assertEqual(batch_model.with_user(self.ai_user).search([]), mine)
        self.assertEqual(batch_model.with_user(self.ai_user2).search([]), theirs)
        self.assertEqual(batch_model.with_user(self.ai_manager).search([]), mine | theirs)
        self.assertEqual(
            self.env["account.ai.import.file"].with_user(self.ai_user).search([]), mine.file_ids
        )
        with self.assertRaises(AccessError):
            theirs.with_user(self.ai_user).read(["name"])

    def test_call_log_is_manager_only(self):
        self.make_batch([("a.pdf", pdf_bytes("a"))])
        self.run_cron()
        log_model = self.env["account.ai.import.log"]
        self.assertTrue(log_model.with_user(self.ai_manager).search([]))
        with self.assertRaises(AccessError):
            log_model.with_user(self.ai_user).search([])

    def test_company_rule(self):
        batch = self.make_batch([("a.pdf", pdf_bytes("a"))])
        other_company = self.company_mono
        self.ai_manager.write({"company_ids": [Command.link(other_company.id)]})
        found = (
            self.env["account.ai.import.batch"].with_user(self.ai_manager).with_company(other_company).search([])
        )
        self.assertNotIn(batch, found)

    def test_api_key_is_write_only(self):
        with self.assertRaises(AccessError):
            self.company.with_user(self.ai_manager).read(["ai_import_anthropic_key"])
        settings = self.env["res.config.settings"].create({"ai_import_anthropic_key_input": "sk-ant-new-key"})
        settings.execute()
        self.assertEqual(self.company._ai_import_get_key(), "sk-ant-new-key")
        fresh = self.env["res.config.settings"].create({})
        self.assertFalse(fresh.ai_import_anthropic_key_input)
        self.assertTrue(fresh.ai_import_anthropic_key_set)
        self.assertNotIn("sk-ant-new-key", str(fresh.read()))
        fresh.action_ai_import_clear_anthropic_key()
        self.assertFalse(self.company.sudo().ai_import_anthropic_key)

    def test_key_never_in_records_or_messages(self):
        self.make_batch([("a.pdf", pdf_bytes("a"))])
        self.run_cron()
        sent_headers = [call.kwargs["headers"] for call in self.post.call_args_list]
        self.assertTrue(all(h["x-api-key"] == FAKE_KEY for h in sent_headers))
        texts = (
            self.env["mail.message"].search([]).mapped(lambda m: str(m.body))
            + self.env["account.ai.import.file"].search([]).mapped(lambda f: "%s %s %s" % (f.raw_json, f.error_message, f.warning_message))
            + self.env["account.ai.import.log"].search([]).mapped(lambda log: str(log.error))
        )
        self.assertFalse([text for text in texts if FAKE_KEY in text])

    def test_importer_cannot_tamper_through_rpc(self):
        batch = self.make_batch([("mine.pdf", pdf_bytes("tamper"))])
        other_journal = self.env["account.journal"].search(
            [("type", "=", "purchase"), ("company_id", "=", self.company_mono.id)], limit=1
        )
        as_user = batch.with_user(self.ai_user)
        for vals in (
            {"user_id": self.ai_manager.id},
            {"company_id": self.company_mono.id, "journal_id": other_journal.id},
            {"state": "done"},
        ):
            with self.assertRaises(AccessError):
                as_user.write(vals)
        with self.assertRaises(AccessError):
            as_user.file_ids.write({"state": "pending"})
        foreign = self.env["ir.attachment"].create({"name": "secret.pdf", "raw": pdf_bytes("secret")})
        with self.assertRaises(AccessError):
            self.env["account.ai.import.file"].with_user(self.ai_user).create(
                {"batch_id": batch.id, "name": "x.pdf", "attachment_id": foreign.id}
            )
        with self.assertRaises(AccessError):
            self.env["account.ai.import.batch"].with_user(self.ai_user).create(
                {
                    "journal_id": self.journal.id,
                    "file_ids": [Command.create({"name": "x.pdf", "attachment_id": foreign.id})],
                }
            )
        with self.assertRaises(AccessError):
            self.env["account.ai.import.batch"].with_user(self.ai_user).create(
                {"journal_id": self.journal.id, "user_id": self.ai_manager.id}
            )
        # Buttons still work for the owner, and not on someone else's batch.
        as_user.action_pause()
        self.assertEqual(batch.state, "paused")
        with self.assertRaises(AccessError):
            batch.with_user(self.ai_user2).action_resume()

    def _stored_key(self):
        self.env.flush_all()
        self.env.cr.execute("SELECT ai_import_anthropic_key FROM res_company WHERE id = %s", [self.company.id])
        return self.env.cr.fetchone()[0]

    def test_keys_are_encrypted_at_rest(self):
        stored = self._stored_key()
        self.assertTrue(stored.startswith("enc1:"))
        self.assertNotIn(FAKE_KEY, stored)
        self.assertEqual(self.company._ai_import_get_key(), FAKE_KEY)
        # Writing an already encrypted value (e.g. a copy) does not encrypt it twice.
        self.company.write({"ai_import_anthropic_key": stored})
        self.assertEqual(self.company._ai_import_get_key(), FAKE_KEY)

    def test_unreadable_key_after_secret_change(self):
        self.env["ir.config_parameter"].sudo().set_param("database.secret", "a-different-secret")
        self.assertEqual(self.company._ai_import_key()[0], "unreadable")
        self.assertFalse(self.env["res.config.settings"].create({}).ai_import_anthropic_key_set)
        with self.assertRaisesRegex(UserError, "cannot be read"):
            self.make_batch([("a.pdf", pdf_bytes("a"))])

    def test_server_master_key_takes_precedence(self):
        with mock.patch.object(res_company, "odoo_config", {"ai_import_encryption_key": "server-only-secret"}):
            self.company.write({"ai_import_anthropic_key": "sk-ant-server"})
            self.assertEqual(self.company._ai_import_get_key(), "sk-ant-server")
        # Without the server secret (e.g. only the database backup) the key cannot be read.
        self.assertEqual(self.company._ai_import_key()[0], "unreadable")

    def test_neutralize_removes_keys_and_pauses_batches(self):
        batch = self.make_batch([("a.pdf", pdf_bytes("a"))])
        self.env.flush_all()
        for query in get_neutralization_queries(["account_vendor_bill_ai_import"]):
            self.env.cr.execute(query)
        self.env.invalidate_all()
        self.assertFalse(self._stored_key())
        self.assertEqual(batch.state, "paused")
