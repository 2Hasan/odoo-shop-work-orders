/* Order details by state, with the send dialog and the route builder (spec 7.4). */
import { Component, onWillStart, useEffect, useRef, useState } from "@odoo/owl";
import { Dialog } from "@web/core/dialog/dialog";
import { _t } from "@web/core/l10n/translation";
import { useService } from "@web/core/utils/hooks";
import { usePos } from "@point_of_sale/app/store/pos_hook";
import { makeAwaitable } from "@point_of_sale/app/store/make_awaitable_dialog";
import { SelectionPopup } from "@point_of_sale/app/utils/input_popups/selection_popup";
import { TextInputPopup } from "@point_of_sale/app/utils/input_popups/text_input_popup";
import {
    callWo, cleanFilePath, errorMessage, FOLLOWUP_TIMES, formatDay, formatLeft, inputToUtc, isFinished,
    isFutureLocal, nextArrow, oneAtATime, PICKUP_TIMES, stateLabel, utcToInput,
} from "../common";
import { CopyPhone } from "../copy_phone";
import { CustomerDue, ItemSteps } from "../orders/order_card";
import { WorkTicket } from "../ticket/work_ticket";
import { askYesNo } from "./ask";
import { WoTimeField } from "./time_field";

/** The actions that need a time: the payload field, the label and the quick buttons. */
const TIME_ACTIONS = {
    set_pickup: { field: "pickup_datetime", label: _t("Pickup Time"), quickTimes: PICKUP_TIMES },
    sent_to_customer: { field: "followup_at", label: _t("Next follow-up"), quickTimes: FOLLOWUP_TIMES },
    set_approval_followup: { field: "followup_at", label: _t("Next follow-up"), quickTimes: FOLLOWUP_TIMES },
    schedule_delivery: { field: "delivery_datetime", label: _t("Agreed delivery time"), quickTimes: PICKUP_TIMES },
};

/** Odoo closes every dialog when it shows one of these: nobody is at the till to answer a question. */
const IDLE_SCREENS = ["SaverScreen", "LoginScreen"];

let nextKey = 1;

function newStep(stationId, done = false) {
    return { key: nextKey++, station_id: stationId, done };
}

/** Steps or saved-route lines -> ordered groups of steps; one group runs in parallel. */
function toGroups(lines) {
    const groups = new Map();
    for (const line of lines) {
        if (!groups.has(line.group)) {
            groups.set(line.group, []);
        }
        const step = newStep(line.station_id, line.state === "done");
        // Only on loading: the path and the picture become a row of the item's file paths.
        step.file_path = line.file_path || "";
        step.image_thumb = line.image_thumb || false;
        step.serverId = line.state ? line.id : false; // a saved route has lines, not steps
        groups.get(line.group).push(step);
    }
    return [...groups.keys()].sort((a, b) => a - b).map((key) => groups.get(key));
}

function newRoute(groups = []) {
    return { key: nextKey++, groups };
}

/** The steps of an item -> its routes; each route runs on its own (the shop's request of 19/12/2026). */
function toRoutes(steps) {
    const routes = new Map();
    for (const step of steps) {
        const route = step.route || 1;
        routes.set(route, [...(routes.get(route) || []), step]);
    }
    const numbers = [...routes.keys()].sort((a, b) => a - b);
    return numbers.length ? numbers.map((number) => newRoute(toGroups(routes.get(number)))) : [newRoute()];
}

function toLines(groups) {
    return groups.flatMap((group, index) =>
        group.map((step) => ({ station_id: step.station_id, group: index + 1 })));
}

/** The same route for another item: nothing is finished there yet. */
function copyGroups(groups) {
    return groups.map((group) => group.map((step) => newStep(step.station_id)));
}

/** The picture of a design, made smaller for the network: at most 1920 pixels, as a JPEG.
 *  Returns {src, data} or false when the file is not a picture. */
async function shrinkImage(blob) {
    let bitmap;
    try {
        bitmap = await createImageBitmap(blob);
    } catch {
        return false;
    }
    const scale = Math.min(1, 1920 / Math.max(bitmap.width, bitmap.height));
    const canvas = document.createElement("canvas");
    canvas.width = Math.max(1, Math.round(bitmap.width * scale));
    canvas.height = Math.max(1, Math.round(bitmap.height * scale));
    const context = canvas.getContext("2d");
    context.fillStyle = "#fff"; // a transparent design stays readable as a JPEG
    context.fillRect(0, 0, canvas.width, canvas.height);
    context.drawImage(bitmap, 0, 0, canvas.width, canvas.height);
    const src = canvas.toDataURL("image/jpeg", 0.85);
    return { src, data: src.split(",")[1] };
}

