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

    def _write(self, lead, words):
        """A note written on the card in the CRM app."""
        lead.message_post(body=words, message_type='comment', subtype_xmlid='mail.mt_note')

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

    # ----- what becomes the note for the workshop (the shop's request of 28/12/2026) -----

    def test_note_has_every_followup(self):
        """Only the last follow-up arrived on the order: the size and the colour written in the first one were
        lost, and so was a note written in the CRM app."""
        lead = self._lead('Shop sign 2 m, gold letters\nlight behind it')
        lead._wo_no_reply(self.next_at, 'Phone switched off')
        lead._wo_no_reply(self.next_at)
        lead._wo_add_summary('No reply', self.next_at)  # written by hand instead of with its button
        self._write(lead, 'Price 120, agreed')
        lead._wo_add_summary('Comes on Sunday', self.next_at)
        self.assertEqual(
            lead._wo_note(),
            'Shop sign 2 m, gold letters\nlight behind it\nPrice 120, agreed\nComes on Sunday')

    def test_note_without_the_calls_in_each_language(self):
        """"No reply" is written in the language of the cashier, and read in the language of another one."""
        self.env['res.lang']._activate_lang('ar_001')
        lead = self._lead('Wants 10 stickers')
        lead._wo_no_reply(self.next_at, 'Phone switched off')
        arabic = lead.with_context(lang='ar_001')
        arabic._wo_no_reply(self.next_at, 'الهاتف مغلق')
        arabic._wo_no_reply(self.next_at)
        arabic._wo_add_summary('لون أزرق', self.next_at)
        for reader in (lead, arabic):
            with self.subTest(lang=reader.env.lang):
                self.assertEqual(reader._wo_note(), 'Wants 10 stickers\nلون أزرق')

    def test_note_keeps_what_was_written(self):
        """The time and the name after the words are cut, in every way this module has written them. What the
        cashier wrote between brackets stays."""
        for words, added in (
            ('A3 (blue)', ' (17/12 12:30 AM, Ali)'),
            ('50 x 30 cm (3 mm)', ' (17/12 12:30 ص، علي (الكاشير))'),
            ('Until 18.0.1.1.1', ' (17/12 00:30, Ali)'),
            ('The first version', ' (2026-12-16 21:30:40, Ali)'),
            ('Two lines\n(both stay)', ' (17/12 12:30 AM, Ali)'),
            ('Ring first (20/12 3:00 PM, Sara), then print', ' (17/12 12:30 AM, Ali)'),
            ('Thinner than 5 mm: < 5 & white', ''),
            ('Call (Sara, 3:00 PM)', ''),
        ):
            with self.subTest(words=words):
                lead = self._lead('')
                self._write(lead, words + added)
                self.assertEqual(lead._wo_note(), words)

    def test_note_of_an_empty_card(self):
        lead = self._lead('')
        lead._wo_no_reply(self.next_at)
        self.assertEqual(lead._wo_note(), '')
