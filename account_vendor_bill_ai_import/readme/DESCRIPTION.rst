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
