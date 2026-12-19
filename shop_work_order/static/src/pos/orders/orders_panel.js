/* The open orders beside the products, on a screen with room for them (decision D14). */
import { Component, onMounted, useState } from "@odoo/owl";
import { ProductScreen } from "@point_of_sale/app/screens/product_screen/product_screen";
import { patch } from "@web/core/utils/patch";
import { useService } from "@web/core/utils/hooks";
import { OrderButtons } from "../buttons/wo_buttons";
import { OrdersList } from "./orders_list";

export class OrdersPanel extends Component {
    static template = "shop_work_order.OrdersPanel";
    static components = { OrdersList };
    static props = {};

    setup() {
        this.service = useService("shop_work_order.state");
        this.shared = useState(this.service.state);
        // Back from a receipt: the order just sold is in the list without waiting for the next poll.
        onMounted(() => this.service.refresh());
    }

    get isShown() {
        return this.shared.wide && this.shared.panelOpen;
    }
}

patch(ProductScreen, {
    components: { ...ProductScreen.components, OrderButtons, OrdersPanel },
});