const thumbSrc = (thumb) => `data:image/png;base64,${thumb}`;

/** A file path is for the whole item or for one step: "item" or "step:<key>". */
const WHOLE_ITEM = "item";
const stepTarget = (step) => `step:${step.key}`;

export class OrderDetailsPopup extends Component {
    static template = "shop_work_order.OrderDetailsPopup";
    static components = { CopyPhone, CustomerDue, Dialog, ItemSteps, WoTimeField };
    static props = {
        workOrderId: Number,
        close: Function,
        onChange: { type: Function, optional: true },
        getPayload: { type: Function, optional: true },
    };

    setup() {
        this.pos = usePos();
        this.dialog = useService("dialog");
        this.notification = useService("notification");
        this.printer = useService("printer");
        this.once = oneAtATime();
        this.printOnce = oneAtATime(); // apart: a slow printer does not keep the dialog open
        this.savedWork = ""; // the send dialog as the server has it
        this.env.dialogData.close = () => this.leave(); // the X and Escape
        this.state = useState({
            detail: null,
            routes: [],
            items: [],
            parallelKey: null, // the item whose next station joins its last group
            note: "",
            sourceQuery: "",
            timeAction: null,
            timeValue: "",
            partialIds: null, // the items ticked for a partial pickup, while it is open
            error: "",
            sendError: "", // beside the button "Send to Workshop"
        });
        // The message pushes its button down: in a long order both were out of sight.
        const send = useRef("send");
        useEffect((message) => {
            if (message) {
                send.el?.scrollIntoView({ block: "nearest" });
            }
        }, () => [this.state.sendError]);
        onWillStart(async () => {
            await this.load();
            this.state.routes = await callWo(this.pos, "wo_routes_list");
        });
    }

    async load() {
        const detail = await callWo(this.pos, "wo_order_detail", [this.props.workOrderId]);
        const before = this.state.detail;
        const itemsOf = (order) => JSON.stringify([order.items, order.file_path]);
        if (before?.can_send && detail.can_send && itemsOf(before) === itemsOf(detail)) {
            // Another button, such as Mark urgent: what is typed in the send dialog stays (the check of 24/12/2026).
            this.state.detail = detail;
            return;
        }
        if (before && detail.can_send && this.hasTyped) {
            this.notification.add(_t("Someone else changed the items of this order. They are shown as saved."), {
                type: "warning",
            });
        }
        this.state.detail = detail;
        this.state.parallelKey = null;
        this.state.items = detail.items.map((item) => {
            const routes = toRoutes(item.steps);
            // The dialog has no path for the whole order any more (the shop's request of 19/12/2026): one saved
            // there before is shown on each item, and saved there.
            const itemPath = item.file_path || detail.file_path;
            // A picture already saved is not sent again: the row says where it is.
            const files = itemPath || item.image_thumb ? [this.newFile(itemPath || "", WHOLE_ITEM,
                item.image_thumb && { src: thumbSrc(item.image_thumb), fromItem: true })] : [];
            for (const step of routes.flatMap((route) => route.groups.flat())) {
                if (step.file_path || step.image_thumb) {
                    files.push(this.newFile(step.file_path, stepTarget(step),
                        step.image_thumb && { src: thumbSrc(step.image_thumb), fromStep: step.serverId }));
                }
            }
            return this.newItem({
                id: item.id,
                name: item.name,
                qty: item.qty,
                customer_note: item.customer_note,
                product_id: item.product_id,
                locked: item.locked,
                routes,
                files,
            });
        });
        this.savedWork = this.workText();
    }

    newItem(values) {
        return {
            key: nextKey++,
            id: false,
            name: "",
            qty: 1,
            customer_note: false,
            product_id: false,
            locked: false, // sold on the receipt: the name and quantity stay as sold
            routes: [newRoute()],
            files: [],
            ...values,
        };
    }

