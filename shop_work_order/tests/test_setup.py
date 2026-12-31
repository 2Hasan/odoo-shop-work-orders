# Part of the shop_work_order module. See work-orders-module-spec.md.
import base64

from odoo.tests import TransactionCase, tagged
from odoo.tools import file_open


@tagged('post_install', '-at_install')
class TestSetup(TransactionCase):

    def test_work_order_number_format(self):
        number = self.env['ir.sequence'].next_by_code('shop.work.order')
        self.assertRegex(number, r'^WO-\d{5}$')

    def test_shop_hours_calendar_separate(self):
        calendar = self.env.ref('shop_work_order.shop_hours_calendar')
        self.assertEqual(calendar.name, 'Shop Hours')
        # Every day but Friday, "4" (the shop's request of 31/12/2026).
        self.assertEqual(sorted(calendar.attendance_ids.mapped('dayofweek')), ['0', '1', '2', '3', '5', '6'])
        self.assertNotEqual(calendar, self.env.company.resource_calendar_id)

    def test_default_lost_reasons(self):
        names = set(self.env['crm.lost.reason'].search([]).mapped('name'))
        self.assertTrue({
            'Price too high', 'No reply', 'Went to a competitor', 'Customer changed mind',
        } <= names)

    def test_app_has_its_icon(self):
        """The same picture on Odoo's home screen, in the list of apps and beside the settings."""
        with file_open('shop_work_order/static/description/icon.png', 'rb') as handle:
            icon = base64.b64encode(handle.read())
        self.assertEqual(self.env.ref('shop_work_order.menu_shop_work_root').web_icon_data, icon)
        self.assertEqual(self.env.ref('base.module_shop_work_order').icon_image, icon)
