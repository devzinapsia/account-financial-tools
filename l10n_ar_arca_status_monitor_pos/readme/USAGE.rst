Open a point of sale session. The ARCA indicator is in the top bar, next
to the cashier name. Its initial value comes with the session data, and it
is updated in real time when a check ends on the server.

On the payment screen, when the order is going to be invoiced:

* **ARCA not responding** (red): "ARCA is not responding (this is not a
  point of sale problem). If you validate this sale with an electronic
  invoice, it cannot be registered until ARCA responds. Try again in a few
  minutes or ask your supervisor."
* **ARCA slow** (yellow): "ARCA is responding slowly: the invoice may take a
  few more seconds to be issued. If it fails, try again in a few minutes."

The warning is informative only: **Validate** keeps working as usual.

Offline mode: when the point of sale loses its connection, the indicator
keeps the last known status (with the time of its last check) and nothing
else changes; it is refreshed when the connection comes back and the server
sends a new status.

Known limitations
-----------------

* **No blocking** and **no CAEA**: when ARCA is not responding, invoiced
  sales cannot be registered until it answers.
* On large screens Odoo 19 puts **Validate** at the bottom of the left
  column, so the warning is shown at the bottom of the main column (next to
  the total and the payments); on small screens it is right above the
  buttons.
