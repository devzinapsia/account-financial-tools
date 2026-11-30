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
administrators also get **Check now**, which asks for a check right away.
The check does not run inside the click: it is queued for the scheduled
action, so the answer can take up to about a minute on odoo.sh (the time
the cron worker takes to pick it up; ARCA itself usually answers in a
second or two). Meanwhile the panel shows "Checking…" and nobody is
blocked. Right after installing, the indicator shows "No data" until the
first check runs.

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

Scheduled actions and stored data
---------------------------------

The module adds two scheduled actions (**Settings ‣ Technical ‣
Scheduled Actions**, developer mode):

* **ARCA: check server status** (Spanish: "ARCA: verificar estado de
  servidores"): runs the checks every 10 minutes, or the interval set in
  the settings. While a service is slow or not responding, extra runs are
  scheduled every 2 minutes on top of it. Turning the monitor off in the
  settings also deactivates this action.
* **ARCA: delete old server incidents** (Spanish: "ARCA: borrar
  incidentes viejos de servidores"): runs once a day and deletes the
  incidents closed more than ``incident_retention_months`` ago (12 by
  default, see the configuration section).

The stored data is very small:

* **Server status**: one row per service and ARCA environment (about
  seven). Every check overwrites it, so this table never grows. No row
  is kept per check.
* **Server incidents**: a row is created only when a service becomes slow
  or stops responding, and the same row is closed when it is back. A
  three-hour outage is a single row, not one per check. With ARCA's usual
  outages that is a few rows a month, and rows older than the retention
  period are deleted.

The log of each scheduled action run and the real-time messages sent to
the browsers are standard Odoo data, kept and cleaned up by Odoo itself.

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
