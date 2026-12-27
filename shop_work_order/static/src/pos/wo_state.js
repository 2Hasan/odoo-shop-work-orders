/* The POS state service: polls the server every 20 s (spec 10.5, 7.3, 7.5). */
import { reactive } from "@odoo/owl";
import { registry } from "@web/core/registry";
import { ConfirmationDialog } from "@web/core/confirmation_dialog/confirmation_dialog";
import { _t } from "@web/core/l10n/translation";
import { callWo, tellTrouble, troubleOver, woConfig } from "./common";
import { FollowupPopup } from "./dialogs/followup_popup";

const POLL_MS = 20000;
/** Room for the cart, the products and the orders side by side: a full HD screen, also at 125 %. */
const WIDE_SCREEN = "(min-width: 1500px)";

export const shopWorkOrderState = {
    dependencies: ["pos", "dialog", "ui"],
    start(env, { pos, dialog, ui }) {
        const wide = window.matchMedia(WIDE_SCREEN);
        const state = reactive({
            count: 0, alertCount: 0, summary: null, flash: false, loaded: false, wide: wide.matches, panelOpen: true,
        });
        wide.addEventListener("change", () => (state.wide = wide.matches));
        let handoverOpen = false;

        function sound() {
            const Ctx = window.AudioContext || window.webkitAudioContext;
            if (!Ctx) {
                return;
            }
            const ctx = new Ctx();
            const osc = ctx.createOscillator();
            osc.connect(ctx.destination);
            osc.start();
            osc.stop(ctx.currentTime + 0.25);
        }

        function flashAndSound() {
            state.flash = true;
            setTimeout(() => (state.flash = false), 2500);
            try {
                sound();
            } catch (error) {
                // Sound is best effort.
            }
        }

        /** An employee is at the counter and free: not on the locked screen, not taking a payment, and no
         *  dialog is open. Otherwise the question waits for the next poll. */
        const canAsk = () => pos.cashier && pos.mainScreen.component?.name === "ProductScreen"
            && ui.activeElement === document; // a dialog makes itself the active element

        async function checkHandover() {
            if (handoverOpen || !canAsk()) {
                return;
            }
            handoverOpen = true; // before the server answers: two refreshes must not open two dialogs
            let due = [];
            try {
                due = await callWo(pos, "wo_handover_due", [pos.config.id]);
            } finally {
                handoverOpen = Boolean(due.length) && canAsk();
            }
            if (!handoverOpen) {
                return;
            }
            const markAll = () => Promise.all(
                due.map((time) => callWo(pos, "wo_handover_mark", [pos.config.id, time]))
            );
            dialog.add(ConfirmationDialog, {
                title: _t("Shift Handover"),
                body: _t("Before you leave: is any customer waiting for something you haven't recorded?"),
                confirmLabel: _t("Record follow-up"),
                cancelLabel: _t("Everything is recorded"),
                confirm: async () => {
                    await markAll();
                    dialog.add(FollowupPopup, {});
                },
                cancel: markAll,
                dismiss: markAll,
            }, {
                // Also when the screen is locked while the question is open: it was not answered, so it comes back.
                onClose: () => (handoverOpen = false),
            });
        }

        async function refresh() {
            if (!pos.config || !pos.config.id) {
                return;
            }
            try {
                await woConfig(pos); // known before the first payment, so an offline POS can still use it
                const summary = await callWo(pos, "wo_orders_summary");
                // The number counts orders and cards. A new problem on an order that is late already does not
                // change it, and must be heard too (criterion 21).
                if (state.loaded && summary.alert_count > state.alertCount) {
                    flashAndSound();
                }
                state.loaded = true;
                state.count = summary.count;
                state.alertCount = summary.alert_count;
                state.summary = summary;
                await checkHandover();
                troubleOver("orders");
            } catch (error) {
                // The last state stays on the screen.
                tellTrouble(pos, "orders", _t("The list of orders cannot be updated. Tell the manager."), error);
            }
        }

        setTimeout(refresh, 1000);
        const timer = setInterval(refresh, POLL_MS);
        return { state, refresh, stop: () => clearInterval(timer) };
    },
};

registry.category("services").add("shop_work_order.state", shopWorkOrderState);
