# Part of the shop_work_order module. See work-orders-module-spec.md.
from odoo.tests import tagged

from .wo_common import WorkOrderPosCommon


@tagged('post_install', '-at_install')
class TestDefaultItems(WorkOrderPosCommon):

    def test_items_skip_tip(self):
        tip = self.config.tip_product_id
        order = self._sync(self._wo_order_data(lines=[(self.sticker, 2), (self.card, 1), (tip, 3)]))
        work_order = self._wo_for(order)
        self.assertEqual(sorted(work_order.item_ids.mapped('name')), ['Card', 'Sticker'])
        sticker_item = work_order.item_ids.filtered(lambda item: item.name == 'Sticker')
        self.assertEqual(sticker_item.qty, 2)
        self.assertEqual(len(sticker_item.pos_line_ids), 1)

    def test_delivery_line_is_not_an_item(self):
        delivery = self.env['product.product'].create({
            'name': 'Delivery', 'list_price': 15.0, 'available_in_pos': True, 'taxes_id': False,
        })
        self.env['ir.config_parameter'].sudo().set_param('shop_work_order.delivery_product_id', str(delivery.id))
        order = self._sync(self._wo_order_data(lines=[(self.sticker, 1), (delivery, 1)]))
        self.assertEqual(self._wo_for(order).item_ids.mapped('name'), ['Sticker'])
