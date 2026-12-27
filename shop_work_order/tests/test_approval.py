# Part of the shop_work_order module. See work-orders-module-spec.md.
from datetime import datetime, timedelta

from odoo.tests import TransactionCase, tagged


@tagged('post_install', '-at_install')
class TestApproval(TransactionCase):

    def setUp(self):
        super().setUp()
        self.env.ref('shop_work_order.shop_hours_calendar').tz = 'UTC'  # decision D3
        self.partner = self.env['res.partner'].create({'name': 'Test customer', 'phone': '0551234567'})
        self.station = self.env.ref('shop_work_order.station_printing')
        self.pickup = datetime(2026, 12, 20, 12, 0)

    def _order(self, **vals):
        values = {'partner_id': self.partner.id, 'pickup_datetime': self.pickup}
        values.update(vals)
        return self.env['shop.work.order'].create(values)

    def test_changes_requested_returns_to_design_and_counts(self):
        order = self._order()
        order.action_sent_to_customer(datetime(2026, 12, 19, 10, 0))
        self.assertEqual(order.state, 'approval')
        order.action_changes_requested('Colour is wrong')
        self.assertEqual(order.state, 'design')
        self.assertEqual(order.revision_count, 1)
        self.assertTrue(any('Colour is wrong' in (body or '') for body in order.message_ids.mapped('body')))

    def test_customer_approved_sets_time_and_stays_approval(self):
        order = self._order(state='approval')
        order.action_customer_approved()
        self.assertTrue(order.approved_at)
        self.assertEqual(order.state, 'approval')

    def test_approval_followup_stored(self):
        order = self._order(state='approval')
        followup = datetime(2026, 12, 19, 16, 0)
        order.action_set_approval_followup(followup)
        self.assertEqual(order.approval_followup_at, followup)

    def test_previously_approved_copies_steps(self):
        source = self._order(file_path='Z:\\approved.pdf', approved_at=self.pickup)
        src_item = self.env['shop.work.item'].create({'work_order_id': source.id, 'name': 'Sticker'})
        self.env['shop.work.step'].create({'item_id': src_item.id, 'station_id': self.station.id, 'group': 1})
        target = self._order()
        target.action_previously_approved(source)
        self.assertEqual(target.pre_approved_from_id, source)
        self.assertEqual(target.file_path, 'Z:\\approved.pdf')
        self.assertEqual(target.item_ids.mapped('name'), ['Sticker'])
        self.assertEqual(target.item_ids.step_ids.mapped('station_id'), self.station)
        self.assertEqual(len(source.item_ids), 1)

    def test_previously_approved_copies_routes_and_step_files(self):
        source = self._order(file_path='Z:\\approved.pdf', approved_at=self.pickup)
        src_item = self.env['shop.work.item'].create({'work_order_id': source.id, 'name': 'Sign'})
        co2 = self.env.ref('shop_work_order.station_co2')
        self.env['shop.work.step'].create([
            {'item_id': src_item.id, 'station_id': self.station.id, 'group': 1},
            {'item_id': src_item.id, 'station_id': co2.id, 'group': 1, 'route': 2, 'file_path': 'Z:\\cut.dxf'},
        ])
        target = self._order()
        target.action_previously_approved(source)
        self.assertEqual([(s.station_id, s.route, s.file_path) for s in target.item_ids.step_ids],
                         [(self.station, 1, False), (co2, 2, 'Z:\\cut.dxf')])

    def test_changes_requested_needs_a_new_approval(self):
        order = self._order(state='approval')
        order.action_customer_approved()
        order.action_changes_requested('Bigger logo')
        self.assertFalse(order.approved_at)
