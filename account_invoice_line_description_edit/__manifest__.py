{
    "name": "Edición de descripciones en facturas emitidas",
    "version": "19.0.1.0.1",
    "summary": "Permite corregir o completar las descripciones de las líneas "
    "de facturas y notas de crédito de clientes ya validadas, sin tocar "
    "importes ni artículos.",
    "author": "Zinapsia",
    "website": "https://www.zinapsia.com",
    "license": "AGPL-3",
    "category": "Accounting/Accounting",
    "depends": ["account"],
    "data": [
        "security/ir.model.access.csv",
        "wizard/account_move_description_edit_views.xml",
        "views/account_move_views.xml",
    ],
    "installable": True,
    "application": False,
    "auto_install": False,
}
