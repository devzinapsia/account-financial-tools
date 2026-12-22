# Rebuild instructivo_importacion_facturas_ia_knowledge.zip from knowledge_guide_content.py.
#
# Run it in `odoo-bin shell` on a scratch database with the Enterprise ``knowledge``
# module and Zinapsia's ``knowledge_transfer`` (devzinapsia/knowledge) installed, and
# with this repository in the addons path:
#
#   odoo-bin shell -d <scratch_db> --addons-path=...,<this repo>,<devzinapsia/knowledge> \
#       < account_vendor_bill_ai_import/docs/build_knowledge_guide.py
#
# It creates the articles, exports them with knowledge_transfer, imports the ZIP back
# to check it, prints the result and rolls everything back: the database is unchanged.
import importlib.util
import io
import os
import zipfile

from odoo.modules.module import get_module_path
from odoo.tools import BinaryBytes

DOCS = os.path.join(get_module_path("account_vendor_bill_ai_import"), "docs")
OUTPUT = os.path.join(DOCS, "instructivo_importacion_facturas_ia_knowledge.zip")

spec = importlib.util.spec_from_file_location("knowledge_guide_content", os.path.join(DOCS, "knowledge_guide_content.py"))
content = importlib.util.module_from_spec(spec)
spec.loader.exec_module(content)

try:
    Article = env["knowledge.article"].with_context(lang="es_AR")  # noqa: F821 (odoo shell)
    root = None
    created = []
    for sequence, (icon, title, body) in enumerate(content.ARTICLES):
        article = Article.article_create(title=title, parent_id=root.id if root else False, is_private=True)
        article.write({"icon": icon, "body": body, "sequence": sequence})
        created.append(article)
        root = root or article

    exporter = env["knowledge.transfer.export.wizard"].create({"article_ids": [(6, 0, [root.id])]})  # noqa: F821
    exporter.action_export()
    data = exporter.zip_file.content
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        print("ZIP entries:", archive.namelist())

    importer = env["knowledge.transfer.import.wizard"].create(  # noqa: F821
        {"zip_file": BinaryBytes(data), "zip_filename": os.path.basename(OUTPUT)}
    )
    importer.action_import()
    imported = importer.container_id.child_ids
    print("Imported articles: %s, warnings: %r" % (importer.article_count, importer.report))
    if importer.article_count != len(created) or importer.report:
        raise RuntimeError("The ZIP did not import cleanly; it was not written.")
    for child in imported.child_ids.sorted("sequence"):
        print("  ", child.icon, child.name)

    with open(OUTPUT, "wb") as handle:
        handle.write(data)
    print("Written:", OUTPUT)
finally:
    env.cr.rollback()  # noqa: F821
