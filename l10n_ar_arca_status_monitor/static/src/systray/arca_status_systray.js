import { Component, onWillStart, onWillUnmount, useState } from "@odoo/owl";
import { Dropdown } from "@web/core/dropdown/dropdown";
import { registry } from "@web/core/registry";
import { useService } from "@web/core/utils/hooks";
import { ArcaStatusPanel } from "@l10n_ar_arca_status_monitor/components/arca_status_panel/arca_status_panel";

export const ARCA_STATUS_BUS_NOTIFICATION = "l10n_ar_arca_status_monitor/updated";

/**
 * Top bar indicator of the ARCA servers status. The state is pushed by the
 * server through the bus (no polling): on each notification the component
 * re-reads its own status (environment of the active company, permissions).
 */
export class ArcaStatusSystray extends Component {
    static template = "l10n_ar_arca_status_monitor.ArcaStatusSystray";
    static components = { Dropdown, ArcaStatusPanel };
    static props = {};

    setup() {
        this.orm = useService("orm");
        this.action = useService("action");
        this.busService = useService("bus_service");
        this.state = useState({ status: null, checking: false });
        this.onBusNotification = () => this.load();
        onWillStart(() => this.load());
        this.busService.subscribe(ARCA_STATUS_BUS_NOTIFICATION, this.onBusNotification);
        if (!this.busService.isActive) {
            this.busService.start();
        }
        onWillUnmount(() =>
            this.busService.unsubscribe(ARCA_STATUS_BUS_NOTIFICATION, this.onBusNotification)
        );
    }

    async load() {
        try {
            const status = await this.orm.silent.call("arca.service.status", "get_ui_status", []);
            this.state.status = status;
            this.state.checking = Boolean(status.checking);
        } catch {
            // Keep the last known status: the indicator must never break
            // the top bar.
        }
    }

    get pillClass() {
        const state = this.state.status?.state || "unknown";
        return `o_arca_status_pill o_arca_status_pill_${state}`;
    }

    async onCheckNow() {
        this.state.checking = true;
        try {
            await this.orm.call("arca.service.status", "action_check_now", []);
        } catch (error) {
            this.state.checking = false;
            throw error;
        }
    }

    onOpenHistory() {
        this.action.doAction("l10n_ar_arca_status_monitor.action_arca_service_incident");
    }
}

registry
    .category("systray")
    .add("l10n_ar_arca_status_monitor.ArcaStatusSystray", { Component: ArcaStatusSystray }, { sequence: 35 });
