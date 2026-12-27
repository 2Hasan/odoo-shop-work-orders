/* The work ticket for the cashier printer (spec 7.6). Printed on every send and on Reprint. */
import { Component } from "@odoo/owl";
import { nextArrow, pickupParts } from "../common";

export class WorkTicket extends Component {
    static template = "shop_work_order.WorkTicket";
    static props = { data: Object };

    get pickup() {
        return pickupParts(this.props.data.pickup);
    }

    get arrow() {
        return ` ${nextArrow()} `;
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
        return [...routes.values()].map((groups, index) => ({
            number: routes.size > 1 ? index + 1 : false,
            groups: [...groups.values()].map((stations) => `[${stations.join(" ‖ ")}]`),
        }));
    }

    /** The steps that have a file of their own. */
    stepFiles(item) {
        return item.steps.filter((step) => step.file_path);
    }
}
