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
#. Open each draft vendor bill, read the *Check before confirming* message in
   its chatter (items that require review first), fix what is listed and
   confirm it. In *Confirm when nothing requires review* mode, the bills
   without such items are already confirmed.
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