    newFile(path, target, image = false) {
        return { key: nextKey++, path, target, image };
    }

    get card() {
        return this.state.detail.card;
    }

    /** The order and its customer, for a question about it. */
    get orderText() {
        return [this.card.name, this.card.partner || _t("No customer")].join(" · ");
    }

    get titleText() {
        return this.card.pressing ? [_t("Urgent"), this.orderText].join(" · ") : this.orderText;
    }

    get stateLabel() {
        return stateLabel(this.card);
    }

    get arrow() {
        return nextArrow();
    }

    get isOpen() {
        return !isFinished(this.card);
    }

    get stations() {
        return this.state.detail.stations;
    }

    formatTime(value) {
        return formatDay(value);
    }

    /** "in 3 hours", while the work is not finished. */
    get left() {
        return ["design", "approval", "workshop"].includes(this.card.state) ? formatLeft(this.card.pickup) : "";
    }

    // ----- actions ----------------------------------------------------------

    /** Run server work, then reload. Returns false and shows the message when the server refuses: at the top, or
     *  beside the button "Send to Workshop" (place "sendError"). */
    async run(work, place = "error") {
        this.state.error = "";
        this.state.sendError = "";
        try {
            await work();
            await this.load();
        } catch (error) {
            this.state[place] = errorMessage(error);
            return false;
        }
        if (this.props.onChange) {
            this.props.onChange();
        }
        return true;
    }

    act(action, payload = {}) {
        return this.run(() => callWo(this.pos, "wo_pos_action", [this.props.workOrderId, action, payload]));
    }

    /** A button that only tells the server. */
    tell(action, payload) {
        this.once(() => this.act(action, payload));
    }

    /** The order leaves the shop. One tap on the wrong order closed it, so the question names the order and the
     *  customer (the check of 24/12/2026). */
    async handOver(action, question) {
        if (await askYesNo(this.dialog, this.orderText, question)) {
            await this.act(action);
        }
    }

    pickedUp() {
        return this.handOver("picked_up", _t("Did the customer take the order?"));
    }

    delivered() {
        return this.handOver("delivered", _t("Did the order reach the customer?"));
    }

    get timeAction() {
        return TIME_ACTIONS[this.state.timeAction];
    }

    askTime(action) {
        this.state.error = "";
        this.state.timeAction = action;
        this.state.timeValue = action === "set_pickup" ? utcToInput(this.card.pickup) : "";
    }

    setTime(value) {
        this.state.timeValue = value;
    }

    cancelTime() {
        this.state.timeAction = null;
    }

    async confirmTime() {
        if (!isFutureLocal(this.state.timeValue)) {
            this.state.error = _t("Choose a time in the future.");
            return;
        }
        const payload = { [this.timeAction.field]: inputToUtc(this.state.timeValue) };
        if (await this.act(this.state.timeAction, payload)) {
            this.state.timeAction = null;
        }
    }

    get alertedText() {
        return _t("The workshop was alerted at %s.", this.card.workshop_alert);
    }

    /** What the customer pays before the order leaves the shop (the shop's request of 19/12/2026). */
    get owedText() {
        return _t(
            "On the customer's account: %s. Take the payment first: customer list, Settle due accounts.",
            this.env.utils.formatCurrency(this.state.detail.owed)
        );
    }

    // ----- a part picked up first (the shop's request of 19/12/2026) -----------------------

    /** Every finished item is ticked: most of the time the customer takes all of them. */
    startPartial() {
        this.state.partialIds = this.state.detail.partial_items.map((part) => part.id);
    }

    togglePartial(id) {
        const ids = this.state.partialIds;
        this.state.partialIds = ids.includes(id) ? ids.filter((other) => other !== id) : [...ids, id];
    }

    cancelPartial() {
        this.state.partialIds = null;
    }

    async confirmPartial() {
        if (await this.act("partial_pickup", { item_ids: this.state.partialIds })) {
            this.state.partialIds = null;
        }
    }

    async requestChanges() {
        if (this.hasTyped) {
            // The send dialog closes until the next approval: what was typed in it is saved first.
            this.state.error = this.problemIn(this.filledItems);
            if (this.state.error || !(await this.run(() => this.saveItems()))) {
                return;
            }
        }
        if (await this.act("changes_requested", { note: this.state.note })) {
            this.state.note = "";
        }
    }

