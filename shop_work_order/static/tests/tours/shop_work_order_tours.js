/* POS tours for the work-order screens. Each tour is run by tests/test_pos_tours.py, which also
 * checks the result in the database.
 * The POS starts on its login screen: the register is opened first (as in
 * point_of_sale/static/tests/tours/utils/chrome_util.js). On small screens the control
 * buttons are inside the 'Actions' dialog (product_screen.xml renders ControlButtons only
 * when !ui.isSmall), so the tour opens that dialog when the buttons are not visible. */
import { registry } from "@web/core/registry";
import * as Chrome from "@point_of_sale/../tests/tours/utils/chrome_util";
import * as Dialog from "@point_of_sale/../tests/tours/utils/dialog_util";
import * as PartnerList from "@point_of_sale/../tests/tours/utils/partner_list_util";
import * as PaymentScreen from "@point_of_sale/../tests/tours/utils/payment_screen_util";
import * as ProductScreen from "@point_of_sale/../tests/tours/utils/product_screen_util";
import * as ReceiptScreen from "@point_of_sale/../tests/tours/utils/receipt_screen_util";
import * as TicketScreen from "@point_of_sale/../tests/tours/utils/ticket_screen_util";

/* The same flow runs in both languages (criterion 49). Arabic terms: spec 15.2. */
const ENGLISH = {
    orders: "Orders",
    followup: "Follow-up",
    workOrder: "Work Order",
    tomorrow: "Tomorrow 10 AM",
    customerRequired: "Customer required",
    pickup: "Pickup",
};
const ARABIC = {
    orders: "الطلبات",
    followup: "متابعة",
    workOrder: "أمر عمل",
    tomorrow: "غداً الساعة 10 صباحاً",
    customerRequired: "العميل مطلوب",
    pickup: "الاستلام",
};

const ACTIVE = ".modal:not(.o_inactive_modal)";

function addTour(name, steps) {
    registry.category("web_tour.tours").add(name, { test: true, steps: () => steps().flat(Infinity) });
}

const click = (trigger) => ({ content: `click ${trigger}`, trigger, run: "click" });
const see = (trigger) => ({ content: `see ${trigger}`, trigger });
const edit = (trigger, value) => ({ content: `type in ${trigger}`, trigger, run: `edit ${value}` });

/** No text in the selector: the same step works in every language. */
const openRegister = () => [Chrome.startPoS(), click(`${ACTIVE} .modal-footer .btn-primary`)];

const showControlButtons = () => ({
    trigger: ".wo-followup-button, .mobile-more-button",
    run: () => {
        if (!document.querySelector(".wo-followup-button")) {
            document.querySelector(".mobile-more-button").click();
        }
    },
});

const dialogTitle = (title) => see(`${ACTIVE} .modal-title:contains("${title}")`);
const dialogButton = (label) => click(`${ACTIVE} button:contains("${label}")`);
const closeDialog = () => click(`${ACTIVE} .btn-close`);

function expectTrue(what, ok) {
    if (!ok) {
        throw new Error(`Wrong: ${what}`);
    }
}

/** Press a quick-time button and wait until the date field holds a valid value.
 *  The browser leaves the field empty when the value is not valid, for example with Arabic-Indic
 *  digits. Tour selectors cannot read a datetime-local field, so this step reads it itself. */
const quickTime = (label) => [
    dialogButton(label),
    {
        content: "the date field accepted the time",
        trigger: `${ACTIVE} input[type="datetime-local"]`,
        run: async () => {
            const field = () => document.querySelector(`${ACTIVE} input[type="datetime-local"]`);
            for (let tries = 0; tries < 100 && !field()?.value; tries++) {
                await new Promise((resolve) => setTimeout(resolve, 50));
            }
            if (!field()?.value) {
                throw new Error("The date field is empty: the browser refused the value");
            }
        },
    },
];

const pay = () => [
    ProductScreen.clickPayButton(),
    PaymentScreen.clickPaymentMethod("Bank"),
    PaymentScreen.clickValidate(),
];

/** Searched, not only looked for: a working shop has thousands of customers and the list shows a part. */
const chooseCustomer = (name) => [
    PaymentScreen.clickPartnerButton(),
    edit(".modal .input-group input", name),
    PartnerList.clickPartner(name),
];

const payAs = (customer) => [
    ProductScreen.clickPayButton(),
    chooseCustomer(customer),
    PaymentScreen.clickPaymentMethod("Bank"),
    PaymentScreen.clickValidate(),
];

// ----- screens open and close ---------------------------------------------

addTour("shop_work_order_smoke", () => [
    openRegister(),
    click(".shop-work-orders-button"),
    dialogTitle("Orders"),
    closeDialog(),
    showControlButtons(),
    click(".wo-followup-button"),
    dialogTitle("Follow-up"),
    closeDialog(),
    click(".wo-work-order-button"),
    dialogTitle("Work Order"),
    closeDialog(),
]);

/* The shop opens for one hour, two days from now: "In 1 hour" is always outside its hours. */
addTour("shop_work_order_closed_shop", () => [
    openRegister(),
    click(".wo-work-order-button"),
    quickTime("In 1 hour"),
    see(`${ACTIVE} .alert:contains("The shop is closed then. This is the next time it opens.")`),
    quickTime("Day after tomorrow"), // inside the open hour: nothing to explain
    see(`${ACTIVE} .modal-body:not(:has(.alert))`),
    closeDialog(),
]);

// ----- criterion 1: an ordinary sale is unchanged --------------------------

addTour("shop_work_order_ordinary_sale", () => [
    openRegister(),
    ProductScreen.clickDisplayedProduct("Plain Card"),
    pay(),
    ReceiptScreen.receiptIsThere(),
    see(`.receipt-screen .pos-receipt:not(:contains("Pickup"))`),
    see(`body:not(:has(.modal))`),
    ReceiptScreen.clickNextOrder(),
    ProductScreen.isShown(),
]);

