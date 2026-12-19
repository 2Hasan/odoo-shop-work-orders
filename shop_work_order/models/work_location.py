# Part of the shop_work_order module. See work-orders-module-spec.md.
from odoo import fields, models


class ShopWorkLocation(models.Model):
    _name = 'shop.work.location'
    _description = 'Ready-shelf location'
    _order = 'sequence, id'

    name = fields.Char(required=True, translate=True)
    sequence = fields.Integer(default=10)
    active = fields.Boolean(default=True)
