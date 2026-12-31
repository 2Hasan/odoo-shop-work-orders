/* The 'Work Order' button of a paid receipt, in Odoo's Orders screen (the shop's request of 28/12/2026). */
import { Component } from "@odoo/owl";
import { _t } from "@web/core/l10n/translation";
import { useService } from "@web/core/utils/hooks";
import { patch } from "@web/core/utils/patch";
import { PartnerList } from "@point_of_sale/app/screens/partner_list/partner_list";
import { TicketScreen } from "@point_of_sale/app/screens/ticket_screen/ticket_screen";
import { makeAwaitable } from "@point_of_sale/app/store/make_awaitable_dialog";
import { usePos } from "@point_of_sale/app/store/pos_hook";
import { callWo, errorMessage, oneAtATime } from "../common";
import { askYesNo, showDialog } from "../dialogs/ask";
import { OrderDetailsPopup } from "../dialogs/order_details_popup";
import { WorkOrderPopup } from "../dialogs/work_order_popup";

export class ReceiptButton extends Component {
    static template = "shop_work_order.ReceiptButton";
    static props = { receipt: Object };

    setup() {
        this.pos = usePos();
        this.dialog = useService("dialog");
        this.notification = useService("notification");
        this.service = useService("shop_work_order.state");
        this.once = oneAtATime();
    }

    /** A refund has nothing to make. */
    get hasSales() {
        return this.props.receipt.get_orderlines().some((line) => line.qty > 0);
    }

    get label() {
        return [_t("Work Order"), this.props.receipt.wo_name].filter(Boolean).join(" · ");
    }

    press() {
        return this.once(async () => {
            try {
                await this.openOrMake(this.props.receipt);
            } catch (error) {
                this.notification.add(errorMessage(error), { type: "danger" });
            }
        });
    }

    async openOrMake(receipt) {
        if (typeof receipt.id !== "number") {
            // Sold while the connection was down.
            throw new Error(_t("This receipt is not on the server yet. Try again in a moment."));
        }
        const { id, cancelled } = await callWo(this.pos, "wo_receipt_work_order", [receipt.id]);
        if (id) {
            await showDialog(this.dialog, OrderDetailsPopup, {
                workOrderId: id, onChange: () => this.service.refresh(),
            });
        } else if (!(await this.make(receipt, cancelled))) {
            return;
        }
        // The number for the button, and for the receipt when it is printed again.
        await this.pos.data.read("pos.order", [receipt.id]);
    }

    /** The questions of a sale with a work order. Resolves to true when the work order was made. */
    async make(receipt, cancelled) {
        if (cancelled && !(await askYesNo(this.dialog, _t("Work Order"),
            _t("The work order %s of this receipt was cancelled. Make a new one?", cancelled)))) {
            return false;
        }
        let customer = receipt.get_partner();
        if (!customer) {
            this.notification.add(_t("This receipt has no customer. Choose one for the work order."), { type: "info" });
            customer = await makeAwaitable(this.dialog, PartnerList);
            if (!customer) {
                return false;
            }
        }
        // The dialog writes the answers on what it is given: not on the receipt, which the server changes.
        const { wo_pickup_datetime, wo_urgent, wo_note } = receipt;
        const request = { wo_pickup_datetime, wo_urgent, wo_note, partner_id: customer };
        if (!(await makeAwaitable(this.dialog, WorkOrderPopup, { order: request }))) {
            return false;
        }
        const { name } = await callWo(this.pos, "wo_create_from_receipt", [
            receipt.id, request.wo_pickup_datetime, request.wo_urgent, request.wo_note, customer.id,
        ]);
        this.notification.add(_t("Work order %s created.", name), { type: "success" });
        this.service.refresh();
        return true;
    }
}

patch(TicketScreen, {
    components: { ...TicketScreen.components, ReceiptButton },
});
