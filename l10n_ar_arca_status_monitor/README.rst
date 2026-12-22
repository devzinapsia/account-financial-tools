======================
Estado servidores ARCA
======================

ARCA (formerly AFIP) has one or two outages a month, with no fixed
pattern. When that happens, users see an error while confirming an
electronic invoice and assume "Odoo does not invoice". This module shows
the status of the ARCA servers inside Odoo, so users can tell right away
that the problem is on ARCA's side.

What it does:

* **Checks the ARCA web services in use** every few minutes with their
  unauthenticated health-check operation (``FEDummy``, ``FEXDummy``,
  ``BFEDummy``, ``dummy``, ``ComprobanteDummy``): electronic invoice
  (WSFE), export invoice (WSFEX), fiscal bond (WSBFE), invoice with item
  detail (WSMTXCA, Adhoc's ``l10n_ar_wsmtxca_ws``), taxpayer registry
  (padron A5, Adhoc's ``l10n_ar_edi_ux``), invoice verification (WSCDC)
  and authentication (WSAA). Only the services actually used are checked
  (a sales journal with that web service, the vendor bill verification
  turned on, a padron connection already used), each one once per
  environment (testing / production), no matter how many companies use
  it.
* **Learns from real requests** (passive detection): when asking ARCA for
  a CAE fails because of a connection problem (timeout, refused
  connection, HTTP 5xx, non-XML answer), the service is marked as slow
  right away and a check is run immediately. Business rejections from
  ARCA (validation errors, observations) never change the status. The
  original error the user sees is not changed in any way.
* **Four states per service**: no data (grey), operational (green), slow
  (yellow: some server component is not OK, the answer took longer than
  the threshold, or a real request failed in the last minutes) and not
  responding (red: no answer in two checks in a row, or all three server
  components with errors). The first fully correct check brings a
  service back to operational.
* **Shows it where it matters**, with at most two elements per screen:

  * an indicator in the top bar (accounting, invoicing and sales users),
    with a detail panel per service, the time of the last and next check
    and, for accounting administrators, a **Check now** button;
  * one in-context message where the user is about to issue: on draft
    customer invoices and credit notes of an ARCA electronic journal, and
    in the **Create invoices** wizard of sale orders.

* **Keeps an incident history**: an incident is opened when a service
  leaves "operational" and closed when it recovers. Old incidents are
  deleted automatically.
* **Recovery mode**: while something is wrong the check runs every 2
  minutes, then goes back to the normal pace.

Nothing is blocked and no email, activity or notification is sent: the
module only informs. The point of sale indicator and warning are in the
separate module ``l10n_ar_arca_status_monitor_pos``, in the
`pos <https://github.com/devzinapsia/pos>`_ repository.

This version of the module is for Odoo 20.0.

**Table of contents**

.. contents::
   :local:

Configuration
=============

The monitor is on right after installing the module. Go to **Accounting ‣
Configuration ‣ Settings**, in the **Argentinean Localization** section,
under **ARCA server status**:

* **ARCA server status monitor**: master switch. When it is off, nothing
  is checked and the indicator shows "no data".
* **Check interval (min)**: how often the services are checked when
  everything is fine. Default: 10.
* **Check interval while ARCA has problems (min)**: how often they are
  checked while a service is slow or not responding. Default: 2. The
  normal interval of the scheduled action is not changed: extra checks
  are scheduled on top of it.
* **Timeout per check (s)**: maximum time to wait for each call, so a hung
  ARCA server never blocks the scheduled action. Default: 10.
* **Slow response threshold (s)**: an answer slower than this marks the
  service as slow. Default: 5.

Two more values can be changed as system parameters (**Settings ‣
Technical ‣ System Parameters**, developer mode):

* ``l10n_ar_arca_status_monitor.passive_window``: minutes during which a
  failed real request keeps a service as slow even if the health check
  answers fine. Default: 15.
* ``l10n_ar_arca_status_monitor.incident_retention_months``: incidents
  closed more than this many months ago are deleted every day. 0 keeps
  them forever. Default: 12.

Who sees what:

* The top bar indicator: users with **Invoicing** (billing) or **Sales**
  access.
* The **Check now** button and the technical error detail: accounting
  administrators.

The status of a company is the one of its ARCA environment (**Testing**
or **Production**, in the same settings section). Companies without an
ARCA certificate are not taken into account, because Odoo never contacts
ARCA for them.

Usage
=====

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
