# Part of the shop_work_order module. See work-orders-module-spec.md.
from datetime import datetime
from unittest.mock import patch

from odoo.exceptions import UserError
from odoo.tests import tagged

from odoo.addons.shop_work_order.models.work_order import ShopWorkOrder

from .wo_common import WorkOrderPosCommon


@tagged('post_install', '-at_install')
class TestPosHook(WorkOrderPosCommon):

    def test_confirmed_order_creates_design_work_order(self):
        order = self._sync(self._wo_order_data())
        work_orders = self._wo_for(order)
        self.assertEqual(len(work_orders), 1)
        self.assertEqual(work_orders.state, 'design')
        self.assertEqual(work_orders.pickup_datetime, datetime(2026, 12, 20, 12, 0))
        self.assertEqual(work_orders.source_display, order.name)
        self.assertEqual(work_orders.partner_id, self.partner)

    def test_draft_creates_nothing(self):
        data = self._wo_order_data()
        data['state'] = 'draft'
        order = self._sync(data)
        self.assertFalse(self._wo_for(order))

    def test_repeat_processing_creates_no_duplicate(self):
        order = self._sync(self._wo_order_data())
        order._process_saved_order(False)
        self.assertEqual(len(self._wo_for(order)), 1)

    def test_error_does_not_block_order(self):
        """Criterion 6: a failing work-order step never stops the sale from being saved."""
        with patch.object(ShopWorkOrder, 'create', side_effect=UserError('boom')), \
                self.assertLogs('odoo.addons.shop_work_order.models.pos_order', level='ERROR'):
            order = self._sync(self._wo_order_data())
        self.assertIn(order.state, ('paid', 'done', 'invoiced'))
        self.assertFalse(self._wo_for(order))

    def test_session_close_with_open_work_order(self):
        """Criterion 7 (server part): the close check does not refuse open work orders (spec 10.1)."""
        order = self._sync(self._wo_order_data())
        self.assertTrue(self._wo_for(order))
        self.pos_session._check_if_no_draft_orders()
