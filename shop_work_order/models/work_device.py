# Part of the shop_work_order module. See work-orders-module-spec.md.
import secrets

from odoo import api, fields, models


class ShopWorkDevice(models.Model):
    _name = 'shop.work.device'
    _description = 'Workshop device (station laptop or General Display)'
    _order = 'name, id'
    _sql_constraints = [
        ('token_unique', 'unique(token)', 'Device tokens must be unique.'),
    ]

    name = fields.Char(required=True)
    token = fields.Char(
        copy=False, index=True, readonly=True,
        default=lambda self: self._new_token(),
    )
    url = fields.Char(string='Device link', compute='_compute_url')
    station_ids = fields.Many2many('shop.work.station', string='Stations')
    last_seen = fields.Datetime(readonly=True, copy=False)
    audio_ok = fields.Boolean(string='Sound enabled', default=True, copy=False)
    active = fields.Boolean(default=True)
    display_only = fields.Boolean(
        string='General Display', default=False,
        help="A display-only device shows counts and never takes actions (spec 7.9).",
    )
    lang = fields.Selection(
        [('ar_001', 'Arabic'), ('en_US', 'English')],
        string='Page language', required=True,
        default=lambda self: self._default_lang(),
    )

    @api.model
    def _new_token(self):
        return secrets.token_urlsafe(32)

    @api.model
    def _default_lang(self):
        return 'ar_001' if self.env.company.partner_id.lang == 'ar_001' else 'en_US'

    @api.depends('token')
    def _compute_url(self):
        base_url = self.env['ir.config_parameter'].sudo().get_param('web.base.url') or ''
        for device in self:
            device.url = '%s/work/station/%s' % (base_url, device.token) if device.token else False

    def action_new_token(self):
        for device in self:
            device.token = self._new_token()
        return True

    @api.model
    def _warn_stations_without_device(self):
        """Active stations that no active non-display device serves (spec 5.4)."""
        stations = self.env['shop.work.station'].search([('active', '=', True)])
        served = self.search([('active', '=', True), ('display_only', '=', False)]).station_ids
        return stations - served
