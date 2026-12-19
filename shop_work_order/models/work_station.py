# Part of the shop_work_order module. See work-orders-module-spec.md.
from odoo import _, api, fields, models
from odoo.exceptions import ValidationError


class ShopWorkStation(models.Model):
    _name = 'shop.work.station'
    _description = 'Workshop station'
    _order = 'sequence, id'

    name = fields.Char(required=True, translate=True)
    icon = fields.Char(default='fa-cog')
    color = fields.Integer(default=0)
    sequence = fields.Integer(default=10)
    active = fields.Boolean(default=True)
    requires_file = fields.Boolean(
        string='Needs a file path', default=True,
        help="Steps on this station need a file path on the order or the item.",
    )
    beep_count = fields.Integer(
        string='Beep count', default=1, required=True,
        help="The number of beeps that announce new work for this station.",
    )

    @api.constrains('beep_count')
    def _check_beep_count(self):
        for station in self:
            if station.beep_count < 1:
                raise ValidationError(_("A station must beep at least once."))