    async cancelOrder() {
        const question = _t("Cancel this work order? This cannot be undone from the POS.");
        if (await askYesNo(this.dialog, _t("Cancel work order"), question)) {
            await this.act("cancel");
        }
    }

    async previouslyApproved() {
        this.state.error = "";
        let found = [];
        try {
            found = await callWo(this.pos, "wo_search_approved", [this.props.workOrderId, this.state.sourceQuery]);
        } catch (error) {
            this.state.error = errorMessage(error);
            return;
        }
        if (!found.length) {
            this.state.error = _t("No earlier order that was approved matches this.");
            return;
        }
        const sourceId = await makeAwaitable(this.dialog, SelectionPopup, {
            title: _t("Previously Approved"),
            list: found.map((order) => ({
                id: order.id,
                label: [order.name, order.partner, formatDay(order.pickup)].filter(Boolean).join(" · "),
                isSelected: false,
                item: order.id,
            })),
        });
        if (sourceId) {
            await this.act("previously_approved", { source_id: sourceId });
        }
    }

    // ----- items in the send dialog -------------------------------------------

    hasDone(item) {
        return item.routes.some((route) => this.routeDone(route));
    }

    hasStations(item) {
        return item.routes.some((route) => route.groups.length);
    }

    nameOf(item) {
        const place = this.state.items.findIndex((other) => other.key === item.key) + 1;
        return item.name.trim() || _t("Item %s", place);
    }

    /** An order from a receipt: its items are what was sold, nothing is added or deleted. */
    get soldOrder() {
        return this.state.items.some((item) => item.locked);
    }

    addItem() {
        this.state.items.push(this.newItem({}));
    }

    deleteItem(index) {
        this.state.items.splice(index, 1);
    }

    // ----- routes of an item ------------------------------------------------------

    routeDone(route) {
        return route.groups.some((group) => this.groupDone(group));
    }

    addRoute(item) {
        item.routes.push(newRoute());
    }

    removeRoute(item, index) {
        item.routes.splice(index, 1);
    }

    // ----- file paths of an item ---------------------------------------------------

    /** What a file path can be linked to: the whole item, or one step of one of its routes. */
    fileTargets(item) {
        const targets = [{ value: WHOLE_ITEM, label: _t("Whole item") }];
        item.routes.forEach((route, index) => {
            for (const step of route.groups.flat()) {
                const station = this.stationOf(step.station_id).name;
                targets.push({
                    value: stepTarget(step),
                    label: item.routes.length > 1 ? `${_t("Route")} ${index + 1} · ${station}` : station,
                });
            }
        });
        return targets;
    }

    /** One path per target: the targets other rows already have are not offered again. */
    targetTaken(item, file, value) {
        return item.files.some((other) => other.key !== file.key && other.target === value);
    }

    addFile(item) {
        const free = this.fileTargets(item).find((target) => !item.files.some((file) => file.target === target.value));
        item.files.push(this.newFile("", free ? free.value : ""));
    }

    removeFile(item, index) {
        item.files.splice(index, 1);
    }

    isFilled(file) {
        return Boolean(cleanFilePath(file.path) || file.image);
    }

    /** A path or a picture whose step was deleted: it belongs to nothing. */
    hasLooseFile(item) {
        const targets = this.fileTargets(item).map((target) => target.value);
        return item.files.some((file) => this.isFilled(file) && !targets.includes(file.target));
    }

    // ----- the picture of each path (the shop's request of 19/12/2026) -----------------

    async setImage(file, blob) {
        const image = await shrinkImage(blob);
        if (image) {
            file.image = image;
        } else {
            this.state.error = _t("This file is not a picture.");
        }
    }

    pickImage(file, ev) {
        const blob = ev.target.files && ev.target.files[0];
        ev.target.value = ""; // the same file can be picked again after Delete
        if (blob) {
            this.setImage(file, blob);
        }
    }

    /** Ctrl+V in the path field with a picture on the clipboard: the picture, not its name. */
    pasteImage(file, ev) {
        const blob = [...((ev.clipboardData && ev.clipboardData.files) || [])].find((f) => f.type.startsWith("image/"));
        if (blob) {
            ev.preventDefault();
            this.setImage(file, blob);
        }
    }

