/* The Orders screen as a dialog, where there is no room for it beside the products (spec 7.3). */
import { Component } from "@odoo/owl";
import { Dialog } from "@web/core/dialog/dialog";
import { OrdersList } from "../orders/orders_list";

export class OrdersPopup extends Component {
    static template = "shop_work_order.OrdersPopup";
    static components = { Dialog, OrdersList };
    static props = { close: Function, getPayload: { type: Function, optional: true } };
}
