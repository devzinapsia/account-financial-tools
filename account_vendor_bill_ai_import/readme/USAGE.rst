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
