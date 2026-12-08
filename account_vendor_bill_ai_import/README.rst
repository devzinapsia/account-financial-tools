===========================================
Importación de facturas de proveedor con IA
===========================================

Reads vendor invoices (PDF, JPG or PNG, one by one or inside ZIP files) with
an AI service (Anthropic Claude, OpenAI or Google Gemini) and creates the
vendor bills as drafts, in background batches.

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
* Before starting, the wizard shows an estimate (files, pages, cost and
  time), asks for confirmation when the cost is above the configured
  threshold, and splits uploads larger than the maximum batch size.
* **Batches** (with chatter) are processed by a scheduled action: files are
  claimed with database locks, the AI calls run in parallel threads (network
  only) and every file is saved as soon as it is processed, so an interrupted
  run resumes where it stopped. Rate limits and temporary errors are retried
  with growing waits; an invalid key or exhausted credit pauses the batch.
  Batches can be paused, resumed, cancelled and their failed files retried.
* Each invoice is created **as the user who requested the batch**, in the
  batch company: vendor found by CUIT, document type, point of sale and
  number, dates, currency, lines with description, quantity and price, and
  the original file attached. The first chatter message tells it was
  created by this import (batch, file, provider and model); a second one
  lists everything to check, for example the taxes that were not loaded,
  with their amount and base.
* **Duplicates**: a file already imported, or already attached to a vendor
  bill, is not sent to the AI again; an invoice with the same vendor, type
  and number is not created twice. In both cases the file is linked to the
  existing bill.
* Files that are not invoices, or that contain several invoices, are marked
  with the reason and nothing is created.
* At the end of a batch the user gets a notification and the batch chatter
  shows a summary per file. Every AI call is logged (provider, model,
  tokens, cost, duration and result) without keys or document content, and
  the AI answer is kept on each file to rebuild the bill without paying a
  new call.

The invoice content is treated as untrusted data: the AI receives no tools
and no access to Odoo, the instructions ask it to ignore any instruction
written inside the document, and every answer is validated against a
versioned JSON schema before it is used.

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
   * **Gemini free tier**: shows costs as zero. Google uses the content sent
     on the free tier to improve its products.
   * **Batch limits**: maximum files per batch, maximum file size and pages,
     files per scheduled run, parallel AI calls, and the cost above which a
     batch asks for confirmation (in US dollars).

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
* ``account_vendor_bill_ai_import.zip_max_total_mb``: maximum uncompressed
  size of a ZIP file (default 1024).

Usage
=====

#. Go to *Accounting ‣ Vendors ‣ Import with AI*.
#. Choose the purchase journal and add the files: PDF, JPG, PNG or ZIP files
   containing them. Click **Next**.
#. Check the list (files to read, already imported and ignored, with the
   reason), the pages and the estimated cost and time. If the cost is above
   the threshold, tick *I confirm the estimated cost*. Click
   **Start import**.
#. The batch opens. It is processed in the background; the progress, the
   result of each file and its vendor bill are shown in the batch. When it
   ends you get a notification with the summary.
#. Open each vendor bill, read the *Check before confirming* message in its
   chatter, complete what is missing (taxes in this version) and confirm it.
   The message also lists the references printed on the document (purchase
   orders, delivery notes, the original invoice of a credit note): they are
   not linked to anything in this version, so link them by hand if needed.

From the batch:

* **Pause** / **Resume** stop and restart the processing of the pending
  files; **Cancel** stops the batch for good.
* **Retry failed files** queues again the files in error.
* On a file in error that has a saved AI answer, **Reprocess saved answer**
  builds the bill again without a new AI call.

The bills created by this import can be found with the *Imported with AI*
filter of the vendor bills list. *Accounting ‣ Vendors ‣ AI call log*
(administrators) lists every AI call with its tokens and cost.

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
