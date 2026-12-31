/* The Work Order dialog: pickup time, urgent and note (spec 7.1). Also used for samples (spec 7.2). */
import { Component, onWillStart, useState } from "@odoo/owl";
import { Dialog } from "@web/core/dialog/dialog";
import { _t } from "@web/core/l10n/translation";
import { usePos } from "@point_of_sale/app/store/pos_hook";
import { useService } from "@web/core/utils/hooks";
import { callWo, PICKUP_TIMES, utcToInput, inputToUtc, isFutureLocal } from "../common";
import { WoTimeField } from "./time_field";

export class WorkOrderPopup extends Component {
    static template = "shop_work_order.WorkOrderPopup";
    static components = { Dialog, WoTimeField };
    /** order: the POS order, or any object that receives the wo_* values. */
    static props = {
        order: Object,
        title: { type: [String, Object], optional: true },
        close: Function,
        getPayload: { type: Function, optional: true },
    };

    setup() {
        this.pos = usePos();
        this.shared = useState(useService("shop_work_order.state").state);
        this.quickTimes = PICKUP_TIMES;
        const order = this.props.order;
        this.state = useState({
            pickup: utcToInput(order.wo_pickup_datetime),
            urgent: Boolean(order.wo_urgent),
            note: order.wo_note || "",
            dueCount: null,
            error: "",
        });
        onWillStart(() => this.refreshDueCount());
    }

    get titleText() {
        return (this.props.title || _t("Work Order")).toString();
    }

    /** The open follow-up of the customer, when the order was not made from it: "Convert to Order" takes what is
     *  written on it, an ordinary sale did not (the shop's request of 28/12/2026). */
    get followup() {
        const { partner_id, wo_lead_ref } = this.props.order;
        if (!partner_id || wo_lead_ref) {
            return null;
        }
        return this.shared.summary?.followups.find((card) => card.note && card.partner_id === partner_id.id) || null;
    }

    /** What is written on it, while the note does not have it. Offered, not filled in: a regular customer can have
     *  a follow-up about something else. */
    get followupWords() {
        const words = this.followup?.note;
        return words && !this.state.note.includes(words) ? words : "";
    }

    addFollowupWords() {
        this.state.note = [this.state.note.trim(), this.followupWords].filter(Boolean).join("\n");
    }

    async setPickup(value) {
        this.state.pickup = value;
        this.state.error = "";
        await this.refreshDueCount();
    }

    async refreshDueCount() {
        this.state.dueCount = null;
        if (this.state.pickup) {
            try {
                this.state.dueCount = await callWo(this.pos, "wo_due_count", [this.state.pickup.slice(0, 10)]);
            } catch {
                // Offline: the count is only advice.
            }
        }
    }

    onConfirm() {
        if (!this.state.pickup) {
            this.state.error = _t("Choose a pickup time.");
            return;
        }
        if (!isFutureLocal(this.state.pickup)) {
            this.state.error = _t("The pickup time must be in the future.");
            return;
        }
        const order = this.props.order;
        order.wo_requested = true;
        order.wo_pickup_datetime = inputToUtc(this.state.pickup);
        order.wo_urgent = this.state.urgent;
        order.wo_note = this.state.note;
        if (this.followup && order.uiState) {
            order.uiState.woFollowupSeen = this.followup.id; // the payment does not add it to the note again
        }
        this.answer(true);
    }

    onNoWorkOrder() {
        const order = this.props.order;
        order.wo_requested = false;
        order.wo_pickup_datetime = false;
        order.wo_urgent = false;
        order.wo_note = false;
        order.wo_lead_ref = false;
        this.answer(false);
    }

    /** true: confirmed; false: no work order. Closing the dialog gives no answer. */
    answer(value) {
        if (this.props.getPayload) {
            this.props.getPayload(value);
        }
        this.props.close();
    }
}
