# Part of the shop_work_order module. See work-orders-module-spec.md.
import re
from datetime import timedelta
from unittest import mock
from uuid import uuid4

from odoo import api, fields
from odoo.exceptions import UserError
from odoo.tests import tagged

from odoo.addons.point_of_sale.tests.test_frontend import TestPointOfSaleHttpCommon

from .wo_common import open_every_day


class PosTourCommon(TestPointOfSaleHttpCommon):
    """Products, settings and one customer for the browser tours."""

    def setUp(self):
        super().setUp()
        params = self.env['ir.config_parameter'].sudo()
        # The suite also runs on a copy of a working shop, with its own devices, public holidays and
        # thousands of customers.
        self.env['shop.work.device'].search([]).active = False
        self.env['resource.calendar.leaves'].sudo().search([('resource_id', '=', False)]).unlink()
        params.set_param('point_of_sale.limited_customer_count', '100000')
        # The handover dialog depends on the time of day and would cover the screens under test.
        params.set_param('shop_work_order.handover_times', '23:59')
        self.env.ref('shop_work_order.shop_hours_calendar').tz = 'UTC'  # decision D3
        open_every_day(self.env)
        reminder = self.env['pos.category'].create({'name': 'Needs a work order'})
        params.set_param('shop_work_order.reminder_categ_ids', str(reminder.id))
        self.plain = self._product('Plain Card')
        self.sticker = self._product('Sticker Sheet', pos_categ_ids=[(6, 0, reminder.ids)])
        self.delivery = self._product('Home Delivery')
        params.set_param('shop_work_order.delivery_product_id', str(self.delivery.id))
        self.customer = self.env['res.partner'].create({'name': 'Tour Customer', 'phone': '0551112222'})
        self.main_pos_config.open_ui()  # the POS starts with an open session, as in the base tours

    def _product(self, name, **values):
        return self.env['product.product'].create(dict({
            'name': name, 'list_price': 10.0, 'available_in_pos': True, 'taxes_id': False,
        }, **values))

    def _till_in_arabic(self):
        self.env['res.lang']._activate_lang('ar_001')
        self.pos_user.lang = 'ar_001'
        # The first right-to-left page compiles its styles, which takes longer than the browser waits.
        self.authenticate('pos_user', 'pos_user')
        page = self.url_open(self._get_url(), timeout=300).text
        for asset in set(re.findall(r'"(/web/assets/[^"]+)"', page)):
            self.url_open(asset, timeout=300)

    def _unpaid_invoice(self, partner, amount):
        self.env['account.move'].create({
            'move_type': 'out_invoice', 'partner_id': partner.id,
            'invoice_line_ids': [(0, 0, {
                'name': 'Earlier work', 'quantity': 1, 'price_unit': amount, 'tax_ids': False})],
        }).action_post()

    def _open_order(self, days=2):
        return self.env['shop.work.order'].create({
            'partner_id': self.customer.id,
            'pickup_datetime': fields.Datetime.now() + timedelta(days=days),
        })

    def _paid_order(self):
        """The one POS order the tour validated."""
        order = self.env['pos.order'].search([('state', 'in', ['paid', 'done', 'invoiced'])])
        self.assertEqual(len(order), 1)
        return order

    def _work_order_of(self, pos_order):
        return self.env['shop.work.order'].search([('pos_order_id', '=', pos_order.id)])

    def _orders_to_show(self):
        """One order in design, one ready without a location, an overdue follow-up and two silent laptops."""
        design = self._open_order()
        design.note = 'Matt black'
        self.env['shop.work.item'].create({'work_order_id': design.id, 'name': 'Vinyl letters', 'qty': 12})
        ready = self._open_order()
        # Named by the number, as the shop often does. The number is on the card once.
        by_number = self.env['res.partner'].create({'name': '33445566', 'phone': '+973 3344 5566'})
        ready.write({
            'state': 'ready', 'ready_at': fields.Datetime.now(), 'pay_later_amount': 12.5, 'partner_id': by_number.id,
        })
        self._unpaid_invoice(by_number, 12.5)
        self.env['shop.work.item'].create({'work_order_id': ready.id, 'name': 'Door sign', 'qty': 1})
        self.env['crm.lead'].sudo()._wo_create(
            self.customer, 'Wants a sign', fields.Datetime.now() - timedelta(hours=1), 'us')
        self.env['shop.work.device'].create([{'name': 'Laptop A'}, {'name': 'Laptop B'}])
        calendar = self.env.ref('shop_work_order.shop_hours_calendar')
        calendar.attendance_ids.write({'hour_from': 0, 'hour_to': 24})  # device alerts exist only in shop hours
        return design, ready


