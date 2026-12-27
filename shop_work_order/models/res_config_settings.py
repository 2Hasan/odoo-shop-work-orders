# Part of the shop_work_order module. See work-orders-module-spec.md.
import re
from datetime import time

from odoo import _, api, fields, models
from odoo.exceptions import UserError
from odoo.addons.base.models.res_partner import _tz_get

from .pos_service import ARABIC_INDIC_DIGITS

# Defaults from spec 5.7. Stored in ir.config_parameter as shop_work_order.<key>.
DEFAULTS = {
    'due_soon_hours': 2,
    'design_overdue_hours': 4,
    'approval_risk_hours': 4,
    'not_picked_up_days': 2,
    'suggest_close_no_reply': 3,
    'delivery_soon_hours': 1,
    'confirm_delivered_hours': 3,
    'beep_interval_seconds': 10,
    'handover_times': '16:45',
}
# A time as people type it: "16:45", "4:45 PM", "4 pm", "٤:٤٥ م".
TYPED_TIME = re.compile(r'(\d{1,2})(?:[:.](\d{2}))?\s*(a\.?m\.?|p\.?m\.?|ص\S*|م\S*)?', re.IGNORECASE)


class ShopWorkConfig(models.AbstractModel):
    _name = 'shop.work.config'
    _description = 'Shop Work Order configuration parameters'

    @api.model
    def _param(self, key):
        default = DEFAULTS[key]
        value = self.env['ir.config_parameter'].sudo().get_param('shop_work_order.%s' % key)
        if value in (None, False, ''):
            return default
        try:
            return int(value) if isinstance(default, int) else value
        except ValueError:
            return default  # typed by hand in the system parameters

    @api.model
    def _reminder_categ_ids(self):
        """POS categories that trigger the work-order reminder (spec 5.7). Empty means off."""
        value = self.env['ir.config_parameter'].sudo().get_param('shop_work_order.reminder_categ_ids') or ''
        ids = [int(part) for part in value.split(',') if part.strip().isdigit()]
        return self.env['pos.category'].sudo().browse(ids).exists()

    @api.model
    def _parse_time(self, text):
        """The time in a text such as "16:45" or "4:45 PM"; None when it is not one."""
        match = TYPED_TIME.fullmatch(text.translate(ARABIC_INDIC_DIGITS))
        if not match or not (match[2] or match[3]):  # "4" may be the morning or the afternoon
            return None
        hour, minute = int(match[1]), int(match[2] or 0)
        if match[3]:
            if not 1 <= hour <= 12:
                return None
            hour = hour % 12 + (12 if match[3][0] in 'pPم' else 0)
        return time(hour, minute) if hour < 24 and minute < 60 else None

    @api.model
    def _parse_handover_times(self, text):
        """The times in a list such as "16:45, 9:30 PM", in order, and the parts that are not a time."""
        parts = [part.strip() for part in re.split(r'[,،;؛\n]', text or '') if part.strip()]
        times = {part: self._parse_time(part) for part in parts}
        return (sorted({value for value in times.values() if value is not None}),
                [part for part, value in times.items() if value is None])

    @api.model
    def _handover_times(self):
        """A part that is not a time is left out: it must not stop the till (the check of 24/12/2026)."""
        return self._parse_handover_times(self._param('handover_times'))[0]


