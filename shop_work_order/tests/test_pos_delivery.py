# Part of the shop_work_order module. See work-orders-module-spec.md.
from datetime import datetime

from odoo.tests import tagged

from .wo_common import WorkOrderPosCommon

ADDRESS = 'House 12, road 34\nblock 567'


@tagged('post_install', '-at_install')
class TestPosDelivery(WorkOrderPosCommon):

    def setUp(self):
        super().setUp()
        self.delivery = self.env['product.product'].create({
            'name': 'Delivery', 'list_price': 15.0, 'available_in_pos': True, 'taxes_id': False,
        })
        self.env['ir.config_parameter'].sudo().set_param(
            'shop_work_order.delivery_product_id', str(self.delivery.id))
        self.pos = self.env['shop.work.pos']

    def _open_order(self, name='Open order'):
        return self.env['shop.work.order'].sudo().create({
            'partner_id': self.partner.id,
            'pickup_datetime': datetime(2026, 12, 22, 12, 0),
            'note': name,
        })

    def _receipt(self, **wo_values):
        return self._sync(self._wo_order_data(lines=[(self.sticker, 1), (self.delivery, 1)], **wo_values))

    def test_wo_with_delivery_product_sets_is_delivery(self):
        """Criterion 37."""
        order = self._receipt()
        work_order = self._wo_for(order)
        self.assertTrue(work_order.is_delivery)
        self.assertNotIn('Delivery', work_order.item_ids.mapped('name'))

    def test_the_question_says_what_each_order_is(self):
        """With only the numbers the employee cannot tell the customer's orders apart."""
        open_order = self._open_order()
        self.env['shop.work.item'].create({'work_order_id': open_order.id, 'name': 'Door sign', 'qty': 1})
        receipt = self._receipt(wo_requested=False)
        candidate = self.pos.wo_delivery_candidates(receipt.id)[0]
        self.assertEqual(candidate['pickup'], '2026-12-22 12:00:00')
        self.assertEqual([item['name'] for item in candidate['items']], ['Door sign'])

    def test_one_open_order_yes_switches_it(self):
        """Criterion 39: Yes switches the order; no new order appears."""
        open_order = self._open_order()
        receipt = self._receipt(wo_requested=False)
        self.assertEqual(self._wo_for(receipt), self.env['shop.work.order'])
        self.assertTrue(self.env['shop.work.delivery.link'].search([
            ('pos_order_id', '=', receipt.id), ('state', '=', 'pending')]))
        self.pos.wo_delivery_apply(receipt.id, [open_order.id], False)
        self.assertTrue(open_order.is_delivery)
        self.assertEqual(self.env['shop.work.order'].search_count([('pos_order_id', '=', receipt.id)]), 0)

    def test_one_open_order_no_creates_delivery_only(self):
        """Criterion 39: No creates a Delivery Only order."""
        open_order = self._open_order()
        receipt = self._receipt(wo_requested=False)
        self.pos.wo_delivery_apply(receipt.id, [], True)
        delivery_only = self._wo_for(receipt)
        self.assertTrue(delivery_only.delivery_only)
        self.assertEqual(delivery_only.state, 'ready')
        self.assertFalse(open_order.is_delivery)

    def test_several_orders_only_selected_switch(self):
        """Criterion 40."""
        first = self._open_order('First')
        second = self._open_order('Second')
        receipt = self._receipt(wo_requested=False)
        self.pos.wo_delivery_apply(receipt.id, [first.id], False)
        self.assertTrue(first.is_delivery)
        self.assertFalse(second.is_delivery)

    def test_no_open_orders_creates_ready_delivery_only_without_pickup(self):
        """Criterion 41."""
        receipt = self._receipt(wo_requested=False)
        work_order = self._wo_for(receipt)
        self.assertTrue(work_order.delivery_only)
        self.assertEqual(work_order.state, 'ready')
        self.assertFalse(work_order.pickup_datetime)

    def test_deferred_creates_pending_link_and_alert(self):
        """Criterion 42: closing the dialog without an answer keeps a pending link."""
        self._open_order()
        receipt = self._receipt(wo_requested=False)
        link = self.env['shop.work.delivery.link'].search([('pos_order_id', '=', receipt.id)])
        self.assertEqual(link.state, 'pending')
        keys = [a['key'] for a in self.env['shop.work.alerts']._compute()]
        self.assertIn('select_delivery_order', keys)

    def test_linked_order_never_creates_new_one(self):
        """Rule 12: a receipt linked to an existing order never creates a second order."""
        open_order = self._open_order()
        receipt = self._receipt(wo_requested=False)
        before = self.env['shop.work.order'].search_count([])
        self.pos.wo_delivery_apply(receipt.id, [open_order.id], False)
        self.assertEqual(self.env['shop.work.order'].search_count([]), before)

    # ----- the address: the Customer Note of the delivery (the shop's request of 28/12/2026) -----

    def _delivery_to(self, address, *others, **wo_values):
        return self._sync(self._wo_order_data(lines=[
            *others, {'product': self.delivery, 'quantity': 1, 'customer_note': address}], **wo_values))

    def _address_of(self, work_order):
        return self.pos.wo_order_detail(work_order.id)['delivery_note']

    def test_the_address_is_on_the_order(self):
        """The delivery is no item of the order, so its note has a place of its own. It is for whoever brings the
        order: the workshop does not get it, as it does not get the phone number (19/12/2026)."""
        work_order = self._wo_for(self._delivery_to(' %s \n' % ADDRESS, (self.sticker, 1)))
        self.assertEqual(self._address_of(work_order), ADDRESS)
        self.assertEqual([item['customer_note'] for item in self.pos.wo_order_detail(work_order.id)['items']], [False])
        self.env['shop.work.step'].create({'item_id': work_order.item_ids.id, 'station_id': self.gluing.id})
        work_order.action_send_to_workshop()
        self.assertNotIn('block 567', str(self.pos.wo_ticket_data(work_order.id)))

    def test_the_address_of_a_delivery_sold_later(self):
        """On a receipt of its own, given to an open order."""
        open_order = self._open_order()
        receipt = self._delivery_to(ADDRESS, wo_requested=False)
        self.assertFalse(self._address_of(open_order))
        self.pos.wo_delivery_apply(receipt.id, [open_order.id], False)
        self.assertEqual(self._address_of(open_order), ADDRESS)
        open_order.is_delivery = False  # the delivery was refunded: the customer comes to the shop
        self.assertFalse(self._address_of(open_order))

    def test_the_address_of_a_delivery_only_order(self):
        """Also when the employee was asked first: "Separate delivery"."""
        self.assertEqual(self._address_of(self._wo_for(self._delivery_to(ADDRESS, wo_requested=False))), ADDRESS)
        self._open_order()
        receipt = self._delivery_to('Flat 8', wo_requested=False)
        self.pos.wo_delivery_apply(receipt.id, [], True)
        self.assertEqual(self._address_of(self._wo_for(receipt)), 'Flat 8')

    def test_the_address_of_another_order(self):
        """The delivery of a receipt was given to another order: an order made from that receipt later does not
        get its address, also when it is delivered itself."""
        open_order = self._open_order()
        receipt = self._delivery_to(ADDRESS, (self.sticker, 1), wo_requested=False)
        self.pos.wo_delivery_apply(receipt.id, [open_order.id], False)
        self.pos.wo_create_from_receipt(receipt.id, '2027-01-10 12:00:00')
        made_later = self._wo_for(receipt)
        self.assertFalse(self._address_of(made_later))
        self.pos.wo_delivery_apply(self._delivery_to('Flat 8', wo_requested=False).id, [made_later.id], False)
        self.assertEqual((self._address_of(made_later), self._address_of(open_order)), ('Flat 8', ADDRESS))
