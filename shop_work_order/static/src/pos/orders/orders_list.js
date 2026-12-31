/* The open orders: stage buttons, search, cards and follow-up actions (spec 7.3, decision D14).
 * The same list is shown beside the products (orders_panel.js) and in a dialog (orders_popup.js). */
import { Component, useState } from "@odoo/owl";
import { _t } from "@web/core/l10n/translation";
import { useService } from "@web/core/utils/hooks";
import { usePos } from "@point_of_sale/app/store/pos_hook";
import { makeAwaitable } from "@point_of_sale/app/store/make_awaitable_dialog";
import { SelectionPopup } from "@point_of_sale/app/utils/input_popups/selection_popup";
import { TextInputPopup } from "@point_of_sale/app/utils/input_popups/text_input_popup";
import { callWo, errorMessage, formatDay, isFinished, oneAtATime, phoneBeside, urgentOrders } from "../common";
import { CopyPhone } from "../copy_phone";
import { askYesNo, showDialog } from "../dialogs/ask";
import { assignDelivery } from "../dialogs/delivery_popup";
import { FollowupPopup } from "../dialogs/followup_popup";
import { OrderDetailsPopup } from "../dialogs/order_details_popup";
import { WorkOrderPopup } from "../dialogs/work_order_popup";
import { OrderCard } from "./order_card";

/** The stages an order passes through, in order. */
const ORDER_STAGES = [
    { key: "design", label: _t("Awaiting Design") },
    { key: "approval", label: _t("Awaiting Approval") },
    { key: "workshop", label: _t("In Workshop") },
    { key: "ready", label: _t("Ready") },
    // Ready delivery orders, apart from the shelf, beside Follow-ups (the shop's request of 19/12/2026).
    { key: "delivery", label: _t("Delivery") },
];
const NEEDS = { key: "needs", label: _t("Needs Action") };
const FOLLOWUPS = { key: "followups", label: _t("Follow-ups") };
const FINISHED = { key: "finished", label: _t("Finished Orders") };
/** Not a stage: the urgent orders of every stage, behind the red bar (the shop's request of 29/12/2026). */
const URGENT = "urgent";

export class OrdersList extends Component {
    static template = "shop_work_order.OrdersList";
    static components = { CopyPhone, OrderCard };
    /** onLeave: called when an action goes back to the sale, so a dialog can close. */
    static props = { onLeave: { type: Function, optional: true } };

    setup() {
        this.pos = usePos();
        this.dialog = useService("dialog");
        this.notification = useService("notification");
        this.service = useService("shop_work_order.state");
        this.shared = useState(this.service.state);
        this.state = useState({ stage: "all", query: "", results: null });
        this.once = oneAtATime();
        this.searches = 0;
    }

    // ----- what to show -----------------------------------------------------

    get alerts() {
        return this.shared.summary?.alerts || [];
    }

    get followups() {
        return this.shared.summary?.followups || [];
    }

    ordersIn(stage) {
        return this.shared.summary?.tabs?.[stage] || [];
    }

    get urgentOrders() {
        return urgentOrders(this.shared.summary);
    }

    /** They are the ones on the screen now. */
    get onlyUrgent() {
        return this.state.stage === URGENT && !this.state.results;
    }

    get stages() {
        const orders = ORDER_STAGES.map((stage) => ({ ...stage, count: this.ordersIn(stage.key).length }));
        const followups = { ...FOLLOWUPS, count: this.followups.length };
        const all = orders.reduce((total, stage) => total + stage.count, followups.count);
        return [
            { key: "all", label: _t("All"), count: all },
            { ...NEEDS, count: this.needsEntries.length },
            ...orders,
            followups,
        ];
    }

