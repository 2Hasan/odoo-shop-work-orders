# Part of the shop_work_order module. See work-orders-module-spec.md.
from datetime import datetime

from odoo.tests import tagged

from .wo_common import WorkOrderPosCommon


@tagged('post_install', '-at_install')
class TestConversion(WorkOrderPosCommon):

    def setUp(self):
        super().setUp()
        self.lead = self.env['crm.lead'].sudo()._wo_create(
            self.partner, 'Wants 10 stickers', datetime(2026, 12, 21, 10, 0), 'customer')

    def _converted_order(self):
        data = self._wo_order_data()
        data['wo_lead_ref'] = self.lead.id
        return self._sync(data)

    def test_conversion_links_and_wins_card(self):
        order = self._converted_order()
        work_order = self._wo_for(order)
        self.assertEqual(work_order.lead_id, self.lead)
        self.assertTrue(self.lead.converted)
        self.assertTrue(self.lead.stage_id.is_won)

    def test_approved_sample_copied_as_previously_approved(self):
        sample = self.env['shop.work.order'].sudo().create({
            'partner_id': self.partner.id,
            'pickup_datetime': datetime(2026, 12, 19, 10, 0),
            'file_path': 'Z:\\sample.pdf',
            'is_sample': True,
            'lead_id': self.lead.id,
            'state': 'done',
        })
        item = self.env['shop.work.item'].create({
            'work_order_id': sample.id, 'name': 'Sticker', 'product_id': self.sticker.id,
        })
        self.env['shop.work.step'].create({'item_id': item.id, 'station_id': self.printing.id, 'group': 1})
        order = self._converted_order()
        work_order = self._wo_for(order)
        self.assertEqual(work_order.pre_approved_from_id, sample)
        self.assertEqual(work_order.file_path, 'Z:\\sample.pdf')
        self.assertEqual(work_order.item_ids.step_ids.mapped('station_id'), self.printing)

    def test_no_sample_means_no_pre_approval(self):
        work_order = self._wo_for(self._converted_order())
        self.assertFalse(work_order.pre_approved_from_id)

    def test_conversion_idempotent(self):
        work_order = self._wo_for(self._converted_order())
        work_order._wo_apply_conversion(self.lead)
        self.assertEqual(work_order.lead_id, self.lead)
        self.assertEqual(len(work_order.item_ids), 1)

    def test_hand_typed_sample_item_gives_its_steps(self):
        """Criterion 12: a sample made from a card has items without a product; its route is still reused."""
        sample = self.env['shop.work.order'].sudo().create({
            'partner_id': self.partner.id,
            'pickup_datetime': datetime(2026, 12, 19, 10, 0),
            'is_sample': True,
            'lead_id': self.lead.id,
            'state': 'ready',
        })
        item = self.env['shop.work.item'].create({
            'work_order_id': sample.id, 'name': 'Typed by hand', 'file_path': 'Z:\\typed.pdf'})
        self.env['shop.work.step'].create({'item_id': item.id, 'station_id': self.printing.id, 'group': 1})
        work_order = self._wo_for(self._converted_order())
        self.assertEqual(work_order.item_ids.mapped('name'), ['Sticker'])
        self.assertEqual(work_order.item_ids.step_ids.station_id, self.printing)
        self.assertEqual(work_order.item_ids.file_path, 'Z:\\typed.pdf')
