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
