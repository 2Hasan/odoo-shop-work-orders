/* One work order as a card, and the state of its workshop steps (spec 7.3, decision D14). */
import { Component } from "@odoo/owl";
import { CopyPhone } from "../copy_phone";
import { _t } from "@web/core/l10n/translation";
import { formatDay, formatLeft, phoneBeside, STATE_LABELS } from "../common";

const STEP_CLASS = { done: "wo-step-done", ready: "wo-step-ready", problem: "wo-step-problem" };
const STEP_ICON = { done: "fa-check", ready: "fa-play", problem: "fa-exclamation-triangle" };

/** The stations of one item: finished, working now, in trouble, or not reached yet. */
export class ItemSteps extends Component {
    static template = "shop_work_order.ItemSteps";
    static props = { steps: Array };

    stepClass(step) {
        return STEP_CLASS[step.state] || "";
    }

    stepIcon(step) {
        return STEP_ICON[step.state];
    }
}

export class OrderCard extends Component {
    static template = "shop_work_order.OrderCard";
    static components = { CopyPhone, ItemSteps };
    static props = {
        card: Object,
        /** What the employee must do now: [{text, important}]. */
        alerts: Array,
        /** Name the stage on the card, in a list that mixes stages. */
        staged: { type: Boolean, optional: true },
        onOpen: Function,
    };

    get stage() {
        return STATE_LABELS[this.props.card.state];
    }

    get isOpen() {
        return ["design", "approval", "workshop"].includes(this.props.card.state);
    }

    get phone() {
        return phoneBeside(this.props.card.partner, this.props.card.phone);
    }

    get amountDue() {
        return this.props.card.amount_due ? this.env.utils.formatCurrency(this.props.card.amount_due) : "";
    }

    get day() {
        return formatDay(this.props.card.pickup);
    }

    /** "in 3 hours", or "Late · 2 hours ago". Only while the order is not finished. */
    get left() {
        const card = this.props.card;
        if (!card.pickup || !this.isOpen) {
            return "";
        }
        const left = formatLeft(card.pickup);
        return card.urgency === "late" ? [_t("Late"), left].join(" · ") : left;
    }

    onKey(ev) {
        if (ev.key === "Enter") {
            this.props.onOpen();
        }
    }
}
