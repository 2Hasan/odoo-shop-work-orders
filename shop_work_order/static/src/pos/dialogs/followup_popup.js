/* The Follow-up dialog: a new card, or another follow-up on an open card (spec 7.2). */
import { Component, useState } from "@odoo/owl";
import { Dialog } from "@web/core/dialog/dialog";
import { _t } from "@web/core/l10n/translation";
import { usePos } from "@point_of_sale/app/store/pos_hook";
import { useService } from "@web/core/utils/hooks";
import { callWo, errorMessage, FOLLOWUP_TIMES, inputToUtc, isFutureLocal, oneAtATime } from "../common";
import { WoTimeField } from "./time_field";

export class FollowupPopup extends Component {
    static template = "shop_work_order.FollowupPopup";
    static components = { Dialog, WoTimeField };
    static props = {
        /** An open card from the Orders screen. Without one, the phone number finds the customer. */
        card: { type: Object, optional: true },
        onSaved: { type: Function, optional: true },
        close: Function,
        getPayload: { type: Function, optional: true },
    };

    setup() {
        this.pos = usePos();
        this.notification = useService("notification");
        this.once = oneAtATime();
        this.quickTimes = FOLLOWUP_TIMES;
        this.placeholder = _t("What does the customer want, what price were they quoted, and what are we waiting for?");
        const card = this.props.card;
        this.state = useState({
            phone: (card && card.phone) || "",
            summary: "",
            waiting: (card && card.waiting_on) || "customer",
            next: "",
            error: "",
        });
    }

    setNext(value) {
        this.state.next = value;
    }

    async findCustomer() {
        const card = this.props.card;
        if (card && card.partner_id) {
            return { id: card.partner_id, phone: card.phone };
        }
        return callWo(this.pos, "wo_find_or_create_customer", [this.state.phone]);
    }

    /** What is missing, from the top of the dialog to its end; "" when nothing is. */
    get problem() {
        if (!this.props.card && !this.state.phone.trim()) {
            return _t("Enter a phone number.");
        }
        if (!this.state.summary.trim()) {
            return _t("Write what the customer wants.");
        }
        if (!this.state.next) {
            return _t("Choose the next follow-up time.");
        }
        return isFutureLocal(this.state.next) ? "" : _t("Choose a time in the future.");
    }

    async save() {
        this.state.error = this.problem;
        if (this.state.error) {
            return;
        }
        try {
            const customer = await this.findCustomer();
            await callWo(this.pos, "wo_create_followup", [
                customer.id, customer.phone, this.state.summary, inputToUtc(this.state.next), this.state.waiting,
            ]);
            this.notification.add(_t("Follow-up saved."), { type: "success" });
            if (this.props.onSaved) {
                this.props.onSaved();
            }
            this.props.close();
        } catch (error) {
            this.state.error = errorMessage(error);
        }
    }
}
