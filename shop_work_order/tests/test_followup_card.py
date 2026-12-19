# Part of the shop_work_order module. See work-orders-module-spec.md.
from datetime import datetime

from odoo.tests import TransactionCase, tagged


@tagged('post_install', '-at_install')
class TestFollowupCard(TransactionCase):

    def setUp(self):
        super().setUp()
        self.partner = self.env['res.partner'].create({'name': '0551234567', 'phone': '0551234567'})
        self.next_at = datetime(2026, 12, 21, 10, 0)

    def _lead(self, summary='Wants 10 stickers'):
        return self.env['crm.lead']._wo_create(self.partner, summary, self.next_at, 'customer')

    def test_three_no_replies_suggest_close(self):
        lead = self._lead()
        self.assertFalse(lead._wo_no_reply(self.next_at))
        self.assertFalse(lead._wo_no_reply(self.next_at))
        self.assertTrue(lead._wo_no_reply(self.next_at))

    def test_new_summary_resets_no_reply(self):
        lead = self._lead()
        lead._wo_no_reply(self.next_at)
        lead._wo_add_summary('Called back', self.next_at)
        self.assertEqual(lead.no_reply_count, 0)

    def test_card_is_opportunity_with_phone_name(self):
        lead = self._lead(summary='')
        self.assertEqual(lead.type, 'opportunity')
        self.assertEqual(lead.name, 'Follow-up – 0551234567')

    def test_summary_posted_to_chatter(self):
        lead = self._lead('Wants 10 stickers')
        self.assertTrue(any('Wants 10 stickers' in (body or '') for body in lead.message_ids.mapped('body')))
