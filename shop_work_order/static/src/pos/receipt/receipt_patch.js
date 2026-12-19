/* Receipt: pickup time and work-order number for requested orders (spec 7.7). */
import { patch } from "@web/core/utils/patch";
import { PosOrder } from "@point_of_sale/app/models/pos_order";
import { pickupParts } from "../common";

patch(PosOrder.prototype, {
    export_for_printing(baseUrl, headerData) {
        const result = super.export_for_printing(...arguments);
        result.wo_requested = Boolean(this.wo_requested);
        result.wo_pickup = pickupParts(this.wo_pickup_datetime);
        result.wo_name = this.wo_name || false;
        return result;
    },
});