    /** One entry for each thing to act on: an order with two alerts is one card with two lines, and
     *  all the silent laptops are one line. */
    get needsEntries() {
        const orders = new Map(ORDER_STAGES.flatMap((stage) => this.ordersIn(stage.key)).map((o) => [o.id, o]));
        const followups = new Map(this.followups.map((card) => [card.id, card]));
        const entries = new Map();
        const entry = (key, values) => {
            if (!entries.has(key)) {
                entries.set(key, { key, alerts: [], ...values });
            }
            return entries.get(key);
        };
        for (const alert of this.alerts) {
            const line = { text: alert.text, important: alert.priority === 1 };
            if (alert.order_id) {
                const card = orders.get(alert.order_id) || {
                    id: alert.order_id, name: alert.subject, partner: alert.partner, pickup: alert.pickup, items: [],
                };
                entry(`order-${alert.order_id}`, { type: "order", card, staged: true }).alerts.push(line);
            } else if (alert.lead_id && followups.has(alert.lead_id)) {
                const card = followups.get(alert.lead_id);
                entry(`followup-${card.id}`, { type: "followup", card }).alerts.push(line);
            } else if (alert.device_id) {
                entry(`device-${alert.key}`, { type: "device", text: alert.text, names: [] }).names.push(alert.subject);
            } else if (alert.pos_order_id) {
                entry(`delivery-${alert.pos_order_id}`, { type: "delivery", alert });
            }
        }
        return [...entries.values()];
    }

    /** The cards under their headings. In the full list, every order and follow-up appears once. */
    get sections() {
        const needs = { ...NEEDS, entries: this.needsEntries };
        // What to do now is on the card in every list, not only under Needs Action.
        const due = new Map(needs.entries.map((item) => [item.key, item.alerts]));
        const entry = (type, card, staged = false) => {
            const key = `${type}-${card.id}`;
            return { key, type, card, staged, alerts: due.get(key) || [] };
        };
        if (this.state.results) {
            // What waits for someone comes first: a regular customer has many finished orders.
            const { orders, followups } = this.state.results;
            const found = (cards) => cards.map((card) => entry("order", card, true));
            return [
                { key: "results", entries: found(orders.filter((card) => !isFinished(card))) },
                { ...FOLLOWUPS, entries: followups.map((card) => entry("followup", card)) },
                { ...FINISHED, entries: found(orders.filter(isFinished)) },
            ].filter((section) => section.entries.length);
        }
        if (this.state.stage === URGENT) {
            const entries = this.urgentOrders.map((card) => entry("order", card, true));
            return entries.length ? [{ key: URGENT, entries }] : [];
        }
        const byStage = ORDER_STAGES.map((stage) => ({
            ...stage, entries: this.ordersIn(stage.key).map((card) => entry("order", card)),
        }));
        const followups = { ...FOLLOWUPS, entries: this.followups.map((card) => entry("followup", card)) };
        let sections = [needs, ...byStage, followups];
        if (this.state.stage === "all") {
            sections = sections.map((section) => (section === needs ? section : {
                ...section, entries: section.entries.filter((item) => !due.has(item.key)),
            }));
        } else {
            sections = sections.filter((section) => section.key === this.state.stage);
        }
        return sections.filter((section) => section.entries.length);
    }

    get emptyText() {
        if (!this.state.results && this.state.stage === "needs") {
            return _t("Nothing needs action right now.");
        }
        if (!this.state.results && this.state.stage === "followups") {
            return _t("No open follow-ups.");
        }
        return _t("No orders here.");
    }

    /** A list that is not complete says so (the check of 24/12/2026). */
    get missingText() {
        if (this.state.results) {
            const { more } = this.state.results;
            return more ? _t("%s more orders were found. Write more of the name or the number.", more) : "";
        }
        const whole = [NEEDS.key, FOLLOWUPS.key, URGENT].includes(this.state.stage);
        const hidden = whole ? 0 : this.shared.summary?.hidden_orders;
        return hidden ? _t("%s more open orders are not in this list. Use the search.", hidden) : "";
    }

    formatTime(value) {
        return formatDay(value);
    }

    phoneOf(card) {
        return phoneBeside(card.partner, card.phone);
    }

    // ----- stages and search -------------------------------------------------

    selectStage(key) {
        this.state.stage = key;
        this.state.query = "";
        this.state.results = null;
    }

    /** A second tap on the red bar brings the whole list back. */
    toggleUrgent() {
        this.selectStage(this.onlyUrgent ? "all" : URGENT);
    }

    onSearchInput() {
        if (!this.state.query.trim()) {
            this.state.results = null; // the field was emptied
        }
    }

    onSearchKey(ev) {
        if (ev.key === "Enter") {
            ev.target.blur(); // the next barcode goes to the sale, not into this field
            this.search();
        }
    }

