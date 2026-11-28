from unittest.mock import patch

from odoo.tests import TransactionCase, tagged


@tagged("post_install", "-at_install")
class TestArcaStatusMonitorPos(TransactionCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.config = cls.env["pos.config"].search([], limit=1)

    def test_pos_users_see_the_indicator(self):
        self.assertIn(
            "point_of_sale.group_pos_user",
            self.env["arca.service.status"]._get_status_group_xmlids(),
        )

    def test_session_data_carries_the_status(self):
        if not self.config:
            self.skipTest("No point of sale in this database")
        records = self.env["pos.config"]._load_pos_data_read(self.config, self.config)
        self.assertIn("_arca_status", records[0])
        self.assertIn("visible", records[0]["_arca_status"])
        self.assertIn("_arca_invoice_service", records[0])
        self.assertIn("_arca_has_invoice_contingency", records[0])

    def test_session_data_never_breaks(self):
        """A failure while computing the status must not prevent the POS
        from opening."""
        if not self.config:
            self.skipTest("No point of sale in this database")
        with patch.object(
            type(self.env["arca.service.status"]), "get_ui_status", side_effect=RuntimeError("boom")
        ):
            records = self.env["pos.config"]._load_pos_data_read(self.config, self.config)
        self.assertEqual(records[0]["_arca_status"], {"visible": False})
