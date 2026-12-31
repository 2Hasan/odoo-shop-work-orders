# Part of the shop_work_order module. See work-orders-module-spec.md.
from datetime import datetime

from odoo.tests import TransactionCase, tagged


@tagged('post_install', '-at_install')
class TestShopHours(TransactionCase):

    def setUp(self):
        super().setUp()
        self.calendar = self.env.ref('shop_work_order.shop_hours_calendar')
        # Decision D3: the shop calendar uses UTC in tests.
        self.calendar.tz = 'UTC'
        self.hours = self.env['shop.work.shop.hours']

    def test_after_closing_moves_to_next_day_10am(self):
        # 2026-12-15 is a Tuesday. The shop closes at 22:00, so 23:30 (for example 21:30 plus two hours) is closed.
        self.assertEqual(
            self.hours._next_open_time(datetime(2026, 12, 15, 23, 30)),
            datetime(2026, 12, 16, 10, 0),
        )

    def test_open_time_unchanged(self):
        dt = datetime(2026, 12, 15, 12, 0)
        self.assertEqual(self.hours._next_open_time(dt), dt)

    def test_is_open_false_after_closing(self):
        self.assertFalse(self.hours._is_open(datetime(2026, 12, 15, 23, 30)))

    def test_is_open_true_at_noon(self):
        self.assertTrue(self.hours._is_open(datetime(2026, 12, 15, 12, 0)))

    def _holiday(self, calendar):
        """A Wednesday years ahead: the Time Off app refuses a second holiday on a day that has one, and the database
        can have its own."""
        return self.env['resource.calendar.leaves'].create({
            'name': 'National day', 'calendar_id': calendar.id, 'company_id': self.calendar.company_id.id,
            'date_from': datetime(2031, 3, 5, 0, 0), 'date_to': datetime(2031, 3, 5, 20, 0),
        })

    def test_staff_holiday_does_not_close_the_shop(self):
        """A public holiday in Odoo is about the staff's hours. The shop sells on the national day."""
        self._holiday(self.env['resource.calendar'])
        self.assertTrue(self.hours._is_open(datetime(2031, 3, 5, 12, 0)))
        self.assertEqual(
            self.hours._next_open_time(datetime(2031, 3, 4, 23, 30)),
            datetime(2031, 3, 5, 10, 0),
        )

    def test_holiday_of_the_shop_hours_closes_the_shop(self):
        self._holiday(self.calendar)
        self.assertFalse(self.hours._is_open(datetime(2031, 3, 5, 12, 0)))

    def test_company_calendar_untouched(self):
        self.assertNotEqual(self.calendar, self.env.company.resource_calendar_id)
