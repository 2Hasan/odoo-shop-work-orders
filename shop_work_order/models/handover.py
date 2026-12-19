# Part of the shop_work_order module. See work-orders-module-spec.md.
from odoo import fields, models


class ShopWorkHandover(models.Model):
    """Records that a shift-handover dialog was shown for a POS config (spec 7.5, decision D4)."""
    _name = 'shop.work.handover'
    _description = 'Shift handover shown'
    _sql_constraints = [
        ('config_day_time_unique', 'unique(config_id, day, time_str)',
         'A handover is shown once per day, per time, per POS config.'),
    ]

    config_id = fields.Many2one('pos.config', string='POS', required=True, ondelete='cascade')
    day = fields.Date(required=True, default=fields.Date.context_today)
    time_str = fields.Char(string='Handover time', required=True)