/* The check of 24/12/2026: without its settings the POS asked nothing about work orders and deliveries, and said
   nothing about it. The sale still goes through. */
addTour("shop_work_order_settings_unreadable", () => [
    openRegister(),
    see(`.o_notification:contains("work order settings"):contains("The settings are broken")`),
    ProductScreen.clickDisplayedProduct("Plain Card"),
    pay(),
    ReceiptScreen.receiptIsThere(),
]);

// ----- criteria 2 and 3: customer required, then a work order in design ----

const workOrderSale = (t) => [
    openRegister(),
    ProductScreen.clickDisplayedProduct("Plain Card"),
    showControlButtons(),
    see(`.wo-followup-button:contains("${t.followup}")`),
    see(`.shop-work-orders-button:contains("${t.orders}")`),
    click(".wo-work-order-button"),
    dialogTitle(t.workOrder),
    quickTime(t.tomorrow),
    edit(`${ACTIVE} textarea`, "Blue vinyl"),
    click(`${ACTIVE} .modal-footer .btn-primary`),
    see(".wo-work-order-button.btn-warning"),
    pay(),
    dialogTitle(t.customerRequired),
    click(`${ACTIVE} .modal-footer .btn-primary`),
    chooseCustomer("Tour Customer"),
    PaymentScreen.clickValidate(),
    see(`.receipt-screen .pos-receipt:contains("${t.pickup}")`),
    see(`.receipt-screen .pos-receipt:contains("WO-")`),
    {
        content: "the pickup time is large on the receipt",
        trigger: ".receipt-screen .pos-receipt .wo-pickup-time",
        run: () => {
            const size = (selector) => parseFloat(getComputedStyle(document.querySelector(selector)).fontSize);
            const normal = size(".receipt-screen .pos-receipt");
            expectTrue("the hour is at least twice the normal text", size(".pos-receipt .wo-pickup-time") >= 2 * normal);
            expectTrue("the day is larger than the normal text", size(".pos-receipt .wo-pickup-day") >= 1.25 * normal);
            // 12-hour clock (the shop's request of 19/12/2026), in Latin digits.
            expectTrue("12-hour clock in Latin digits",
                /^\d{1,2}:\d\d\s(AM|PM|ص|م)$/.test(document.querySelector(".pos-receipt .wo-pickup-time").textContent.trim()));
        },
    },
];

/** On an Arabic page "+973 3900 1122" is drawn as "1122 3900 973+" unless it has its own direction.
 *  Compares where the first and the last character of every such number are drawn. */
function checkNumbersReadLeftToRight(root) {
    const walker = document.createTreeWalker(root, NodeFilter.SHOW_TEXT);
    let found = 0;
    for (let node; (node = walker.nextNode()); ) {
        const number = /\+973[\d ]*\d/.exec(node.data);
        if (!number) {
            continue;
        }
        const leftOf = (offset) => {
            const range = document.createRange();
            range.setStart(node, offset);
            range.setEnd(node, offset + 1);
            return range.getBoundingClientRect().left;
        };
        if (!(leftOf(number.index) < leftOf(number.index + number[0].length - 1))) {
            throw new Error(`Shown in the wrong order: "${node.data}" in ${node.parentElement.outerHTML}`);
        }
        found++;
    }
    if (!found) {
        throw new Error("There is no phone number to check");
    }
}
const numbersReadLeftToRight = (trigger) => ({
    content: `phone numbers read from left to right in ${trigger}`,
    trigger: `${trigger}:contains("+973 3900 1122")`,
    run: () => checkNumbersReadLeftToRight(document.querySelector(trigger)),
});

/** One customer is named by the number, as the shop often does, and has an overdue card.
 *  The other has an Arabic name and an order in the workshop. */
const numbersInArabic = () => [
    click(".shop-work-orders-button"),
    numbersReadLeftToRight(`${ACTIVE} .card`), // Needs Action comes first
    dialogButton("المتابعات"),
    numbersReadLeftToRight(`${ACTIVE} .card`),
    // Saved as "+973 3900 1122", searched as the customer says it.
    edit(`${ACTIVE} input[type="search"]`, "39001122"),
    click(`${ACTIVE} input[type="search"] + button`),
    see(`${ACTIVE} .wo-order-card:contains("WO-")`),
    numbersReadLeftToRight(`${ACTIVE} .wo-order-card`),
    click(`${ACTIVE} .wo-order-card`),
    stateIs("workshop"),
    numbersReadLeftToRight(`${ACTIVE} .modal-body`),
    {
        content: "check the ticket instead of opening the browser's print dialog",
        trigger: "body",
        run: () => {
            window.print = () => {
                const ticket = document.querySelector(".wo-ticket").textContent;
                expectTrue("the ticket has the order number", ticket.includes("WO-"));
                // The shop's decision of 19/12/2026: the workshop does not need the customer's number.
                expectTrue("the ticket has no customer phone", !/3900\s?1122/.test(ticket));
                // Read from right to left: the arrow points to the next station, and a path is not turned around.
                expectTrue(`the arrow points to the left in: ${ticket}`, ticket.includes("] ← [") && !ticket.includes("→"));
                const path = document.querySelector(".wo-ticket [dir='ltr']");
                expectTrue("the path reads from left to right", path && path.textContent === "Z:\\jobs\\sign.pdf");
                document.body.dataset.ticketChecked = "yes";
            };
        },
    },
    dialogButton("إعادة الطباعة"),
    see("body[data-ticket-checked]"),
    closeDialog(),
    // An approved order, in the send dialog.
    edit(`${ACTIVE} input[type="search"]`, "شركة النور"),
    click(`${ACTIVE} input[type="search"] + button`),
    click(`${ACTIVE} .wo-order-card:contains("شركة النور")`),
    see(`${ACTIVE} .wo-state:contains("وافق العميل")`),
    see(`${ACTIVE} .wo-send .wo-route:contains("←"):not(:contains("→"))`),
];

