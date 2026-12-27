/* Dialogs that are waited for. */
import { _t } from "@web/core/l10n/translation";
import { ConfirmationDialog } from "@web/core/confirmation_dialog/confirmation_dialog";

/** Opens a dialog; the promise ends when it is closed. */
export function showDialog(dialog, component, props) {
    return new Promise((resolve) => dialog.add(component, props, { onClose: resolve }));
}

/** A question. Resolves to true (Yes), false (No) or undefined (closed without an answer). */
export function askYesNo(dialog, title, body) {
    return new Promise((resolve) => {
        dialog.add(
            ConfirmationDialog,
            {
                title,
                body,
                confirmLabel: _t("Yes"),
                cancelLabel: _t("No"),
                confirm: () => resolve(true),
                cancel: () => resolve(false),
                dismiss: () => resolve(undefined),
            },
            { onClose: () => resolve(undefined) }
        );
    });
}
