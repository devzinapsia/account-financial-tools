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
