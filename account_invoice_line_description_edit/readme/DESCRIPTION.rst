Once a customer invoice is posted, Odoo locks its whole lines table: to fix a
typo or add a purchase order number to a line description, the invoice has to
be reset to draft or cancelled with a credit note and issued again.

This module adds an **Edit descriptions** button on posted customer invoices,
credit notes and receipts. It opens a window with the document lines
(products, sections and notes) where only the description can be changed.
On lines with a product, the product name always stays at the start of the
label, as in the invoice form: only the additional description below it is
edited.
Amounts, products, quantities, taxes and the accounting entry stay exactly as
they are, the same way the document reference can be edited on a posted
document.

Each change is logged in the chatter with the previous and the new text, the
analytic items of the line take the new description, and the stored invoice
PDF is detached (kept as an attachment) so the next send or download
generates it again with the new descriptions.
