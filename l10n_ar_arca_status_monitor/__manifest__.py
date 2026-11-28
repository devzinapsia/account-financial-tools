{
    "name": "Estado servidores ARCA",
    "version": "19.0.1.0.0",
    "summary": "Muestra en Odoo el estado de los servidores de ARCA para que "
    "el usuario sepa cuándo una factura no se valida por un problema de ARCA.",
    "author": "Zinapsia",
    "website": "https://www.zinapsia.com",
    "license": "AGPL-3",
    "category": "Accounting/Localizations/EDI",
    "depends": ["l10n_ar_edi", "sale"],
    "data": [
        "security/ir.model.access.csv",
        "data/ir_config_parameter_data.xml",
        "data/ir_cron_data.xml",
        "views/arca_service_status_views.xml",
        "views/arca_service_incident_views.xml",
        "views/account_move_views.xml",
        "views/res_config_settings_views.xml",
        "wizard/sale_make_invoice_advance_views.xml",
        "views/menus.xml",
    ],
    "assets": {
        "web.assets_backend": [
            "l10n_ar_arca_status_monitor/static/src/components/**/*",
            "l10n_ar_arca_status_monitor/static/src/systray/**/*",
        ],
    },
    "installable": True,
    "application": False,
    "auto_install": False,
}
