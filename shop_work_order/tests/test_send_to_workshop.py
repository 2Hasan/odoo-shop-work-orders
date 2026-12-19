# Part of the shop_work_order module. See work-orders-module-spec.md.
from datetime import datetime

from odoo.exceptions import UserError
from odoo.tests import TransactionCase, tagged


@tagged('post_install', '-at_install')
class TestSendToWorkshop(TransactionCase):

    def setUp(self):
        super().setUp()
        self.env.ref('shop_work_order.shop_hours_calendar').tz = 'UTC'  # decision D3
        self.partner = self.env['res.partner'].create({'name': 'Test customer', 'phone': '0551234567'})
        self.printing = self.env.ref('shop_work_order.station_printing')
        self.co2 = self.env.ref('shop_work_order.station_co2')
        self.gluing = self.env.ref('shop_work_order.station_gluing')

    def _order(self, file_path=False):
        return self.env['shop.work.order'].create({
            'partner_id': self.partner.id,
            'pickup_datetime': datetime(2026, 12, 20, 12, 0),
            'file_path': file_path,
        })

    def _item(self, order, file_path=False):
        return self.env['shop.work.item'].create({
            'work_order_id': order.id, 'name': 'Sticker', 'file_path': file_path,
        })

    def _step(self, item, station, group=1, **extra):
        return self.env['shop.work.step'].create(dict(extra, item_id=item.id, station_id=station.id, group=group))

    def test_refused_when_item_has_no_steps(self):
        order = self._order(file_path='Z:\\a.pdf')
        self._item(order)
        with self.assertRaises(UserError):
            order.action_send_to_workshop()

    def test_refused_when_file_station_has_no_path(self):
        order = self._order()
        item = self._item(order)
        self._step(item, self.printing)
        with self.assertRaises(UserError):
            order.action_send_to_workshop()

    def test_gluing_needs_no_path(self):
        order = self._order()
        item = self._item(order)
        self._step(item, self.gluing)
        order.action_send_to_workshop()
        self.assertEqual(order.state, 'workshop')

    def test_path_cleaning(self):
        order = self._order(file_path='"Z:\\a\\b.pdf"')
        self.assertEqual(order.file_path, 'Z:\\a\\b.pdf')
        item = self._item(order, file_path='  \\\\NAS\\share\\x.pdf  ')
        self.assertEqual(item.file_path, '\\\\NAS\\share\\x.pdf')

    def test_parallel_group_then_next(self):
        order = self._order(file_path='Z:\\a.pdf')
        item = self._item(order)
        printing = self._step(item, self.printing, group=1)
        co2 = self._step(item, self.co2, group=1)
        gluing = self._step(item, self.gluing, group=2)
        order.action_send_to_workshop()
        self.assertEqual(printing.state, 'ready')
        self.assertEqual(co2.state, 'ready')
        self.assertEqual(gluing.state, 'waiting')
        self.assertTrue(printing.ready_at)

    # ----- several routes, and a file for one step (the shop's request of 19/12/2026) ----------

    def test_each_route_starts_at_its_first_group(self):
        order = self._order(file_path='Z:\\a.pdf')
        item = self._item(order)
        printing = self._step(item, self.printing, group=1)
        gluing = self._step(item, self.gluing, group=2)
        co2 = self._step(item, self.co2, group=1, route=2)
        order.action_send_to_workshop()
        self.assertEqual([printing.state, gluing.state, co2.state], ['ready', 'waiting', 'ready'])

    def test_a_step_path_serves_only_its_step(self):
        """A path linked to Printing does not count for CO2: each design goes to its own station."""
        order = self._order()
        item = self._item(order)
        printing = self._step(item, self.printing, file_path='"Z:\\print.pdf"')
        co2 = self._step(item, self.co2, group=2)
        self.assertEqual(printing.file_path, 'Z:\\print.pdf')  # cleaned like the other paths
        with self.assertRaisesRegex(UserError, 'CO2'):
            order.action_send_to_workshop()
        co2.file_path = 'Z:\\cut.dxf'
        order.action_send_to_workshop()
        self.assertEqual(order.state, 'workshop')

    def test_ticket_version_increments(self):
        order = self._order(file_path='Z:\\a.pdf')
        item = self._item(order)
        self._step(item, self.printing)
        order.action_send_to_workshop()
        self.assertEqual(order.ticket_version, 1)
        order.action_return_to_design()
        order.action_send_to_workshop()
        self.assertEqual(order.ticket_version, 2)

    def test_send_sets_workshop_state_and_sent_at(self):
        order = self._order(file_path='Z:\\a.pdf')
        item = self._item(order)
        self._step(item, self.printing)
        order.action_send_to_workshop()
        self.assertEqual(order.state, 'workshop')
        self.assertTrue(order.sent_at)
