===========================================
Importación de facturas de proveedor con IA
===========================================

Reads vendor invoices (PDF, JPG or PNG, one by one or inside ZIP files) with
an AI service (Anthropic Claude, OpenAI or Google Gemini) and creates the
vendor bills as drafts: right away for up to 3 files, in background batches
for larger uploads.

**Data sent to a third party**: every invoice file imported with this module
is sent to the AI provider configured in the settings, through its API.
Check the provider's data use terms before enabling it. On the free tier of
Gemini, Google uses the content sent to improve its products: use a paid key
for client invoices.

What the module does in this version:

* An **Import with AI** wizard: choose the purchase journal and the files.
  ZIP files are expanded safely (limits on entries and real uncompressed
  size, no ``..`` paths, no nested or encrypted ZIP files); files that are
  not PDF, JPG or PNG are ignored and reported. The type is detected by
  content, not by name.
* Before starting, the wizard shows the files, pages and estimated time,
  and splits uploads larger than the maximum batch size. No cost is
  calculated: the module records the tokens each call used, and the cost is
  the one on the provider's invoice.
* **Batches** (with chatter) are processed by a scheduled action: files are
  claimed with database locks, the AI calls run in parallel threads (network
  only) and every file is saved as soon as it is processed, so an interrupted
  run resumes where it stopped. Rate limits and temporary errors are retried
  with growing waits; an invalid key or exhausted credit pauses the batch.
  Batches can be paused, resumed, cancelled and their failed files retried.
* Each invoice is created **as the user who requested the batch**, in the
  batch company, with the original file attached:

  * **Vendor**: found by CUIT (normalized, valid check digit), else by its
    normalized company name; an ambiguous match is never assigned. A new
    vendor is created first (CUIT, AFIP responsibility, address), before the
    bill, and completed with the ARCA tax registry when the
    *account_vendor_bill_ai_import_adhoc* bridge is installed. Creating it
    needs the user's *Contact creation* right.
  * **Header**: document type, point of sale and number, invoice and
    accounting date, due date, currency (with the exchange rate printed on
    the invoice, or Odoo's rate of that date with a warning), CAE / CAEA /
    CAI and their due date, service dates.
  * **Lines** with description, quantity, price and discount, each with its
    VAT tax (the discount only from a discount column of the lines; a
    discount named in a description or printed as a row of its own is loaded
    as a line with a negative amount): by rate or treatment (exempt, untaxed), or "VAT not applicable"
    when the document type requires it (B and C invoices, or a document type
    of the company for foreign invoices). On such a document type, a VAT
    printed apart from the lines is added to the line amounts when lines plus
    VAT are the invoice total, as it cannot be credited. When quantity times
    unit price does not give the printed subtotal of a line (a fuel ticket
    prints the price with taxes; some invoices round the subtotal), the
    printed subtotal is loaded if the subtotals, and not quantity times
    price, add up to the invoice totals (one unit at the subtotal when the
    price cannot be rounded to give it).
  * **One line per VAT rate** when the invoice prints several VAT rates with
    the taxed amount of each but its lines (and discounts) carry no rate, as
    on telephone bills: the bill gets one line per rate with that taxed
    amount (plus the untaxed and exempt amounts), named as on the previous
    bill of the same service with that rate. Lines that carry their own
    rate are always kept.
  * **Perceptions and other taxes** (VAT, gross income by province, profits,
    municipal, internal) are added to every line of the bill and their amount
    set in the tax summary, as printed on the invoice. The tax the vendor
    used on previous bills of the same service, else on any previous bill,
    is preferred. The province of a gross income perception is read from its
    name or Convenio Multilateral code ("CF", "Capital Federal" and "AGIP" are
    the city of Buenos Aires), each with the amount printed for it. A VAT computed within the amount tolerance
    is set to the printed amount.
  * **Learned from the vendor's previous bills** (its last 300 posted lines
    dated up to the invoice date: an invoice loaded late does not learn from
    the bills after it), always noted in the chatter. A vendor may bill several services every
    month (e.g. telephone and internet), each loaded its own way: the AI
    reads the identifiers of the customer or service printed on the invoice
    (customer number, account, contract, supply point, line) and the bills
    that share the most of them with the invoice are its **series**. They
    are looked up in the AI answer kept for bills imported before, else in
    the text of the PDF attached to the vendor's last 24 bills. When a series
    is found, everything below is learned from it only, and its account
    comes before Odoo's prediction, which mixes all the vendor's services.
    Identifiers shared by every bill (e.g. only the customer number) do not
    make a series when the vendor's bills are loaded in different ways: a
    new service then learns as before;

    * the **product**, by the vendor's product code on the product (its
      vendors tab), or by an identical description on a previous line.
      Products are never created; otherwise the line keeps only its
      description;
    * the **account** of lines without product: the vendor's default expense
      account when *Partner Financial Defaults* is installed (see below), else
      Odoo's own prediction (with
      the Accounting app), else the account of a similar previous line
      (normalized description), else the only account the vendor was ever
      billed on, else the journal's default account, which requires review.
      A prediction is only used when one account is clearly the best. For a
      vendor without previous bills, the line can only be compared with
      the account names: that suggestion also requires review;
    * the VAT of a line whose rate could not be read, from a similar line;
    * the **document type** when the invoice prints no ARCA code (e.g. a
      foreign invoice): the one the vendor's previous bills of that kind were
      loaded with, for information when they all used it, else the most used
      one, to review;
    * the **payment term** and **fiscal position** of the last bill, when the
      invoice shows no due date and the vendor has none of its own;
    * the **analytic distribution**, and the **vehicle** or **project** when
      those fields exist in the database, as most previous bills had them on
      the lines with the same product, description or account (no analytic
      counts too; on a tie, the most recent bill). The analytic is noted for
      information, or requires review when the company setting asks for it;
      a vehicle or project always requires review (values archived or that
      the user cannot see are not suggested).

  * **Vendor defaults**, with the ``account_vendor_bill_ai_import_partner_defaults``
    bridge (installed automatically with *Partner Financial Defaults*): the
    vendor's default expense account, purchase taxes and purchase journal come
    before what is learned from previous bills.
  * **Purchase orders**, with the ``account_vendor_bill_ai_import_purchase``
    bridge (installed automatically with Purchase): the bill is linked to the
    only confirmed order of the vendor whose pending quantities match all its
    lines.

