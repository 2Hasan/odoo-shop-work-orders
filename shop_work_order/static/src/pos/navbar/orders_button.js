/* The one Navbar button that shows the number of items needing action (spec 7.3). On the product screen of
 * a wide display it hides and shows the orders beside the products; elsewhere it opens them as a dialog. */
import { Component, useState } from "@odoo/owl";
import { Navbar } from "@point_of_sale/app/navbar/navbar";
import { usePos } from "@point_of_sale/app/store/pos_hook";
import { patch } from "@web/core/utils/patch";
import { useService } from "@web/core/utils/hooks";
import { oneAtATime, urgentOrders } from "../common";
import { showDialog } from "../dialogs/ask";
import { OrdersPopup } from "../dialogs/orders_popup";

export class ShopWorkOrdersButton extends Component {
    static template = "shop_work_order.OrdersButton";
    static props = {};

    setup() {
        this.pos = usePos();
        this.service = useService("shop_work_order.state");
        this.dialog = useService("dialog");
        this.woState = useState(this.service.state); // redraws the number after each poll
        this.once = oneAtATime();
    }

    get count() {
        return this.woState.count;
    }

    get hasPanel() {
        return this.woState.wide && this.pos.mainScreen.component?.name === "ProductScreen";
    }

    /** Beside the products, the red bar of the list says it already. */
    get urgentCount() {
        return this.hasPanel && this.woState.panelOpen ? 0 : urgentOrders(this.woState.summary).length;
    }

    onClick() {
        this.service.refresh(); // show what was recorded since the last poll
        if (this.hasPanel) {
            this.woState.panelOpen = !this.woState.panelOpen;
        } else {
            this.once(() => showDialog(this.dialog, OrdersPopup, {}));
        }
    }
}

patch(Navbar, {
    components: { ...Navbar.components, ShopWorkOrdersButton },
});
