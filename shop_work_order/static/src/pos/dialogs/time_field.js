/* A date and time with quick buttons that respect shop hours (spec 7.1, 7.2, 7.4, 9.1). */
import { Component, useState } from "@odoo/owl";
import { usePos } from "@point_of_sale/app/store/pos_hook";
import { callWo, errorMessage, formatDay, inputToUtc, utcToInput } from "../common";

export class WoTimeField extends Component {
    static template = "shop_work_order.TimeField";
    static props = { value: String, quickTimes: Array, onChange: Function };

    setup() {
        this.pos = usePos();
        this.state = useState({ outsideHours: false, moved: false, error: "" });
    }

    /** The chosen time in words. The field itself follows the browser's date order, often month first. */
    get chosen() {
        return formatDay(inputToUtc(this.props.value));
    }

    async quick(key) {
        this.state.error = "";
        try {
            const { time, moved } = await callWo(this.pos, "wo_quick_time", [key]);
            await this.update(utcToInput(time));
            this.state.moved = moved;
        } catch (error) {
            this.state.error = errorMessage(error);
        }
    }

    async update(value) {
        this.state.outsideHours = false;
        this.state.moved = false;
        this.props.onChange(value);
        const utc = inputToUtc(value);
        if (utc) {
            try {
                this.state.outsideHours = !(await callWo(this.pos, "wo_is_open", [utc]));
            } catch {
                // Offline: the warning is only advice, so the time is accepted without it.
            }
        }
    }
}