    removeImage(file) {
        file.image = false;
    }

    /** The payload fields of a target's picture: new, kept where it was, or none. */
    imageFields(item, target) {
        const file = item.files.find((row) => row.target === target && row.image);
        const image = file ? file.image : false;
        if (image && image.data) {
            return { preview_image: image.data };
        }
        if (image && image.fromItem) {
            return { image_from_item: true };
        }
        if (image && image.fromStep) {
            return { image_from_step: image.fromStep };
        }
        return {};
    }

    pathFor(item, target) {
        const file = item.files.find((row) => row.target === target && cleanFilePath(row.path));
        return file ? cleanFilePath(file.path) : false;
    }

    // ----- route builder --------------------------------------------------------

    stationOf(id) {
        return this.stations.find((station) => station.id === id) || { name: "", color: 0 };
    }

    toggleParallel(route) {
        this.state.parallelKey = this.state.parallelKey === route.key ? null : route.key;
    }

    /** Each tap adds a new group; after "‖ Parallel" the station joins the last group. */
    addStation(route, stationId) {
        const last = route.groups[route.groups.length - 1];
        if (this.state.parallelKey === route.key && last) {
            if (!last.some((step) => step.station_id === stationId)) {
                last.push(newStep(stationId));
            }
        } else {
            route.groups.push([newStep(stationId)]);
        }
        this.state.parallelKey = null;
    }

    groupDone(group) {
        return group.some((step) => step.done);
    }

    removeGroup(route, index) {
        route.groups.splice(index, 1);
    }

    canMoveEarlier(route, index) {
        return index > 0 && !this.groupDone(route.groups[index]) && !this.groupDone(route.groups[index - 1]);
    }

    moveEarlier(route, index) {
        const [group] = route.groups.splice(index, 1);
        route.groups.splice(index - 1, 0, group);
    }

    /** Every route of this item, for the other items that have nothing finished. */
    sameRouteForAll(item) {
        for (const other of this.state.items) {
            if (other.key !== item.key && !this.hasDone(other)) {
                other.routes = item.routes.map((route) => newRoute(copyGroups(route.groups)));
            }
        }
    }

    async pickRoute(route) {
        const lines = await makeAwaitable(this.dialog, SelectionPopup, {
            title: _t("Saved Routes"),
            list: this.state.routes.map((route) => ({
                id: route.id, label: route.name, isSelected: false, item: route.lines,
            })),
        });
        if (lines) {
            route.groups = toGroups(lines);
        }
    }

    async saveRoute(route) {
        const name = await makeAwaitable(this.dialog, TextInputPopup, { title: _t("Save as route") });
        if (name && name.trim()) {
            this.state.error = "";
            try {
                await callWo(this.pos, "wo_route_save", [name.trim(), toLines(route.groups)]);
                this.state.routes = await callWo(this.pos, "wo_routes_list");
            } catch (error) {
                this.state.error = errorMessage(error);
            }
        }
    }

    // ----- save, send and print -------------------------------------------------

    /** The items, without the rows of "Add item" that are still empty. */
    get filledItems() {
        return this.state.items.filter((item) => item.id || item.name.trim() || this.hasStations(item)
            || item.files.some((file) => this.isFilled(file)));
    }

    itemsPayload(items) {
        return items.map((item) => ({
            id: item.id,
            name: item.name.trim(),
            qty: Number(item.qty),
            product_id: item.product_id || false,
            file_path: this.pathFor(item, WHOLE_ITEM),
            ...this.imageFields(item, WHOLE_ITEM),
            steps: item.routes.flatMap((route, routeIndex) => route.groups.flatMap((group, index) =>
                group.map((step) => ({
                    station_id: step.station_id,
                    route: routeIndex + 1,
                    group: index + 1,
                    file_path: this.pathFor(item, stepTarget(step)),
                    ...this.imageFields(item, stepTarget(step)),
                })))),
        }));
    }

    workText() {
        return JSON.stringify(this.itemsPayload(this.filledItems));
    }

    /** Something was typed in the send dialog since it was read or saved. */
    get hasTyped() {
        return this.state.detail.can_send
            && (this.workText() !== this.savedWork || this.state.items.some((item) => this.hasLooseFile(item)));
    }

