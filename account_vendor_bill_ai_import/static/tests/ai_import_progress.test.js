import { defineMailModels } from "@mail/../tests/mail_test_helpers";
import { advanceTime, animationFrame, expect, queryOne, test } from "@odoo/hoot";
import { contains, defineModels, fields, mockService, models, mountView } from "@web/../tests/web_test_helpers";
import {
    estimatedPercent,
    MAX_ESTIMATED_PERCENT,
} from "@account_vendor_bill_ai_import/ai_import_wizard/ai_import_progress";

class AiImportWizard extends models.Model {
    _name = "account.ai.import.wizard";

    direct = fields.Boolean();
    estimated_seconds = fields.Integer();

    _records = [
        { id: 1, direct: true, estimated_seconds: 20 },
        { id: 2, direct: false, estimated_seconds: 20 },
    ];
}

defineMailModels();
defineModels([AiImportWizard]);

const arch = /* xml */ `
    <form js_class="ai_import_wizard_form">
        <header>
            <button name="action_confirm" type="object" string="Start import"/>
            <button name="action_back" type="object" string="Back"/>
        </header>
        <field name="direct" invisible="1"/>
        <field name="estimated_seconds" invisible="1"/>
        <widget name="ai_import_progress" title="Reading the files with the AI"/>
    </form>`;

function holdButtons() {
    const answer = Promise.withResolvers();
    mockService("action", {
        doActionButton(params) {
            expect.step(params.name);
            return answer.promise;
        },
    });
    return answer;
}

test("estimated percent of the elapsed time, never done before the answer", () => {
    expect(estimatedPercent(0, 20)).toBe(0);
    expect(estimatedPercent(10000, 20)).toBe(50);
    expect(estimatedPercent(600000, 20)).toBe(MAX_ESTIMATED_PERCENT);
    expect(estimatedPercent(1000, 0)).toBe(MAX_ESTIMATED_PERCENT);
});

test("the bar moves while the files are read right away and goes when the answer comes", async () => {
    const answer = holdButtons();
    await mountView({ type: "form", resModel: "account.ai.import.wizard", resId: 1, arch });
    expect(".o_ai_import_progress").toHaveCount(0);

    await contains("button[name=action_confirm]").click();
    expect.verifySteps(["action_confirm"]);
    expect(".o_ai_import_progress").toHaveText("Reading the files with the AI");
    expect(".o_ai_import_progress .progress-bar").toHaveAttribute("style", "width: 0%;");

    await advanceTime(10000);
    await animationFrame();
    // Half of the 20 estimated seconds, give or take a tick.
    expect(parseFloat(queryOne(".o_ai_import_progress .progress-bar").style.width)).toBeWithin(45, 50);

    await advanceTime(60000);
    await animationFrame();
    expect(".o_ai_import_progress .progress-bar").toHaveAttribute("style", `width: ${MAX_ESTIMATED_PERCENT}%;`);

    answer.resolve();
    await animationFrame();
    expect(".o_ai_import_progress").toHaveCount(0);
});

test("the bar goes when the import fails", async () => {
    expect.errors(1);
    const answer = holdButtons();
    await mountView({ type: "form", resModel: "account.ai.import.wizard", resId: 1, arch });
    await contains("button[name=action_confirm]").click();
    expect(".o_ai_import_progress").toHaveCount(1);

    answer.reject(new Error("Import failed"));
    await animationFrame();
    expect(".o_ai_import_progress").toHaveCount(0);
    expect.verifySteps(["action_confirm"]);
    expect.verifyErrors(["Import failed"]);
});

test("no bar for a batch processed in the background", async () => {
    holdButtons();
    await mountView({ type: "form", resModel: "account.ai.import.wizard", resId: 2, arch });
    await contains("button[name=action_confirm]").click();
    expect.verifySteps(["action_confirm"]);
    expect(".o_ai_import_progress").toHaveCount(0);
});

test("no bar for the other buttons", async () => {
    holdButtons();
    await mountView({ type: "form", resModel: "account.ai.import.wizard", resId: 1, arch });
    await contains("button[name=action_back]").click();
    expect.verifySteps(["action_back"]);
    expect(".o_ai_import_progress").toHaveCount(0);
});
