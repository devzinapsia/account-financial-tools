{
    "name": "Analíticas en mayores",
    "version": "19.0.1.0.0",
    "summary": "Muestra en los mayores de clientes y proveedores el proyecto y "
    "la analítica de cada comprobante, con su porcentaje.",
    "author": "Zinapsia",
    "website": "https://www.zinapsia.com",
    "license": "AGPL-3",
    "category": "Accounting/Accounting",
    "depends": ["account"],
    "data": [
        "views/account_move_line_views.xml",
    ],
    "pre_init_hook": "pre_init_hook",
    "post_init_hook": "post_init_hook",
    "installable": True,
    "application": False,
    "auto_install": False,
}
