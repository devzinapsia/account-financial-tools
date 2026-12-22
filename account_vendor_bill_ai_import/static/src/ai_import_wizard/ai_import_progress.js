import { Component, onWillDestroy, proxy, t, useProps } from "@odoo/owl";
import { browser } from "@web/core/browser/browser";
import { registry } from "@web/core/registry";
import { useSubEnv } from "@web/owl2/utils";
import { FormController } from "@web/views/form/form_controller";
import { formView } from "@web/views/form/form_view";
import { standardWidgetProps } from "@web/views/widgets/standard_widget_props";

/** The estimated bar stops here until the server answers: it never claims to be done. */
export const MAX_ESTIMATED_PERCENT = 95;
const TICK_MS = 500;

/**
 * Percent of the estimated time already elapsed, capped at MAX_ESTIMATED_PERCENT.
 *
 * @param {number} elapsedMs
 * @param {number} estimatedSeconds
 */
export function estimatedPercent(elapsedMs, estimatedSeconds) {
    if (!(estimatedSeconds > 0)) {
        return MAX_ESTIMATED_PERCENT;
    }
    return Math.min(MAX_ESTIMATED_PERCENT, Math.floor(elapsedMs / (estimatedSeconds * 10)));
}

/**
 * Import wizard form: while the files are read right away (a single request
 * that ends when every bill is created), it moves an estimated progress bar.
 */
export class AiImportWizardFormController extends FormController {
    setup() {
        super.setup();
        this.importProgress = proxy({ active: false, percent: 0 });
        useSubEnv({ aiImportProgress: this.importProgress });
        onWillDestroy(() => this.stopImportProgress());
    }

    async beforeExecuteActionButton(clickParams) {
        const proceed = await super.beforeExecuteActionButton(...arguments);
        const record = this.model.root;
        if (proceed !== false && clickParams.name === "action_confirm" && record.data.direct) {
            this.startImportProgress(record.data.estimated_seconds);
        }
        return proceed;
    }

    async afterExecuteActionButton(clickParams) {
        // Also called when the action failed, before the error is shown.
        this.stopImportProgress();
        return super.afterExecuteActionButton(...arguments);
    }

    startImportProgress(estimatedSeconds) {
        this.stopImportProgress();
        const start = Date.now();
        Object.assign(this.importProgress, { active: true, percent: 0 });
        this.importProgressTimer = browser.setInterval(() => {
            this.importProgress.percent = estimatedPercent(Date.now() - start, estimatedSeconds);
        }, TICK_MS);
    }

    stopImportProgress() {
        if (this.importProgressTimer) {
            browser.clearInterval(this.importProgressTimer);
            this.importProgressTimer = null;
        }
        Object.assign(this.importProgress, { active: false, percent: 0 });
    }
}

export const aiImportWizardFormView = {
    ...formView,
    Controller: AiImportWizardFormController,
};

registry.category("views").add("ai_import_wizard_form", aiImportWizardFormView);

/** The bar itself; the label comes from the view (title attribute), so it is translated with it. */
export class AiImportProgress extends Component {
    static template = "account_vendor_bill_ai_import.AiImportProgress";
    props = useProps({
        ...standardWidgetProps,
        label: t.string().optional(),
    });

    setup() {
        this.progress = this.env.aiImportProgress || proxy({ active: false, percent: 0 });
    }
}

registry.category("view_widgets").add("ai_import_progress", {
    component: AiImportProgress,
    extractProps: ({ attrs }) => ({ label: attrs.title }),
});