@tagged('post_install', '-at_install')
class TestPosToursFullHD(PosTourCommon):
    """The cashier's screen: 27 inches, 1920 by 1080 (owner, 2026-12-16)."""
    browser_size = '1920x1080'

    def test_tour_orders_panel(self):
        """Decision D14: the open orders are beside the products all the time."""
        design, _ready = self._orders_to_show()
        finished = self._open_order(days=-30)
        finished.state = 'done'
        self.env['shop.work.item'].create({'work_order_id': finished.id, 'name': 'Old banner', 'qty': 1})
        self.start_pos_tour('shop_work_order_panel')
        self.assertEqual(design.state, 'design')
        self.assertTrue(self._work_order_of(self._paid_order()))

    def test_tour_the_cashier_marks_an_order_urgent(self):
        self.start_pos_tour('shop_work_order_mark_urgent')
        self.assertTrue(self._work_order_of(self._paid_order()).urgent)

    def test_tour_urgent_orders(self):
        """The shop's request of 29/12/2026: an urgent order is seen at once, on the screen and on paper."""
        orders = {}
        for name, days, values in (
                ('Gift box', 7, {'urgent': True, 'state': 'ready', 'is_delivery': True}),
                ('Door sign', 6, {'urgent': True}), ('Window letters', 5, {'urgent': True}), ('Name badge', 4, {}),
                ('Shelf sign', 3, {'urgent': True, 'state': 'ready'}), ('Old banner', -30, {'urgent': True, 'state': 'done'})):
            orders[name] = self._open_order(days)
            orders[name].write(values)
            self.env['shop.work.item'].create({'work_order_id': orders[name].id, 'name': name})
        self.env['shop.work.step'].create({
            'item_id': orders['Window letters'].item_ids.id, 'station_id': self.env.ref('shop_work_order.station_printing').id})
        orders['Window letters'].file_path = 'Z:\\jobs\\letters.pdf'
        orders['Window letters'].action_send_to_workshop()
        self.start_pos_tour('shop_work_order_urgent')
        self.assertEqual([name for name, order in orders.items() if order.urgent], ['Shelf sign', 'Old banner'])


