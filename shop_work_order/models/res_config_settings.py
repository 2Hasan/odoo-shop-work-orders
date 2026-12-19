# Part of the shop_work_order module. See work-orders-module-spec.md.
from datetime import time

from odoo import _, api, fields, models
from odoo.exceptions import ValidationError
from odoo.addons.base.models.res_partner import _tz_get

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


class ShopWorkConfig(models.AbstractModel):
    _name = 'shop.work.config'
    _description = 'Shop Work Order configuration parameters'

    @api.model
    def _param(self, key):
        default = DEFAULTS[key]
        value = self.env['ir.config_parameter'].sudo().get_param('shop_work_order.%s' % key)
        if value in (None, False, ''):
            return default
        return int(value) if isinstance(default, int) else value

    @api.model
    def _reminder_categ_ids(self):
        """POS categories that trigger the work-order reminder (spec 5.7). Empty means off."""
        value = self.env['ir.config_parameter'].sudo().get_param('shop_work_order.reminder_categ_ids') or ''
        ids = [int(part) for part in value.split(',') if part.strip().isdigit()]
        return self.env['pos.category'].sudo().browse(ids).exists()

    @api.model
    def _handover_times(self):
        times = []
        for part in self._param('handover_times').split(','):
            part = part.strip()
            if not part:
                continue
            try:
                hours, minutes = part.split(':')
                times.append(time(int(hours), int(minutes)))
            except ValueError:
                raise ValidationError(_("Invalid handover time: %s") % part)
        return times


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
        # config_parameter= does not support a Many2many, so this field is read and written here.
        values = super().get_values()
        values['wo_reminder_categ_ids'] = [(6, 0, self.env['shop.work.config']._reminder_categ_ids().ids)]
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
    wo_handover_times = fields.Char(
        string='Shift handover', default='16:45',
        config_parameter='shop_work_order.handover_times',
    )

    def set_values(self):
        """The shop has one clock, the time zone of its hours calendar. The company's own calendar is never
        changed, because HR may use it (spec 5.7)."""
        super().set_values()
        for settings in self:
            self.env['ir.config_parameter'].sudo().set_param(
                'shop_work_order.reminder_categ_ids', ','.join(map(str, settings.wo_reminder_categ_ids.ids)))
            calendar = settings.env['shop.work.shop.hours']._shop_calendar()
            if settings.wo_timezone and calendar != settings.company_id.resource_calendar_id:
                calendar.tz = settings.wo_timezone
