/* One work order as a card, and the state of its workshop steps (spec 7.3, decision D14). */
import { Component } from "@odoo/owl";
import { CopyPhone } from "../copy_phone";
import { _t } from "@web/core/l10n/translation";
import { formatDay, formatLeft, phoneBeside, stateLabel } from "../common";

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

/** Everything the customer owes the shop (the shop's request of 31/12/2026), and the part of it that is for this order,
 *  when that is another amount. */
export class CustomerDue extends Component {
    static template = "shop_work_order.CustomerDue";
    static props = { card: Object };

    get total() {
        return this.format(this.props.card.customer_due);
    }

    get part() {
        const { customer_due, amount_due } = this.props.card;
        return amount_due === customer_due ? "" : this.format(amount_due);
    }

    format(amount) {
        return amount ? this.env.utils.formatCurrency(amount) : "";
    }
}

export class OrderCard extends Component {
    static template = "shop_work_order.OrderCard";
    static components = { CopyPhone, CustomerDue, ItemSteps };
    static props = {
        card: Object,
        /** What the employee must do now: [{text, important}]. */
        alerts: Array,
        /** Name the stage on the card, in a list that mixes stages. */
        staged: { type: Boolean, optional: true },
        onOpen: Function,
    };

    get stage() {
        return stateLabel(this.props.card);
    }

    get isOpen() {
        return ["design", "approval", "workshop"].includes(this.props.card.state);
    }

    get phone() {
        return phoneBeside(this.props.card.partner, this.props.card.phone);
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

    /** Enter or Space on the card. The Copy button inside it has its own (the check of 24/12/2026). */
    onKey(ev) {
        if (ev.target === ev.currentTarget && ["Enter", " "].includes(ev.key)) {
            ev.preventDefault(); // Space would scroll the list
            this.props.onOpen();
        }
    }
}
