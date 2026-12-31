# Part of the shop_work_order module. See work-orders-module-spec.md.
"""The problems found in the check of 24/12/2026, one test for each (server side)."""
from datetime import datetime, timedelta

from odoo.exceptions import UserError
from odoo.tests import Form, TransactionCase, new_test_user, tagged

from odoo.addons.shop_work_order.models import pos_service

from .wo_common import WorkOrderPosCommon

NEXT_AT = '2026-12-21 10:00:00'
NOW = datetime(2026, 12, 20, 12, 0)


class AuditCommon(WorkOrderPosCommon):

    def setUp(self):
        super().setUp()
        # The suite also runs on a copy of a working shop.
        self.env['shop.work.device'].search([]).active = False
        self.pos_user = self.env['res.users'].create({
            'name': 'Counter staff', 'login': 'counter_staff_audit',
            'groups_id': [(6, 0, [self.env.ref('point_of_sale.group_pos_user').id])],
        })
        self.pos = self.env['shop.work.pos'].with_user(self.pos_user)
        self.shelf = self.env.ref('shop_work_order.location_shelf_1')

    def _order(self, **values):
        return self.env['shop.work.order'].create(dict({
            'partner_id': self.partner.id, 'pickup_datetime': '2026-12-20 18:00:00'}, **values))

    def _item(self, order, *stations, name='Sign'):
        """An item whose stations follow each other; a tuple of stations works in parallel."""
        item = self.env['shop.work.item'].create({'work_order_id': order.id, 'name': name, 'file_path': 'Z:\\a.pdf'})
        for group, together in enumerate(stations, start=1):
            for station in together if isinstance(together, tuple) else (together,):
                self.env['shop.work.step'].create({'item_id': item.id, 'station_id': station.id, 'group': group})
        return item

    def _alerts_of(self, order, now=NOW):
        alerts = self.env['shop.work.alerts']._compute(now)
        return [alert['key'] for alert in alerts if alert.get('order_id') == order.id]

    def _set(self, key, value):
        self.env['ir.config_parameter'].sudo().set_param('shop_work_order.%s' % key, value)

    def _invoice(self, partner, amount, company=None):
        """An invoice of another day that is not paid."""
        self.env['account.move'].with_company(company or self.env.company).create({
            'move_type': 'out_invoice', 'partner_id': partner.id,
            'invoice_line_ids': [(0, 0, {'name': 'Earlier', 'quantity': 1, 'price_unit': amount, 'tax_ids': False})],
        }).action_post()
        self.env.invalidate_all()

    def _receive(self, amount):
        """The customer pays at the counter: a receivable entry with the money, as Settle Due makes."""
        receivable = self.partner.property_account_receivable_id
        bank = self.env['account.journal'].search([
            ('type', '=', 'bank'), ('company_id', '=', self.env.company.id)], limit=1)
        self.env['account.move'].create({'journal_id': bank.id, 'line_ids': [
            (0, 0, {'account_id': bank.default_account_id.id, 'debit': amount, 'name': 'Paid'}),
            (0, 0, {'account_id': receivable.id, 'partner_id': self.partner.id, 'credit': amount, 'name': 'Paid'}),
        ]}).action_post()
        self.env.invalidate_all()


