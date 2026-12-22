import { Component, t, useProps } from "@odoo/owl";

/**
 * Detail panel of the ARCA server status: shown in the backend systray
 * dropdown and in the point of sale dialog. Every text comes already
 * translated and formatted from arca.service.status.get_ui_status().
 */
export class ArcaStatusPanel extends Component {
    static template = "l10n_ar_arca_status_monitor.ArcaStatusPanel";
    props = useProps({
        status: t.object(),
        checking: t.boolean().optional(),
        // False inside a dialog that already shows the title.
        showHeader: t.boolean().optional(true),
        onCheckNow: t.function().optional(),
        onOpenHistory: t.function().optional(),
    });

    get messageClass() {
        return {
            ok: "alert-success",
            degraded: "alert-warning",
            down: "alert-danger",
            unknown: "alert-secondary",
        }[this.props.status.state] || "alert-secondary";
    }

    stateTextClass(state) {
        return {
            ok: "text-success",
            degraded: "text-warning-emphasis",
            down: "text-danger",
            unknown: "text-muted",
        }[state] || "text-muted";
    }
}