    async search() {
        const query = this.state.query.trim();
        const turn = ++this.searches;
        try {
            const results = query ? await callWo(this.pos, "wo_find", [query]) : null;
            if (turn === this.searches) { // not an earlier search that was answered later
                this.state.results = results;
            }
        } catch (error) {
            this.notification.add(errorMessage(error), { type: "danger" });
        }
    }

    // ----- actions -------------------------------------------------------------

    /** Run a server action, report its error, then refresh the lists. */
    async run(action) {
        try {
            await action();
        } catch (error) {
            this.notification.add(errorMessage(error), { type: "danger" });
        }
        await this.refresh();
    }

    async refresh() {
        await this.service.refresh();
        if (this.state.results) {
            await this.search();
        }
    }

    openOrder(id) {
        return showDialog(this.dialog, OrderDetailsPopup, { workOrderId: id, onChange: () => this.refresh() });
    }

    /** A delivery receipt that nobody has assigned yet (criterion 42). */
    async openDelivery(alert) {
        await this.run(async () => {
            const orders = await callWo(this.pos, "wo_delivery_candidates", [alert.pos_order_id]);
            await assignDelivery(this.pos, this.dialog, alert.pos_order_id, orders);
        });
    }

    // ----- follow-up cards (spec 7.2) --------------------------------------

    followup(card) {
        return showDialog(this.dialog, FollowupPopup, { card, onSaved: () => this.refresh() });
    }

    async findPartner(id) {
        const partners = this.pos.models["res.partner"];
        if (id && !partners.get(id)) {
            // The POS loads only part of the customers; one created today is not among them.
            await this.pos.data.read("res.partner", [id]);
        }
        return id ? partners.get(id) : null;
    }

    /** Open a new POS order for the card (spec 7.2). The employee adds products and the pickup time. */
    async convert(card) {
        try {
            const partner = await this.findPartner(card.partner_id);
            const order = this.pos.add_new_order();
            if (partner) {
                order.set_partner(partner);
            }
            order.wo_requested = true;
            order.wo_lead_ref = card.id;
            order.wo_note = card.note;
            this.pos.showScreen("ProductScreen");
            this.props.onLeave?.();
        } catch (error) {
            this.notification.add(errorMessage(error), { type: "danger" });
        }
    }

    async sample(card) {
        const sample = { wo_note: card.note };
        const answer = await makeAwaitable(this.dialog, WorkOrderPopup, {
            order: sample,
            title: _t("Sample Work Order"),
        });
        if (!answer) {
            return;
        }
        await this.run(async () => {
            await callWo(this.pos, "wo_sample_work_order", [
                card.id, sample.wo_pickup_datetime, sample.wo_note, sample.wo_urgent,
            ]);
            this.notification.add(_t("Sample work order created."), { type: "success" });
        });
    }

    /** What happened on the call, with quick answers; Discard records nothing (the shop's request of 19/12/2026). */
    async noReply(card) {
        const note = await makeAwaitable(this.dialog, TextInputPopup, {
            title: _t("No reply"),
            placeholder: _t("What happened? (optional)"),
            buttons: [_t("Did not answer"), _t("Phone switched off"), _t("Line busy")].map((label) => ({ label })),
        });
        if (note === undefined) {
            return;
        }
        await this.run(async () => {
            const { time, moved } = await callWo(this.pos, "wo_quick_time", ["tomorrow_10"]);
            const suggestClose = await callWo(this.pos, "wo_card_no_reply", [card.id, time, note.trim()]);
            // Nobody chose the time of the next call, and on a Thursday it is not tomorrow.
            const next = _t("Next follow-up: %s.", formatDay(time));
            this.notification.add([_t("No reply recorded."), next, moved].filter(Boolean).join(" "), { type: "info" });
            if (suggestClose && (await askYesNo(this.dialog, _t("Follow-up"), _t("Close as “No reply”?")))) {
                await callWo(this.pos, "wo_card_close_no_reply", [card.id]);
            }
        });
    }

    async closeCard(card) {
        await this.run(async () => {
            const reasons = await callWo(this.pos, "wo_lost_reasons");
            const choice = await makeAwaitable(this.dialog, SelectionPopup, {
                title: _t("Lost reason"),
                list: reasons.map((reason) => ({
                    id: reason.id, label: reason.name, isSelected: false, item: reason.id,
                })),
            });
            if (choice) {
                await callWo(this.pos, "wo_card_close", [card.id, choice]);
            }
        });
    }
}
