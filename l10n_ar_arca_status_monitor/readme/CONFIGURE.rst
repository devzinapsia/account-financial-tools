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
* **Behavior when ARCA is not responding**: today only **Warn only**. The
  setting is there so "ask for confirmation" and "block" can be added
  later.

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