@tagged('post_install', '-at_install')
class TestSearch(AuditCommon):

    def test_the_open_order_is_found_among_many_finished(self):
        """1. A regular customer: the open order is the first result, whatever was finished before it."""
        self.env['shop.work.order'].create([{
            'partner_id': self.partner.id, 'pickup_datetime': '2026-01-01 10:00:00', 'state': 'done',
        } for _n in range(30)])
        order = self._order()
        for query in ('0551234567', self.partner.name):
            with self.subTest(query=query):
                self.assertEqual(self.pos.wo_find(query)['orders'][0]['id'], order.id)
        # The finished ones follow, the newest first, and what is left out is said.
        found = self.pos.wo_find('0551234567')
        finished = [card['id'] for card in found['orders'][1:]]
        self.assertEqual(finished, sorted(finished, reverse=True))
        self.assertEqual(len(finished) + found['more'], 30)
        self.assertGreater(found['more'], 0)

    def test_follow_ups_are_found(self):
        """1. By the number, the customer's name and what was written."""
        partner = self.env['res.partner'].create({'name': 'Villa 44', 'phone': '3344 5566'})
        lead_id = self.pos.wo_create_followup(partner.id, partner.phone, 'Wants a neon sign', NEXT_AT, 'us')
        closed_id = self.pos.wo_create_followup(
            self.partner.id, self.partner.phone, 'Neon, too expensive', NEXT_AT, 'us')
        self.pos.wo_card_close_no_reply(closed_id)
        for query in ('33445566', '4455', 'villa', 'neon'):
            with self.subTest(query=query):
                self.assertEqual([card['id'] for card in self.pos.wo_find(query)['followups']], [lead_id])
        self.assertEqual(self.pos.wo_find('nothing like this'), {'orders': [], 'followups': [], 'more': 0})
        self.assertEqual(self.pos.wo_find('  '), {'orders': [], 'followups': [], 'more': 0})

    def test_the_number_counts_things_not_alerts(self):
        """10. One late order with a problem and two silent laptops are two things to do; the number said four."""
        before = self.pos.wo_orders_summary()['count']
        hours = self.env.ref('shop_work_order.shop_hours_calendar')
        hours.attendance_ids.write({'hour_from': 0, 'hour_to': 24})  # laptops matter only in shop hours
        order = self._order(state='workshop', pickup_datetime='2026-01-01 10:00:00')
        self._item(order, self.gluing).step_ids.state = 'problem'
        self.env['shop.work.device'].create([{'name': name, 'audio_ok': True} for name in ('Laptop A', 'Laptop B')])
        summary = self.pos.with_context(wo_now=datetime(2026, 12, 20, 12, 0)).wo_orders_summary()
        alerts = summary['alerts']
        self.assertEqual({a['key'] for a in alerts if a.get('order_id') == order.id}, {'late', 'problem'})
        self.assertEqual([a['key'] for a in alerts if a.get('device_id')], ['station_offline'] * 2)
        self.assertEqual(summary['count'], before + 2)
        self.assertEqual(summary['alert_count'], len(alerts))  # the sound follows the alerts

    def test_more_open_orders_than_the_screen_shows(self):
        """The order left out of the lists is counted, not silently missing."""
        self.assertEqual(self.pos.wo_orders_summary()['hidden_orders'], 0)
        self._order()
        self._order()
        self.patch(pos_service, 'OPEN_LIMIT', 1)
        self.assertEqual(self.pos.wo_orders_summary()['hidden_orders'],
                         self.env['shop.work.order'].search_count([('state', 'not in', ['done', 'cancel'])]) - 1)


@tagged('post_install', '-at_install')
class TestHandOver(AuditCommon):

    def test_a_pickup_by_mistake_is_brought_back(self):
        """2. Picked Up pressed on the wrong order: back to Ready, with what was taken earlier kept."""
        order = self._order(state='ready', location_id=self.shelf.id, ready_at=NOW)
        first, second = self._item(order, self.gluing), self._item(order, self.gluing)
        earlier = datetime(2026, 12, 19, 9, 0)
        first.write({'picked_up_at': earlier, 'picked_up_by': self.env.user.id})
        self.pos.wo_pos_action(order.id, 'picked_up')
        self.assertEqual(order.state, 'done')
        self.pos.wo_pos_action(order.id, 'back_to_ready')
        self.assertEqual((order.state, order.done_at, order.location_id), ('ready', False, self.shelf))
        self.assertEqual((first.picked_up_at, second.picked_up_at), (earlier, False))
        self.assertFalse(second.picked_up_by)
        self.assertIn(self.pos_user.name, self.pos.wo_order_detail(order.id)['notes'][0]['author'])
        with self.assertRaises(UserError):  # only a finished order
            self.pos.wo_pos_action(order.id, 'back_to_ready')

    def test_a_delivery_by_mistake_is_brought_back(self):
        """2. Back to "out for delivery", where Delivered and Returned are offered."""
        order = self._order(state='ready', is_delivery=True, location_id=self.shelf.id, ready_at=NOW,
                            delivery_datetime=NOW, delivery_out_at=NOW)
        self.pos.wo_pos_action(order.id, 'delivered')
        self.assertEqual(order.state, 'done')
        self.pos.wo_pos_action(order.id, 'back_to_ready')
        self.assertEqual((order.state, order.delivered_at, order.delivery_out_at), ('ready', False, NOW))

    def test_the_amount_due_goes_after_the_payment(self):
        """3. Sold on the customer's account, then paid: the card no longer says that the customer owes."""
        order = self._wo_for(self._sync(self._wo_order_data(payments=[(self.pay_later_pm, 20)])))
        self.assertEqual(self.pos.wo_order_detail(order.id)['card']['amount_due'], 20)
        self._invoice(self.partner, 7)  # of another day: it does not make this order dearer
        self.assertEqual(self.pos.wo_order_detail(order.id)['card']['amount_due'], 20)
        self.partner.wo_pays_on_account = True  # still shown to the cashier, but it does not stop the pickup
        self.assertEqual(self.pos.wo_order_detail(order.id)['card']['amount_due'], 20)
        self._receive(22)
        self.assertEqual(self.pos.wo_order_detail(order.id)['card']['amount_due'], 5)
        self._receive(5)
        self.assertEqual(self.pos.wo_order_detail(order.id)['card']['amount_due'], 0)
        self.assertEqual(order.pay_later_amount, 20)  # what was sold on the account that day stays known

    def test_undo_is_refused_after_a_pickup(self):
        """What the customer has taken cannot go back to the station."""
        order = self._order()
        taken, other = self._item(order, self.gluing), self._item(order, self.gluing)
        order.action_send_to_workshop()
        taken.step_ids.action_done()
        order.action_partial_pickup(taken.ids)
        with self.assertRaises(UserError):
            taken.step_ids.action_undo()
        other.step_ids.action_done()
        order.location_id = self.shelf
        order.action_picked_up()
        with self.assertRaises(UserError):
            other.step_ids.action_undo()
        self.assertEqual(order.state, 'done')


