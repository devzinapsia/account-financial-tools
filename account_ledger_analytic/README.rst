=====================
Analíticas en mayores
=====================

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

**Table of contents**

.. contents::
   :local:

Configuration
=============

No configuration is needed. The analytic columns and search options are
visible to users with **Analytic Accounting** enabled (**Accounting ‣
Configuration ‣ Settings ‣ Analytics**); the income/expense accounts column
and its search are visible to every accounting user.

The project plan is the one Odoo already uses for projects (system parameter
``analytic.project_plan``). Every other root plan is shown under **Other
analytics**.

When the module is installed, the columns are filled for every existing
receivable and payable line.

Usage
=====

**See the project and analytic of each pending document**

Open the customers or vendors ledger and enable the **Projects**, **Other
analytics** and **Income/expense accounts** columns from the optional-columns
selector (the icon at the top-right of the list). They are hidden by default.

**Search by project or analytic account**

Type in the search bar and choose **Search Document project for: ...** or
**Search Document analytic account for: ...**. The search uses the real
analytic accounts of each plan, so a cost center never matches a project
search, even if they share a name or a code.

To find the documents of a concept, choose **Search Document income/expense
account for: ...** and type the account code or name.

**Limitations**

* The columns are text: they can be searched and exported, but not used to
  group the list or in the pivot view.
* The pending balance is shown in full for each document; it is not split
  between projects according to the percentages.

Bug Tracker
===========

Bugs are tracked on
`GitHub Issues <https://github.com/devzinapsia/account-financial-tools/issues>`_.
In case of trouble, please check there if your issue has already been
reported.

Credits
=======

Authors
-------

* Zinapsia

Maintainers
-----------

This module is maintained by Zinapsia.

This module is part of the
`account-financial-tools <https://github.com/devzinapsia/account-financial-tools>`_
project.
