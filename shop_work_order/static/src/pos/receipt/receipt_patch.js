/* Receipt: pickup time and work-order number for requested orders (spec 7.7), and what the customer owes the shop. */
import { patch } from "@web/core/utils/patch";
import { PosOrder } from "@point_of_sale/app/models/pos_order";
import { PosStore } from "@point_of_sale/app/store/pos_store";
import { pickupParts } from "../common";

patch(PosOrder.prototype, {
    export_for_printing(baseUrl, headerData) {
        const result = super.export_for_printing(...arguments);
        result.wo_requested = Boolean(this.wo_requested);
        result.wo_pickup = pickupParts(this.wo_pickup_datetime);
        result.wo_name = this.wo_name || false;
        // Everything the customer owes, not only this receipt (the shop's request of 31/12/2026). The server adds it
        // to the sale: a receipt printed without a connection does not have it.
        result.wo_customer_due = this.wo_customer_due || false;
        return result;
    },
});

/** How long the paper waits for the amount. */
const DUE_TIMEOUT = 3000;

/** A receipt can be printed again days later: it says what the customer owes now. When the server does not answer, it is
 *  printed without the amount, which is better than an old one. */
async function readCustomerDue(pos, order) {
    if (typeof order?.id !== "number" || !order.partner_id) {
        return;
    }
    let timer;
    const late = new Promise((resolve, reject) => {
        timer = setTimeout(() => reject(new Error("no answer in time")), DUE_TIMEOUT);
    });
    try {
        await Promise.race([pos.data.read("pos.order", [order.id], ["wo_customer_due"]), late]);
    } catch {
        order.update({ wo_customer_due: false });
    } finally {
        clearTimeout(timer);
    }
}

patch(PosStore.prototype, {
    async printReceipt(options = {}) {
        // The order is chosen now: a till that prints by itself goes on to the next sale at once.
        const order = options.order || this.get_order();
        await readCustomerDue(this, order);
        return super.printReceipt({ ...options, order });
    },
});
