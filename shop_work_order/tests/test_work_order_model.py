# Part of the shop_work_order module. See work-orders-module-spec.md.
from datetime import datetime

from odoo.exceptions import UserError, ValidationError
from odoo.tests import TransactionCase, tagged


@tagged('post_install', '-at_install')
class TestWorkOrderModel(TransactionCase):

    def setUp(self):
        super().setUp()
        # Deterministic local dates for the 'today' bucket (decision D3).
        self.env.ref('shop_work_order.shop_hours_calendar').tz = 'UTC'  # decision D3
        self.Order = self.env['shop.work.order']
        self.partner = self.env['res.partner'].create({'name': 'Test customer', 'phone': '0551234567'})
        self.station = self.env.ref('shop_work_order.station_printing')
        self.pickup = datetime(2026, 12, 20, 12, 0)

    def _order(self, **vals):
        values = {'partner_id': self.partner.id, 'pickup_datetime': self.pickup}
        values.update(vals)
        return self.Order.create(values)

    def test_default_order(self):
        self.assertEqual(self.Order._order, 'urgent desc, pickup_datetime, id')

    def test_number_assigned_from_sequence(self):
        order = self._order()
        self.assertRegex(order.name, r'^WO-\d{5}$')

    def test_phone_from_customer(self):
        self.assertEqual(self._order().phone, '0551234567')

    def test_single_source_constraint(self):
        sale = self.env['sale.order'].create({'partner_id': self.partner.id})
        invoice = self.env['account.move'].create({
            'move_type': 'out_invoice', 'partner_id': self.partner.id,
        })
        with self.assertRaises(ValidationError):
            self._order(sale_order_id=sale.id, invoice_id=invoice.id)

    def test_pickup_required_unless_delivery_only(self):
        with self.assertRaises(ValidationError):
            self._order(pickup_datetime=False)
        order = self._order(pickup_datetime=False, delivery_only=True)
        self.assertFalse(order.pickup_datetime)

    def test_urgency_buckets(self):
        order = self._order(pickup_datetime=datetime(2026, 12, 20, 12, 0))
        self.assertEqual(order._urgency(datetime(2026, 12, 19, 9, 0)), 'later')
        self.assertEqual(order._urgency(datetime(2026, 12, 20, 9, 0)), 'today')
        self.assertEqual(order._urgency(datetime(2026, 12, 20, 10, 30)), 'soon')
        self.assertEqual(order._urgency(datetime(2026, 12, 20, 12, 30)), 'late')

    def test_ready_order_is_not_late(self):
        order = self._order(state='ready')
        self.assertEqual(order._urgency(datetime(2026, 12, 21, 9, 0)), 'later')

    def test_done_step_cannot_be_deleted(self):
        order = self._order()
        item = self.env['shop.work.item'].create({'work_order_id': order.id, 'name': 'Sticker'})
        step = self.env['shop.work.step'].create({
            'item_id': item.id, 'station_id': self.station.id, 'state': 'done',
        })
        with self.assertRaises(UserError):
            step.unlink()

    def test_linked_order_cannot_be_deleted(self):
        sale = self.env['sale.order'].create({'partner_id': self.partner.id})
        order = self._order(sale_order_id=sale.id)
        with self.assertRaises(UserError):
            order.unlink()

    def test_item_cascade_delete(self):
        order = self._order()
        item = self.env['shop.work.item'].create({'work_order_id': order.id, 'name': 'Sticker'})
        step = self.env['shop.work.step'].create({'item_id': item.id, 'station_id': self.station.id})
        item.unlink()
        self.assertFalse(step.exists())

    def test_has_problem_follows_steps(self):
        order = self._order()
        item = self.env['shop.work.item'].create({'work_order_id': order.id, 'name': 'Sticker'})
        self.env['shop.work.step'].create({
            'item_id': item.id, 'station_id': self.station.id, 'state': 'problem',
        })
        self.assertTrue(order.has_problem)

    def test_today_follows_the_shop_clock(self):
        """One clock for the shop: a company without a time zone must not shift Today by hours."""
        self.env.company.partner_id.tz = False
        self.env.ref('shop_work_order.shop_hours_calendar').tz = 'Asia/Bahrain'  # UTC+3
        evening = datetime(2026, 12, 16, 20, 0)  # 23:00 in the shop
        order = self.env['shop.work.order'].create({
            'partner_id': self.partner.id, 'pickup_datetime': datetime(2026, 12, 16, 22, 30),  # 01:30 tomorrow
        })
        self.assertEqual(order._urgency(evening), 'later')