/** The Work Order button of a paid receipt, in Odoo's Orders screen (the shop's request of 28/12/2026). */
const RECEIPT_BUTTON = ".ticket-screen .wo-receipt-button";

const paidReceiptInArabic = () => [
    closeDialog(), // the order
    closeDialog(), // the list of orders
    ReceiptScreen.clickNextOrder(),
    Chrome.clickMenuOption("الطلبات"),
    TicketScreen.selectFilter("مدفوع"),
    TicketScreen.selectOrder("Tour Customer"),
    // The order made at the payment: the button has its number, and opens it.
    see(`${RECEIPT_BUTTON}.btn-warning:contains("أمر عمل · WO-")`),
    click(RECEIPT_BUTTON),
    stateIs("design"),
    see(`${ACTIVE} .modal-body:contains("Blue vinyl")`),
];

addTour("shop_work_order_sale", () => workOrderSale(ENGLISH));
addTour("shop_work_order_sale_ar", () => [workOrderSale(ARABIC), numbersInArabic(), paidReceiptInArabic()]);

// ----- a receipt that is already paid (the shop's request of 28/12/2026) ------

/** The receipts of this tour were paid at another till: only a search shows them. */
const findReceipt = (field, word, number) => [
    edit(".pos-search-bar input", word),
    // The name of the field: each line of the list also repeats the word that was typed.
    click(`.pos-search-bar .search ul .field:contains("${field}")`),
    TicketScreen.selectOrder(number),
];
const confirmDialog = () => click(`${ACTIVE} .modal-footer .btn-primary`);

addTour("shop_work_order_old_receipt", () => [
    openRegister(),
    Chrome.clickMenuOption("Orders"),
    TicketScreen.selectFilter("Paid"),
    findReceipt("Customer", "Tour Customer", "00099-001-0001"),
    see(`${RECEIPT_BUTTON}.btn-light:contains("Work Order"):not(:contains("WO-"))`),
    {
        content: "two presses at once open one dialog",
        trigger: RECEIPT_BUTTON,
        run: ({ anchor }) => {
            anchor.click();
            anchor.click();
        },
    },
    dialogTitle("Work Order"),
    quickTime("Tomorrow 10 AM"),
    edit(`${ACTIVE} textarea`, "Blue vinyl"),
    confirmDialog(),
    see(`body:not(:has(.modal)) .o_notification:contains("created"):contains("WO-")`),
    {
        content: "the button has the number and stays inside its place",
        trigger: `${RECEIPT_BUTTON}.btn-warning:contains("Work Order"):contains("WO-")`,
        run: ({ anchor }) => {
            document.body.dataset.firstOrder = anchor.textContent.trim();
            expectTrue("no cut text", anchor.scrollWidth <= anchor.clientWidth + 1);
        },
    },
    // Printed again, the receipt says when to come, and the number.
    {
        content: "keep the printed receipt as text",
        trigger: "body",
        run: () => {
            window.print = () => {
                document.body.dataset.receipt = document.querySelector(".render-container").textContent;
            };
        },
    },
    TicketScreen.clickControlButton("Print Receipt"),
    see(`body[data-receipt*="Pickup Time"][data-receipt*="WO-"]`),
    // Pressed again, it opens the order. It is cancelled there.
    click(RECEIPT_BUTTON),
    stateIs("design"),
    see(`${ACTIVE} .modal-body:contains("Plain Card"):contains("Blue vinyl")`),
    dialogButton("Cancel work order"),
    dialogButton("Yes"),
    stateIs("cancel"),
    closeDialog(),
    // The receipt can have another one, after a question with the number of the cancelled one.
    click(RECEIPT_BUTTON),
    see(`${ACTIVE} .modal-body:contains("WO-"):contains("was cancelled")`),
    dialogButton("No"),
    see(`body:not(:has(.modal))`),
    click(RECEIPT_BUTTON),
    dialogButton("Yes"),
    see(`${ACTIVE} textarea:value("Blue vinyl")`),
    confirmDialog(), // with the time and the note of the first one
    {
        content: "the button has the number of the new order",
        trigger: RECEIPT_BUTTON,
        run: async ({ anchor }) => {
            const isNew = () => anchor.textContent.trim() !== document.body.dataset.firstOrder;
            for (let tries = 0; tries < 100 && !isNew(); tries++) {
                await new Promise((resolve) => setTimeout(resolve, 50));
            }
            expectTrue("another number", isNew() && anchor.textContent.includes("WO-"));
        },
    },
    // A receipt without a customer: the cashier chooses one for the work order.
    findReceipt("Receipt Number", "00099-001-0002", "00099-001-0002"),
    see(`${RECEIPT_BUTTON}.btn-light`),
    click(RECEIPT_BUTTON),
    see(`.o_notification:contains("This receipt has no customer")`),
    edit(".modal .input-group input", "Tour Customer"),
    PartnerList.clickPartner("Tour Customer"),
    dialogTitle("Work Order"),
    quickTime("Tomorrow 10 AM"),
    confirmDialog(),
    see(`${RECEIPT_BUTTON}.btn-warning:contains("WO-")`),
    // Everything on it was refunded, and the refund itself.
    findReceipt("Receipt Number", "00099-001-0003", "00099-001-0003"),
    see(`${RECEIPT_BUTTON}.btn-light`),
    click(RECEIPT_BUTTON),
    see(`.o_notification:contains("There is nothing to make on this receipt")`),
    findReceipt("Receipt Number", "00099-001-0004", "00099-001-0004"),
    see(`.ticket-screen:not(:has(.wo-receipt-button)) .control-buttons`),
]);

// ----- criterion 5: the reminder, answered No -------------------------------

