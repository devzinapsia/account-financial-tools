Point of sale part of **Estado servidores ARCA**
(``l10n_ar_arca_status_monitor``). It shows the status of the ARCA servers
in the point of sale, so cashiers know when an invoiced sale fails because
of ARCA and not because of the point of sale.

* **Top bar indicator** with the same colors and texts as the backend one
  ("ARCA · Operational", "ARCA · Slow", "ARCA · Not responding", "ARCA ·
  No data"). Tapping it opens the detail per service, with the time of the
  last check.
* **One warning on the payment screen**, only when the order is going to
  be invoiced and the ARCA service of the point of sale's invoice journal
  (or WSAA) is slow or not responding. It never blocks the validation.

How the point of sale really behaves when ARCA does not answer: the CAE is
requested while the paid order is saved on the server, in the same
request. When ARCA does not answer, that request fails: the order goes
back to the payment screen and **the sale is not registered** until ARCA
answers (it is not "charged now, invoiced later"). The warning says so.
If Adhoc's ``pos_ux`` module is installed, the warning also mentions its
invoicing contingency, which lets a session register sales without
invoice and invoice them later.

There is no extra banner: the indicator and the payment screen warning are
the only two elements.
