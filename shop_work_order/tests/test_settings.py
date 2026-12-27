# Part of the shop_work_order module. See work-orders-module-spec.md.
from datetime import time

from odoo.tests import Form, TransactionCase, tagged


@tagged('post_install', '-at_install')
class TestSettings(TransactionCase):

    def setUp(self):
        super().setUp()
        self.config = self.env['shop.work.config']
        self.params = self.env['ir.config_parameter'].sudo()

    def test_defaults(self):
        self.assertEqual(self.config._param('due_soon_hours'), 2)
        self.assertEqual(self.config._param('design_overdue_hours'), 4)
        self.assertEqual(self.config._param('approval_risk_hours'), 4)
        self.assertEqual(self.config._param('not_picked_up_days'), 2)
        self.assertEqual(self.config._param('suggest_close_no_reply'), 3)
        self.assertEqual(self.config._param('delivery_soon_hours'), 1)
        self.assertEqual(self.config._param('confirm_delivered_hours'), 3)
        self.assertEqual(self.config._param('beep_interval_seconds'), 10)

    def test_param_override(self):
        self.params.set_param('shop_work_order.due_soon_hours', '5')
        self.assertEqual(self.config._param('due_soon_hours'), 5)

    def test_time_zone_sets_the_shop_clock(self):
        """The Time zone setting is the clock of the shop hours too, but never of the company's own calendar."""
        calendar = self.env.ref('shop_work_order.shop_hours_calendar')
        calendar.tz = 'Asia/Dubai'
        with Form(self.env['res.config.settings']) as page:
            self.assertEqual(page.wo_timezone, 'Asia/Dubai')
        calendar.tz = 'UTC'
        self.env.company.resource_calendar_id.tz = 'UTC'
        self.env['res.config.settings'].create({'wo_timezone': 'Asia/Bahrain'}).execute()
        self.assertEqual(calendar.tz, 'Asia/Bahrain')
        self.assertEqual(self.env.company.resource_calendar_id.tz, 'UTC')

        self.env['res.config.settings'].create({
            'wo_timezone': 'Asia/Kuwait', 'wo_shop_calendar_id': self.env.company.resource_calendar_id.id,
        }).execute()
        self.assertEqual(self.env.company.resource_calendar_id.tz, 'UTC')

    def test_saving_keeps_the_reminder_categories(self):
        """The page shows the saved categories, so pressing Save does not turn the reminder off."""
        categories = self.env['pos.category'].create([{'name': 'Printing'}, {'name': 'Engraving'}])
        self.params.set_param('shop_work_order.reminder_categ_ids', '%s,%s' % tuple(categories.ids))
        with Form(self.env['res.config.settings']) as page:
            self.assertEqual(page.wo_reminder_categ_ids.ids, categories.ids)
        page.record.execute()
        self.assertEqual(self.config._reminder_categ_ids(), categories)

        with Form(self.env['res.config.settings']) as page:
            page.wo_reminder_categ_ids.remove(id=categories[0].id)
        page.record.execute()
        self.assertEqual(self.config._reminder_categ_ids(), categories[1])

    def test_handover_times_parse(self):
        self.params.set_param('shop_work_order.handover_times', '16:45, 22:00')
        self.assertEqual(self.config._handover_times(), [time(16, 45), time(22, 0)])

    def test_handover_times_default(self):
        self.assertEqual(self.config._handover_times(), [time(16, 45)])

    def test_handover_times_invalid_is_left_out(self):
        """The settings page refuses it (test_audit_fixes.py); one saved before must not stop the till."""
        self.params.set_param('shop_work_order.handover_times', '25:00, 22:00')
        self.assertEqual(self.config._handover_times(), [time(22, 0)])