@tagged('post_install', '-at_install')
class TestApprovedOrder(AuditCommon):

    def _approved(self):
        order = self._order()
        self._item(order, self.gluing)
        order.action_sent_to_customer(datetime(2026, 12, 20, 11, 0))
        return order

    def test_an_approved_order_says_so(self):
        """4. The customer has approved: nobody is told to contact them, but to send the order."""
        order = self._approved()
        order.pickup_datetime = NOW + timedelta(hours=1)
        self.assertEqual(self._alerts_of(order), ['approval_risk', 'approval_followup'])
        self.assertFalse(self.pos.wo_order_detail(order.id)['card']['approved'])
        order.action_customer_approved()
        self.assertEqual(self._alerts_of(order), ['approved_not_sent'])
        self.assertTrue(self.pos.wo_order_detail(order.id)['card']['approved'])
        order.action_send_to_workshop()
        self.assertEqual(self._alerts_of(order), [])
        self.assertFalse(self.pos.wo_order_detail(order.id)['card']['approved'])

    def test_a_new_design_needs_a_new_approval(self):
        """4. Back from the workshop, changed and sent to the customer again: the old approval is not enough."""
        order = self._approved()
        order.action_customer_approved()
        order.action_send_to_workshop()
        order.action_return_to_design()
        self.assertTrue(self.pos.wo_order_detail(order.id)['can_send'])
        order.action_sent_to_customer(datetime(2026, 12, 20, 11, 0))
        self.assertFalse(self.pos.wo_order_detail(order.id)['can_send'])

    def test_previously_approved_offers_only_approved_orders(self):
        """An order that nobody approved is not a source: it was offered, and it opened the send dialog."""
        never = self._order()
        self._item(never, self.gluing)
        approved = self._approved()
        approved.action_customer_approved()
        made = self._order()
        self._item(made, self.gluing)
        made.action_send_to_workshop()
        target = self._order()
        offered = [card['id'] for card in self.pos.wo_search_approved(target.id, '0551234567')]
        self.assertEqual(offered, [made.id, approved.id])  # the newest first
        self.assertEqual([card['id'] for card in self.pos.wo_search_approved(made.id, '0551234567')], [approved.id])
        with self.assertRaises(UserError):
            self.pos.wo_pos_action(target.id, 'previously_approved', {'source_id': never.id})
        self.assertFalse(target.pre_approved_from_id)
        self.pos.wo_pos_action(target.id, 'previously_approved', {'source_id': made.id})
        self.assertEqual(target.pre_approved_from_id, made)


