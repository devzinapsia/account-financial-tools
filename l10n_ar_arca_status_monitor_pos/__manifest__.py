{
    "name": "Estado servidores ARCA - Punto de Venta",
    "version": "19.0.1.0.0",
    "summary": "Muestra el estado de los servidores de ARCA en el Punto de Venta "
    "y avisa en la pantalla de pago cuando ARCA no responde.",
    "author": "Zinapsia",
    "website": "https://www.zinapsia.com",
    "license": "AGPL-3",
    "category": "Accounting/Localizations/Point of Sale",
    "depends": ["l10n_ar_arca_status_monitor", "point_of_sale"],
    "data": [
        "security/ir.model.access.csv",
    ],
    "assets": {
        "point_of_sale._assets_pos": [
            "l10n_ar_arca_status_monitor/static/src/components/**/*",
            "l10n_ar_arca_status_monitor_pos/static/src/**/*",
        ],
    },
    "installable": True,
    "application": False,
    "auto_install": False,
}