* The chatter of each bill starts with a message saying it was created by
  this import (batch, file, provider and model), followed by a *Check before
  confirming* message with every warning, sorted by severity.
* **Imported bills** setting: leave every bill in draft, or confirm the bills
  where nothing requires review. A bill that fails to confirm stays in draft
  with the reason in its chatter.
* **Duplicates**: a file already imported, or already attached to a vendor
  bill, is not sent to the AI again; an invoice with the same vendor, type
  and number is not created twice. In both cases the file is marked
  *Already existed* and linked to the existing bill. When every uploaded
  file already exists, the wizard says so and there is nothing to import.
* Files that are not invoices, or that contain several invoices, are marked
  with the reason and nothing is created.
* At the end of a batch the user gets a notification and the batch chatter
  shows a summary per file. Every AI call is logged (provider, model,
  tokens, duration and result) without keys or document content, and
  the AI answer is kept on each file to rebuild the bill without paying a
  new call.

Warning severities
~~~~~~~~~~~~~~~~~~

**Requires review** (the bill is never confirmed automatically): vendor not
found, ambiguous, matched by name or created from the invoice data only;
document type not available or not determined, or taken as the most used of
several on the vendor's previous bills; unexpected number format;
document not identified as an invoice or credit note; a tax that could not be
loaded or whose amount could not be set; a VAT far from the printed amount;
bill total different from the invoice total; lines plus taxes not adding up
on the invoice itself; receiver CUIT different from the company; vendor CUIT
invalid; invoice date missing or in the future; malformed CAE; low AI
confidence; line without amount or no lines read; inactive currency; foreign
currency without an exchange rate on the invoice; VAT included in the prices
of an invoice that discriminates VAT; no account learned (journal default
used), or an account Odoo suggested only from the account names because the
vendor has no previous bills; VAT taken from a previous line; vehicle or project suggested, or analytic
when the company setting asks for it,
from previous bills; purchase order printed or pending but not linked (none
or several matching, or the user cannot see orders), or linked with lines
matched only by description or to another order than the one printed; the confirmation itself failing.