addTour("shop_work_order_reminder_no", () => [
    openRegister(),
    {
        content: "check the order twice when it is paid, as the loyalty module of Odoo does",
        trigger: "body",
        run: () => {
            const name = "@point_of_sale/app/screens/payment_screen/payment_screen";
            const screen = odoo.loader.modules.get(name).PaymentScreen.prototype;
            const validate = screen.validateOrder;
            screen.validateOrder = async function (...args) {
                return (await this._isOrderValid(...args)) && validate.apply(this, args);
            };
        },
    },
    ProductScreen.clickDisplayedProduct("Sticker Sheet"),
    pay(),
    see(`${ACTIVE} .modal-body:contains("Does this order need a work order?")`),
    dialogButton("No"),
    ReceiptScreen.receiptIsThere(),
    see(`.receipt-screen .pos-receipt:not(:contains("Pickup"))`),
]);

// ----- criterion 12: follow-up -> Convert to Order -> work order -------------

addTour("shop_work_order_convert", () => [
    openRegister(),
    showControlButtons(),
    click(".wo-followup-button"),
    // A new number: the customer is created on the server and is not in the POS yet.
    edit(`${ACTIVE} input[type="tel"]`, "39998877"),
    // The check of 24/12/2026: a card without a word and a time already gone were both accepted.
    dialogButton("Save"),
    see(`${ACTIVE} .alert:contains("Write what the customer wants.")`),
    edit(`${ACTIVE} textarea`, "200 stickers for Sunday"),
    {
        content: "a time that has passed",
        trigger: `${ACTIVE} input[type="datetime-local"]`,
        run: () => {
            const field = document.querySelector(`${ACTIVE} input[type="datetime-local"]`);
            field.value = "2020-01-01T10:00";
            field.dispatchEvent(new Event("change", { bubbles: true }));
        },
    },
    see(`${ACTIVE} .wo-chosen-time`),
    dialogButton("Save"),
    see(`${ACTIVE} .alert:contains("Choose a time in the future.")`),
    quickTime("Tomorrow 10 AM"),
    dialogButton("Save"),
    click(".shop-work-orders-button"),
    dialogButton("Follow-ups"),
    see(`${ACTIVE} .wo-followup-card:contains("+97339998877"):contains("200 stickers for Sunday")`),
    click(`${ACTIVE} .card:contains("+97339998877") button:contains("Convert to Order")`),
    ProductScreen.customerIsSelected("+97339998877"),
    ProductScreen.clickDisplayedProduct("Plain Card"),
    showControlButtons(),
    click(".wo-work-order-button"),
    see(`${ACTIVE} textarea:value("200 stickers for Sunday")`),
    closeDialog(),
    // Paid without a pickup time: the POS asks for it instead of losing the work order.
    pay(),
    dialogTitle("Work Order"),
    quickTime("Tomorrow 10 AM"),
    click(`${ACTIVE} .modal-footer .btn-primary`),
    see(`.receipt-screen .pos-receipt:contains("WO-")`),
]);

// ----- criterion 13: a customer with an open card ----------------------------

addTour("shop_work_order_close_card", () => [
    openRegister(),
    ProductScreen.clickDisplayedProduct("Plain Card"),
    showControlButtons(),
    click(".wo-work-order-button"),
    quickTime("Tomorrow 10 AM"),
    click(`${ACTIVE} .modal-footer .btn-primary`),
    payAs("Tour Customer"),
    see(`${ACTIVE} .modal-body:contains("This customer has an open follow-up. Close it as won?")`),
    dialogButton("Yes"),
    ReceiptScreen.receiptIsThere(),
    see(`body:not(:has(.modal))`),
]);

// ----- criteria 38 to 40, 42: delivery receipts ------------------------------

addTour("shop_work_order_delivery_needs_customer", () => [
    openRegister(),
    ProductScreen.clickDisplayedProduct("Home Delivery"),
    pay(),
    dialogTitle("Customer required"),
    click(`${ACTIVE} .modal-footer .btn-primary`),
    see(`body:not(:has(.modal)) .payment-screen`),
]);

const deliverySale = () => [
    openRegister(),
    ProductScreen.clickDisplayedProduct("Home Delivery"),
    payAs("Tour Customer"),
];

const oneOrderPrompt = () => see(`${ACTIVE} .modal-body:contains("Is this delivery for WO-")`);

addTour("shop_work_order_delivery_yes", () => [
    deliverySale(),
    oneOrderPrompt(),
    dialogButton("Yes"),
    see(`body:not(:has(.modal)) .receipt-screen .pos-receipt`),
]);

addTour("shop_work_order_delivery_no", () => [
    deliverySale(),
    oneOrderPrompt(),
    dialogButton("No"),
    see(`body:not(:has(.modal)) .receipt-screen .pos-receipt`),
]);

addTour("shop_work_order_delivery_several", () => [
    deliverySale(),
    dialogTitle("Which order is this delivery for?"),
    see(`${ACTIVE} .wo-delivery-option:contains("Door sign"):contains(":")`),
    click(`${ACTIVE} .wo-delivery-option:eq(0) input`),
    click(`${ACTIVE} .wo-delivery-option:eq(1) input`),
    dialogButton("Confirm"),
    see(`body:not(:has(.modal)) .receipt-screen .pos-receipt`),
]);

/* Closed without an answer: the receipt waits in Needs Action and is answered there. */
addTour("shop_work_order_delivery_later", () => [
    deliverySale(),
    oneOrderPrompt(),
    closeDialog(),
    see(`body:not(:has(.modal)) .receipt-screen .pos-receipt`),
    click(".shop-work-orders-button"),
    click(`${ACTIVE} .card:contains("Select which order this delivery is for") button`),
    oneOrderPrompt(),
    dialogButton("Yes"),
    see(`${ACTIVE} .modal-body:not(:contains("Select which order this delivery is for"))`),
]);

// ----- order details (spec 7.4) ----------------------------------------------

const openFromTab = (tab, text) => [
    click(".shop-work-orders-button"),
    dialogButton(tab),
    click(`${ACTIVE} .wo-order-card:contains("${text}")`),
];
const stateIs = (state) => see(`${ACTIVE} .wo-state[data-state="${state}"]`);
const confirmTime = () => [quickTime("Tomorrow 10 AM"), click(`${ACTIVE} .wo-time-action .btn-primary`)];
const station = (name) => click(`${ACTIVE} button.wo-station-button:contains("${name}")`);

