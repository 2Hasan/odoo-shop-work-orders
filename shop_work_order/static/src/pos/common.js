/* Shared helpers for the POS work-order screens (spec 7.1–7.7). Server calls follow decision D9. */
import { deserializeDateTime, serializeDateTime } from "@web/core/l10n/dates";
import { _t } from "@web/core/l10n/translation";

// Odoo 18 exposes luxon as a global (see web/static/src/core/l10n/dates.js), not as an ES module.
const { DateTime } = luxon;

// For ar_001 Odoo makes luxon write Arabic-Indic digits. A datetime-local input accepts only Latin
// digits, and the ticket must use them too (spec 7.6, 15.1), so every format here asks for Latin.
const LATIN = { numberingSystem: "latn" };

/** Call a method of shop.work.pos (the POS service layer). */
export function callWo(pos, method, args = [], kwargs = {}) {
    return pos.data.call("shop.work.pos", method, args, kwargs);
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

export const STATE_LABELS = {
    design: _t("Awaiting Design"),
    approval: _t("Awaiting Customer Approval"),
    workshop: _t("In Workshop"),
    ready: _t("Ready"),
    done: _t("Done"),
    cancel: _t("Cancelled"),
};

/** The server settings the payment screen needs. The last known values are used when offline. */
export async function woConfig(pos) {
    if (!pos.shopWorkOrderConfig) {
        try {
            pos.shopWorkOrderConfig = await callWo(pos, "wo_config");
        } catch {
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
    return (error && error.data && error.data.message) || (error && error.message) || _t("Something went wrong.");
}