class ResConfigSettings(models.TransientModel):
    _inherit = 'res.config.settings'

    wo_reminder_categ_ids = fields.Many2many(
        'pos.category', 'shop_wo_settings_reminder_categ_rel',  # POS settings use the default table
        string='Work order reminder',
        help="Products in these POS categories ask 'Does this order need a work order?' (spec 7.1).",
    )

    wo_station_warning = fields.Char(compute='_compute_wo_station_warning')

    def _compute_wo_station_warning(self):
        """Settings warning when an active station has no non-display device (spec 5.4)."""
        names = ', '.join(self.env['shop.work.device']._warn_stations_without_device().mapped('name'))
        for record in self:
            record.wo_station_warning = _("No device serves: %s") % names if names else False

    @api.model
    def get_values(self):
        # config_parameter= does not support a Many2many and does not check the handover times, so these fields
        # are read and written here.
        values = super().get_values()
        config = self.env['shop.work.config']
        values['wo_reminder_categ_ids'] = [(6, 0, config._reminder_categ_ids().ids)]
        values['wo_handover_times'] = ', '.join(t.strftime('%H:%M') for t in config._handover_times())
        values['wo_timezone'] = self.env['shop.work.shop.hours']._shop_calendar().tz
        return values

    wo_shop_calendar_id = fields.Many2one(
        'resource.calendar', string='Shop hours',
        config_parameter='shop_work_order.shop_calendar_id',
        default=lambda self: self.env['shop.work.shop.hours']._shop_calendar().id,
    )
    wo_delivery_product_id = fields.Many2one(
        'product.product', string='Delivery product',
        config_parameter='shop_work_order.delivery_product_id',
    )
    wo_timezone = fields.Selection(_tz_get, string='Time zone')
    wo_due_soon_hours = fields.Integer(
        string='Due soon', default=2,
        config_parameter='shop_work_order.due_soon_hours',
    )
    wo_design_overdue_hours = fields.Integer(
        string='Design overdue', default=4,
        config_parameter='shop_work_order.design_overdue_hours',
    )
    wo_approval_risk_hours = fields.Integer(
        string='Approval at risk', default=4,
        config_parameter='shop_work_order.approval_risk_hours',
    )
    wo_not_picked_up_days = fields.Integer(
        string='Not picked up', default=2,
        config_parameter='shop_work_order.not_picked_up_days',
    )
    wo_suggest_close_no_reply = fields.Integer(
        string='Suggest closing a follow-up', default=3,
        config_parameter='shop_work_order.suggest_close_no_reply',
    )
    wo_delivery_soon_hours = fields.Integer(
        string='Arrange the delivery', default=1,
        config_parameter='shop_work_order.delivery_soon_hours',
    )
    wo_confirm_delivered_hours = fields.Integer(
        string='Confirm the delivery', default=3,
        config_parameter='shop_work_order.confirm_delivered_hours',
    )
    wo_beep_interval_seconds = fields.Integer(
        string='Station beeps', default=10,
        config_parameter='shop_work_order.beep_interval_seconds',
    )
    wo_handover_times = fields.Char(string='Shift handover')

    def set_values(self):
        """The shop has one clock, the time zone of its hours calendar. The company's own calendar is never
        changed, because HR may use it (spec 5.7)."""
        super().set_values()
        params = self.env['ir.config_parameter'].sudo()
        for settings in self:
            params.set_param(
                'shop_work_order.reminder_categ_ids', ','.join(map(str, settings.wo_reminder_categ_ids.ids)))
            settings._set_handover_times(params)
            settings._set_zeros(params)
            calendar = settings.env['shop.work.shop.hours']._shop_calendar()
            if settings.wo_timezone and calendar != settings.company_id.resource_calendar_id:
                calendar.tz = settings.wo_timezone

    def _set_handover_times(self, params):
        times, wrong = self.env['shop.work.config']._parse_handover_times(self.wo_handover_times)
        if wrong:
            raise UserError(_("Shift handover: “%s” is not a time. Write the times like this: 16:45, 21:30",
                              ', '.join(wrong)))
        # An empty parameter would bring the default back, so an emptied field is saved as "off".
        params.set_param('shop_work_order.handover_times', ', '.join(t.strftime('%H:%M') for t in times) or 'off')

    def _set_zeros(self, params):
        """Odoo saves the number 0 as "no value", and the default came back (the check of 24/12/2026)."""
        for name, field in self._fields.items():
            key = getattr(field, 'config_parameter', None) or ''
            if field.type != 'integer' or not key.startswith('shop_work_order.'):
                continue
            if self[name] < 0:
                raise UserError(_("%s: write 0 or more.", field._description_string(self.env)))
            if not self[name]:
                params.set_param(key, '0')
