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
    VAT tax: by rate or treatment (exempt, untaxed), or "VAT not applicable"
    when the document type requires it (B and C invoices).
  * **Perceptions and other taxes** (VAT, gross income by province, profits,
    municipal, internal) are added to the bill and their amount set in the
    tax summary, as printed on the invoice. The tax the vendor used on
    previous bills is preferred. A VAT computed within the amount tolerance
    is set to the printed amount.

* The chatter of each bill starts with a message saying it was created by
  this import (batch, file, provider and model), followed by a *Check before
  confirming* message with every warning, sorted by severity.
* **Imported bills** setting: leave every bill in draft, or confirm the bills
  where nothing requires review. A bill that fails to confirm stays in draft
  with the reason in its chatter.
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

Warning severities
~~~~~~~~~~~~~~~~~~

**Requires review** (the bill is never confirmed automatically): vendor not
found, ambiguous, matched by name or created from the invoice data only;
document type not available or not determined; unexpected number format;
document not identified as an invoice or credit note; a tax that could not be
loaded or whose amount could not be set; a VAT far from the printed amount;
bill total different from the invoice total; lines plus taxes not adding up
on the invoice itself; receiver CUIT different from the company; vendor CUIT
invalid; invoice date missing or in the future; malformed CAE; low AI
confidence; line without amount or no lines read; inactive currency; foreign
currency without an exchange rate on the invoice; VAT included in the prices
of an invoice that discriminates VAT; purchase order printed on the document
(not linked yet); the confirmation itself failing.

**For your information** (does not block the confirmation): vendor created
and completed with the ARCA tax registry; exchange rate taken from the
invoice; taxes included in the prices of B and C invoices; notes from the
AI; references to other documents (delivery notes, the original invoice of a
credit note).

Known limitations
~~~~~~~~~~~~~~~~~

* No product is identified and no account is learned from the vendor's
  history yet: the lines get the journal's default account.
* Bills are not linked to purchase orders, and credit notes are not linked
  to the original invoice.
* One invoice per file: a PDF with several invoices is not split.

The invoice content is treated as untrusted data: the AI receives no tools
and no access to Odoo, the instructions ask it to ignore any instruction
written inside the document, and every answer is validated against a
versioned JSON schema before it is used.