@tagged('post_install', '-at_install')
class TestStuckOrder(AuditCommon):

    def test_an_order_sent_with_everything_done_is_ready(self):
        """5. Back to design after the last step, then sent again: the workshop has nothing to finish."""
        order = self._order()
        item = self._item(order, self.gluing)
        order.action_send_to_workshop()
        item.step_ids.action_done()
        self.assertEqual(order.state, 'ready')
        order.action_return_to_design()
        order.action_send_to_workshop()
        self.assertEqual(order.state, 'ready')
        self.assertTrue(order.ready_at)

    def test_stuck_orders_are_repaired(self):
        """5. Orders already stuck in the shop, from two laptops at the same moment: the 10-minute job frees them."""
        finished = self._order()
        item = self._item(finished, self.gluing)
        finished.action_send_to_workshop()
        item.step_ids.write({'state': 'done', 'done_at': NOW})
        waiting = self._order()
        item = self._item(waiting, (self.printing, self.co2), self.gluing)
        waiting.action_send_to_workshop()
        item.step_ids[:2].write({'state': 'done', 'done_at': NOW})
        self.assertEqual((finished.state, item.step_ids[2].state), ('workshop', 'waiting'))
        self.env['pos.order']._cron_safety_net()
        self.assertEqual(finished.state, 'ready')
        self.assertTrue(finished.ready_at)
        self.assertEqual((waiting.state, item.step_ids[2].state), ('workshop', 'ready'))
        self.assertTrue(item.step_ids[2].ready_at)

    def test_the_repair_leaves_normal_work_alone(self):
        """5. A reported problem stays a problem, and a step waits while its earlier group works."""
        order = self._order()
        item = self._item(order, (self.printing, self.co2), self.gluing)
        order.action_send_to_workshop()
        printing, co2, gluing = item.step_ids
        printing.action_problem('Wrong file')
        self.env['pos.order']._cron_safety_net()
        self.assertEqual([printing.state, co2.state, gluing.state], ['problem', 'ready', 'waiting'])
        co2.action_done()
        self.env['pos.order']._cron_safety_net()
        self.assertEqual([printing.state, co2.state, gluing.state], ['problem', 'done', 'waiting'])

    def test_a_finished_step_writes_the_order_row(self):
        """5. Two laptops finishing at the same moment read the database as it was before both. The written row
        makes PostgreSQL refuse the second one, and Odoo runs it again (tests/test_station_http.py)."""
        order = self._order()
        item = self._item(order, (self.printing, self.co2), self.gluing)
        order.action_send_to_workshop()

        def version():
            self.env.flush_all()
            self.env.cr.execute('SELECT ctid::text FROM shop_work_order WHERE id = %s', (order.id,))
            return self.env.cr.fetchone()[0]

        before = version()
        item.step_ids[0].action_done()  # the next group stays closed: nothing on the order itself changes
        self.assertNotEqual(version(), before)

    def test_a_second_round_starts_clean(self):
        """Changed after the customer was called: when it is ready again it has a new place and a new call."""
        order = self._order()
        item = self._item(order, self.gluing)
        order.action_send_to_workshop()
        item.step_ids.action_done()
        order.location_id = self.shelf
        order.action_contacted()
        order.action_return_to_design()
        order.action_send_to_workshop()
        self.assertEqual(order.state, 'ready')
        self.assertEqual(self._alerts_of(order), ['set_location'])
        order.location_id = self.shelf
        self.assertEqual(self._alerts_of(order), ['contact_customer'])

    def test_return_to_design_only_from_the_workshop_or_ready(self):
        """An order handed over was reopened in design, with its steps paused."""
        order = self._order()
        self._item(order, self.gluing)
        for state in ('design', 'approval', 'done', 'cancel'):
            order.state = state
            with self.subTest(state=state), self.assertRaises(UserError):
                order.action_return_to_design()
            self.assertEqual(order.state, state)