/** Sent to Customer with a follow-up time, then Customer Approved: the send dialog opens. */
const approveDesign = () => [
    stateIs("design"),
    dialogButton("Sent to Customer"),
    confirmTime(),
    stateIs("approval"),
    see(`${ACTIVE}:not(:has(.wo-send))`),
    dialogButton("Customer Approved"),
    see(`${ACTIVE} .wo-send`),
    // It waits for us now, not for the customer (the check of 24/12/2026).
    see(`${ACTIVE} .wo-state[data-state="approval"]:contains("Customer Approved")`),
];

/** The browser's print dialog would block the tour, so the printed ticket is kept as text instead. */
const capturePrint = () => ({
    content: "capture the printed ticket",
    trigger: "body",
    run: () => {
        window.print = () => {
            document.body.dataset.ticket = document.querySelector(".wo-ticket")?.textContent || "";
        };
    },
});

addTour("shop_work_order_details", () => [
    openRegister(),
    capturePrint(),
    openFromTab("Awaiting Design", "Tour Customer"),
    approveDesign(),
    station("Printing"),
    dialogButton("Parallel"),
    station("CO2 Laser"),
    station("Gluing"),
    see(`${ACTIVE} .wo-route:contains("‖"):contains("→")`),
    // No path for the whole order (the shop's request of 19/12/2026): a path saved there before is the item's.
    see(`${ACTIVE} .wo-send:not(:has(.wo-order-path))`),
    {
        content: "the order's earlier path is shown as the path of the whole item",
        trigger: `${ACTIVE} .wo-file-row .wo-file-path`,
        run: () => {
            const row = document.querySelector(`${ACTIVE} .wo-file-row`);
            expectTrue("the path", row.querySelector(".wo-file-path").value === "Z:\\jobs\\card.pdf");
            expectTrue("for the whole item", row.querySelector(".wo-file-target").value === "item");
        },
    },
    dialogButton("Send to Workshop"),
    stateIs("workshop"),
    see(`body[data-ticket*="[Printing ‖ CO2 Laser] → [Gluing & Assembly]"]`),
    see(`body[data-ticket*="Version 1"]`),
]);

/* The shop's request of 19/12/2026: what was sold stays as sold; an item can have several routes, and a
   file path can be linked to one step. */
addTour("shop_work_order_routes", () => [
    openRegister(),
    capturePrint(),
    openFromTab("Awaiting Design", "Tour Customer"),
    // What the customer asked to change, and what was written on the order, are in front of the designer.
    see(`${ACTIVE} .wo-change-request:contains("Darker colour")`),
    see(`${ACTIVE} .wo-notes:contains("Customer prefers blue")`),
    // The customer's number has a Copy button (the shop's request of 19/12/2026).
    {
        content: "keep what is copied, instead of the system clipboard",
        trigger: "body",
        run: () => {
            if (navigator.clipboard) {
                navigator.clipboard.writeText = async (value) => {
                    document.body.dataset.copied = value;
                };
            }
        },
    },
    click(`${ACTIVE} .wo-details-head .wo-copy-phone-button`),
    see(`body[data-copied*="1112222"]`),
    approveDesign(),
    see(`${ACTIVE} .wo-item-sold:contains("Plain Card")`),
    see(`${ACTIVE} .wo-send:not(:has(.wo-item-name, .wo-item-qty))`),
    see(`${ACTIVE} .wo-item:not(:has(.wo-item-delete))`), // what was sold is not deleted either
    see(`${ACTIVE} .wo-send:not(:has(.wo-add-item))`), // nor added to
    station("Printing"),
    station("Gluing"),
    dialogButton("Add route"),
    click(`${ACTIVE} .wo-route-block:last button.wo-station-button:contains("CO2 Laser")`),
    see(`${ACTIVE} .wo-route-block:last .wo-route:contains("CO2 Laser")`),
    dialogButton("Add file path"),
    edit(`${ACTIVE} .wo-file-row:last .wo-file-path`, "Z:\\jobs\\sign"),
    dialogButton("Add file path"),
    { content: "link the second path to the laser step", trigger: `${ACTIVE} .wo-file-row:last .wo-file-target`,
      run: "selectByLabel CO2 Laser" },
    edit(`${ACTIVE} .wo-file-row:last .wo-file-path`, '"Z:\\jobs\\cut.dxf"'),
    {
        content: "attach a picture of the laser design to its path",
        trigger: `${ACTIVE} .wo-file-row:last .wo-file-image-button`,
        run: async () => {
            const canvas = document.createElement("canvas");
            canvas.width = 40;
            canvas.height = 30;
            canvas.getContext("2d").fillRect(0, 0, 40, 30);
            const blob = await new Promise((resolve) => canvas.toBlob(resolve, "image/png"));
            const rows = document.querySelectorAll(`${ACTIVE} .wo-file-row`);
            const input = rows[rows.length - 1].querySelector(".wo-file-image-input");
            const files = new DataTransfer();
            files.items.add(new File([blob], "design.png", { type: "image/png" }));
            input.files = files.files;
            input.dispatchEvent(new Event("change", { bubbles: true }));
        },
    },
    see(`${ACTIVE} .wo-file-row:last .wo-file-thumb img`),
    dialogButton("Send to Workshop"),
    stateIs("workshop"),
    see(`body[data-ticket*="Route 1: [Printing] → [Gluing & Assembly]"]`),
    see(`body[data-ticket*="Route 2: [CO2 Laser]"]`),
    // A backslash is doubled in a CSS string, so four here.
    see(`body[data-ticket*="CO2 Laser: Z:\\\\jobs\\\\cut.dxf"]`),
]);

const pathIs = (value) => ({
    content: `the path ${value} is in the send dialog`,
    trigger: `${ACTIVE} .wo-file-row .wo-file-path`,
    run: () => {
        const fields = [...document.querySelectorAll(`${ACTIVE} .wo-file-path`)];
        expectTrue(`the path ${value}`, fields.some((field) => field.value === value));
    },
});

