# Part of the shop_work_order module. See work-orders-module-spec.md.
from datetime import timedelta, timezone
from zoneinfo import ZoneInfo

from odoo import api, models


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

    @api.model
    def _next_open_time(self, dt_utc):
        """Return dt_utc if the shop is open then, else the next opening strictly after it (UTC, naive).

        Works from the calendar's work intervals. _get_closest_work_time is not used because it
        returns the nearest opening in either direction, and spec 9.1 needs the next one.
        A public holiday without its own working hours is about the staff, not the shop: the shop sells
        on some of them. Only a holiday recorded for the shop's own hours closes it.
        """
        calendar = self._shop_calendar()
        start = self._to_calendar_tz(calendar, dt_utc)
        closed_days = [('time_type', '=', 'leave'), ('calendar_id', '=', calendar.id)]
        intervals = calendar._work_intervals_batch(
            start, start + timedelta(days=14), domain=closed_days)[False]
        next_open = None
        for begin, end, _meta in intervals:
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
