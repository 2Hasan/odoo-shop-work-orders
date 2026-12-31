/* The 'Work Order' and 'Follow-up' buttons on the product screen (spec 7.1, 7.2). */
import { Component } from "@odoo/owl";
import { usePos } from "@point_of_sale/app/store/pos_hook";
import { ControlButtons } from "@point_of_sale/app/screens/product_screen/control_buttons/control_buttons";
import { useService } from "@web/core/utils/hooks";
import { patch } from "@web/core/utils/patch";
import { _t } from "@web/core/l10n/translation";
import { formatDay, oneAtATime } from "../common";
import { showDialog } from "../dialogs/ask";
import { WorkOrderPopup } from "../dialogs/work_order_popup";
import { FollowupPopup } from "../dialogs/followup_popup";

export class OrderButtons extends Component {
    static template = "shop_work_order.OrderButtons";
    static props = {};

    setup() {
        this.pos = usePos();
        this.dialog = useService("dialog");
        this.once = oneAtATime();
    }

    get isRequested() {
        return Boolean(this.pos.get_order()?.wo_requested);
    }

    get urgent() {
        return this.isRequested && this.pos.get_order().wo_urgent;
    }

    get label() {
        const order = this.pos.get_order();
        const pickup = order?.wo_requested && formatDay(order.wo_pickup_datetime);
        return [_t("Work Order"), pickup].filter(Boolean).join(" · ");
    }

    openWorkOrder() {
        this.once(() => showDialog(this.dialog, WorkOrderPopup, { order: this.pos.get_order() }));
    }

    openFollowup() {
        this.once(() => showDialog(this.dialog, FollowupPopup, {}));
    }
}

patch(ControlButtons, {
    components: { ...ControlButtons.components, OrderButtons },
});