@tagged('post_install', '-at_install')
class TestPosTours(PosTourCommon):
    """Browser tours (criterion 49). Each test runs one tour, then checks what the server stored."""

    def test_tour_orders_on_a_laptop(self):
        """Decision D14: without room beside the products, the same list opens as a dialog."""
        design, _ready = self._orders_to_show()
        design.urgent = True
        self.start_pos_tour('shop_work_order_laptop')

    def test_tour_handover_waits_for_the_employee(self):
        """Spec 7.5: the question is for the employee at the counter, not for the locked screen."""
        self.env['ir.config_parameter'].sudo().set_param('shop_work_order.handover_times', '00:00')
        self.start_pos_tour('shop_work_order_handover', timeout=120)
        self.assertEqual(self.env['shop.work.handover'].sudo().search_count([
            ('config_id', '=', self.main_pos_config.id)]), 1)

    def test_tour_smoke_work_order_buttons(self):
        """The POS loads the work-order screens: Orders, Follow-up and Work Order open and close."""
        self.start_pos_tour('shop_work_order_smoke')

    def test_tour_quick_time_when_the_shop_is_closed(self):
        """Owner, 2026-12-16: "In 1 hour" showed another day without a word about why. 31/12/2026: nor did anything say that
        the shop is closed on Friday."""
        day = fields.Datetime.now() + timedelta(days=2)
        self.env.ref('shop_work_order.shop_hours_calendar').attendance_ids = [(5, 0, 0), (0, 0, {
            'name': 'The only open hours', 'dayofweek': str(day.weekday()), 'hour_from': 10, 'hour_to': 11,
        })]
        self.start_pos_tour('shop_work_order_closed_shop')

    def test_tour_ordinary_sale(self):
        """Criterion 1: a sale without a work order leaves nothing behind."""
        self.start_pos_tour('shop_work_order_ordinary_sale')
        order = self._paid_order()
        self.assertFalse(order.wo_requested)
        self.assertFalse(self.env['shop.work.order'].search([]))
        self.assertFalse(self.env['shop.work.delivery.link'].search([]))

    def test_tour_settings_cannot_be_read(self):
        """The check of 24/12/2026: the cashier is told once, and the sale is not stopped."""
        @api.model
        def broken(self):  # not a Mock: Odoo takes one for a private method
            raise UserError('The settings are broken')

        with mock.patch.object(type(self.env['shop.work.pos']), 'wo_config', broken):
            self.start_pos_tour('shop_work_order_settings_unreadable')
        self._paid_order()

    def _check_work_order_sale(self):
        order = self._paid_order()
        work_order = self._work_order_of(order)
        self.assertEqual(work_order.state, 'design')
        self.assertEqual(work_order.partner_id, self.customer)
        self.assertEqual(work_order.note, 'Blue vinyl')
        self.assertEqual(work_order.item_ids.mapped('name'), ['Plain Card'])
        tomorrow = fields.Datetime.now().date() + timedelta(days=1)
        self.assertEqual(work_order.pickup_datetime.date(), tomorrow)
        self.assertEqual(work_order.pickup_datetime.hour, 10)

    def test_tour_work_order_sale(self):
        """Criteria 2 and 3: a customer is required; the confirmed order creates a work order in design."""
        self.start_pos_tour('shop_work_order_sale')
        self._check_work_order_sale()

    def test_tour_work_order_sale_arabic(self):
        """Criteria 45 and 49: the same sale by a user whose language is Arabic. Phone numbers are
        found without the country code and read from left to right."""
        self._till_in_arabic()
        self.env.company.country_id = self.env.ref('base.bh')
        by_name, by_number = self.env['res.partner'].create([
            {'name': 'أحمد', 'phone': '+973 3900 1122'},
            {'name': '+973 3900 1122'},
        ])
        in_workshop = self._open_order()
        in_workshop.write({'partner_id': by_name.id, 'state': 'workshop', 'sent_at': fields.Datetime.now()})
        approved = self._open_order()
        approved.write({
            'partner_id': self.env['res.partner'].create({'name': 'شركة النور', 'phone': '+973 3600 7788'}).id,
            'state': 'approval', 'approved_at': fields.Datetime.now(),
        })
        for order in (in_workshop, approved):
            item = self.env['shop.work.item'].create({
                'work_order_id': order.id, 'name': 'لوحة', 'file_path': 'Z:\\jobs\\sign.pdf'})
            for group, name in enumerate(('printing', 'gluing'), start=1):
                self.env['shop.work.step'].create({
                    'item_id': item.id, 'group': group,
                    'station_id': self.env.ref('shop_work_order.station_%s' % name).id,
                })
        self.env['crm.lead'].sudo()._wo_create(
            by_number, 'يريد لوحة', fields.Datetime.now() - timedelta(days=1), 'customer')
        self.start_pos_tour('shop_work_order_sale_ar')
        self._check_work_order_sale()

    def _old_receipts(self):
        """Receipts of another till, paid 40 days ago; its register is closed. The last two: a sale and its refund."""
        till = self.env['pos.config'].create({'name': 'Old till'})
        till.open_ui()
        session = till.current_session_id
        session.set_opening_control(0, None)

        def receipt(number, product, quantity, partner=None, refunded=None):
            total = quantity * 10
            order = self.env['pos.order'].create({
                'session_id': session.id, 'company_id': session.company_id.id, 'partner_id': partner and partner.id,
                # The till finds a receipt by its uuid: each one made at a till has it.
                'pos_reference': '00099-001-%04d' % number, 'uuid': str(uuid4()),
                'amount_tax': 0, 'amount_total': total, 'amount_paid': 0, 'amount_return': 0,
                'lines': [(0, 0, {
                    'name': 'Line %s' % number, 'uuid': str(uuid4()),
                    'product_id': product.id, 'full_product_name': product.name,
                    'qty': quantity, 'price_unit': 10, 'price_subtotal': total, 'price_subtotal_incl': total,
                    'refunded_orderline_id': refunded and refunded.lines.id,
                })],
            })
            bank = till.payment_method_ids.filtered(lambda method: method.type == 'bank')[:1]
            order.add_payment({'pos_order_id': order.id, 'amount': total, 'payment_method_id': bank.id})
            order.action_pos_order_paid()
            return order

        receipts = [receipt(1, self.plain, 2, self.customer), receipt(2, self.plain, 1)]
        refunded = receipt(3, self.plain, 1, self.customer)
        receipt(4, self.plain, -1, self.customer, refunded)
        session.action_pos_session_closing_control()
        self.assertEqual(session.state, 'closed')
        session.order_ids.date_order = fields.Datetime.now() - timedelta(days=40)
        return receipts

    def test_tour_old_receipt(self):
        """The shop's request of 28/12/2026: the cashier makes the work order of a receipt that was paid before."""
        receipt, nameless = self._old_receipts()
        self.env['crm.lead'].sudo()._wo_create(
            self.customer, 'Wants a sign\n2 m, gold', fields.Datetime.now() + timedelta(days=1), 'customer')
        self.start_pos_tour('shop_work_order_old_receipt', timeout=120)
        cancelled, work_order = self._work_order_of(receipt).sorted('id')
        self.assertEqual((cancelled.state, work_order.state), ('cancel', 'design'))
        self.assertEqual((work_order.partner_id, work_order.note),
                         (self.customer, 'Blue vinyl\nWants a sign\n2 m, gold'))
        self.assertEqual([(item.name, item.qty) for item in work_order.item_ids], [('Plain Card', 2)])
        self.assertEqual(work_order.pickup_datetime, cancelled.pickup_datetime)
        self.assertEqual(self._work_order_of(nameless).partner_id, self.customer)
        self.assertFalse(nameless.partner_id)

    # ----- everything the customer owes (the shop's request of 31/12/2026) -------

    def _debts(self, **till):
        """A customer who owes 7 from before, one who owes nothing, and a till that can put a sale on the account."""
        self._unpaid_invoice(self.customer, 7)
        self.env['res.partner'].create({'name': 'Paid Customer'})
        method = self.env['pos.payment.method'].create({'name': 'On the account', 'split_transactions': True})
        self.assertEqual(method.type, 'pay_later')
        self.main_pos_config.with_context(bypass_payment_method_ids_forbidden_change=True).write(
            dict(till, payment_method_ids=[(4, method.id)]))

    def test_tour_receipt_with_everything_owed(self):
        self._debts()
        self.start_pos_tour('shop_work_order_receipt_balance', timeout=120)

    def test_tour_receipt_printed_by_itself(self):
        self._debts(iface_print_auto=True, iface_print_skip_screen=True)
        self.start_pos_tour('shop_work_order_receipt_balance_auto', timeout=120)

    def test_tour_receipt_nothing_owed(self):
        self._debts()
        self.start_pos_tour('shop_work_order_receipt_nothing_owed')

    def test_tour_whole_amount_on_the_cards(self):
        for item, invoice, put_on_account in (('Door sign', 27, 20), ('Gift box', 12.5, 12.5), ('Name badge', 0, 0)):
            order = self._open_order()
            order.write({
                'partner_id': self.env['res.partner'].create({'name': 'Customer of the %s' % item}).id,
                'pay_later_amount': put_on_account,
            })
            self.env['shop.work.item'].create({'work_order_id': order.id, 'name': item})
            if invoice:
                self._unpaid_invoice(order.partner_id, invoice)
        self.start_pos_tour('shop_work_order_whole_amount')

    def test_tour_reminder_no(self):
        """Criterion 5: the reminder appears for a configured category; No leaves no trace."""
        self.start_pos_tour('shop_work_order_reminder_no')
        self.assertFalse(self._paid_order().wo_requested)
        self.assertFalse(self.env['shop.work.order'].search([]))

    def test_tour_convert_to_order(self):
        """Criterion 12: a card recorded in this session becomes an order with its customer and note."""
        self.env.company.country_id = self.env.ref('base.bh')
        self.start_pos_tour('shop_work_order_convert')
        order = self._paid_order()
        work_order = self._work_order_of(order)
        self.assertEqual(work_order.partner_id.phone, '+97339998877')
        self.assertEqual(work_order.note, '200 stickers for Sunday\nMatt, 5 x 5 cm')
        self.assertEqual(work_order.item_ids.customer_note, 'Round corners')
        self.assertTrue(work_order.pickup_datetime)
        self.assertTrue(work_order.lead_id.converted)
        self.assertTrue(work_order.lead_id.stage_id.is_won)

    def test_tour_close_card_as_won(self):
        """Criterion 13: the prompt also appears when the order has its own work order."""
        lead = self.env['crm.lead'].sudo()._wo_create(
            self.customer, 'Wants a sign', fields.Datetime.now() + timedelta(days=1), 'customer')
        self.start_pos_tour('shop_work_order_close_card')
        # The customer was chosen at the payment: the dialog could not show the words of the follow-up.
        self.assertEqual(self._work_order_of(self._paid_order()).note, 'Wants a sign')
        self.assertTrue(lead.stage_id.is_won)

    def test_tour_words_of_the_followup(self):
        """The shop's request of 28/12/2026: in an ordinary sale the note was empty although the customer had a
        follow-up."""
        lead = self.env['crm.lead'].sudo()._wo_create(
            self.customer, 'Wants a sign', fields.Datetime.now() + timedelta(days=1), 'customer')
        self.start_pos_tour('shop_work_order_followup_words')
        self.assertEqual(self._work_order_of(self._paid_order()).note, 'Small sign, white')
        self.assertTrue(lead.stage_id.is_won)

    def test_tour_delivery_needs_customer(self):
        """Criterion 38: a delivery receipt cannot be validated without a customer."""
        self.start_pos_tour('shop_work_order_delivery_needs_customer')
        self.assertFalse(self.env['pos.order'].search([('state', 'in', ['paid', 'done', 'invoiced'])]))
        self.assertFalse(self.env['shop.work.order'].search([]))

    def test_tour_delivery_yes(self):
        """Criterion 39: Yes switches the open order to delivery; no new order appears."""
        open_order = self._open_order()
        self.start_pos_tour('shop_work_order_delivery_yes')
        self.assertTrue(open_order.is_delivery)
        self.assertEqual(self.env['shop.work.order'].search([]), open_order)

    def test_tour_delivery_no(self):
        """Criterion 39: No creates a Delivery Only order and leaves the open order alone."""
        open_order = self._open_order()
        self.start_pos_tour('shop_work_order_delivery_no')
        self.assertFalse(open_order.is_delivery)
        self.assertTrue(self._work_order_of(self._paid_order()).delivery_only)

    def test_tour_delivery_several(self):
        """Criterion 40: of three open orders, only the two ticked ones switch to delivery."""
        first, second, third = (self._open_order(days) for days in (2, 3, 4))
        self.env['shop.work.item'].create({'work_order_id': first.id, 'name': 'Door sign', 'qty': 1})
        self.start_pos_tour('shop_work_order_delivery_several')
        self.assertEqual((first.is_delivery, second.is_delivery, third.is_delivery), (True, True, False))
        self.assertFalse(self._work_order_of(self._paid_order()))

    def test_tour_delivery_answered_later(self):
        """Criterion 42: closed without an answer, the receipt is answered from Needs Action."""
        open_order = self._open_order()
        self.start_pos_tour('shop_work_order_delivery_later')
        self.assertTrue(open_order.is_delivery)
        link = self.env['shop.work.delivery.link'].search([])
        self.assertEqual(link.state, 'done')
        self.assertEqual(link.work_order_ids, open_order)

    # ----- order details (spec 7.4) ---------------------------------------

    def _ready_order(self, **values):
        order = self._open_order()
        order.write(dict({'state': 'ready', 'ready_at': fields.Datetime.now()}, **values))
        return order

    def test_tour_design_to_workshop(self):
        """Criteria 14, 16 and 17: approval opens the send dialog; the route, path and ticket are right."""
        order = self._open_order()
        # Saved before 18.0.1.1.1, when the send dialog had a path for the whole order (removed on the
        # shop's request of 19/12/2026): the dialog shows it on the item, and it is saved there.
        order.file_path = 'Z:\\jobs\\card.pdf'
        item = self.env['shop.work.item'].create({'work_order_id': order.id, 'name': 'Plain Card', 'qty': 100})
        self.start_pos_tour('shop_work_order_details')
        self.assertEqual(order.state, 'workshop')
        self.assertEqual(order.ticket_version, 1)
        self.assertEqual((order.file_path, item.file_path), (False, 'Z:\\jobs\\card.pdf'))
        self.assertEqual(
            [(step.station_id.name, step.group, step.state) for step in order.item_ids.step_ids],
            [('Printing', 1, 'ready'), ('CO2 Laser', 1, 'ready'), ('Gluing & Assembly', 2, 'waiting')])

    def test_tour_routes_and_file_paths(self):
        """The shop's request of 19/12/2026: a sold item is not edited; it gets two routes and a file for one step."""
        order = self._open_order()
        sale = self.env['pos.order'].create({
            'session_id': self.main_pos_config.current_session_id.id,
            'partner_id': self.customer.id,
            'amount_tax': 0, 'amount_total': 1000, 'amount_paid': 0, 'amount_return': 0,
            'lines': [(0, 0, {'product_id': self.plain.id, 'qty': 100, 'price_unit': 10,
                              'price_subtotal': 1000, 'price_subtotal_incl': 1000,
                              'customer_note': '50 x 30 cm\nwhite, 3 mm'})],
        })
        item = self.env['shop.work.item'].create({
            'work_order_id': order.id, 'name': 'Plain Card', 'qty': 100, 'pos_line_ids': [(6, 0, sale.lines.ids)],
        })
        # Back from the customer with changes, and a note written in the backend.
        order.message_post(body='Customer prefers blue', message_type='comment', subtype_xmlid='mail.mt_note')
        order.state = 'approval'
        order.action_changes_requested('Darker colour')
        self.start_pos_tour('shop_work_order_routes')
        self.assertEqual(order.state, 'workshop')
        self.assertEqual((item.name, item.qty, item.file_path), ('Plain Card', 100, 'Z:\\jobs\\sign'))
        self.assertEqual(
            [(step.route, step.group, step.station_id.name, step.state, step.file_path) for step in item.step_ids], [
                (1, 1, 'Printing', 'ready', False),
                (1, 2, 'Gluing & Assembly', 'waiting', False),
                (2, 1, 'CO2 Laser', 'ready', 'Z:\\jobs\\cut.dxf'),
            ])
        self.assertEqual([bool(step.preview_image) for step in item.step_ids], [False, False, True])

    def test_tour_typed_work_is_kept(self):
        """The check of 24/12/2026: what is typed in the send dialog is on the order, whatever closes it."""
        order = self._open_order()
        order.write({'state': 'approval', 'approved_at': fields.Datetime.now()})
        item = self.env['shop.work.item'].create({'work_order_id': order.id, 'name': 'Door sign'})
        self.start_pos_tour('shop_work_order_typed_work')
        self.assertEqual((order.state, order.revision_count, order.urgent), ('approval', 1, True))
        self.assertEqual(order.item_ids, item)
        self.assertEqual(item.file_path, 'Z:\\jobs\\door.pdf')
        self.assertEqual([(step.station_id.name, step.file_path) for step in item.step_ids],
                         [('Gluing & Assembly', 'Z:\\jobs\\back.pdf')])

    def test_tour_send_message_is_in_sight(self):
        """Seen on the screen on 25/12/2026: in a long order the message pushed its button down, out of sight."""
        order = self._open_order()
        order.write({'state': 'approval', 'approved_at': fields.Datetime.now()})
        self.env['shop.work.item'].create([{'work_order_id': order.id, 'name': name} for name in (
            'Door sign', 'Window letters', 'Acrylic box', 'Name badge', 'Roll-up banner')])
        self.start_pos_tour('shop_work_order_send_message')
        self.assertEqual(order.state, 'approval')

    def test_tour_screen_saver_keeps_typed_work(self):
        """The check of 24/12/2026: after five minutes without a touch Odoo closes every dialog without asking."""
        order = self._open_order()
        order.write({'state': 'approval', 'approved_at': fields.Datetime.now()})
        item = self.env['shop.work.item'].create({'work_order_id': order.id, 'name': 'Door sign'})
        self.start_pos_tour('shop_work_order_screen_saver')
        self.assertEqual(order.state, 'approval')
        self.assertEqual(item.step_ids.station_id, self.env.ref('shop_work_order.station_printing'))

    def test_tour_alert_the_workshop(self):
        """The shop's request of 31/12/2026: the cashier alerts the workshop about one order."""
        order = self._open_order()
        item = self.env['shop.work.item'].create({
            'work_order_id': order.id, 'name': 'Door sign', 'file_path': 'Z:\\jobs\\door.pdf'})
        self.env['shop.work.step'].create({
            'item_id': item.id, 'station_id': self.env.ref('shop_work_order.station_printing').id})
        order.action_send_to_workshop()
        self.start_pos_tour('shop_work_order_alert_workshop')
        self.assertTrue(order.workshop_alert_at)

    def test_tour_partial_pickup(self):
        """The shop's request of 19/12/2026: the stickers are taken now, the box stays in the workshop."""
        order = self._open_order()
        order.file_path = 'Z:\\jobs\\box.pdf'
        Item, Step = self.env['shop.work.item'], self.env['shop.work.step']
        sale = self.env['pos.order'].create({
            'session_id': self.main_pos_config.current_session_id.id, 'partner_id': self.customer.id,
            'amount_tax': 0, 'amount_total': 500, 'amount_paid': 0, 'amount_return': 0,
            'lines': [(0, 0, {'product_id': self.sticker.id, 'qty': 50, 'price_unit': 10,
                              'price_subtotal': 500, 'price_subtotal_incl': 500,
                              'customer_note': '50 x 30 cm\nwhite, 3 mm'})],
        })
        stickers = Item.create({'work_order_id': order.id, 'name': 'Sticker Sheet', 'qty': 50,
                                'pos_line_ids': [(6, 0, sale.lines.ids)]})
        box = Item.create({'work_order_id': order.id, 'name': 'Acrylic box', 'qty': 1})
        Step.create({'item_id': stickers.id, 'station_id': self.env.ref('shop_work_order.station_gluing').id})
        Step.create({'item_id': box.id, 'station_id': self.env.ref('shop_work_order.station_co2').id})
        order.action_send_to_workshop()
        stickers.step_ids.action_done()
        self.start_pos_tour('shop_work_order_partial')
        self.assertTrue(stickers.picked_up_at)
        self.assertFalse(box.picked_up_at)
        self.assertEqual(order.state, 'workshop')

    def test_tour_order_waits_for_payment(self):
        """The shop's request of 19/12/2026: an unpaid invoice of the customer keeps the order in the shop."""
        order = self._ready_order()
        self._unpaid_invoice(self.customer, 10.0)
        self.start_pos_tour('shop_work_order_owed')
        self.assertEqual(order.state, 'ready')

    def test_tour_ready_to_picked_up(self):
        """Criterion 27: the location comes first; Contacted appears only after it."""
        order = self._ready_order()
        self.start_pos_tour('shop_work_order_ready')
        self.assertEqual(order.state, 'done')
        self.assertTrue(order.contacted_at)
        self.assertEqual(order.location_id, self.env.ref('shop_work_order.location_shelf_1'))

    def test_tour_delivery_path(self):
        """Criterion 43: location, schedule, out, returned, schedule again, out, delivered."""
        order = self._ready_order(is_delivery=True)
        # The address was written on the delivery, which was sold on a receipt of its own.
        session = self.main_pos_config.current_session_id
        receipt = self.env['pos.order'].create({
            'session_id': session.id, 'company_id': session.company_id.id, 'partner_id': self.customer.id,
            'amount_tax': 0, 'amount_total': 10, 'amount_paid': 10, 'amount_return': 0,
            'lines': [(0, 0, {
                'name': 'Delivery', 'product_id': self.delivery.id, 'qty': 1, 'price_unit': 10,
                'price_subtotal': 10, 'price_subtotal_incl': 10, 'customer_note': 'House 12, road 34\nblock 567',
            })],
        })
        self.env['shop.work.delivery.link'].create({
            'pos_order_id': receipt.id, 'state': 'done', 'work_order_ids': [(6, 0, order.ids)]})
        self.start_pos_tour('shop_work_order_delivery_path')
        self.assertEqual(order.state, 'done')
        self.assertTrue(order.delivered_at)
        self.assertEqual(order.delivery_return_count, 1)

    def test_tour_sample_from_card(self):
        """Criterion 11: a sample made from a card reaches the workshop without a POS order."""
        lead = self.env['crm.lead'].sudo()._wo_create(
            self.customer, 'Wants a sign', fields.Datetime.now() + timedelta(days=1), 'customer')
        self.start_pos_tour('shop_work_order_sample')
        sample = lead.work_order_ids
        self.assertTrue(sample.is_sample)
        self.assertEqual(sample.note, 'Wants a sign')
        self.assertEqual(sample.state, 'workshop')
        self.assertEqual(sample.item_ids.mapped('name'), ['Acrylic sample'])
