from odoo.exceptions import AccessError
from odoo.tests import TransactionCase, new_test_user, tagged

VIEWS = (
    ("account.vendor.bill.authorization.policy", ("form", "list", "search")),
    ("account.vendor.bill.authorization.reject.wizard", ("form",)),
    ("account.move", ("form", "list", "search")),
)


@tagged("post_install", "-at_install")
class TestOdoo20(TransactionCase):
    def test_views_load(self):
        for model, view_types in VIEWS:
            for view_type in view_types:
                self.assertTrue(self.env[model].get_view(view_type=view_type)["arch"])

    def test_access_rights(self):
        policy = self.env["account.vendor.bill.authorization.policy"].create({"name": "Policy"})
        billing = new_test_user(self.env, login="ba20_billing", groups="account.group_account_invoice")
        manager = new_test_user(self.env, login="ba20_manager", groups="account.group_account_manager")
        employee = new_test_user(self.env, login="ba20_employee", groups="base.group_user")
        self.assertEqual(policy.with_user(billing).name, "Policy")
        with self.assertRaises(AccessError):
            policy.with_user(billing).write({"name": "Changed"})
        with self.assertRaises(AccessError):
            policy.with_user(employee).read(["name"])
        policy.with_user(manager).write({"name": "Changed"})
        policy.with_user(manager).unlink()
