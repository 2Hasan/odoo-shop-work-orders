# Part of the shop_work_order module. See work-orders-module-spec.md.
from datetime import datetime, timedelta

from odoo.exceptions import UserError
from odoo.tests import TransactionCase, tagged


@tagged('post_install', '-at_install')
class TestReadyDelivery(TransactionCase):

    def setUp(self):
        super().setUp()
        self.env.ref('shop_work_order.shop_hours_calendar').tz = 'UTC'  # decision D3
        self.partner = self.env['res.partner'].create({'name': 'Test customer', 'phone': '0551234567'})
        self.location = self.env.ref('shop_work_order.location_shelf_1')
        self.now = datetime(2026, 12, 20, 12, 0)

    def _ready(self, **vals):
        values = {
            'partner_id': self.partner.id,
            'pickup_datetime': datetime(2026, 12, 20, 11, 0),
            'state': 'ready',
            'location_id': self.location.id,
        }
        values.update(vals)
        return self.env['shop.work.order'].create(values)

    def test_contacted_needs_location(self):
        order = self._ready(location_id=False)
        with self.assertRaises(UserError):
            order.action_contacted()
        order.action_set_location(self.location)
        order.action_contacted()
        self.assertTrue(order.contacted_at)

    def test_picked_up_on_delivery_order(self):
        order = self._ready(is_delivery=True)
        order.action_picked_up()
        self.assertEqual(order.state, 'done')
        self.assertTrue(order.done_at)

    def test_delivery_sequence_and_returned(self):
        order = self._ready(is_delivery=True)
        order.action_schedule_delivery(datetime(2026, 12, 20, 15, 0))
        self.assertEqual(order.delivery_datetime, datetime(2026, 12, 20, 15, 0))
        order.action_out_for_delivery()
        self.assertTrue(order.delivery_out_at)
        order.action_returned()
        self.assertFalse(order.delivery_out_at)
        self.assertFalse(order.delivery_datetime)
        self.assertEqual(order.delivery_return_count, 1)
        self.assertEqual(order.location_id, self.location)

    def test_out_needs_schedule(self):
        order = self._ready(is_delivery=True)
        with self.assertRaises(UserError):
            order.action_out_for_delivery()

    def test_delivered_completes_order(self):
        order = self._ready(is_delivery=True, delivery_datetime=self.now - timedelta(hours=1))
        order.action_out_for_delivery()
        order.action_delivered()
        self.assertEqual(order.state, 'done')
        self.assertTrue(order.delivered_at)
