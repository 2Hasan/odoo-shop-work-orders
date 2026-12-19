/* Which open order does a delivery receipt belong to? (spec 7.1, criteria 39, 40 and 42) */
import { Component, useState } from "@odoo/owl";
import { Dialog } from "@web/core/dialog/dialog";
import { _t } from "@web/core/l10n/translation";
import { sprintf } from "@web/core/utils/strings";
import { makeAwaitable } from "@point_of_sale/app/store/make_awaitable_dialog";
import { callWo, formatDay } from "../common";
import { askYesNo } from "./ask";

/** "WO-00012 · Door sign, Stamp · Tomorrow 10:00": the number alone does not say which order it is. */
function describe(order) {
    return [order.name, order.items.map((item) => item.name).join(", "), formatDay(order.pickup)]
        .filter(Boolean).join(" · ");
}

/** A checklist of the customer's open orders. The payload is the list of chosen order ids. */
export class DeliveryOrdersPopup extends Component {
    static template = "shop_work_order.DeliveryOrdersPopup";
    static components = { Dialog };
    static props = { orders: Array, getPayload: Function, close: Function };

    setup() {
        this.state = useState({ chosen: {} });
    }

    get chosenIds() {
        return this.props.orders.map((order) => order.id).filter((id) => this.state.chosen[id]);
    }

    describe(order) {
        return describe(order);
    }

    answer(ids) {
        this.props.getPayload(ids);
        this.props.close();
    }
}

/**
 * Ask, then tell the server. An empty list of ids means a separate "Delivery Only" order.
 * Closed without an answer, the receipt stays in "Needs Action".
 * @returns {Promise<boolean>} true when the receipt was answered
 */
export async function assignDelivery(pos, dialog, posOrderId, orders) {
    let ids;
    if (orders.length === 1) {
        const yes = await askYesNo(dialog, _t("Delivery"), sprintf(_t("Is this delivery for %s?"), describe(orders[0])));
        ids = yes === undefined ? undefined : yes ? [orders[0].id] : [];
    } else {
        ids = await makeAwaitable(dialog, DeliveryOrdersPopup, { orders });
    }
    if (ids === undefined) {
        await callWo(pos, "wo_delivery_defer", [posOrderId]);
        return false;
    }
    await callWo(pos, "wo_delivery_apply", [posOrderId, ids, !ids.length]);
    return true;
}
