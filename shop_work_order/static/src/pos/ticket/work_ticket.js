/* The work ticket for the cashier printer (spec 7.6). Printed on every send and on Reprint. */
import { Component } from "@odoo/owl";
import { _t } from "@web/core/l10n/translation";
import { pickupParts } from "../common";

export class WorkTicket extends Component {
    static template = "shop_work_order.WorkTicket";
    static props = { data: Object };

    get pickup() {
        return pickupParts(this.props.data.pickup);
    }

    /** One line per route: "[Printing ‖ CO2 Laser] → [Gluing & Assembly]", one bracket per parallel group.
     * With several routes each line starts with "Route N:". */
    routesOf(item) {
        const routes = new Map();
        for (const step of item.steps) {
            const groups = routes.get(step.route) || new Map();
            groups.set(step.group, [...(groups.get(step.group) || []), step.station]);
            routes.set(step.route, groups);
        }
        const lines = [...routes.values()].map((groups) =>
            [...groups.values()].map((stations) => `[${stations.join(" ‖ ")}]`).join(" → "));
        return lines.length > 1 ? lines.map((line, index) => `${_t("Route")} ${index + 1}: ${line}`) : lines;
    }

    /** The steps that have a file of their own. */
    stepFiles(item) {
        return item.steps.filter((step) => step.file_path);
    }
}