    /** Why these items cannot be saved, or "". */
    problemIn(items) {
        for (const item of items) {
            if (!item.locked && !(item.name.trim() && Number(item.qty) > 0)) {
                return _t("%s: write the description and the quantity.", this.nameOf(item));
            }
            if (this.hasLooseFile(item)) {
                return _t("%s: choose the step of each file path.", this.nameOf(item));
            }
        }
        return "";
    }

    /** Why the order cannot be sent, or "". The message names the item (the check of 24/12/2026). */
    get sendProblem() {
        const { items } = this.state;
        if (!items.length) {
            return _t("Add at least one item before sending to the workshop.");
        }
        const idle = items.filter((item) => !this.hasStations(item));
        // A sold item with no station is not workshop work, such as a design fee.
        const missing = idle.length === items.length ? idle : idle.filter((item) => !item.locked);
        if (missing.length) {
            return _t("Choose at least one station: %s", missing.map((item) => this.nameOf(item)).join(", "));
        }
        const unfinished = items.find((item) => item.routes.length > 1
            && item.routes.some((route) => !route.groups.length));
        if (unfinished) {
            return _t("%s: every route needs at least one station. Delete the empty route.", this.nameOf(unfinished));
        }
        return this.problemIn(items);
    }

    /** Save the send dialog without sending the order. */
    async saveItems() {
        await callWo(this.pos, "wo_save_items", [this.props.workOrderId, this.itemsPayload(this.filledItems)]);
        this.savedWork = this.workText();
    }

    /** Save what was typed before the dialog closes, and say that it is not sent. Returns why it cannot be saved,
     *  or "". */
    async saveTyped() {
        try {
            await this.saveItems();
        } catch (error) {
            return errorMessage(error);
        }
        const saved = _t("%s: the routes and file paths are saved, but not sent to the workshop yet.", this.card.name);
        this.notification.add(saved, { type: "warning" });
        this.props.onChange?.();
        return "";
    }

    /** Back, the X and Escape. The routes and paths typed here were lost (the check of 24/12/2026): they are saved,
     *  and the employee is asked when that is not possible. */
    async leave() {
        if (IDLE_SCREENS.includes(this.pos.mainScreen.component?.name)) {
            const typed = this.hasTyped;
            const loose = typed && this.problemIn(this.filledItems); // a path without a step is not saved
            const saving = typed && this.saveTyped();
            this.props.close();
            const problem = (await saving) || loose;
            if (problem) {
                const lost = _t("%s: what was typed could not be saved.", this.card.name);
                this.notification.add([lost, problem].join(" "), { type: "danger", sticky: true });
            }
        } else if (!this.leaving) {
            this.leaving = true;
            try {
                if (await this.mayLeave()) {
                    this.props.close();
                }
            } finally {
                this.leaving = false;
            }
        }
    }

    async mayLeave() {
        if (this.once.running) {
            await this.once.running; // the button just pressed; when it is refused, the message is read here
            if (this.state.error || this.state.sendError) {
                return false;
            }
        }
        const problem = this.hasTyped && (this.problemIn(this.filledItems) || (await this.saveTyped()));
        if (!problem) {
            return true;
        }
        const question = [problem, _t("What you typed here is lost if you close now.")].join("\n");
        return askYesNo(this.dialog, _t("Close without saving?"), question);
    }

    async sendToWorkshop() {
        this.state.error = "";
        this.state.sendError = this.sendProblem;
        if (this.state.sendError) {
            return;
        }
        // One server call: when the workshop checks refuse the order, nothing is saved half-way.
        const sent = await this.run(() => callWo(this.pos, "wo_save_and_send", [
            this.props.workOrderId, this.itemsPayload(this.state.items), false,
        ]), "sendError");
        if (!sent) {
            return;
        }
        if (this.card.state === "workshop") {
            this.printTicket();
        } else {
            // It came back from the workshop, and nothing was added: there is no work to print a ticket for.
            this.notification.add(_t("Every step was finished before, so the order is ready."), { type: "info" });
        }
    }

    printTicket() {
        return this.printOnce(async () => {
            try {
                const data = await callWo(this.pos, "wo_ticket_data", [this.props.workOrderId]);
                await this.printer.print(WorkTicket, { data }, { webPrintFallback: true });
            } catch (error) {
                this.state.error = errorMessage(error);
            }
        });
    }
}
