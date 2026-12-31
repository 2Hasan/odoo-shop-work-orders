# Part of the shop_work_order module. See work-orders-module-spec.md.
from datetime import datetime

from odoo.tests import new_test_user, tagged

from .wo_common import WorkOrderPosCommon


@tagged('post_install', '-at_install')
class TestConversion(WorkOrderPosCommon):

    def setUp(self):
        super().setUp()
        self.lead = self.env['crm.lead'].sudo()._wo_create(
            self.partner, 'Wants 10 stickers', datetime(2026, 12, 21, 10, 0), 'customer')
        self.pos = self.env['shop.work.pos'].with_user(
            new_test_user(self.env, login='counter_staff_conversion', groups='point_of_sale.group_pos_user'))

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

    # ----- an ordinary sale to a customer with a follow-up (the shop's request of 28/12/2026) -----

    def test_closed_as_won_its_words_go_to_the_work_order(self):
        """The customer was chosen at the payment: the follow-up was not on the screen when the note was written."""
        receipt = self._sync(self._wo_order_data(wo_note='Blue vinyl'))
        for _press in range(2):  # a second answer adds nothing
            self.pos.wo_card_won(self.lead.id, receipt.id)
            self.assertEqual(self._wo_for(receipt).note, 'Blue vinyl\nWants 10 stickers')
        self.assertTrue(self.lead.stage_id.is_won)

    def test_closed_as_won_before_the_work_order(self):
        """No work order at the payment: the one made later from the receipt finds the words on it."""
        receipt = self._sync(self._wo_order_data(wo_requested=False, wo_pickup_datetime=False, wo_note=False))
        self.assertEqual(self.pos.wo_card_won(self.lead.id, receipt.id), 'Wants 10 stickers')
        self.assertEqual(receipt.wo_note, 'Wants 10 stickers')
        self.assertFalse(self._wo_for(receipt))

    def test_closed_as_won_without_its_words(self):
        """They were offered with the note already, and the cashier wrote what the workshop needs."""
        receipt = self._sync(self._wo_order_data(wo_note='10 stickers, matt'))
        self.pos.wo_card_won(self.lead.id)
        self.assertEqual(self._wo_for(receipt).note, '10 stickers, matt')
        self.assertTrue(self.lead.stage_id.is_won)
