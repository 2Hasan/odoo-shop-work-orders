# Part of the shop_work_order module. See work-orders-module-spec.md.
from datetime import timedelta, timezone
from zoneinfo import ZoneInfo

from odoo import api, models
from odoo.tools.misc import format_date


class ShopWorkShopHours(models.AbstractModel):
    """Shop hours helper (spec 5.7, 9.1, 10.11). All datetimes are naive UTC."""
    _name = 'shop.work.shop.hours'
    _description = 'Shop Work Order shop hours'

    @api.model
    def _shop_calendar(self):
        # sudo: POS users call this without access to resource.calendar (decision D9).
        env = self.sudo().env
        calendar_id = env['ir.config_parameter'].get_param('shop_work_order.shop_calendar_id')
        if calendar_id and calendar_id.isdigit():
            calendar = env['resource.calendar'].browse(int(calendar_id)).exists()
            if calendar:
                return calendar
        return env.ref('shop_work_order.shop_hours_calendar')

    @staticmethod
    def _to_calendar_tz(calendar, dt_utc):
        return dt_utc.replace(tzinfo=timezone.utc).astimezone(ZoneInfo(calendar.tz or 'UTC'))

    @staticmethod
    def _open_intervals(calendar, start, end):
        """A public holiday without its own working hours is about the staff, not the shop: the shop sells on some of
        them. Only a holiday recorded for the shop's own hours closes it."""
        closed_days = [('time_type', '=', 'leave'), ('calendar_id', '=', calendar.id)]
        return calendar._work_intervals_batch(start, end, domain=closed_days)[False]

    @api.model
    def _next_open_time(self, dt_utc):
        """Return dt_utc if the shop is open then, else the next opening strictly after it (UTC, naive).

        Works from the calendar's work intervals. _get_closest_work_time is not used because it
        returns the nearest opening in either direction, and spec 9.1 needs the next one.
        """
        calendar = self._shop_calendar()
        start = self._to_calendar_tz(calendar, dt_utc)
        next_open = None
        for begin, end, _meta in self._open_intervals(calendar, start, start + timedelta(days=14)):
            begin_utc = begin.astimezone(timezone.utc).replace(tzinfo=None)
            end_utc = end.astimezone(timezone.utc).replace(tzinfo=None)
            if begin_utc <= dt_utc < end_utc:
                return dt_utc
            if begin_utc > dt_utc and (next_open is None or begin_utc < next_open):
                next_open = begin_utc
        return next_open or dt_utc

    @api.model
    def _is_open(self, dt_utc):
        return self._next_open_time(dt_utc) == dt_utc

    # ----- why a time cannot be kept (the shop's request of 31/12/2026: nothing said that it is closed on Friday) ------

    @api.model
    def _closed_day(self, dt_utc):
        """The name of the day in the shop, when the shop does not open at all on it; False when it does."""
        calendar = self._shop_calendar()
        midnight = self._to_calendar_tz(calendar, dt_utc).replace(hour=0, minute=0, second=0, microsecond=0)
        if self._open_intervals(calendar, midnight, midnight + timedelta(days=1)):
            return False
        return format_date(self.env, midnight.date(), date_format='EEEE')

    @api.model
    def _hours_warning(self, dt_utc):
        """What to tell somebody who chooses this time; False while the shop is open then."""
        if self._is_open(dt_utc):
            return False
        day = self._closed_day(dt_utc)
        return (self.env._("The shop is closed on %s.", day) if day
                else self.env._("This time is outside shop hours."))

    @api.model
    def _onchange_warning(self, dt_utc):
        """The same in the office. It does not refuse the time: some orders are handed over while the shop is closed."""
        message = dt_utc and self._hours_warning(dt_utc)
        return {'warning': {
            'title': self.env._("Shop hours"), 'message': message, 'type': 'notification',
        }} if message else {}

    @api.model
    def _close_on_friday(self):
        """The module came with every day open. Its line of Friday goes, unless somebody has changed it: then the shop
        has said itself when it is open."""
        line = self.env.ref('shop_work_order.shop_hours_att_fri', raise_if_not_found=False)
        calendar = self.env.ref('shop_work_order.shop_hours_calendar', raise_if_not_found=False)
        if line and line.calendar_id == calendar and (line.dayofweek, line.hour_from, line.hour_to) == ('4', 10, 22):
            line.unlink()
