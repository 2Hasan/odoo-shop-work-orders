# Part of the shop_work_order module. See work-orders-module-spec.md.
from datetime import datetime

from odoo.tests import TransactionCase, tagged
from odoo.tools.safe_eval import safe_eval

PICKUP = datetime(2026, 12, 20, 12, 0)


@tagged('post_install', '-at_install')
class TestPhone(TransactionCase):
    """The shop saves numbers with the country code; staff type them with or without it (decision D13)."""

    def setUp(self):
        super().setUp()
        self.env.company.country_id = self.env.ref('base.bh')  # +973, 8 digits, no 0 before the number
        user = self.env['res.users'].create({
            'name': 'Counter staff', 'login': 'counter_staff_phone',
            'groups_id': [(6, 0, [self.env.ref('point_of_sale.group_pos_user').id])],
        })
        self.pos = self.env['shop.work.pos'].with_user(user)

    def _customer(self, **values):
        return self.env['res.partner'].create(dict({'name': 'Customer'}, **values))

    def _order(self, partner):
        return self.env['shop.work.order'].create({'partner_id': partner.id, 'pickup_datetime': PICKUP})

    def _assert_finds(self, partner, *typed):
        for number in typed:
            with self.subTest(typed=number):
                self.assertEqual(self.pos.wo_find_or_create_customer(number)['id'], partner.id)

    # ----- Follow-up: find the customer ------------------------------------

    def test_saved_with_code_found_without_it(self):
        self._assert_finds(
            self._customer(phone='+973 3344 5566'),
            '33445566', '3344-5566', '97333445566', '+973 33445566', '0097333445566', '٣٣٤٤٥٥٦٦')

    def test_saved_without_code_found_with_it(self):
        self._assert_finds(self._customer(mobile='3344 5566'), '+973 33445566', '0097333445566', '33445566')

    def test_zero_before_the_local_number(self):
        """Saudi Arabia, for example: 055... in the country is +966 55... with the code."""
        self.env.company.country_id = self.env.ref('base.sa')
        self._assert_finds(
            self._customer(phone='+966 55 765 4321'),
            '0557654321', '557654321', '966557654321', '+966 0557654321', '00966557654321')

    def test_customer_named_by_the_number(self):
        """Spec 7.2: found by name when the name is the number."""
        self._assert_finds(self._customer(name='+973 3344 5566'), '33445566', '+97333445566')

    def test_phone_comes_before_name(self):
        self._customer(name='33445566', phone='+973 39000000')
        self._assert_finds(self._customer(phone='+973 3344 5566'), '33445566')

    def test_same_digits_in_another_country(self):
        bahrain = self._customer(phone='+973 3344 5566')
        kuwait = self.pos.wo_find_or_create_customer('+965 33445566')
        self.assertNotEqual(kuwait['id'], bahrain.id)
        self.assertEqual(kuwait['phone'], '+96533445566')

    # ----- Follow-up: save a new customer ----------------------------------

    def _saved(self, typed):
        partner = self.env['res.partner'].browse(self.pos.wo_find_or_create_customer(typed)['id'])
        self.assertEqual(partner.name, partner.phone)  # spec 7.2: the name and the phone are the number
        return partner.phone

    def test_new_customer_is_saved_with_the_code(self):
        self.assertEqual(self._saved('3912 3456'), '+97339123456')
        self.assertEqual(self._saved('0097339123457'), '+97339123457')
        self.assertEqual(self._saved('97339123458'), '+97339123458')

    def test_new_customer_is_created_once(self):
        first = self.pos.wo_find_or_create_customer('39123456')
        self._assert_finds(self.env['res.partner'].browse(first['id']), '+973 3912 3456', '39123456')

    def test_new_customer_without_the_zero(self):
        self.env.company.country_id = self.env.ref('base.sa')
        self.assertEqual(self._saved('0557654321'), '+966557654321')

    def test_local_number_that_starts_like_the_code(self):
        """A Kuwait mobile can start with 965, which is also the country code."""
        self.env.company.country_id = self.env.ref('base.kw')
        self.assertEqual(self._saved('96512345'), '+96596512345')

    def test_foreign_number_does_not_get_the_shop_code(self):
        self.assertEqual(self._saved('+966 55 765 4321'), '+966557654321')
        self.assertEqual(self._saved('00966557654322'), '+966557654322')
        self.assertEqual(self._saved('\u202a+966 55 765 4324\u202c'), '+966557654324')  # copied from WhatsApp
        self.assertEqual(self._saved('966557654323'), '966557654323')  # typed without +: kept as typed

    def test_company_without_a_country(self):
        self.env.company.country_id = False
        self.assertEqual(self._saved('0557654321'), '0557654321')
        self._assert_finds(self._customer(phone='3344 5566'), '33445566')

    # ----- searches --------------------------------------------------------

    def _assert_search(self, order, *queries):
        for query in queries:
            with self.subTest(query=query):
                self.assertIn(order.id, [card['id'] for card in self.pos.wo_find(query)['orders']])

    def test_orders_screen_search(self):
        order = self._order(self._customer(phone='+973 3344 5566'))
        self._assert_search(order, '33445566', '+973 33445566', '0097333445566', '4455', '٣٣٤٤٥٥٦٦')

    def test_orders_screen_search_with_the_zero(self):
        self.env.company.country_id = self.env.ref('base.sa')
        self._assert_search(self._order(self._customer(phone='+966 55 765 4321')), '0557654321')

    def test_orders_screen_search_without_the_saved_code(self):
        self._assert_search(self._order(self._customer(phone='33445566')), '+973 33445566')

    def _backend_search(self, text):
        """What the "Customer or phone" field of the search view finds."""
        arch = self.env['shop.work.order'].get_view(view_type='search')['arch']
        domain = arch.split('filter_domain="', 1)[1].split('"', 1)[0]
        return self.env['shop.work.order'].search(safe_eval(domain, {'self': text}))

    def test_backend_search(self):
        order = self._order(self._customer(name='Villa 44', phone='+973 3344 5566'))
        other = self._order(self._customer(name='Other', phone='+973 3900 0000'))
        for text in ('33445566', '3344 5566', '+97333445566', 'villa 44'):
            with self.subTest(text=text):
                self.assertEqual(self._backend_search(text), order)
        self.assertEqual(self._backend_search('39000000'), other)
        self.assertFalse(self._backend_search('Flat 39'))  # text with letters is a name, not a number

    # ----- the phone shown on cards and tickets ------------------------------

    def test_phone_from_the_customer_name(self):
        """Spec 5.1: phone, else mobile, else the digits in the customer's name."""
        self.assertEqual(self._order(self._customer(name='+973 3344 5566')).phone, '97333445566')
        self.assertFalse(self._order(self._customer(name='No number')).phone)
