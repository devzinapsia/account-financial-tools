/** @odoo-module **/

import { Component, useProps } from "@odoo/owl";
import { registry } from "@web/core/registry";
import {
    Many2OneField,
    buildM2OFieldDescription,
    many2OneFieldProps,
} from "@web/views/fields/many2one/many2one_field";

export class ClassificationBadgeField extends Component {
    static template = "account_move_classification.ClassificationBadgeField";
    static components = { Many2OneField };
    props = useProps({ ...many2OneFieldProps });

    get hasValue() {
        return !!this.props.record.data[this.props.name];
    }

    get displayName() {
        const value = this.props.record.data[this.props.name];
        if (!value) return "";
        if (Array.isArray(value)) return value[1] || "";
        return value.display_name || "";
    }

    get colorIndex() {
        return this.props.record.data["classification_color"] ?? 0;
    }

    clearValue = async () => {
        await this.props.record.update({ [this.props.name]: false });
    };
}

registry.category("fields").add("classification_badge", {
    ...buildM2OFieldDescription(ClassificationBadgeField),
    displayName: "Classification Badge",
});
