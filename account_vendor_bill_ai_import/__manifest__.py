{
    "name": "Importación de facturas de proveedor con IA",
    "version": "19.0.1.0.0",
    "summary": "Lee facturas de proveedor en PDF o imagen con inteligencia artificial "
    "(Claude, OpenAI o Gemini) y crea las facturas en borrador, en lotes.",
    "author": "Zinapsia",
    "website": "https://www.zinapsia.com",
    "license": "AGPL-3",
    "category": "Accounting/Accounting",
    "depends": [
        "l10n_ar_edi",
        "mail",
    ],
    "external_dependencies": {
        "python": ["requests"],
    },
    "data": [
        "security/security.xml",
        "security/ir.model.access.csv",
        "data/ir_sequence_data.xml",
        "data/ir_cron_data.xml",
        "views/ai_import_batch_views.xml",
        "views/ai_import_file_views.xml",
        "views/ai_import_log_views.xml",
        "views/account_move_views.xml",
        "views/res_config_settings_views.xml",
        "wizard/ai_import_wizard_views.xml",
        "views/menus.xml",
    ],
    "installable": True,
    "application": False,
    "auto_install": False,
}
