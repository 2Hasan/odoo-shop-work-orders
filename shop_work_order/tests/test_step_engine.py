# Part of the shop_work_order module. See work-orders-module-spec.md.
from datetime import datetime, timedelta

from odoo.exceptions import UserError
from odoo.tests import TransactionCase, tagged


@tagged('post_install', '-at_install')
class TestStepEngine(TransactionCase):

    def setUp(self):
        super().setUp()
        self.env.ref('shop_work_order.shop_hours_calendar').tz = 'UTC'  # decision D3
        self.printing = self.env.ref('shop_work_order.station_printing')
        self.co2 = self.env.ref('shop_work_order.station_co2')
        self.gluing = self.env.ref('shop_work_order.station_gluing')
        self.t0 = datetime(2026, 12, 20, 9, 0)

    def _fixture(self):
        """Route [Printing ‖ CO2] -> [Gluing], sent to the workshop."""
        partner = self.env['res.partner'].create({'name': 'Test customer', 'phone': '0551234567'})
        order = self.env['shop.work.order'].create({
            'partner_id': partner.id,
            'pickup_datetime': datetime(2026, 12, 20, 12, 0),
            'file_path': 'Z:\\a.pdf',
        })
        item = self.env['shop.work.item'].create({'work_order_id': order.id, 'name': 'Sticker'})
        printing = self.env['shop.work.step'].create({'item_id': item.id, 'station_id': self.printing.id, 'group': 1})
        co2 = self.env['shop.work.step'].create({'item_id': item.id, 'station_id': self.co2.id, 'group': 1})
        gluing = self.env['shop.work.step'].create({'item_id': item.id, 'station_id': self.gluing.id, 'group': 2})
        order.action_send_to_workshop()
        return order, printing, co2, gluing

    def test_done_is_idempotent(self):
        _order, printing, _co2, _gluing = self._fixture()
        printing.with_context(wo_now=self.t0).action_done()
        first = printing.done_at
        printing.with_context(wo_now=self.t0 + timedelta(seconds=5)).action_done()
        self.assertEqual(printing.done_at, first)

    def test_order_ready_when_all_done(self):
        order, printing, co2, gluing = self._fixture()
        ctx = {'wo_now': self.t0}
        printing.with_context(**ctx).action_done()
        co2.with_context(**ctx).action_done()
        self.assertEqual(gluing.state, 'ready')
        gluing.with_context(**ctx).action_done()
        self.assertEqual(order.state, 'ready')
        self.assertTrue(order.ready_at)

    def test_parallel_done_opens_next_group_once(self):
        """Sequential stand-in for the two-device race. The real concurrent check is in Task 4.4."""
        _order, printing, co2, gluing = self._fixture()
        printing.with_context(wo_now=self.t0).action_done()
        co2.with_context(wo_now=self.t0).action_done()
        self.assertEqual(gluing.state, 'ready')
        opened_at = gluing.ready_at
        later = self.t0 + timedelta(seconds=3)
        co2.with_context(wo_now=later).action_done()
        printing.with_context(wo_now=later).action_done()
        self.assertEqual(gluing.ready_at, opened_at)

    def test_undo_within_60s_reverts_everything(self):
        order, printing, co2, gluing = self._fixture()
        printing.with_context(wo_now=self.t0).action_done()
        co2.with_context(wo_now=self.t0).action_done()
        self.assertEqual(gluing.state, 'ready')
        co2.with_context(wo_now=self.t0 + timedelta(seconds=30)).action_undo()
        self.assertEqual(co2.state, 'ready')
        self.assertFalse(co2.done_at)
        self.assertEqual(gluing.state, 'waiting')
        self.assertEqual(order.state, 'workshop')

    def test_undo_refused_after_60s(self):
        _order, printing, co2, _gluing = self._fixture()
        printing.with_context(wo_now=self.t0).action_done()
        co2.with_context(wo_now=self.t0).action_done()
        with self.assertRaises(UserError):
            co2.with_context(wo_now=self.t0 + timedelta(seconds=61)).action_undo()

    def test_undo_refused_when_next_group_started(self):
        order, printing, co2, gluing = self._fixture()
        ctx = {'wo_now': self.t0}
        printing.with_context(**ctx).action_done()
        co2.with_context(**ctx).action_done()
        gluing.with_context(**ctx).action_done()
        self.assertEqual(order.state, 'ready')
        with self.assertRaises(UserError):
            co2.with_context(wo_now=self.t0 + timedelta(seconds=10)).action_undo()
        self.assertEqual(gluing.state, 'done')

    def test_problem_and_retry(self):
        order, printing, _co2, _gluing = self._fixture()
        printing.action_problem('Wrong file')
        self.assertEqual(printing.state, 'problem')
        self.assertTrue(order.has_problem)
        printing.action_retry()
        self.assertEqual(printing.state, 'ready')
        self.assertFalse(order.has_problem)

    def test_return_to_design_pauses_unfinished(self):
        order, printing, co2, gluing = self._fixture()
        printing.action_done()
        order.action_return_to_design()
        self.assertEqual(order.state, 'design')
        self.assertEqual(co2.state, 'paused')
        self.assertEqual(gluing.state, 'paused')
        self.assertEqual(printing.state, 'done')

    def test_routes_run_on_their_own(self):
        """Route 1 Printing -> Gluing, route 2 CO2. Gluing waits for Printing only; the order is ready after both."""
        partner = self.env['res.partner'].create({'name': 'Test customer', 'phone': '0551234567'})
        order = self.env['shop.work.order'].create({
            'partner_id': partner.id,
            'pickup_datetime': datetime(2026, 12, 20, 12, 0),
            'file_path': 'Z:\\a.pdf',
        })
        item = self.env['shop.work.item'].create({'work_order_id': order.id, 'name': 'Sign'})
        Step = self.env['shop.work.step']
        printing = Step.create({'item_id': item.id, 'station_id': self.printing.id, 'group': 1})
        gluing = Step.create({'item_id': item.id, 'station_id': self.gluing.id, 'group': 2})
        co2 = Step.create({'item_id': item.id, 'station_id': self.co2.id, 'group': 1, 'route': 2})
        order.action_send_to_workshop()
        ctx = {'wo_now': self.t0}
        self.assertEqual([printing.state, gluing.state, co2.state], ['ready', 'waiting', 'ready'])
        printing.with_context(**ctx).action_done()
        self.assertEqual(gluing.state, 'ready')
        gluing.with_context(**ctx).action_done()
        self.assertEqual(order.state, 'workshop')
        co2.with_context(**ctx).action_done()
        self.assertEqual(order.state, 'ready')

    def test_cancel_cancels_unfinished(self):
        order, printing, co2, gluing = self._fixture()
        printing.action_done()
        order.action_cancel()
        self.assertEqual(order.state, 'cancel')
        self.assertEqual(printing.state, 'done')
        self.assertEqual(co2.state, 'cancel')
        self.assertEqual(gluing.state, 'cancel')
