# Part of the shop_work_order module. See work-orders-module-spec.md.
from odoo import fields, models


class ShopWorkRoute(models.Model):
    _name = 'shop.work.route'
    _description = 'Saved workshop route'

    name = fields.Char(required=True, translate=True)
    line_ids = fields.One2many('shop.work.route.line', 'route_id', string='Steps')


class ShopWorkRouteLine(models.Model):
    _name = 'shop.work.route.line'
    _description = 'Saved workshop route step'
    _order = 'group, sequence, id'

    route_id = fields.Many2one('shop.work.route', required=True, ondelete='cascade')
    sequence = fields.Integer(default=10)
    station_id = fields.Many2one('shop.work.station', required=True, ondelete='cascade')
    group = fields.Integer(
        default=1, required=True,
        help="Steps with the same group number run in parallel.",
    )