/* The check of 24/12/2026: Mark urgent, Changes Requested, Back, X and Escape lost the routes and paths typed in
   the send dialog; and its messages were at the top, far above the button. */
addTour("shop_work_order_typed_work", () => [
    openRegister(),
    openFromTab("Awaiting Approval", "Tour Customer"),
    see(`${ACTIVE} .wo-state:contains("Customer Approved")`),
    dialogButton("Send to Workshop"),
    see(`${ACTIVE} .wo-send-error:contains("Door sign")`),
    station("Printing"),
    dialogButton("Add file path"),
    edit(`${ACTIVE} .wo-file-row:eq(0) .wo-file-path`, "Z:\\jobs\\door.pdf"),
    // The order is read again from the server.
    dialogButton("Mark urgent"),
    see(`${ACTIVE} button:contains("Not urgent")`),
    see(`${ACTIVE} .wo-item:eq(0) .wo-route:contains("Printing")`),
    pathIs("Z:\\jobs\\door.pdf"),
    // Closed with X: saved, not sent.
    closeDialog(),
    see(`.o_notification:contains("not sent to the workshop yet")`),
    click(`${ACTIVE} .wo-order-card:contains("Tour Customer")`),
    see(`${ACTIVE} .wo-item:eq(0) .wo-route:contains("Printing")`),
    pathIs("Z:\\jobs\\door.pdf"),
    // Nothing typed since: it closes without a word.
    click(`${ACTIVE} .modal-footer button:contains("Back")`),
    click(`${ACTIVE} .wo-order-card:contains("Tour Customer")`),
    // A path whose step was deleted belongs to nothing: it is not dropped in silence.
    dialogButton("Add file path"),
    { content: "link it to the printing step", trigger: `${ACTIVE} .wo-file-row:eq(1) .wo-file-target`,
      run: "selectByLabel Printing" },
    edit(`${ACTIVE} .wo-file-row:eq(1) .wo-file-path`, "Z:\\jobs\\back.pdf"),
    click(`${ACTIVE} .wo-item:eq(0) .wo-route button[aria-label="Delete"]`),
    closeDialog(),
    dialogTitle("Close without saving?"),
    dialogButton("No"),
    pathIs("Z:\\jobs\\back.pdf"),
    station("Gluing"),
    { content: "link it to the new step", trigger: `${ACTIVE} .wo-file-row:eq(1) .wo-file-target`,
      run: "selectByLabel Gluing & Assembly" },
    // The customer asks for changes: the work done so far is there after the next approval.
    edit(`${ACTIVE} input[placeholder="What changes did the customer ask for?"]`, "Larger letters"),
    dialogButton("Changes Requested"),
    approveDesign(),
    see(`${ACTIVE} .wo-item:eq(0) .wo-route:contains("Gluing")`),
    pathIs("Z:\\jobs\\back.pdf"),
]);

/** The whole part is inside the area of the dialog that scrolls. */
function isInSight(selector) {
    const [part, area] = [selector, `${ACTIVE} .modal-body`].map((s) => document.querySelector(s).getBoundingClientRect());
    return part.top >= area.top - 1 && part.bottom <= area.bottom + 1;
}

/* Seen on the screen on 25/12/2026: the message pushed its button down, and in a long order they were out of sight. */
addTour("shop_work_order_send_message", () => [
    openRegister(),
    openFromTab("Awaiting Approval", "Tour Customer"),
    {
        content: "scroll just far enough to press the button",
        trigger: `${ACTIVE} .wo-send .btn-success`,
        run: () => document.querySelector(`${ACTIVE} .wo-send .btn-success`).scrollIntoView({ block: "end" }),
    },
    dialogButton("Send to Workshop"),
    {
        content: "the message and its button are in sight",
        trigger: `${ACTIVE} .wo-send-error:contains("Door sign"):contains("Roll-up banner")`,
        run: () => {
            for (const part of [".wo-send-error", ".btn-success"]) {
                expectTrue(`${part} is out of sight`, isInSight(`${ACTIVE} .wo-send ${part}`));
            }
        },
    },
]);

/* After five minutes without a touch Odoo shows its screen saver, and closes every dialog without asking. */
addTour("shop_work_order_screen_saver", () => [
    openRegister(),
    openFromTab("Awaiting Approval", "Tour Customer"),
    station("Printing"),
    { content: "nobody touches the till for five minutes",
      trigger: `${ACTIVE} .wo-item:eq(0) .wo-route:contains("Printing")`,
      run: () => window.posmodel.showScreen("SaverScreen") },
    see(`.o_notification:contains("WO-"):contains("not sent to the workshop yet")`),
    see("body:not(:has(.modal)) .login-overlay"),
]);

/* The shop's requests of 19/12/2026: the finished part is taken first; the order leaves only paid. */
addTour("shop_work_order_partial", () => [
    openRegister(),
    openFromTab("In Workshop", "Tour Customer"),
    dialogButton("Partial Pickup"),
    see(`${ACTIVE} .wo-partial input:checked`), // what is finished is ticked already
    click(`${ACTIVE} .wo-partial .btn-success`),
    see(`${ACTIVE} .badge:contains("Picked up")`),
    see(`${ACTIVE}:not(:has(.wo-partial-button))`), // nothing else is finished
]);

addTour("shop_work_order_owed", () => [
    openRegister(),
    openFromTab("Ready", "Tour Customer"),
    see(`${ACTIVE} .wo-owed:contains("10.00")`), // 10.00 or 10.000, by the currency
    dialogButton("Shelf 1"),
    see(`${ACTIVE}:not(:has(button:contains("Picked Up")))`),
]);

