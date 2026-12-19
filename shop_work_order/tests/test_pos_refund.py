# Part of the shop_work_order module. See work-orders-module-spec.md.
from datetime import datetime

from odoo.tests import tagged

from .wo_common import WorkOrderPosCommon


@tagged('post_install', '-at_install')
class TestPosRefund(WorkOrderPosCommon):

    def setUp(self):
        super().setUp()
        self.delivery = self.env['product.product'].create({
            'name': 'Delivery', 'list_price': 15.0, 'available_in_pos': True, 'taxes_id': False,
        })
        self.env['ir.config_parameter'].sudo().set_param(
            'shop_work_order.delivery_product_id', str(self.delivery.id))
        self.pos_user = self.env['res.users'].create({
            'name': 'Counter staff', 'login': 'counter_staff_refund',
            'groups_id': [(6, 0, [self.env.ref('point_of_sale.group_pos_user').id])],
        })

    def _refund(self, original, quantity):
        """A refund order: negative quantities, each line pointing at the original's first line."""
        data = self.create_ui_order_data([(original.lines[0].product_id, -quantity)], customer=self.partner)
        for _command, _id, vals in data['lines']:
            vals['refunded_orderline_id'] = original.lines[0].id
        return self._sync(data)

    def test_full_refund_cancels_design_order(self):
        order = self._sync(self._wo_order_data(lines=[(self.sticker, 2)]))
        work_order = self._wo_for(order)
        refund = self._refund(order, 2)
        self.assertEqual(refund.refunded_order_id, order)
        self.assertEqual(work_order.state, 'cancel')

    def test_full_refund_keeps_done_order(self):
        order = self._sync(self._wo_order_data(lines=[(self.sticker, 2)]))
        work_order = self._wo_for(order)
        work_order.state = 'done'
        self._refund(order, 2)
        self.assertEqual(work_order.state, 'done')

    def test_partial_refund_keeps_order(self):
        order = self._sync(self._wo_order_data(lines=[(self.sticker, 2)]))
        work_order = self._wo_for(order)
        self._refund(order, 1)
        self.assertEqual(work_order.state, 'design')

    def test_refund_creates_no_work_order(self):
        order = self._sync(self._wo_order_data(lines=[(self.sticker, 2)]))
        refund = self._refund(order, 1)
        self.assertFalse(self._wo_for(refund))

    def test_refund_reverts_to_pickup(self):
        """Rule 12: a fully refunded delivery receipt reverts its linked order to pickup."""
        open_order = self.env['shop.work.order'].sudo().create({
            'partner_id': self.partner.id, 'pickup_datetime': datetime(2026, 12, 22, 12, 0),
        })
        receipt = self._sync(self._wo_order_data(lines=[(self.delivery, 1)], wo_requested=False))
        self.env['shop.work.pos'].with_user(self.pos_user).wo_delivery_apply(receipt.id, [open_order.id], False)
        self.assertTrue(open_order.is_delivery)
        self._refund(receipt, 1)
        self.assertFalse(open_order.is_delivery)

    def test_refund_after_out_keeps_order(self):
        """Review Focus 5: once out for delivery, a refunded receipt only leaves a note."""
        open_order = self.env['shop.work.order'].sudo().create({
            'partner_id': self.partner.id, 'pickup_datetime': datetime(2026, 12, 22, 12, 0),
        })
        receipt = self._sync(self._wo_order_data(lines=[(self.delivery, 1)], wo_requested=False))
        self.env['shop.work.pos'].with_user(self.pos_user).wo_delivery_apply(receipt.id, [open_order.id], False)
        open_order.delivery_out_at = datetime(2026, 12, 22, 13, 0)
        self._refund(receipt, 1)
        self.assertTrue(open_order.is_delivery)
        self.assertTrue(any('out for delivery' in (body or '') for body in open_order.message_ids.mapped('body')))
