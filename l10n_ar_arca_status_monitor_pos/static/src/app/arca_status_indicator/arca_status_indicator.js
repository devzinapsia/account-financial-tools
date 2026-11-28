import { Component, useState } from "@odoo/owl";
import { Dialog } from "@web/core/dialog/dialog";
import { useService } from "@web/core/utils/hooks";
import { usePos } from "@point_of_sale/app/hooks/pos_hook";
import { Navbar } from "@point_of_sale/app/components/navbar/navbar";
import { patch } from "@web/core/utils/patch";
import { ArcaStatusPanel } from "@l10n_ar_arca_status_monitor/components/arca_status_panel/arca_status_panel";

export class ArcaStatusDialog extends Component {
    static template = "l10n_ar_arca_status_monitor_pos.ArcaStatusDialog";
    static components = { Dialog, ArcaStatusPanel };
    static props = {
        arcaState: Object,
        onCheckNow: Function,
        close: Function,
    };

    setup() {
        this.arca = useState(this.props.arcaState);
    }
}

/**
 * ARCA status pill of the POS top bar. Purely informative: it never blocks
 * anything and keeps showing the last known status while offline.
 */
export class ArcaStatusIndicator extends Component {
    static template = "l10n_ar_arca_status_monitor_pos.ArcaStatusIndicator";
    static props = {};

    setup() {
        this.pos = usePos();
        this.ui = useService("ui");
        this.dialog = useService("dialog");
    }

    get status() {
        return this.pos.arcaState?.status;
    }

    get pillClass() {
        return `o_arca_status_pill o_arca_status_pill_${this.status?.state || "unknown"}`;
    }

    onClick() {
        this.dialog.add(ArcaStatusDialog, {
            arcaState: this.pos.arcaState,
            onCheckNow: () => this.pos.arcaCheckNow(),
        });
    }
}

patch(Navbar, {
    components: { ...Navbar.components, ArcaStatusIndicator },
});