addTour("shop_work_order_ready", () => [
    openRegister(),
    openFromTab("Ready", "Tour Customer"),
    see(`${ACTIVE}:not(:has(button:contains("Contacted")))`),
    dialogButton("Shelf 1"),
    dialogButton("Contacted"),
    see(`${ACTIVE}:not(:has(button:contains("Contacted")))`),
    // The check of 24/12/2026: one tap on the wrong order closed it, with no way back.
    dialogButton("Picked Up"),
    see(`${ACTIVE} .modal-title:contains("WO-"):contains("Tour Customer")`),
    dialogButton("No"),
    stateIs("ready"),
    dialogButton("Picked Up"),
    dialogButton("Yes"),
    stateIs("done"),
    dialogButton("Back to Ready"),
    stateIs("ready"),
    dialogButton("Picked Up"),
    dialogButton("Yes"),
    stateIs("done"),
]);

addTour("shop_work_order_delivery_path", () => [
    openRegister(),
    // A delivery order that is ready has its own tab, beside Follow-ups (the shop's request of 19/12/2026).
    // On this screen the list opens from the Orders button.
    click(".shop-work-orders-button"),
    see(`${ACTIVE} .wo-stage[data-stage="delivery"] + .wo-stage[data-stage="followups"]`),
    dialogButton("Delivery"),
    click(`${ACTIVE} .wo-order-card:contains("Tour Customer")`),
    dialogButton("Shelf 1"),
    dialogButton("Schedule Delivery"),
    confirmTime(),
    dialogButton("Out for Delivery"),
    dialogButton("Returned"),
    see(`${ACTIVE}:not(:has(button:contains("Out for Delivery")))`),
    dialogButton("Schedule Delivery"),
    confirmTime(),
    dialogButton("Out for Delivery"),
    dialogButton("Delivered"),
    see(`${ACTIVE} .modal-body:contains("Did the order reach the customer?")`),
    dialogButton("Yes"),
    stateIs("done"),
]);

/* A sample has no POS order and starts with no items: they are added in the send dialog. */
addTour("shop_work_order_sample", () => [
    openRegister(),
    capturePrint(),
    click(".shop-work-orders-button"),
    dialogButton("Follow-ups"),
    click(`${ACTIVE} .card:contains("Tour Customer") button:contains("Sample Work Order")`),
    dialogTitle("Sample Work Order"),
    quickTime("Tomorrow 10 AM"),
    click(`${ACTIVE} .modal-footer .btn-primary`),
    dialogButton("Awaiting Design"),
    click(`${ACTIVE} .wo-order-card:contains("Sample")`),
    approveDesign(),
    dialogButton("Add item"),
    edit(`${ACTIVE} .wo-item-name`, "Acrylic sample"),
    station("Gluing"),
    dialogButton("Send to Workshop"),
    stateIs("workshop"),
]);

// ----- the Orders panel beside the products (decision D14) ----------------------

const PANEL = ".product-screen .wo-orders-panel";
const rect = (selector) => document.querySelector(selector).getBoundingClientRect();

/** The Orders button stays on one line inside the top bar, with its number next to the word. */
const ordersButtonFits = () => ({
    content: "the Orders button is complete",
    trigger: ".shop-work-orders-button .badge",
    run: () => {
        const bar = rect(".pos-topheader");
        const button = rect(".shop-work-orders-button");
        const badge = rect(".shop-work-orders-button .badge");
        const icon = rect(".shop-work-orders-button .fa");
        expectTrue("the button is inside the bar", button.top >= bar.top && button.bottom <= bar.bottom);
        expectTrue("icon inside the button", icon.top >= button.top && icon.bottom <= button.bottom);
        expectTrue("one line", badge.top < icon.bottom && icon.top < badge.bottom);
    },
});

