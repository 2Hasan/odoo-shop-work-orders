# Part of the shop_work_order module. See work-orders-module-spec.md.
from datetime import timedelta
from unittest.mock import patch

from odoo.exceptions import UserError
from odoo.tests import tagged

from odoo.addons.shop_work_order.models.work_order import ShopWorkOrder

from .wo_common import WorkOrderPosCommon


@tagged('post_install', '-at_install')
class TestSafetyNet(WorkOrderPosCommon):

    def _order_without_work_order(self, **wo_values):
        """The hook fails (criterion 6), so the order is saved with no work order."""
        with patch.object(ShopWorkOrder, 'create', side_effect=UserError('boom')), \
                self.assertLogs('odoo.addons.shop_work_order.models.pos_order', level='ERROR'):
            order = self._sync(self._wo_order_data(**wo_values))
        self.assertFalse(self._wo_for(order))
        return order

    def test_cron_creates_missed_work_order(self):
        order = self._order_without_work_order()
        self.env['pos.order']._cron_safety_net()
        self.assertEqual(len(self._wo_for(order)), 1)
        self.env['pos.order']._cron_safety_net()
        self.assertEqual(len(self._wo_for(order)), 1)

    def test_cron_never_recreates_for_cancelled_work_order(self):
        order = self._sync(self._wo_order_data())
        work_order = self._wo_for(order)
        work_order.action_cancel()
        self.env['pos.order']._cron_safety_net()
        self.assertEqual(self._wo_for(order).state, 'cancel')
        self.assertEqual(len(self._wo_for(order)), 1)

    def test_cron_ignores_receipts_sold_before_the_delivery_product_was_set(self):
        """On the first day the shop already has receipts with this product, delivered long ago."""
        delivery = self.env['product.product'].create({
            'name': 'Delivery', 'list_price': 2.0, 'available_in_pos': True, 'taxes_id': False,
        })
        lines = [(self.sticker, 1), (delivery, 1)]
        old = self._sync(self._wo_order_data(lines=lines, wo_requested=False))
        old.date_order = old.date_order - timedelta(days=1)
        self.env['ir.config_parameter'].sudo().set_param('shop_work_order.delivery_product_id', str(delivery.id))
        self.env['pos.order']._cron_safety_net()
        self.assertFalse(self._wo_for(old))
        self.assertFalse(self.env['shop.work.delivery.link'].search([('pos_order_id', '=', old.id)]))
        new = self._sync(self._wo_order_data(lines=lines, wo_requested=False))
        self.assertTrue(self._wo_for(new).delivery_only)

    def test_cron_ignores_orders_older_than_7_days(self):
        order = self._order_without_work_order()
        order.date_order = order.date_order - timedelta(days=8)
        self.env['pos.order']._cron_safety_net()
        self.assertFalse(self._wo_for(order))