@tagged('post_install', '-at_install')
class TestFollowupAndPhone(AuditCommon):

    def test_a_follow_up_needs_words(self):
        """11. An empty note says nothing to whoever calls the customer."""
        for summary in ('', '  \n ', False):
            with self.subTest(summary=summary), self.assertRaises(UserError):
                self.pos.wo_create_followup(self.partner.id, self.partner.phone, summary, NEXT_AT, 'us')
        self.assertFalse(self.pos.wo_open_card_for_partner(self.partner.id))

    def test_one_card_for_two_saves_at_once(self):
        """11. Both saves see no open card, so each would make one: the customer's row is written first, and
        PostgreSQL refuses the second save, which Odoo then runs again."""
        def version():
            self.env.flush_all()
            self.env.cr.execute('SELECT ctid::text FROM res_partner WHERE id = %s', (self.partner.id,))
            return self.env.cr.fetchone()[0]

        before = version()
        self.pos.wo_create_followup(self.partner.id, self.partner.phone, 'Wants a sign', NEXT_AT, 'us')
        self.assertNotEqual(version(), before)

    def test_a_new_customer_needs_a_whole_number(self):
        """12. "12" or a number with a digit too many must not become a customer."""
        for typed in ('1', '123456', '1234567890123456'):
            with self.subTest(typed=typed), self.assertRaises(UserError):
                self.pos.wo_find_or_create_customer(typed)
        # Saved that way before: still found.
        short = self.env['res.partner'].create({'name': 'Short', 'phone': '199'})
        self.assertEqual(self.pos.wo_find_or_create_customer('199')['id'], short.id)

    def test_a_sample_from_a_card_without_a_company(self):
        lead = self.env['crm.lead'].sudo().browse(
            self.pos.wo_create_followup(self.partner.id, self.partner.phone, 'Sample please', NEXT_AT, 'us'))
        lead.company_id = False
        order = self.env['shop.work.order'].browse(self.pos.wo_sample_work_order(lead.id, NEXT_AT, 'Sample please'))
        self.assertEqual(order.company_id, self.env.company)

    def test_two_tills_answer_the_handover(self):
        """The second answer is accepted: the question was answered."""
        at_1700 = self.pos.with_context(wo_now=datetime(2026, 12, 15, 17, 0))
        at_1700.wo_handover_mark(self.config.id, '16:45')
        self.assertTrue(at_1700.wo_handover_mark(self.config.id, '16:45'))
        self.assertEqual(at_1700.wo_handover_due(self.config.id), [])


