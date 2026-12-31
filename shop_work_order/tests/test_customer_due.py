# Part of the shop_work_order module. See work-orders-module-spec.md.
"""Everything the customer owes the shop, on the cards and on the receipt (the shop's request of 31/12/2026)."""
from unittest.mock import patch

from odoo.tests import Form, tagged
from odoo.tools import mute_logger

from .test_audit_fixes import AuditCommon


@tagged('post_install', '-at_install')
class TestCustomerDue(AuditCommon):

    def _on_account(self, amount=20, **values):
        """A sale put on the account of the customer, as the till sends it. Returns what the till gets back."""
        data = self._wo_order_data(payments=[(self.pay_later_pm, amount)], **values)
        return self.env['pos.order'].sync_from_ui([data])['pos.order'][0]

    def _amounts(self, order):
        """Everything the customer owes, and the part of this order."""
        self.env.invalidate_all()
        card = self.pos.wo_order_detail(order.id)['card']
        return card['customer_due'], card['amount_due']

    def _on_the_receipt(self, receipt):
        """The amount as the cashier's till reads it for the paper."""
        self.env.invalidate_all()
        return self.env['pos.order'].with_user(self.pos_user).browse(receipt['id']).read(
            ['wo_customer_due'])[0]['wo_customer_due']

    # ----- the work order ---------------------------------------------------

    def test_the_card_has_the_whole_amount(self):
        """The card had only what this receipt put on the account: 20, of a customer who owed 27."""
        order = self._wo_for(self.env['pos.order'].browse(self._on_account()['id']))
        self.assertEqual(self._amounts(order), (20, 20))
        self._invoice(self.partner, 7)
        self.assertEqual(self._amounts(order), (27, 20))
        self.partner.wo_pays_on_account = True  # it does not stop the pickup, but it is said
        self.assertEqual(self._amounts(order), (27, 20))
        self._receive(22)
        self.assertEqual(self._amounts(order), (5, 5))
        self._receive(5)
        self.assertEqual(self._amounts(order), (0, 0))

    def test_an_order_that_is_paid_shows_the_old_debt(self):
        order = self._order()
        self.assertEqual(self._amounts(order), (0, 0))
        self._invoice(self.partner, 7)
        self.assertEqual(self._amounts(order), (7, 0))
        self.assertEqual([card['customer_due'] for card in self.pos.wo_find(order.name)['orders']], [7])

    def test_the_office_shows_it(self):
        order = self._wo_for(self.env['pos.order'].browse(self._on_account()['id']))
        self._invoice(self.partner, 7)
        with Form(order) as form:
            self.assertEqual((form.customer_due, form.amount_due), (27, 20))
            # Without it the browser shows 48.00 for 48.000 dinars, and no currency.
            self.assertIn('currency_id', form._view['fields'])

    def test_nothing_is_owed(self):
        """A customer with money left on the account, and an order without a customer."""
        self._receive(15)
        self.assertEqual(self._amounts(self._order()), (0, 0))
        self.assertEqual(self._amounts(self._order(partner_id=False)), (0, 0))

    def test_a_contact_has_the_account_of_its_company(self):
        company = self.env['res.partner'].create({'name': 'Company', 'is_company': True})
        contact = self.env['res.partner'].create({'name': 'Contact', 'parent_id': company.id})
        self._invoice(company, 30)
        self.assertEqual(self._amounts(self._order(partner_id=contact.id)), (30, 0))

    def test_the_account_in_another_company_is_apart(self):
        other = self.setup_other_company(name='Other shop')['company']
        self._invoice(self.partner, 50, other)
        self._invoice(self.partner, 7)
        self.assertEqual(self._amounts(self._order()), (7, 0))
        self.assertEqual(self._amounts(self._order(company_id=other.id)), (50, 0))

    def test_the_amount_stays_when_the_register_closes(self):
        """Until then the sale is a payment at the till; after it, an entry in the books. It is counted once."""
        order = self._wo_for(self.env['pos.order'].browse(self._on_account()['id']))
        self.pos_session.action_pos_session_validate()
        self.assertEqual(self.pos_session.state, 'closed')
        self.assertEqual(self._amounts(order), (20, 20))

    def test_a_long_list_asks_the_database_once(self):
        """Every till reads the list every 20 seconds, with up to 500 orders in it."""
        customers = self.env['res.partner'].create([{'name': 'Customer %s' % number} for number in range(1, 7)])
        for number, customer in enumerate(customers, start=1):
            self._invoice(customer, number)
        orders = self.env['shop.work.order'].concat(
            *(self._order(partner_id=customer.id) for customer in customers for _n in range(2)))

        def read(some):
            self.env.flush_all()
            self.env.invalidate_all()
            before = self.cr.sql_log_count
            amounts = [order.customer_due for order in some.with_prefetch()]
            return amounts, self.cr.sql_log_count - before

        read(orders)  # what Odoo reads once and keeps
        few, few_queries = read(orders[:2])
        amounts, queries = read(orders)
        self.assertEqual(few, [1, 1])
        self.assertEqual(amounts, [1, 1, 2, 2, 3, 3, 4, 4, 5, 5, 6, 6])
        self.assertEqual(queries, few_queries)

    # ----- the receipt ------------------------------------------------------

    def test_the_receipt_has_the_whole_amount(self):
        """In what the till gets back for the sale, so the receipt that is printed at once has it."""
        self._invoice(self.partner, 7)
        self.assertEqual(self._on_account()['wo_customer_due'], 27)
        ordinary = self._on_account(10, lines=[(self.sticker, 1)], wo_requested=False)
        self.assertEqual(ordinary['wo_customer_due'], 37)  # a sale without a work order too
        paid = self.env['pos.order'].sync_from_ui([self._wo_order_data()])['pos.order'][0]
        self.assertEqual(paid['wo_customer_due'], 37)
        nameless = self._wo_order_data(customer=False, wo_requested=False)
        self.assertEqual(self.env['pos.order'].sync_from_ui([nameless])['pos.order'][0]['wo_customer_due'], 0)

    def test_an_old_receipt_has_the_amount_of_today(self):
        """Printed again, it says what the customer owes now, to a cashier without the accountant's rights."""
        receipt = self._on_account()
        self._invoice(self.partner, 7)
        self.assertEqual(self._on_the_receipt(receipt), 27)
        self._receive(27)
        self.assertEqual(self._on_the_receipt(receipt), 0)

    def test_a_sale_is_never_stopped(self):
        """The amount cannot be read: the sale is saved all the same (spec 10.2), and nothing is said on its receipt."""
        with patch.object(type(self.env['res.partner']), '_wo_balances', side_effect=ValueError('no balance')), \
                mute_logger('odoo.addons.shop_work_order.models.pos_order'):
            sale = self._on_account()
        self.assertFalse(sale['wo_customer_due'])
        self.assertEqual(sale['state'], 'paid')

    def test_a_till_in_another_currency(self):
        """The receipt has one currency: the one of its till."""
        self.config = self.other_currency_config
        self.open_new_session()
        self._invoice(self.partner, 10)
        product = self.create_product('Foreign', self.categ_basic, 10.0)
        data = self._wo_order_data(lines=[(product, 1)], wo_requested=False)
        receipt = self.env['pos.order'].sync_from_ui([data])['pos.order'][0]
        expected = self.company_currency._convert(10, self.other_currency, self.env.company)
        self.assertNotEqual(expected, 10)
        self.assertEqual(receipt['wo_customer_due'], expected)

    def test_the_receipt_of_a_settled_account(self):
        """Settle Due: the receipt of the payment says what is left."""
        if 'is_settling_account' not in self.env['pos.order']._fields:
            self.skipTest("Settle Due is not installed")
        self._on_account()
        self._invoice(self.partner, 7)

        def settle(amount):
            data = self._wo_order_data(
                lines=[], payments=[(self.cash_pm1, amount), (self.pay_later_pm, -amount)], wo_requested=False)
            data['is_settling_account'] = True
            return self.env['pos.order'].sync_from_ui([data])['pos.order'][0]['wo_customer_due']

        self.assertEqual(settle(22), 5)
        self.assertEqual(settle(5), 0)
