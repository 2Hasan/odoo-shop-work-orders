/* The customer's number with a Copy button (the shop's request of 19/12/2026). */
import { Component } from "@odoo/owl";
import { _t } from "@web/core/l10n/translation";
import { useService } from "@web/core/utils/hooks";

/** Copy a text. A server reached over plain http (http://192.168…) gets no clipboard API from the browser,
 *  so a hidden text area beside the button is copied instead, as on the station page. Returns true when the
 *  text was copied. */
export async function copyText(value, near) {
    if (navigator.clipboard && window.isSecureContext) {
        try {
            await navigator.clipboard.writeText(value);
            return true;
        } catch {
            // refused by the browser: the text area below
        }
    }
    const area = document.createElement("textarea");
    area.value = value;
    area.setAttribute("readonly", "");
    area.style.position = "fixed";
    area.style.opacity = "0";
    // Inside the open dialog, which keeps the focus to itself.
    (near || document.body).appendChild(area);
    area.select();
    let copied = false;
    try {
        copied = document.execCommand("copy");
    } catch {
        copied = false;
    }
    area.remove();
    return copied;
}

export class CopyPhone extends Component {
    static template = "shop_work_order.CopyPhone";
    static props = {
        phone: String,
        /** False where the number is already the customer's name beside it. */
        showNumber: { type: Boolean, optional: true },
    };
    static defaultProps = { showNumber: true };

    setup() {
        this.notification = useService("notification");
    }

    /** On a card the button copies; it does not open the order. */
    async copy(ev) {
        ev.stopPropagation();
        const copied = await copyText(this.props.phone, ev.currentTarget.parentElement);
        if (copied) {
            this.notification.add(_t("Number copied"), { type: "success" });
        } else {
            this.notification.add(_t("The number could not be copied. Select it and copy it by hand."), {
                type: "warning",
            });
        }
    }
}
