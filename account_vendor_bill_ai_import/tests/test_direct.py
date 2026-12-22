from unittest import mock

from odoo import Command
from odoo.tests import tagged
from odoo.tools import BinaryBytes

from ..models import ai_import_file
from .common import AiImportCommon, fake_response, pdf_bytes


@tagged("post_install", "-at_install")
class TestAiImportDirect(AiImportCommon):
    def setUp(self):
        super().setUp()
        self.env["ir.config_parameter"].sudo().set_int("account_vendor_bill_ai_import.direct_max_files", 3)
        self.trigger = self.patch_trigger()

    def patch_trigger(self):
        trigger = mock.patch.object(type(self.env["account.ai.import.batch"]), "_trigger_processing")
        started = trigger.start()
        self.addCleanup(trigger.stop)
        return started

    def _confirm(self, files):
        wizard = (
            self.env["account.ai.import.wizard"]
            .with_user(self.ai_user)
            .with_company(self.company)
            .create(
                {
                    "journal_id": self.journal.id,
                    "attachment_ids": [Command.create({"name": name, "raw": BinaryBytes(content)}) for name, content in files],
                }
            )
        )
        wizard.action_review()
        return wizard, wizard.action_confirm()

    def _batch(self):
        return self.env["account.ai.import.batch"].search([("user_id", "=", self.ai_user.id)], order="id desc", limit=1)

    def test_one_file_opens_its_bill(self):
        wizard, action = self._confirm([("one.pdf", pdf_bytes("one"))])
        self.assertTrue(wizard.direct)
        batch = self._batch()
        self.assertEqual(batch.state, "done")
        self.assertIn(batch.file_ids.state, ("done", "warning"))
        self.assertEqual(action["tag"], "display_notification")
        self.assertIn("Vendor bills created: 1", action["params"]["message"])
        target = action["params"]["next"]
        self.assertEqual((target["res_model"], target["res_id"]), ("account.move", batch.file_ids.move_id.id))
        self.trigger.assert_not_called()
        self.assertEqual(self.post.call_count, 1)

    def test_three_files_open_the_batch(self):
        for tag, number in (("a", "00000601"), ("b", "00000602"), ("c", "00000603")):
            self.answers[tag] = self.invoice_data(number=number)
        _wizard, action = self._confirm([("%s.pdf" % tag, pdf_bytes(tag)) for tag in "abc"])
        batch = self._batch()
        self.assertEqual(batch.state, "done")
        self.assertEqual(len(batch.file_ids.move_id), 3)
        target = action["params"]["next"]
        self.assertEqual((target["res_model"], target["res_id"]), ("account.ai.import.batch", batch.id))
        self.assertIn("Vendor bills created: 3", action["params"]["message"])

    def test_more_files_go_to_the_queue(self):
        files = [("f%s.pdf" % i, pdf_bytes("f%s" % i)) for i in range(4)]
        wizard, action = self._confirm(files)
        self.assertFalse(wizard.direct)
        batch = self._batch()
        self.assertEqual(batch.state, "queued")
        self.assertEqual(action["type"], "ir.actions.act_window")
        self.assertEqual(self.post.call_count, 0, "read later by the scheduled action")
        self.trigger.assert_called()

    def test_existing_invoice_is_reported(self):
        first = self.make_batch([("first.pdf", pdf_bytes("first"))])  # same default answer: same number
        _wizard, action = self._confirm([("scan.pdf", pdf_bytes("scan"))])
        file = self._batch().file_ids
        self.assertEqual(file.state, "duplicate")
        self.assertEqual(file.move_id, first.file_ids.move_id)
        self.assertIn("Already existed: %s" % first.file_ids.move_id.display_name, action["params"]["message"])
        self.assertTrue(action["params"]["sticky"])
        self.assertEqual(action["params"]["type"], "warning")

    def test_temporary_error_is_retried_in_the_background(self):
        self.answers["slow"] = lambda: fake_response(429, {"error": {"message": "slow down"}}, {"retry-after": "5"})
        _wizard, action = self._confirm([("slow.pdf", pdf_bytes("slow"))])
        batch = self._batch()
        self.assertEqual(batch.file_ids.state, "pending")
        self.assertEqual(batch.state, "processing")
        self.trigger.assert_called()
        self.assertIn("To retry in the background: 1", action["params"]["message"])
        self.assertEqual(action["params"]["next"]["res_model"], "account.ai.import.batch")

    def test_direct_calls_fit_in_the_request_limit(self):
        file_model = self.env["account.ai.import.file"].with_context(ai_import_direct=True)
        config = {"limit_time_real_cron": 900, "limit_time_real": 120}
        with mock.patch.object(ai_import_file, "odoo_config", config):
            self.assertEqual(file_model._server_time_limit(), 120)
            self.assertEqual(file_model.with_context(ai_import_direct=False)._server_time_limit(), 900)
            timeout, attempts, delay, _deadline = file_model._call_limits(file_model._ai_import_params(), 3)
        self.assertLessEqual(timeout * attempts + delay * (attempts - 1), 120 * 0.6)