**For your information** (does not block the confirmation): vendor created
and completed with the ARCA tax registry; exchange rate taken from the
invoice; taxes included in the prices of B and C invoices; notes from the
AI, written in the language of the user who imports (the values read from
the invoice stay as printed); references to other documents (delivery notes, the original invoice of a
credit note); product identified; the vendor's default expense account,
default VAT or default purchase journal used; account predicted by Odoo or
learned from previous bills; analytic learned from previous bills; previous bills of the same service used; one
line per VAT rate loaded instead of the printed lines; document type taken
from the vendor's previous bills; printed line subtotals loaded instead of
quantity times price; VAT added to the lines of a document type without VAT; payment term or fiscal position taken from the last bill;
bill linked to a purchase order by product or vendor code.

Known limitations
~~~~~~~~~~~~~~~~~

* A bill is linked to a purchase order only when all its lines match one
  order; partial matches are left to the user. Credit notes are not linked to
  the original invoice nor to purchase orders.
* The journal chosen in the wizard is used, unless the vendor has its own
  default purchase journal (with *Partner Financial Defaults*).
* One invoice per file: a PDF with several invoices is not split.
* The series of a service needs identifiers printed on the invoice and
  previous bills whose identifiers can be read: imported with this module,
  or with a PDF that has text (a scanned image without text is not read).
  The PDF text comes from Odoo's attachment index when it is installed,
  else from the first 3 pages of the file.

Batch APIs: evaluated, not used
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~

The three providers offer a batch API at 50% of the standard price (as of
December 2026):

* Anthropic Message Batches: up to 100,000 requests or 256 MB per batch; most
  batches finish within an hour, at most 24 hours; results kept 29 days.
* OpenAI Batch API: up to 50,000 requests and a 200 MB input file per batch;
  24-hour completion window; result files kept 30 days by default.
* Gemini batch mode: 24-hour target, usually much quicker; up to 20 MB of
  requests inline, larger jobs through an uploaded file of up to 2 GB.

With the prices of the provider comparison script (Claude Haiku: about US$ 2.10 for 800 invoices),
the batch API would save about US$ 1 per 800 invoices, while bills could
take up to a day to appear and each provider needs its own submit, poll and
download flow. The module therefore uses standard calls in parallel. Worth
revisiting if the volume grows by orders of magnitude or a much more
expensive model is chosen.

The invoice content is treated as untrusted data: the AI receives no tools
and no access to Odoo, the instructions ask it to ignore any instruction
written inside the document, and every answer is validated against a
versioned JSON schema before it is used. Claude gets the schema in the
prompt: its structured output turns the schema into a grammar, and the
invoice schema is over that grammar's size limit.

This version of the module is for Odoo 20.0.

**Table of contents**

.. contents::
   :local:

Configuration
=============

#. Give the users who import vendor bills the *AI vendor bill import / User*
   access (they also need permission to create vendor bills). The
   *Administrator* level sees every batch of the company, the AI call log
   and the settings.
#. Go to *Accounting ‣ Configuration ‣ Settings*, section
   *AI vendor bill import* (visible to administrators of this module):

   * **AI provider**: Anthropic (Claude), OpenAI or Google Gemini, and the
     model to use. The invoice files are sent to this provider.
   * **API key**: type it in the *New ... API key* field and save. The key is
     never shown again; the settings only say that a key is saved, and
     *Remove key* deletes it.
   * With Gemini, a warning reminds that on the free tier Google uses the
     content sent to improve its products: use a paid key for client
     invoices.
   * **Imported bills**: *Leave in draft* (default) or *Confirm when nothing
     requires review*, and the **amount tolerance** accepted between the
     bill and the printed invoice (total and VAT, default 1.00). **Review the
     analytic learned from previous bills** (off by default): when set, a bill
     whose analytic comes from the vendor's previous bills requires review;
     otherwise it is only noted for information.
   * **Batch limits**: maximum files per batch, maximum file size and pages,
     files per scheduled run and parallel AI calls.

API key encryption: the keys are stored encrypted in the database. The
encryption secret is, in this order:

* the ``ai_import_encryption_key`` option of the Odoo configuration file, or
  the ``ODOO_AI_IMPORT_ENCRYPTION_KEY`` environment variable: recommended
  where the server can be configured, because then a database backup alone
  does not reveal the keys;
* otherwise the database secret (``database.secret``), for example on
  odoo.sh. The keys are then not readable from the column, exports or SQL
  queries, but a full database backup contains what is needed to decrypt
  them.

