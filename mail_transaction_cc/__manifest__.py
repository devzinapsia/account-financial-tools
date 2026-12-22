{
    "name": "Correos en copia en transacciones",
    "version": "20.0.1.4.0",
    "summary": "Agrega direcciones internas en copia visible (Cc) y oculta (Cco) "
    "a los correos de facturas, recibos, órdenes de pago, ventas y compras.",
    "author": "Zinapsia",
    "website": "https://www.zinapsia.com",
    "license": "AGPL-3",
    "category": "Accounting/Accounting",
    "depends": ["account", "mail"],
    "data": [
        "data/mail_transaction_cc_type_data.xml",
        "views/mail_transaction_cc_rule_views.xml",
        "views/mail_wizard_views.xml",
        "security/ir.access.csv",
    ],
    "assets": {
        "web.assets_backend": [
            "mail_transaction_cc/static/src/copies_input/copies_input.js",
            "mail_transaction_cc/static/src/copies_input/copies_input.xml",
            "mail_transaction_cc/static/src/composer/composer_transaction_cc.js",
            "mail_transaction_cc/static/src/composer/composer_transaction_cc.xml",
        ],
    },
    "installable": True,
    "application": False,
    "auto_install": False,
}
