Once installed, the module works on its own.

**Top bar indicator.** A pill next to the user menu shows the worst
state among the ARCA services in use in the environment of the active
company: "ARCA · Operational", "ARCA · Slow", "ARCA · Not responding"
or "ARCA · No data". Click it to see, per service, its state and a short
detail (response time, failed checks, ...), a message for the user, and
the time of the last and next check -- an "operational" status checked
40 minutes ago does not mean the same as one checked a minute ago. The
indicator is updated in real time when a check ends; the browser never
polls the server. **View history** opens the incident list; accounting
administrators also get **Check now**, which runs a check right away.

**Draft customer invoice.** When the ARCA service of the invoice's journal
(or WSAA) is slow or not responding, a yellow or red message is shown at
the top of the form. The **Confirm** button is never blocked: the user
can keep the invoice in draft and confirm it later.

**Create invoices wizard (sale order).** The same kind of message tells the
user that the invoice can be created in draft, but not confirmed while
ARCA is not responding: the CAE is requested when the invoice is
confirmed, not when the draft is created.

**History.** **Accounting ‣ Configuration ‣ ARCA ‣ Server status** lists
the current status of every service, and **Server incidents** the
incident history, with filters by service, environment, worst state and
start date.

Known limitations
-----------------

* **No blocking.** This version only warns; it never stops an invoice from
  being confirmed.
* **No CAEA.** There is no contingency authorization code support: when
  ARCA is not responding, electronic invoices simply cannot be confirmed
  until it is back.
* **WSAA has no health-check operation.** Requesting access tickets every
  few minutes is not possible (ARCA limits them), so WSAA is checked with
  a plain request of its WSDL, and marked as slow when a real ticket
  request fails because of a connection problem.
* A single failed check marks a service as slow; it is only reported as
  not responding after the second failed check in a row.
* Checks run in the scheduled action, so they need the cron workers of the
  server to be running (they always are on odoo.sh).
