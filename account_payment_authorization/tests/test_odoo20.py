import importlib.util

from odoo.exceptions import AccessError
from odoo.tests import TransactionCase, new_test_user, tagged
from odoo.tools.misc import file_path
from odoo.tools.safe_eval import safe_eval

VIEWS = (
    ("account.payment.authorization.scheme", ("form", "list", "search")),
    ("account.payment.authorization.reject.wizard", ("form",)),
    ("account.payment", ("form", "list", "search")),
)


@tagged("post_install", "-at_install")
class TestOdoo20(TransactionCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.scheme_model = cls.env["account.payment.authorization.scheme"]
        path = file_path("account_payment_authorization/migrations/20.0.1.0.19/post-migrate.py")
        spec = importlib.util.spec_from_file_location("payment_authorization_post_migrate", path)
        cls.migration = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(cls.migration)

    def _migrated(self, domain, version="19.0.1.0.19"):
        scheme = self.scheme_model.create({"name": "Client policy", "domain": domain, "active": False})
        self.env.flush_all()
        self.migration.migrate(self.env.cr, version)
        self.env.invalidate_all()
        return scheme.domain

    def test_views_load(self):
        for model, view_types in VIEWS:
            for view_type in view_types:
                self.assertTrue(self.env[model].get_view(view_type=view_type)["arch"])

    def test_access_rights(self):
        scheme = self.scheme_model.create({"name": "Policy"})
        billing = new_test_user(self.env, login="pa20_billing", groups="account.group_account_invoice")
        manager = new_test_user(self.env, login="pa20_manager", groups="account.group_account_manager")
        employee = new_test_user(self.env, login="pa20_employee", groups="base.group_user")
        self.assertEqual(scheme.with_user(billing).name, "Policy")
        with self.assertRaises(AccessError):
            scheme.with_user(billing).write({"name": "Changed"})
        with self.assertRaises(AccessError):
            scheme.with_user(employee).read(["name"])
        scheme.with_user(manager).write({"name": "Changed"})
        scheme.with_user(manager).unlink()

    def test_migration_renames_payment_statuses(self):
        domain = self._migrated(
            "['|', ('state', 'in', ['draft', 'in_process']), ('state', '=', 'paid'), ('amount', '>', 100)]"
        )
        self.assertEqual(
            safe_eval(domain),
            ["|", ("state", "in", ["draft", "paid"]), ("state", "=", "reconciled"), ("amount", ">", 100)],
        )

    def test_migration_leaves_other_conditions_alone(self):
        domain = "[('invoice_ids.state', '=', 'paid'), ('is_pending_confirmation', '=', True)]"
        self.assertEqual(self._migrated(domain), domain)
        with self.assertLogs(self.migration._logger, "WARNING"):
            self.assertEqual(self._migrated("not a domain ("), "not a domain (")

    def test_migration_does_not_run_twice(self):
        domain = "[('state', '=', 'paid')]"
        self.assertEqual(self._migrated(domain, version="20.0.1.0.18"), domain)