addTour("shop_work_order_panel", () => [
    openRegister(),
    ordersButtonFits(),
    // Everything that is left to do, without a tap: what needs action comes first.
    see(`${PANEL} .wo-section:eq(0) .wo-order-card:contains("Set location"):contains("12.50")`),
    see(`${PANEL} .wo-order-card:contains("Set location"):contains("33445566"):not(:contains("3344 5566"))`),
    see(`${PANEL} .wo-section:eq(0) .wo-followup-card:contains("Wants a sign")`),
    see(`${PANEL} .wo-section[data-section="design"] .wo-order-card:contains("Vinyl letters")`),
    see(`${PANEL} .wo-stage[data-stage="design"]:contains("1")`),
    // Four offline laptops are one line, not four cards above the work.
    see(`${PANEL} .wo-device-alert:contains("Laptop A"):contains("Laptop B")`),
    {
        content: "the panel is beside the products and covers nothing",
        trigger: PANEL,
        run: () => {
            const panel = rect(PANEL);
            const products = rect(".product-screen .rightpane");
            const apart = panel.left >= products.right - 1 || panel.right <= products.left + 1;
            expectTrue("panel and products do not overlap", apart);
            expectTrue("the panel is on the screen", panel.left >= 0 && panel.right <= innerWidth && panel.bottom <= innerHeight + 1);
            expectTrue("the products keep most of the width", products.width > panel.width * 1.5);
            for (const card of document.querySelectorAll(`${PANEL} .card`)) {
                expectTrue(`no cut text in: ${card.textContent}`, card.scrollWidth <= card.clientWidth + 1);
            }
        },
    },
    {
        content: "the number is what the list shows, on both buttons (the check of 24/12/2026)",
        trigger: `${PANEL} .wo-section[data-section="needs"]`,
        run: () => {
            const number = (selector) => Number(document.querySelector(selector).textContent);
            const shown = document.querySelectorAll(
                `${PANEL} .wo-section[data-section="needs"] > :is(.card, .wo-device-alert)`).length;
            expectTrue(`the stage button says ${shown}`,
                number(`${PANEL} .wo-stage[data-stage="needs"] .wo-stage-count`) === shown);
            expectTrue(`the Orders button says ${shown}`, number(".shop-work-orders-button .badge") === shown);
        },
    },
    // One stage at a time.
    click(`${PANEL} .wo-stage[data-stage="ready"]`),
    see(`${PANEL}:not(:contains("Vinyl letters")) .wo-order-card:contains("Set location")`),
    click(`${PANEL} .wo-stage[data-stage="all"]`),
    // Search, and typing a number does not touch the sale.
    ProductScreen.clickDisplayedProduct("Plain Card"),
    edit(`${PANEL} input[type="search"]`, "1112222"),
    click(`${PANEL} input[type="search"] + button`),
    see(`${PANEL} .wo-section[data-section="results"] .wo-order-card:contains("Vinyl letters")`),
    see(`.order-container .orderline:contains("Plain Card"):contains("1.00")`),
    // The customer's follow-up card is found with the orders, by its words too (the check of 24/12/2026).
    see(`${PANEL} .wo-section[data-section="followups"] .wo-followup-card:contains("Wants a sign")`),
    see(`${PANEL} .wo-section[data-section="finished"] .wo-section-title:contains("Finished Orders")`),
    {
        content: "what waits for someone comes before what is finished (seen on the screen on 25/12/2026)",
        trigger: `${PANEL} .wo-section[data-section="finished"] .wo-order-card:contains("Old banner")`,
        run: () => {
            const lists = [...document.querySelectorAll(`${PANEL} .wo-section`)].map((part) => part.dataset.section);
            expectTrue(`the lists are ${lists}`, String(lists) === "results,followups,finished");
        },
    },
    edit(`${PANEL} input[type="search"]`, "a sign"),
    click(`${PANEL} input[type="search"] + button`),
    see(`${PANEL}:not(:has(.wo-order-card)) .wo-followup-card:contains("Wants a sign")`),
    edit(`${PANEL} input[type="search"]`, "1112222"),
    click(`${PANEL} input[type="search"] + button`),
    // A tap on the card opens the order, with what was asked for.
    click(`${PANEL} .wo-order-card:contains("Vinyl letters")`),
    stateIs("design"),
    see(`${ACTIVE} .modal-body:contains("Vinyl letters"):contains("Matt black")`),
    click(`${ACTIVE} .modal-footer button:contains("Back")`),
    see(`body:not(:has(.modal))`),
    // The work order just sold is in the list when the cashier comes back from the receipt.
    click(".wo-work-order-button"),
    quickTime("Tomorrow 10 AM"),
    click(`${ACTIVE} .modal-footer .btn-primary`),
    {
        content: "the pickup time is readable on the button",
        trigger: `.wo-work-order-button:contains("Tomorrow 10:00 AM")`,
        run: () => {
            const button = document.querySelector(".wo-work-order-button");
            expectTrue("no cut text", button.scrollWidth <= button.clientWidth + 1);
        },
    },
    payAs("Tour Customer"),
    dialogButton("No"), // the customer's open follow-up stays open
    ReceiptScreen.clickNextOrder(),
    see(`${PANEL} .wo-section[data-section="design"] .wo-order-card:contains("Plain Card")`),
    // From a follow-up to an order without leaving the screen.
    click(`${PANEL} .wo-followup-card:contains("Wants a sign") button:contains("Convert to Order")`),
    ProductScreen.customerIsSelected("Tour Customer"),
    // The Orders button hides the panel and shows it again.
    click(".shop-work-orders-button"),
    see(`.product-screen:not(:has(.wo-orders-panel))`),
    click(".shop-work-orders-button"),
    see(PANEL),
]);

addTour("shop_work_order_laptop", () => [
    openRegister(),
    ordersButtonFits(),
    see(`.product-screen:not(:has(.wo-orders-panel))`),
    click(".shop-work-orders-button"),
    dialogTitle("Orders"),
    see(`${ACTIVE} .wo-section:eq(0) .wo-order-card:contains("Set location")`),
    {
        content: "Enter on the Copy button copies; it does not open the order too (the check of 24/12/2026)",
        trigger: `${ACTIVE} .wo-order-card .wo-copy-phone-button`,
        run: async () => {
            const button = document.querySelector(`${ACTIVE} .wo-order-card .wo-copy-phone-button`);
            button.dispatchEvent(new KeyboardEvent("keydown", { key: "Enter", bubbles: true }));
            await new Promise((resolve) => setTimeout(resolve, 1500));
            expectTrue("no order was opened", !document.querySelector(".modal .wo-state"));
        },
    },
    {
        content: "a double tap opens the order once",
        trigger: `${ACTIVE} .wo-order-card:contains("Vinyl letters")`,
        run: ({ anchor }) => {
            anchor.click();
            anchor.click();
        },
    },
    stateIs("design"),
    {
        content: "one dialog",
        trigger: "body",
        run: async () => {
            await new Promise((resolve) => setTimeout(resolve, 1500));
            expectTrue("one order dialog", document.querySelectorAll(".modal .wo-state").length === 1);
        },
    },
    closeDialog(),
    // "No reply" keeps a note of what happened on the call (the shop's request of 19/12/2026).
    click(`${ACTIVE} .wo-followup-card:contains("Wants a sign") button:contains("No reply")`),
    dialogTitle("No reply"),
    dialogButton("Phone switched off"),
    click(`${ACTIVE} .modal-footer .btn-primary`),
    see(`.modal .wo-followup-card:contains("Wants a sign"):contains("No reply: Phone switched off")`),
    click(`${ACTIVE} .modal-footer button:contains("Back")`),
    see(`body:not(:has(.modal))`),
]);

// ----- shift handover (spec 7.5) --------------------------------------------------

const HANDOVER_TITLE = `${ACTIVE} .modal-title:contains("Shift Handover")`;

addTour("shop_work_order_handover", () => [
    {
        content: "nobody is asked on the locked screen",
        trigger: ".screen-login .open-register-btn",
        run: async () => {
            await new Promise((resolve) => setTimeout(resolve, 4000)); // the first check comes after a second
            expectTrue("no question before an employee is in", !document.querySelector(".modal"));
        },
    },
    openRegister(),
    { content: "the employee is asked", trigger: HANDOVER_TITLE, timeout: 30000 },
    dialogButton("Everything is recorded"),
    see(`.product-screen:not(:has(.modal))`),
]);
