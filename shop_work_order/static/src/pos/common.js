/* Shared helpers for the POS work-order screens (spec 7.1–7.7). Server calls follow decision D9. */
import { deserializeDateTime, serializeDateTime } from "@web/core/l10n/dates";
import { localization } from "@web/core/l10n/localization";
import { _t } from "@web/core/l10n/translation";
import { ConnectionLostError } from "@web/core/network/rpc";

// Odoo 18 exposes luxon as a global (see web/static/src/core/l10n/dates.js), not as an ES module.
const { DateTime } = luxon;

// For ar_001 Odoo makes luxon write Arabic-Indic digits. A datetime-local input accepts only Latin
// digits, and the ticket must use them too (spec 7.6, 15.1), so every format here asks for Latin.
const LATIN = { numberingSystem: "latn" };

/** Call a method of shop.work.pos (the POS service layer). */
export function callWo(pos, method, args = [], kwargs = {}) {
    return pos.data.call("shop.work.pos", method, args, kwargs);
}

/** A double tap is one tap: the second one opened the same dialog again, or did the work twice (the check of
 *  24/12/2026). Returns a function that runs `work`, unless an earlier one is still running: that one is
 *  `once.running`. */
export function oneAtATime() {
    const once = (work) => {
        once.running ??= (async () => work())().finally(() => (once.running = null));
        return once.running;
    };
    once.running = null;
    return once;
}

const IN_1H = { key: "in_1h", label: _t("In 1 hour") };
const IN_2H = { key: "in_2h", label: _t("In 2 hours") };
const IN_3H = { key: "in_3h", label: _t("In 3 hours") };
const TOMORROW = { key: "tomorrow_10", label: _t("Tomorrow 10 AM") };
const DAY_AFTER = { key: "day_after_10", label: _t("Day after tomorrow") };
const IN_3D = { key: "in_3d", label: _t("In 3 days") };

/** Pickup and delivery quick buttons (spec 7.1). */
export const PICKUP_TIMES = [IN_1H, IN_3H, TOMORROW, DAY_AFTER];
/** Follow-up quick buttons (spec 7.2). */
export const FOLLOWUP_TIMES = [IN_1H, IN_2H, TOMORROW, IN_3D];

/** The phone number, or "" when the customer is named by the same number, with or without the country code. */
export function phoneBeside(name, phone) {
    const digits = (text) => (text || "").replace(/\D/g, "");
    const isNumber = /^[\d\s()+.-]+$/.test(name || "");
    return isNumber && digits(name) && digits(phone).endsWith(digits(name)) ? "" : phone;
}

const STATE_LABELS = {
    design: _t("Awaiting Design"),
    approval: _t("Awaiting Customer Approval"),
    workshop: _t("In Workshop"),
    ready: _t("Ready"),
    done: _t("Done"),
    cancel: _t("Cancelled"),
};

/** The stage in words. Once the customer has approved, the order waits for us (the check of 24/12/2026). */
export function stateLabel(card) {
    return card.approved ? _t("Customer Approved") : STATE_LABELS[card.state];
}

/** The order has left the shop, or it was cancelled. */
export function isFinished(card) {
    return ["done", "cancel"].includes(card.state);
}

/** The orders of every stage that somebody has to hurry for, the first to be picked up first. The server sends every one
 *  of them, also when the shop has more open orders than the list holds. */
export function urgentOrders(summary) {
    const orders = Object.values(summary?.tabs || {}).flat().filter((card) => card.pressing);
    return orders.sort((a, b) => (a.pickup || "9").localeCompare(b.pickup || "9"));
}

/** The arrow to the next step, in the direction the page is read (the check of 24/12/2026). */
export function nextArrow() {
    return localization.direction === "rtl" ? "←" : "→";
}

/** What is wrong on the server now: key -> the function that takes its message away. */
const troubles = new Map();

