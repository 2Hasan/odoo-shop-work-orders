# Part of the shop_work_order module. See work-orders-module-spec.md.
from datetime import datetime

from freezegun import freeze_time

from odoo.exceptions import UserError
from odoo.tests import tagged

from .wo_common import WorkOrderPosCommon

NEXT_AT = '2026-12-21 10:00:00'
# A 1 × 1 picture, for the previews of the design files.
PNG = 'iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg=='


@tagged('post_install', '-at_install')
class TestPosServices(WorkOrderPosCommon):

    def setUp(self):
        super().setUp()
        self.pos = self.env['shop.work.pos']
        self.pos_user = self.env['res.users'].create({
            'name': 'Counter staff',
            'login': 'counter_staff_wo',
            'groups_id': [(6, 0, [self.env.ref('point_of_sale.group_pos_user').id])],
        })

    def test_phone_normalization(self):
        """Review Focus 2: Arabic digits and separators find the same customer."""
        first = self.pos.with_user(self.pos_user).wo_find_or_create_customer('٠٥٥ 123-4567')
        self.assertEqual(first['phone'], '0551234567')
        again = self.pos.with_user(self.pos_user).wo_find_or_create_customer('0551234567')
        self.assertEqual(first['id'], again['id'])

    def test_existing_number_links_customer(self):
        found = self.pos.with_user(self.pos_user).wo_find_or_create_customer('0551234567')
        self.assertEqual(found['id'], self.partner.id)

    def test_new_number_creates_customer_named_by_number(self):
        self.env.company.country_id = False  # with a country, the number gets its code: see test_phone.py
        created = self.pos.with_user(self.pos_user).wo_find_or_create_customer('0559999999')
        partner = self.env['res.partner'].browse(created['id'])
        self.assertEqual(partner.name, '0559999999')
        self.assertEqual(partner.phone, '0559999999')

    def test_open_card_not_duplicated(self):
        first = self.pos.with_user(self.pos_user).wo_create_followup(
            self.partner.id, '0551234567', 'Wants stickers', NEXT_AT, 'customer')
        second = self.pos.with_user(self.pos_user).wo_create_followup(
            self.partner.id, '0551234567', 'Called back', NEXT_AT, 'customer')
        self.assertEqual(first, second)

    def test_quick_time_2130(self):
        """Criterion 9 and Review Focus 3: 21:30 'tomorrow 10 AM' lands on the next day's opening."""
        result = self.pos.with_user(self.pos_user).with_context(
            wo_now=datetime(2026, 12, 15, 21, 30)).wo_quick_time('tomorrow_10')
        self.assertEqual(result, {'time': '2026-12-16 10:00:00', 'moved': False})

    def test_quick_time_says_when_the_shop_is_closed(self):
        """"In 1 hour" at 21:13 gives the next opening (spec 9.1). The screen must be able to say why."""
        service = self.pos.with_user(self.pos_user)
        self.assertEqual(
            service.with_context(wo_now=datetime(2026, 12, 15, 21, 13)).wo_quick_time('in_1h'),
            {'time': '2026-12-16 10:00:00', 'moved': "The shop is closed then. This is the next time it opens."})
        self.assertEqual(
            service.with_context(wo_now=datetime(2026, 12, 15, 14, 0)).wo_quick_time('in_1h'),
            {'time': '2026-12-15 15:00:00', 'moved': False})

    def test_three_no_replies_suggest_close(self):
        lead_id = self.pos.with_user(self.pos_user).wo_create_followup(
            self.partner.id, '0551234567', 'Wants stickers', NEXT_AT, 'customer')
        results = [self.pos.with_user(self.pos_user).wo_card_no_reply(lead_id, NEXT_AT) for _ in range(3)]
        self.assertEqual(results, [False, False, True])

    def test_sample_work_order_no_pos_order(self):
        lead_id = self.pos.with_user(self.pos_user).wo_create_followup(
            self.partner.id, '0551234567', 'Sample please', NEXT_AT, 'customer')
        work_order = self.env['shop.work.order'].browse(self.pos.with_user(self.pos_user).wo_sample_work_order(
            lead_id, NEXT_AT, 'Sample please'))
        self.assertTrue(work_order.is_sample)
        self.assertFalse(work_order.pos_order_id)
        self.assertEqual(work_order.lead_id.id, lead_id)

    def test_open_card_for_partner(self):
        lead_id = self.pos.with_user(self.pos_user).wo_create_followup(
            self.partner.id, '0551234567', 'Wants stickers', NEXT_AT, 'customer')
        self.assertEqual(self.pos.with_user(self.pos_user).wo_open_card_for_partner(self.partner.id), lead_id)

    def test_pos_user_without_crm_rights(self):
        """Criterion 33: a POS user without CRM or Sales rights gets no access errors."""
        self.pos.with_user(self.pos_user).wo_create_followup(
            self.partner.id, '0551234567', 'Wants stickers', NEXT_AT, 'customer')
        summary = self.pos.with_user(self.pos_user).wo_orders_summary()
        self.assertIn('count', summary)

    def test_handover_once_per_day_per_time(self):
        """Criterion 30."""
        config_id = self.config.id
        at_1650 = self.pos.with_user(self.pos_user).with_context(wo_now=datetime(2026, 12, 15, 13, 50))
        self.assertEqual(at_1650.wo_handover_due(config_id), [])
        at_1700 = self.pos.with_user(self.pos_user).with_context(wo_now=datetime(2026, 12, 15, 17, 0))
        self.assertEqual(at_1700.wo_handover_due(config_id), ['16:45'])
        at_1700.wo_handover_mark(config_id, '16:45')
        self.assertEqual(at_1700.wo_handover_due(config_id), [])

    def test_search_shows_location_and_due(self):
        """Criterion 28."""
        order = self._sync(self._wo_order_data())
        work_order = self._wo_for(order)
        work_order.location_id = self.env.ref('shop_work_order.location_shelf_1')
        found = self.pos.with_user(self.pos_user).wo_find('0551234567')['orders']
        row = next(card for card in found if card['id'] == work_order.id)
        self.assertEqual(row['location'], 'Shelf 1')
        self.assertIn('amount_due', row)

    def test_card_names_the_items_and_their_steps(self):
        """Decision D14: a card says what was ordered and, in the workshop, where each item is."""
        work_order = self._wo_for(self._sync(self._wo_order_data(lines=[(self.sticker, 2), (self.card, 5)])))
        work_order.file_path = 'Z:\\a.pdf'
        for item in work_order.item_ids:
            self.env['shop.work.step'].create({'item_id': item.id, 'station_id': self.printing.id, 'group': 1})
        service = self.pos.with_user(self.pos_user)
        card = service.wo_find(work_order.name)['orders'][0]
        self.assertEqual(card['items'], [
            {'name': 'Sticker', 'qty': 2.0, 'picked_up': False, 'steps': []},
            {'name': 'Card', 'qty': 5.0, 'picked_up': False, 'steps': []}])
        work_order.action_send_to_workshop()
        work_order.item_ids[0].step_ids.action_done()
        card = service.wo_orders_summary()['tabs']['workshop'][0]
        self.assertEqual([item['steps'] for item in card['items']], [
            [{'station': 'Printing', 'state': 'done'}], [{'station': 'Printing', 'state': 'ready'}]])

    def test_followup_note_has_the_shop_time(self):
        """Decision D14: the cashier reads the note's time on the shop's clock, without seconds."""
        self.env.ref('shop_work_order.shop_hours_calendar').tz = 'Asia/Bahrain'  # UTC+3
        with freeze_time('2026-12-16 21:30:40'):
            self.pos.wo_create_followup(self.partner.id, self.partner.phone, 'Wants a sign', NEXT_AT, 'us')
        followup = self.pos.wo_orders_summary()['followups'][0]
        # 12-hour clock (the shop's request of 19/12/2026): half past midnight is 12:30 AM.
        self.assertEqual(followup['summaries'], ['Wants a sign (17/12 12:30 AM, %s)' % self.env.user.name])

    def test_lists_show_only_the_companies_of_the_user(self):
        """Work orders belong to a company (spec 11), also where the service reads with sudo()."""
        other = self.env['res.company'].create({'name': 'Other shop'})
        values = {'partner_id': self.partner.id, 'pickup_datetime': '2026-12-20 12:00:00', 'note': 'x'}
        mine, theirs = self.env['shop.work.order'].sudo().create([values, dict(values, company_id=other.id)])
        self.env['crm.lead'].sudo()._wo_create(self.partner, 'Theirs', NEXT_AT, 'us').company_id = other
        service = self.pos.with_user(self.pos_user)
        summary = service.wo_orders_summary()
        shown = [card['id'] for card in summary['tabs']['design']]
        self.assertIn(mine.id, shown)
        self.assertNotIn(theirs.id, shown)
        self.assertNotIn(theirs.id, [alert.get('order_id') for alert in summary['alerts']])
        self.assertNotIn('Theirs', [card['name'] for card in summary['followups']])
        self.assertNotIn(theirs.id, [card['id'] for card in service.wo_find(self.partner.name)['orders']])
        self.assertEqual(service.wo_due_count('2026-12-20'), 1)

    def test_details_show_the_note(self):
        """Decision D14: the note is on the details screen, not only on the ticket."""
        work_order = self._wo_for(self._sync(self._wo_order_data()))
        self.assertEqual(self.pos.with_user(self.pos_user).wo_order_detail(work_order.id)['note'], 'Test note')

    def test_formatted_phone_finds_customer(self):
        """Criterion 8: the number is found however it was typed in the customer's record."""
        partner = self.env['res.partner'].create({'name': 'Formatted', 'phone': '3344 55-66'})
        pos = self.pos.with_user(self.pos_user)
        self.assertEqual(pos.wo_find_or_create_customer('33445566')['id'], partner.id)
        order = self.env['shop.work.order'].create({'partner_id': partner.id, 'pickup_datetime': NEXT_AT})
        self.assertIn(order.id, [card['id'] for card in pos.wo_find('33445566')['orders']])
        self.assertIn(order.id, [card['id'] for card in pos.wo_find('formatted')['orders']])

    def test_followup_card_has_the_note_for_the_workshop(self):
        """Spec 7.2: 'Convert to Order' takes what the customer wants, not the latest chatter line. Since the shop's
        request of 28/12/2026 it takes every follow-up, not only the last one."""
        pos = self.pos.with_user(self.pos_user)
        lead_id = pos.wo_create_followup(self.partner.id, '0551234567', 'Wants 50 stickers', NEXT_AT, 'customer')
        pos.wo_create_followup(self.partner.id, '0551234567', 'Matt, 5 x 5 cm', NEXT_AT, 'customer')
        pos.wo_card_no_reply(lead_id, NEXT_AT)
        card = next(c for c in pos.wo_orders_summary()['followups'] if c['id'] == lead_id)
        self.assertEqual(card['note'], 'Wants 50 stickers\nMatt, 5 x 5 cm')
        self.assertEqual(len(card['summaries']), 3)
        self.assertIn('Wants 50 stickers', card['summaries'][2])

    def test_manual_time_outside_hours_is_reported(self):
        """Spec 9.1: allowed, with a warning."""
        pos = self.pos.with_user(self.pos_user)
        self.assertFalse(pos.wo_hours_warning('2026-12-21 10:00:00'))
        self.assertEqual(pos.wo_hours_warning('2026-12-21 23:00:00'), "This time is outside shop hours.")

    def _sent_order(self):
        """One item, Printing then Gluing, in the workshop."""
        order = self.env['shop.work.order'].create({'partner_id': self.partner.id, 'pickup_datetime': NEXT_AT})
        pos = self.pos.with_user(self.pos_user)
        pos.wo_save_and_send(order.id, [{'name': 'Sign', 'qty': 2, 'steps': [
            {'station_id': self.printing.id, 'group': 1}, {'station_id': self.gluing.id, 'group': 2},
        ]}], 'Z:\\a.pdf')
        return order, pos

    # ----- what the designer reads, and the previews (the shop's requests of 19/12/2026) -------------

    def test_designer_sees_the_change_request_and_the_notes(self):
        order = self.env['shop.work.order'].create({
            'partner_id': self.partner.id, 'pickup_datetime': NEXT_AT, 'state': 'approval'})
        order.message_post(body='Customer prefers blue', message_type='comment', subtype_xmlid='mail.mt_note')
        pos = self.pos.with_user(self.pos_user)
        pos.wo_pos_action(order.id, 'changes_requested', {'note': 'Darker colour, bigger text'})
        detail = pos.wo_order_detail(order.id)
        self.assertEqual(
            (detail['change_request']['note'], detail['change_request']['author']),
            ('Darker colour, bigger text', self.pos_user.name))
        texts = [note['text'] for note in detail['notes']]
        # What people wrote, the newest first; not Odoo's own "created" line.
        self.assertEqual(texts, ['Changes requested: Darker colour, bigger text', 'Customer prefers blue'])
        self.assertTrue(all(texts) and all(note['when'] and note['author'] for note in detail['notes']))
        # Once the new design is sent to the customer, the request is no longer the designer's task.
        order.write({'state': 'approval'})
        self.assertFalse(pos.wo_order_detail(order.id)['change_request'])

    def _send_with_previews(self):
        """Sign: a picture for the whole item and one for the printing step."""
        order = self.env['shop.work.order'].create({'partner_id': self.partner.id, 'pickup_datetime': NEXT_AT})
        pos = self.pos.with_user(self.pos_user)
        pos.wo_save_and_send(order.id, [{'name': 'Sign', 'qty': 1, 'file_path': 'Z:\\sign', 'preview_image': PNG,
                                         'steps': [
            {'station_id': self.printing.id, 'group': 1, 'file_path': 'Z:\\print.pdf', 'preview_image': PNG},
            {'station_id': self.gluing.id, 'group': 2},
        ]}])
        return order, pos

    def test_a_preview_for_each_path(self):
        order, pos = self._send_with_previews()
        item = order.item_ids
        printing = item.step_ids.filtered(lambda s: s.station_id == self.printing)
        self.assertTrue(item.preview_image and printing.preview_image)
        detail = pos.wo_order_detail(order.id)['items'][0]
        self.assertTrue(detail['image_thumb'])
        self.assertEqual([bool(step['image_thumb']) for step in detail['steps']], [True, False])
        # After a return the dialog sends no picture again: it names where each one was.
        order.action_return_to_design()
        pos.wo_save_and_send(order.id, [{'id': item.id, 'name': 'Sign', 'qty': 1, 'file_path': 'Z:\\sign',
                                         'image_from_item': True, 'steps': [
            {'station_id': self.printing.id, 'group': 1, 'file_path': 'Z:\\print.pdf', 'image_from_step': printing.id},
            {'station_id': self.gluing.id, 'group': 2},
        ]}])
        again = item.step_ids.filtered(lambda s: s.station_id == self.printing)
        self.assertNotEqual(again, printing)  # a new step, with the same picture
        self.assertTrue(item.preview_image and again.preview_image)
        self.assertFalse(item.step_ids.filtered(lambda s: s.station_id == self.gluing).preview_image)

    def test_previews_are_deleted_when_the_order_is_finished(self):
        Attachment = self.env['ir.attachment'].sudo()

        def previews(order):
            return Attachment.search_count([
                '|', '&', ('res_model', '=', 'shop.work.item'), ('res_id', 'in', order.item_ids.ids),
                '&', ('res_model', '=', 'shop.work.step'), ('res_id', 'in', order.step_ids.ids),
                ('res_field', 'like', 'preview_image%'),
            ])

        picked, _pos = self._send_with_previews()
        self.assertTrue(previews(picked))
        picked.step_ids.filtered(lambda s: s.state == 'ready').action_done()
        picked.step_ids.filtered(lambda s: s.state == 'ready').action_done()
        picked.location_id = self.env.ref('shop_work_order.location_shelf_1')
        picked.action_picked_up()
        self.assertEqual(previews(picked), 0)
        cancelled, _pos = self._send_with_previews()
        cancelled.action_cancel()
        self.assertEqual(previews(cancelled), 0)

    def test_ready_delivery_orders_have_their_own_tab(self):
        """The shop's request of 19/12/2026: what waits to be delivered is apart from what waits on the shelf.
        Before it is ready, a delivery order stays in its stage, where the designer and the workshop see it."""
        WO = self.env['shop.work.order']
        values = {'partner_id': self.partner.id, 'pickup_datetime': NEXT_AT}
        to_deliver = WO.create(dict(values, state='ready', is_delivery=True))
        on_shelf = WO.create(dict(values, state='ready'))
        in_design = WO.create(dict(values, state='design', is_delivery=True))
        tabs = self.pos.with_user(self.pos_user).wo_orders_summary()['tabs']

        def ids(tab):
            return [card['id'] for card in tabs[tab]]

        self.assertIn(to_deliver.id, ids('delivery'))
        self.assertNotIn(to_deliver.id, ids('ready'))
        self.assertIn(on_shelf.id, ids('ready'))
        self.assertIn(in_design.id, ids('design'))
        self.assertNotIn(in_design.id, ids('delivery'))

    def test_no_reply_keeps_a_note(self):
        """The shop's request of 19/12/2026: what happened on the call is written with the No reply. It is not
        the customer's request, so it does not become the order's note on Convert to Order."""
        pos = self.pos.with_user(self.pos_user)
        lead_id = pos.wo_create_followup(self.partner.id, '0551234567', 'Wants stickers', NEXT_AT, 'customer')

        def card():
            return next(c for c in pos.wo_orders_summary()['followups'] if c['id'] == lead_id)

        pos.wo_card_no_reply(lead_id, NEXT_AT, 'Phone switched off')
        self.assertEqual((card()['summaries'][0], card()['note']),
                         ('No reply: Phone switched off', 'Wants stickers'))
        pos.wo_card_no_reply(lead_id, NEXT_AT)  # without a note, as before
        self.assertEqual(card()['summaries'][0], 'No reply')

    # ----- a part picked up first; payment before the order leaves (the shop's requests of 19/12/2026) -----

    def _two_items_in_workshop(self, payments=None):
        """Sticker (Gluing) and Card (Printing, then Gluing), sold on one receipt, in the workshop."""
        order = self._wo_for(self._sync(self._wo_order_data(lines=[(self.sticker, 2), (self.card, 1)],
                                                             payments=payments)))
        sticker, card = order.item_ids
        pos = self.pos.with_user(self.pos_user)
        pos.wo_save_and_send(order.id, [
            {'id': sticker.id, 'name': 'Sticker', 'qty': 2, 'steps': [{'station_id': self.gluing.id, 'group': 1}]},
            {'id': card.id, 'name': 'Card', 'qty': 1, 'file_path': 'Z:\\card.pdf', 'steps': [
                {'station_id': self.printing.id, 'group': 1}, {'station_id': self.gluing.id, 'group': 2}]},
        ])
        return order, sticker, card, pos

    def _finish(self, item):
        while item.step_ids.filtered(lambda s: s.state == 'ready'):
            item.step_ids.filtered(lambda s: s.state == 'ready').action_done()

    def test_a_finished_item_is_picked_up_first(self):
        order, sticker, card, pos = self._two_items_in_workshop()
        self.assertFalse(pos.wo_order_detail(order.id)['partial_items'])  # nothing finished yet
        self._finish(sticker)
        self.assertEqual([item['id'] for item in pos.wo_order_detail(order.id)['partial_items']], [sticker.id])
        pos.wo_pos_action(order.id, 'partial_pickup', {'item_ids': [sticker.id]})
        self.assertEqual((bool(sticker.picked_up_at), sticker.picked_up_by), (True, self.pos_user))
        self.assertEqual(order.state, 'workshop')  # the card is still being made
        detail = pos.wo_order_detail(order.id)
        self.assertFalse(detail['partial_items'])
        self.assertEqual([bool(item['picked_up']) for item in detail['items']], [True, False])
        self.assertIn('Sticker', detail['notes'][0]['text'])
        # What the workshop has not finished cannot be handed over.
        with self.assertRaises(UserError):
            pos.wo_pos_action(order.id, 'partial_pickup', {'item_ids': [card.id]})
        # When the rest is ready, the button is gone: Picked Up hands over the rest and closes the order.
        self._finish(card)
        self.assertEqual(order.state, 'ready')
        self.assertFalse(pos.wo_order_detail(order.id)['partial_items'])
        with self.assertRaises(UserError):
            pos.wo_pos_action(order.id, 'partial_pickup', {'item_ids': [card.id]})
        picked_first = sticker.picked_up_at
        order.location_id = self.env.ref('shop_work_order.location_shelf_1')
        pos.wo_pos_action(order.id, 'picked_up')
        self.assertEqual(order.state, 'done')
        self.assertTrue(card.picked_up_at)
        self.assertEqual(sticker.picked_up_at, picked_first)

    def test_the_last_pickup_waits_for_the_payment(self):
        """Sold on the customer's account: the order is not handed over while the customer owes."""
        order, sticker, card, pos = self._two_items_in_workshop(payments=[(self.pay_later_pm, 25)])
        self._finish(sticker)
        pos.wo_pos_action(order.id, 'partial_pickup', {'item_ids': [sticker.id]})  # a part: no payment asked
        self._finish(card)
        order.location_id = self.env.ref('shop_work_order.location_shelf_1')
        self.assertEqual(pos.wo_order_detail(order.id)['owed'], 25)
        with self.assertRaises(UserError):
            pos.wo_pos_action(order.id, 'picked_up')
        self.assertEqual(order.state, 'ready')
        # A customer who pays on account, such as a company, takes the order now.
        self.partner.wo_pays_on_account = True
        detail = pos.wo_order_detail(order.id)
        self.assertEqual((detail['owed'], detail['card']['on_account']), (0, True))
        pos.wo_pos_action(order.id, 'picked_up')
        self.assertEqual(order.state, 'done')

    def test_a_delivery_leaves_only_paid(self):
        """A delivery is paid before it leaves the shop, not to the driver."""
        order, sticker, card, pos = self._two_items_in_workshop(payments=[(self.pay_later_pm, 25)])
        order.is_delivery = True
        self._finish(sticker)
        self._finish(card)
        order.location_id = self.env.ref('shop_work_order.location_shelf_1')
        pos.wo_pos_action(order.id, 'schedule_delivery', {'delivery_datetime': NEXT_AT})
        with self.assertRaises(UserError):
            pos.wo_pos_action(order.id, 'out_for_delivery')
        self.assertFalse(order.delivery_out_at)
        self.partner.wo_pays_on_account = True
        pos.wo_pos_action(order.id, 'out_for_delivery')
        self.assertTrue(order.delivery_out_at)

    def test_ticket_has_no_phone(self):
        """The shop's decision of 19/12/2026, against spec 7.6: the workshop does not need the customer's number."""
        order, pos = self._sent_order()
        self.assertTrue(order.phone)
        ticket = pos.wo_ticket_data(order.id)
        self.assertNotIn('phone', ticket)
        self.assertNotIn(order.phone, str(ticket))

    def test_finished_steps_survive_return_to_design(self):
        """Spec 6.1: done steps stay done; the route after them can change."""
        order, pos = self._sent_order()
        printing = order.item_ids.step_ids.filtered(lambda s: s.station_id == self.printing)
        printing.action_done()
        order.action_return_to_design()
        item = order.item_ids
        pos.wo_save_and_send(order.id, [{'id': item.id, 'name': 'Sign', 'qty': 2, 'steps': [
            {'station_id': self.printing.id, 'group': 1}, {'station_id': self.co2.id, 'group': 2},
        ]}], 'Z:\\a.pdf')
        self.assertEqual(order.item_ids, item)
        self.assertEqual(printing.state, 'done')
        self.assertEqual([(s.station_id, s.state) for s in item.step_ids],
                         [(self.printing, 'done'), (self.co2, 'ready')])
        self.assertEqual(order.ticket_version, 2)

    def test_refused_send_changes_nothing(self):
        """Criterion 16: a missing path refuses the whole change, including a deleted item."""
        order = self.env['shop.work.order'].create({'partner_id': self.partner.id, 'pickup_datetime': NEXT_AT})
        item = self.env['shop.work.item'].create({'work_order_id': order.id, 'name': 'Old item'})
        with self.assertRaises(UserError):
            self.pos.with_user(self.pos_user).wo_save_and_send(order.id, [
                {'name': 'Sign', 'qty': 1, 'steps': [{'station_id': self.printing.id, 'group': 1}]}])
        self.assertEqual(order.item_ids, item)
        self.assertEqual(order.state, 'design')

    # ----- the send dialog after the shop's request of 19/12/2026 ---------------------------

    def test_receipt_items_keep_their_name_and_quantity(self):
        """What was sold is not changed in the send dialog; merging is gone with it."""
        order = self._wo_for(self._sync(self._wo_order_data(lines=[(self.sticker, 2), (self.card, 1)])))
        first, second = order.item_ids
        pos = self.pos.with_user(self.pos_user)
        self.assertEqual([item['locked'] for item in pos.wo_order_detail(order.id)['items']], [True, True])
        pos.wo_save_items(order.id, [
            {'id': first.id, 'name': 'Changed', 'qty': 9, 'merged_ids': [second.id], 'steps': []},
            {'id': second.id, 'name': 'Card', 'qty': 1, 'steps': []},
        ])
        self.assertEqual([(item.name, item.qty) for item in order.item_ids], [('Sticker', 2.0), ('Card', 1.0)])

    def test_receipt_item_cannot_be_deleted(self):
        """The shop's request of 19/12/2026: what was sold stays on the work order."""
        order = self._wo_for(self._sync(self._wo_order_data(lines=[(self.sticker, 2), (self.card, 1)])))
        first, second = order.item_ids
        with self.assertRaises(UserError):
            self.pos.with_user(self.pos_user).wo_save_items(
                order.id, [{'id': first.id, 'name': 'Sticker', 'qty': 2, 'steps': []}])
        self.assertEqual(order.item_ids, first | second)

    def test_receipt_item_without_a_station_is_not_workshop_work(self):
        """A sold line such as a design fee gets no station: it does not stop the send, is not on the ticket,
        and the order is ready when the items with stations are done."""
        order = self._wo_for(self._sync(self._wo_order_data(lines=[(self.sticker, 2), (self.card, 1)])))
        sticker, card = order.item_ids
        pos = self.pos.with_user(self.pos_user)
        pos.wo_save_and_send(order.id, [
            {'id': sticker.id, 'name': 'Sticker', 'qty': 2, 'steps': [{'station_id': self.gluing.id, 'group': 1}]},
            {'id': card.id, 'name': 'Card', 'qty': 1, 'steps': []},
        ])
        self.assertEqual(order.state, 'workshop')
        self.assertEqual([item['name'] for item in pos.wo_ticket_data(order.id)['items']], ['Sticker'])
        sticker.step_ids.action_done()
        self.assertEqual(order.state, 'ready')

    def test_no_item_is_added_to_a_sold_order(self):
        """Items are added by hand only on an order without a receipt, such as a sample."""
        order = self._wo_for(self._sync(self._wo_order_data(lines=[(self.sticker, 2)])))
        sticker = order.item_ids
        with self.assertRaises(UserError):
            self.pos.with_user(self.pos_user).wo_save_items(order.id, [
                {'id': sticker.id, 'name': 'Sticker', 'qty': 2, 'steps': []},
                {'name': 'Extra', 'qty': 1, 'steps': []},
            ])
        self.assertEqual(order.item_ids, sticker)

    def test_order_needs_at_least_one_station(self):
        order = self._wo_for(self._sync(self._wo_order_data(lines=[(self.sticker, 2)])))
        with self.assertRaises(UserError):
            self.pos.with_user(self.pos_user).wo_save_and_send(
                order.id, [{'id': order.item_ids.id, 'name': 'Sticker', 'qty': 2, 'steps': []}])
        self.assertEqual(order.state, 'design')

    def test_items_added_by_hand_can_be_changed(self):
        order = self.env['shop.work.order'].create({'partner_id': self.partner.id, 'pickup_datetime': NEXT_AT})
        pos = self.pos.with_user(self.pos_user)
        pos.wo_save_items(order.id, [{'name': 'Sign', 'qty': 1, 'steps': []}])
        item = order.item_ids
        self.assertFalse(pos.wo_order_detail(order.id)['items'][0]['locked'])
        pos.wo_save_items(order.id, [{'id': item.id, 'name': 'Big sign', 'qty': 2, 'steps': []}])
        self.assertEqual((item.name, item.qty), ('Big sign', 2.0))

    def test_routes_and_step_files_are_saved_and_printed(self):
        order = self.env['shop.work.order'].create({'partner_id': self.partner.id, 'pickup_datetime': NEXT_AT})
        pos = self.pos.with_user(self.pos_user)
        pos.wo_save_and_send(order.id, [{'name': 'Sign', 'qty': 1, 'file_path': 'Z:\\sign', 'steps': [
            {'station_id': self.printing.id, 'group': 1, 'route': 1, 'file_path': '"Z:\\print.pdf"'},
            {'station_id': self.gluing.id, 'group': 2, 'route': 1},
            {'station_id': self.co2.id, 'group': 1, 'route': 2, 'file_path': 'Z:\\cut.dxf'},
        ]}])
        steps = pos.wo_order_detail(order.id)['items'][0]['steps']
        self.assertEqual([(s['route'], s['group'], s['file_path']) for s in steps],
                         [(1, 1, 'Z:\\print.pdf'), (1, 2, False), (2, 1, 'Z:\\cut.dxf')])
        ticket = pos.wo_ticket_data(order.id)['items'][0]
        self.assertEqual(ticket['file_path'], 'Z:\\sign')
        self.assertEqual([(s['station'], s['route'], s['file_path']) for s in ticket['steps']], [
            (self.printing.name, 1, 'Z:\\print.pdf'), (self.gluing.name, 1, False), (self.co2.name, 2, 'Z:\\cut.dxf')])

    def test_finished_step_keeps_its_route(self):
        """The same station in two routes: after a return, the finished one is matched in its own route."""
        order = self.env['shop.work.order'].create({'partner_id': self.partner.id, 'pickup_datetime': NEXT_AT})
        pos = self.pos.with_user(self.pos_user)
        route = [{'station_id': self.gluing.id, 'group': 1, 'route': 1},
                 {'station_id': self.gluing.id, 'group': 1, 'route': 2}]
        pos.wo_save_and_send(order.id, [{'name': 'Sign', 'qty': 1, 'steps': route}])
        second = order.item_ids.step_ids.filtered(lambda s: s.route == 2)
        second.action_done()
        order.action_return_to_design()
        pos.wo_save_and_send(order.id, [{'id': order.item_ids.id, 'name': 'Sign', 'qty': 1, 'steps': route}])
        self.assertEqual(second.exists().state, 'done')
        self.assertEqual(second.route, 2)
        self.assertEqual(order.item_ids.step_ids.filtered(lambda s: s.route == 1).state, 'ready')
