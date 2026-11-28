import { reactive } from "@odoo/owl";
import { PosStore } from "@point_of_sale/app/services/pos_store";
import { patch } from "@web/core/utils/patch";

export const ARCA_STATUS_BUS_NOTIFICATION = "l10n_ar_arca_status_monitor/updated";

const STATE_SEVERITY = { ok: 0, unknown: 1, degraded: 2, down: 3 };

patch(PosStore.prototype, {
    async afterProcessServerData() {
        // Initial status comes with the session data; later updates come
        // through the bus. Offline, the last known status simply stays.
        this.arcaState = reactive({
            status: this.config._arca_status || { visible: false },
            checking: Boolean(this.config._arca_status?.checking),
        });
        this.bus.subscribe(ARCA_STATUS_BUS_NOTIFICATION, () => this.refreshArcaStatus());
        return await super.afterProcessServerData(...arguments);
    },

    async refreshArcaStatus() {
        try {
            const status = await this.data.call("arca.service.status", "get_ui_status", []);
            if (status) {
                this.arcaState.status = status;
                this.arcaState.checking = Boolean(status.checking);
            }
        } catch {
            // Offline or server error: keep the last known status.
        }
    },

    async arcaCheckNow() {
        this.arcaState.checking = true;
        try {
            await this.data.call("arca.service.status", "action_check_now", []);
        } catch {
            this.arcaState.checking = false;
        }
    },

    /**
     * Worst state among the web service of the POS invoice journal and
     * WSAA, or false when ARCA is not involved / not monitored.
     */
    getArcaInvoiceState() {
        const status = this.arcaState?.status;
        const service = this.config._arca_invoice_service;
        if (!status?.visible || !status.enabled || !service) {
            return false;
        }
        const states = [status.service_states?.[service], status.service_states?.wsaa].filter(Boolean);
        if (!states.length) {
            return false;
        }
        return states.reduce((worst, state) =>
            STATE_SEVERITY[state] > STATE_SEVERITY[worst] ? state : worst
        );
    },
});
