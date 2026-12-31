# Shop Work Orders for Odoo 18

An Odoo 18 module for shops that **sell at the Point of Sale and make the product in their own workshop**:
print shops, laser cutting and engraving, signs, stickers, gifts, framing.

It follows a custom order from the first phone call to the moment the customer takes it home:
follow-up cards, design and customer approval, the route through the workshop stations, a screen on every
workshop laptop, the ready shelf, pickup and delivery. The cashier works from the POS screen; the workshop
works from a simple page in a browser, without an Odoo login.

The whole module is available in **English and Modern Standard Arabic**.

---

## Contents

- [How an order moves](#how-an-order-moves)
- [Features](#features)
- [Requirements](#requirements)
- [Installation](#installation)
- [Updating](#updating)
- [Configuration](#configuration)
- [Daily use](#daily-use)
- [Workshop station pages](#workshop-station-pages)
- [Good to know](#good-to-know)
- [Running the tests](#running-the-tests)
- [License](#license)

---

## How an order moves

```
Follow-up card ──► POS sale with "Work Order" ──► Awaiting Design ──► Awaiting Customer Approval
                                                        ▲                     │
                                                        └── Changes Requested ┘
                                                                              │ Customer Approved
                                                                              ▼
            Done ◄── Picked Up / Delivered ◄── Ready ◄── In Workshop ◄── Send to Workshop
```

- A **work order** is created from a POS receipt (the cashier presses *Work Order* before payment, or later
  on the paid receipt), from a sales order or an invoice, or from a follow-up card (*Convert to Order*, or a
  *Sample Work Order*).
- Each **item** of the order gets one or more **routes** through the workshop **stations**
  (for example *Printing → Lamination* and, on its own, *CO2 Laser → Gluing*).
- Every station sees its own work on a **station page**. When a station presses *Done*, the next step of
  that route appears on the next station. When every step is done, the order is **Ready**.
- The cashier puts the order on a **shelf**, contacts the customer, and records the **pickup** or the
  **delivery**.

## Features

**At the Point of Sale**

- **Work Order button** on the product screen: pickup time with quick choices (*In 1 hour*, *Tomorrow
  10 AM*…), *Urgent*, a note for the workshop. The pickup time and the work-order number are printed on the
  receipt.
- **Everything the customer owes** is printed on the receipt and shown on the order, with the part of this order
  beside it.
- **Customer Note**: what the cashier writes on a product with Odoo's own *Customer Note* button is shown with that
  item on the order, on the work ticket and on the station page. The note of a delivery (its address) is shown only
  at the till and in the backend.
- **Work Order button on a paid receipt**, in Odoo's *Orders* screen: it makes the work order of an old
  receipt with its customer and its products, without what was refunded, or opens the one it already has.
  Printed again, the receipt has the pickup time and the number.
- **Orders panel** beside the products on wide screens (a dialog on smaller ones): *Needs Action* first,
  then the stages (*Awaiting Design*, *Awaiting Approval*, *In Workshop*, *Ready*, *Delivery*) and the
  *Follow-ups*. A **Copy** button beside every customer number.
- **Search** by phone number, customer or work-order number: the open orders come first, then the follow-ups,
  then the last *Finished Orders*. When there are more, it says how many.
- **Follow-up cards** for customers who are deciding: next call time, *No reply* with a note
  (*Did not answer*, *Phone switched off*…), a suggestion to close after repeated no replies,
  *Convert to Order*, which takes everything written on the card into the note for the workshop. At an ordinary
  sale to the same customer, the dialog offers those words.
- **Closed days**: wherever a time is chosen, a warning says when the shop is closed that day or the time is outside
  the shop hours. The quick choices move to the next opening and say why.
- **Urgent orders** have a bright red band with a bolt, a number on the *Orders* button, and a filter in the list,
  until they are ready, and a delivery until it is with the customer.
- **Alert Workshop**: one button on an order puts it first at its stations, with a violet band and a sound of its own.
- **Design and approval**: *Sent to Customer* with a follow-up time, *Customer Approved*, *Changes
  Requested* with what the customer asked. The designer sees the last change request at the top of the
  order and every note written on it. An approved order has an alert until it is sent to the workshop.
- **Send to Workshop dialog**:
  - items **as sold** on the receipt (their name and quantity are not changed or deleted there);
  - **several routes per item**, and stations in **parallel** (`[Printing ‖ CO2 Laser] → [Gluing]`);
  - **saved routes** and *Same route for all items*;
  - **file paths** for the whole item or for one step, each with an optional **preview picture**
    (picked from the computer, or pasted with Ctrl+V);
  - a **work ticket** for the workshop, printed on the receipt printer, with a version number;
  - closing the dialog **keeps** what was typed; only the button sends the order.
- **Ready shelf**: shelf location, *Contacted*, *Picked Up*. *Picked Up* and *Delivered* ask first, and
  *Back to Ready* undoes one pressed by mistake.
- **Partial pickup**: while part of an order is still in the workshop, the finished items can be handed
  over first. The order shows what was taken and what is left.
- **Paid before it leaves**: *Picked Up* and *Out for Delivery* are refused while the customer still owes
  the shop (Odoo's *Customer Account* payment method, settled with *Settle due accounts*), except for
  customers marked **Pays on account**, such as companies.
- **Delivery**: a delivery product on the receipt makes a delivery order: schedule, *Out for Delivery*,
  *Delivered*, *Returned*.
- **Alerts**: orders due soon or late, designs waiting too long, approvals at risk, orders not picked up,
  problems in the workshop, station laptops that stopped answering.
- **Shift handover** question at set times: *Is any customer waiting for something you haven't recorded?*
- **In the middle of the paper**: receipts and work tickets printed from the browser on a roll have the same blank
  paper on both sides, and nothing is cut off.

**In the workshop**

- A **station page** per laptop: a big *Done* button, *Undo* for 60 seconds, *Problem* with a reason (or the
  worker's own words under *Other*), the file path with a *Copy* button and the preview picture (tap it to see it on
  the whole screen).
- It shows the work and not the customer: no name, no phone number, no amount, unless somebody writes one in a note.
- A bar with every station and its number of jobs; **beeps** when new work arrives, on every laptop.
- An **alarm** when an urgent order arrives, and a sound of its own when the cashier alerts the workshop. Those jobs
  come first, and the bar says how many there are.
- A **General Display** for the hall: the station counts, large enough to read across the room.
- Works on any computer with a browser: no Odoo user, nothing to install.

**In the backend**

- Work orders with their items, routes and steps; **Today's List**; reports: *Late Orders per Month*,
  *Average Time per Station*, *Design Revisions*, *Lost Reasons*, *Cards Converted to Orders*.
- Configuration of stations, saved routes, devices (station pages), shelf locations and settings.
- Salespeople and invoicing users can open a work order from its quotation or invoice. They read it; the
  buttons are for POS managers.

**Everywhere**

- English and Modern Standard Arabic (right to left), with Latin digits on paper and on the station pages.
- Times on the 12-hour clock (*3:00 PM*, *3:00 م*), in the shop's time zone and opening hours.
- Preview pictures are deleted when the order is picked up, delivered or cancelled.

## Requirements

- **Odoo 18.0.** It uses only Community modules; it is developed and tested on Odoo 18.0 Enterprise and has not been tested on Community yet.
- Modules (installed automatically): `point_of_sale`, `crm`, `sale`, `account`, `mail`, `resource`.
- Optional: the Enterprise module **Settle Due** (`pos_settle_due`). When it is installed, the amount the
  customer owes is Odoo's own figure, the one shown in the POS customer list. Without it, the module
  computes the same sum itself.
- No external Python or JavaScript libraries; nothing is loaded from the internet.

## Installation

1. Copy the `shop_work_order` folder into a folder of your Odoo `addons_path`.
2. **Restart the Odoo service.** Odoo lists the static files of a module only when it starts.
3. In Odoo: **Apps → Update Apps List**, search for **Shop Work Orders**, and press **Activate**.

With Docker, the module folder goes into the folder mounted on `/mnt/extra-addons`, then:

```bash
docker restart <odoo-container>
```

**Several databases on one server:** the station pages open without a login, so Odoo must know which
database to use. Set it in `odoo.conf`, under `[options]`, and restart:

```ini
dbfilter = ^your_database_name$
```

## Updating

1. Take a backup.
2. Replace the `shop_work_order` folder with the new one.
3. Restart the Odoo service.
4. **Right away**, in **Apps**, open **Shop Work Orders** and press **Upgrade**, before anyone opens a work
   order: until the upgrade has run, the fields of a new version do not exist in the database yet.
5. Reload the POS screens and the station pages (F5).

Never uninstall the module to update it: uninstalling deletes its data.

## Configuration

**Work Orders → Configuration → Settings**

| Setting | What it does |
|---|---|
| Shop hours | Opening days and hours: 10:00 to 22:00, **closed on Friday**, until you change them. Quick times and alerts follow them; a quick time outside the hours moves to the next opening, and a typed one gets a warning. |
| Time zone | The shop's clock. The cashier computers must use the same time zone. |
| Delivery product | A receipt with this product becomes a delivery order. |
| Reminder categories | Products of these POS categories remind the cashier to create a work order. |
| Alert thresholds | Due soon, design overdue, approval at risk, not picked up, suggest closing after N no replies… Write 0 to turn one off. |
| Beep interval | The shortest time between two beeps of the same station. |
| Handover times | When the shift handover question is asked, for example `16:45, 21:30` or `4:45 PM`. Empty: never. |

**Work Orders → Configuration**

- **Stations**: name, color, *Beep count*, *Needs a file path* (a path is then needed before sending).
- **Saved Routes**: common routes, picked with one tap in the send dialog.
- **Devices**: one per workshop laptop, linked to its stations, or a *General Display*. Each device has its
  own link (see below).
- **Ready-Shelf Locations**: the shelves of the ready orders.

**Customers**: on the customer form, tab *Sales & Purchase*, tick **Pays on account** for customers who
take their orders and pay later (for example companies with a monthly account).

## Daily use

1. **Sale**: add the products, press **Work Order**, choose the pickup time, then take the payment. The
   receipt shows the work-order number and the pickup time.
   Already paid? Open **☰ → Orders**, change *All active orders* to **Paid**, choose the receipt, and press
   **Work Order**.
2. **Design**: open the order from the panel, press **Sent to Customer** when the design is sent, and
   **Customer Approved** when the customer agrees (or **Changes Requested**, with what to change).
3. **Send to Workshop**: for each item, tap the stations in order (**‖ Parallel** before a station runs it
   at the same time as the previous one), add routes or saved routes, add file paths and pictures, then
   press **Send to Workshop**. The work ticket prints.
4. **Workshop**: each station presses **Done** on its page; the next station hears a beep. Is the customer waiting?
   Open the order at the till and press **Alert Workshop**.
5. **Ready**: choose the shelf, press **Contacted** after calling the customer, then **Picked Up** (or
   schedule the **delivery**). If the customer takes only the finished part first, use **Partial Pickup**.
   Pressed on the wrong order? Search for it, open it under *Finished Orders*, and press **Back to Ready**.

## Workshop station pages

- In **Work Orders → Configuration → Devices**, create a device for each workshop laptop and link it to
  its stations. The device form shows its **link**: `https://your-odoo/work/station/<token>`.
- Open the link in a browser on that laptop (full screen is best) and press **Start**, so that the page
  may play sounds.
- The link is the only key: anyone who has it sees that station's work. Press **New link** on the device
  to replace it.
- A device marked **General Display** shows only the station counts, for a screen in the hall.

## Good to know

- **Time zone**: the POS computes times in the computer's time zone. Keep the cashier computers in the
  shop's time zone.
- **Old receipts**: without a search word, Odoo's *Orders* screen lists only the receipts of this till. Search
  by receipt number, date or customer to find those of the other tills.
- **Amount owed**: the check before an order leaves uses the customer's whole account, not this order alone.
- **Total owed by the customer** is the whole account at that moment. **From this order** is what the receipt of the
  order put on it, and never more than the customer owes now. A payment does not say which receipt it is for, so
  with several unpaid orders each can show its amount until the account is settled.
- **Sounds**: every laptop and the General Display sound the beeps, the alarm and the cashier's alert. The page must
  have been started once with **Start**.
- **Paper**: the middle of the paper is for rolls up to 120 mm wide, printed from the browser. On a larger page a
  receipt stays in its corner.
- **Pictures**: they are made smaller in the browser before the upload (1920 pixels, JPEG). After an order
  is finished, Odoo removes the picture files during its daily cleanup.
- **Clipboard**: on a server reached over plain `http://`, the browser offers no clipboard API; the Copy
  buttons then copy through a hidden text field instead.

## Running the tests

The module has Python tests and browser tours (the tours need Chrome or Chromium on the server):

```bash
odoo -d <test_database> -i shop_work_order --test-enable --test-tags /shop_work_order --stop-after-init
```

Use a database made for testing: the tests create records.

## License

[LGPL-3.0](LICENSE), like the Odoo modules it extends.
