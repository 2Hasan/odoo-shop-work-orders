# Part of the shop_work_order module. See work-orders-module-spec.md.
"""The Customer Note of a product is on the work order (the shop's request of 28/12/2026): the size, the colour, the
words to print, often in several lines. The note of a delivery is in test_pos_delivery.py."""
from lxml import etree

from odoo.tests import new_test_user, tagged

from .wo_common import WorkOrderPosCommon

PICKUP = '2027-01-10 12:00:00'


@tagged('post_install', '-at_install')
class TestCustomerNote(WorkOrderPosCommon):

    def setUp(self):
        super().setUp()
        self.pos = self.env['shop.work.pos'].with_user(
            new_test_user(self.env, login='counter_staff_note', groups='point_of_sale.group_pos_user'))

    def _receipt(self, *lines, **values):
        """A sale. Each line is (product, quantity, customer note)."""
        return self._sync(self._wo_order_data(lines=[
            {'product': product, 'quantity': quantity, 'customer_note': note} for product, quantity, note in lines
        ], **values))

    def _in_workshop(self, order):
        self.env['shop.work.step'].create([
            {'item_id': item.id, 'station_id': self.gluing.id} for item in order.item_ids])
        order.action_send_to_workshop()

    def test_the_note_is_with_its_product(self):
        """On the screen of the order and on the ticket: whole, in its own lines, without the blanks around it."""
        order = self._wo_for(self._receipt(
            (self.sticker, 2, ' 50 x 30 cm\nwhite, 3 mm \n'), (self.card, 1, False), (self.card, 5, ' \n ')))
        notes = ['50 x 30 cm\nwhite, 3 mm', False, False]
        self.assertEqual([item['customer_note'] for item in self.pos.wo_order_detail(order.id)['items']], notes)
        self._in_workshop(order)
        self.assertEqual([item['customer_note'] for item in self.pos.wo_ticket_data(order.id)['items']], notes)

    def test_the_same_product_twice(self):
        """Two stickers for two names are finished: the note says which one the customer takes now."""
        order = self._wo_for(self._receipt((self.sticker, 1, 'Ali'), (self.sticker, 1, 'Sara'), (self.card, 1, False)))
        self._in_workshop(order)
        order.item_ids[:2].step_ids.action_done()
        parts = self.pos.wo_order_detail(order.id)['partial_items']
        self.assertEqual([(part['name'], part['customer_note']) for part in parts],
                         [('Sticker', 'Ali'), ('Sticker', 'Sara')])

    def test_the_note_of_a_combo(self):
        """The combo itself is not made, only what is in it: its note is with each of them, once."""
        receipt = self._receipt(
            (self.sticker, 1, 'Birthday box'), (self.card, 1, 'Name: Ali'), (self.card, 1, False),
            (self.card, 1, 'Birthday box'), wo_requested=False)
        combo, *products = receipt.lines
        for line in products:
            line.combo_parent_id = combo
        made = self.pos.wo_create_from_receipt(receipt.id, PICKUP)
        items = self.pos.wo_order_detail(made['id'])['items']
        self.assertEqual([(item['name'], item['customer_note']) for item in items], [
            ('Card', 'Birthday box\nName: Ali'), ('Card', 'Birthday box'), ('Card', 'Birthday box')])

    def test_an_order_made_before(self):
        """The orders that were open before this version show it too: the note is read from the receipt."""
        receipt = self._receipt((self.sticker, 2, False))
        receipt.lines.customer_note = 'Matt'
        items = self.pos.wo_order_detail(self._wo_for(receipt).id)['items']
        self.assertEqual(items[0]['customer_note'], 'Matt')

    def test_the_note_in_the_office(self):
        """On the form of the work order, also for a salesperson, who may not open receipts."""
        order = self._wo_for(self._receipt((self.sticker, 2, 'Matt')))
        salesperson = new_test_user(self.env, login='sales_note', groups='sales_team.group_sale_salesman')
        self.env.invalidate_all()
        self.assertEqual(order.item_ids.with_user(salesperson).customer_note, 'Matt')
        form = etree.fromstring(self.env['shop.work.order'].get_view(view_type='form')['arch'])
        self.assertTrue(form.xpath("//field[@name='item_ids']//field[@name='customer_note']"))
        self.assertTrue(form.xpath("//field[@name='delivery_note'][@invisible='not delivery_note']"))
        self.assertFalse(order.with_user(salesperson).delivery_note)
