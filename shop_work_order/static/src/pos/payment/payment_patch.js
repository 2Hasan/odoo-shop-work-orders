/* Payment checks for work orders: reminder, pickup time, customer, follow-up and delivery (spec 7.1, 7.2). */
import { patch } from "@web/core/utils/patch";
import { _t } from "@web/core/l10n/translation";
import { ConnectionLostError } from "@web/core/network/rpc";
import { AlertDialog } from "@web/core/confirmation_dialog/confirmation_dialog";
import { PaymentScreen } from "@point_of_sale/app/screens/payment_screen/payment_screen";
import { makeAwaitable } from "@point_of_sale/app/store/make_awaitable_dialog";
import { callWo, woConfig } from "../common";
import { askYesNo } from "../dialogs/ask";
import { assignDelivery } from "../dialogs/delivery_popup";
import { WorkOrderPopup } from "../dialogs/work_order_popup";

/** Lines being sold. Refund lines have a negative quantity and never concern work orders (spec 9.2). */
function soldLines(order) {
    return order.get_orderlines().filter((line) => line.qty > 0);
}

function hasDeliveryLine(order, config) {
    return Boolean(config.delivery_product_id) && soldLines(order).some(
        (line) => line.product_id.id === config.delivery_product_id);
}

function needsReminder(order, config) {
    const reminderIds = config.reminder_categ_ids || [];
    return reminderIds.length > 0 && soldLines(order).some((line) =>
        (line.product_id.pos_categ_ids || []).some((categ) => reminderIds.includes(categ.id ?? categ)));
}

patch(PaymentScreen.prototype, {
    async _isOrderValid(isForceValidate) {
        if (!(await this.woCheckOrder(this.currentOrder))) {
            return false;
        }
        return super._isOrderValid(...arguments);
    },

    /** The work-order questions before payment. Returns false to stop the validation. */
    async woCheckOrder(order) {
        const config = await woConfig(this.pos);
        let wantsWorkOrder = order.wo_requested;
        // One validation can check the order twice: the loyalty module does. "No" is asked once per payment.
        if (!wantsWorkOrder && this.woDeclined !== order.uuid && needsReminder(order, config)) {
            wantsWorkOrder = await askYesNo(
                this.dialog, _t("Work Order"), _t("Does this order need a work order?"));
            if (wantsWorkOrder === false) {
                this.woDeclined = order.uuid;
            }
        }
        // "Convert to Order" requests a work order without a time, and the server needs one.
        if (wantsWorkOrder && !order.wo_pickup_datetime) {
            const answer = await makeAwaitable(this.dialog, WorkOrderPopup, { order });
            if (answer === undefined) {
                return false;
            }
        }
        if ((order.wo_requested || hasDeliveryLine(order, config)) && !order.get_partner()) {
            this.dialog.add(AlertDialog, {
                title: _t("Customer required"),
                body: _t("A work order and a delivery need a customer. Choose a customer first."),
            });
            return false;
        }
        return true;
    },

    async _finalizeValidation() {
        const order = this.currentOrder;
        await super._finalizeValidation(...arguments);
        if (order && typeof order.id === "number") {
            try {
                await this.woAfterValidation(order);
            } catch (error) {
                // Offline: the server hook already keeps the delivery in "Needs Action" (spec 7.1).
                if (!(error instanceof ConnectionLostError)) {
                    throw error;
                }
            }
        }
    },

    async woAfterValidation(order) {
        const config = await woConfig(this.pos);
        if (hasDeliveryLine(order, config) && !order.wo_requested) {
            const orders = await callWo(this.pos, "wo_delivery_candidates", [order.id]);
            if (orders.length) {
                await assignDelivery(this.pos, this.dialog, order.id, orders);
            }
        }
        const partner = order.get_partner();
        if (partner && !order.wo_lead_ref && soldLines(order).length) {
            const card = await callWo(this.pos, "wo_open_card_for_partner", [partner.id]);
            if (card && (await askYesNo(this.dialog, _t("Follow-up"),
                _t("This customer has an open follow-up. Close it as won?")))) {
                // The follow-up became this receipt: what is written on it goes to the note for the workshop, unless
                // the Work Order dialog showed it already (the shop's request of 28/12/2026).
                const seen = order.uiState.woFollowupSeen === card;
                order.wo_note = (await callWo(this.pos, "wo_card_won", seen ? [card] : [card, order.id])) || order.wo_note;
            }
        }
    },
});
