/* A Yes/No question. Closing it without an answer is a third result. */
import { _t } from "@web/core/l10n/translation";
import { ConfirmationDialog } from "@web/core/confirmation_dialog/confirmation_dialog";

/** Resolves to true (Yes), false (No) or undefined (closed without an answer). */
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
