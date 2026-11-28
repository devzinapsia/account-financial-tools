import { PaymentScreen } from "@point_of_sale/app/screens/payment_screen/payment_screen";
import { _t } from "@web/core/l10n/translation";
import { patch } from "@web/core/utils/patch";

patch(PaymentScreen.prototype, {
    /**
     * Non-blocking warning above the validation when the order is going to
     * be invoiced and ARCA is slow or not responding. In the POS the CAE is
     * requested while the order is saved, so when ARCA does not answer the
     * whole validation fails and the sale is not registered.
     */
    get arcaPaymentWarning() {
        const order = this.currentOrder;
        if (!order || !order.isToInvoice()) {
            return false;
        }
        const state = this.pos.getArcaInvoiceState();
        if (state === "down") {
            const message = this.pos.config._arca_has_invoice_contingency
                ? _t(
                      "ARCA is not responding (this is not a point of sale problem). If you validate this sale with an electronic invoice, it cannot be registered until ARCA responds. Try again in a few minutes, ask your supervisor, or turn on the invoicing contingency."
                  )
                : _t(
                      "ARCA is not responding (this is not a point of sale problem). If you validate this sale with an electronic invoice, it cannot be registered until ARCA responds. Try again in a few minutes or ask your supervisor."
                  );
            return { level: "danger", message };
        }
        if (state === "degraded") {
            return {
                level: "warning",
                message: _t(
                    "ARCA is responding slowly: the invoice may take a few more seconds to be issued. If it fails, try again in a few minutes."
                ),
            };
        }
        return false;
    },
});
