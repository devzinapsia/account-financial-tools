import "@mail/chatter/web/composer_patch";
import { Composer } from "@mail/core/common/composer";
import { Thread } from "@mail/core/common/thread_model";
import { proxy, useOnChange } from "@odoo/owl";
import { useService } from "@web/core/utils/hooks";
import { patch } from "@web/core/utils/patch";
import { TransactionCopiesInput } from "../copies_input/copies_input";

Object.assign(Composer.components, { TransactionCopiesInput });

/** Cc / Bcc of the email copy rules in the chatter's "Send message" box. */
patch(Composer.prototype, {
    setup() {
        super.setup(...arguments);
        this.transactionCcOrm = useService("orm");
        this.transactionCcNotification = useService("notification");
        this.transactionCc = proxy({ available: false, cc: "", bcc: "" });
        useOnChange(
            () => [this.transactionCcThread],
            () => {
                this.loadTransactionCc();
            }
        );
    },

    /** Record the message is sent on; undefined for notes and conversations. */
    get transactionCcThread() {
        const { thread, withMessageFields } = this.webComposerProps;
        if (!withMessageFields || this.props.type !== "message") {
            return undefined;
        }
        return thread?.id && thread.model !== "discuss.channel" ? thread : undefined;
    },

    async loadTransactionCc() {
        const thread = this.transactionCcThread;
        Object.assign(this.transactionCc, { available: false, cc: "", bcc: "" });
        if (!thread) {
            return;
        }
        const copies = await this.transactionCcOrm.call(
            "mail.transaction.cc.rule",
            "get_chatter_copies",
            [thread.model, thread.id]
        );
        if (this.transactionCcThread === thread) {
            Object.assign(this.transactionCc, copies);
        }
    },

    onTransactionCcCommit(key, value) {
        this.transactionCc[key] = value;
        this.onTransactionCcChange();
    },

    /**
     * Replace the "@name" mentions typed in the Cc / Bcc by the users' emails.
     */
    async onTransactionCcChange() {
        const thread = this.transactionCcThread;
        const { cc, bcc } = this.transactionCc;
        if (!thread || !`${cc} ${bcc}`.includes("@")) {
            return;
        }
        const result = await this.transactionCcOrm.call(
            "mail.transaction.cc.rule",
            "resolve_chatter_copies",
            [thread.model, thread.id, cc, bcc]
        );
        // ignore the answer if the user switched record or kept typing
        if (
            this.transactionCcThread !== thread ||
            this.transactionCc.cc !== cc ||
            this.transactionCc.bcc !== bcc
        ) {
            return;
        }
        Object.assign(this.transactionCc, { cc: result.cc, bcc: result.bcc });
        for (const error of result.errors) {
            this.transactionCcNotification.add(error, { type: "warning" });
        }
    },

    get postData() {
        const postData = super.postData;
        if (this.transactionCcThread && this.transactionCc.available) {
            const { cc, bcc } = this.transactionCc;
            postData.transactionCc = { cc: cc || "", bcc: bcc || "" };
        }
        return postData;
    },
});

patch(Thread.prototype, {
    async post(body, postData = {}, extraData = {}) {
        if (postData.transactionCc && !postData.isNote) {
            extraData = {
                ...extraData,
                context: {
                    ...(extraData.context || {}),
                    mail_transaction_cc_override: {
                        [`${this.model},${this.id}`]: postData.transactionCc,
                    },
                },
            };
        }
        return super.post(body, postData, extraData);
    },
});
