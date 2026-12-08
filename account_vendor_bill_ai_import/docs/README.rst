Knowledge guide
===============

``instructivo_importacion_facturas_ia_knowledge.zip`` is the user guide of this
module (in Spanish) as Knowledge articles. Import it with Zinapsia's
``knowledge_transfer`` module (https://github.com/devzinapsia/knowledge):
*Knowledge > Transfer > Import*. The articles are created in your private
section, under *Artículos importados Zinapsia*; move them to the workspace
and share them.

To change the guide, edit ``knowledge_guide_content.py`` and rebuild the ZIP
with ``build_knowledge_guide.py`` (instructions at the top of that file). The
build exports the articles with ``knowledge_transfer`` itself and imports the
ZIP back to check it before writing it.

This folder is documentation only: Odoo does not load it.
