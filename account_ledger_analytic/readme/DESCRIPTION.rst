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

When a document uses a single account of a plan only its code and name are
shown (``125 Tower``). When it is split, every account is shown with its
share of that plan, weighted by the line amounts
(``125 Tower (75%) | 101 Airport (25%)``). Each plan adds up to 100% on its
own.

Both columns are stored and updated automatically when the analytic
distribution of a document changes, even on posted documents. Payments,
opening balances and any document without analytic distribution stay empty.
The real analytic distribution, analytic items and reports are not changed.
