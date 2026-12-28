# Part of the shop_work_order module. See work-orders-module-spec.md.
"""The cashier makes a work order for a receipt that is already paid (the shop's request of 28/12/2026)."""
from datetime import datetime, timedelta

from odoo.exceptions import AccessError, UserError
from odoo.tests import tagged

from .wo_common import WorkOrderPosCommon

PICKUP = '2027-01-10 12:00:00'


@tagged('post_install', '-at_install')
class TestOldReceipt(WorkOrderPosCommon):

    def setUp(self):
        super().setUp()
        self.pos_user = self.env['res.users'].create({
            'name': 'Counter staff', 'login': 'counter_staff_old_receipt',
            'groups_id': [(6, 0, [self.env.ref('point_of_sale.group_pos_user').id])],
        })
        self.pos = self.env['shop.work.pos'].with_user(self.pos_user)
        self.delivery = self.env['product.product'].create({
            'name': 'Delivery', 'list_price': 2.0, 'available_in_pos': True, 'taxes_id': False,
        })

    def _receipt(self, **values):
        """A receipt paid without a work order."""
        return self._sync(self._wo_order_data(**dict({
            'wo_requested': False, 'wo_pickup_datetime': False, 'wo_note': False}, **values)))

    def _existing(self, receipt):
        """What a press of the button finds: the work order to open, or False to make one."""
        return self.pos.wo_receipt_work_order(receipt.id)['id']

    def _make(self, receipt, pickup=PICKUP, **values):
        made = self.pos.wo_create_from_receipt(receipt.id, pickup, **values)
        work_order = self.env['shop.work.order'].browse(made['id'])
        self.assertEqual(made['name'], work_order.name)
        return work_order

    def _refund(self, line, quantity, draft=False):
        data = self.create_ui_order_data([(line.product_id, -quantity)], customer=self.partner)
        for _command, _id, vals in data['lines']:
            vals['refunded_orderline_id'] = line.id
        if draft:
            data['state'] = 'draft'
        return self._sync(data)

    def _items(self, work_order):
        return sorted((item.name, item.qty) for item in work_order.item_ids)

    def _set_delivery_product(self):
        self.env['ir.config_parameter'].sudo().set_param(
            'shop_work_order.delivery_product_id', str(self.delivery.id))

    # ----- the work order ---------------------------------------------------

    def test_a_receipt_of_a_closed_register(self):
        """Paid weeks ago, the register closed since: its products and its customer become a work order."""
        receipt = self._receipt(lines=[(self.sticker, 2), (self.card, 1)])
        self.pos_session.action_pos_session_validate()
        self.assertEqual((receipt.session_id.state, receipt.state), ('closed', 'done'))
        receipt.date_order -= timedelta(days=40)
        total = receipt.amount_total

        self.assertEqual(self.pos.wo_receipt_work_order(receipt.id), {'id': False, 'cancelled': False})
        work_order = self._make(receipt, urgent=True, note='Matt black')
        self.assertEqual(work_order, self._wo_for(receipt))
        self.assertEqual((work_order.state, work_order.partner_id), ('design', self.partner))
        self.assertEqual(work_order.pickup_datetime, datetime(2027, 1, 10, 12, 0))
        self.assertEqual((work_order.urgent, work_order.note), (True, 'Matt black'))
        self.assertEqual(work_order.source_display, receipt.name)
        self.assertEqual(self._items(work_order), [('Card', 1), ('Sticker', 2)])
        self.assertEqual(work_order.item_ids.pos_line_ids, receipt.lines)
        self.assertFalse(work_order.amount_due)
        self.assertFalse(work_order.is_delivery)
        # What was sold is as it was; printed again, it has the pickup time and the number.
        receipt.invalidate_recordset(['wo_name'])  # read above, before there was one
        self.assertEqual((receipt.state, receipt.amount_total), ('done', total))
        self.assertTrue(receipt.wo_requested)
        self.assertEqual((receipt.wo_pickup_datetime, receipt.wo_name), (work_order.pickup_datetime, work_order.name))
        # The button now opens the order.
        self.assertEqual(self._existing(receipt), work_order.id)

    def test_one_receipt_has_one_work_order(self):
        """Two tills at the same moment, or a second press: the second is refused."""
        receipt = self._receipt()
        work_order = self._make(receipt)
        with self.assertRaisesRegex(UserError, work_order.name):
            self._make(receipt)
        self.env['pos.order']._cron_safety_net()
        self.assertEqual(self._wo_for(receipt), work_order)

    def test_the_order_made_at_the_payment_is_opened(self):
        receipt = self._sync(self._wo_order_data())
        work_order = self._wo_for(receipt)
        for state in ('design', 'workshop', 'ready', 'done'):
            work_order.state = state
            with self.subTest(state=state):
                self.assertEqual(self._existing(receipt), work_order.id)

    def test_after_a_cancelled_order(self):
        """Cancelled by mistake, or the customer came back: the receipt can have another one. The till asks first,
        with the number of the cancelled one."""
        receipt = self._sync(self._wo_order_data())
        cancelled = self._wo_for(receipt)
        self.pos.wo_pos_action(cancelled.id, 'cancel')
        self.assertEqual(self.pos.wo_receipt_work_order(receipt.id), {'id': False, 'cancelled': cancelled.name})
        work_order = self._make(receipt)
        self.assertNotEqual(work_order, cancelled)
        self.assertEqual((cancelled.state, work_order.state), ('cancel', 'design'))
        # Printed again, the receipt has the number of the order in use.
        receipt.invalidate_recordset(['wo_name'])
        self.assertEqual(receipt.wo_name, work_order.name)
        self.assertEqual(self.pos.wo_receipt_work_order(receipt.id), {'id': work_order.id, 'cancelled': False})

    def _invoiced_receipt(self):
        data = self._wo_order_data(wo_requested=False)
        data['to_invoice'] = True
        receipt = self._sync(data)
        self.assertTrue(receipt.account_move)
        return receipt

    def _make_from_invoice(self, receipt):
        """The manager's way: Create Work Order on the invoice."""
        wizard = self.env['shop.work.create.wizard'].create({
            'invoice_id': receipt.account_move.id, 'pickup_datetime': PICKUP})
        return self.env['shop.work.order'].browse(wizard.action_create()['res_id'])

    def test_an_order_made_from_the_invoice_is_opened(self):
        receipt = self._invoiced_receipt()
        work_order = self._make_from_invoice(receipt)
        self.assertEqual(self._existing(receipt), work_order.id)
        with self.assertRaises(UserError):
            self._make(receipt)

    def test_no_second_order_from_the_invoice(self):
        receipt = self._invoiced_receipt()
        work_order = self._make(receipt)
        with self.assertRaises(UserError):
            self._make_from_invoice(receipt)
        self.assertEqual(self._wo_for(receipt), work_order)
        work_order.action_cancel()
        self.assertEqual(self._make_from_invoice(receipt).invoice_id, receipt.account_move)

    def test_sold_on_account(self):
        """The amount the customer still owes is on the order, as when it is made at the payment."""
        receipt = self._receipt(payments=[(self.pay_later_pm, 20)])
        self.assertEqual(self._make(receipt).amount_due, 20)

    # ----- what was refunded ------------------------------------------------

    def test_refunded_products_are_left_out(self):
        receipt = self._receipt(lines=[(self.sticker, 5), (self.card, 1)])
        sticker, card = receipt.lines
        self._refund(sticker, 2)
        self._refund(card, 1)
        self.assertEqual(self._items(self._make(receipt)), [('Sticker', 3)])

    def test_a_refund_not_paid_yet_does_not_count(self):
        """Spec 10.2: Odoo counts a refund as soon as it is on the screen, before it is confirmed."""
        receipt = self._receipt(lines=[(self.sticker, 2)])
        refund = self._refund(receipt.lines, 2, draft=True)
        self.assertEqual((refund.state, receipt.lines.refunded_qty), ('draft', 2))
        self.assertEqual(self._items(self._make(receipt)), [('Sticker', 2)])

    def test_a_refund_and_a_sale_on_one_receipt(self):
        """One product came back and another was sold: only what was sold is made."""
        sold = self._receipt()
        data = self.create_ui_order_data([(self.sticker, -1), (self.card, 3)], customer=self.partner)
        data['lines'][0][2]['refunded_orderline_id'] = sold.lines.id
        receipt = self._sync(data)
        self.assertEqual(receipt.refunded_order_id, sold)
        self.assertEqual(self._items(self._make(receipt)), [('Card', 3)])

    def test_nothing_left_to_make(self):
        """A refunded receipt, the refund itself, and a receipt with only a delivery."""
        refunded = self._receipt()
        refund = self._refund(refunded.lines, 2)
        self._set_delivery_product()
        delivery = self._receipt(lines=[(self.delivery, 1)])
        self._wo_for(delivery).action_cancel()
        for receipt in (refunded, refund, delivery):
            with self.subTest(receipt=receipt.name):
                with self.assertRaises(UserError):
                    self.pos.wo_receipt_work_order(receipt.id)
                with self.assertRaises(UserError):
                    self._make(receipt)
                self.assertFalse(self._wo_for(receipt).filtered(lambda order: order.state != 'cancel'))

    # ----- customer ---------------------------------------------------------

    def test_a_receipt_without_a_customer(self):
        """The cashier chooses one for the work order. The receipt itself is not changed."""
        receipt = self._receipt(customer=False)
        self.assertFalse(self._existing(receipt))
        with self.assertRaises(UserError):
            self._make(receipt)
        self.assertFalse(self._wo_for(receipt))
        work_order = self._make(receipt, partner_id=self.partner.id)
        self.assertEqual(work_order.partner_id, self.partner)
        self.assertFalse(receipt.partner_id)

    def test_the_customer_of_the_receipt_stays(self):
        other = self.env['res.partner'].create({'name': 'Somebody else'})
        self.assertEqual(self._make(self._receipt(), partner_id=other.id).partner_id, self.partner)

    # ----- delivery -----------------------------------------------------------

    def test_a_delivery_sold_on_the_receipt(self):
        """Sold before the delivery product was chosen in the settings, so nothing was made for it then."""
        receipt = self._receipt(lines=[(self.sticker, 1), (self.delivery, 1)])
        self._set_delivery_product()
        receipt.date_order -= timedelta(days=1)
        work_order = self._make(receipt)
        self.assertTrue(work_order.is_delivery)
        self.assertEqual(self._items(work_order), [('Sticker', 1)])
        self.env['pos.order']._cron_safety_net()
        self.assertEqual(self._wo_for(receipt), work_order)

    def test_after_a_cancelled_delivery_only_order(self):
        """The delivery was paid and nobody brought it: the new order is still a delivery."""
        self._set_delivery_product()
        receipt = self._receipt(lines=[(self.sticker, 1), (self.delivery, 1)])
        delivery_only = self._wo_for(receipt)
        self.assertTrue(delivery_only.delivery_only)
        self.assertEqual(self._existing(receipt), delivery_only.id)
        delivery_only.action_cancel()
        work_order = self._make(receipt)
        self.assertEqual((work_order.is_delivery, work_order.delivery_only, work_order.state), (True, False, 'design'))

    def test_a_delivery_given_to_another_order_stays_there(self):
        self._set_delivery_product()
        other = self.env['shop.work.order'].create({'partner_id': self.partner.id, 'pickup_datetime': PICKUP})
        receipt = self._receipt(lines=[(self.sticker, 1), (self.delivery, 1)])
        self.pos.wo_delivery_apply(receipt.id, [other.id])
        self.assertFalse(self._make(receipt).is_delivery)
        self.assertTrue(other.is_delivery)

    def test_a_delivery_nobody_answered_for_still_asks(self):
        """The question "which order is this delivery for?" stays open; the new order is one of the answers."""
        self._set_delivery_product()
        other = self.env['shop.work.order'].create({'partner_id': self.partner.id, 'pickup_datetime': PICKUP})
        receipt = self._receipt(lines=[(self.sticker, 1), (self.delivery, 1)])
        work_order = self._make(receipt)
        self.assertFalse(work_order.is_delivery)
        self.assertEqual({card['id'] for card in self.pos.wo_delivery_candidates(receipt.id)},
                         {other.id, work_order.id})

    # ----- who and which --------------------------------------------------------

    def test_a_receipt_not_paid_yet(self):
        data = self._wo_order_data(wo_requested=False)
        data['state'] = 'draft'
        receipt = self._sync(data)
        with self.assertRaises(UserError):
            self.pos.wo_receipt_work_order(receipt.id)
        with self.assertRaises(UserError):
            self._make(receipt)

    def test_a_pickup_time_is_needed(self):
        receipt = self._receipt()
        with self.assertRaises(UserError), self.cr.savepoint():
            self._make(receipt, pickup=False)
        self.assertFalse(self._wo_for(receipt))

    def test_who_may_do_it(self):
        receipt = self._receipt()
        nobody = self.env['res.users'].create({
            'name': 'Not at the till', 'login': 'not_at_the_till',
            'groups_id': [(6, 0, [self.env.ref('base.group_user').id])],
        })
        with self.assertRaises(AccessError):
            self.env['shop.work.pos'].with_user(nobody).wo_receipt_work_order(receipt.id)
        with self.assertRaises(AccessError):
            self.env['shop.work.pos'].with_user(nobody).wo_create_from_receipt(receipt.id, PICKUP)
        # A cashier of another company does not reach this receipt.
        company = self.env['res.company'].create({'name': 'Another shop'})
        self.pos_user.write({'company_ids': [(6, 0, company.ids)], 'company_id': company.id})
        with self.assertRaises(AccessError):
            self.pos.with_context(allowed_company_ids=company.ids).wo_receipt_work_order(receipt.id)
        with self.assertRaises(AccessError):
            self.pos.with_context(allowed_company_ids=company.ids).wo_create_from_receipt(receipt.id, PICKUP)
