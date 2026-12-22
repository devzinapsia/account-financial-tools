In the customers and vendors ledgers (**Accounting ‣ Customers ‣ Customers
Ledger** / **Accounting ‣ Vendors ‣ Vendors Ledger**, and any list that uses
the same "payment items" view) each row is the receivable or payable line of
a document. The analytic distribution, however, lives on the document's
product/expense lines, so the ledger cannot show which project or cost
center a pending balance belongs to.

This module copies that information to the receivable/payable line:

* **Projects**: the analytic accounts of the project plan (the one set as
  ``analytic.project_plan``, "Project" by default) used on the document.
* **Other analytics**: the analytic accounts of every other plan (for
  example cost centers).
* **Income/expense accounts**: the income and expense accounts used on the
  document, largest amount first (``5.1.1.01.010 Fuel | 5.1.1.01.020
  Tolls``), as a hint of what the document is about. It does not depend on
  the analytic distribution.

When a document uses a single account of a plan only its code and name are
shown (``125 Tower``). When it is split, every account is shown with its
share of that plan, weighted by the line amounts
(``125 Tower (75%) | 101 Airport (25%)``). Each plan adds up to 100% on its
own.

The columns are stored and updated automatically when the analytic
distribution or the accounts of a document change, even on posted documents.
Payments, opening balances and any document without analytic distribution
(or without income/expense lines, for the accounts column) stay empty. The
real analytic distribution, analytic items and reports are not changed.

This version of the module is for Odoo 20.0.