If the secret changes (a copied database, a new server option), the saved
keys can no longer be read and the import asks to type them again.

When a database is neutralized (for example an odoo.sh staging build made
from production), the API keys are deleted and the running batches are
paused, so the copy never calls the AI with the production keys.

Before changing the batch limits, measure them with the pivot and graph of
the *AI call log*: duration per call, errors and rate limits by provider and
model.

Technical parameters (*Settings ‣ Technical ‣ System parameters*, all
optional):

* ``account_vendor_bill_ai_import.cron_time_budget``: seconds of work per
  scheduled run before it yields and is rescheduled (default 300).
* ``account_vendor_bill_ai_import.request_timeout``: seconds per AI call
  (default 180).
* ``account_vendor_bill_ai_import.max_attempts``: attempts per file on rate
  limits and temporary errors (default 4).
* ``account_vendor_bill_ai_import.stale_minutes``: minutes after which a file
  left in process by an interrupted run is queued again (default 20).
* ``account_vendor_bill_ai_import.apply_seconds``: seconds reserved per file
  to build its bill (tax registry lookup, confirmation) when the scheduled
  run plans its time (default 10).
* ``account_vendor_bill_ai_import.direct_max_files``: uploads with up to this
  many files to read are read right away instead of queued (default 3, 0 to
  always queue). Their AI calls must fit in the web request time limit
  (``limit_time_real``).
* ``account_vendor_bill_ai_import.zip_max_total_mb``: maximum uncompressed
  size of a ZIP file (default 1024).

To complete new vendors with the ARCA tax registry, install
``account_vendor_bill_ai_import_adhoc`` (it installs itself when ADHOC's
``l10n_ar_edi_ux`` is present) and configure an ARCA certificate. Users who
import bills need the *Contact creation* right for new vendors to be created.

To link imported bills to purchase orders, install *Purchase*: the
``account_vendor_bill_ai_import_purchase`` bridge installs itself and adds the
purchase order quantity tolerance to the settings.

For better product identification, set the vendor's product codes on the
products (*Purchase* tab, vendors). With the *Accounting* app, Odoo's own
account prediction is used first.

Usage
=====

#. Go to *Accounting ‣ Vendors ‣ Import with AI*, or click **Import with AI**
   on the vendor bills list.
#. Choose the purchase journal and add the files: PDF, JPG, PNG or ZIP files
   containing them. Click **Next**.
#. Check the list (files to read, already imported and ignored, with the
   reason), the pages and the estimated time. Click **Start import**. If
   every file already exists, the wizard says so and there is nothing to
   import.
#. Up to 3 files to read (technical parameter ``direct_max_files``) are read
   right away, with an estimated progress bar in the wizard while they are
   read: a notification shows the result (bills created, invoices that
   already existed, errors) and the bill opens, or the batch when there are
   several files. Larger uploads are processed in the background: the batch
   opens with the progress, the result of each file and its vendor bill, and
   you get a notification with the summary when it ends.
#. Open each draft vendor bill, read the *Check before confirming* message in
   its chatter (items that require review first), fix what is listed and
   confirm it. In *Confirm when nothing requires review* mode, the bills
   without such items are already confirmed.
   The message also lists the references printed on the document (delivery
   notes, the original invoice of a credit note), to link them by hand if
   needed. Purchase orders are linked by the purchase bridge, when installed.

From the batch:

* **Pause** / **Resume** stop and restart the processing of the pending
  files; **Cancel** stops the batch for good.
* **Retry failed files** queues again the files in error.
* On a file in error that has a saved AI answer, **Reprocess saved answer**
  builds the bill again without a new AI call.

The bills created by this import can be found with the *Imported with AI*
filter of the vendor bills list.

Reports:

* *Accounting ‣ Reporting ‣ AI import results*: graph and pivot of the
  imported files by month, status, vendor, bill status, user and AI
  provider, with the items to review, the bills confirmed automatically
  (filter *Confirmed automatically*). A duplicate file points
  to the bill that already existed, so its vendor and bill status are that
  bill's; the *Bill posted* filter counts only the files that created their
  bill.
* *Accounting ‣ Vendors ‣ AI call log* (administrators): every AI call with
  its tokens, duration and result, as a list, pivot or graph. Use it
  to measure the real duration per call, the errors and the rate limits by
  provider and model before changing the batch limits.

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
