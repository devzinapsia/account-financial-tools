from odoo.tests import new_test_user, tagged

from .common import AiImportCommon, pdf_bytes


@tagged("post_install", "-at_install")
class TestAiImportReports(AiImportCommon):
    def _run_files(self, answers):
        self.answers.update(answers)
        batch = self.make_batch([("%s.pdf" % tag, pdf_bytes(tag)) for tag in answers])
        self.run_cron()
        return {file.name[:-4]: file for file in batch.file_ids}

    def test_results_fields_in_confirm_mode(self):
        self.company.ai_import_bill_state = "post"
        flagged = self.invoice_data(number="00000501")
        flagged["references"]["purchase_order_refs"] = ["OC-1"]
        files = self._run_files({"clean": self.invoice_data(number="00000500"), "flagged": flagged})
        clean, flagged = files["clean"], files["flagged"]

        self.assertTrue(clean.auto_posted, clean.warning_message)
        self.assertEqual(clean.review_count, 0)
        self.assertEqual(clean.move_state, "posted")
        self.assertEqual(clean.partner_id, self.vendor)

        self.assertFalse(flagged.auto_posted)
        self.assertEqual(flagged.review_count, len(self.review_items(flagged)))
        self.assertGreaterEqual(flagged.review_count, 1)
        self.assertEqual(flagged.move_state, "draft")

        groups = dict(
            self.env["account.ai.import.file"]._read_group(
                [("id", "in", (clean | flagged).ids)], ["auto_posted"], ["__count"]
            )
        )
        self.assertEqual(groups, {True: 1, False: 1})

    def test_bill_status_follows_the_bill(self):
        file = self._run_files({"later": self.invoice_data(number="00000502")})["later"]
        self.assertEqual(file.move_state, "draft")
        file.move_id.action_post()
        self.assertEqual(file.move_state, "posted", "stored and kept in step with the bill")
        self.assertFalse(file.auto_posted, "confirmed by a person, not by the import")

    def test_call_duration_is_averaged(self):
        Log = self.env["account.ai.import.log"].sudo()
        logs = Log.create([{"company_id": self.company.id, "duration": seconds} for seconds in (2.0, 4.0)])
        [(duration,)] = Log._read_group([("id", "in", logs.ids)], [], ["duration:avg"])
        self.assertEqual(duration, 3.0)
        self.assertEqual(Log._fields["duration"].aggregator, "avg", "pivot and graph show seconds per call")

    def test_report_views_load(self):
        for model in ("account.ai.import.file", "account.ai.import.log"):
            views = self.env[model].with_user(self.ai_manager).get_views([(False, "pivot"), (False, "graph")])
            self.assertEqual(set(views["views"]), {"pivot", "graph"})
        action = self.env.ref("account_vendor_bill_ai_import.action_ai_import_results")
        self.assertEqual(action.view_mode, "graph,pivot,list,form")
        menu = self.env.ref("account_vendor_bill_ai_import.menu_ai_import_results")
        self.assertEqual(menu.parent_id, self.env.ref("account.account_reports_management_menu"))

    def test_import_button_on_the_vendor_bill_list(self):
        view = self.env.ref("account.view_in_invoice_bill_tree")
        arch = self.env["account.move"].with_user(self.ai_user).get_view(view.id, "list")["arch"]
        self.assertIn("Import with AI", arch)
        accountant = new_test_user(
            self.env,
            login="plain_accountant",
            groups="account.group_account_invoice",
            company_id=self.company.id,
            company_ids=[(6, 0, self.company.ids)],
        )
        arch = self.env["account.move"].with_user(accountant).get_view(view.id, "list")["arch"]
        self.assertNotIn("Import with AI", arch, "only importers see the button")
