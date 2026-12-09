{
    "name": "Importación de facturas de proveedor con IA - órdenes de compra",
    "summary": "Vincula las facturas importadas con IA a la orden de compra del proveedor que coincide en artículos y cantidades",
    "version": "19.0.1.0.0",
    "author": "Zinapsia",
    "website": "https://www.zinapsia.com",
    "license": "AGPL-3",
    "category": "Accounting/Accounting",
    "depends": [
        "account_vendor_bill_ai_import",
        "purchase",
    ],
    "data": [
        "views/res_config_settings_views.xml",
    ],
    "auto_install": True,
    "installable": True,
}