@tagged('post_install', '-at_install')
class TestSettingsPage(AuditCommon):

    def _save(self, **values):
        self.env['res.config.settings'].create(values).execute()

    def _page(self):
        return self.env['res.config.settings'].create({})

    def test_handover_times_as_people_type_them(self):
        """8. They are understood and saved in one form."""
        config = self.env['shop.work.config']
        for typed, saved in (
                ('16:45', '16:45'), ('4:45 PM', '16:45'), ('4:45pm, 9:30 pm', '16:45, 21:30'),
                ('٤:٤٥ م', '16:45'), ('١٦:٤٥، ٢١:٣٠', '16:45, 21:30'), ('9:30 ص', '09:30'),
                ('12:15 AM', '00:15'),
                ('4 PM', '16:00'), ('16.45', '16:45'), ('16:45; 21:30', '16:45, 21:30'), (' 16:45 , ', '16:45')):
            with self.subTest(typed=typed):
                self._save(wo_handover_times=typed)
                self.assertEqual(self._page().wo_handover_times, saved)
                self.assertEqual(', '.join(t.strftime('%H:%M') for t in config._handover_times()), saved)

    def test_a_wrong_handover_time_is_refused_on_the_page(self):
        """8. The page says which time is wrong and saves nothing."""
        self._save(wo_handover_times='16:45')
        for typed in ('25:00', '16:75', 'four', '16:45, x', '13:00 PM', '4'):
            with self.subTest(typed=typed), self.assertRaisesRegex(UserError, typed.split(', ')[-1]):
                self._save(wo_handover_times=typed)
        self.assertEqual(self._page().wo_handover_times, '16:45')

    def test_a_wrong_time_saved_before_does_not_stop_the_till(self):
        """8. One bad time in the settings stopped the reminder and the delivery question at every payment."""
        self._set('handover_times', '16:45, 4:45 XX')
        self._set('delivery_product_id', str(self.sticker.id))
        config = self.pos.wo_config()
        self.assertEqual(config['handover_times'], ['16:45'])
        self.assertEqual(config['delivery_product_id'], self.sticker.id)

    def test_no_handover_time_means_no_question(self):
        """8. An emptied field stays empty; it came back as 16:45."""
        self._save(wo_handover_times=False)
        self.assertFalse(self._page().wo_handover_times)
        self.assertEqual(self.env['shop.work.config']._handover_times(), [])

    def test_a_setting_that_is_not_a_number(self):
        self._set('due_soon_hours', 'two')
        self.assertEqual(self.env['shop.work.config']._param('due_soon_hours'), 2)

    def test_zero_stays_zero(self):
        """13. The page saved 0 and came back with the default."""
        names = ['wo_due_soon_hours', 'wo_design_overdue_hours', 'wo_approval_risk_hours', 'wo_not_picked_up_days',
                 'wo_suggest_close_no_reply', 'wo_delivery_soon_hours', 'wo_confirm_delivered_hours',
                 'wo_beep_interval_seconds']
        self._save(**dict.fromkeys(names, 0))
        page = self._page()
        for name in names:
            with self.subTest(name=name):
                self.assertEqual(page[name], 0)
                self.assertEqual(self.env['shop.work.config']._param(name.removeprefix('wo_')), 0)
        self._save(wo_not_picked_up_days=5)
        self.assertEqual(self.env['shop.work.config']._param('not_picked_up_days'), 5)
        with self.assertRaises(UserError):
            self._save(wo_due_soon_hours=-1)

    def test_zero_turns_an_alert_off(self):
        """13. 0 days after Ready is not "at once" but "never"."""
        ready = self._order(state='ready', location_id=self.shelf.id, contacted_at=NOW,
                            ready_at=NOW - timedelta(days=9))
        out = self._order(state='ready', is_delivery=True, location_id=self.shelf.id, ready_at=NOW,
                          delivery_datetime=NOW, delivery_out_at=NOW - timedelta(days=1))
        design = self._order(pickup_datetime=NOW)
        self.assertEqual([self._alerts_of(order) for order in (ready, out, design)],
                         [['not_picked_up'], ['confirm_delivered'], ['design_overdue']])
        for key in ('not_picked_up_days', 'confirm_delivered_hours', 'design_overdue_hours', 'suggest_close_no_reply'):
            self._set(key, '0')
        self.assertEqual([self._alerts_of(order) for order in (ready, out, design)], [[], [], []])
        lead_id = self.pos.wo_create_followup(self.partner.id, self.partner.phone, 'Wants a sign', NEXT_AT, 'us')
        self.assertFalse(self.pos.wo_card_no_reply(lead_id, NEXT_AT))


@tagged('post_install', '-at_install')
class TestSalesperson(TransactionCase):

    def test_the_order_opens_for_those_who_may_create_one(self):
        """14. A salesperson and an accountant make work orders from a sale or an invoice, then the form opens."""
        partner = self.env['res.partner'].create({'name': 'Test customer', 'phone': '0551234567'})
        order = self.env['shop.work.order'].create({
            'partner_id': partner.id, 'pickup_datetime': NOW, 'file_path': 'Z:\\a.pdf',
            'state': 'ready', 'location_id': self.env.ref('shop_work_order.location_shelf_1').id,
        })
        item = self.env['shop.work.item'].create({'work_order_id': order.id, 'name': 'Sign'})
        self.env['shop.work.step'].create({
            'item_id': item.id, 'station_id': self.env.ref('shop_work_order.station_gluing').id})
        for group in ('sales_team.group_sale_salesman', 'account.group_account_invoice'):
            user = new_test_user(self.env, 'wo_' + group.split('_')[-1], groups='base.group_user,' + group)
            with self.subTest(group=group):
                self.env.invalidate_all()
                with Form(order.with_user(user)) as form:
                    self.assertEqual(form.item_ids.edit(0).progress[:7], 'Gluing ')
                    self.assertEqual(len(form.step_ids), 1)
                # They read the order; the workshop's buttons are the manager's.
                arch = self.env['shop.work.order'].with_user(user).get_view(view_type='form')['arch']
                self.assertNotIn('action_send_to_workshop', arch)
        manager = new_test_user(self.env, 'wo_boss', groups='base.group_user,point_of_sale.group_pos_manager')
        arch = self.env['shop.work.order'].with_user(manager).get_view(view_type='form')['arch']
        self.assertIn('action_send_to_workshop', arch)
        self.assertIn('action_back_to_ready', arch)