/** Say what is wrong on the server, once, until it works again: it was hidden (the check of 24/12/2026).
 *  Odoo itself says when the connection is lost. */
export function tellTrouble(pos, key, text, error) {
    if (!troubles.has(key) && !(error instanceof ConnectionLostError)) {
        const message = [text, errorMessage(error)].join(" ");
        troubles.set(key, pos.notification.add(message, { type: "danger", sticky: true }));
    }
}

export function troubleOver(key) {
    troubles.get(key)?.();
    troubles.delete(key);
}

/** The server settings the payment screen needs. The last known values are used when offline. Without them the
 *  sale goes on, but the questions about work orders and deliveries are not asked. */
export async function woConfig(pos) {
    if (!pos.shopWorkOrderConfig) {
        try {
            pos.shopWorkOrderConfig = await callWo(pos, "wo_config");
            troubleOver("config");
        } catch (error) {
            tellTrouble(pos, "config", _t(
                "The work order settings cannot be read: this till asks nothing about work orders. Tell the manager."
            ), error);
            return {};
        }
    }
    return pos.shopWorkOrderConfig;
}

/** Server UTC string -> value for an <input type="datetime-local"> in the user's time zone. */
export function utcToInput(value) {
    return formatLocal(value, "yyyy-MM-dd'T'HH:mm");
}

/** Value of an <input type="datetime-local"> -> UTC string for the server. */
export function inputToUtc(value) {
    if (!value) {
        return false;
    }
    const local = DateTime.fromISO(value);
    return local.isValid ? serializeDateTime(local.toUTC()) : false;
}

/** True when a local datetime-local value is in the future (spec 7.1). */
export function isFutureLocal(value) {
    const local = DateTime.fromISO(value);
    return local.isValid && local > DateTime.now();
}

/** Display a server UTC string in the user's time zone. */
export function formatLocal(value, format) {
    if (!value) {
        return "";
    }
    return deserializeDateTime(value).toFormat(format, LATIN);
}

// Times are on the 12-hour clock, "3:00 PM", in Arabic "3:00 م" (the shop's request of 19/12/2026).
const CLOCK = "h:mm a";

/** The pickup time for paper: the day "Thursday 17/12/2026" and the hour "10:00 AM", or false without one. */
export function pickupParts(value) {
    return value ? { day: formatLocal(value, "cccc dd/MM/yyyy"), time: formatLocal(value, CLOCK) } : false;
}

/** "Today 3:00 PM", "Tomorrow 10:00 AM" or "Thursday 17/12 10:00 AM". */
export function formatDay(value) {
    if (!value) {
        return "";
    }
    const time = deserializeDateTime(value);
    const clock = time.toFormat(CLOCK, LATIN);
    const days = Math.round(time.startOf("day").diff(DateTime.now().startOf("day"), "days").days);
    // Odoo does not find a _t() inside a template literal when it collects the texts to translate.
    const names = { 0: _t("Today"), 1: _t("Tomorrow") };
    return `${names[days] || time.toFormat("cccc dd/MM", LATIN)} ${clock}`;
}

/** The time left in words, "in 3 hours" or "2 hours ago", with the plurals of the user's language
 *  (spec 7.3). "3:20" was read as a time of day. */
export function formatLeft(value) {
    return value ? deserializeDateTime(value).toRelative(LATIN) : "";
}

/** Same rule as the server (spec 7.4): strip whitespace and one pair of outer double quotes. */
export function cleanFilePath(value) {
    let result = (value || "").trim();
    if (result.length >= 2 && result[0] === '"' && result[result.length - 1] === '"') {
        result = result.slice(1, -1);
    }
    return result.trim();
}

/** The message of an RPC error, for a notification or an error line. */
export function errorMessage(error) {
    if (error instanceof ConnectionLostError) {
        return _t("No connection to the server. Try again in a moment.");
    }
    return (error && error.data && error.data.message) || (error && error.message) || _t("Something went wrong.");
}
