# Part of the shop_work_order module. See work-orders-module-spec.md.
"""The cashier alerts the workshop about one order (the shop's request of 31/12/2026)."""
from datetime import timedelta

from odoo.exceptions import UserError
from odoo.tests import tagged

from .test_audit_fixes import NOW, AuditCommon


@tagged('post_install', '-at_install')
class TestWorkshopAlert(AuditCommon):

    def _in_workshop(self):
        order = self._order()
        self._item(order, self.printing, self.gluing)
        order.action_send_to_workshop()
        return order

    def _press(self, order, action, now=NOW):
        self.pos.with_context(wo_now=now).wo_pos_action(order.id, action)

    def _shown(self, order, now=NOW):
        return self.pos.with_context(wo_now=now).wo_order_detail(order.id)['card']['workshop_alert']

    def test_the_cashier_alerts_the_workshop(self):
        order = self._in_workshop()
        self.assertFalse(self._shown(order))
        self._press(order, 'alert_workshop')
        self.assertEqual(self._shown(order), '12:00 PM')
        self._press(order, 'alert_workshop', NOW + timedelta(minutes=5))  # nobody came: once more
        self.assertEqual(self._shown(order), '12:05 PM')
        self.assertEqual(self._shown(order, NOW + timedelta(days=1)), '20/12 12:05 PM')
        self._press(order, 'clear_workshop_alert')
        self.assertFalse(self._shown(order))

    def test_only_while_the_workshop_has_the_order(self):
        order = self._order()
        with self.assertRaises(UserError):
            self._press(order, 'alert_workshop')
        order.state = 'ready'
        with self.assertRaises(UserError):
            self._press(order, 'alert_workshop')

    def test_the_alert_ends_with_the_work(self):
        """It stays from station to station, and is gone when the order leaves the workshop."""
        finished, returned, cancelled = (self._in_workshop() for _n in range(3))
        for order in (finished, returned, cancelled):
            self._press(order, 'alert_workshop')
        finished.step_ids[0].action_done()
        self.assertTrue(finished.workshop_alert_at)
        finished.step_ids[1].action_done()
        self.assertEqual(finished.state, 'ready')
        returned.action_return_to_design()
        cancelled.action_cancel()
        for order in (finished, returned, cancelled):
            with self.subTest(state=order.state):
                self.assertFalse(order.workshop_alert_at)

    def test_a_copy_has_no_alert(self):
        order = self._in_workshop()
        self._press(order, 'alert_workshop')
        self.assertFalse(order.copy().workshop_alert_at)
