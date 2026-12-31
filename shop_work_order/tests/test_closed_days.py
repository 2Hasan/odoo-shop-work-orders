# Part of the shop_work_order module. See work-orders-module-spec.md.
"""The shop is closed on Friday, and every place where a time is chosen says so (the shop's request of 31/12/2026)."""
from datetime import datetime

from odoo import fields
from odoo.modules.migration import load_script
from odoo.tests import Form, TransactionCase, new_test_user, tagged

TUESDAY, THURSDAY, FRIDAY, SATURDAY = (datetime(2026, 12, day, 12, 0) for day in (15, 17, 18, 19))
FRIDAY_IS_CLOSED = "The shop is closed on Friday."
OUTSIDE = "This time is outside shop hours."


@tagged('post_install', '-at_install')
class TestClosedDays(TransactionCase):

    def setUp(self):
        super().setUp()
        self.calendar = self.env.ref('shop_work_order.shop_hours_calendar')
        self.calendar.tz = 'UTC'  # decision D3
        self.hours = self.env['shop.work.shop.hours']
        cashier = new_test_user(self.env, 'closed_days_cashier', groups='point_of_sale.group_pos_user')
        self.pos = self.env['shop.work.pos'].with_user(cashier)

    def _warning(self, moment, **context):
        return self.pos.with_context(**context).wo_hours_warning(fields.Datetime.to_string(moment))

    def test_friday_is_closed(self):
        self.assertFalse(self.hours._is_open(FRIDAY))
        self.assertEqual(self.hours._next_open_time(FRIDAY), datetime(2026, 12, 19, 10, 0))

    # ----- a time that is typed --------------------------------------------

    def test_the_warning_names_the_day(self):
        self.assertFalse(self._warning(TUESDAY))
        self.assertEqual(self._warning(FRIDAY), FRIDAY_IS_CLOSED)
        self.assertEqual(self._warning(datetime(2026, 12, 15, 23, 30)), OUTSIDE)

    def test_the_warning_in_arabic(self):
        self.env['res.lang']._activate_lang('ar_001')
        self.env.ref('base.module_shop_work_order')._update_translations(['ar_001'])
        self.assertEqual(self._warning(FRIDAY, lang='ar_001'), 'المحل مغلق يوم الجمعة.')
        moved = self.pos.with_context(lang='ar_001', wo_now=THURSDAY).wo_quick_time('tomorrow_10')['moved']
        self.assertEqual(moved, 'المحل مغلق يوم الجمعة. هذا أول وقت يفتح فيه.')

    def test_the_day_is_the_one_in_the_shop(self):
        """Thursday 22:30 in Greenwich is Friday 1:30 in Bahrain."""
        self.calendar.tz = 'Asia/Bahrain'
        self.assertEqual(self._warning(datetime(2026, 12, 17, 22, 30)), FRIDAY_IS_CLOSED)

    def test_a_holiday_of_the_shop(self):
        """Closed all day, or only a part of it. Years ahead: the Time Off app refuses a second holiday on a day that
        has one, and the database can have its own."""
        for day, first, last in ((5, 0, 23), (6, 10, 14)):
            self.env['resource.calendar.leaves'].create({
                'name': 'National day', 'calendar_id': self.calendar.id, 'company_id': self.calendar.company_id.id,
                'date_from': datetime(2031, 3, day, first), 'date_to': datetime(2031, 3, day, last),
            })
        self.assertEqual(self._warning(datetime(2031, 3, 5, 12, 0)), "The shop is closed on Wednesday.")
        self.assertEqual(self._warning(datetime(2031, 3, 6, 12, 0)), OUTSIDE)

    # ----- the quick buttons -------------------------------------------------

    def test_a_quick_button_says_why_it_is_another_day(self):
        """On a Thursday, "Tomorrow 10 AM" gave Saturday without a word about Friday."""
        thursday = self.pos.with_context(wo_now=THURSDAY)
        self.assertEqual(thursday.wo_quick_time('tomorrow_10'), {
            'time': '2026-12-19 10:00:00', 'moved': FRIDAY_IS_CLOSED + " This is the next time it opens."})
        self.assertEqual(thursday.wo_quick_time('day_after_10'), {'time': '2026-12-19 10:00:00', 'moved': False})

    # ----- the office --------------------------------------------------------

    def _said_by_the_office(self, form, moment):
        with self.assertLogs('odoo.tests.form.onchange', level='WARNING') as logs:
            form.pickup_datetime = moment
        return logs.output[0]

    def test_the_office_says_it_too(self):
        """A warning, not a refusal: some orders are handed over on a day the shop is closed."""
        order = self.env['shop.work.order'].create({'pickup_datetime': TUESDAY})
        with Form(order) as form:
            self.assertIn(FRIDAY_IS_CLOSED, self._said_by_the_office(form, FRIDAY))
        self.assertEqual(order.pickup_datetime, FRIDAY)
        with Form(self.env['shop.work.create.wizard']) as wizard:
            self.assertIn(FRIDAY_IS_CLOSED, self._said_by_the_office(wizard, FRIDAY))
            with self.assertNoLogs('odoo.tests.form.onchange', level='WARNING'):
                wizard.pickup_datetime = SATURDAY

    # ----- a shop that had the module before -----------------------------------

    def _friday_as_installed(self):
        """The line of every version before this one: open on Friday, like the other days."""
        old = self.env.ref('shop_work_order.shop_hours_att_fri', raise_if_not_found=False)
        if old:
            return old
        line = self.env['resource.calendar.attendance'].create({
            'name': 'Shop Hours Friday', 'calendar_id': self.calendar.id, 'dayofweek': '4',
            'hour_from': 10, 'hour_to': 22, 'day_period': 'morning',
        })
        self.env['ir.model.data'].create({
            'module': 'shop_work_order', 'name': 'shop_hours_att_fri', 'model': line._name, 'res_id': line.id,
            'noupdate': True,
        })
        return line

    def _upgrade(self):
        self.env.flush_all()
        load_script('shop_work_order/migrations/18.0.1.6.0/post-closed_on_friday.py', 'closed_on_friday').migrate(
            self.cr, '18.0.1.5.0')
        self.env.invalidate_all()

    def test_an_upgrade_closes_friday(self):
        line = self._friday_as_installed()
        others = self.calendar.attendance_ids - line
        self._upgrade()
        self.assertEqual(self.calendar.attendance_ids, others)
        self.assertFalse(self.hours._is_open(FRIDAY))
        self._upgrade()  # nothing is left to do
        self.assertEqual(self.calendar.attendance_ids, others)

    def test_an_upgrade_keeps_the_hours_the_shop_chose(self):
        """Somebody changed the hours of Friday in the settings: they know when the shop is open."""
        line = self._friday_as_installed()
        line.hour_from = 16
        self._upgrade()
        self.assertIn(line, self.calendar.attendance_ids)
